from __future__ import annotations

import importlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from openpyxl import Workbook

pytestmark = pytest.mark.asyncio


class _Upload:
    def __init__(self, content: bytes, filename: str = "import.xlsx") -> None:
        self._content = content
        self.filename = filename

    async def read(self) -> bytes:
        return self._content


class _DbSpy:
    def __init__(self, *, fail_commit: bool = False) -> None:
        self.fail_commit = fail_commit
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    async def flush(self) -> None:
        self.flushes += 1

    async def commit(self) -> None:
        self.commits += 1
        if self.fail_commit:
            raise RuntimeError("injected commit failure")

    async def rollback(self) -> None:
        self.rollbacks += 1


class _ScopeSpy:
    def __init__(self, project_id: UUID, *, fail_on_upsert: int | None = None) -> None:
        self.project_id = project_id
        self.fail_on_upsert = fail_on_upsert
        self.upserts: list[tuple[str, dict[str, Any]]] = []

    async def upsert(self, item_id: str, **fields: Any) -> None:
        self.upserts.append((item_id, fields))
        if self.fail_on_upsert == len(self.upserts):
            raise RuntimeError("injected writer failure")


class _WriterFactorySpy:
    def __init__(self, scope: _ScopeSpy) -> None:
        self.scope = scope
        self.calls: list[tuple[Any, Any, dict[str, Any]]] = []

    async def for_workpaper(self, db: Any, wp_id: Any, **kwargs: Any) -> _ScopeSpy:
        self.calls.append((db, wp_id, kwargs))
        return self.scope


def _install_writer(
    monkeypatch: pytest.MonkeyPatch,
    module: Any,
    *,
    fail_on_upsert: int | None = None,
) -> tuple[_WriterFactorySpy, _ScopeSpy]:
    scope = _ScopeSpy(uuid4(), fail_on_upsert=fail_on_upsert)
    factory = _WriterFactorySpy(scope)
    monkeypatch.setattr(module, "ChecklistResponseWriter", factory)
    return factory, scope


def _xlsx(sheets: list[tuple[str, list[str], list[list[Any]]]]) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)  # type: ignore[arg-type]
    for title, headers, rows in sheets:
        worksheet = workbook.create_sheet(title=title[:31])
        worksheet.append(headers)
        for row in rows:
            worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _configured_sheet(module: Any, key: str, marker: str) -> tuple[str, list[str], list[list[Any]]]:
    configs = {
        **module._SHEET_CONFIGS,
        **getattr(module, "_SINGLE_SHEET_CONFIGS", {}),
    }
    config = configs[key]
    row = [marker, *range(1, len(config["headers"]))]
    return config["title"], config["headers"], [row]


@pytest.mark.parametrize(
    ("module_name", "route_name", "sheet", "expected_item", "expected_field"),
    [
        (
            "app.routers.l1_short_term_loans",
            "l1_import_data",
            "L1-2",
            "L1-detail-rows",
            "bankName",
        ),
        (
            "app.routers.l2_interest_payable",
            "l2_import_data",
            None,
            "L2-detail-rows",
            "sourceCategory",
        ),
    ],
)
async def test_l1_l2_routes_use_writer_and_commit_once(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    route_name: str,
    sheet: str | None,
    expected_item: str,
    expected_field: str,
) -> None:
    module = importlib.import_module(module_name)
    factory, scope = _install_writer(monkeypatch, module)
    db = _DbSpy()
    headers = module._SHEET_HEADERS[sheet] if sheet else module._HEADERS

    result = await getattr(module, route_name)(
        str(uuid4()),
        sheet=sheet,
        file=_Upload(_xlsx([(sheet or "L2-2", headers, [["标记值", *range(1, len(headers))]])])),
        db=db,
        current_user=SimpleNamespace(id=uuid4()),
    )

    assert result["row_count"] == 1
    assert len(factory.calls) == 1
    assert len(scope.upserts) == 1
    item_id, fields = scope.upserts[0]
    assert item_id == expected_item
    assert json.loads(fields["remark"])[0][expected_field] == "标记值"
    assert db.commits == 1
    assert db.rollbacks == 0


@pytest.mark.parametrize(
    ("module_name", "route_name", "sheet"),
    [
        ("app.routers.l1_short_term_loans", "l1_import_data", "L1-2"),
        ("app.routers.l2_interest_payable", "l2_import_data", None),
    ],
)
@pytest.mark.parametrize("failure", ["writer", "commit"])
async def test_l1_l2_routes_roll_back_writer_and_commit_failures(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    route_name: str,
    sheet: str | None,
    failure: str,
) -> None:
    module = importlib.import_module(module_name)
    _install_writer(
        monkeypatch,
        module,
        fail_on_upsert=1 if failure == "writer" else None,
    )
    db = _DbSpy(fail_commit=failure == "commit")
    headers = module._SHEET_HEADERS[sheet] if sheet else module._HEADERS

    with pytest.raises(RuntimeError, match=f"injected {failure} failure"):
        await getattr(module, route_name)(
            str(uuid4()),
            sheet=sheet,
            file=_Upload(_xlsx([(sheet or "L2-2", headers, [["标记值", *range(1, len(headers))]])])),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )

    assert db.commits == (1 if failure == "commit" else 0)
    assert db.rollbacks == 1


async def test_l4_three_items_share_one_writer_scope_and_service_does_not_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import l4_bonds_payable_service as service

    factory, scope = _install_writer(monkeypatch, service)
    db = _DbSpy()
    content = _xlsx(
        [
            _configured_sheet(service, "L4-6", "债券甲"),
            _configured_sheet(service, "L4-7", "债券甲"),
            _configured_sheet(service, "L4-2-基础", "债券甲"),
        ]
    )

    result = await service.import_data(str(uuid4()), content, db)

    assert result["imported_counts"]["L4-2-merged"] == 1
    assert len(factory.calls) == 1
    assert {item_id for item_id, _fields in scope.upserts} == {
        "L4-initial-measure-rows",
        "L4-schedule-rows",
        "L4-detail-rows",
    }
    detail_fields = next(
        fields for item_id, fields in scope.upserts if item_id == "L4-detail-rows"
    )
    assert json.loads(detail_fields["remark"])[0]["bondName"] == "债券甲"
    assert db.flushes == 1
    assert db.commits == 0
    assert db.rollbacks == 0


async def test_l4_third_writer_failure_rolls_back_without_false_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import l4_bonds_payable as router_module
    from app.services import l4_bonds_payable_service as service

    factory, scope = _install_writer(monkeypatch, service, fail_on_upsert=3)
    db = _DbSpy()
    content = _xlsx(
        [
            _configured_sheet(service, "L4-6", "债券甲"),
            _configured_sheet(service, "L4-7", "债券甲"),
            _configured_sheet(service, "L4-2-基础", "债券甲"),
        ]
    )

    with pytest.raises(RuntimeError, match="injected writer failure"):
        await router_module.l4_import_data(
            str(uuid4()),
            file=_Upload(content),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )

    assert len(factory.calls) == 1
    assert len(scope.upserts) == 3
    assert db.commits == 0
    assert db.rollbacks == 1


@pytest.mark.parametrize(
    ("module_name", "sheet_key", "item_prefix"),
    [
        ("app.services.l5_long_term_payables_service", "L5-2", "L5"),
        ("app.services.l7_other_noncurrent_liabilities_service", "L7-1", "L7"),
        ("app.services.l8_financial_expenses_service", "L8-1", "L8"),
    ],
)
async def test_l_services_use_writer_once_and_never_commit(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    sheet_key: str,
    item_prefix: str,
) -> None:
    module = importlib.import_module(module_name)
    factory, scope = _install_writer(monkeypatch, module)
    db = _DbSpy()
    marker = f"{item_prefix}标记"

    result = await module.import_data(
        str(uuid4()),
        _xlsx([_configured_sheet(module, sheet_key, marker)]),
        db,
    )

    assert len(factory.calls) == 1
    assert len(scope.upserts) == 1
    item_id, fields = scope.upserts[0]
    assert item_id == f"{item_prefix}-{sheet_key}-rows"
    first_field = module._SHEET_CONFIGS[sheet_key]["fields"][0]
    assert json.loads(fields["remark"])[0][first_field] == marker
    assert sum(result.get(key, 0) for key in ("total_rows", "imported_count")) == 1
    assert db.flushes == 1
    assert db.commits == 0
    assert db.rollbacks == 0


async def test_both_l6_implementations_are_reachable_and_keep_transaction_owners(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import l6_special_payables as router_module
    from app.services import l6_special_payables_service as service_module

    router_factory, router_scope = _install_writer(monkeypatch, router_module)
    service_factory, service_scope = _install_writer(monkeypatch, service_module)
    router_db = _DbSpy()
    service_db = _DbSpy()

    router_result = await router_module.l6_import_data(
        str(uuid4()),
        sheet="L6-2",
        file=_Upload(_xlsx([_configured_sheet(router_module, "L6-2", "专项甲")])),
        db=router_db,
        current_user=SimpleNamespace(id=uuid4()),
    )
    service_result = await service_module.import_data(
        str(uuid4()),
        _xlsx([_configured_sheet(service_module, "L6-2", "专项甲")]),
        service_db,
        sheet="L6-2",
    )

    assert router_result["imported_count"] == service_result["imported_count"] == 1
    assert len(router_factory.calls) == len(service_factory.calls) == 1
    assert router_scope.upserts[0][0] == service_scope.upserts[0][0] == "L6-L6-2-rows"
    router_row = json.loads(router_scope.upserts[0][1]["remark"])[0]
    service_row = json.loads(service_scope.upserts[0][1]["remark"])[0]
    router_fields = router_module._SHEET_CONFIGS["L6-2"]["fields"]
    service_fields = service_module._SHEET_CONFIGS["L6-2"]["fields"]
    assert set(router_row) == {"rowId", *router_fields}
    assert set(service_row) == {"rowId", *service_fields}
    assert router_row[router_fields[0]] == "专项甲"
    assert service_row[service_fields[0]] == "专项甲"
    assert router_db.commits == 1
    assert router_db.rollbacks == 0
    assert service_db.commits == 0
    assert service_db.rollbacks == 0


@pytest.mark.parametrize("failure", ["writer", "commit"])
async def test_live_l6_route_rolls_back_without_false_success(
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    from app.routers import l6_special_payables as module

    _install_writer(
        monkeypatch,
        module,
        fail_on_upsert=1 if failure == "writer" else None,
    )
    db = _DbSpy(fail_commit=failure == "commit")
    content = _xlsx([_configured_sheet(module, "L6-2", "专项甲")])

    with pytest.raises(RuntimeError, match=f"injected {failure} failure"):
        await module.l6_import_data(
            str(uuid4()),
            sheet="L6-2",
            file=_Upload(content),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )

    assert db.commits == (1 if failure == "commit" else 0)
    assert db.rollbacks == 1


async def _call_service_router(
    module: Any,
    route_name: str,
    db: _DbSpy,
    *,
    has_sheet: bool,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "file": _Upload(b"workbook-bytes"),
        "db": db,
        "current_user": SimpleNamespace(id=uuid4()),
    }
    if has_sheet:
        kwargs["sheet"] = None
    return await getattr(module, route_name)(str(uuid4()), **kwargs)


@pytest.mark.parametrize(
    ("module_name", "route_name", "has_sheet"),
    [
        ("app.routers.l4_bonds_payable", "l4_import_data", False),
        ("app.routers.l5_long_term_payables", "l5_import_data", True),
        (
            "app.routers.l7_other_noncurrent_liabilities",
            "l7_import_data",
            True,
        ),
        ("app.routers.l8_financial_expenses", "l8_import_data", True),
    ],
)
@pytest.mark.parametrize("failure", [None, "service", "commit"])
async def test_service_routers_own_single_commit_and_failure_rollback(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    route_name: str,
    has_sheet: bool,
    failure: str | None,
) -> None:
    module = importlib.import_module(module_name)

    async def fake_import_data(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        if failure == "service":
            raise RuntimeError("injected service failure")
        return {"imported_count": 1}

    monkeypatch.setattr(module, "import_data", fake_import_data)
    db = _DbSpy(fail_commit=failure == "commit")

    if failure is None:
        assert await _call_service_router(
            module,
            route_name,
            db,
            has_sheet=has_sheet,
        ) == {"imported_count": 1}
        assert db.commits == 1
        assert db.rollbacks == 0
        return

    with pytest.raises(RuntimeError, match=f"injected {failure} failure"):
        await _call_service_router(module, route_name, db, has_sheet=has_sheet)
    assert db.commits == (1 if failure == "commit" else 0)
    assert db.rollbacks == 1


async def test_task5_target_files_have_no_legacy_checklist_insert() -> None:
    root = Path(__file__).resolve().parents[2]
    targets = [
        "backend/app/routers/l1_short_term_loans.py",
        "backend/app/routers/l2_interest_payable.py",
        "backend/app/routers/l6_special_payables.py",
        "backend/app/services/l4_bonds_payable_service.py",
        "backend/app/services/l5_long_term_payables_service.py",
        "backend/app/services/l6_special_payables_service.py",
        "backend/app/services/l7_other_noncurrent_liabilities_service.py",
        "backend/app/services/l8_financial_expenses_service.py",
    ]

    leftovers = [
        path
        for path in targets
        if "INSERT INTO checklist_responses" in (root / path).read_text(encoding="utf-8")
    ]
    assert leftovers == []


@pytest.mark.parametrize(
    ("router_name", "route_name", "service_name", "sheet_key"),
    [
        (
            "app.routers.l5_long_term_payables",
            "l5_import_data",
            "app.services.l5_long_term_payables_service",
            "L5-2",
        ),
        (
            "app.routers.l7_other_noncurrent_liabilities",
            "l7_import_data",
            "app.services.l7_other_noncurrent_liabilities_service",
            "L7-1",
        ),
        (
            "app.routers.l8_financial_expenses",
            "l8_import_data",
            "app.services.l8_financial_expenses_service",
            "L8-1",
        ),
    ],
)
async def test_service_routes_roll_back_actual_writer_failure(
    monkeypatch: pytest.MonkeyPatch,
    router_name: str,
    route_name: str,
    service_name: str,
    sheet_key: str,
) -> None:
    router_module = importlib.import_module(router_name)
    service_module = importlib.import_module(service_name)
    _install_writer(monkeypatch, service_module, fail_on_upsert=1)
    db = _DbSpy()
    content = _xlsx([_configured_sheet(service_module, sheet_key, "失败标记")])

    with pytest.raises(RuntimeError, match="injected writer failure"):
        await getattr(router_module, route_name)(
            str(uuid4()),
            sheet=sheet_key,
            file=_Upload(content),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )

    assert db.commits == 0
    assert db.rollbacks == 1
