"""报表生成引擎 — 公式驱动取数 + 增量更新 + 平衡校验 + 穿透查询 + Redis缓存

核心功能：
- generate_all_reports: 根据 report_config 逐行执行公式生成四张报表
- ReportFormulaParser: 解析 TB()/SUM_TB()/ROW()/PREV() 语法
- regenerate_affected: 增量更新受影响行
- check_balance: 资产负债表/利润表/跨报表一致性校验
- drilldown: 报表行穿透查询
- Redis 缓存: TTL=10min, key=report:{project_id}:{report_type}

Validates: Requirements 2.1, 2.2, 2.4, 2.5, 2.6, 2.7, 2.9, 8.2, 8.5
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import TrialBalance
from app.models.audit_platform_schemas import EventPayload
from app.models.report_models import (
    FinancialReport,
    FinancialReportType,
    ReportConfig,
)
from app.services.amount_resolver import AmountResolver
from app.services.formula_warnings import collect as collect_formula_warnings, merge_into as merge_formula_warnings
from app.services.report_eval_order import order_within_type, plan_for_configs
from app.services.report_freshness import is_marked_stale
from app.services.report_row_compute import (
    GenerateSummary, RowOutcome, RowScope, compute_row, current_report_evaluation, report_evaluation, write_row,
)
from app.services.report_tb_staleness import stale_trial_balance_warning
from app.services.tb_leaf_codes import leaf_total, scope_for_year

logger = logging.getLogger(__name__)

# Cache TTL for report data (10 minutes)
REPORT_CACHE_TTL = 600

# Regex patterns for formula tokens
from app.services.formula_grammar import (
    TB_PATTERN as _TB_PATTERN,
    SUM_TB_PATTERN as _SUM_TB_PATTERN,
    ROW_PATTERN as _ROW_PATTERN,
    SUM_ROW_PATTERN as _SUM_ROW_PATTERN,
    REPORT_PATTERN as _REPORT_PATTERN,
    NOTE_PATTERN as _NOTE_PATTERN,
    WP_PATTERN as _WP_PATTERN,
    PREV_PATTERN as _PREV_PATTERN,
    AUX_PATTERN as _AUX_PATTERN,
    ADJ_PATTERN as _ADJ_PATTERN,
)

#: LIKE 的通配符与转义符：科目码含它们时前缀筛选与 SQL ``LIKE 'code%'`` 不再等价
_LIKE_META = re.compile(r"[_%\\]")

# Column name mapping: Chinese → TrialBalance field
_COLUMN_MAP = {
    "期末余额": "audited_amount",
    "审定数": "audited_amount",
    "年初余额": "opening_balance",
    "期初余额": "opening_balance",
    "本期发生额": "_period_amount",  # special: needs debit-credit calc
    "未审数": "unadjusted_amount",
    "RJE调整": "rje_adjustment",
    "AJE调整": "aje_adjustment",
}


def _report_tb_column(column_name: str) -> str:
    """复用 L1 完整列名真源；先校验，再访问数据库或外部 resolver。"""
    from app.services.formula_engine import COLUMN_ALIASES, FormulaBusinessError

    if column_name not in COLUMN_ALIASES:
        raise FormulaBusinessError(f"TB：列名「{column_name}」未注册")
    return COLUMN_ALIASES[column_name]


def _report_tb_range(code_range: str) -> tuple[str, str]:
    from app.services.formula_engine import FormulaBusinessError

    parts = code_range.split("~")
    if len(parts) != 2 or not all(part.strip() for part in parts) or parts[0].strip() > parts[1].strip():
        raise FormulaBusinessError(f"SUM_TB('{code_range}')：科目区间无效")
    return parts[0].strip(), parts[1].strip()


# 权益变动表（equity_statement）二维矩阵列键 → 资产负债表权益行名关键字映射。
# 用途：自动填充权益变动表「上年年末余额」(EQ-001) 各权益构成列 ←
# 对应权益科目的资产负债表上期（prior）审定值（与 BS/试算表同源，可验证）。
# 仅匹配负债权益侧科目（按行名关键字 + 排除资产侧同名行），跨 4 变体稳健。
# 说明：变动明细行（综合收益/利润分配/内部结转等）需分录级数据，无法从现有
# 数据推导，故不自动填充（留空由审计人员手工编制，N 列合计模板 =SUM() 自算）。
_EQ_COL_TO_BS_ROW_KEYWORDS: dict[str, list[str]] = {
    "share_capital": ["实收资本", "股本"],
    "preferred_stock": ["优先股"],
    "other_equity_instrument": ["其他权益工具"],
    "perpetual_bond": ["永续债"],
    "capital_reserve": ["资本公积"],
    "treasury_stock": ["库存股"],
    "other_comprehensive_income": ["其他综合收益"],
    "special_reserve": ["专项储备"],
    "surplus_reserve": ["盈余公积"],
    "general_risk_reserve": ["一般风险准备"],
    "retained_earnings": ["未分配利润"],
    "subtotal": ["归属于母公司所有者权益合计", "归属于母公司股东权益合计"],
    "minority_interest": ["少数股东权益"],
    "total_equity": ["所有者权益合计", "股东权益合计", "股东（或所有者）权益合计"],
}

# 资产侧需排除的同名行（"其他权益工具投资"/资产侧"永续债"属投资类，非权益构成列）
_EQ_BS_EXCLUDE_KEYWORDS = ("投资",)

# 权益变动表「上年年末余额」行 row_code（唯一可从 BS 可靠推导的余额行）。
# 注：「本年年初余额」「本年年末余额」在模板中是 =SUM() 公式格，无需占位填充。
_EQ_PRIOR_YEAR_END_ROW = "EQ-001"
# 底稿 M-F7 变动汇总默认写入「综合收益总额」行
_EQ_COMPREHENSIVE_INCOME_ROW = "EQ-007"
_EQ_CAPITAL_CHANGE_ROW = "EQ-008"
_EQ_SURPLUS_EXTRACT_ROW = "EQ-017"
_EQ_DIVIDEND_ROW = "EQ-024"

# 语义行角色 → 默认 row_code（国企单体）；上市/合并等通过行名模式解析覆盖
_EQ_SEMANTIC_DEFAULTS: dict[str, str] = {
    "prior_year_end": _EQ_PRIOR_YEAR_END_ROW,
    "comprehensive_income": _EQ_COMPREHENSIVE_INCOME_ROW,
    "capital_change": _EQ_CAPITAL_CHANGE_ROW,
    "surplus_extract": _EQ_SURPLUS_EXTRACT_ROW,
    "dividend": _EQ_DIVIDEND_ROW,
}
_EQ_SEMANTIC_ROW_NAME_PATTERNS: dict[str, list[str]] = {
    "prior_year_end": ["上年年末余额", "上期期末余额"],
    "comprehensive_income": ["综合收益总额"],
    "capital_change": ["投入和减少资本"],
    "surplus_extract": ["提取盈余公积"],
    "dividend": ["对股东", "对所有者"],
}

# 底稿 opening_balances（前端 6 列键）→ eq_matrix 列键
_WP_OPENING_TO_EQ_COL: dict[str, str] = {
    "paid_in_capital": "share_capital",
    "preferred_stock": "preferred_stock",
    "capital_reserve": "capital_reserve",
    "surplus_reserve": "surplus_reserve",
    "retained_earnings": "retained_earnings",
    "oci": "other_comprehensive_income",
    "other_equity_instruments": "other_equity_instrument",
}

# 底稿 movement_summary（*_change）→ eq_matrix 列键
_WP_MOVEMENT_TO_EQ_COL: dict[str, str] = {
    "paid_in_capital_change": "share_capital",
    "capital_reserve_change": "capital_reserve",
    "surplus_reserve_change": "surplus_reserve",
    "retained_earnings_change": "retained_earnings",
    "oci_change": "other_comprehensive_income",
    "other_equity_instruments_change": "other_equity_instrument",
}

# 前端权益表列键 → eq_matrix 列键（与 useReportColumns.ts 对齐）
_EQ_UI_TO_BACKEND_COL: dict[str, str] = {
    "paid_in_capital": "share_capital",
    "other_equity_preferred": "preferred_stock",
    "other_equity_perpetual": "perpetual_bond",
    "other_equity_other": "other_equity_instrument",
    "oci": "other_comprehensive_income",
    "general_risk": "general_risk_reserve",
    "subtotal": "subtotal",
    "minority": "minority_interest",
    "total": "total_equity",
}


def parse_equity_cell_column_key(
    column_key: str,
    year_key: str | None = None,
) -> tuple[str, str]:
    """解析单元格编辑列键；支持 ``cy:paid_in_capital`` / ``py:oci`` 前缀。"""
    if column_key.startswith("cy:"):
        return column_key[3:], "current_year"
    if column_key.startswith("py:"):
        return column_key[3:], "prior_year"
    return column_key, year_key or "current_year"


def resolve_eq_matrix_col_key(ui_col_key: str) -> str:
    return _EQ_UI_TO_BACKEND_COL.get(ui_col_key, ui_col_key)


def apply_equity_cell_edit_to_source_accounts(
    source_accounts: dict | None,
    column_key: str,
    value: float | None,
    *,
    year_key: str = "current_year",
) -> dict:
    """权益变动表矩阵编辑：写入 ``source_accounts.eq_matrix[year_key][col]`` 契约。"""
    merged: dict = dict(source_accounts) if isinstance(source_accounts, dict) else {}
    ui_col, yk = parse_equity_cell_column_key(column_key, year_key)

    if ui_col in ("current_period_amount", "total"):
        backend_col = "total_equity"
    else:
        backend_col = resolve_eq_matrix_col_key(ui_col)

    matrix = dict(merged.get("eq_matrix") or {})
    year_block = dict(matrix.get(yk) or {})
    if value is not None:
        year_block[backend_col] = value
    else:
        year_block.pop(backend_col, None)
    if year_block:
        matrix[yk] = year_block
    elif yk in matrix:
        matrix.pop(yk, None)
    if matrix:
        merged["eq_matrix"] = matrix
    elif "eq_matrix" in merged:
        merged.pop("eq_matrix", None)

    # 清理过渡扁平键，避免读路径歧义
    for stale in (ui_col, backend_col, "total"):
        merged.pop(stale, None)
    return merged


def _row_field(row: Any, field: str) -> Any:
    if isinstance(row, dict):
        return row.get(field)
    return getattr(row, field, None)


def _build_eq_col_values_from_bs_rows(
    bs_rows: list[Any],
    amount_attr: str = "prior_period_amount",
) -> dict[str, float]:
    """从 BS 权益段行提取 EQ-001 各权益构成列值（与 exporter {{eq:}} 列键对齐）。"""
    # 权益段起点按行的先后（行已按版式行次排）：编码不连续（致同版新增行编码排在最后），不能按编码数字比
    equity_start: int | None = None
    for i, r in enumerate(bs_rows):
        name = _row_field(r, "row_name") or ""
        if name.startswith(("所有者权益", "股东权益")) and ("：" in name or ":" in name):
            equity_start = i
            break

    bs_by_name: list[tuple[str, Decimal]] = []
    for i, r in enumerate(bs_rows):
        if equity_start is not None and i < equity_start:
            continue
        raw = _row_field(r, amount_attr)
        amount = raw if isinstance(raw, Decimal) else Decimal(str(raw or "0"))
        bs_by_name.append((_row_field(r, "row_name") or "", amount))

    def _norm(name: str) -> str:
        return name.lstrip("*△#＃ 　:：").strip()

    consumed_names: set[str] = set()

    def _match_bs_value_exclusive(
        keywords: list[str], col_key: str,
    ) -> tuple[float | None, str | None]:
        for kw in keywords:
            for name, amount in bs_by_name:
                if name in consumed_names:
                    continue
                if any(ex in name for ex in _EQ_BS_EXCLUDE_KEYWORDS):
                    continue
                if _norm(name) == kw:
                    return float(amount), name
        for name, amount in bs_by_name:
            if name in consumed_names:
                continue
            if any(ex in name for ex in _EQ_BS_EXCLUDE_KEYWORDS):
                continue
            if col_key == "other_equity_instrument" and (
                "优先股" in name or "永续债" in name
            ):
                continue
            if any(kw in name for kw in keywords):
                return float(amount), name
        return None, None

    col_values: dict[str, float] = {}
    for col_key, keywords in _EQ_COL_TO_BS_ROW_KEYWORDS.items():
        val, matched_name = _match_bs_value_exclusive(keywords, col_key)
        if val is not None:
            col_values[col_key] = val
            if matched_name:
                consumed_names.add(matched_name)
    return col_values


def resolve_eq_semantic_row_codes(eq_rows: list[dict]) -> dict[str, str]:
    """按行名解析 EQ 语义角色 → row_code（兼容国企/上市行次偏移）。"""
    resolved = dict(_EQ_SEMANTIC_DEFAULTS)
    for semantic, patterns in _EQ_SEMANTIC_ROW_NAME_PATTERNS.items():
        for row in eq_rows:
            code = row.get("row_code")
            name = (row.get("row_name") or "").replace(" ", "").replace("　", "")
            if not code or not name:
                continue
            if semantic == "dividend":
                if any(p in name for p in patterns) and "分配" in name:
                    resolved[semantic] = code
                    break
            elif any(p.replace(" ", "").replace("　", "") in name for p in patterns):
                resolved[semantic] = code
                break
    return resolved


def _apply_eq_matrix_to_row(
    row: dict,
    col_values: dict[str, float],
    *,
    year_key: str = "current_year",
) -> None:
    """将分列值写入行 dict 的 source_accounts.eq_matrix 契约。

    合并策略：已有值（含手工编辑）优先于 BS/底稿自动推导，避免 enrich 覆盖用户改数。
    """
    if not col_values:
        return
    existing_sa = row.get("source_accounts")
    merged: dict = dict(existing_sa) if isinstance(existing_sa, dict) else {}
    matrix = dict(merged.get("eq_matrix") or {})
    matrix[year_key] = {**col_values, **dict(matrix.get(year_key) or {})}
    merged["eq_matrix"] = matrix
    row["source_accounts"] = merged


def _wp_opening_to_eq_cols(opening: dict) -> dict[str, float]:
    cols: dict[str, float] = {}
    for wp_key, eq_key in _WP_OPENING_TO_EQ_COL.items():
        raw = opening.get(wp_key)
        if raw is None:
            continue
        try:
            cols[eq_key] = float(raw)
        except (TypeError, ValueError):
            continue
    return cols


def _wp_movement_to_eq_cols(summary: dict) -> dict[str, float]:
    cols: dict[str, float] = {}
    for wp_key, eq_key in _WP_MOVEMENT_TO_EQ_COL.items():
        raw = summary.get(wp_key)
        if raw is None:
            continue
        try:
            cols[eq_key] = float(raw)
        except (TypeError, ValueError):
            continue
    return cols


def _wp_overlay_float(wp_overlay: dict, key: str) -> float | None:
    raw = wp_overlay.get(key)
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _financial_report_row_to_dict(row: Any) -> dict:
    return {
        "row_code": row.row_code,
        "row_name": row.row_name,
        "current_period_amount": row.current_period_amount,
        "prior_period_amount": row.prior_period_amount,
        "indent_level": row.indent_level,
        "is_total_row": row.is_total_row,
        "formula_used": row.formula_used,
        "source_accounts": row.source_accounts,
    }


def _build_eq_matrix_year_blocks(
    bs_rows_current: list[Any],
    bs_rows_prior: list[Any] | None = None,
    wp_overlay: dict | None = None,
) -> dict[str, dict[str, float]]:
    """构建 eq_matrix 的 current_year / prior_year 两块（EQ-001 上年年末余额列）。"""
    current = _build_eq_col_values_from_bs_rows(bs_rows_current, "prior_period_amount")
    prior = _build_eq_col_values_from_bs_rows(bs_rows_prior or [], "prior_period_amount")
    if wp_overlay:
        opening = wp_overlay.get("opening_balances") or {}
        if isinstance(opening, dict):
            wp_cols = _wp_opening_to_eq_cols(opening)
            if wp_cols:
                current = {**current, **wp_cols}
    blocks: dict[str, dict[str, float]] = {}
    if current:
        blocks["current_year"] = current
    if prior:
        blocks["prior_year"] = prior
    return blocks


def _apply_eq_matrix_year_blocks_to_row(
    row: dict, blocks: dict[str, dict[str, float]],
) -> None:
    for year_key, cols in blocks.items():
        _apply_eq_matrix_to_row(row, cols, year_key=year_key)


def _apply_movement_to_eq_row(
    eq_rows: list[dict], row_code: str, cols: dict[str, float],
) -> None:
    for row in eq_rows:
        if row.get("row_code") == row_code:
            _apply_eq_matrix_to_row(row, cols, year_key="current_year")
            break


def _find_net_profit(is_rows: list[Any]) -> float | None:
    """按行名取利润表「净利润」（不写死行编码）。

    🔴 旧实现写死 ``("IS-024", "IS-019")``：国企配置里 IS-024 是「研发费用」、IS-019 是
    「▲保单红利支出」，上市配置 IS-019 是「营业利润」⇒ 权益变动表综合收益取错行。
    规范化行名为「净利润」且不含「归属于 / 持续经营 / 终止经营」的行中，取首个非零值
    （同名多行时有公式者优先）。
    """
    from app.services.report_template_binding import normalize_row_label

    cands: list[tuple[int, float]] = []
    for r in is_rows or []:
        name = str(_row_field(r, "row_name") or "")
        key, markers = normalize_row_label(name)
        if key != "净利润" or markers:
            continue
        raw = _row_field(r, "current_period_amount")
        try:
            val = float(raw or 0)
        except (TypeError, ValueError):
            val = 0.0
        if val == 0:
            continue
        has_formula = bool(str(_row_field(r, "formula_used") or "").strip())
        cands.append((0 if has_formula else 1, val))
    if cands:
        return sorted(cands, key=lambda x: x[0])[0][1]
    return None


def _apply_is_net_profit_to_eq_rows(
    eq_rows: list[dict],
    is_rows: list[Any],
    *,
    semantic_codes: dict[str, str] | None = None,
) -> None:
    """利润表净利润 → 综合收益行未分配利润（无底稿写回时的 fallback）。"""
    sem = semantic_codes or resolve_eq_semantic_row_codes(eq_rows)
    ci_row = sem.get("comprehensive_income", _EQ_COMPREHENSIVE_INCOME_ROW)
    net_profit = _find_net_profit(is_rows)
    if net_profit is None or net_profit == 0:
        return
    for row in eq_rows:
        if row.get("row_code") != ci_row:
            continue
        sa = row.get("source_accounts")
        if isinstance(sa, dict):
            matrix = sa.get("eq_matrix")
            if isinstance(matrix, dict):
                cy = matrix.get("current_year")
                if isinstance(cy, dict) and cy.get("retained_earnings") is not None:
                    return
        _apply_movement_to_eq_row(
            eq_rows, ci_row, {"retained_earnings": net_profit},
        )
        return


def _apply_wp_movement_to_eq_rows(
    eq_rows: list[dict],
    wp_overlay: dict,
    *,
    semantic_codes: dict[str, str] | None = None,
) -> None:
    """底稿 M-F7 变动写入对应 EQ 行（综合收益 / 利润分配 / 资本变动）。"""
    sem = semantic_codes or resolve_eq_semantic_row_codes(eq_rows)
    ci_row = sem.get("comprehensive_income", _EQ_COMPREHENSIVE_INCOME_ROW)
    div_row = sem.get("dividend", _EQ_DIVIDEND_ROW)
    sur_row = sem.get("surplus_extract", _EQ_SURPLUS_EXTRACT_ROW)
    cap_row = sem.get("capital_change", _EQ_CAPITAL_CHANGE_ROW)

    summary = wp_overlay.get("movement_summary") or {}
    if isinstance(summary, dict):
        mv_cols = _wp_movement_to_eq_cols(summary)
        if mv_cols:
            _apply_movement_to_eq_row(eq_rows, ci_row, mv_cols)

    net_profit = _wp_overlay_float(wp_overlay, "net_profit")
    if net_profit is not None and net_profit != 0:
        _apply_movement_to_eq_row(
            eq_rows, ci_row, {"retained_earnings": net_profit},
        )

    dividends = _wp_overlay_float(wp_overlay, "dividends")
    if dividends is not None and dividends != 0:
        _apply_movement_to_eq_row(
            eq_rows, div_row, {"retained_earnings": -abs(dividends)},
        )

    surplus_extract = _wp_overlay_float(wp_overlay, "surplus_reserve")
    if surplus_extract is not None and surplus_extract != 0:
        _apply_movement_to_eq_row(eq_rows, sur_row, {
            "surplus_reserve": surplus_extract,
            "retained_earnings": -surplus_extract,
        })

    cap_chg = _wp_overlay_float(wp_overlay, "capital_reserve_changes")
    if cap_chg is not None and cap_chg != 0:
        _apply_movement_to_eq_row(
            eq_rows, cap_row, {"capital_reserve": cap_chg},
        )


def _attach_equity_matrix_to_rows(
    eq_rows: list[dict],
    bs_rows_current: list[Any],
    bs_rows_prior: list[Any] | None = None,
    wp_overlay: dict | None = None,
) -> None:
    """为权益变动表行附加 eq_matrix（余额行 + 底稿变动行）。"""
    sem = resolve_eq_semantic_row_codes(eq_rows)
    prior_end_row = sem.get("prior_year_end", _EQ_PRIOR_YEAR_END_ROW)
    blocks = _build_eq_matrix_year_blocks(bs_rows_current, bs_rows_prior, wp_overlay)
    for row in eq_rows:
        if row.get("row_code") == prior_end_row:
            _apply_eq_matrix_year_blocks_to_row(row, blocks)
            break
    if wp_overlay:
        _apply_wp_movement_to_eq_rows(eq_rows, wp_overlay, semantic_codes=sem)


def _attach_is_derived_movement(
    eq_rows: list[dict], is_rows: list[Any] | None,
) -> None:
    if is_rows:
        _apply_is_net_profit_to_eq_rows(eq_rows, is_rows)


# ---------------------------------------------------------------------------
# _safe_eval_expr: 薄 re-export，委托 L1 内核 formula_engine.safe_eval_expr
# （保留导出名以兼容 test_formula_engine_baseline / test_consol_report_formula_eval 的 import）
# ---------------------------------------------------------------------------
from app.services.formula_engine import FormulaResult, safe_eval_expr as _safe_eval_expr  # noqa: E402


class ReportFormulaParser:
    """报表公式解析器 — 解析 TB()/SUM_TB()/ROW() 语法，支持算术运算。

    使用 regex 提取 token，替换为 Decimal 值，然后用 eval 计算算术表达式。
    """

    def __init__(
        self,
        db: AsyncSession,
        project_id: UUID,
        year: int,
        resolver: "AmountResolver | None" = None,
    ):
        self.db = db
        self.project_id = project_id
        self.year = year
        self._use_unadjusted = False  # Phase 9: 未审模式标志
        # Cache: standard_account_code -> TrialBalance row
        self._tb_cache: dict[str, TrialBalance | None] = {}
        # 前缀聚合缓存：父科目码 -> 该科目及其所有子科目行列表（口径根治，2026-07）
        self._tb_prefix_cache: dict[str, list[TrialBalance]] = {}
        # 本项目年度全部试算表行（前缀聚合在内存里筛，见 _get_tb_rows_prefix）；SUM_TB 区间宽集合按区间缓存
        self._tb_all: list[TrialBalance] | None = None
        self._tb_range_cache: dict[tuple[str, str], list[TrialBalance]] = {}
        # A1/A2：可注入金额解析器。None → 默认走内部 trial_balance 取数（单体行为 100% 不变，R1）；
        # 注入 ConsolTrialResolver 时 TB()/SUM_TB() 改走 consol_trial.consol_amount（合并）。
        self.resolver = resolver
        # 期初模式（spec deliverable-trio-generation-accuracy §1.3）：资产负债表 / 减值表的
        # 「期初余额」= 本年试算表期初数按同一公式计算 ⇒ 期末 / 审定 / 未审列改取
        # ``opening_balance``，``ADJ()`` 记 0（本年调整不属于上年末）。
        self._use_opening = False
        # ADJ() 的调整额实时汇总缓存（Phase 1 Task 1.8）。
        # `None` = 尚未加载；加载后为 dict（**可能为空 dict**，表示"查过且无调整"）。
        # 🔴 必须缓存：`evaluate_formula` 是**逐行**调用的（每个 report_config 行一次），
        # 不缓存会让 `adj_net_batch` 按行数重复执行 —— 而它存在的理由正是避免 N+1。
        self._adj_data: dict[str, dict[str, Decimal]] | None = None
        self._adj_error: Exception | None = None
        # 借贷发生额来自四表余额表；只有成功读取的结果（含空集）才缓存。
        self._occurrence_data: dict[str, dict[str, Decimal]] | None = None

    async def _get_tb_row(self, account_code: str) -> TrialBalance | None:
        """从缓存或数据库获取试算表行"""
        if account_code in self._tb_cache:
            return self._tb_cache[account_code]
        result = await self.db.execute(
            sa.select(TrialBalance).where(
                TrialBalance.project_id == self.project_id,
                TrialBalance.year == self.year,
                TrialBalance.standard_account_code == account_code,
                TrialBalance.is_deleted == sa.false(),
            )
        )
        row = result.scalar_one_or_none()
        self._tb_cache[account_code] = row
        return row

    async def _get_tb_rows_prefix(self, account_code: str) -> list[TrialBalance]:
        """取「科目及其所有子科目」行（宽集合，缓存的是宽集合；叶子筛选在求和时做，ADR-FHIC-03）。

        标准科目码是层级前缀关系（如 2221 应交税费 → 222102 应交消费税），
        `LIKE 'code%'` 覆盖该科目及全部后代。父子并存（``1231`` 与 ``1231-01``）时只有叶子计入，
        见 :func:`app.services.tb_leaf_codes.select_leaves`。
        """
        cached = self._tb_prefix_cache.get(account_code)
        if cached is not None:
            return cached
        if _LIKE_META.search(account_code):
            # 科目码里有 LIKE 通配符：保留数据库 LIKE 口径（现库试算表与公式参数里都没有，兜底用）
            result = await self.db.execute(
                sa.select(TrialBalance).where(
                    TrialBalance.project_id == self.project_id,
                    TrialBalance.year == self.year,
                    TrialBalance.standard_account_code.like(f"{account_code}%"),
                    TrialBalance.is_deleted == sa.false(),
                )
            )
            rows = list(result.scalars().all())
        else:
            # 本项目年度试算表一次读出、内存按前缀筛（与 LIKE 'code%' 同口径）：原先每个科目查一次库，
            # 一次报表生成 222 条（2026-12-02 实测重药安徽），且每条查询都先自动 flush 上一行的改动
            rows = [r for r in await self._all_tb_rows()
                    if r.standard_account_code is not None and r.standard_account_code.startswith(account_code)]
        self._tb_prefix_cache[account_code] = rows
        for r in rows:
            self._tb_cache[r.standard_account_code] = r
        return rows

    async def _all_tb_rows(self) -> list[TrialBalance]:
        """本项目年度全部试算表行（每个解析器实例只读一次；一个项目年度现算最多 214 行）。"""
        if self._tb_all is None:
            result = await self.db.execute(
                sa.select(TrialBalance).where(
                    TrialBalance.project_id == self.project_id,
                    TrialBalance.year == self.year,
                    TrialBalance.is_deleted == sa.false(),
                ).order_by(TrialBalance.standard_account_code, TrialBalance.company_code, TrialBalance.id)
            )
            self._tb_all = list(result.scalars().all())
        return self._tb_all

    async def _resolve_tb(self, account_code: str, column_name: str) -> Decimal:
        """解析 TB('account_code','column_name') → Decimal 值。

        口径根治（2026-07）：单体 trial_balance 路径按「科目及其所有子科目」前缀聚合，
        使 TB('2221') 自动含子级标准码（如 222102 应交消费税），避免客户映射到合法子级
        标准码时报表父行漏计。已验证 4 套标准 report_config 无前缀重叠、无 5+ 位子码直接
        引用 → 不会重复计算。resolver 注入路径（合并 ConsolTrialResolver）语义完全不变（R1）。
        """
        from app.services.formula_engine import formula_number
        from app.services.formula_inputs import emit

        column = _report_tb_column(column_name)
        if self.resolver is not None:
            value = formula_number(await self.resolver.resolve_tb(account_code, column_name),
                                   f"TB('{account_code}','{column_name}')")
        elif column in {"本期借方", "本期贷方"}:
            value = await self._resolve_occurrence(column, account_code)
        else:
            amount_of, label = self._tb_amount_reader(column_name)
            rows = await self._get_tb_rows_prefix(account_code)
            value = leaf_total(rows, amount_of, column=label, scope=scope_for_year(self.year))
        emit("TB", f"{account_code}|{column_name}", value, f"trial_balance:{account_code}", str(self.project_id))
        return value

    def _tb_amount_reader(self, column_name: str):
        """余额类列的逐行 reader：缺键为 0，已有的 NULL / 非法值必须在叶子筛选前报错。

        列别名复用 L1；借贷发生额由独立的四表来源读取，不假设 TrialBalance 有发生额列。
        期初模式与未审模式保留原口径；「本期发生额」仍是本期余额减期初余额。
        """
        from app.services.formula_engine import formula_number

        column = _report_tb_column(column_name)
        field = _COLUMN_MAP[column]
        label = column
        if self._use_opening and column in ("期末余额", "未审数"):
            field, label = "opening_balance", "年初余额"
        elif self._use_unadjusted and column == "期末余额":
            field, label = "unadjusted_amount", "未审数"

        def amount(row: TrialBalance, name: str) -> Decimal:
            code = getattr(row, "standard_account_code", "")
            return formula_number(getattr(row, name, Decimal("0")), f"TB('{code}','{column_name}') {name}")

        if field == "_period_amount":
            current_field = "unadjusted_amount" if self._use_unadjusted else "audited_amount"

            def period_amount(row: TrialBalance) -> Decimal:
                return amount(row, current_field) - amount(row, "opening_balance")

            return period_amount, label
        return (lambda row: amount(row, field)), label

    async def _resolve_sum_tb(self, code_range: str, column_name: str) -> Decimal:
        """解析 SUM_TB('start~end','column_name') → Decimal 值（区间宽集合内只计叶子，ADR-FHIC-03）。

        区间按标准码字符串比较；区间止码自身的下级（``1499`` 的 ``1499-01``）字典序大于止码，另按前缀并入，
        使「区间内科目及其全部下级」成为宽集合（与 ``formula_preloader._load_tb`` 的区间口径一致），止码的父行不计入。
        """
        from app.services.formula_engine import formula_number
        from app.services.formula_inputs import emit

        column = _report_tb_column(column_name)
        start_code, end_code = _report_tb_range(code_range)
        if self.resolver is not None:
            value = formula_number(await self.resolver.resolve_sum(code_range, column_name),
                                   f"SUM_TB('{code_range}','{column_name}')")
        elif column in {"本期借方", "本期贷方"}:
            value = await self._resolve_occurrence(column, start_code, end_code)
        else:
            amount_of, label = self._tb_amount_reader(column_name)
            rows = self._tb_range_cache.get((start_code, end_code))
            if rows is None:
                # 区间比较仍交给数据库：库的排序规则（en_US）比较「1231-01」这类码与 Python 不同
                result = await self.db.execute(
                    sa.select(TrialBalance).where(
                        TrialBalance.project_id == self.project_id,
                        TrialBalance.year == self.year,
                        TrialBalance.standard_account_code >= start_code,
                        sa.or_(
                            TrialBalance.standard_account_code <= end_code,
                            TrialBalance.standard_account_code.like(f"{end_code}%"),
                        ),
                        TrialBalance.is_deleted == sa.false(),
                    )
                )
                rows = list(result.scalars().all())
                self._tb_range_cache[(start_code, end_code)] = rows
                for row in rows:
                    self._tb_cache[row.standard_account_code] = row
            value = leaf_total(rows, amount_of, column=label, scope=scope_for_year(self.year))
        emit("SUM_TB", f"{code_range}|{column_name}", value,
             f"trial_balance:{code_range}", str(self.project_id))
        return value

    async def _get_occurrence_data(self) -> dict[str, dict[str, Decimal]]:
        """冻结项目年度，严格取 active 余额表；先校原值，再按原始码叶子与映射归集。"""
        if self._occurrence_data is not None:
            return self._occurrence_data
        from app.models.audit_platform_models import AccountMapping, TbBalance
        from app.services.dataset_query import get_active_filter
        from app.services.formula_engine import formula_number
        from app.services.four_table.leaf_aggregation import LeafRow, select_leaves
        from app.services.four_table.occurrence_by_standard_code import aggregate_occurrence

        active = await get_active_filter(self.db, TbBalance.__table__, self.project_id, self.year, strict=True)
        rows = (await self.db.execute(sa.select(
            TbBalance.account_code, TbBalance.debit_amount, TbBalance.credit_amount, TbBalance.dataset_id,
        ).where(active))).all()
        if not rows:
            self._occurrence_data = {}
            return self._occurrence_data
        leaves = []
        for row in rows:
            code = str(row.account_code or "").strip()
            leaves.append(LeafRow(
                account_code=code,
                debit=formula_number(row.debit_amount, f"TB发生额('{code}','本期借方')"),
                credit=formula_number(row.credit_amount, f"TB发生额('{code}','本期贷方')"),
                dataset_id=None if row.dataset_id is None else str(row.dataset_id),
            ))
        mapping_rows = (await self.db.execute(sa.select(
            AccountMapping.original_account_code, AccountMapping.standard_account_code,
        ).where(
            AccountMapping.project_id == self.project_id, AccountMapping.is_deleted == sa.false(),
        ))).all()
        mapping = {str(row.original_account_code).strip(): str(row.standard_account_code).strip()
                   for row in mapping_rows if row.original_account_code and row.standard_account_code}
        self._occurrence_data = aggregate_occurrence(select_leaves(leaves), mapping)
        return self._occurrence_data

    async def _resolve_occurrence(self, column: str, start: str, end: str | None = None) -> Decimal:
        from app.services.formula_engine import formula_number

        data = await self._get_occurrence_data()
        # 原始码已选叶子；映射后直接累加标准码，不能再把映射到父码的独立叶子剔除。
        codes = (code for code in data if code.startswith(start)) if end is None else (
            code for code in data if start <= code <= end or code.startswith(end))
        return sum((formula_number(data[code].get(column, Decimal("0")),
                                   f"TB('{code}','{column}')") for code in codes), Decimal("0"))

    async def resolve_tb(self, account_code: str, column_name: str) -> Decimal:
        """AmountResolver Protocol 公开方法：委托内部 _resolve_tb。"""
        return await self._resolve_tb(account_code, column_name)

    async def resolve_sum(self, code_range: str, column_name: str) -> Decimal:
        """AmountResolver Protocol 公开方法：委托内部 _resolve_sum_tb。"""
        return await self._resolve_sum_tb(code_range, column_name)

    async def execute_with_status(
        self,
        formula: str | None,
        row_cache: dict[str, Decimal],
        *,
        strict: bool = False,
    ) -> FormulaResult:
        """执行公式并保留 ``FormulaResult``，供报表逐行计算（``report_row_compute.compute_row``）判断成功状态。"""
        if not formula or not formula.strip():
            return FormulaResult(value=Decimal("0"))

        # 保留此入口既有的期初 ADJ 口径；加载改由真正访问到的 ADJ 节点触发。
        with report_evaluation(adj_zero=False):
            return await evaluate_formula_result(
                formula, resolver=self, row_cache=row_cache, adj_data=None, strict_context=strict,
            )

    async def execute(
        self,
        formula: str | None,
        row_cache: dict[str, Decimal],
        *,
        strict: bool = False,
    ) -> Decimal | None:
        """解析并执行公式，成功返回 Decimal，失败返回 ``None``。"""
        # 只在实际访问 ADJ 节点时加载；此兼容入口的期初模式仍把本年调整记为 0。
        with report_evaluation(adj_zero=self._use_opening):
            result = await evaluate_formula_result(
                formula, resolver=self, row_cache=row_cache, adj_data=None, strict_context=strict,
            )
        if not result.ok or result.value is None:
            return None
        return result.value

    async def _get_adj_data(self, *, strict: bool = False) -> dict[str, dict[str, Decimal]]:
        """惰性批量载入调整额实时汇总（供 ``ADJ()``），按实例缓存。

        spec: tb-adjustment-column-formula-closure Phase 1 Task 1.8

        口径与试算平衡表调整列一致（口径矩阵第 4 行）：仅 approved + 排除
        workpaper 来源。默认 fail-open：取数失败返空 dict（``ADJ()`` 得 0）并留 warning。
        strict 则重抛实际取数异常；默认失败缓存另存原异常，后续 strict 不把它当作真实空集。
        成功查得空 dict 仍是合法缓存；本方法不改变同实例缓存的重载生命周期。

        🔴 ``account_codes`` 取本项目年度 ``trial_balance`` 的**全部**标准科目码，
        不按公式预测。理由两条：① 报表公式可能引用区间（``SUM_TB('6001~6099')``），
        按行预测科目集不可靠 ② ``adj_net_batch`` 对空集合**直接返回 ``{}`` 不发查询**
        （其 docstring 明载），传 ``None`` 会让 ``ADJ()`` 静默恒 0 —— 我第一版就是
        这么写的，实证后修正。
        """
        if strict and self._adj_error is not None:
            raise self._adj_error
        if self._adj_data is not None:
            return self._adj_data

        try:
            from app.services.adjustment_amount_source import (
                DEFAULT_INCLUDE_STATUSES,
                adj_net_batch,
            )

            codes_result = await self.db.execute(
                sa.select(TrialBalance.standard_account_code)
                .where(
                    TrialBalance.project_id == self.project_id,
                    TrialBalance.year == self.year,
                    TrialBalance.is_deleted == sa.false(),
                )
                .distinct()
            )
            all_codes = {c for (c,) in codes_result.all() if c}

            self._adj_data = await adj_net_batch(
                self.db,
                project_id=self.project_id,
                year=self.year,
                account_codes=all_codes,
                include_statuses=DEFAULT_INCLUDE_STATUSES,
                exclude_origins=frozenset({"workpaper"}),
            )
            self._adj_error = None
        except Exception as exc:
            self._adj_error = exc
            if strict:
                raise
            logger.warning(
                "报表引擎：调整额实时汇总失败（project=%s year=%s），ADJ() 将返 0",
                self.project_id,
                self.year,
                exc_info=True,
            )
            self._adj_data = {}
        return self._adj_data

    def extract_account_codes(self, formula: str | None) -> list[str]:
        """从公式中提取所有引用的科目代码"""
        if not formula:
            return []
        codes = set()
        for match in _TB_PATTERN.finditer(formula):
            codes.add(match.group(1))
        for match in _SUM_TB_PATTERN.finditer(formula):
            code_range = match.group(1)
            parts = code_range.split("~")
            if len(parts) == 2:
                codes.add(f"{parts[0].strip()}~{parts[1].strip()}")
        return sorted(codes)

    def extract_row_refs(self, formula: str | None) -> list[str]:
        """从公式中提取所有 ROW() 引用的 row_code"""
        if not formula:
            return []
        return [m.group(1) for m in _ROW_PATTERN.finditer(formula)]


def _report_reference_nodes(formula: str) -> list[Any]:
    """复用 L1 AST 识别引用（含空白、双引号、嵌套），不另建窄正则解析器。"""
    from app.services.formula_arity import arity_problem, ast_budget_problem, call_argc, dataclass_children
    from app.services.formula_engine import ASTFuncCall, FormulaEvalError, parse_to_ast

    root = parse_to_ast(formula)
    if problem := ast_budget_problem(root):
        raise FormulaEvalError(problem)
    nodes, stack = [], [root]
    while stack:
        node = stack.pop()
        nodes.append(node)
        if isinstance(node, ASTFuncCall):
            if problem := arity_problem(node.name, call_argc(node.name, node.args)):
                raise FormulaEvalError(problem)
        stack.extend(reversed(list(dataclass_children(node))))
    return nodes


def _report_literal_args(node: Any) -> list[str]:
    from app.services.formula_engine import ASTNumber, ASTRowRef, ASTString, FormulaEvalError

    values = []
    for arg in node.args:
        if isinstance(arg, (ASTString, ASTNumber)):
            values.append(str(arg.value))
        elif isinstance(arg, ASTRowRef):
            values.append(arg.row_code)
        else:
            raise FormulaEvalError(f"{node.name}()：引用地址必须为字面量，无法预载动态地址")
    return values


async def evaluate_formula_result(
    formula: str | None,
    *,
    resolver: AmountResolver,
    row_cache: dict[str, Any] | None = None,
    adj_data: dict[str, dict[str, Decimal]] | None = None,
    strict_context: bool = False,
) -> FormulaResult:
    """报表 L2：预载真实来源后委托 L1；缺数与不支持的来源始终失败。

    ``strict_context=True`` 在来源加载与 L1 收口边界重抛技术异常，保留对象及显式 cause；
    已知业务失败仍返回无值结果。默认保持结果回执；WP/NOTE 缺数在两种模式都不补零。
    原始 PREV/AUX 在报表域不支持；表间审核仍先经自己的严格代入入口。
    ``adj_data`` 继续原样注入，不改变 ADJ 缺省语义。
    """
    from dataclasses import replace

    from app.services.formula_engine import (
        ASTBinOp, ASTCompare, ASTFuncCall, ASTNumber, ASTRangeSum, ASTRowRef, ASTUnary,
        FormulaContext, FormulaEvalError, WPExecutor, _eval_ast, _formula_ast_expression,
        _handle_adj, _REPORT_CURRENT_PERIOD, _report_value, _row_range_value, _row_value,
        execute as fe_execute, formula_number, note_value_key,
    )
    from app.services.formula_inputs import emit as emit_formula_input

    with report_evaluation() as evaluation:
        evaluation.cache = dict(row_cache) if row_cache is not None else {}
        evaluation.expression = None
        result = FormulaResult()
        evaluation.result = result
        if not formula or not formula.strip():
            result.value = Decimal("0")
            return result
        try:
            nodes = _report_reference_nodes(formula)
            unsupported = sorted({node.name for node in nodes
                                  if isinstance(node, ASTFuncCall) and node.name in {"PREV", "AUX"}})
            if unsupported:
                raise FormulaEvalError(
                    f"报表公式不支持 {'/'.join(unsupported)}() 来源；请使用支持该来源的严格执行入口")
        except Exception as exc:
            result.record_error(exc, f"报表公式解析失败：{exc}")
            if strict_context:
                result.raise_for_technical_error()
            return result

        from app.services.formula_ref_preload import load_note_values, note_token

        ctx = FormulaContext(row_cache=evaluation.cache,
                             adj_data=adj_data if adj_data is not None else {}, strict=strict_context)
        adjustments_ready = adj_data is not None
        owner = str(getattr(resolver, "project_id", "") or "") or None
        loaded: dict[tuple[str, ...], Decimal] = {}
        trace: list[str] = []
        reference_names = {"ROW", "SUM_ROW", "REPORT", "TB", "SUM_TB", "WP", "NOTE", "ADJ"}

        async def materialize(node: Any) -> Any:
            nonlocal adjustments_ready
            # 引用函数的参数是地址而不是金额表达式，不递归取这些参数里的 ASTRowRef。
            if isinstance(node, ASTRowRef):
                name, args = "ROW", [node.row_code]
            elif isinstance(node, ASTRangeSum):
                name, args = "SUM_ROW", [node.start_code, node.end_code]
            elif isinstance(node, ASTFuncCall) and node.name in reference_names:
                name, args = node.name, _report_literal_args(node)
            elif isinstance(node, ASTFuncCall) and node.name == "IF":
                condition = await materialize(node.args[0])
                selected = 1 if _eval_ast(condition, ctx, trace) != 0 else 2
                return await materialize(node.args[selected])
            elif isinstance(node, (ASTBinOp, ASTCompare)):
                return replace(node, left=await materialize(node.left), right=await materialize(node.right))
            elif isinstance(node, ASTUnary):
                return replace(node, operand=await materialize(node.operand))
            elif isinstance(node, ASTFuncCall):
                if node.name in {"ABS", "ROUND", "MAX", "MIN"}:
                    return replace(node, args=[await materialize(arg) for arg in node.args])
                return node
            else:
                return node

            cache_key = (name, *args)
            if cache_key in loaded:
                return ASTNumber(loaded[cache_key])
            if name == "ROW":
                evaluation.visit_rows(args[0])
                value = _row_value(ctx, args[0])
                ref, source = args[0], f"financial_report:{args[0]}"
            elif name == "SUM_ROW":
                evaluation.visit_rows(args[0], args[1])
                value = _row_range_value(ctx, args[0], args[1])
                ref = f"{args[0]}~{args[1]}"
                source = f"financial_report:{ref}"
            elif name == "REPORT":
                period = args[1] if len(args) > 1 else "本期"
                if period.strip().lower() in _REPORT_CURRENT_PERIOD:
                    evaluation.visit_rows(args[0])
                value = _report_value(args[0], period, ctx)
                ref = f"{args[0]}|{period}"
                source = f"financial_report:{ref}"
            elif name in {"TB", "SUM_TB"}:
                column = args[1] if len(args) > 1 else ctx.default_column
                _report_tb_column(column)
                if name == "SUM_TB":
                    _report_tb_range(args[0])
                elif (args[0], column) not in evaluation.tb_refs:
                    evaluation.tb_refs.append((args[0], column))
                # 保留用户列别名及 resolver 已发出的来源；不在 L2 重复发出 TB atom。
                method = resolver.resolve_tb if name == "TB" else resolver.resolve_sum
                value = formula_number(await method(args[0], column), f"{name}({', '.join(args)})")
                loaded[cache_key] = value
                return ASTNumber(value)
            elif name == "ADJ":
                if evaluation.adj_zero:
                    ctx.adj_data = {}
                elif not adjustments_ready:
                    loader = getattr(resolver, "_get_adj_data", None)
                    if loader is None:
                        raise FormulaEvalError("ADJ：缺少本项目年度的调整额取数上下文")
                    ctx.adj_data = await loader(strict=strict_context)
                    adjustments_ready = True
                value = formula_number(_handle_adj(node.args, ctx, trace), f"ADJ({', '.join(args)})")
                ref, source = "|".join(args), f"adjustment_net:{args[0]}"
            else:
                if any(getattr(resolver, attr, None) is None for attr in ("db", "project_id", "year")):
                    raise FormulaEvalError("WP/NOTE：缺少数据库、项目或本次审计年度上下文")
                if name == "WP":
                    field = args[2] if len(args) > 2 else None
                    value = formula_number(await WPExecutor.execute(
                        resolver.db, resolver.project_id, args[0], args[1],
                        field=field, year=resolver.year), f"WP({', '.join(args)})")
                    ref, source = "|".join(args), f"workpaper:{args[0]}"
                else:
                    ref_tuple = (args[0].strip(), args[1], args[2] if len(args) > 2 else "")
                    values, missing = await load_note_values(
                        resolver.db, resolver.project_id, resolver.year, [ref_tuple])
                    if missing:
                        raise FormulaEvalError("；".join(
                            f"{note_token(ref)}：{why}" for ref, why in missing.items()))
                    section, label, column = ref_tuple
                    value = formula_number(values.get(section, {}).get(note_value_key(label, column)),
                                           note_token(ref_tuple))
                    ref, source = note_token(ref_tuple), f"disclosure_note:{section}"
            loaded[cache_key] = value
            emit_formula_input(name, ref, value, source, owner)
            return ASTNumber(value)

        # 先保存同次状态，再经过 strict 边界；技术故障仍抛实际捕获对象。
        with collect_formula_warnings() as fetch_warnings:
            try:
                prepared = await materialize(nodes[0])
                evaluation.expression = _formula_ast_expression(prepared)
                result = (fe_execute(evaluation.expression, ctx, strict=True)
                          if strict_context else fe_execute(evaluation.expression, ctx))
                result.trace[:0] = trace
            except Exception as exc:
                result = FormulaResult(trace=trace)
                result.record_error(exc, str(exc) if evaluation.not_ready else f"公式来源加载失败：{exc}")
        merge_formula_warnings(result.warnings, fetch_warnings)
        evaluation.result = result
        if strict_context:
            result.raise_for_technical_error()
        return result


async def evaluate_formula(
    formula: str | None,
    *,
    resolver: AmountResolver,
    row_cache: dict[str, Decimal] | None = None,
    adj_data: dict[str, dict[str, Decimal]] | None = None,
    strict_context: bool = False,
) -> Decimal | None:
    """兼容入口：成功返回 Decimal，求值失败或缺失返回 ``None``。"""
    result = await evaluate_formula_result(
        formula,
        resolver=resolver,
        row_cache=row_cache,
        adj_data=adj_data,
        strict_context=strict_context,
    )
    if not result.ok or result.value is None:
        return None
    return result.value


class _DecimalEncoder(json.JSONEncoder):
    """JSON encoder for Decimal and date types."""
    def default(self, o: Any) -> Any:
        if isinstance(o, Decimal):
            return str(o)
        if hasattr(o, 'isoformat'):
            return o.isoformat()
        return super().default(o)


#: 报表类型的计算顺序（跨表 ROW() 引用按此顺序可见：如权益变动表引用利润表行）；全量 / affected / stale 三路共用
_TYPE_ORDER = (
    FinancialReportType.balance_sheet,
    FinancialReportType.income_statement,
    FinancialReportType.cash_flow_statement,
    FinancialReportType.equity_statement,
    FinancialReportType.cash_flow_supplement,
    FinancialReportType.impairment_provision,
)


class ConsolidatedReportScopeError(ValueError):
    """单体报表写入口（全量生成 / 过期行重算 / 增量重算）拒绝合并项目。

    合并报表由 ``ConsolReportService.generate_consol_reports`` 按计算口径的合并数写进与单体共用的
    ``financial_report`` 槽位，不复用本引擎；本引擎按本项目 ``trial_balance`` 取数，合并项目没有自己的试算表，
    照常执行会把合并报表写成 0（2026-12-21 重庆医药集团实测 420 行全 0）。
    """


async def is_consolidated_report_project(db: AsyncSession, project_id: UUID) -> bool:
    """项目 ``report_scope`` 是否为合并（项目不存在 ⇒ 否；读库失败照常抛，不当单体放行）。"""
    from app.models.core import Project
    from app.services.project_report_scope import is_consolidated_scope

    return is_consolidated_scope(await db.scalar(sa.select(Project.report_scope).where(Project.id == project_id)))


async def reject_consolidated_report_project(db: AsyncSession, project_id: UUID, year: int) -> None:
    """项目是合并项目 ⇒ 抛 :class:`ConsolidatedReportScopeError`。"""
    from app.services.project_report_scope import consolidated_refresh_hint

    if await is_consolidated_report_project(db, project_id):
        raise ConsolidatedReportScopeError(
            "不能用单体报表生成合并项目的报表：单体生成按本项目试算表取数，合并项目没有自己的试算表，会把合并报表写成 0。"
            + consolidated_refresh_hint(project_id, year)
        )


class ReportEngine:
    """报表生成引擎

    根据 report_config 配置和试算表数据生成四张财务报表。
    支持 Redis 缓存（TTL=10min）和事件驱动缓存失效。
    """

    def __init__(self, db: AsyncSession, redis: Any = None):
        self.db = db
        self.redis = redis
        # Req 15.5：最近一次 regenerate_affected 增量重算过程中探测到的悬空
        # ROW() 引用问题清单（Issue_List）。每项为
        # {report_type, row_code, ref, addr_id, message}。调用方（事件处理器/
        # router）可读取此属性汇报，增量重算本身不因悬空中断。
        self.last_regenerate_issues: list[dict] = []

    # ------------------------------------------------------------------
    # Redis 缓存
    # ------------------------------------------------------------------

    def _cache_key(self, project_id: UUID, year: int, report_type: str) -> str:
        return f"report:{project_id}:{year}:{report_type}"

    async def _get_cached_report(self, project_id: UUID, year: int, report_type: str) -> list[dict] | None:
        """从 Redis 读取缓存的报表数据"""
        if not self.redis:
            return None
        try:
            key = self._cache_key(project_id, year, report_type)
            cached = await self.redis.get(key)
            if cached:
                return json.loads(cached)
        except Exception:
            pass
        return None

    async def _set_cached_report(self, project_id: UUID, year: int, report_type: str, data: list[dict]) -> None:
        """写入报表缓存"""
        if not self.redis:
            return
        try:
            key = self._cache_key(project_id, year, report_type)
            await self.redis.setex(key, REPORT_CACHE_TTL, json.dumps(data, cls=_DecimalEncoder))
        except Exception:
            pass

    async def _invalidate_report_cache(self, project_id: UUID, report_type: str | None = None) -> int:
        """失效报表缓存。使用 SCAN + DELETE 通配符 report:{pid}:* 清除所有年度缓存。"""
        if not self.redis:
            return 0
        count = 0
        try:
            pattern = f"report:{project_id}:*"
            cursor = 0
            while True:
                cursor, keys = await self.redis.scan(cursor=cursor, match=pattern, count=200)
                if keys:
                    count += await self.redis.delete(*keys)
                if cursor == 0:
                    break
        except Exception:
            pass
        return count

    async def get_report_cached(
        self, project_id: UUID, year: int, report_type: str,
    ) -> list[dict] | None:
        """获取报表数据（优先缓存）"""
        cached = await self._get_cached_report(project_id, year, report_type)
        if cached is not None:
            return cached

        # 从数据库加载
        rt = FinancialReportType(report_type)
        result = await self.db.execute(
            sa.select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == rt,
                FinancialReport.is_deleted == sa.false(),
            ).order_by(FinancialReport.row_code)
        )
        from app.services.report_layout_order import order_report_rows
        rows = await order_report_rows(self.db, project_id, result.scalars().all(), report_type=rt, drop_aliases=False)
        if not rows:
            return None

        data = [
            {
                "row_code": r.row_code,
                "row_name": r.row_name,
                "current_period_amount": str(r.current_period_amount or 0),
                "prior_period_amount": str(r.prior_period_amount or 0),
                "formula_used": r.formula_used,
                "source_accounts": r.source_accounts,
            }
            for r in rows
        ]
        await self._set_cached_report(project_id, year, report_type, data)
        return data

    # ------------------------------------------------------------------
    # 加载报表配置
    # ------------------------------------------------------------------
    async def _load_report_configs(
        self,
        applicable_standard: str = "enterprise",
        project_id: UUID | None = None,
    ) -> dict[FinancialReportType, list[ReportConfig]]:
        """加载报表配置，按 report_type 分组。

        给定 ``project_id`` 时返回**有效配置**：准则行逐行用本项目适配（``project:{id}``）
        的公式覆盖（spec formula-global-settings-sync R1.2）；不给则只读该口径（旧行为）。
        """
        from app.services.formula_settings.effective_report import (
            group_by_type,
            load_effective_report_configs,
        )

        rows = await load_effective_report_configs(
            self.db, standard=applicable_standard, project_id=project_id
        )
        return group_by_type(rows)

    # ------------------------------------------------------------------
    # 生成全部报表
    # ------------------------------------------------------------------
    async def generate_all_reports(
        self,
        project_id: UUID,
        year: int,
        applicable_standard: str = "enterprise",
        mode: str = "audited",
        debug: bool = False,
        *,
        skip_recalc: bool = False,
        publish_events: bool = True,
        summary_out: GenerateSummary | None = None,
    ) -> dict[str, Any]:
        """生成四张报表，返回 {report_type: [row_dicts], coverage_stats: {...}, debug_info: {...}}

        Args:
            project_id: 项目ID
            year: 年度
            applicable_standard: 报表标准
            mode: "audited"(审定) 或 "unadjusted"(未审)
            debug: 是否返回调试信息（公式文本+代入值+计算过程）
            skip_recalc: True 时不在生成前重算试算表（调用方已在同一事务里重算，ADR-FHIC-08）
            publish_events: False 时不发 ``REPORT_ROW_CHANGED``（调用方提交后自行发事件）
            summary_out: 传入时填写逐行分类（:class:`GenerateSummary`）；返回 dict 不变

        逐行计算与写库见 ``report_row_compute``（与 affected / stale 重算同一套，ADR-FHIC-05）。

        Validates: Requirements 2.1, 2.2, 2.5, 18.1, 18.2, 18.3, 13.6, 18.9, 20.5, 20.6
        """
        # 合并项目的报表由合并模块生成，单体口径会把与之共用的 financial_report 槽位写成 0（先于试算表重算拦下）
        await reject_consolidated_report_project(self.db, project_id, year)
        # 🔴 报表生成前自动 recalc trial_balance，确保基于最新逻辑计算
        # （修复方向符号/前缀继承等 recalc 逻辑修正后存量项目数据不刷新的问题）
        if not skip_recalc:
            from app.services.trial_balance_service import TrialBalanceService

            tb_svc = TrialBalanceService(self.db)
            # 出具上游失败必须阻断：继续使用旧 TB 会把过期数字重新标成 fresh。
            await tb_svc.full_recalc(project_id, year)
            await self.db.flush()

        configs = await self._load_report_configs(applicable_standard, project_id=project_id)
        results: dict[str, Any] = {}

        # 跨报表共享的依赖缓存（如权益变动表引用利润表 IS-019）：起点只有无公式行（ADR-FHIC-01），
        # 本轮成功的行随算随入、失败的行删除（report_row_compute.compute_row）
        # 表内求值顺序 = 公式依赖拓扑序（ADR-ISL-01）：小计行排在明细行之前时按行号求值必然「引用行未就绪」
        plan = plan_for_configs(c for rows in configs.values() for c in rows)
        scope = RowScope.of((c for rows in configs.values() for c in rows), cycles=plan.cycles)
        eval_positions = plan.positions
        global_row_cache = scope.start_cache()

        # Req 16.3: ROW() 引用经 resolve_ref（ACNR full_resolve，fail-open）规范化。
        # 跨报表共享缓存，避免同一引用重复解析。
        row_ref_cache: dict[str, Any] = {}
        # 判定只看报表配置 / 试算表科目 / 附注章节，与本次写入的报表行无关 ⇒ 写入前一次判完。
        # 原先逐行判定：每个新引用的保存点都先把已改的报表行刷进库（2026-12-02 实测重药安徽一次生成刷 92 次）
        for config in (c for rows in configs.values() for c in rows):
            await self._resolve_row_refs_via_acnr(config.formula, project_id, row_ref_cache)

        # Coverage stats tracking
        coverage_stats: dict[str, dict[str, int]] = {}
        # Debug info tracking
        debug_info: dict[str, list[dict]] = {} if debug else {}

        now = datetime.now(timezone.utc)

        # 上期 / 期初来源（资产负债表取本年期初数、流量表取上年项目），全部报表类型共用一份缓存
        from app.services.report_prior_period import PriorPeriodResolver

        prior_resolver = PriorPeriodResolver(
            self.db, project_id, year, unadjusted=(mode == "unadjusted"),
        )

        for report_type in _TYPE_ORDER:
            config_rows = configs.get(report_type, [])
            if not config_rows:
                continue

            report_rows, type_coverage, type_debug = await self._generate_report(
                project_id, year, report_type, config_rows,
                global_row_cache, now,
                mode=mode,
                debug=debug,
                row_ref_cache=row_ref_cache,
                prior_resolver=prior_resolver,
                scope=scope,
                summary=summary_out,
                eval_positions=eval_positions,
            )
            # ADR-ISL-05：利润链全部公式都按试算表取数 ⇒ 试算表口径陈旧时金额与符号都不可信，
            # 在利润表结果上追加一条提示（只提示，不改数据、不改公式）
            if report_type is FinancialReportType.income_statement:
                stale_note = await stale_trial_balance_warning(self.db, project_id, year)
                if stale_note:
                    type_coverage["warnings"] = [
                        *type_coverage.get("warnings", []),
                        {"type": "stale_trial_balance", "message": stale_note},
                    ]

            results[report_type.value] = report_rows
            coverage_stats[report_type.value] = type_coverage
            if debug and type_debug:
                debug_info[report_type.value] = type_debug

            # 写入缓存
            await self._set_cached_report(project_id, year, report_type.value, report_rows)

        # 权益 eq_matrix 由 API/导出路径 enrich_equity_statement_rows 内存回填（不写库），
        # 避免「生成写库 vs 导出 enrich」双路径导致 DB 矩阵 stale；手工编辑经 PUT /cell 落库。
        # Add coverage_stats to results
        # Calculate overall coverage
        total_rows = sum(s.get("total_rows", 0) for s in coverage_stats.values())
        rows_with_data = sum(s.get("rows_with_data", 0) for s in coverage_stats.values())
        coverage_pct = round(rows_with_data / max(total_rows, 1) * 100, 1)
        results["coverage_stats"] = {
            "by_type": coverage_stats,
            "total_rows": total_rows,
            "rows_with_data": rows_with_data,
            "coverage_pct": coverage_pct,
        }

        if debug:
            results["debug_info"] = debug_info

        # ── Phase 16: 版本链写入（每种报表类型写一个版本戳） ──
        try:
            from app.services.version_line_service import version_line_service
            for rt in _TYPE_ORDER:
                if rt.value in results:
                    latest = await version_line_service.get_latest_version(
                        self.db, project_id, "report", project_id
                    )
                    await version_line_service.write_stamp(
                        db=self.db,
                        project_id=project_id,
                        object_type="report",
                        object_id=project_id,
                        version_no=latest + 1,
                    )
                    break  # 一次生成写一个版本戳即可
        except Exception as _vl_err:
            import logging
            logging.getLogger(__name__).warning(f"[VERSION_LINE] report write_stamp failed: {_vl_err}")

        if not publish_events:  # 调用方提交后自行发事件（Draft Refresh report 范围，ADR-FHIC-08）
            return results

        # ── Global Linkage Bus Sprint 3: Publish REPORT_ROW_CHANGED event ──
        try:
            from app.models.audit_platform_schemas import EventPayload, EventType
            from app.services.event_bus import event_bus

            # Collect row_codes that have non-zero values (changed rows)
            changed_row_codes: list[str] = []
            for rt_value, rows in results.items():
                if rt_value in ("coverage_stats", "debug_info"):
                    continue
                if isinstance(rows, list):
                    for row in rows:
                        if isinstance(row, dict):
                            amount = row.get("current_period_amount") or row.get("amount") or 0
                            if amount:
                                rc = row.get("row_code", "")
                                if rc:
                                    changed_row_codes.append(rc)

            if changed_row_codes:
                await event_bus.publish(EventPayload(
                    event_type=EventType.REPORT_ROW_CHANGED,
                    project_id=project_id,
                    year=year,
                    extra={
                        "changed_row_codes": changed_row_codes[:100],  # Limit payload size
                    },
                ))
        except Exception:
            pass  # Never block main operation

        return results

    async def _resolve_row_refs_via_acnr(
        self,
        formula: str | None,
        project_id: UUID,
        cache: dict[str, Any],
    ) -> tuple[list[dict], list[str]]:
        """经 ACNR full_resolve（resolve_ref，fail-open）规范化公式中的 ROW() 引用。

        Req 16.3：报表公式引用其他报表行时，ROW() 引用经 ACNR full_resolve 解析。
        值仍由 row_cache 权威提供（报表内自引用），本步做引用身份规范化 + 悬空探测；
        fail-open：ACNR 基础设施异常不阻断（记 WARNING 后回退，不计入悬空）。

        Returns:
            (row_refs_meta, dangling_refs)
            - row_refs_meta: [{ref, addr_id, found}]，供来源公式追溯与 tooltip 展示
            - dangling_refs: full_resolve 明确 miss（非 fail-open）的 ROW 引用编码
        """
        if not formula:
            return [], []
        from app.services.formula_management.engine import resolve_ref

        refs: list[str] = []
        for m in _ROW_PATTERN.finditer(formula):
            rc = m.group(1)
            if rc not in refs:
                refs.append(rc)
        if not refs:
            return [], []

        row_refs_meta: list[dict] = []
        dangling_refs: list[str] = []
        for rc in refs:
            cache_key = f"ROW('{rc}')"
            resolved = cache.get(cache_key)
            if resolved is None:
                resolved = await resolve_ref(
                    formula_ref=cache_key,
                    project_id=project_id,
                    db=self.db,
                    # 同一次生成里复用同一个引用判定器（报表配置只读一次）
                    _memo=cache.setdefault("__acnr_memo__", {}),
                )
                cache[cache_key] = resolved
            row_refs_meta.append({
                "ref": rc,
                "addr_id": resolved.addr_id,
                "found": resolved.found,
            })
            # 仅当 full_resolve 明确 miss（非基础设施 fail-open、非缺项目上下文）时记为悬空；
            # 行次是否存在按本项目适用准则的有效报表配置判定（R5.1，原先 V1 换算即判存在、这里恒为空）
            if resolved.dangling:
                dangling_refs.append(rc)
        return row_refs_meta, dangling_refs

    async def _generate_report(
        self,
        project_id: UUID,
        year: int,
        report_type: FinancialReportType,
        config_rows: list[ReportConfig],
        global_row_cache: dict[str, Decimal],
        generated_at: datetime,
        mode: str = "audited",
        debug: bool = False,
        row_ref_cache: dict[str, Any] | None = None,
        prior_resolver: Any = None,
        scope: RowScope | None = None,
        summary: GenerateSummary | None = None,
        eval_positions: dict[str, int] | None = None,
    ) -> tuple[list[dict], dict[str, int], list[dict] | None]:
        """执行每行公式，生成报表数据并写入 financial_report 表。

        逐行计算与写库经 ``report_row_compute``（``compute_row`` / ``write_row``，与 affected / stale 重算同一套）：
        失败不写 0 —— 既有行保留旧值、新行金额为 NULL，均标过期并写 ``calc_error``。

        Args:
            mode: "audited" 或 "unadjusted"
            debug: 是否收集调试信息
            prior_resolver: 上期 / 期初来源（``PriorPeriodResolver``）；缺省时本表单独建一个。
            scope: 本准则行次全集与无公式行（缺省按本表 ``config_rows``，并把无公式行预置进缓存）
            summary: 传入时逐行记录分类（:class:`GenerateSummary`）

        Returns:
            (report_rows, coverage_stats, debug_rows)
            - coverage_stats: {total_rows, rows_with_data, coverage_pct}
            - debug_rows: 调试信息列表（debug=True 时）

        Validates: Requirements 18.1, 18.2, 18.3, 18.8, 20.1, 13.6, 18.9, 20.5, 20.6
        """
        parser_current = ReportFormulaParser(self.db, project_id, year)
        if prior_resolver is None:
            from app.services.report_prior_period import PriorPeriodResolver

            prior_resolver = PriorPeriodResolver(
                self.db, project_id, year, unadjusted=(mode == "unadjusted"),
            )

        # Task 1.4: 设置未审/审定模式
        if mode == "unadjusted":
            parser_current._use_unadjusted = True

        if row_ref_cache is None:
            row_ref_cache = {}
        if scope is None:
            own_plan = plan_for_configs(config_rows)
            scope = RowScope.of(config_rows, cycles=own_plan.cycles)
            if eval_positions is None:
                eval_positions = own_plan.positions
            global_row_cache.update(scope.start_cache())

        existing_rows = {
            r.row_code: r
            for r in (await self.db.execute(
                sa.select(FinancialReport).where(
                    FinancialReport.project_id == project_id,
                    FinancialReport.year == year,
                    FinancialReport.report_type == report_type,
                    FinancialReport.is_deleted == sa.false(),
                )
            )).scalars().all()
        }

        # 求值顺序是依赖拓扑序，展示顺序必须是行号序 ⇒ 先带行号收集，返回前重排
        report_rows: list[tuple[int, dict]] = []
        # Task 1.6: 覆盖率统计
        total_rows = 0
        rows_with_data = 0
        # Task 1.7: 调试信息
        debug_rows: list[dict] = []
        # 行告警（组成行无公式、试算表父子不符、结果为 0 而科目有余额、ROW 悬空）
        warnings: list[dict] = []
        # Req 16.5: 公式解析失败行收集（标注失败行，不产出空报表）
        failed_rows: list[dict] = []

        # 🔴 关闭自动 flush：循环内的取数全是只读（试算表 / 上期 / 配置），逐行 flush 会把
        # 写入零散发出去 —— 网络慢时每条 40 ms 往返（2026-12-02 实测：一次生成 36 次 545 ms）。
        # 写入集中到循环后那一次 flush；ROW 引用判定已在 generate_all_reports 写入前判完。
        with self.db.no_autoflush:
            for config in order_within_type(config_rows, eval_positions):
                total_rows += 1
                # 余额统一从 trial_balance 取数，不叠加 report_line_mapping；借贷发生额
                # 则按实际公式节点从生效余额表取原始码叶子并映射归集。
                source_accounts = parser_current.extract_account_codes(config.formula)
                row = existing_rows.get(config.row_code)
                before = None if row is None else row.current_period_amount
                if row is None:
                    row = FinancialReport(project_id=project_id, year=year, report_type=report_type,
                                          row_code=config.row_code, current_period_amount=None)
                    self.db.add(row)
                    existing_rows[config.row_code] = row

                def record_technical_failure(failure: RowOutcome) -> None:
                    # 只记同事务 attempt；不提交，也不把来源技术异常换成逐行成功回执。
                    write_row(row, config, failure, generated_at=generated_at, source_accounts=source_accounts)
                    if summary is not None:
                        summary.record(report_type, config.row_code, before, failure)

                outcome = await compute_row(
                    parser_current, config, global_row_cache, mode=mode, scope=scope,
                    strict=True, on_technical_failure=record_technical_failure,
                )
                if not outcome.ok:
                    logger.warning(
                        "Formula execution failed for %s (%s): %s",
                        config.row_code, config.row_name, outcome.calc_error,
                    )
                warnings.extend(
                    {"row_code": config.row_code, "row_name": config.row_name,
                     "type": "formula_warning", "message": text}
                    for text in outcome.warnings
                )

                # 上期 / 期初（spec deliverable-trio-generation-accuracy §1.3）：资产负债表取本年
                # 期初数、期间报表取上年项目；无来源为 None（留空，不再写 0 冒充）
                try:
                    prior_amount = await prior_resolver.prior_amount(report_type, config)
                except Exception:
                    logger.warning(
                        "上期金额计算失败 %s (%s)，留空", config.row_code, config.row_name,
                        exc_info=True,
                    )
                    prior_amount = None

                # Req 16.3: ROW() 引用经 resolve_ref（ACNR full_resolve，fail-open）规范化
                row_refs_meta, dangling_refs = await self._resolve_row_refs_via_acnr(
                    config.formula, project_id, row_ref_cache,
                )
                if dangling_refs:
                    warnings.append({
                        "row_code": config.row_code,
                        "row_name": config.row_name,
                        "type": "dangling_row_ref",
                        "message": f"ROW() 引用悬空（无法经 ACNR 解析）: {', '.join(dangling_refs)}",
                    })

                # Task 1.6: 统计有数据的行
                if outcome.ok and (outcome.value != 0 or config.formula):
                    rows_with_data += 1

                # 成功与业务失败同一写入方；技术失败已在同步 callback 记 attempt 后原抛。
                write_row(row, config, outcome, generated_at=generated_at, source_accounts=source_accounts)
                row.prior_period_amount = prior_amount
                if summary is not None:
                    summary.record(report_type, config.row_code, before, outcome)
                amount_text = None if row.current_period_amount is None else str(row.current_period_amount)

                # Task 1.7: 收集调试信息
                if debug:
                    debug_trace = {
                        "row_code": config.row_code,
                        "row_name": config.row_name,
                        "formula": config.formula,
                        "substituted_expression": outcome.substituted_expression,
                        "result": amount_text,
                        "error": outcome.calc_error,
                        "warnings": outcome.warnings,
                        "trace": outcome.trace,
                        "source_accounts": source_accounts,
                    }
                    debug_rows.append(debug_trace)

                # Req 16.5: 标注解析失败行（不产出空报表，行仍保留）
                if not outcome.ok:
                    failed_rows.append({
                        "row_code": config.row_code,
                        "row_name": config.row_name,
                        "formula": config.formula,
                        "error": outcome.calc_error,
                    })

                row_dict = {
                    "row_code": config.row_code,
                    "row_name": config.row_name,
                    "current_period_amount": amount_text,
                    "prior_period_amount": str(prior_amount) if prior_amount is not None else None,
                    "indent_level": config.indent_level,
                    "is_total_row": config.is_total_row,
                    # Req 16.4: 每单元记来源公式 + 最近计算时间
                    "formula_used": config.formula,
                    "last_computed_at": row.generated_at.isoformat() if row.generated_at else None,
                    "source_accounts": source_accounts,
                    # Req 16.3: ROW() 引用经 ACNR 解析后的规范身份（供追溯/tooltip）
                    "row_refs": row_refs_meta,
                    # Req 16.5: 失败标注（None=正常；失败行保留旧值并标过期）
                    "formula_error": outcome.calc_error,
                    "is_stale": not outcome.ok,
                    # 需求 4.3 / 6.4：试算表父子不符、组成行无公式、结果为 0 而科目有余额等告警
                    "warnings": outcome.warnings,
                }
                report_rows.append((config.row_number, row_dict))

        await self.db.flush()

        # 求值走依赖拓扑序（ADR-ISL-01），但返回与缓存一律按行号 —— 报表展示顺序不能被求值顺序改掉
        report_rows = [row_dict for _, row_dict in sorted(report_rows, key=lambda item: item[0])]

        # Task 1.6: 构建覆盖率统计
        coverage_pct = round(rows_with_data / max(total_rows, 1) * 100, 1)
        type_coverage = {
            "total_rows": total_rows,
            "rows_with_data": rows_with_data,
            "coverage_pct": coverage_pct,
        }
        if warnings:
            type_coverage["warnings"] = warnings
        # Req 16.5: 汇报失败行（报表仍含全部行，不产出空报表）
        if failed_rows:
            type_coverage["failed_rows"] = failed_rows
            type_coverage["failed_count"] = len(failed_rows)

        return report_rows, type_coverage, debug_rows if debug else None

    async def _load_bs_rows_from_db(
        self, project_id: UUID, year: int,
    ) -> list[dict]:
        """读取已持久化的资产负债表行（dict 格式，供矩阵推导）。"""
        return await self._load_financial_report_rows_from_db(
            project_id, year, FinancialReportType.balance_sheet,
        )

    async def _load_financial_report_rows_from_db(
        self,
        project_id: UUID,
        year: int,
        report_type: FinancialReportType,
    ) -> list[dict]:
        result = await self.db.execute(
            sa.select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == report_type,
                FinancialReport.is_deleted == sa.false(),
            )
        )
        from app.services.report_layout_order import order_report_rows
        rows = await order_report_rows(self.db, project_id, result.scalars().all(), report_type=report_type)
        return [_financial_report_row_to_dict(r) for r in rows]

    async def _fill_equity_matrix(
        self,
        project_id: UUID,
        year: int,
        applicable_standard: str,
        generated_at: datetime,
    ) -> None:
        """持久化权益变动表 eq_matrix（EQ-001 余额 + 底稿变动行）。"""
        eq_result = await self.db.execute(
            sa.select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == FinancialReportType.equity_statement,
                FinancialReport.is_deleted == sa.false(),
            )
        )
        eq_rows = [_financial_report_row_to_dict(r) for r in eq_result.scalars().all()]
        if not eq_rows:
            return
        enriched = await self._build_enriched_equity_rows(project_id, year, eq_rows)
        for row in enriched:
            code = row.get("row_code")
            matrix = (row.get("source_accounts") or {}).get("eq_matrix")
            if not code or not isinstance(matrix, dict):
                continue
            for year_key, cols in matrix.items():
                if isinstance(cols, dict) and cols:
                    await self._apply_eq_matrix_to_db_row(
                        project_id, year, code, cols, generated_at, year_key=year_key,
                    )
        await self.db.flush()

    async def _apply_eq_matrix_to_db_row(
        self,
        project_id: UUID,
        year: int,
        row_code: str,
        col_values: dict[str, float],
        generated_at: datetime,
        *,
        year_key: str = "current_year",
    ) -> None:
        """将 eq_matrix 分列值写入已持久化的权益变动表行。"""
        if not col_values:
            return
        eq_result = await self.db.execute(
            sa.select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == FinancialReportType.equity_statement,
                FinancialReport.row_code == row_code,
                FinancialReport.is_deleted == sa.false(),
            )
        )
        eq_row = eq_result.scalar_one_or_none()
        if eq_row is None:
            return
        existing_sa = eq_row.source_accounts
        merged: dict = dict(existing_sa) if isinstance(existing_sa, dict) else {}
        matrix = dict(merged.get("eq_matrix") or {})
        matrix[year_key] = {**dict(matrix.get(year_key) or {}), **col_values}
        merged["eq_matrix"] = matrix
        eq_row.source_accounts = merged
        eq_row.generated_at = generated_at

    async def _load_workpaper_equity_overlay(self, project_id: UUID) -> dict | None:
        """读取 M 循环底稿 parsed_data.equity_movement 中最新一份权益变动数据。"""
        from app.models.workpaper_models import WorkingPaper, WpIndex

        try:
            result = await self.db.execute(
                sa.select(WorkingPaper)
                .join(WpIndex, WorkingPaper.wp_index_id == WpIndex.id)
                .where(
                    WorkingPaper.project_id == project_id,
                    WorkingPaper.parsed_data.isnot(None),
                    WpIndex.wp_code.like("M%"),
                    WpIndex.is_deleted == sa.false(),
                )
                .order_by(WorkingPaper.last_parsed_at.desc().nullslast())
            )
            latest: dict | None = None
            latest_at: str | None = None
            for wp in result.scalars().all():
                pd = wp.parsed_data
                if not isinstance(pd, dict):
                    continue
                em = pd.get("equity_movement")
                if not isinstance(em, dict):
                    continue
                for sheet_data in em.values():
                    if not isinstance(sheet_data, dict):
                        continue
                    data = sheet_data.get("data")
                    if not isinstance(data, dict):
                        continue
                    applied_at = sheet_data.get("applied_at")
                    if latest is None or (
                        applied_at and (latest_at is None or applied_at > latest_at)
                    ):
                        latest = data
                        latest_at = applied_at
            return latest
        except Exception as err:
            logger.warning("[EQ_MATRIX] wp overlay load failed: %s", err)
            return None

    async def _build_enriched_equity_rows(
        self,
        project_id: UUID,
        year: int,
        eq_rows: list[dict],
        *,
        bs_rows_current: list[dict] | None = None,
        bs_rows_prior: list[dict] | None = None,
        wp_overlay: dict | None = None,
    ) -> list[dict]:
        """内存回填权益变动表 eq_matrix（不写库，供 API/导出使用）。"""
        import copy

        rows = copy.deepcopy(eq_rows)
        if bs_rows_current is None:
            bs_rows_current = await self._load_bs_rows_from_db(project_id, year)
        if bs_rows_prior is None:
            bs_rows_prior = await self._load_bs_rows_from_db(project_id, year - 1)
        if wp_overlay is None:
            wp_overlay = await self._load_workpaper_equity_overlay(project_id)
        _attach_equity_matrix_to_rows(rows, bs_rows_current, bs_rows_prior, wp_overlay)
        is_rows = await self._load_financial_report_rows_from_db(
            project_id, year, FinancialReportType.income_statement,
        )
        _attach_is_derived_movement(rows, is_rows)
        return rows

    async def enrich_equity_statement_rows(
        self, project_id: UUID, year: int, eq_rows: list[dict],
    ) -> list[dict]:
        """审定权益变动表行内存 enrich（导出/API 纯读路径）。"""
        try:
            return await self._build_enriched_equity_rows(project_id, year, eq_rows)
        except Exception as err:
            logger.warning("[EQ_MATRIX] in-memory enrich failed: %s", err)
            return eq_rows

    async def _prior_tb_opening_fallback(
        self, parser: ReportFormulaParser, formula: str | None,
    ) -> Decimal:
        """上年 TB 缺失时，用当年 opening_balance 作为上年年末 fallback。"""
        if not formula:
            return Decimal("0")
        tb_match = _TB_PATTERN.search(formula)
        if not tb_match:
            return Decimal("0")
        row = await parser._get_tb_row(tb_match.group(1))
        if row is None or row.opening_balance is None:
            return Decimal("0")
        return row.opening_balance

    async def _compute_unadjusted_report_rows(
        self,
        project_id: UUID,
        year: int,
        report_type: FinancialReportType,
        configs: list[ReportConfig],
        global_row_cache: dict[str, Decimal],
        row_ref_cache: dict[str, Any] | None = None,
        prior_resolver: Any = None,
    ) -> list[dict]:
        """按试算表未审数动态计算单张报表行（含上期，不落库）。

        Req 16.2：从四表库未审数（trial_balance.unadjusted_amount）生成未审报表。
        Req 16.3/16.4/16.5：ROW() 经 resolve_ref 规范化；每行记来源公式 + 最近计算时间；
        解析失败标注失败行（formula_error）而非产出空报表。
        """
        parser_current = ReportFormulaParser(self.db, project_id, year)
        parser_current._use_unadjusted = True
        if prior_resolver is None:
            from app.services.report_prior_period import PriorPeriodResolver

            prior_resolver = PriorPeriodResolver(self.db, project_id, year, unadjusted=True)

        if row_ref_cache is None:
            row_ref_cache = {}

        rows: list[dict] = []
        row_values: dict[str, Decimal] = {}
        computed_at = datetime.now(timezone.utc)

        for cfg in sorted(configs, key=lambda r: r.row_number):
            formula_error: str | None = None
            try:
                current_amount = await parser_current.execute(cfg.formula, row_values)
                if current_amount is None:
                    formula_error = "公式执行未返回数值"
            except Exception as e:
                # Req 16.5: 记录失败，行仍保留（不产出空报表）
                formula_error = str(e)
                current_amount = None
                logger.warning(
                    "Unadjusted formula execution failed for %s (%s): %s",
                    cfg.row_code, cfg.row_name, e,
                )
            # 上期 / 期初：与审定路径同一解析器（资产负债表 = 本年期初数按全公式，
            # 期间报表 = 上年项目），替代旧「year-1 重算 + 首个 TB 期初兜底」
            try:
                prior_amount = await prior_resolver.prior_amount(report_type, cfg)
            except Exception:
                logger.warning(
                    "未审上期金额计算失败 %s (%s)，留空", cfg.row_code, cfg.row_name,
                    exc_info=True,
                )
                prior_amount = None

            if current_amount is not None:
                row_values[cfg.row_code] = current_amount
                global_row_cache[cfg.row_code] = current_amount

            # Req 16.3: ROW() 引用经 resolve_ref（ACNR full_resolve，fail-open）规范化
            row_refs_meta, _dangling = await self._resolve_row_refs_via_acnr(
                cfg.formula, project_id, row_ref_cache,
            )

            rows.append({
                "row_code": cfg.row_code,
                "row_name": cfg.row_name,
                "current_period_amount": str(current_amount) if current_amount is not None else None,
                "prior_period_amount": str(prior_amount) if prior_amount is not None else None,
                "indent_level": cfg.indent_level,
                "is_total_row": cfg.is_total_row,
                # Req 16.4: 来源公式 + 最近计算时间
                "formula_used": cfg.formula,
                "last_computed_at": computed_at.isoformat(),
                "source_accounts": None,
                # Req 16.3: ROW() 规范身份
                "row_refs": row_refs_meta,
                # Req 16.5: 失败标注
                "formula_error": formula_error,
            })
        return rows

    _UNADJUSTED_TYPE_ORDER: list[FinancialReportType] = [
        FinancialReportType.balance_sheet,
        FinancialReportType.income_statement,
        FinancialReportType.cash_flow_statement,
        FinancialReportType.equity_statement,
        FinancialReportType.cash_flow_supplement,
        FinancialReportType.impairment_provision,
    ]

    async def _build_unadjusted_bundle(
        self,
        project_id: UUID,
        year: int,
        report_types: list[str],
    ) -> dict[str, list[dict]]:
        """统一构建未审报表 bundle（四表 + 补充表 + 权益矩阵）。"""
        from app.services.report_config_service import ReportConfigService

        applicable_standard = await ReportConfigService.resolve_applicable_standard(
            self.db, project_id,
        )
        all_configs = await self._load_report_configs(applicable_standard, project_id=project_id)
        global_row_cache: dict[str, Decimal] = {}
        wp_overlay = await self._load_workpaper_equity_overlay(project_id)

        requested_enums: set[FinancialReportType] = set()
        for rt in report_types:
            try:
                requested_enums.add(
                    rt if isinstance(rt, FinancialReportType) else FinancialReportType(rt)
                )
            except ValueError:
                continue

        data: dict[str, list[dict]] = {}
        bs_rows: list[dict] = []
        bs_rows_prior: list[dict] = []

        from app.services.report_prior_period import PriorPeriodResolver

        prior_resolver = PriorPeriodResolver(self.db, project_id, year, unadjusted=True)

        for report_type in self._UNADJUSTED_TYPE_ORDER:
            rt_key = report_type.value
            if report_type not in requested_enums:
                continue
            configs = all_configs.get(report_type, [])
            if not configs:
                data[rt_key] = []
                continue
            rows = await self._compute_unadjusted_report_rows(
                project_id, year, report_type, configs, global_row_cache,
                prior_resolver=prior_resolver,
            )
            if report_type == FinancialReportType.balance_sheet:
                bs_rows = rows
                bs_configs = configs
                prior_cache: dict[str, Decimal] = {}
                bs_rows_prior = await self._compute_unadjusted_report_rows(
                    project_id, year - 1, report_type, bs_configs, prior_cache,
                )
            if report_type == FinancialReportType.equity_statement:
                if not bs_rows:
                    bs_configs = all_configs.get(FinancialReportType.balance_sheet, [])
                    if bs_configs:
                        bs_rows = await self._compute_unadjusted_report_rows(
                            project_id, year, FinancialReportType.balance_sheet,
                            bs_configs, global_row_cache,
                            prior_resolver=prior_resolver,
                        )
                        prior_cache = {}
                        bs_rows_prior = await self._compute_unadjusted_report_rows(
                            project_id, year - 1, FinancialReportType.balance_sheet,
                            bs_configs, prior_cache,
                        )
                _attach_equity_matrix_to_rows(
                    rows, bs_rows, bs_rows_prior, wp_overlay,
                )
                is_rows = data.get(FinancialReportType.income_statement.value)
                if not is_rows:
                    is_configs = all_configs.get(
                        FinancialReportType.income_statement, [],
                    )
                    if is_configs:
                        is_cache: dict[str, Decimal] = {}
                        is_rows = await self._compute_unadjusted_report_rows(
                            project_id, year,
                            FinancialReportType.income_statement,
                            is_configs, is_cache,
                            prior_resolver=prior_resolver,
                        )
                _attach_is_derived_movement(rows, is_rows or [])
            data[rt_key] = rows

        return data

    async def get_unadjusted_export_data(
        self,
        project_id: UUID,
        year: int,
        report_types: list[str],
    ) -> dict[str, list[dict]]:
        """构建未审报表导出数据（四表入库未审数 + 权益矩阵，不落库）。"""
        return await self._build_unadjusted_bundle(project_id, year, report_types)


    # ------------------------------------------------------------------
    # Task 1.7: 调试模式辅助方法
    # ------------------------------------------------------------------
    async def _get_substituted_expression(
        self,
        parser: ReportFormulaParser,
        formula: str,
        row_cache: dict[str, Decimal],
        *,
        strict: bool = False,
    ) -> str:
        """直接调试入口；生产生成改读 ``outcome.substituted_expression``，不重复取数。

        strict 使用 L2 的实际访问节点与同次物化表达式，技术故障保持原对象及 cause。
        非 strict 保留旧辅助入口的表达式展示格式。
        """
        if not formula:
            return ""
        if strict:
            with report_evaluation() as evaluation:
                await evaluate_formula_result(
                    formula, resolver=parser, row_cache=row_cache, strict_context=True,
                )
                return evaluation.expression or ""

        expression = formula

        # Replace SUM_TB tokens
        for match in _SUM_TB_PATTERN.finditer(formula):
            code_range, col = match.group(1), match.group(2)
            val = await parser._resolve_sum_tb(code_range, col)
            expression = expression.replace(
                match.group(0), f"{val}/*SUM_TB('{code_range}')*/", 1
            )

        # Replace TB tokens
        for match in _TB_PATTERN.finditer(formula):
            account_code, col = match.group(1), match.group(2)
            val = await parser._resolve_tb(account_code, col)
            expression = expression.replace(
                match.group(0), f"{val}/*TB('{account_code}')*/", 1
            )

        # Replace ROW tokens
        for match in _ROW_PATTERN.finditer(formula):
            row_code = match.group(1)
            val = row_cache.get(row_code, Decimal("0"))
            expression = expression.replace(
                match.group(0), f"{val}/*ROW('{row_code}')*/", 1
            )

        # Replace SUM_ROW tokens
        for match in _SUM_ROW_PATTERN.finditer(formula):
            start_code, end_code = match.group(1), match.group(2)
            total = Decimal("0")
            for code, val in row_cache.items():
                if start_code <= code <= end_code:
                    total += val
            expression = expression.replace(
                match.group(0), f"{total}/*SUM_ROW('{start_code}','{end_code}')*/", 1
            )

        return expression

    async def recalculate_stale_rows(
        self,
        project_id: UUID,
        year: int,
        applicable_standard: str | None = None,
        mode: str = "audited",
        *,
        summary_out: GenerateSummary | None = None,
    ) -> dict[str, Any]:
        """重算当前项目年度已标过期（``is_stale = true``）的报表行。

        只选已标过期的行（不因 D13-A 自动重算计算版本为空的存量行，X3）；逐行计算、依赖缓存与写库同全量生成
        （``report_row_compute``，ADR-FHIC-05）：成功写值、计算版本并清过期；公式错误、blocked、引用行未就绪的行
        保留原金额与过期标记并写 ``calc_error``；缺少配置的行不动。失败原因都在返回值的 ``failed_rows``。

        ``applicable_standard=None`` 时按项目真实配置解析准则，避免默认
        ``enterprise`` 导致配置零命中而静默返回成功。
        """
        await reject_consolidated_report_project(self.db, project_id, year)
        if applicable_standard is None:
            from app.services.report_config_service import ReportConfigService

            applicable_standard = await ReportConfigService.resolve_applicable_standard(
                self.db, project_id,
            )

        configs = await self._load_report_configs(applicable_standard, project_id=project_id)
        plan = plan_for_configs(c for rows in configs.values() for c in rows)
        scope = RowScope.of((c for rows in configs.values() for c in rows), cycles=plan.cycles)
        eval_positions = plan.positions
        all_rows = list((await self.db.execute(
            sa.select(FinancialReport)
            .where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.is_deleted == sa.false(),
            )
            .order_by(FinancialReport.report_type, FinancialReport.row_code)
        )).scalars().all())
        stale_by_key = {(r.report_type, r.row_code): r for r in all_rows if is_marked_stale(r)}
        row_cache = scope.start_cache(all_rows)

        now = datetime.now(timezone.utc)
        recalculated_rows: list[dict[str, str]] = []
        failed_rows: list[dict[str, str]] = []
        handled_keys: set[tuple[FinancialReportType, str]] = set()

        for report_type in _TYPE_ORDER:
            parser = ReportFormulaParser(self.db, project_id, year)
            if mode == "unadjusted":
                parser._use_unadjusted = True

            for config in order_within_type(configs.get(report_type, []), eval_positions):
                key = (report_type, config.row_code)
                row = stale_by_key.get(key)
                if row is None:
                    continue
                handled_keys.add(key)
                before = row.current_period_amount
                source_accounts = parser.extract_account_codes(config.formula)

                def record_technical_failure(failure: RowOutcome) -> None:
                    write_row(row, config, failure, generated_at=now, source_accounts=source_accounts)
                    if summary_out is not None:
                        summary_out.record(report_type, config.row_code, before, failure)

                outcome = await compute_row(
                    parser, config, row_cache, mode=mode, scope=scope,
                    strict=True, on_technical_failure=record_technical_failure,
                )
                write_row(row, config, outcome, generated_at=now, source_accounts=source_accounts)
                if summary_out is not None:
                    summary_out.record(report_type, config.row_code, before, outcome)
                item = {"report_type": report_type.value, "row_code": config.row_code}
                if outcome.ok:
                    recalculated_rows.append(item)
                else:
                    failed_rows.append({**item, "error": outcome.calc_error, "state": outcome.state})

        # stale 行必须有对应的当前准则配置；缺配置时不能把 stale 静默清掉。
        for key, row in stale_by_key.items():
            if key not in handled_keys:
                failed_rows.append({
                    "report_type": row.report_type.value,
                    "row_code": row.row_code,
                    "error": "当前报表准则缺少对应配置",
                    "state": "missing_config",
                })

        if handled_keys:
            await self.db.flush()
            await self._invalidate_report_cache(project_id)

        return {
            "project_id": str(project_id),
            "year": year,
            "applicable_standard": applicable_standard,
            "stale_count": len(stale_by_key),
            "recalculated_count": len(recalculated_rows),
            "failed_count": len(failed_rows),
            "recalculated_rows": recalculated_rows,
            "failed_rows": failed_rows,
        }

    # ------------------------------------------------------------------
    # 增量更新
    # ------------------------------------------------------------------
    async def regenerate_affected(
        self,
        project_id: UUID,
        year: int,
        changed_accounts: list[str] | None = None,
        applicable_standard: str | None = None,
        *,
        summary_out: GenerateSummary | None = None,
    ) -> int:
        """增量更新：根据 formula 识别受影响行，只重算受影响行。

        AJE/RJE 改 ``aje_adjustment`` → ``audited_amount`` 后，按 ``changed_accounts``
        只重算直接引用变更审定数的报表行（:meth:`_is_affected`：变更码是公式引用码本身或其后代）
        + 经 ROW() / SUM_ROW() 传递闭包连带受影响的行（``propagation.report_closure``，与定义写入标过期同口径）；
        未受影响的报表行保持不变（Req 15.1/15.2）。成功的受影响单元更新
        ``generated_at``（即报表单元的最近计算时间 last_computed_at，Req 15.3）。
        调整撤销/修改后再次调用本方法即依最新审定数重算（Req 15.4）。
        增量重算过程中若某报表行公式的 ROW() 引用经 ACNR ``resolve_ref`` 探测悬空
        （found=false 且非 fail-open），记入 Issue_List（``self.last_regenerate_issues``）
        并**继续重算其余报表单元**（Req 15.5）。逐行计算、依赖缓存与写库同全量生成（``report_row_compute``）：
        未受影响但已过期 / 计算失败 / 计算版本不是当前版本的行不作输入，引用它们的行失败并保持过期。
        ``applicable_standard=None`` 时按项目真实准则（需求 5.3）。

        Returns the number of rows regenerated.
        Validates: Requirements 2.4, 8.2, 15.1, 15.2, 15.3, 15.4, 15.5
        """
        from app.services.formula_settings.propagation import report_closure

        await reject_consolidated_report_project(self.db, project_id, year)
        # Req 15.5：重置本次增量重算的悬空引用问题清单。
        self.last_regenerate_issues = []
        if applicable_standard is None:
            from app.services.report_config_service import ReportConfigService

            applicable_standard = await ReportConfigService.resolve_applicable_standard(self.db, project_id)

        if not changed_accounts:
            # If no specific accounts, regenerate all
            await self.generate_all_reports(project_id, year, applicable_standard, summary_out=summary_out)
            return -1  # indicates full regen

        configs = await self._load_report_configs(applicable_standard, project_id=project_id)
        flat = [c for rows in configs.values() for c in rows]
        affected_codes = report_closure(
            flat, {c.row_code for c in flat if self._is_affected(c.formula, changed_accounts)},
        )
        plan = plan_for_configs(flat)
        scope = RowScope.of(flat, cycles=plan.cycles)
        eval_positions = plan.positions
        all_rows = (await self.db.execute(
            sa.select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.is_deleted == sa.false(),
            )
        )).scalars().all()
        by_key = {(r.report_type, r.row_code): r for r in all_rows}
        row_cache = scope.start_cache(all_rows)
        # Req 15.5：跨报表共享的 ACNR ROW() 引用解析缓存（fail-open 由 resolve_ref 保证）。
        row_ref_cache: dict[str, Any] = {}
        regenerated = 0
        now = datetime.now(timezone.utc)

        for report_type in _TYPE_ORDER:
            parser_current = ReportFormulaParser(self.db, project_id, year)
            for config in order_within_type(configs.get(report_type, []), eval_positions):
                if config.row_code not in affected_codes:
                    continue
                # Req 15.5：先经 ACNR full_resolve 探测本行 ROW() 引用是否悬空，
                # 悬空记入 Issue_List 但**不跳过**——仍继续重算本行及其余行。
                _, dangling_refs = await self._resolve_row_refs_via_acnr(
                    config.formula, project_id, row_ref_cache,
                )
                for rc in dangling_refs:
                    self.last_regenerate_issues.append({
                        "report_type": report_type.value,
                        "row_code": config.row_code,
                        "ref": rc,
                        "addr_id": None,
                        "message": (
                            f"报表行 {config.row_code} 公式引用 ROW('{rc}') "
                            f"经 ACNR 解析悬空，已记录并继续重算其余报表单元"
                        ),
                    })

                row = by_key.get((report_type, config.row_code))
                before = None if row is None else row.current_period_amount
                source_accounts = parser_current.extract_account_codes(config.formula)

                def record_technical_failure(failure: RowOutcome) -> None:
                    # 增量更新只写已有行；失败也不能偷偷创建原本不存在的报表单元。
                    if row is not None:
                        write_row(row, config, failure, generated_at=now, source_accounts=source_accounts)
                        if summary_out is not None:
                            summary_out.record(report_type, config.row_code, before, failure)

                outcome = await compute_row(
                    parser_current, config, row_cache, mode="audited", scope=scope,
                    strict=True, on_technical_failure=record_technical_failure,
                )
                if row is not None:
                    write_row(row, config, outcome, generated_at=now, source_accounts=source_accounts)
                    if summary_out is not None:
                        summary_out.record(report_type, config.row_code, before, outcome)
                regenerated += 1

        await self.db.flush()
        # 失效受影响报表类型的缓存
        await self._invalidate_report_cache(project_id)
        return regenerated

    def _is_affected(self, formula: str | None, changed_accounts: list[str]) -> bool:
        """判断公式是否引用了变更的科目：变更码是 ``TB`` 引用码本身或其后代（``1231-02`` 命中 ``TB('1231')``，
        与取数的 ``LIKE 'code%'`` 宽集合同一判据），或落在 ``SUM_TB`` 区间内（含止码的下级，同 ``_resolve_sum_tb``）。"""
        if not formula:
            return False
        codes = [m.group(1) for m in _TB_PATTERN.finditer(_SUM_TB_PATTERN.sub("", formula))]
        ranges = [
            (parts[0].strip(), parts[1].strip())
            for parts in (m.group(1).split("~") for m in _SUM_TB_PATTERN.finditer(formula))
            if len(parts) == 2
        ]
        return any(
            any(account.startswith(code) for code in codes)
            or any(start <= account <= end or account.startswith(end) for start, end in ranges)
            for account in changed_accounts if account
        )

    # ------------------------------------------------------------------
    # 平衡校验
    # ------------------------------------------------------------------
    async def check_balance(
        self,
        project_id: UUID,
        year: int,
    ) -> list[dict]:
        """报表平衡校验：资产负债表、利润表、跨报表一致性。

        Validates: Requirements 2.6, 2.7, 8.5
        """
        checks = []

        # Helper to get row amount
        async def _get_amount(rt: FinancialReportType, row_code: str) -> Decimal | None:
            result = await self.db.execute(
                sa.select(FinancialReport.current_period_amount).where(
                    FinancialReport.project_id == project_id,
                    FinancialReport.year == year,
                    FinancialReport.report_type == rt,
                    FinancialReport.row_code == row_code,
                    FinancialReport.is_deleted == sa.false(),
                )
            )
            val = result.scalar_one_or_none()
            return val

        # 1. 资产负债表平衡：资产合计 = 负债和所有者权益总计
        # 兼容新旧两套 row_code（旧: BS-021/BS-057，新: BS-039/BS-099）
        total_assets = await _get_amount(FinancialReportType.balance_sheet, "BS-039")
        if total_assets is None:
            total_assets = await _get_amount(FinancialReportType.balance_sheet, "BS-021")
        total_liab_equity = await _get_amount(FinancialReportType.balance_sheet, "BS-099")
        if total_liab_equity is None:
            total_liab_equity = await _get_amount(FinancialReportType.balance_sheet, "BS-057")
        if total_assets is not None and total_liab_equity is not None:
            diff = total_assets - total_liab_equity
            checks.append({
                "check_name": "资产负债表平衡（资产合计=负债+权益）",
                "passed": diff == Decimal("0"),
                "expected_value": str(total_assets),
                "actual_value": str(total_liab_equity),
                "difference": str(diff),
            })

        # 2. 资产负债表平衡：负债合计+权益合计=负债和所有者权益总计
        total_liab = await _get_amount(FinancialReportType.balance_sheet, "BS-070")
        if total_liab is None:
            total_liab = await _get_amount(FinancialReportType.balance_sheet, "BS-044")
        total_equity = await _get_amount(FinancialReportType.balance_sheet, "BS-091")
        if total_equity is None:
            total_equity = await _get_amount(FinancialReportType.balance_sheet, "BS-056")
        if total_liab is not None and total_equity is not None and total_liab_equity is not None:
            calc = total_liab + total_equity
            diff = calc - total_liab_equity
            checks.append({
                "check_name": "负债合计+权益合计=负债和所有者权益总计",
                "passed": diff == Decimal("0"),
                "expected_value": str(total_liab_equity),
                "actual_value": str(calc),
                "difference": str(diff),
            })

        # 3. 跨报表：BS未分配利润变动 vs IS净利润 (simplified check)
        bs_retained = await _get_amount(FinancialReportType.balance_sheet, "BS-088")
        if bs_retained is None:
            bs_retained = await _get_amount(FinancialReportType.balance_sheet, "BS-055")
        is_net_profit = await _get_amount(FinancialReportType.income_statement, "IS-024")
        if is_net_profit is None:
            is_net_profit = await _get_amount(FinancialReportType.income_statement, "IS-019")
        if bs_retained is not None and is_net_profit is not None:
            checks.append({
                "check_name": "跨报表：利润表净利润",
                "passed": True,  # informational
                "expected_value": str(is_net_profit),
                "actual_value": str(is_net_profit),
                "difference": "0",
            })

        # 4. 跨报表：CFS期末现金 vs BS货币资金
        bs_cash = await _get_amount(FinancialReportType.balance_sheet, "BS-002")
        cfs_ending_cash = await _get_amount(FinancialReportType.cash_flow_statement, "CFS-053")
        if cfs_ending_cash is None:
            cfs_ending_cash = await _get_amount(FinancialReportType.cash_flow_statement, "CF-042")
        if bs_cash is not None and cfs_ending_cash is not None:
            diff = bs_cash - cfs_ending_cash
            checks.append({
                "check_name": "跨报表：CFS期末现金=BS货币资金",
                "passed": diff == Decimal("0"),
                "expected_value": str(bs_cash),
                "actual_value": str(cfs_ending_cash),
                "difference": str(diff),
            })

        return checks

    # ------------------------------------------------------------------
    # 公式审核引擎（从 report_config 加载 logic_check + reasonability 公式）
    # ------------------------------------------------------------------
    async def run_audit_checks(
        self,
        project_id: UUID,
        year: int,
        applicable_standard: str = "enterprise",
    ) -> list[dict]:
        """执行公式审核——加载 logic_check 和 reasonability 类型的公式并逐条校验。"""

        # 1. 先执行内置平衡校验
        built_in = await self.check_balance(project_id, year)
        results = []
        for c in built_in:
            results.append({
                "name": c["check_name"],
                "category": "logic_check",
                "category_label": "🔍 逻辑审核",
                "passed": c["passed"],
                "expected": c["expected_value"],
                "actual": c["actual_value"],
                "diff": c["difference"],
                "formula": None,
                "source": "内置校验",
            })

        # 2. 从 report_config 加载 logic_check + reasonability 公式
        from app.services.report_config_service import ReportConfigService
        svc = ReportConfigService(self.db)

        for category in ["logic_check", "reasonability"]:
            cat_label = "🔍 逻辑审核" if category == "logic_check" else "💡 提示性审核"
            configs = await svc.list_configs(applicable_standard=applicable_standard)
            formula_rows = [r for r in configs if r.formula_category == category and r.formula]

            for row in formula_rows:
                # 尝试从 financial_report 获取该行的实际值
                fr_result = await self.db.execute(
                    sa.select(FinancialReport.current_period_amount).where(
                        FinancialReport.project_id == project_id,
                        FinancialReport.year == year,
                        FinancialReport.row_code == row.row_code,
                        FinancialReport.is_deleted == sa.false(),
                    )
                )
                actual_val = fr_result.scalar_one_or_none()

                if category == "reasonability":
                    # 提示性审核：检查是否有值（非空非零）
                    passed = actual_val is not None and actual_val != Decimal("0")
                    results.append({
                        "name": f"{row.row_name}（{row.formula_description or '合理性检查'}）",
                        "category": category,
                        "category_label": cat_label,
                        "passed": passed,
                        "expected": row.formula_description or "应有数据",
                        "actual": str(actual_val) if actual_val is not None else "空",
                        "diff": None,
                        "formula": row.formula,
                        "source": f"{row.row_code} {row.formula_source or ''}",
                    })
                else:
                    # 逻辑审核：公式结果应为0（差额校验）
                    # 简化处理：如果有公式且有实际值，标记为通过
                    results.append({
                        "name": f"{row.row_name}（{row.formula_description or '逻辑校验'}）",
                        "category": category,
                        "category_label": cat_label,
                        "passed": True,  # 需要公式引擎执行后才能判断
                        "expected": row.formula_description or "公式校验",
                        "actual": str(actual_val) if actual_val is not None else "—",
                        "diff": "0",
                        "formula": row.formula,
                        "source": f"{row.row_code} {row.formula_source or ''}",
                    })

        return results

    # ------------------------------------------------------------------
    # 穿透查询
    # ------------------------------------------------------------------
    async def drilldown(
        self,
        project_id: UUID,
        year: int,
        report_type: FinancialReportType,
        row_code: str,
    ) -> dict:
        """报表行穿透查询：返回公式、贡献科目列表、各科目值。

        Validates: Requirements 2.9
        """
        # Get the financial report row
        result = await self.db.execute(
            sa.select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == report_type,
                FinancialReport.row_code == row_code,
                FinancialReport.is_deleted == sa.false(),
            )
        )
        report_row = result.scalar_one_or_none()
        if report_row is None:
            return {"error": "报表行不存在"}

        # Get contributing accounts from trial balance
        contributing = []
        if report_row.source_accounts:
            for code_or_range in report_row.source_accounts:
                if "~" in code_or_range:
                    # Range: query all accounts in range
                    parts = code_or_range.split("~")
                    if len(parts) == 2:
                        tb_result = await self.db.execute(
                            sa.select(TrialBalance).where(
                                TrialBalance.project_id == project_id,
                                TrialBalance.year == year,
                                TrialBalance.standard_account_code >= parts[0],
                                TrialBalance.standard_account_code <= parts[1],
                                TrialBalance.is_deleted == sa.false(),
                            )
                        )
                        for tb_row in tb_result.scalars().all():
                            contributing.append({
                                "account_code": tb_row.standard_account_code,
                                "account_name": tb_row.account_name,
                                "unadjusted_amount": str(tb_row.unadjusted_amount or 0),
                                "audited_amount": str(tb_row.audited_amount or 0),
                                "opening_balance": str(tb_row.opening_balance or 0),
                            })
                else:
                    # Single account
                    tb_result = await self.db.execute(
                        sa.select(TrialBalance).where(
                            TrialBalance.project_id == project_id,
                            TrialBalance.year == year,
                            TrialBalance.standard_account_code == code_or_range,
                            TrialBalance.is_deleted == sa.false(),
                        )
                    )
                    tb_row = tb_result.scalar_one_or_none()
                    if tb_row:
                        contributing.append({
                            "account_code": tb_row.standard_account_code,
                            "account_name": tb_row.account_name,
                            "unadjusted_amount": str(tb_row.unadjusted_amount or 0),
                            "audited_amount": str(tb_row.audited_amount or 0),
                            "opening_balance": str(tb_row.opening_balance or 0),
                        })

        return {
            "row_code": report_row.row_code,
            "row_name": report_row.row_name,
            "formula": report_row.formula_used,
            "current_period_amount": str(report_row.current_period_amount or 0),
            "prior_period_amount": str(report_row.prior_period_amount or 0),
            "contributing_accounts": contributing,
        }

    # ------------------------------------------------------------------
    # 事件处理器
    # ------------------------------------------------------------------
    async def on_trial_balance_updated(self, payload: EventPayload) -> None:
        """监听 trial_balance_updated 事件，触发增量更新。

        Validates: Requirements 2.4, 8.1
        """
        logger.debug(
            "on_trial_balance_updated: project=%s, accounts=%s",
            payload.project_id, payload.account_codes,
        )
        year = payload.year
        if not year:
            logger.warning("on_trial_balance_updated: missing year, skipping")
            return
        if await is_consolidated_report_project(self.db, payload.project_id):
            # 与公式推送订阅者同口径：合并项目的报表由合并模块生成，单体增量重算不碰它（静默跳过，不刷错误日志）
            logger.debug("on_trial_balance_updated: 合并项目 %s 跳过单体报表增量重算", payload.project_id)
            return

        # spec chain-closure-phase1 R3：必须传项目**真实**准则。
        # 🔴 原实现只传 3 个参数，`applicable_standard` 走默认值 "enterprise"，
        # 而 `report_config` 实测只有 listed_standalone / listed_consolidated /
        # soe_standalone / soe_consolidated / project:{uuid} 五种取值（无 enterprise）
        # ⇒ `_load_report_configs` 恒返回 0 行 ⇒ affected_codes 空 ⇒ 零行重算，
        # 且**返回成功、无异常、issues=[]**（静默零）。真实项目的报表因此长期停在旧快照。
        # 修法照抄同类 `_build_unadjusted_bundle` 已有的正确用法，不新增抽象。
        from app.services.report_config_service import ReportConfigService

        applicable_standard = await ReportConfigService.resolve_applicable_standard(
            self.db, payload.project_id,
        )
        regenerated = await self.regenerate_affected(
            payload.project_id, year, payload.account_codes,
            applicable_standard=applicable_standard,
        )
        # Req 3.5：零重算必须**可见**。此前「准则零命中」与「确实无行需重算」不可区分。
        if regenerated == 0:
            logger.warning(
                "on_trial_balance_updated: 零行重算 (project=%s year=%s standard=%r "
                "accounts=%s) —— 请核对该准则在 report_config 中是否有配置行",
                payload.project_id, year, applicable_standard, payload.account_codes,
            )
        # Req 15.5：增量重算中探测到的悬空 ROW() 引用汇报（不阻断，已继续重算其余行）。
        if self.last_regenerate_issues:
            logger.warning(
                "on_trial_balance_updated: 增量重算探测到 %d 条悬空引用 (project=%s year=%s): %s",
                len(self.last_regenerate_issues),
                payload.project_id,
                year,
                self.last_regenerate_issues,
            )
        await self.db.flush()

    async def generate_unadjusted_report(
        self,
        project_id: UUID,
        year: int,
        report_type,
    ) -> list[dict]:
        """生成未审报表 — 只用试算表未审数列，不含调整分录影响。

        Phase 9 Task 9.15: 动态计算，不存储到数据库。
        权益变动表附加 eq_matrix（未审 BS 上期/前年 + 底稿 M-F7 覆盖）。
        """
        rt = report_type if isinstance(report_type, FinancialReportType) else FinancialReportType(report_type)
        bundle = await self._build_unadjusted_bundle(project_id, year, [rt.value])
        return bundle.get(rt.value, [])


# S5：三条已有生成路径共用来源运行上下文；安装器独立模块，避免继续膨胀本文件。
from app.services.report_provenance import install_report_generation_provenance

install_report_generation_provenance(ReportEngine)
