"""``checklist_responses`` 裸 SQL INSERT 必须写 ``project_id`` 的棘轮（spec consol-note-d1-refresh-integrity 收尾）。

真库 ``checklist_responses.project_id`` NOT NULL、无默认；PG 先校验待插入元组的 NOT NULL 再判 ``ON CONFLICT`` ⇒
漏写时新行、已有行都报 NotNullViolation（2026-12-24 一次性临时库实测）。同日现扫 ``backend/app``：D1 导入的 10 处
已改走 ``_d1_import_export/_d1_cells.upsert_d1_response``，其余冻结在 ``BASELINE``——新增 ⇒ 红；修掉一处 ⇒ 也红，
提示把基线对应计数减掉（只减不增）。

口径（AST）：字符串常量 / f-string 里出现 ``INSERT INTO checklist_responses (列…) VALUES|SELECT`` 且列清单没有
``project_id``，按「文件::所在函数」计数。注释不在 AST 里；docstring 里的这类字样后面不跟 VALUES / SELECT，不计。
"""
from __future__ import annotations

import ast
import re
import warnings
from collections import Counter
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
_INSERT = re.compile(r"INSERT\s+INTO\s+checklist_responses\s*\(([^)]*)\)\s*(?:VALUES|SELECT)\b", re.I | re.S)

#: 2026-12-24 现算（D1 导入修复后）41 处 / 39 个函数。修掉一处就把对应计数减 1，减到 0 删掉该键
BASELINE: dict[str, int] = {
    "app/routers/h5_oil_gas_assets.py::_save_rows_to_db": 1,
    "app/routers/l1_short_term_loans.py::l1_import_data": 1,
    "app/routers/l2_interest_payable.py::l2_import_data": 1,
    "app/routers/l6_special_payables.py::l6_import_data": 1,
    "app/routers/n3_deferred_tax_liabilities.py::n3_import_data": 1,
    "app/routers/n5_income_tax_expense.py::n5_import_data": 1,
    "app/routers/wp_render_strategies/_c24_import_export.py::c24_import_data": 1,
    "app/routers/wp_render_strategies/_d2_import_export.py::_import_d2_5_data": 1,
    "app/routers/wp_render_strategies/_d2_import_export.py::_upsert_d2_adj_cell": 1,
    "app/routers/wp_render_strategies/_d3_import_export.py::_upsert_response": 1,
    "app/routers/wp_render_strategies/_d3_import_export.py::d3_import_aux_balance": 1,
    "app/routers/wp_render_strategies/_d3_import_export.py::d3_import_data": 1,
    "app/routers/wp_render_strategies/_d5_import_export.py::_upsert_d5_response": 1,
    "app/routers/wp_render_strategies/_d5_import_export.py::d5_import_aux_balance": 1,
    "app/routers/wp_render_strategies/_d5_import_export.py::d5_import_data": 1,
    "app/routers/wp_render_strategies/_d6_import_export.py::d6_import_aux_balance": 1,
    "app/routers/wp_render_strategies/_g6_other_bond_investment_main_service.py::save_adjudication": 1,
    "app/routers/wp_render_strategies/_g7_long_term_equity_main_service.py::save_adjudication": 1,
    "app/routers/wp_render_strategies/_g7_long_term_equity_subsidiary_service.py::save_control_judgment": 1,
    "app/routers/wp_render_strategies/_g7_long_term_equity_subsidiary_service.py::save_measurement": 1,
    "app/routers/wp_render_strategies/_j2_import_export.py::_save_response": 1,
    "app/services/h7_biological_assets_service.py::import_h7_data": 1,
    "app/services/l4_bonds_payable_service.py::import_data": 3,
    "app/services/l5_long_term_payables_service.py::import_data": 1,
    "app/services/l6_special_payables_service.py::import_data": 1,
    "app/services/l7_other_noncurrent_liabilities_service.py::import_data": 1,
    "app/services/l8_financial_expenses_service.py::import_data": 1,
    "app/services/m10_other_equity_instruments_service.py::import_data": 1,
    "app/services/m1_dividends_payable_service.py::import_data": 1,
    "app/services/m2_paid_in_capital_service.py::import_data": 1,
    "app/services/m3_treasury_stock_service.py::import_data": 1,
    "app/services/m4_capital_reserve_service.py::import_data": 1,
    "app/services/m5_surplus_reserve_service.py::import_data": 1,
    "app/services/m6_retained_earnings_service.py::import_data": 1,
    "app/services/m8_general_risk_reserve_service.py::import_data": 1,
    "app/services/n3_deferred_tax_liabilities_service.py::import_data": 1,
    "app/services/n4_taxes_and_surcharges_service.py::parse_import_file": 1,
    "app/services/s_estimate_import_export_service.py::_import_dynamic_rows": 1,
    "app/services/s_estimate_import_export_service.py::_import_grid_data": 1,
}


def _text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    return None


def _violations(source: str) -> Counter[str]:
    with warnings.catch_warnings():  # 个别生产 docstring 含 \d 等转义，解析时的 SyntaxWarning 与本判据无关
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source)
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    found: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(parents.get(node), ast.JoinedStr):  # f-string 的字面量片段随整串算一次
            continue
        text = _text(node)
        if not text:
            continue
        for match in _INSERT.finditer(text):
            columns = {c.strip().strip('"').lower() for c in match.group(1).split(",")}
            if "project_id" in columns:
                continue
            owner = parents.get(node)
            while owner is not None and not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                owner = parents.get(owner)
            found[owner.name if owner is not None else "<module>"] += 1
    return found


def scan() -> dict[str, int]:
    out: dict[str, int] = {}
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP.parent).as_posix()
        for func, n in _violations(path.read_text(encoding="utf-8")).items():
            out[f"{rel}::{func}"] = n
    return out


def test_no_new_insert_without_project_id():
    grown = {k: v for k, v in scan().items() if v > BASELINE.get(k, 0)}
    assert not grown, (
        "checklist_responses 裸 INSERT 漏写 project_id（真库 NOT NULL，PG 上新行、已有行都会失败）："
        f"{grown}。请写 project_id（可按底稿取：SELECT project_id FROM working_paper WHERE id = :wp_id），"
        "或改用 WorkpaperMutationAdapter / 各模块已有的写入 helper")


def test_baseline_has_no_stale_entries():
    current = scan()
    stale = {k: (v, current.get(k, 0)) for k, v in BASELINE.items() if current.get(k, 0) < v}
    assert not stale, f"以下位置已修好，请把 BASELINE 对应计数减掉（基线值, 现值）：{stale}"


def test_d1_import_has_no_raw_insert_without_project_id():
    assert not {k: v for k, v in scan().items() if "/_d1_import_export/" in k}


def test_scanner_catches_and_ignores_the_right_shapes():
    """判据自测：漏写计入；写了 project_id、docstring、注释、f-string 动态列名都不误报。"""
    source = '''
def bad(db):
    db.execute("INSERT INTO checklist_responses (id, wp_id, item_id, remark) VALUES (:a, :b, :c, :d)")

async def bad_select(db):
    await db.execute("""INSERT INTO checklist_responses (id, wp_id, item_id)
        SELECT :id, :w, :i""")

def good(db, column):
    """说明：INSERT INTO checklist_responses (from snapshot rows) 只是文档。"""
    db.execute(f"INSERT INTO checklist_responses (id, project_id, wp_id, item_id, {column}, "  # noqa: S608
               "updated_at) VALUES (:id, :p, :w, :i, :v, now())")
    # INSERT INTO checklist_responses (id, wp_id) VALUES (...)  注释不计
'''
    assert _violations(source) == Counter({"bad": 1, "bad_select": 1})
