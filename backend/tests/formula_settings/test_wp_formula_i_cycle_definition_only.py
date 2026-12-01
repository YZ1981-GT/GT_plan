"""I1～I6 自定义公式保存：只保存定义和预览，不写 parsed_data、不触发网格联动（任务 15）。

I 类专属页面读 ``checklist_responses``，``parsed_data`` 网格不是它的读取面；写进去再报「已应用」
等于告诉用户一个页面上看不到的结果。端点级真发请求（权限世界 tests/authz_world.py）。

spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.schema import CreateTable

import app.routers.wp_formula as wp_formula_router
from app.models.audit_log_models import AuditChainHead, AuditLogEntry
from app.models.dataset_models import ImportEventOutbox
from app.models.workpaper_models import WorkingPaper, WpFormula, WpIndex
from app.services import wp_formula_linkage_service
from app.services.formula_management.wp_surfaced_presets import DEFINITION_ONLY_MESSAGE
from tests.authz_world import TARGET_PROJECT_ID, WORLD_TABLE_NAMES, sqlite_world

PID = TARGET_PROJECT_ID
WP = uuid.UUID("5d1f0c7a-9b2e-4a63-8c41-2e7f6b9d0a15")
_EXTRA = (WpIndex.__table__, WorkingPaper.__table__, WpFormula.__table__,
          AuditLogEntry.__table__, AuditChainHead.__table__, ImportEventOutbox.__table__)
_URL = f"/api/workpapers/{WP}/formulas"


def _create_extra_tables(session) -> None:
    conn = session.connection()
    known = WORLD_TABLE_NAMES | {t.name for t in _EXTRA}
    for table in _EXTRA:
        fks = [fk for fk in table.foreign_key_constraints
               if {e.target_fullname.split(".")[-2] for e in fk.elements} <= known]
        conn.execute(CreateTable(table, include_foreign_key_constraints=fks))


@pytest_asyncio.fixture(params=[("I1", "审定表I1"), ("E1", "审定表E1-1")], ids=["I1", "E1"])
async def case(request, monkeypatch: pytest.MonkeyPatch):
    wp_code, sheet = request.param
    async with sqlite_world(monkeypatch) as w:
        await w.db.run_sync(_create_extra_tables)
        idx = WpIndex(id=uuid.uuid4(), project_id=PID, wp_code=wp_code, wp_name=wp_code)
        w.db.add(idx)
        await w.db.flush()
        w.db.add(WorkingPaper(id=WP, project_id=PID, wp_index_id=idx.id, file_path="x.xlsx", source_type="template"))
        await w.db.flush()
        yield w, wp_code, sheet


def _handler_app():
    from fastapi import FastAPI

    api = FastAPI()
    api.include_router(wp_formula_router.router)
    return api


async def test_i_cycle_save_keeps_definition_only_and_skips_grid(case):
    world, wp_code, sheet = case
    saved = WpFormula(id=uuid.uuid4(), project_id=PID, wp_id=WP, sheet_name=sheet, target_cell="B5",
                      expression="TB('1701','期末余额')", formula_type="auto_calc")
    world.stub(wp_formula_router.wp_formula_service, "save", returns=(saved, []))
    world.stub(wp_formula_router, "evaluate_wp_formula_expression", returns=(Decimal("300.00"), []))
    linkage = world.stub(wp_formula_linkage_service, "propagate_custom_wp_cell_change", returns={"updated": 0})
    identity = await world.identity("edit_member")
    async with world.client_for_app(_handler_app(), user=identity.user) as client:
        resp = await client.put(_URL, json={"sheet_name": sheet, "target_cell": "B5",
                                            "expression": "TB('1701','期末余额')", "year": 2025})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["evaluated_value"] == "300.00", "预览值照常返回"
    wp = await world.db.get(WorkingPaper, WP)
    await world.db.refresh(wp)
    cells = (((wp.parsed_data or {}).get("html_data") or {}).get(sheet) or {}).get("cells") or {}
    if wp_code == "I1":
        assert body["writeback_state"] == "definition_only"
        assert body["writeback_message"] == DEFINITION_ONLY_MESSAGE
        assert "B5" not in cells, "I 类页面不读 parsed_data，不得写进去"
        assert linkage.count == 0, "没写网格就没有可传播的格变更"
    else:  # 对照：普通网格底稿照常写格、照常联动、回执不带 definition_only
        assert "writeback_state" not in body and "writeback_message" not in body
        assert cells.get("B5") == 300
        assert linkage.count == 1
