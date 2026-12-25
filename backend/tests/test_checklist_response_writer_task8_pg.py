"""Task 8: real PostgreSQL writer contract and production-callable matrix."""
from __future__ import annotations

from dataclasses import dataclass
import io
from types import SimpleNamespace
from typing import Any, Awaitable, Callable
from uuid import UUID

from openpyxl import Workbook
import pytest
import sqlalchemy as sa

from app.services.checklist_response_writer import (
    ChecklistResponseProjectMismatch,
    ChecklistResponseWorkpaperNotFound,
    ChecklistResponseWriter,
)
from tests.checklist_response_pg_world import (
    ChecklistResponsePgWorld,
    checklist_response_pg_world,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.pg_only]


class _Upload:
    def __init__(self, content: bytes, filename: str = "import.xlsx") -> None:
        self._content = content
        self.filename = filename

    async def read(self) -> bytes:
        return self._content


def _xlsx(sheets: list[tuple[str, list[Any], list[list[Any]]]]) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)  # type: ignore[arg-type]
    for title, headers, rows in sheets:
        worksheet = workbook.create_sheet(title=title[:31])
        worksheet.append(headers)
        for row in rows:
            worksheet.append(row)
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()

def _configured_sheet(module: Any, key: str, marker: str) -> tuple[str, list[str], list[list[Any]]]:
    configs = {**module._SHEET_CONFIGS, **getattr(module, "_SINGLE_SHEET_CONFIGS", {})}
    config = configs[key]
    return config["title"], config["headers"], [[marker, *range(1, len(config["headers"]))]]


async def test_pg_world_schema_matches_writer_contract() -> None:
    async with checklist_response_pg_world() as world:
        async with world.engine.connect() as connection:
            rows = (
                await connection.execute(
                    sa.text(
                        "SELECT column_name, data_type, character_maximum_length, is_nullable "
                        "FROM information_schema.columns "
                        "WHERE table_schema = current_schema() "
                        "AND table_name = 'checklist_responses' ORDER BY ordinal_position"
                    )
                )
            ).all()
            constraints = (
                await connection.execute(
                    sa.text(
                        "SELECT contype, count(*) FROM pg_constraint c "
                        "JOIN pg_class t ON t.oid = c.conrelid "
                        "JOIN pg_namespace n ON n.oid = t.relnamespace "
                        "WHERE n.nspname = current_schema() "
                        "AND t.relname = 'checklist_responses' GROUP BY contype"
                    )
                )
            ).all()
            wp_columns = {
                row[0]
                for row in (
                    await connection.execute(
                        sa.text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = current_schema() AND table_name = 'working_paper'"
                        )
                    )
                ).all()
            }

    assert [row[0] for row in rows] == [
        "id", "project_id", "wp_id", "item_id", "conclusion", "remark",
        "wp_ref", "updated_by", "created_at", "updated_at", "content_version",
    ]
    item = next(row for row in rows if row[0] == "item_id")
    assert (item[1], item[2], item[3]) == ("character varying", 64, "NO")
    constraint_counts = {
        key.decode() if isinstance(key, bytes) else key: count
        for key, count in constraints
    }
    assert constraint_counts == {"f": 3, "p": 1, "u": 1}
    assert "is_deleted" in wp_columns


async def test_writer_insert_update_clear_and_no_commit_on_pg() -> None:
    async with checklist_response_pg_world() as world:
        db = world.session
        writer = await ChecklistResponseWriter.for_workpaper(
            db, world.wp_a, updated_by=world.actor_id
        )
        await writer.upsert(
            "contract-row", remark="初始备注", conclusion="初始结论", wp_ref="A-1"
        )

        current = await world.response(world.wp_a, "contract-row", session=db)
        assert current is not None and current["content_version"] == 1
        assert await world.response(world.wp_a, "contract-row") is None
        await db.commit()
        first = await world.response(world.wp_a, "contract-row")
        assert first is not None

        await db.execute(
            sa.text(
                "UPDATE checklist_responses SET project_id = :wrong "
                "WHERE wp_id = :wp AND item_id = 'contract-row'"
            ),
            {"wrong": world.project_b, "wp": world.wp_a},
        )
        await db.commit()

        await writer.upsert("contract-row", conclusion="更新结论")
        await db.commit()
        second = await world.response(world.wp_a, "contract-row")
        assert second is not None
        assert second["project_id"] == world.project_a
        assert second["remark"] == "初始备注"
        assert second["conclusion"] == "更新结论"
        assert second["wp_ref"] == "A-1"
        assert second["updated_by"] == world.actor_id
        assert second["created_at"] == first["created_at"]
        assert second["updated_at"] > first["updated_at"]
        assert second["content_version"] == 2

        await writer.upsert(
            "contract-row", remark=None, wp_ref=None, updated_by=None
        )
        await db.commit()
        cleared = await world.response(world.wp_a, "contract-row")
        assert cleared is not None
        assert cleared["remark"] is None
        assert cleared["wp_ref"] is None
        assert cleared["updated_by"] is None
        assert cleared["conclusion"] == "更新结论"
        assert cleared["content_version"] == 3


async def test_writer_isolates_same_item_across_workpapers_and_projects() -> None:
    async with checklist_response_pg_world() as world:
        for wp_id, value in (
            (world.wp_a, "项目A底稿1"),
            (world.wp_a2, "项目A底稿2"),
            (world.wp_b, "项目B底稿"),
        ):
            scope = await ChecklistResponseWriter.for_workpaper(world.session, wp_id)
            await scope.upsert("same-item", remark=value)
        await world.session.commit()

        rows = await world.item_rows("same-item")
        assert len(rows) == 3
        assert {(row["wp_id"], row["project_id"], row["remark"]) for row in rows} == {
            (world.wp_a, world.project_a, "项目A底稿1"),
            (world.wp_a2, world.project_a, "项目A底稿2"),
            (world.wp_b, world.project_b, "项目B底稿"),
        }
        assert {row["content_version"] for row in rows} == {1}


async def test_writer_rejects_deleted_missing_and_project_mismatch_without_rows() -> None:
    async with checklist_response_pg_world() as world:
        before = await world.count()
        with pytest.raises(ChecklistResponseWorkpaperNotFound):
            await ChecklistResponseWriter.for_workpaper(world.session, world.deleted_wp)
        with pytest.raises(ChecklistResponseWorkpaperNotFound):
            await ChecklistResponseWriter.for_workpaper(world.session, world.missing_wp)
        with pytest.raises(ChecklistResponseProjectMismatch):
            await ChecklistResponseWriter.for_workpaper(
                world.session,
                world.wp_a,
                expected_project_id=world.project_b,
            )
        assert await world.count(session=world.session) == before


@dataclass(frozen=True)
class ExpectedRow:
    item_id: str
    column: str
    contains: str


@dataclass(frozen=True)
class CaseResult:
    rows: tuple[ExpectedRow, ...]
    delete_then_insert: bool = False


Runner = Callable[
    [ChecklistResponsePgWorld, pytest.MonkeyPatch],
    Awaitable[CaseResult],
]


async def _run_d2_cell(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import _d2_import_export as module

    writer = await ChecklistResponseWriter.for_workpaper(world.session, world.wp_a)
    await module._upsert_d2_adj_cell(writer, "D2-task8-cell", "D2逐格")
    return CaseResult((ExpectedRow("D2-task8-cell", "remark", "D2逐格"),))


async def _run_d2_table(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import _d2_import_export as module

    workbook = Workbook()
    worksheet = workbook.active
    columns = module.SHEET_COLUMNS["D2-5"]
    worksheet.append(columns)
    data = {column: None for column in columns}
    data["item_id"] = "D2-analysis-task8"
    data["值"] = "D2整表"
    worksheet.append([data[column] for column in columns])
    writer = await ChecklistResponseWriter.for_workpaper(world.session, world.wp_a)
    await module._import_d2_5_data(worksheet, writer)
    workbook.close()
    return CaseResult((ExpectedRow("D2-analysis-task8", "remark", "D2整表"),))


async def _run_c24(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import _c24_import_export as module

    row = [
        "2025-01-15", 1, "转", "转-任务8", "结转", "6001", "主营业务收入",
        0, 100, 1, "甲", "乙", "丙",
    ]
    payload = _xlsx([("C24", module._HEADERS, [row])])
    result = await module.c24_import_data(
        str(world.wp_a), _Upload(payload), world.session, SimpleNamespace(id=world.actor_id)
    )
    assert result["imported_count"] == 1
    return CaseResult((ExpectedRow("C24-journal-entries", "remark", "转-任务8"),))


async def _run_d3_merge(
    world: ChecklistResponsePgWorld, monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import _d3_import_export as module
    from app.services.d_cycle_extraction import d_aux_import
    from app.services.four_table.aux_aggregation import AuxEntry

    async def aggregate(*_args: Any, **_kwargs: Any) -> Any:
        return d_aux_import.DAuxImportResult(
            [AuxEntry("任务8单位", 10.0, 2.0, 1.0, 11.0)],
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
    result = await module.d3_import_aux_balance(
        str(world.wp_a), db=world.session, current_user=SimpleNamespace(id=world.actor_id)
    )
    assert result["total_rows"] == 1
    return CaseResult((ExpectedRow("D3-det-rows", "remark", "任务8单位"),))


async def _run_h5(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers import h5_oil_gas_assets as module

    await module._save_rows_to_db(
        world.session,
        str(world.wp_a),
        "H5-2-rows",
        [{"name": "任务8油井", "openingCost": 12.5}],
    )
    return CaseResult((ExpectedRow("H5-2-rows", "remark", "任务8油井"),))


async def _run_h7(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.services import h7_biological_assets_service as module

    payload = _xlsx(
        [("H7-数据", ["编号", "项目", "金额", "备注"], [["H7-task8", "苗木", 0, "零值"]])]
    )
    result = await module.import_h7_data(
        str(world.wp_a), _Upload(payload), "H7-数据", world.session
    )
    assert result["imported_count"] == 1
    return CaseResult(
        (
            ExpectedRow("H7-task8", "conclusion", "0"),
            ExpectedRow("H7-task8", "remark", "零值"),
        )
    )


async def _run_j2(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import _j2_import_export as module

    writer = await ChecklistResponseWriter.for_workpaper(world.session, world.wp_a)
    await module._save_response(writer, "J2-task8", "J2外部content")
    return CaseResult((ExpectedRow("J2-task8", "remark", "J2外部content"),))


async def _run_l4(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.services import l4_bonds_payable_service as module

    content = _xlsx(
        [
            _configured_sheet(module, "L4-6", "任务8债券"),
            _configured_sheet(module, "L4-7", "任务8债券"),
            _configured_sheet(module, "L4-2-基础", "任务8债券"),
        ]
    )
    result = await module.import_data(str(world.wp_a), content, world.session)
    assert result["imported_counts"]["L4-2-merged"] == 1
    return CaseResult(
        (
            ExpectedRow("L4-initial-measure-rows", "remark", "任务8债券"),
            ExpectedRow("L4-schedule-rows", "remark", "任务8债券"),
            ExpectedRow("L4-detail-rows", "remark", "任务8债券"),
        )
    )


def _single_sheet_bytes(title: str, headers: list[Any], marker: str) -> bytes:
    return _xlsx([(title, headers, [[marker, *([None] * (len(headers) - 1))]])])


async def _run_m1(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.services import m1_dividends_payable_service as module

    fields = module._get_field_mapping("M1-2")
    content = _single_sheet_bytes("M1-2", fields, "任务8-M1")
    result = await module.import_data(str(world.wp_a), content, world.session)
    assert result["imported_count"] == 1
    item_id = f"M1-2-001-{fields[0]}"
    return CaseResult((ExpectedRow(item_id, "remark", "任务8-M1"),))


async def _run_m4(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.services import m4_capital_reserve_service as module

    config = module._SHEET_CONFIGS["M4-2"]
    content = _single_sheet_bytes(config["title"], config["headers"], "任务8-M4")
    result = await module.import_data(
        str(world.wp_a), content, world.session, sheet="M4-2"
    )
    assert result["imported_count"] == 1
    return CaseResult(
        (ExpectedRow("M4-2-row-1", "conclusion", "任务8-M4"),)
    )


async def _run_n3_router(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers import n3_deferred_tax_liabilities as module

    headers = module._SHEET_HEADERS["N3-2"]
    payload = _xlsx([("N3-2", headers, [["任务8-N3路由", *range(1, len(headers))]])])
    result = await module.n3_import_data(
        str(world.wp_a),
        sheet="N3-2",
        file=_Upload(payload),
        db=world.session,
        current_user=SimpleNamespace(id=world.actor_id),
    )
    assert result["imported_count"] == 1
    return CaseResult((ExpectedRow("N3-detail-rows", "remark", "任务8-N3路由"),))


async def _run_n3_service(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.services import n3_deferred_tax_liabilities_service as module

    config = module._SHEET_CONFIGS["N3-2"]
    payload = _xlsx(
        [(config["title"], config["headers"], [["任务8-N3服务", *range(1, len(config["headers"]))]])]
    )
    result = await module.import_data(
        str(world.wp_a), payload, world.session, sheet="N3-2"
    )
    assert result["imported_count"] == 1
    return CaseResult(
        (ExpectedRow("N3-N3-2-rows", "remark", "任务8-N3服务"),)
    )


async def _run_s_grid(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.services import s_estimate_import_export_service as module

    workbook = Workbook()
    worksheet = workbook.active
    config = module._SHEET_CONFIGS["S21-2"]
    worksheet.append(config["headers"])
    worksheet.append(["任务8采购成本", *range(1, 13), 78])
    writer = await ChecklistResponseWriter.for_workpaper(world.session, world.wp_a)
    result = await module._import_grid_data(
        str(world.wp_a), worksheet, world.session, "S21-2", writer=writer
    )
    workbook.close()
    assert result["imported_count"] == 1
    return CaseResult(
        (ExpectedRow("s-estimate-S21-2-row-0001", "remark", "任务8采购成本"),),
        delete_then_insert=True,
    )


async def _run_s_dynamic(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.services import s_estimate_import_export_service as module

    workbook = Workbook()
    worksheet = workbook.active
    config = module._SHEET_CONFIGS["S20-unrelated"]
    worksheet.append(config["headers"])
    worksheet.append(["任务8收入项目", 100, 80, "扣除理由"])
    writer = await ChecklistResponseWriter.for_workpaper(world.session, world.wp_a)
    result = await module._import_dynamic_rows(
        str(world.wp_a),
        worksheet,
        world.session,
        "S20-unrelated",
        config["fields"],
        writer=writer,
    )
    workbook.close()
    assert result["imported_count"] == 1
    return CaseResult(
        (ExpectedRow("s-estimate-S20-unrelated-row-0001", "remark", "任务8收入项目"),),
        delete_then_insert=True,
    )


async def _run_g6(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import (
        _g6_other_bond_investment_main_service as module,
    )

    service = module.G6OtherBondInvestmentMainService(world.session)
    result = await service.save_adjudication(
        world.wp_a,
        {"project_id": str(world.project_a), "total_adjudicated": 88, "marker": "任务8-G6"},
    )
    assert result["success"] is True
    return CaseResult(
        (ExpectedRow("G6-1-adjudicated-amount", "conclusion", "任务8-G6"),)
    )


async def _run_g7_main(
    world: ChecklistResponsePgWorld, monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_main_service as module,
    )

    service = module.G7LongTermEquityMainService(world.session)

    async def resolve_codes(_project_id: UUID, _year: int | None) -> tuple[list[str], list[str]]:
        return ["1511"], ["1511"]

    async def publish(_payload: Any) -> None:
        return None

    monkeypatch.setattr(service, "_resolve_codes", resolve_codes)
    monkeypatch.setattr(module.event_bus, "publish", publish)
    result = await service.save_adjudication(
        world.wp_a,
        {
            "project_id": str(world.project_a),
            "year": 2025,
            "total_adjudicated": 12,
            "by_control_type": {"subsidiary": 12},
            "marker": "任务8-G7-main",
        },
    )
    assert result["success"] is True
    return CaseResult(
        (ExpectedRow("G7-1-adjudicated-amount", "conclusion", "任务8-G7-main"),)
    )


async def _run_g7_control(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_subsidiary_service as module,
    )

    service = module.G7SubsidiaryService(world.session)
    result = await service.save_control_judgment(
        world.wp_a,
        {
            "project_id": str(world.project_a),
            "conclusion": "任务8-G7-control",
            "control_result": "subsidiary",
        },
    )
    assert result["success"] is True
    return CaseResult(
        (ExpectedRow("G7-7-control-judgment-data", "conclusion", "任务8-G7-control"),)
    )


async def _run_g7_measurement(
    world: ChecklistResponsePgWorld, _monkeypatch: pytest.MonkeyPatch
) -> CaseResult:
    from app.routers.wp_render_strategies import (
        _g7_long_term_equity_subsidiary_service as module,
    )

    service = module.G7SubsidiaryService(world.session)
    result = await service.save_measurement(
        world.wp_a,
        "G7-8",
        {
            "project_id": str(world.project_a),
            "rows": [],
            "conclusion": "任务8-G7-measurement",
        },
    )
    assert result["success"] is True
    return CaseResult(
        (ExpectedRow("G7-8-rows", "conclusion", "任务8-G7-measurement"),)
    )


@dataclass(frozen=True)
class PgCallableCase:
    case_id: str
    target: str
    family: str
    runner: Runner


PG_CASES = (
    PgCallableCase("d2-cell", "app.routers.wp_render_strategies._d2_import_export:_upsert_d2_adj_cell", "D逐格", _run_d2_cell),
    PgCallableCase("d2-table", "app.routers.wp_render_strategies._d2_import_export:_import_d2_5_data", "D整表", _run_d2_table),
    PgCallableCase("c24", "app.routers.wp_render_strategies._c24_import_export:c24_import_data", "C24", _run_c24),
    PgCallableCase("d3-merge", "app.routers.wp_render_strategies._d3_import_export:d3_import_aux_balance", "D辅助merge", _run_d3_merge),
    PgCallableCase("h5", "app.routers.h5_oil_gas_assets:_save_rows_to_db", "H5", _run_h5),
    PgCallableCase("h7", "app.services.h7_biological_assets_service:import_h7_data", "H7", _run_h7),
    PgCallableCase("j2", "app.routers.wp_render_strategies._j2_import_export:_save_response", "J2", _run_j2),
    PgCallableCase("l4", "app.services.l4_bonds_payable_service:import_data", "L多sheet", _run_l4),
    PgCallableCase("m1", "app.services.m1_dividends_payable_service:import_data", "M remark", _run_m1),
    PgCallableCase("m4", "app.services.m4_capital_reserve_service:import_data", "M conclusion", _run_m4),
    PgCallableCase("n3-router", "app.routers.n3_deferred_tax_liabilities:n3_import_data", "N现行", _run_n3_router),
    PgCallableCase("n3-service", "app.services.n3_deferred_tax_liabilities_service:import_data", "N第二实现", _run_n3_service),
    PgCallableCase("s-grid", "app.services.s_estimate_import_export_service:_import_grid_data", "S grid", _run_s_grid),
    PgCallableCase("s-dynamic", "app.services.s_estimate_import_export_service:_import_dynamic_rows", "S dynamic", _run_s_dynamic),
    PgCallableCase("g6", "app.routers.wp_render_strategies._g6_other_bond_investment_main_service:G6OtherBondInvestmentMainService.save_adjudication", "G6保存", _run_g6),
    PgCallableCase("g7-main", "app.routers.wp_render_strategies._g7_long_term_equity_main_service:G7LongTermEquityMainService.save_adjudication", "G7保存", _run_g7_main),
    PgCallableCase("g7-control", "app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_service:G7SubsidiaryService.save_control_judgment", "G7保存", _run_g7_control),
    PgCallableCase("g7-measurement", "app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_service:G7SubsidiaryService.save_measurement", "G7保存", _run_g7_measurement),
)


@pytest.mark.parametrize("case", PG_CASES, ids=lambda case: case.case_id)
async def test_production_callable_pg_matrix(
    case: PgCallableCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with checklist_response_pg_world() as world:
        first_result = await case.runner(world, monkeypatch)
        await world.session.commit()
        assert first_result.rows
        for expected in first_result.rows:
            row = await world.response(world.wp_a, expected.item_id)
            assert row is not None, (case.case_id, expected.item_id)
            assert row["project_id"] == world.project_a
            assert row["wp_id"] == world.wp_a
            assert expected.contains in str(row[expected.column])
            assert row["content_version"] == 1

        second_result = await case.runner(world, monkeypatch)
        await world.session.commit()
        assert second_result.rows == first_result.rows
        expected_version = 1 if second_result.delete_then_insert else 2
        for expected in second_result.rows:
            row = await world.response(world.wp_a, expected.item_id)
            assert row is not None
            assert row["project_id"] == world.project_a
            assert expected.contains in str(row[expected.column])
            assert row["content_version"] == expected_version
