"""任务 4：H5/H7/J2 共享 writer、路由与列映射聚焦测试。"""
from __future__ import annotations

import io
import json
import types
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.testclient import TestClient
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook

from app.core.database import get_db
from app.deps import get_current_user


def _xlsx_bytes(sheets: dict[str, list[list[object]]]) -> bytes:
    wb = Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = name
        for row in rows:
            ws.append(row)
    output = io.BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()


def _upload(name: str, content: bytes) -> UploadFile:
    return UploadFile(filename=name, file=io.BytesIO(content))


def _db() -> MagicMock:
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    return db


def test_h5_registered_route_uses_one_writer_scope_and_commits(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers import h5_oil_gas_assets as h5

    db = _db()
    scope = types.SimpleNamespace(upsert=AsyncMock())
    factory = AsyncMock(return_value=scope)
    monkeypatch.setattr(h5.ChecklistResponseWriter, "for_workpaper", factory)

    project_id = uuid.uuid4()
    wp_id = uuid.uuid4()

    async def allow_edit(_db, _user, _wp_id):
        return project_id

    async def allow_lock(_db, _user, _request, _wp_id):
        return None

    monkeypatch.setattr(h5, "authorize_wp_edit", allow_edit)
    monkeypatch.setattr(
        "app.routers._wp_gate.enforce_edit_lock_for_content_write",
        allow_lock,
    )

    app = FastAPI()
    app.include_router(h5.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: types.SimpleNamespace(id=uuid.uuid4())

    payload = _xlsx_bytes({"H5-2": [["资产名称", "期初原值"], ["井 1", 12.5]]})
    response = TestClient(app).post(
        "/api/h5/import-data",
        data={"wp_id": str(wp_id), "sheet": "H5-2"},
        files={"file": ("h5.xlsx", payload, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 200, response.text
    factory.assert_awaited_once_with(db, str(wp_id))
    scope.upsert.assert_awaited_once()
    assert scope.upsert.await_args.args[0] == "H5-2-rows"
    assert json.loads(scope.upsert.await_args.kwargs["remark"])[0]["name"] == "井 1"
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()


def test_h5_frontend_contract_targets_registered_non_path_routes() -> None:
    from app.routers import h5_oil_gas_assets as h5

    paths = {route.path for route in h5.router.routes}
    assert {"/api/h5/export-template", "/api/h5/export-data", "/api/h5/import-data"} <= paths

    source = (
        Path(__file__).resolve().parents[2]
        / "audit-platform/frontend/src/components/workpaper/composables/useH5ImportExport.ts"
    ).read_text(encoding="utf-8")
    assert "`/api/workpapers/${wpId.value}/h5" not in source
    assert "'/api/h5/export-template'" in source and "{ wpId: wpId.value, sheet: sheetCode }" in source
    assert "formData.append('wp_id', wpId.value)" in source
    assert "formData.append('sheet', sheetCode)" in source


def test_task4_routes_use_real_registry_and_keep_auth_gates() -> None:
    from app.router_registry.workpaper import register_workpaper_routers
    from app.routers._wp_gate import dedicated_wp_gate

    app = FastAPI()
    register_workpaper_routers(app)
    paths = {getattr(route, "path", "") for route in app.routes}
    assert {
        "/api/h5/export-template",
        "/api/h5/export-data",
        "/api/h5/import-data",
        "/api/workpapers/{wp_id}/h7/import-data",
        "/api/workpapers/{wp_id}/j2/import-data",
    } <= paths

    for path in (
        "/api/workpapers/{wp_id}/h7/import-data",
        "/api/workpapers/{wp_id}/j2/import-data",
    ):
        route = next(route for route in app.routes if getattr(route, "path", "") == path)
        assert any(
            getattr(dependency, "dependency", None) is dedicated_wp_gate
            for dependency in route.dependencies
        ), f"{path} 必须保留 router_registry 注入的底稿权限门"


def test_h5_template_route_requires_workpaper_read_permission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import h5_oil_gas_assets as h5

    db = _db()
    wp_id = uuid.uuid4()
    authorize = AsyncMock(side_effect=HTTPException(status_code=403, detail="无底稿访问权限"))
    monkeypatch.setattr(h5, "authorize_wp_read", authorize)

    app = FastAPI()
    app.include_router(h5.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: types.SimpleNamespace(id=uuid.uuid4())

    response = TestClient(app).post(
        "/api/h5/export-template",
        json={"wpId": str(wp_id), "sheet": "H5-2"},
    )

    assert response.status_code == 403
    authorize.assert_awaited_once()
    assert authorize.await_args.args[0] is db
    assert authorize.await_args.args[2] == wp_id


@pytest.mark.parametrize("failure_stage", ["writer", "commit"])
def test_h5_import_rolls_back_write_and_commit_failures(
    monkeypatch: pytest.MonkeyPatch,
    failure_stage: str,
) -> None:
    from app.routers import h5_oil_gas_assets as h5

    db = _db()
    failure = RuntimeError("private database detail")
    scope = types.SimpleNamespace(
        upsert=AsyncMock(side_effect=failure if failure_stage == "writer" else None)
    )
    monkeypatch.setattr(
        h5.ChecklistResponseWriter,
        "for_workpaper",
        AsyncMock(return_value=scope),
    )
    if failure_stage == "commit":
        db.commit.side_effect = failure

    async def allow_edit(_db, _user, _wp_id):
        return uuid.uuid4()

    async def allow_lock(_db, _user, _request, _wp_id):
        return None

    monkeypatch.setattr(h5, "authorize_wp_edit", allow_edit)
    monkeypatch.setattr(
        "app.routers._wp_gate.enforce_edit_lock_for_content_write",
        allow_lock,
    )

    app = FastAPI()
    app.include_router(h5.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: types.SimpleNamespace(id=uuid.uuid4())
    payload = _xlsx_bytes({"H5-2": [["资产名称"], ["井 1"]]})

    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/h5/import-data",
        data={"wp_id": str(uuid.uuid4()), "sheet": "H5-2"},
        files={"file": ("h5.xlsx", payload, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 500
    db.rollback.assert_awaited_once()
    if failure_stage == "commit":
        db.commit.assert_awaited_once()
    else:
        db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_h7_service_reuses_scope_and_preserves_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import h7_biological_assets_service as h7

    db = _db()
    scope = types.SimpleNamespace(upsert=AsyncMock())
    factory = AsyncMock(return_value=scope)
    monkeypatch.setattr(h7.ChecklistResponseWriter, "for_workpaper", factory)
    payload = _xlsx_bytes(
        {
            "H7-数据": [
                ["编号", "项目", "金额", "备注"],
                ["H7-1", "苗木", 10, "正常"],
                ["H7-0", "零值", 0, 0],
                ["其他", "忽略", 99, "忽略"],
                ["H7-2", "牲畜", None, None],
            ]
        }
    )

    result = await h7.import_h7_data("wp-1", _upload("h7.xlsx", payload), "H7-数据", db)

    assert result == {"imported_count": 3, "sheet": "H7-数据"}
    factory.assert_awaited_once_with(db, "wp-1")
    assert scope.upsert.await_args_list[0].args == ("H7-1",)
    assert scope.upsert.await_args_list[0].kwargs == {"conclusion": "10", "remark": "正常"}
    assert scope.upsert.await_args_list[1].args == ("H7-0",)
    assert scope.upsert.await_args_list[1].kwargs == {"conclusion": "0", "remark": "0"}
    assert scope.upsert.await_args_list[2].kwargs == {"conclusion": None, "remark": None}
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_h7_service_propagates_writer_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import h7_biological_assets_service as h7

    db = _db()
    failure = RuntimeError("write failed")
    scope = types.SimpleNamespace(upsert=AsyncMock(side_effect=failure))
    monkeypatch.setattr(
        h7.ChecklistResponseWriter,
        "for_workpaper",
        AsyncMock(return_value=scope),
    )
    payload = _xlsx_bytes({"H7-数据": [["编号", "项目", "金额", "备注"], ["H7-1", "苗木", 10, "正常"]]})

    with pytest.raises(RuntimeError, match="write failed") as caught:
        await h7.import_h7_data("wp-1", _upload("h7.xlsx", payload), None, db)

    assert caught.value is failure
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_h7_service_propagates_openpyxl_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import openpyxl

    from app.services import h7_biological_assets_service as h7

    db = _db()
    failure = ValueError("invalid workbook internals")
    monkeypatch.setattr(openpyxl, "load_workbook", MagicMock(side_effect=failure))

    with pytest.raises(ValueError, match="invalid workbook internals") as caught:
        await h7.import_h7_data("wp-1", _upload("h7.xlsx", b"not-xlsx"), None, db)

    assert caught.value is failure
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_h7_router_is_commit_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers import h7_biological_assets as h7_router

    db = _db()
    service = AsyncMock(return_value={"imported_count": 2, "sheet": "H7-数据"})
    monkeypatch.setattr(h7_router, "import_h7_data", service)
    upload = _upload("h7.xlsx", b"ignored")

    result = await h7_router.import_data("wp-1", upload, "H7-数据", db)

    assert result == {"data": {"imported_count": 2, "sheet": "H7-数据"}}
    service.assert_awaited_once_with("wp-1", upload, "H7-数据", db)
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_h7_router_rolls_back_and_propagates_real_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers import h7_biological_assets as h7_router

    db = _db()
    failure = RuntimeError("database unavailable")
    monkeypatch.setattr(h7_router, "import_h7_data", AsyncMock(side_effect=failure))

    with pytest.raises(RuntimeError, match="database unavailable") as caught:
        await h7_router.import_data("wp-1", _upload("h7.xlsx", b"ignored"), None, db)

    assert caught.value is failure
    db.commit.assert_not_awaited()
    db.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_h7_router_rolls_back_commit_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import h7_biological_assets as h7_router

    db = _db()
    failure = RuntimeError("commit failed")
    db.commit.side_effect = failure
    monkeypatch.setattr(
        h7_router,
        "import_h7_data",
        AsyncMock(return_value={"imported_count": 1, "sheet": "H7-数据"}),
    )

    with pytest.raises(RuntimeError, match="commit failed") as caught:
        await h7_router.import_data("wp-1", _upload("h7.xlsx", b"ignored"), None, db)

    assert caught.value is failure
    db.commit.assert_awaited_once()
    db.rollback.assert_awaited_once()


def test_h7_http_error_is_non_200_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import h7_biological_assets as h7_router

    db = _db()
    monkeypatch.setattr(
        h7_router,
        "import_h7_data",
        AsyncMock(side_effect=RuntimeError("private database detail")),
    )
    app = FastAPI()
    app.include_router(h7_router.router)
    app.dependency_overrides[get_db] = lambda: db

    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/workpapers/wp-1/h7/import-data",
        files={"file": ("h7.xlsx", b"ignored", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 500
    assert "private database detail" not in response.text
    db.commit.assert_not_awaited()
    db.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_j2_import_maps_external_content_to_remark_with_one_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers.wp_render_strategies import _j2_import_export as j2

    db = _db()
    scope = types.SimpleNamespace(upsert=AsyncMock())
    factory = AsyncMock(return_value=scope)
    monkeypatch.setattr(j2.ChecklistResponseWriter, "for_workpaper", factory)
    payload = _xlsx_bytes(
        {
            "审定表J2-1": [
                ["项目名称", "期初未审数", "期初AJE", "期初审定数", "期末未审数", "期末AJE", "期末审定数", "原因分析"],
                ["设定受益计划", 100, 2, 102, 120, 3, 123, "人数变化"],
            ],
            "精算假设": [
                ["假设名称", "本期值", "上期值", "行业均值", "合理性评价"],
                ["折现率", 0.04, 0.03, None, "合理"],
                ["离职率", 0.10, 0.09, None, "合理"],
            ],
        }
    )

    result = await j2.import_data("wp-j2", _upload("j2.xlsx", payload), db)

    assert result == {"imported_count": 2, "status": "success"}
    factory.assert_awaited_once_with(db, "wp-j2")
    saved = {
        call.args[0]: json.loads(call.kwargs["remark"])
        for call in scope.upsert.await_args_list
    }
    assert saved["J2-adjudication-data"] == [
        {
            "label": "设定受益计划",
            "beginUnadj": 100.0,
            "beginAje": 2.0,
            "endUnadj": 120.0,
            "endAje": 3.0,
            "reasonAnalysis": "人数变化",
        }
    ]
    assert saved["J2-actuarial-assumptions"] == {"discountRate": 0.04, "turnoverRate": 0.1}
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_j2_export_reads_remark_but_keeps_external_content_header() -> None:
    from app.routers.wp_render_strategies import _j2_import_export as j2

    db = _db()
    db.execute = AsyncMock(
        return_value=types.SimpleNamespace(
            fetchall=lambda: [types.SimpleNamespace(item_id="J2-adjudication-data", remark='[{"label":"计划"}]')]
        )
    )

    response = await j2.export_data("wp-j2", db)

    assert isinstance(response, StreamingResponse)
    sql = " ".join(str(db.execute.await_args.args[0]).lower().split())
    assert "select item_id, remark from checklist_responses" in sql
    assert "content" not in sql

    chunks: list[bytes] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode())
    wb = load_workbook(io.BytesIO(b"".join(chunks)), read_only=True, data_only=True)
    try:
        rows = list(wb.active.iter_rows(values_only=True))
    finally:
        wb.close()
    assert rows == [
        ("item_id", "content"),
        ("J2-adjudication-data", '[{"label":"计划"}]'),
    ]


@pytest.mark.parametrize("failure_stage", ["writer", "commit"])
def test_j2_import_failures_roll_back_and_return_safe_non_200(
    monkeypatch: pytest.MonkeyPatch,
    failure_stage: str,
) -> None:
    from app.routers.wp_render_strategies import _j2_import_export as j2

    db = _db()
    failure = RuntimeError("private database detail")
    scope = types.SimpleNamespace(
        upsert=AsyncMock(side_effect=failure if failure_stage == "writer" else None)
    )
    monkeypatch.setattr(
        j2.ChecklistResponseWriter,
        "for_workpaper",
        AsyncMock(return_value=scope),
    )
    if failure_stage == "commit":
        db.commit.side_effect = failure

    payload = _xlsx_bytes(
        {
            "审定表J2-1": [
                ["项目名称", "期初未审数", "期初AJE", "期初审定数", "期末未审数", "期末AJE", "期末审定数", "原因分析"],
                ["设定受益计划", 100, 2, 102, 120, 3, 123, "人数变化"],
            ],
            "精算假设": [["假设名称", "本期值"], ["折现率", 0.04]],
        }
    )
    app = FastAPI()
    app.include_router(j2.router)
    app.dependency_overrides[j2.get_db] = lambda: db

    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/workpapers/wp-j2/j2/import-data",
        files={"file": ("j2.xlsx", payload, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "J2 数据导入失败"
    assert "private database detail" not in response.text
    db.rollback.assert_awaited_once()
    if failure_stage == "commit":
        db.commit.assert_awaited_once()
    else:
        db.commit.assert_not_awaited()


def test_j2_invalid_workbook_rolls_back_without_echoing_parser_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import openpyxl

    from app.routers.wp_render_strategies import _j2_import_export as j2

    db = _db()
    factory = AsyncMock()
    monkeypatch.setattr(j2.ChecklistResponseWriter, "for_workpaper", factory)
    monkeypatch.setattr(
        openpyxl,
        "load_workbook",
        MagicMock(side_effect=ValueError("private workbook detail")),
    )
    app = FastAPI()
    app.include_router(j2.router)
    app.dependency_overrides[j2.get_db] = lambda: db

    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/workpapers/wp-j2/j2/import-data",
        files={"file": ("j2.xlsx", b"invalid", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "无法解析J2 xlsx文件"
    assert "private workbook detail" not in response.text
    factory.assert_not_awaited()
    db.commit.assert_not_awaited()
    db.rollback.assert_awaited_once()


def test_j2_export_error_is_non_200_and_does_not_echo_database_detail() -> None:
    from app.routers.wp_render_strategies import _j2_import_export as j2

    db = _db()
    db.execute = AsyncMock(side_effect=RuntimeError("private database detail"))
    app = FastAPI()
    app.include_router(j2.router)
    app.dependency_overrides[j2.get_db] = lambda: db

    response = TestClient(app, raise_server_exceptions=False).get(
        "/api/workpapers/wp-j2/j2/export-data"
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "J2 数据导出失败"
    assert "private database detail" not in response.text


@pytest.mark.asyncio
async def test_h7_export_does_not_turn_missing_openpyxl_into_empty_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    from app.services import h7_biological_assets_service as h7

    real_import = builtins.__import__

    def fail_openpyxl(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "openpyxl":
            raise ImportError("openpyxl unavailable")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fail_openpyxl)

    with pytest.raises(ImportError, match="openpyxl unavailable"):
        await h7.export_h7_template("wp-1", None, _db())
