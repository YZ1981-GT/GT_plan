"""Task 8: callable evidence ledger for the PostgreSQL matrix."""
from __future__ import annotations

import ast
from dataclasses import dataclass
import importlib
from pathlib import Path
from typing import Any

import pytest

from tests.test_checklist_response_writer_task8_pg import PG_CASES

pytestmark = [pytest.mark.asyncio, pytest.mark.pg_only]


def _resolve_callable(target: str) -> Any:
    module_name, qualname = target.split(":", 1)
    value: Any = importlib.import_module(module_name)
    for part in qualname.split("."):
        value = getattr(value, part)
    return value


def _test_node_exists(node: str) -> bool:
    filename, test_name = node.split("::", 1)
    test_name = test_name.split("[", 1)[0]
    path = Path(__file__).with_name(filename)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        and item.name == test_name
        and any(isinstance(child, ast.Call) for child in ast.walk(item))
        for item in tree.body
    )


@dataclass(frozen=True)
class CallableEvidence:
    behavior_node: str
    pg_case: str | None = None


_THIS_PG_NODE = (
    "test_checklist_response_writer_task8_pg.py::"
    "test_production_callable_pg_matrix"
)
_TASK3 = "test_checklist_response_writer_task3_sites.py::"
_TASK4 = "test_checklist_response_h5_h7_j2_contract.py::"
_TASK5 = "test_checklist_response_writer_task5_sites.py::"
_TASK6 = "test_checklist_response_writer_task6_sites.py::"
_TASK7 = "test_checklist_response_writer_task7_sites.py::"

TASK1_INVENTORY: tuple[tuple[str, int], ...] = (
    ("app.routers.h5_oil_gas_assets:_save_rows_to_db", 1),
    ("app.routers.l1_short_term_loans:l1_import_data", 1),
    ("app.routers.l2_interest_payable:l2_import_data", 1),
    ("app.routers.l6_special_payables:l6_import_data", 1),
    ("app.routers.n3_deferred_tax_liabilities:n3_import_data", 1),
    ("app.routers.n5_income_tax_expense:n5_import_data", 1),
    ("app.routers.wp_render_strategies._c24_import_export:c24_import_data", 1),
    ("app.routers.wp_render_strategies._d2_import_export:_import_d2_5_data", 1),
    ("app.routers.wp_render_strategies._d2_import_export:_upsert_d2_adj_cell", 1),
    ("app.routers.wp_render_strategies._d3_import_export:_upsert_response", 1),
    ("app.routers.wp_render_strategies._d3_import_export:d3_import_aux_balance", 1),
    ("app.routers.wp_render_strategies._d3_import_export:d3_import_data", 1),
    ("app.routers.wp_render_strategies._d5_import_export:_upsert_d5_response", 1),
    ("app.routers.wp_render_strategies._d5_import_export:d5_import_aux_balance", 1),
    ("app.routers.wp_render_strategies._d5_import_export:d5_import_data", 1),
    ("app.routers.wp_render_strategies._d6_import_export:d6_import_aux_balance", 1),
    ("app.routers.wp_render_strategies._g6_other_bond_investment_main_service:G6OtherBondInvestmentMainService.save_adjudication", 1),
    ("app.routers.wp_render_strategies._g7_long_term_equity_main_service:G7LongTermEquityMainService.save_adjudication", 1),
    ("app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_service:G7SubsidiaryService.save_control_judgment", 1),
    ("app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_service:G7SubsidiaryService.save_measurement", 1),
    ("app.routers.wp_render_strategies._j2_import_export:_save_response", 1),
    ("app.services.h7_biological_assets_service:import_h7_data", 1),
    ("app.services.l4_bonds_payable_service:import_data", 3),
    ("app.services.l5_long_term_payables_service:import_data", 1),
    ("app.services.l6_special_payables_service:import_data", 1),
    ("app.services.l7_other_noncurrent_liabilities_service:import_data", 1),
    ("app.services.l8_financial_expenses_service:import_data", 1),
    ("app.services.m10_other_equity_instruments_service:import_data", 1),
    ("app.services.m1_dividends_payable_service:import_data", 1),
    ("app.services.m2_paid_in_capital_service:import_data", 1),
    ("app.services.m3_treasury_stock_service:import_data", 1),
    ("app.services.m4_capital_reserve_service:import_data", 1),
    ("app.services.m5_surplus_reserve_service:import_data", 1),
    ("app.services.m6_retained_earnings_service:import_data", 1),
    ("app.services.m8_general_risk_reserve_service:import_data", 1),
    ("app.services.n3_deferred_tax_liabilities_service:import_data", 1),
    ("app.services.n4_taxes_and_surcharges_service:parse_import_file", 1),
    ("app.services.s_estimate_import_export_service:_import_dynamic_rows", 1),
    ("app.services.s_estimate_import_export_service:_import_grid_data", 1),
)


def _pg(case_id: str) -> CallableEvidence:
    return CallableEvidence(_THIS_PG_NODE, case_id)


def _behavior(prefix: str, test_name: str) -> CallableEvidence:
    return CallableEvidence(prefix + test_name)


CALLABLE_EVIDENCE: dict[str, CallableEvidence] = {
    "app.routers.h5_oil_gas_assets:_save_rows_to_db": _pg("h5"),
    "app.routers.l1_short_term_loans:l1_import_data": _behavior(
        _TASK5, "test_l1_l2_routes_use_writer_and_commit_once"
    ),
    "app.routers.l2_interest_payable:l2_import_data": _behavior(
        _TASK5, "test_l1_l2_routes_use_writer_and_commit_once"
    ),
    "app.routers.l6_special_payables:l6_import_data": _behavior(
        _TASK5, "test_both_l6_implementations_are_reachable_and_keep_transaction_owners"
    ),
    "app.routers.n3_deferred_tax_liabilities:n3_import_data": _pg("n3-router"),
    "app.routers.n5_income_tax_expense:n5_import_data": _behavior(
        _TASK7, "test_n5_router_uses_writer_without_changing_import_shape"
    ),
    "app.routers.wp_render_strategies._c24_import_export:c24_import_data": _pg("c24"),
    "app.routers.wp_render_strategies._d2_import_export:_import_d2_5_data": _pg("d2-table"),
    "app.routers.wp_render_strategies._d2_import_export:_upsert_d2_adj_cell": _pg("d2-cell"),
    "app.routers.wp_render_strategies._d3_import_export:_upsert_response": _behavior(
        _TASK3, "test_aux_merge_preserves_existing_rows_and_commits_once"
    ),
    "app.routers.wp_render_strategies._d3_import_export:d3_import_aux_balance": _pg("d3-merge"),
    "app.routers.wp_render_strategies._d3_import_export:d3_import_data": _behavior(
        _TASK3, "test_d_http_wrapper_owns_single_commit_and_rollback"
    ),
    "app.routers.wp_render_strategies._d5_import_export:_upsert_d5_response": _behavior(
        _TASK3, "test_aux_merge_preserves_existing_rows_and_commits_once"
    ),
    "app.routers.wp_render_strategies._d5_import_export:d5_import_aux_balance": _behavior(
        _TASK3, "test_aux_merge_preserves_existing_rows_and_commits_once"
    ),
    "app.routers.wp_render_strategies._d5_import_export:d5_import_data": _behavior(
        _TASK3, "test_d_http_wrapper_owns_single_commit_and_rollback"
    ),
    "app.routers.wp_render_strategies._d6_import_export:d6_import_aux_balance": _behavior(
        _TASK3, "test_aux_merge_preserves_existing_rows_and_commits_once"
    ),
    "app.routers.wp_render_strategies._g6_other_bond_investment_main_service:G6OtherBondInvestmentMainService.save_adjudication": _pg("g6"),
    "app.routers.wp_render_strategies._g7_long_term_equity_main_service:G7LongTermEquityMainService.save_adjudication": _pg("g7-main"),
    "app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_service:G7SubsidiaryService.save_control_judgment": _pg("g7-control"),
    "app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_service:G7SubsidiaryService.save_measurement": _pg("g7-measurement"),
    "app.routers.wp_render_strategies._j2_import_export:_save_response": _pg("j2"),
    "app.services.h7_biological_assets_service:import_h7_data": _pg("h7"),
    "app.services.l4_bonds_payable_service:import_data": _pg("l4"),
    "app.services.l5_long_term_payables_service:import_data": _behavior(
        _TASK5, "test_l_services_use_writer_once_and_never_commit"
    ),
    "app.services.l6_special_payables_service:import_data": _behavior(
        _TASK5, "test_l_services_use_writer_once_and_never_commit"
    ),
    "app.services.l7_other_noncurrent_liabilities_service:import_data": _behavior(
        _TASK5, "test_l_services_use_writer_once_and_never_commit"
    ),
    "app.services.l8_financial_expenses_service:import_data": _behavior(
        _TASK5, "test_l_services_use_writer_once_and_never_commit"
    ),
    "app.services.m10_other_equity_instruments_service:import_data": _behavior(
        _TASK6, "test_eight_services_execute_real_import_branch_with_one_scope"
    ),
    "app.services.m1_dividends_payable_service:import_data": _pg("m1"),
    "app.services.m2_paid_in_capital_service:import_data": _behavior(
        _TASK6, "test_eight_services_execute_real_import_branch_with_one_scope"
    ),
    "app.services.m3_treasury_stock_service:import_data": _behavior(
        _TASK6, "test_eight_services_execute_real_import_branch_with_one_scope"
    ),
    "app.services.m4_capital_reserve_service:import_data": _pg("m4"),
    "app.services.m5_surplus_reserve_service:import_data": _behavior(
        _TASK6, "test_eight_services_execute_real_import_branch_with_one_scope"
    ),
    "app.services.m6_retained_earnings_service:import_data": _behavior(
        _TASK6, "test_eight_services_execute_real_import_branch_with_one_scope"
    ),
    "app.services.m8_general_risk_reserve_service:import_data": _behavior(
        _TASK6, "test_eight_services_execute_real_import_branch_with_one_scope"
    ),
    "app.services.n3_deferred_tax_liabilities_service:import_data": _pg("n3-service"),
    "app.services.n4_taxes_and_surcharges_service:parse_import_file": _behavior(
        _TASK7, "test_n4_three_sheet_service_reuses_one_scope"
    ),
    "app.services.s_estimate_import_export_service:_import_dynamic_rows": _pg("s-dynamic"),
    "app.services.s_estimate_import_export_service:_import_grid_data": _pg("s-grid"),
}


async def test_task1_callable_evidence_ledger_is_complete_and_executable() -> None:
    inventory = dict(TASK1_INVENTORY)
    assert len(TASK1_INVENTORY) == len(inventory) == 39
    assert sum(inventory.values()) == 41
    assert set(CALLABLE_EVIDENCE) == set(inventory)

    pg_by_id = {case.case_id: case for case in PG_CASES}
    assert len(pg_by_id) == len(PG_CASES) == 18
    assert {case.target for case in PG_CASES} <= set(inventory)
    assert {evidence.pg_case for evidence in CALLABLE_EVIDENCE.values() if evidence.pg_case} == set(pg_by_id)

    for target, evidence in CALLABLE_EVIDENCE.items():
        assert callable(_resolve_callable(target)), target
        assert _test_node_exists(evidence.behavior_node), evidence.behavior_node
        if evidence.pg_case is not None:
            assert pg_by_id[evidence.pg_case].target == target
