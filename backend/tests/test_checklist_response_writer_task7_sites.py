"""任务 7：N/S/G 十个 checklist 响应写入点的共享 writer 接线测试。"""
from __future__ import annotations

import inspect
import io
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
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
    def __init__(
        self,
        order: list[str] | None = None,
        *,
        fail_on_delete: bool = False,
        fail_on_commit: bool = False,
    ) -> None:
        self.order = order if order is not None else []
        self.fail_on_delete = fail_on_delete
        self.fail_on_commit = fail_on_commit
        self.execute_calls: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        sql = " ".join(str(statement).split()).lower()
        self.execute_calls.append((sql, dict(params or {})))
        is_delete = sql.startswith("delete from checklist_responses")
        self.order.append("delete" if is_delete else "execute")
        if is_delete and self.fail_on_delete:
            raise RuntimeError("injected delete failure")
        return SimpleNamespace()

    async def flush(self) -> None:
        self.flushes += 1
        self.order.append("flush")

    async def commit(self) -> None:
        self.commits += 1
        self.order.append("commit")
        if self.fail_on_commit:
            raise RuntimeError("injected commit failure")

    async def rollback(self) -> None:
        self.rollbacks += 1
        self.order.append("rollback")


class _ScopeSpy:
    def __init__(
        self,
        project_id: UUID,
        order: list[str],
        *,
        fail_on_upsert: int | None = None,
    ) -> None:
        self.project_id = project_id
        self.order = order
        self.fail_on_upsert = fail_on_upsert
        self.db: Any | None = None
        self.upserts: list[tuple[str, dict[str, Any]]] = []

    async def upsert(self, item_id: str, **fields: Any) -> None:
        self.upserts.append((item_id, fields))
        self.order.append(f"upsert:{item_id}")
        if self.fail_on_upsert == len(self.upserts):
            raise RuntimeError("injected writer failure")


class _WriterFactorySpy:
    def __init__(self, scope: _ScopeSpy, order: list[str]) -> None:
        self.scope = scope
        self.order = order
        self.calls: list[tuple[Any, Any, dict[str, Any]]] = []

    async def for_workpaper(self, db: Any, wp_id: Any, **kwargs: Any) -> _ScopeSpy:
        self.calls.append((db, wp_id, kwargs))
        self.order.append("scope")
        self.scope.db = db
        expected = kwargs.get("expected_project_id")
        if expected is not None and UUID(str(expected)) != self.scope.project_id:
            raise ValueError("injected project mismatch")
        return self.scope


def _install_writer(
    monkeypatch: pytest.MonkeyPatch,
    module: Any,
    *,
    order: list[str] | None = None,
    project_id: UUID | None = None,
    fail_on_upsert: int | None = None,
) -> tuple[_WriterFactorySpy, _ScopeSpy, list[str]]:
    call_order = order if order is not None else []
    scope = _ScopeSpy(
        project_id or uuid4(),
        call_order,
        fail_on_upsert=fail_on_upsert,
    )
    factory = _WriterFactorySpy(scope, call_order)
    monkeypatch.setattr(module, "ChecklistResponseWriter", factory)
    return factory, scope, call_order


def _xlsx(sheets: list[tuple[str, list[str], list[list[Any]]]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for title, headers, rows in sheets:
        ws = wb.create_sheet(title=title[:31])
        ws.append(headers)
        for row in rows:
            ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _row_for_headers(headers: list[str], *, first: str) -> list[Any]:
    return [first] + [index for index in range(1, len(headers))]


async def test_n3_router_uses_one_scope_and_keeps_route_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import n3_deferred_tax_liabilities as module

    factory, scope, order = _install_writer(monkeypatch, module)
    db = _DbSpy(order)
    headers = module._SHEET_HEADERS["N3-2"]
    result = await module.n3_import_data(
        str(uuid4()),
        sheet="N3-2",
        file=_Upload(_xlsx([("N3-2", headers, [_row_for_headers(headers, first="项目甲")])])),
        db=db,
        current_user=SimpleNamespace(id=uuid4()),
    )

    assert result["imported_count"] == 1
    assert len(factory.calls) == 1
    assert factory.calls[0][0] is db
    assert scope.db is db
    assert len(scope.upserts) == 1
    item_id, fields = scope.upserts[0]
    assert item_id == "N3-detail-rows"
    assert json.loads(fields["remark"])[0]["projectName"] == "项目甲"
    assert db.commits == 1
    assert order[-1] == "commit"


async def test_n3_service_second_implementation_reuses_scope_across_sheets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import n3_deferred_tax_liabilities_service as module

    factory, scope, order = _install_writer(monkeypatch, module)
    db = _DbSpy(order)
    cfg = module._SHEET_CONFIGS["N3-2"]
    row = _row_for_headers(cfg["headers"], first="1")
    content = _xlsx(
        [
            ("N3-2 A", cfg["headers"], [row]),
            ("N3-2 B", cfg["headers"], [row]),
        ]
    )

    await module.import_data(str(uuid4()), content, db)

    assert len(factory.calls) == 1
    assert factory.calls[0][0] is db
    assert scope.db is db
    assert [item for item, _fields in scope.upserts] == [
        "N3-N3-2-rows",
        "N3-N3-2-rows",
    ]
    assert all("remark" in fields for _item, fields in scope.upserts)
    assert db.commits == 0


async def test_n4_three_sheet_service_reuses_one_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import n4_taxes_and_surcharges_service as module

    factory, scope, order = _install_writer(monkeypatch, module)
    db = _DbSpy(order)
    sheets = []
    for key, cfg in module._SHEET_CONFIGS.items():
        sheets.append(
            (cfg["title"], cfg["headers"], [_row_for_headers(cfg["headers"], first=key)])
        )

    result = await module.parse_import_file(str(uuid4()), _xlsx(sheets), db)

    assert result["imported_count"] == 3
    assert len(factory.calls) == 1
    assert factory.calls[0][0] is db
    assert scope.db is db
    assert {item for item, _fields in scope.upserts} == {
        "N4-1-rows",
        "N4-2-detail-rows",
        "N4-2-subtotal",
        "N4-3-entries",
    }
    assert db.commits == 0


async def test_n5_router_uses_writer_without_changing_import_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import n5_income_tax_expense as module

    factory, scope, order = _install_writer(monkeypatch, module)
    db = _DbSpy(order)
    headers = module._SHEET_HEADERS["N5-2"]
    result = await module.n5_import_data(
        str(uuid4()),
        sheet="N5-2",
        file=_Upload(_xlsx([("N5-2", headers, [_row_for_headers(headers, first="所得税")])])),
        db=db,
        current_user=SimpleNamespace(id=uuid4()),
    )

    assert result["imported_count"] == 1
    assert len(factory.calls) == 1
    assert factory.calls[0][0] is db
    assert scope.db is db
    item_id, fields = scope.upserts[0]
    assert item_id == "N5-detail-rows"
    assert json.loads(fields["remark"])[0]["projectName"] == "所得税"
    assert db.commits == 1


@pytest.mark.parametrize(
    ("sheet_key", "rows", "expected_payload_key"),
    [
        ("S21-2", [["采购成本", *range(1, 13), 78]], "category"),
        ("S20-unrelated", [["收入项目", 100, 80, "扣除理由"]], "name"),
    ],
)
async def test_s_branches_share_upstream_scope_and_never_commit(
    monkeypatch: pytest.MonkeyPatch,
    sheet_key: str,
    rows: list[list[Any]],
    expected_payload_key: str,
) -> None:
    from app.services import s_estimate_import_export_service as module

    factory, scope, order = _install_writer(monkeypatch, module)
    db = _DbSpy(order)
    cfg = module._SHEET_CONFIGS[sheet_key]
    content = _xlsx([(cfg["title"], cfg["headers"], rows)])

    result = await module.import_data(str(uuid4()), content, db, sheet=sheet_key)

    assert result["imported_count"] == len(rows)
    assert len(factory.calls) == 1
    assert factory.calls[0][0] is db
    assert scope.db is db
    assert order[0:2] == ["scope", "delete"]
    assert len(scope.upserts) == len(rows)
    assert expected_payload_key in json.loads(scope.upserts[0][1]["remark"])
    assert db.commits == 0
    assert db.rollbacks == 0


@pytest.mark.parametrize(
    ("sheet_key", "rows"),
    [
        (
            "S21-2",
            [
                ["采购成本", *([1] * 12), 12],
                ["人工成本", *([2] * 12), 24],
            ],
        ),
        (
            "S20-noSubstance",
            [
                ["项目一", 10, 8, "理由一"],
                ["项目二", 20, 9, "理由二"],
            ],
        ),
    ],
)
async def test_s_delete_rebuild_failure_is_rolled_back_by_router(
    monkeypatch: pytest.MonkeyPatch,
    sheet_key: str,
    rows: list[list[Any]],
) -> None:
    from app.routers import s_estimate_calculation as router_module
    from app.services import s_estimate_import_export_service as service_module

    factory, scope, order = _install_writer(
        monkeypatch,
        service_module,
        fail_on_upsert=2,
    )
    db = _DbSpy(order)
    cfg = service_module._SHEET_CONFIGS[sheet_key]
    content = _xlsx([(cfg["title"], cfg["headers"], rows)])
    wp_id = str(uuid4())

    with pytest.raises(RuntimeError, match="injected writer failure"):
        await router_module.s_estimate_import_data(
            wp_id,
            sheet=sheet_key,
            file=_Upload(content),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )

    assert len(factory.calls) == 1
    assert factory.calls[0][0] is db
    assert scope.db is db
    assert len(scope.upserts) == 2
    assert order[0:2] == ["scope", "delete"]
    assert order[-1] == "rollback"
    assert db.commits == 0
    assert db.rollbacks == 1


async def test_g6_uses_scope_and_preserves_return_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import (
        _g6_other_bond_investment_main_service as module,
    )

    project_id = uuid4()
    factory, scope, _order = _install_writer(
        monkeypatch,
        module,
        project_id=project_id,
    )
    db = _DbSpy()
    service = module.G6OtherBondInvestmentMainService(db)
    result = await service.save_adjudication(
        uuid4(),
        {"project_id": str(project_id), "total_adjudicated": 88},
    )

    assert result == {"success": True, "item_id": "G6-1-adjudicated-amount"}
    assert factory.calls[0][2] == {"expected_project_id": str(project_id)}
    assert scope.upserts[0][0] == "G6-1-adjudicated-amount"
    assert json.loads(scope.upserts[0][1]["conclusion"])["total_adjudicated"] == 88
    assert db.commits == 0


async def test_g7_main_uses_authoritative_scope_project_and_publishes_after_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_main_service as module,
    )

    authoritative_project = uuid4()
    claimed_project = str(authoritative_project).upper()
    order: list[str] = []
    factory, scope, _order = _install_writer(
        monkeypatch,
        module,
        order=order,
        project_id=authoritative_project,
    )
    db = _DbSpy(order)
    service = module.G7LongTermEquityMainService(db)
    published: list[Any] = []

    async def resolve_codes(project_id: UUID, year: int | None) -> tuple[list[str], list[str]]:
        assert project_id == authoritative_project
        assert year == 2025
        order.append("resolve")
        return ["1511"], ["1511"]

    async def publish(payload: Any) -> None:
        order.append("publish")
        published.append(payload)

    monkeypatch.setattr(service, "_resolve_codes", resolve_codes)
    monkeypatch.setattr(module.event_bus, "publish", publish)
    result = await service.save_adjudication(
        uuid4(),
        {
            "project_id": claimed_project,
            "year": 2025,
            "total_adjudicated": 12,
            "by_control_type": {},
        },
    )

    assert result["success"] is True
    assert factory.calls[0][2] == {"expected_project_id": claimed_project}
    assert scope.upserts[0][0] == "G7-1-adjudicated-amount"
    assert order == ["scope", "upsert:G7-1-adjudicated-amount", "resolve", "publish"]
    assert published[0].project_id == authoritative_project
    assert db.commits == 0


async def test_g7_main_write_failure_does_not_publish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_main_service as module,
    )

    _factory, _scope, _order = _install_writer(
        monkeypatch,
        module,
        fail_on_upsert=1,
    )
    publish = AsyncMock()
    monkeypatch.setattr(module.event_bus, "publish", publish)
    service = module.G7LongTermEquityMainService(_DbSpy())

    result = await service.save_adjudication(uuid4(), {})

    assert result["success"] is False
    assert result["errors"][0]["field"] == "save"
    publish.assert_not_awaited()


async def test_g7_control_judgment_uses_scope_and_keeps_legacy_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_subsidiary_service as module,
    )

    project_id = uuid4()
    factory, scope, _order = _install_writer(
        monkeypatch,
        module,
        project_id=project_id,
    )
    service = module.G7SubsidiaryService(_DbSpy())
    result = await service.save_control_judgment(
        uuid4(),
        {
            "project_id": str(project_id),
            "conclusion": "形成控制",
            "control_result": "subsidiary",
        },
    )

    payload = json.loads(scope.upserts[0][1]["conclusion"])
    assert result == {
        "success": True,
        "errors": [],
        "item_id": "G7-7-control-judgment-data",
    }
    assert factory.calls[0][2] == {"expected_project_id": str(project_id)}
    assert payload["overallConclusion"] == "形成控制"
    assert payload["decision"]["relationshipType"] == "subsidiary"


async def test_g7_measurement_uses_scope_for_valid_sheet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_subsidiary_service as module,
    )

    project_id = uuid4()
    factory, scope, _order = _install_writer(
        monkeypatch,
        module,
        project_id=project_id,
    )
    db = _DbSpy()
    service = module.G7SubsidiaryService(db)
    result = await service.save_measurement(
        uuid4(),
        "G7-8",
        {"project_id": str(project_id), "rows": [], "conclusion": "无异常"},
    )

    assert result == {"success": True, "errors": [], "item_id": "G7-8-rows"}
    assert factory.calls[0][2] == {"expected_project_id": str(project_id)}
    assert scope.upserts[0][0] == "G7-8-rows"
    assert json.loads(scope.upserts[0][1]["conclusion"])["conclusion"] == "无异常"
    assert db.commits == 0


@pytest.mark.parametrize("site", ["n3", "n5"])
@pytest.mark.parametrize("failure", ["writer", "commit"])
async def test_n_routers_roll_back_writer_and_commit_failures(
    monkeypatch: pytest.MonkeyPatch,
    site: str,
    failure: str,
) -> None:
    if site == "n3":
        from app.routers import n3_deferred_tax_liabilities as module

        sheet = "N3-2"
        headers = module._SHEET_HEADERS[sheet]
        call = module.n3_import_data
    else:
        from app.routers import n5_income_tax_expense as module

        sheet = "N5-2"
        headers = module._SHEET_HEADERS[sheet]
        call = module.n5_import_data

    factory, scope, order = _install_writer(
        monkeypatch,
        module,
        fail_on_upsert=1 if failure == "writer" else None,
    )
    db = _DbSpy(order, fail_on_commit=failure == "commit")
    content = _xlsx([(sheet, headers, [_row_for_headers(headers, first="测试项目")])])

    with pytest.raises(RuntimeError, match=f"injected {failure} failure"):
        await call(
            str(uuid4()),
            sheet=sheet,
            file=_Upload(content),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )

    assert factory.calls[0][0] is db
    assert scope.db is db
    assert db.commits == (1 if failure == "commit" else 0)
    assert db.rollbacks == 1
    assert order[-1] == "rollback"


@pytest.mark.parametrize(
    ("sheet_key", "rows"),
    [
        ("S21-2", [["采购成本", *([1] * 12), 12]]),
        ("S20-unrelated", [["收入项目", 100, 80, "扣除理由"]]),
    ],
)
async def test_s_router_keeps_commit_owner_for_both_branches(
    monkeypatch: pytest.MonkeyPatch,
    sheet_key: str,
    rows: list[list[Any]],
) -> None:
    from app.routers import s_estimate_calculation as router_module
    from app.services import s_estimate_import_export_service as service_module

    factory, scope, order = _install_writer(monkeypatch, service_module)
    db = _DbSpy(order)
    cfg = service_module._SHEET_CONFIGS[sheet_key]
    result = await router_module.s_estimate_import_data(
        str(uuid4()),
        sheet=sheet_key,
        file=_Upload(_xlsx([(cfg["title"], cfg["headers"], rows)])),
        db=db,
        current_user=SimpleNamespace(id=uuid4()),
    )

    assert result["imported_count"] == 1
    assert factory.calls[0][0] is db
    assert scope.db is db
    assert order[0:2] == ["scope", "delete"]
    assert order[-1] == "commit"
    assert db.commits == 1
    assert db.rollbacks == 0


@pytest.mark.parametrize(
    ("sheet_key", "rows"),
    [
        ("S21-2", [["采购成本", *([1] * 12), 12]]),
        ("S20-noSubstance", [["项目一", 10, 8, "理由一"]]),
    ],
)
async def test_s_delete_failure_uses_same_session_and_router_rolls_back(
    monkeypatch: pytest.MonkeyPatch,
    sheet_key: str,
    rows: list[list[Any]],
) -> None:
    from app.routers import s_estimate_calculation as router_module
    from app.services import s_estimate_import_export_service as service_module

    factory, scope, order = _install_writer(monkeypatch, service_module)
    db = _DbSpy(order, fail_on_delete=True)
    cfg = service_module._SHEET_CONFIGS[sheet_key]

    with pytest.raises(RuntimeError, match="injected delete failure"):
        await router_module.s_estimate_import_data(
            str(uuid4()),
            sheet=sheet_key,
            file=_Upload(_xlsx([(cfg["title"], cfg["headers"], rows)])),
            db=db,
            current_user=SimpleNamespace(id=uuid4()),
        )

    assert factory.calls[0][0] is db
    assert scope.db is db
    assert scope.upserts == []
    assert order == ["scope", "delete", "rollback"]
    assert db.commits == 0
    assert db.rollbacks == 1


async def test_g7_event_failure_returns_warning_after_successful_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_main_service as module,
    )

    project_id = uuid4()
    order: list[str] = []
    _factory, scope, _ = _install_writer(
        monkeypatch,
        module,
        order=order,
        project_id=project_id,
    )
    db = _DbSpy(order)
    service = module.G7LongTermEquityMainService(db)

    async def resolve_codes(_project_id: UUID, _year: int | None) -> tuple[list[str], list[str]]:
        order.append("resolve")
        return ["1511"], ["1511"]

    async def publish(_payload: Any) -> None:
        order.append("publish")
        raise RuntimeError("broker down")

    monkeypatch.setattr(service, "_resolve_codes", resolve_codes)
    monkeypatch.setattr(module.event_bus, "publish", publish)
    result = await service.save_adjudication(
        uuid4(),
        {"project_id": str(project_id), "year": 2025, "total_adjudicated": 10},
    )

    assert result["success"] is True
    assert result["warning"] == "审定数据已保存，但联动事件发布失败"
    assert "broker down" not in result["warning"]
    assert len(scope.upserts) == 1
    assert order == ["scope", "upsert:G7-1-adjudicated-amount", "resolve", "publish"]
    assert db.commits == 0
    assert db.rollbacks == 0


@pytest.mark.parametrize(
    "site",
    ["g6_main", "g7_main", "g7_control", "g7_measurement"],
)
async def test_g_savers_treat_payload_project_as_expected_only(
    monkeypatch: pytest.MonkeyPatch,
    site: str,
) -> None:
    authoritative_project = uuid4()
    claimed_project = uuid4()
    publish = AsyncMock()

    if site == "g6_main":
        from app.routers.wp_render_strategies import (
            _g6_other_bond_investment_main_service as module,
        )

        service = module.G6OtherBondInvestmentMainService(_DbSpy())
        invoke = lambda: service.save_adjudication(  # noqa: E731
            uuid4(), {"project_id": str(claimed_project)}
        )
    elif site == "g7_main":
        from app.routers.wp_render_strategies import (
            _g7_long_term_equity_main_service as module,
        )

        monkeypatch.setattr(module.event_bus, "publish", publish)
        service = module.G7LongTermEquityMainService(_DbSpy())
        invoke = lambda: service.save_adjudication(  # noqa: E731
            uuid4(), {"project_id": str(claimed_project)}
        )
    else:
        from app.routers.wp_render_strategies import (
            _g7_long_term_equity_subsidiary_service as module,
        )

        service = module.G7SubsidiaryService(_DbSpy())
        if site == "g7_control":
            invoke = lambda: service.save_control_judgment(  # noqa: E731
                uuid4(), {"project_id": str(claimed_project)}
            )
        else:
            invoke = lambda: service.save_measurement(  # noqa: E731
                uuid4(), "G7-8", {"project_id": str(claimed_project), "rows": []}
            )

    factory, scope, _order = _install_writer(
        monkeypatch,
        module,
        project_id=authoritative_project,
    )
    result = await invoke()

    assert result["success"] is False
    assert factory.calls[0][2] == {"expected_project_id": str(claimed_project)}
    assert scope.upserts == []
    publish.assert_not_awaited()


async def test_task7_ten_sites_have_no_raw_checklist_insert() -> None:
    from app.routers import n3_deferred_tax_liabilities as n3_router
    from app.routers import n5_income_tax_expense as n5_router
    from app.routers.wp_render_strategies import (
        _g6_other_bond_investment_main_service as g6,
        _g7_long_term_equity_main_service as g7,
        _g7_long_term_equity_subsidiary_service as g7_sub,
    )
    from app.services import (
        n3_deferred_tax_liabilities_service as n3_service,
        n4_taxes_and_surcharges_service as n4_service,
        s_estimate_import_export_service as s_service,
    )

    sites = {
        "n3_router": n3_router.n3_import_data,
        "n3_service": n3_service.import_data,
        "n4_service": n4_service.parse_import_file,
        "n5_router": n5_router.n5_import_data,
        "s_grid": s_service._import_grid_data,
        "s_dynamic": s_service._import_dynamic_rows,
        "g6_main": g6.G6OtherBondInvestmentMainService.save_adjudication,
        "g7_main": g7.G7LongTermEquityMainService.save_adjudication,
        "g7_control": g7_sub.G7SubsidiaryService.save_control_judgment,
        "g7_measurement": g7_sub.G7SubsidiaryService.save_measurement,
    }

    assert len(sites) == 10
    for site, target in sites.items():
        source = inspect.getsource(target)
        assert "INSERT INTO checklist_responses" not in source, site
        assert ".upsert(" in source, site
