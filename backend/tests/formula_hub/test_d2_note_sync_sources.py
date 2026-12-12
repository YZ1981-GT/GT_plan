"""D2 → 附注 八、5 / 五、5 离屏同步各格的来源（spec formula-hub-data-chain-closure §8.10 缺口 C）。

判据：①按披露表同一口径算出每格应有的值（账龄段、结构行、分类、变动、单项明细、前五名、核销）②上游指向 D2-2 / D2-1 /
D2-3 已记录的值键 ③披露表手工覆盖记「披露表手工覆盖」④附注格溯源（``diagnose_cell``）按表名 / 行名 / 列找回这条记录，
当前值与底稿推算值不一致时报冲突 ⑤公式管理底稿来源清单单列「同步到附注」。
"""
from __future__ import annotations

import json

import pytest
import sqlalchemy as sa

from app.services.formula_hub import d2_note_sync_sources as s
from tests.formula_hub.test_d2_push_note import BD, SECTION, TABLE, _detail, _seed_d2, env  # noqa: F401

SEGS = [("within1", "1年以内"), ("y1to2", "1-2年")]


async def _soe() -> str:
    return "soe"


def _remarks(**extra) -> dict[str, str]:
    detail = _detail()
    detail[0]["agingAudited"], detail[0]["agingPrior"] = {"within1": 300, "y1to2": 10}, {"within1": 250}
    detail[1]["agingAudited"], detail[1]["agingPrior"] = {"within1": 700}, {"within1": 500, "y1to2": 50}
    items = {"D2-detail-rows": detail, **BD,
             "D2-bd-individual-rows": [BD["D2-bd-individual-rows"][0],
                                       {"rowId": "s1", "isSubRow": True, "label": "甲", "priorAudited": 15, "currentAudited": 25},
                                       {"rowId": "s2", "isSubRow": True, "label": "零户", "priorAudited": 0, "currentAudited": 0}],
             "D2-bd-aging-rows": [{**BD["D2-bd-aging-rows"][0], "currentProvision": 13, "currentWriteOff": 2}],
             **extra}
    return {k: json.dumps(v, ensure_ascii=False) for k, v in items.items()}


def _by_cell(records, wp="W") -> dict[str, tuple]:
    prefix = f"wp:{wp}:note-sync:"
    return {r[0][len(prefix):]: r for r in records if r[0].startswith(prefix)}


def test_soe_cells_follow_disclosure_table_rules() -> None:
    cells = _by_cell(s.note_sync_records("W", "soe", _remarks(), SEGS))
    aging = "（1）按账龄披露应收账款"
    # 账龄段按披露口径（国企首档「1年以内（含1年）」、`1-2年` → `1至2年`），上游 = D2-2 账龄段值键
    seg = cells[f"{aging}|1年以内（含1年）:end_amount"]
    assert seg[1] == 1000 and seg[2][0]["source_ref"] == "wp:W:D2-detail-rows:aging-within1:agingAudited"
    assert cells[f"{aging}|1至2年:prior_amount"][1] == 50
    assert cells[f"{aging}|小 计:end_amount"][1] == 1010
    contra = cells[f"{aging}|减：坏账准备:end_amount"]
    assert contra[1] == 61 and {a["source_ref"] for a in contra[2]} == {
        "wp:W:D2-bd:individual:current-aud", "wp:W:D2-bd:aging:current-aud", "wp:W:D2-bd:customerType:current-aud"}
    assert cells[f"{aging}|合 计:end_amount"][1] == 949
    # 分类：账面余额 ← D2-1 审定、坏账准备 ← D2-3、账面价值 = 两者之差；期初续表同口径
    cls = "（2）按坏账准备计提方法分类披露应收账款"
    book = cells[f"{cls}|按单项计提坏账准备:book_amount"]
    assert book[1] == 310 and book[2][0]["source_ref"] == "wp:W:D2-adj:individual:current-aud"
    assert cells[f"{cls}|按单项计提坏账准备:carrying_value"][1] == 285
    assert cells[f"{cls}（续：期初数）|按账龄组合计提坏账准备:book_amount"][1] == 550
    assert cells[f"{cls}|合 计:provision"][1] == 61
    # 变动表：本期计提 / 核销取 D2-3 小计行变动列（新记的 D2-bd 变动值键）
    mv = "（3）本期计提、收回或转回的坏账准备情况"
    prov = cells[f"{mv}|按账龄组合计提坏账准备:provision_amount"]
    assert prov[1] == 13 and prov[2][0]["source_ref"] == "wp:W:D2-bd:aging:current-provision"
    assert cells[f"{mv}|合 计:writeoff_amount"][1] == 2
    # 单项明细：坏账准备取 D2-3 子行，账面余额取 D2-2 同名「单项计提」行（缺口 D）
    ind = "期末单项计提坏账准备的应收账款"
    assert cells[f"{ind}|甲:provision"][1] == 25 and cells[f"{ind}|甲:end_amount"][1] == 310
    assert [(a["key"], a["value"]) for a in cells[f"{ind}|甲:end_amount"][2]] == [("D2-2 · 甲 · 期末审定", 310)]
    assert not any(k.startswith(f"{ind}|零户:") for k in cells), "金额全 0 的明细行同步时不进附注，不记来源"
    # 前五名：前十名没录 ⇒ D2-2 客户期末审定前 5 名，单项客户带出坏账准备、组合客户 0（缺口 E）
    top = "（5）按欠款方归集的期末余额前五名的应收账款"
    assert cells[f"{top}|乙:ar_amount"][1] == 700 and cells[f"{top}|乙:provision"][1] == 0
    assert cells[f"{top}|甲:provision"][1] == 25 and cells[f"{top}|合 计:ar_amount"][1] == 1010


def test_overrides_and_user_rows_are_recorded_as_manual() -> None:
    remarks = _remarks(**{"D2-disc-soe-overrides": {"aging:end:within1": 900, "classWide:current:aging:prov": 99},
                          "D2-disc-soe-top5-rows": [{"companyName": "录入户", "arAmount": 5, "provision": 1}]})
    cells = _by_cell(s.note_sync_records("W", "soe", remarks, SEGS))
    seg = cells["（1）按账龄披露应收账款|1年以内（含1年）:end_amount"]
    assert seg[1] == 900 and seg[2][0]["kind"] == "MANUAL" and "自动取数为 1,000.00" in seg[2][1]["key"]
    assert cells["（1）按账龄披露应收账款|小 计:end_amount"][1] == 910, "小计随覆盖值"
    assert cells["（2）按坏账准备计提方法分类披露应收账款|按账龄组合计提坏账准备:provision"][1] == 99
    top = {k.split("|", 1)[1] for k in cells if k.startswith("（5）")}
    assert top == {f"{row}:{col}" for row in ("录入户", "合 计") for col in ("ar_amount", "provision", "ratio")}
    assert cells["（5）按欠款方归集的期末余额前五名的应收账款|录入户:ar_amount"][2][0]["kind"] == "MANUAL"


def test_listed_variant_uses_listed_table_names_and_vertical_movement() -> None:
    cells = _by_cell(s.note_sync_records("W", "listed", _remarks(), SEGS))
    assert cells["按账龄披露|1年以内:end_amount"][1] == 1000
    assert cells["按单项计提坏账准备的应收账款（续：上年年末余额）|甲:book_amount"][1] == 250
    mv = "本期计提、收回或转回的坏账准备情况"
    assert cells[f"{mv}|上年年末余额:amount"][1] == 40
    assert cells[f"{mv}|本期计提:amount"][1] == 13
    assert cells[f"{mv}|期末余额:amount"][1] == 40 + 13 - 2
    assert cells["本期实际核销的应收账款情况|实际核销的应收账款:amount"][1] == 2
    assert s.note_sync_records("W", "", _remarks(), SEGS) == []


@pytest.mark.asyncio
async def test_note_cell_trace_finds_sync_origin_and_reports_drift(env, monkeypatch) -> None:  # noqa: F811
    """关联记下 note-sync 后：附注账龄段格溯源带出底稿口径与上游；附注值与底稿推算不一致 ⇒ 冲突。"""
    from app.models.audit_platform_models import TrialBalance
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.models.report_models import DisclosureNote
    from app.services.formula_hub import linkage_d2
    from app.services.formula_hub.source_service import list_workpaper_sources
    from app.services.formula_hub.table_linkage import link_workpaper
    from app.services.note_cell_sources import diagnose_cell

    remarks = {k: json.loads(v) for k, v in _remarks().items()}
    await _seed_d2(env, remarks)
    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[FormulaValueRun.__table__, FormulaValueProvenance.__table__, TrialBalance.__table__]))
        await db.commit()

    async def tb_1122(*_a):
        return {"unadjusted": 1000.0, "opening": 800.0}

    async def segments(*_a):
        return SEGS

    monkeypatch.setattr(linkage_d2, "_tb_1122", tb_1122)
    monkeypatch.setattr(linkage_d2, "_segments", segments)
    # 夹具的 UPDATE 按带连字符的 id 匹配 SQLite 存的 32 位十六进制恒不命中，项目模板仍是默认值 ⇒ 这里直接给国企口径
    monkeypatch.setattr(linkage_d2, "_variant", lambda *_a: _soe())
    async with env.factory() as db:
        result = await link_workpaper(db, env.pid, 2025, "D2")
        note = (await db.execute(sa.select(DisclosureNote).where(DisclosureNote.note_section == SECTION))).scalar_one()
        td = dict(note.table_data)
        td["_last_sync_wp_id"] = str(env.d2_wp_id)
        td["sub_table_data"] = {TABLE: [{**r, "end_amount": 1000 if r["label"].startswith("1年") else None}
                                        for r in td["sub_table_data"][TABLE]]}
        note.table_data = td
        await db.commit()
        assert result["status"] == "unchanged" and result["sources"] > 0

        out = await diagnose_cell(db, env.pid, 2025, SECTION, sub_table_key=TABLE, row=0, value_key="end_amount")
        origin = out["sync_origin"]
        assert origin and origin["value"] == 1000 and not origin["differs"]
        assert "账龄「1年以内」" in origin["rule"]
        assert [n["key"] for n in origin["upstream"] if n["drillable"]] == [
            f"wp:{env.d2_wp_id}:D2-detail-rows:aging-within1:agingAudited"]
        sync_step = next(x for x in out["steps"] if x["kind"] == "sync")
        assert "底稿口径" in sync_step["detail"]
        assert not any(c["kind"] == "sync_differs" for c in out["conflicts"])

        td = dict(note.table_data)
        td["sub_table_data"] = {TABLE: [{**r, "end_amount": 999 if r["label"].startswith("1年") else None}
                                        for r in td["sub_table_data"][TABLE]]}
        note.table_data = td
        await db.commit()
        drift = await diagnose_cell(db, env.pid, 2025, SECTION, sub_table_key=TABLE, row=0, value_key="end_amount")
        assert drift["sync_origin"]["differs"]
        assert any(c["kind"] == "sync_differs" and "1,000.00" in c["message"] for c in drift["conflicts"])

        listing = await list_workpaper_sources(db, project_id=env.pid, year=2025, wp_id=env.d2_wp_id)
        groups = {i["key"]: i["group"] for i in listing["items"]}
        rules = {i["key"]: i.get("rule") for i in listing["items"]}
        assert "账龄「1年以内」" in rules[f"wp:{env.d2_wp_id}:note-sync:{TABLE}|1年以内（含1年）:end_amount"], "清单直接带口径"
        assert groups[f"wp:{env.d2_wp_id}:note-sync:{TABLE}|1年以内（含1年）:end_amount"] == "同步到附注"
        assert groups[f"wp:{env.d2_wp_id}:D2-adj:aging:current-aud"] == "底稿表间关联"
        # 变动表上游的 D2-3 变动列值键也记下了（附注 → D2-3 本期计提可继续追溯）
        assert groups[f"wp:{env.d2_wp_id}:D2-bd:aging:current-provision"] == "底稿表间关联"

        # 本底稿不再产生的 note-sync 旧记录（客户改名 / 删行）下次关联时删掉，其余记录保留
        from app.services.formula_hub import d2_value_sources

        stale = s.sync_key(env.d2_wp_id, "旧表", "已删客户", "amount")
        # 调整撤回后不再产生的审定表 / 明细表调整格（原来只 upsert ⇒ 「期末审计调整 15,000」一直留在来源清单）
        stale_adj = f"wp:{env.d2_wp_id}:D2-adj:customer-type:current-aje"
        stale_detail = f"wp:{env.d2_wp_id}:D2-detail-rows:class-customer-type:currentRje"
        foreign = f"wp:{env.d2_wp_id}:D2-adj-tb-amount"  # 不在 D2 记录器的前缀内（D2-adj: 带冒号）
        await d2_value_sources.save(db, env.pid, 2025, env.d2_wp_id, [
            (k, 1.0, [], "旧", "旧") for k in (stale, stale_adj, stale_detail, foreign)], None)
        await db.commit()
        await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
        keys = set((await db.execute(sa.select(FormulaValueProvenance.value_key))).scalars().all())
        assert {stale, stale_adj, stale_detail}.isdisjoint(keys)
        assert foreign in keys
        assert f"wp:{env.d2_wp_id}:note-sync:{TABLE}|1年以内（含1年）:end_amount" in keys
        assert f"wp:{env.d2_wp_id}:D2-adj:aging:current-aud" in keys


@pytest.mark.asyncio
async def test_variant_reads_project_template(env) -> None:  # noqa: F811
    from app.models.core import Project
    from app.services.formula_hub.linkage_d2 import _variant

    async with env.factory() as db:
        project = await db.get(Project, env.pid)
        project.template_type = "soe"
        await db.commit()
        assert await _variant(db, env.pid) == "soe"
        project.template_type = "listed"
        await db.commit()
        assert await _variant(db, env.pid) == "listed"


def test_row_identity_numbers_repeated_labels_like_the_recorder() -> None:
    """附注里同名的第 n 行（国企继续涉入资产 / 负债块同名项目）按 ``行名#n`` 查来源，与记来源同一规则。"""
    from app.services.formula_hub.d2_note_sync_lists import row_identities
    from app.services.note_cell_sources import _row_identity

    rows = [{"label": "资产："}, {"label": "证券化"}, {"label": "资产小计"}, {"label": "负债："}, {"label": "证券化"}]
    assert [_row_identity(rows, i) for i in range(len(rows))] == ["资产：", "证券化", "资产小计", "负债：", "证券化#2"]
    assert [i for i, _r in row_identities(rows, lambda _r: True)] == [_row_identity(rows, i) for i in range(len(rows))]
    assert _row_identity(rows, 9) is None and _row_identity([{"x": 1}], 0) is None
