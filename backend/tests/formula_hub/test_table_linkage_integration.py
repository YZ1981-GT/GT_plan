"""底稿表间关联端到端（spec formula-hub-data-chain-closure R5）：真写入方（底稿条目 CAS adapter）+ 来源入库。

环境复用公式推送测试环境（SQLite：checklist_responses / wp_index / working_paper 裸表 + ORM 表）。
"""
from __future__ import annotations

import json
import uuid

import pytest
import sqlalchemy as sa

from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
from app.services.formula_hub import table_linkage as tl
from tests._formula_push_env import YEAR, make_env

pytestmark = pytest.mark.asyncio

DETAIL = [
    {"rowId": "d1", "category": "运输工具", "name": "货车", "originalCostBegin": 100, "originalCostEnd": 120},
    {"rowId": "d2", "category": "机器设备", "name": "车床", "originalCostBegin": 50, "originalCostEnd": 60},
]


async def _h1_env(monkeypatch):
    env_cm = make_env(monkeypatch, extra_tables=(FormulaValueRun.__table__, FormulaValueProvenance.__table__))
    env = await env_cm.__aenter__()
    idx, wp = uuid.uuid4(), uuid.uuid4()
    async with env.factory() as db:
        await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'H1')"),
                         {"i": str(idx), "p": str(env.pid)})
        await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                         {"w": str(wp), "p": str(env.pid), "i": str(idx)})
        await db.commit()
    env.wp_id = wp
    return env_cm, env


async def test_detail_save_links_audited_rows_and_records_source(monkeypatch):
    cm, env = await _h1_env(monkeypatch)
    try:
        manual = [{"rowId": "row-c-机器设备", "category": "机器设备", "unadjusted": 58, "aje": 2, "rje": 0,
                   "beginBalance": 50, "debit": 0, "credit": 0, "endBalance": 0, "audited": 0,
                   "isSubtotal": False, "isEditable": True}]
        await env.seed_entries({"H1-2-rows": json.dumps(DETAIL, ensure_ascii=False),
                                "H1-1-cost-rows": json.dumps(manual, ensure_ascii=False)})
        async with env.factory() as db:
            result = await tl.link_workpaper(db, env.pid, YEAR, "H1")
            await db.commit()
        assert result["status"] == "linked", result
        assert set(result["written"]) == {"H1-1-cost-rows", "H1-1-dep-rows", "H1-1-impair-rows"}
        assert result["wp_id"] == str(env.wp_id), "写了条目 ⇒ 带底稿 id，提交后据此通知开着的页面"
        entries = await env.entries()
        cost = {r["category"]: r for r in json.loads(entries["H1-1-cost-rows"])}
        assert cost["机器设备"]["unadjusted"] == 58 and cost["机器设备"]["audited"] == 60  # 人工值不覆盖
        assert cost["机器设备"]["detailUnadjusted"] == 60 and cost["机器设备"]["detailDiff"] == 0
        assert cost["运输设备"]["unadjusted"] == 120 and cost["运输设备"]["rowId"] == "row-c-运输设备"  # 补行
        async with env.factory() as db:
            prov = (await db.execute(sa.select(FormulaValueProvenance).where(
                FormulaValueProvenance.value_key == f"wp:{env.wp_id}:H1-1-cost-rows:row-c-运输设备:detailAudited",
            ))).scalar_one()
        refs = [a["source_ref"] for a in prov.provenance["applied_attempt"]["inputs"]]
        assert refs == [f"wp:{env.wp_id}:H1-2-rows:d1:row"]

        # 再关联一次：内容不变不写
        async with env.factory() as db:
            again = await tl.link_workpaper(db, env.pid, YEAR, "H1")
            await db.commit()
        assert again["status"] == "unchanged" and again["written"] == [] and "wp_id" not in again
    finally:
        await cm.__aexit__(None, None, None)


async def test_no_detail_rows_skips_without_writing(monkeypatch):
    cm, env = await _h1_env(monkeypatch)
    try:
        async with env.factory() as db:
            result = await tl.link_workpaper(db, env.pid, YEAR, "H1")
        assert result == {"wp_code": "H1", "status": "skipped", "reason": "明细表还没有行"}
        assert await env.entries() == {}
    finally:
        await cm.__aexit__(None, None, None)


async def test_approved_adjustments_push_into_audited_rows_by_category_and_insert_missing(monkeypatch):
    """spec adjustment-detail-dimensions：已审批调整按分录行「类别」维度推到 H1 审定表行（资产借方、累计折旧贷方为正），
    审定表没有的类别插行；没带类别不猜；撤回冲回并删掉插的行；台账防重复。"""
    from decimal import Decimal

    from app.models.audit_platform_models import Adjustment, AdjustmentEntry
    from app.services.formula_hub import adjustment_push

    env_cm = make_env(monkeypatch, extra_tables=(FormulaValueRun.__table__, FormulaValueProvenance.__table__,
                                                 Adjustment.__table__, AdjustmentEntry.__table__))
    env = await env_cm.__aenter__()
    try:
        idx, wp = uuid.uuid4(), uuid.uuid4()
        async with env.factory() as db:
            await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'H1')"),
                             {"i": str(idx), "p": str(env.pid)})
            await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                             {"w": str(wp), "p": str(env.pid), "i": str(idx)})
            await db.commit()
        env.wp_id = wp
        await env.seed_entries({"H1-2-rows": json.dumps(DETAIL, ensure_ascii=False)})

        async def add_group(lines, status="approved"):
            gid = uuid.uuid4()
            async with env.factory() as db:
                for n, (code, debit, credit, dims) in enumerate(lines, start=1):
                    aid = uuid.uuid4()
                    db.add(Adjustment(id=aid, project_id=env.pid, year=YEAR, company_code="001", adjustment_no=f"A{n}",
                                      adjustment_type="aje", account_code=code, account_name=code,
                                      debit_amount=Decimal(debit), credit_amount=Decimal(credit), entry_group_id=gid,
                                      review_status=status, created_by=uuid.uuid4()))
                    await db.flush()
                    db.add(AdjustmentEntry(adjustment_id=aid, entry_group_id=gid, line_no=n, standard_account_code=code,
                                           debit_amount=Decimal(debit), credit_amount=Decimal(credit), detail_dims=dims))
                await db.commit()
            return gid

        # 同组两行同一类别 ⇒ 合并成一部分（台账只记一处写入）
        g1 = await add_group([("1601", "6", "0", {"category": "运输工具"}), ("1601", "4", "0", {"category": " 运输工具"}),
                              ("6602", "0", "10", None)])
        g2 = await add_group([("1601", "7", "0", {"category": "电子设备"}), ("1602", "0", "4", {"category": "机器设备"}),
                              ("6602", "0", "3", None)])
        await add_group([("1601", "5", "0", None), ("6602", "0", "5", None)])  # 没带类别 ⇒ 不猜
        async with env.factory() as db:
            result = await tl.link_workpaper(db, env.pid, YEAR, "H1")
            await db.commit()
        entries = await env.entries()
        assert "H1-1-cost-rows" in entries, result
        cost = {r["category"]: r for r in json.loads(entries["H1-1-cost-rows"])}
        dep = {r["category"]: r for r in json.loads(entries["H1-1-dep-rows"])}
        assert cost["运输设备"]["aje"] == 10 and cost["运输设备"]["audited"] == 130, "运输工具 ⇒ 运输设备（同一归一化）"
        assert cost["办公设备"]["aje"] == 7 and cost["办公设备"]["insertedBy"] == "adjustment", "审定表没有这一类 ⇒ 插行"
        assert dep["机器设备"]["aje"] == 4, "累计折旧贷方 4 ⇒ +4"
        status = sorted(r["status"] for r in result["adjustments"])
        assert status == ["applied", "applied", "applied", "skipped"], result["adjustments"]
        assert any("不猜" in r.get("reason", "") for r in result["adjustments"])
        ledger = json.loads(entries[adjustment_push.ledger_item("H1")])
        assert f"{g1}@1601" in ledger and f"{g2}@1602" in ledger
        assert ledger[f"{g1}@1601"]["parts"] == [{"rowKey": "H1-1-cost-rows:row-c-运输设备", "field": "aje", "amount": 10.0}]

        async with env.factory() as db:
            again = await tl.link_workpaper(db, env.pid, YEAR, "H1")
            await db.commit()
        assert again["status"] == "unchanged", ("台账已有 ⇒ 不重复带入", again)

        foreign = f"wp:{env.wp_id}:H1-1-cost-rowsX:row-c-办公设备:detailAudited"  # 前缀相近但不是本块
        # 插行本身带 detailMissing 不记来源；旧记录用一条本块前缀下、本次不再产生的行（明细删了的类别）
        stale = f"wp:{env.wp_id}:H1-1-cost-rows:row-c-已删类别:detailAudited"
        async with env.factory() as db:
            for key in (foreign, stale):
                db.add(FormulaValueProvenance(id=uuid.uuid4(), project_id=env.pid, year=YEAR, domain="wp",
                                              value_key=key, value=1, provenance={}))
            await db.execute(sa.update(Adjustment).where(Adjustment.entry_group_id == g2).values(review_status="draft"))
            await db.commit()
            revoked = await tl.link_workpaper(db, env.pid, YEAR, "H1")
            await db.commit()
        entries = await env.entries()
        cost = {r["category"]: r for r in json.loads(entries["H1-1-cost-rows"])}
        dep = {r["category"]: r for r in json.loads(entries["H1-1-dep-rows"])}
        assert "办公设备" not in cost and dep["机器设备"]["aje"] == 0 and cost["运输设备"]["aje"] == 10
        assert "reverted" in {r["status"] for r in revoked["adjustments"]}
        # 本次不再产生的旧行：来源清单里也不再有它（原来只 upsert，旧记录一直留在公式管理的底稿来源里）
        async with env.factory() as db:
            keys = set((await db.execute(sa.select(FormulaValueProvenance.value_key))).scalars().all())
        assert stale not in keys
        assert f"wp:{env.wp_id}:H1-1-cost-rows:row-c-运输设备:detailAudited" in keys
        assert foreign in keys, "只删本次关联过的块前缀下的旧记录"
        assert tl.adjustment_linked()["H1"] == ("1601", "1602", "1603")
    finally:
        await env_cm.__aexit__(None, None, None)
