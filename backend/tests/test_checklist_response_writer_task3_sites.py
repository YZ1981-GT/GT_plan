"""任务 3：D2/D3/D5/D6/C24 writer 与事务边界聚焦测试。"""
from __future__ import annotations

import importlib
import io
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from openpyxl import Workbook

from app.services.four_table.aux_aggregation import AuxEntry

pytestmark = pytest.mark.asyncio


class _Upload:
    def __init__(self, content: bytes, filename: str = "import.xlsx") -> None:
        self._content = content
        self.filename = filename

    async def read(self) -> bytes:
        return self._content


class _RowsResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def fetchone(self) -> Any:
        return self.first()


class _WriterDb:
    def __init__(self, existing_rows: list[dict[str, Any]], *, fail_insert: bool = False) -> None:
        self.existing_remark = json.dumps(existing_rows, ensure_ascii=False)
        self.fail_insert = fail_insert
        self.captured_params: dict[str, Any] | None = None
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    async def execute(
        self,
        statement: Any,
        params: dict[str, Any] | None = None,
    ) -> _RowsResult:
        sql = " ".join(str(statement).split())
        if "audit_year" in sql:
            return _RowsResult([SimpleNamespace(project_id="proj-1", audit_year=2025)])
        if "SELECT project_id FROM working_paper" in sql:
            return _RowsResult([("proj-1",)])
        if "SELECT remark" in sql:
            return _RowsResult([SimpleNamespace(remark=self.existing_remark)])
        if "INSERT INTO checklist_responses" in sql:
            if self.fail_insert:
                raise RuntimeError("injected writer failure")
            self.captured_params = dict(params or {})
        return _RowsResult([])

    def get_bind(self) -> Any:
        return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    async def flush(self) -> None:
        self.flushes += 1

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


def _tx_db() -> SimpleNamespace:
    return SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())


def _xlsx(headers: list[str], row: list[Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    ws.append(row)
    output = io.BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()


_HTTP_IMPORTS = [
    ("app.routers.wp_render_strategies._d2_import_export", "import_data", "_d2_import_data_impl", "D2-2"),
    ("app.routers.wp_render_strategies._d3_import_export", "d3_import_data", "_d3_import_data_impl", "D3-2"),
    ("app.routers.wp_render_strategies._d5_import_export", "d5_import_data", "_d5_import_data_impl", "D5-2"),
    ("app.routers.wp_render_strategies._d6_import_export", "d6_import_data", "_d6_import_data_impl", "D6-2"),
]


@pytest.mark.parametrize(("module_name", "endpoint_name", "impl_name", "sheet"), _HTTP_IMPORTS)
async def test_d_http_wrapper_owns_single_commit_and_rollback(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    endpoint_name: str,
    impl_name: str,
    sheet: str,
) -> None:
    module = importlib.import_module(module_name)
    endpoint = getattr(module, endpoint_name)
    impl = AsyncMock(return_value={"ok": True, "imported_count": 1})
    monkeypatch.setattr(module, impl_name, impl)

    success_db = _tx_db()
    upload = _Upload(b"xlsx")
    result = await endpoint(
        "wp-1", sheet=sheet, file=upload, db=success_db, current_user=object()
    )
    assert result == {"ok": True, "imported_count": 1}
    impl.assert_awaited_once_with("wp-1", sheet, upload, success_db)
    success_db.commit.assert_awaited_once()
    success_db.rollback.assert_not_awaited()

    failure = RuntimeError("write failed")
    failed_impl = AsyncMock(side_effect=failure)
    monkeypatch.setattr(module, impl_name, failed_impl)
    failed_db = _tx_db()
    with pytest.raises(RuntimeError, match="write failed") as caught:
        await endpoint(
            "wp-1", sheet=sheet, file=upload, db=failed_db, current_user=object()
        )
    assert caught.value is failure
    failed_db.commit.assert_not_awaited()
    failed_db.rollback.assert_awaited_once()

    route_endpoints = {route.endpoint for route in module.router.routes}
    assert endpoint in route_endpoints
    assert getattr(module, impl_name) not in route_endpoints


_BULK_IMPORTS = [
    ("_d2_import", "app.routers.wp_render_strategies._d2_import_export", "_d2_import_data_impl", "D2-2"),
    ("_d3_import", "app.routers.wp_render_strategies._d3_import_export", "_d3_import_data_impl", "D3-2"),
    ("_d5_import", "app.routers.wp_render_strategies._d5_import_export", "_d5_import_data_impl", "D5-2"),
    ("_d6_import", "app.routers.wp_render_strategies._d6_import_export", "_d6_import_data_impl", "D6-2"),
]


@pytest.mark.parametrize(("adapter_name", "module_name", "impl_name", "sheet"), _BULK_IMPORTS)
async def test_d_bulk_adapter_calls_impl_without_commit(
    monkeypatch: pytest.MonkeyPatch,
    adapter_name: str,
    module_name: str,
    impl_name: str,
    sheet: str,
) -> None:
    from app.services.bulk_tab import _d_cycle_adapters as adapters

    module = importlib.import_module(module_name)
    impl = AsyncMock(return_value={"ok": True, "imported_count": 1, "errors": []})
    monkeypatch.setattr(module, impl_name, impl)
    db = _tx_db()

    result = await getattr(adapters, adapter_name)(
        db, "wp-1", sheet, b"xlsx", "overwrite"
    )

    assert result.status == "success"
    impl.assert_awaited_once()
    kwargs = impl.await_args.kwargs
    assert (kwargs["wp_id"], kwargs["sheet"], kwargs["db"]) == ("wp-1", sheet, db)
    assert kwargs["file"].filename == f"{sheet}.xlsx"
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


_MERGE_CASES = [
    ("app.routers.wp_render_strategies._d2_import_export", "d2_import_aux_balance", "D2", "customerName"),
    ("app.routers.wp_render_strategies._d3_import_export", "d3_import_aux_balance", "D3", "customerName"),
    ("app.routers.wp_render_strategies._d5_import_export", "d5_import_aux_balance", "D5", "itemName"),
    ("app.routers.wp_render_strategies._d6_import_export", "d6_import_aux_balance", "D6", "contractName"),
]


def _install_aux_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.d_cycle_extraction import d_aux_import

    async def aggregate(*_args: Any, **_kwargs: Any) -> Any:
        return d_aux_import.DAuxImportResult(
            [
                AuxEntry("已有单位", 10.0, 2.0, 1.0, 11.0),
                AuxEntry("新增单位", 20.0, 3.0, 2.0, 21.0),
            ],
            "客户",
            "ok",
            ["2203"],
            "BS-046",
            "report_config",
        )

    async def segments(*_args: Any, **_kwargs: Any) -> list[str]:
        return ["within1", "over1"]

    monkeypatch.setattr(d_aux_import, "aggregate_d_cycle_aux", aggregate)
    monkeypatch.setattr(d_aux_import, "resolve_d_cycle_segments", segments)


@pytest.mark.parametrize(("module_name", "endpoint_name", "wp_code", "business_key"), _MERGE_CASES)
async def test_aux_merge_preserves_existing_rows_and_commits_once(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    endpoint_name: str,
    wp_code: str,
    business_key: str,
) -> None:
    _install_aux_sources(monkeypatch)
    module = importlib.import_module(module_name)
    existing = {
        "rowId": "manual-row",
        business_key: "已有单位",
        "manualNote": "人工值不得覆盖",
    }
    db = _WriterDb([existing])

    result = await getattr(module, endpoint_name)(
        "wp-1", db=db, current_user=object()
    )

    assert result["imported_count"] == 1, wp_code
    assert db.captured_params is not None
    merged = json.loads(db.captured_params["remark"])
    assert merged[0] == existing
    assert [row[business_key] for row in merged] == ["已有单位", "新增单位"]
    assert db.captured_params["project_id"] == "proj-1"
    assert db.commits == 1
    assert db.rollbacks == 0
    assert db.flushes == 1


@pytest.mark.parametrize(("module_name", "endpoint_name", "wp_code", "business_key"), _MERGE_CASES)
async def test_aux_writer_failure_rolls_back_without_commit(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    endpoint_name: str,
    wp_code: str,
    business_key: str,
) -> None:
    del wp_code, business_key
    _install_aux_sources(monkeypatch)
    module = importlib.import_module(module_name)
    db = _WriterDb([], fail_insert=True)

    with pytest.raises(RuntimeError, match="injected writer failure"):
        await getattr(module, endpoint_name)(
            "wp-1", db=db, current_user=object()
        )

    assert db.commits == 0
    assert db.rollbacks == 1
    assert db.flushes == 0


async def test_c24_impl_uses_writer_and_http_wrapper_owns_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import _c24_import_export as module

    row = [
        "2025-01-15", 1, "转", "转-001", "结转", "6001", "主营业务收入",
        0, 100, 1, "甲", "乙", "丙",
    ]
    payload = _xlsx(module._HEADERS, row)
    db = _WriterDb([])

    result = await module._c24_import_data_impl("wp-1", _Upload(payload), db)

    assert result == {"ok": True, "imported_count": 1, "errors": []}
    assert db.captured_params is not None
    assert db.captured_params["item_id"] == "C24-journal-entries"
    saved = json.loads(db.captured_params["remark"])
    assert saved[0]["voucherNo"] == "转-001"
    assert saved[0]["credit"] == 100.0
    assert db.commits == 0 and db.rollbacks == 0 and db.flushes == 1

    success_impl = AsyncMock(return_value=result)
    monkeypatch.setattr(module, "_c24_import_data_impl", success_impl)
    success_db = _tx_db()
    upload = _Upload(payload)
    assert await module.c24_import_data("wp-1", upload, success_db, object()) == result
    success_impl.assert_awaited_once_with("wp-1", upload, success_db)
    success_db.commit.assert_awaited_once()
    success_db.rollback.assert_not_awaited()

    failure = RuntimeError("c24 write failed")
    monkeypatch.setattr(module, "_c24_import_data_impl", AsyncMock(side_effect=failure))
    failed_db = _tx_db()
    with pytest.raises(RuntimeError, match="c24 write failed") as caught:
        await module.c24_import_data("wp-1", upload, failed_db, object())
    assert caught.value is failure
    failed_db.commit.assert_not_awaited()
    failed_db.rollback.assert_awaited_once()

    route_endpoints = {route.endpoint for route in module.router.routes}
    assert module.c24_import_data in route_endpoints
    assert module._c24_import_data_impl not in route_endpoints


async def test_d2_disclosure_impl_passes_one_writer_scope_without_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import _d2_import_export as module

    workbook = object()
    scope = object()
    factory = AsyncMock(return_value=scope)
    importer = AsyncMock(return_value={"data": {"rowCount": 1}})
    monkeypatch.setattr(module, "load_workbook", lambda *_args, **_kwargs: workbook)
    monkeypatch.setattr(module.ChecklistResponseWriter, "for_workpaper", factory)
    monkeypatch.setattr(module, "_import_disclosure_data", importer)
    db = _tx_db()

    result = await module._d2_import_data_impl(
        "wp-1",
        "D2-disc-listed",
        _Upload(b"xlsx"),
        db,
    )

    assert result == {"data": {"rowCount": 1}}
    factory.assert_awaited_once_with(db, "wp-1")
    importer.assert_awaited_once_with(
        "wp-1", "D2-disc-listed", workbook, db, scope
    )
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


async def test_c24_bulk_registry_uses_impl_without_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import _c24_import_export as module
    from app.services.bulk_tab import _kfgh_cycle_adapters as adapters
    from app.services.bulk_tab.single_tab_adapter import IE_ADAPTER_REGISTRY

    result_payload = {"ok": True, "imported_count": 1, "errors": []}
    impl = AsyncMock(return_value=result_payload)
    monkeypatch.setattr(module, "_c24_import_data_impl", impl)
    db = _tx_db()
    adapter = IE_ADAPTER_REGISTRY["c24-journal"].import_fn

    assert adapter is adapters._c24_import
    result = await adapter(db, "wp-1", "c24-journal", b"xlsx", "overwrite")

    assert result.status == "success"
    impl.assert_awaited_once()
    kwargs = impl.await_args.kwargs
    assert (kwargs["wp_id"], kwargs["db"]) == ("wp-1", db)
    assert kwargs["file"].filename == "c24-journal.xlsx"
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()
