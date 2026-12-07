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
        assert again["status"] == "unchanged" and again["written"] == []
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
