from __future__ import annotations

import ast
import importlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook

pytestmark = pytest.mark.asyncio


class _Upload:
    def __init__(self, content: bytes) -> None:
        self._content = content
        self.filename = "import.xlsx"

    async def read(self) -> bytes:
        return self._content


class _DbSpy:
    def __init__(self, *, fail_commit: bool = False) -> None:
        self.fail_commit = fail_commit
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1
        if self.fail_commit:
            raise RuntimeError("injected commit failure")

    async def rollback(self) -> None:
        self.rollbacks += 1

    async def execute(self, _statement: Any, _params: Any = None) -> "_Result":
        # M10 导入先读已有明细再整体替换；这里没有已有明细。
        return _Result([])


class _ScopeSpy:
    def __init__(self, *, fail_on_upsert: int | None = None) -> None:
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


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def fetchall(self) -> list[Any]:
        return self._rows

    def mappings(self) -> "_Result":
        return self

    def all(self) -> list[Any]:
        return self._rows


class _ReadDb:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows
        self.sql: list[str] = []

    async def execute(self, statement: Any, _params: Any = None) -> _Result:
        self.sql.append(str(statement))
        return _Result(self.rows)


def _install_writer(
    monkeypatch: pytest.MonkeyPatch,
    module: Any,
    *,
    fail_on_upsert: int | None = None,
) -> tuple[_WriterFactorySpy, _ScopeSpy]:
    scope = _ScopeSpy(fail_on_upsert=fail_on_upsert)
    factory = _WriterFactorySpy(scope)
    monkeypatch.setattr(module, "ChecklistResponseWriter", factory)
    return factory, scope


def _xlsx(title: str, headers: list[Any], row: list[Any]) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet.title = title[:31]
    worksheet.append(headers)
    worksheet.append(row)
    worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _service_case(module: Any, sheet: str) -> tuple[bytes, str, str, str | None, set[str]]:
    marker = "任务6标记"
    name = module.__name__
    if name.endswith("m1_dividends_payable_service"):
        fields = module._get_field_mapping(sheet)
        content = _xlsx(sheet, fields, [marker, *([None] * (len(fields) - 1))])
        return content, f"{sheet}-001-{fields[0]}", "remark", None, set()
    if name.endswith("m2_paid_in_capital_service"):
        fields = module._get_field_mapping(sheet)
        content = _xlsx(sheet, fields, [marker, *([None] * (len(fields) - 1))])
        return content, f"{sheet}-001-{fields[0]}", "remark", None, set()
    if name.endswith("m6_retained_earnings_service"):
        # 导入写页面形态（与 useM6Detail 同一契约）：一行一个 JSON 条目
        from app.services.m6_detail_rows import STORED_FIELDS

        content = _xlsx(
            module._SHEET_CONFIGS[sheet]["title"],
            module._SHEET_CONFIGS[sheet]["headers"],
            [marker, 1, 2, 3, "索", "备", "来源"],
        )
        return content, "M6-2-row-1-data", "remark", "itemName", set(STORED_FIELDS)
    if name.endswith("m3_treasury_stock_service"):
        from app.services.m3_detail_rows import STORED_FIELDS

        headers = module._SHEET_CONFIGS[sheet]["headers"]
        content = _xlsx(module._SHEET_CONFIGS[sheet]["title"], headers, [marker, *([None] * (len(headers) - 1))])
        return content, "M3-M3-2-row-1-data", "remark", "category", set(STORED_FIELDS)
    if name.endswith("m4_capital_reserve_service"):
        from app.services.m4_detail_rows import STORED_FIELDS

        headers = module._SHEET_CONFIGS[sheet]["headers"]
        content = _xlsx(module._SHEET_CONFIGS[sheet]["title"], headers, [marker, *([None] * (len(headers) - 1))])
        return content, "M4-2-row-1-data", "remark", "sourceName", set(STORED_FIELDS)
    if name.endswith("m5_surplus_reserve_service"):
        from app.services.m5_detail_rows import STORED_FIELDS

        headers = module._SHEET_CONFIGS[sheet]["headers"]
        content = _xlsx(module._SHEET_CONFIGS[sheet]["title"], headers, [marker, *([None] * (len(headers) - 1))])
        return content, "M5-2-row-1-data", "remark", "itemName", set(STORED_FIELDS)
    if name.endswith("m10_other_equity_instruments_service"):
        # spec writer-bulk-m10-review-followups R4：导入只写页面形态（与 useM10Detail 同一契约）
        from app.services.m10_detail_rows import STORED_FIELDS

        row = [1, marker, "永续债", "2026-01-01", "无到期", 1000, "5%", 100, 200, 0, 10, 300, "权益工具", "保留备注"]
        content = _xlsx(sheet, module._M10_2_HEADERS, row)
        return content, "M10-2-row-1-data", "remark", "instrumentName", set(STORED_FIELDS)

    config = module._SHEET_CONFIGS[sheet]
    headers = config["headers"]
    fields = config["fields"]
    content = _xlsx(config["title"], headers, [marker, *([None] * (len(headers) - 1))])
    prefix = module.__name__.rsplit(".", 1)[-1].split("_", 1)[0].upper()
    if prefix == "M8":
        # M8-2 导入写页面形态（与 useM8Detail 同一契约）：下标从 0 起、camelCase JSON
        from app.services.m8_detail_rows import STORED_FIELDS

        item_id = "M8-2-row-0-data"
        payload_column = "remark"
        return content, item_id, payload_column, "itemName", set(STORED_FIELDS)
    else:
        item_id = f"{prefix}-{sheet.split('-')[1]}-row-1"
        payload_column = "conclusion"
    return content, item_id, payload_column, fields[0], set(fields)


_SERVICE_CASES = [
    ("app.services.m1_dividends_payable_service", "M1-2"),
    ("app.services.m2_paid_in_capital_service", "M2-4"),
    ("app.services.m3_treasury_stock_service", "M3-2"),
    ("app.services.m4_capital_reserve_service", "M4-2"),
    ("app.services.m5_surplus_reserve_service", "M5-2"),
    ("app.services.m6_retained_earnings_service", "M6-2"),
    ("app.services.m8_general_risk_reserve_service", "M8-2"),
    ("app.services.m10_other_equity_instruments_service", "M10-2"),
]


@pytest.mark.parametrize(("module_name", "sheet"), _SERVICE_CASES)
async def test_eight_services_execute_real_import_branch_with_one_scope(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    sheet: str,
) -> None:
    module = importlib.import_module(module_name)
    factory, scope = _install_writer(monkeypatch, module)
    db = _DbSpy()
    content, expected_item, payload_column, marker_field, expected_keys = _service_case(module, sheet)

    kwargs = {} if sheet == "M1-2" else {"sheet": sheet}
    result = await module.import_data(str(uuid4()), content, db, **kwargs)

    is_m10 = module_name.endswith("m10_other_equity_instruments_service")
    clears_conclusion = is_m10 or module_name.endswith((
        "m3_treasury_stock_service",
        "m4_capital_reserve_service",
        "m5_surplus_reserve_service",
    ))
    assert result["imported_count"] == 2
    assert len(factory.calls) == 1
    assert len(scope.upserts) == 2
    assert scope.upserts[0][0] == expected_item
    # 页面形态显式清空 conclusion，保证条目只有一种存储列
    assert set(scope.upserts[0][1]) == ({payload_column, "conclusion"} if clears_conclusion else {payload_column})
    if clears_conclusion:
        assert scope.upserts[0][1]["conclusion"] is None
    payload = scope.upserts[0][1][payload_column]
    if marker_field is None:
        assert payload == "任务6标记"
    else:
        row_data = json.loads(payload)
        assert row_data[marker_field] == "任务6标记"
        assert set(row_data) == expected_keys
        if module_name.endswith("m10_other_equity_instruments_service"):
            assert row_data["remark"] == "保留备注"
    assert db.commits == 0
    assert db.rollbacks == 0


_ROUTER_CASES = [
    ("app.routers.m1_dividends_payable", "m1_import_data", "app.services.m1_dividends_payable_service"),
    ("app.routers.m2_paid_in_capital", "m2_import_data", "app.services.m2_paid_in_capital_service"),
    ("app.routers.m3_treasury_stock", "m3_import_data", "app.services.m3_treasury_stock_service"),
    ("app.routers.m4_capital_reserve", "m4_import_data", "app.services.m4_capital_reserve_service"),
    ("app.routers.m5_surplus_reserve", "m5_import_data", "app.services.m5_surplus_reserve_service"),
    ("app.routers.m6_retained_earnings", "m6_import_data", "app.services.m6_retained_earnings_service"),
    ("app.routers.m8_general_risk_reserve", "m8_import_data", "app.services.m8_general_risk_reserve_service"),
    ("app.routers.m10_other_equity_instruments", "m10_import_data", "app.services.m10_other_equity_instruments_service"),
]


def _patch_import_target(router_module: Any, service_name: str) -> Any:
    if hasattr(router_module, "import_data"):
        return router_module
    return importlib.import_module(service_name)


async def _call_router(router_module: Any, route_name: str, db: _DbSpy) -> dict[str, Any]:
    return await getattr(router_module, route_name)(
        str(uuid4()),
        sheet=None,
        file=_Upload(b"xlsx-placeholder"),
        db=db,
        current_user=SimpleNamespace(id=uuid4()),
    )


@pytest.mark.parametrize(("router_name", "route_name", "service_name"), _ROUTER_CASES)
async def test_eight_routers_are_commit_owner(
    monkeypatch: pytest.MonkeyPatch,
    router_name: str,
    route_name: str,
    service_name: str,
) -> None:
    router_module = importlib.import_module(router_name)
    target = _patch_import_target(router_module, service_name)

    async def fake_import(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"imported_count": 1, "warnings": []}

    monkeypatch.setattr(target, "import_data", fake_import)
    db = _DbSpy()
    assert (await _call_router(router_module, route_name, db))["imported_count"] == 1
    assert db.commits == 1
    assert db.rollbacks == 0


@pytest.mark.parametrize(("router_name", "route_name", "service_name"), _ROUTER_CASES)
@pytest.mark.parametrize("failure", ["service", "commit"])
async def test_eight_routers_roll_back_service_and_commit_failures(
    monkeypatch: pytest.MonkeyPatch,
    router_name: str,
    route_name: str,
    service_name: str,
    failure: str,
) -> None:
    router_module = importlib.import_module(router_name)
    target = _patch_import_target(router_module, service_name)

    async def fake_import(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        if failure == "service":
            raise RuntimeError("injected service failure")
        return {"imported_count": 1, "warnings": []}

    monkeypatch.setattr(target, "import_data", fake_import)
    db = _DbSpy(fail_commit=failure == "commit")
    with pytest.raises(RuntimeError, match=f"injected {failure} failure"):
        await _call_router(router_module, route_name, db)
    assert db.commits == (1 if failure == "commit" else 0)
    assert db.rollbacks == 1


async def test_value_error_rolls_back_and_keeps_http_400(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import m8_general_risk_reserve as router_module
    from app.services import m8_general_risk_reserve_service as service_module

    async def bad_import(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ValueError("损坏的模板")

    monkeypatch.setattr(service_module, "import_data", bad_import)
    db = _DbSpy()
    with pytest.raises(HTTPException) as exc_info:
        await _call_router(router_module, "m8_import_data", db)
    assert exc_info.value.status_code == 400
    assert db.commits == 0
    assert db.rollbacks == 1


def _cell_rows(prefix: str, values: dict[str, Any]) -> list[Any]:
    return [
        SimpleNamespace(item_id=f"{prefix}-{field}", value=str(value))
        for field, value in values.items()
    ]


async def test_m1_calculation_and_export_read_remark_alias() -> None:
    from app.services import m1_dividends_payable_service as service

    rows = _cell_rows(
        "M1-4-001",
        {"shareholder": "股东甲", "currency": "USD", "original_amount": 10, "rate": 7, "booked": 60},
    )
    db = _ReadDb(rows)
    calculation = await service.calc_fx_conversion(db, "project", "wp")
    exported = await service.export_data("wp", db)
    workbook = load_workbook(exported, data_only=True)

    assert calculation["items"][0]["converted"] == 70
    assert calculation["items"][0]["fx_diff"] == 10
    assert workbook["M1-4 外币汇率"].cell(2, 1).value == "股东甲"
    assert len(db.sql) == 2
    assert all("remark AS value" in sql for sql in db.sql)


async def test_m2_calculation_and_export_read_remark_alias() -> None:
    from app.services import m2_paid_in_capital_service as service

    rows = _cell_rows(
        "M2-4-001",
        {"investor": "投资人甲", "currency": "USD", "original_amount": 10, "rate": 7, "booked": 60},
    )
    db = _ReadDb(rows)
    calculation = await service.calc_fx_batch(db, "wp")
    exported = await service.export_data("wp", db, sheet="M2-4")
    workbook = load_workbook(exported, data_only=True)

    assert calculation["items"][0]["converted"] == 70
    assert calculation["items"][0]["fx_diff"] == 10
    assert workbook["M2-4 外币投资汇率"].cell(2, 1).value == "投资人甲"
    assert len(db.sql) == 2
    assert all("remark AS value" in sql for sql in db.sql)


async def test_m6_loader_and_export_read_remark_alias() -> None:
    from app.services import m6_retained_earnings_service as service

    header = service._SHEET_CONFIGS["M6-2"]["headers"][0]
    rows = [SimpleNamespace(item_id="M6-2-row-1-data", value='{"itemName": "结转项目甲", "unadjustedAmount": 5}')]
    db = _ReadDb(rows)
    loaded = await service._load_responses("wp", db)
    exported = await service.export_data("wp", db, sheet="M6-2")
    workbook = load_workbook(exported, data_only=True)

    assert loaded["M6-2-row-1-data"] == {"value": '{"itemName": "结转项目甲", "unadjustedAmount": 5}'}
    sheet = workbook[service._SHEET_CONFIGS["M6-2"]["title"]]
    assert sheet.cell(2, 1).value == "结转项目甲"
    assert sheet.cell(2, 2).value == 5
    assert len(db.sql) == 2
    assert all("remark AS value" in sql for sql in db.sql)


@pytest.mark.parametrize(
    "module_name",
    [
        "app.services.m4_capital_reserve_service",
        "app.services.m5_surplus_reserve_service",
    ],
)
async def test_m4_m5_loaders_only_require_real_columns(module_name: str) -> None:
    module = importlib.import_module(module_name)
    db = _ReadDb([SimpleNamespace(item_id="row-1", remark=None, conclusion='{"name":"甲"}')])

    loaded = await module._load_responses("wp", db)

    assert loaded == {"row-1": {"remark": None, "conclusion": '{"name":"甲"}'}}
    normalized = db.sql[0].lower()
    assert "select item_id, remark, conclusion" in normalized
    assert "status" not in normalized
    assert "evidence" not in normalized


async def test_m10_export_and_classification_only_require_real_columns() -> None:
    from app.services import m10_other_equity_instruments_service as service

    payload = json.dumps(
        {
            "instrument_name": "永续债甲",
            "instrument_type": "永续债",
            "amount": 100,
            "equity_part": 80,
            "has_contractual_obligation": True,
            "period_end": 100,
        },
        ensure_ascii=False,
    )
    detail_db = _ReadDb([SimpleNamespace(item_id="M10-2-row-0001", remark=None, conclusion=payload)])
    classification_db = _ReadDb([SimpleNamespace(item_id="M10-4-classification-0001", conclusion=payload)])

    exported = await service.export_data("wp", detail_db, sheet="M10-2")
    details = await service.get_classification_detail("wp", classification_db)
    workbook = load_workbook(exported, data_only=True)

    assert workbook["M10-2"].cell(2, 2).value == "永续债甲"
    assert details[0]["instrument_name"] == "永续债甲"
    assert details[0]["liability_part"] == 20
    assert [sql.lower().split(" from ")[0] for sql in detail_db.sql] == ["select item_id, remark, conclusion"]
    assert [sql.lower().split(" from ")[0] for sql in classification_db.sql] == ["select item_id, conclusion"]
    for sql in detail_db.sql + classification_db.sql:
        assert "status" not in sql.lower() and "evidence" not in sql.lower()


def _text_sql_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    sql: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr != "text":
            continue
        value = node.args[0]
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            if "checklist_responses" in value.value.lower():
                sql.append(value.value)
    return sql


async def test_task6_target_sql_has_no_bare_insert_or_ghost_columns() -> None:
    root = Path(__file__).resolve().parents[2]
    relative_paths = [
        "backend/app/services/m1_dividends_payable_service.py",
        "backend/app/services/m2_paid_in_capital_service.py",
        "backend/app/services/m3_treasury_stock_service.py",
        "backend/app/services/m4_capital_reserve_service.py",
        "backend/app/services/m5_surplus_reserve_service.py",
        "backend/app/services/m6_retained_earnings_service.py",
        "backend/app/services/m8_general_risk_reserve_service.py",
        "backend/app/services/m10_other_equity_instruments_service.py",
    ]
    sources = {relative: (root / relative).read_text(encoding="utf-8") for relative in relative_paths}
    assert [relative for relative, source in sources.items() if "INSERT INTO checklist_responses" in source] == []

    for relative in relative_paths:
        statements = _text_sql_literals(root / relative)
        assert statements, f"{relative} 应保留至少一条 checklist_responses 读取 SQL"
        lowered = "\n".join(statements).lower()
        if "/m1_" in relative or "/m2_" in relative or "/m6_" in relative:
            without_compat_alias = lowered.replace("remark as value", "remark")
            assert "value" not in without_compat_alias, relative
        if "/m4_" in relative or "/m5_" in relative or "/m10_" in relative:
            assert "status" not in lowered, relative
            assert "evidence" not in lowered, relative


async def test_m4_actual_writer_failure_reaches_router_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import m4_capital_reserve as router_module
    from app.services import m4_capital_reserve_service as service_module

    _install_writer(monkeypatch, service_module, fail_on_upsert=1)
    content, *_rest = _service_case(service_module, "M4-2")
    db = _DbSpy()

    with pytest.raises(RuntimeError, match="injected writer failure"):
        await router_module.m4_import_data(
            str(uuid4()),
            sheet="M4-2",
            file=_Upload(content),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )
    assert db.commits == 0
    assert db.rollbacks == 1


async def test_remaining_m1_m2_calculation_paths_read_remark_alias() -> None:
    from app.services import m1_dividends_payable_service as m1
    from app.services import m2_paid_in_capital_service as m2

    m1_db = _ReadDb(
        _cell_rows(
            "M1-5-001",
            {"shareholder": "股东甲", "distributable_profit": 100, "ratio": 0.1, "booked_dividend": 8},
        )
    )
    dividend = await m1.calc_dividend_estimation(m1_db, "project", "wp")
    assert dividend["items"][0]["estimated_dividend"] == 10
    assert dividend["total_diff"] == 2
    assert "remark AS value" in m1_db.sql[0]

    m2_rows = _cell_rows(
        "M2-5-001",
        {"investor": "投资人甲", "subscribed": 100, "paid": 80, "verified": 70},
    )
    m2_db = _ReadDb(m2_rows)
    summary = await m2.summarize_by_investor("wp", m2_db)
    verification = await m2.calc_verify_batch(m2_db, "wp")
    assert summary["investors"][0]["paid_in_rate"] == 0.8
    assert verification["items"][0]["verify_diff"] == 10
    assert len(m2_db.sql) == 2
    assert all("remark AS value" in sql for sql in m2_db.sql)
