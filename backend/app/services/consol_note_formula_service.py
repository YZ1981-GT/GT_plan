"""合并附注单元格公式、差额与「按公式填入」（spec consol-elimination-single-source-push 任务 7，design §七，ADR-CSP-005）。

- 公式存 ``consol_note_formula``（模板级，soe / listed），语法同报表公式（``TB`` / ``SUM_TB`` / ``REPORT`` / ``ROW``）。
- 求值与合并报表同一函数：附注单元格作为「排在全部报表行之后」的伪行交给 ``report_values`` / ``node_report``，
  所以 ``REPORT('BS-002')`` 取到的就是同一节点同一度量的报表行值（design §7.2）。
- 种子只写两类可确定的公式（ADR-CSP-005），其余单元格保持手工：
  (a) 章节名 = 资产负债表 / 利润表项目名 ⇒ 该章主表唯一「合计」行 ⇒ ``REPORT('行次')``；
  (b) 表行对上单体附注模板行的科目码，且这些科目都是该章报表行公式的取数项 ⇒ 按报表公式的系数取这些科目
      （``TB('1601') - TB('1602')``）。科目不在报表行取数范围内的行不种 —— 单体模板的科目码有语义不符的
      （受限资产、供应商融资列报项目、备抵科目相加、6701 / 6702 互换），照搬就是错数。
  取数列见 ``value_column``（标题行库逐列语义；净额取账面价值、毛额取账面余额 / 公允价值，R6.7）；
  列分不出 / 多个合计行 ⇒ 不种并记原因。
- 种子幂等：只写 ``source='seed'``；人工公式（``manual``）不覆盖；人工删掉的种子不再补回；模板里已不存在的种子删除。
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

if TYPE_CHECKING:
    from app.schemas.consol_context import ConsolContext
    from app.services.consol_tree_service import TreeNode
    from app.services.consol_report_view_service import ViewContext

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_push_models import NOTE_TEMPLATE_TYPES, ConsolNoteFormula
from app.services.consol_calc_basis import (
    MEASURE_ADJUSTMENT,
    MEASURE_CONSOLIDATED,
    MEASURE_ELIM_EQUITY,
    MEASURE_ELIM_TRADE,
    MEASURE_INDIVIDUAL,
    node_measures,
    to_cents,
)
from app.services.consol_elimination_sheet_service import row_name_key
from app.services.consol_group_tree import KIND_AGGREGATE
from app.services.consol_report_values import (
    ReportRow,
    RowValue,
    analyze_formula,
    canonical_formula,
    load_report_rows,
    node_report,
    report_values,
    row_account_terms,
    term_matches,
)
from app.services.consol_tree_service import iter_nodes
from app.services.note_table_header_library import ColumnKey, column_keys, load_vocabulary, movement_kind
from app.services.consol_note_preload import resolve_record
from app.services.consol_note_no_formula import skip_no_formula
from app.services.consol_note_retired_cells import clear_retired, retired_cells
from app.services.consol_note_seed_alias_filter import drop_layout_aliases
from app.services.consol_note_protection import (
    ProtectionMetadataError,
    protected_cells,
    section_locked,
)

# 模板表结构工具（多级表头分组 / 列元数据 / 行类型 / 合计回填）在伴生模块（2026-11-04 抽出），原名保留给既有引用
from app.services.consol_note_template_utils import (  # noqa: F401
    _ensure_columns,
    _ensure_row_types,
    _infer_row_type,
    _is_embedded_header_row,
    _safe_float,
    backfill_total_rows,
    multi_header_to_column_groups,
)

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
NOTE_ROW_TYPE = "consol_note"   # 不在 REPORT_TYPE_ORDER 里 ⇒ ordered_rows 排在全部报表行之后
KIND_REPORT_TOTAL = "report_total"
KIND_ACCOUNT_CODES = "account_codes"
KIND_SUB_TABLE_TOTAL = "sub_table_total"
KIND_LABELS = {
    KIND_REPORT_TOTAL: "章节合计取报表行",
    KIND_ACCOUNT_CODES: "表行取科目",
    KIND_SUB_TABLE_TOTAL: "子表合计行求和",
}
SOURCE_LABELS = {"seed": "自动种子", "seed_sub": "子表种子", "manual": "人工"}

TOTAL_LABELS = frozenset({"合计", "总计"})
SEED_REPORT_TYPES = frozenset({"balance_sheet", "income_statement"})
# 五-5-1只有账面余额/坏账准备列，但差额户仍须承接 BS-006 的净额差异；
# 该差异按 R6.5 进合计并标待分配，不能把 value_column 的宁缺勿造规则全局放宽。
_REPORT_TOTAL_COLUMN_OVERRIDES = {("soe", "五-5-1"): 1}
MAX_ROW_INDEX = 999


class NoteFormulaError(ValueError):
    """请求与模板 / 企业树不符；``status`` 供路由转 400 / 404 / 409。"""

    def __init__(self, message: str, *, status: int = 400):
        super().__init__(message)
        self.status = status


def note_template_type(value: str | None) -> str:
    """项目模板类型 / 合并口径 ⇒ 合并附注模板（上市版 ⇒ listed，其余 ⇒ soe，与 ``consol_standard`` 同一判定）。"""
    text = (value or "").strip().lower()
    return "listed" if text in ("listed", "listed_consolidated") else "soe"


# ─────────────────────────────── 模板装载（mtime 缓存，只读） ───────────────────────────────

_JSON_CACHE: dict[Path, tuple[float, Any]] = {}


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    hit = _JSON_CACHE.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    data = json.loads(path.read_text(encoding="utf-8"))
    _JSON_CACHE[path] = (mtime, data)
    return data


def _raw_sections(template_type: str) -> list:
    """未归一化的模板 section 列表（走 ``_load_json`` 的 mtime 缓存）。"""
    data = _load_json(DATA_DIR / f"consol_note_sections_{template_type}.json")
    return data if isinstance(data, list) else []


def _normalize_sections(sections: list) -> tuple[dict, ...]:
    """就地归一化模板 section（幂等），返回 tuple 供缓存。

    归一化三件套（``_column_groups`` / ``columns`` / ``_row_types``）各自幂等早退，
    但**遍历 422 项本身**是重汇总的热点（实测 3,434 次调用 × 422 项 = 144.9 万次
    字典查找）。本函数由 :func:`consol_note_tables` 按 ``(template_type, mtime)``
    缓存调用，同一模板只归一化一次。
    """
    for section in sections:
        if not isinstance(section, dict):
            continue
        # 自动补齐 _column_groups
        if not section.get("_column_groups"):
            mh = section.get("multi_header")
            if mh:
                groups = multi_header_to_column_groups(mh)
                if groups:
                    section["_column_groups"] = groups
        # 自动补齐 columns 列元数据
        _ensure_columns(section)
        # 自动推导 _row_types
        _ensure_row_types(section)
    # tuple 防调用方就地 append/pop 污染缓存（既有 docstring：调用方不得修改返回值）
    return tuple(s for s in sections if isinstance(s, dict))


@lru_cache(maxsize=8)
def _tables_cached(template_type: str, stamp: float) -> tuple[dict, ...]:
    """按 ``(template_type, 文件 mtime)`` 缓存的归一化模板；``stamp`` 只用于失效。"""
    return _normalize_sections(_raw_sections(template_type))


def consol_note_tables(template_type: str) -> list[dict]:
    """合并附注表格模板（``consol_note_sections_{tt}.json``，一项一张表）。调用方不得修改返回值。

    归一化结果按 ``(template_type, mtime)`` 缓存（spec ``consol-note-reaggregate-perf`` P0-1）：
    同一模板文件在本进程内只遍历一次；文件被改写（mtime 变）自动换新键。
    返回 ``list``（缓存内部存 tuple）⇒ 既有调用方按 list 遍历 / 按 dict 取值的契约不变。
    """
    path = DATA_DIR / f"consol_note_sections_{template_type}.json"
    if not path.exists():
        return []
    return list(_tables_cached(template_type, path.stat().st_mtime))


def single_note_sections(template_type: str) -> list[dict]:
    """单体附注模板章节（``note_template_{tt}.json``，表行带 ``account_codes``）。"""
    data = _load_json(DATA_DIR / f"note_template_{template_type}.json")
    return data.get("sections", []) if isinstance(data, dict) else []


def find_table(template_type: str, section_id: str) -> dict | None:
    return next((t for t in consol_note_tables(template_type) if t.get("section_id") == section_id), None)


# ─────────────────────────────── 规范化 ───────────────────────────────

_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_WS = re.compile(r"[\s\u3000]+")


def header_key(value: Any) -> str:
    return _WS.sub("", _BR.sub("", str(value or "")))


def label_key(value: Any) -> str:
    """行标签比较键：与报表行名同一规范化（去空白、行首序号与 △ * 减： 其中：… 标记）。"""
    return row_name_key(value)


def _first_cell(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("label") or row.get("name") or "")
    if isinstance(row, (list, tuple)) and row:
        return str(row[0] or "")
    return ""


# ─────────────────────────────── 种子规划（纯函数） ───────────────────────────────


@dataclass(frozen=True)
class SeedCell:
    section_id: str
    row_index: int
    col_index: int
    formula: str
    kind: str
    description: str


@dataclass
class SeedPlan:
    template_type: str
    cells: list[SeedCell] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)   # {section_id, parent_section, reason}

    def count(self, kind: str) -> int:
        return sum(1 for c in self.cells if c.kind == kind)

    def tables(self, kind: str) -> int:
        return len({c.section_id for c in self.cells if c.kind == kind})


def report_rows_by_name(rows: Iterable[ReportRow]) -> tuple[dict[str, ReportRow], dict[str, str]]:
    """资产负债表 / 利润表有公式的行按行名分组（同组版式别名行先去掉）：唯一（同名各行公式相同）⇒ 取第一行；公式不同 ⇒ 不确定并给原因。"""
    groups: dict[str, list[ReportRow]] = {}
    for row in rows:
        text = (row.formula or "").strip()
        if row.report_type not in SEED_REPORT_TYPES or not text or analyze_formula(text).error:
            continue
        groups.setdefault(label_key(row.row_name), []).append(row)
    unique: dict[str, ReportRow] = {}
    ambiguous: dict[str, str] = {}
    for key, members in groups.items():
        if not key:
            continue
        members = drop_layout_aliases(members)  # 公式恰为 ROW('同组另一行') 的版式别名行不算不一致（PHASE3A C2 (b)）
        if len({canonical_formula(r.formula) for r in members}) == 1:
            unique[key] = members[0]
        else:
            ambiguous[key] = "、".join(f"{r.row_code}={canonical_formula(r.formula)}" for r in members)
    return unique, ambiguous


def value_column(table: dict, report_type: str, *, net: bool | None) -> tuple[int | None, str | None]:
    """取数列（R6.7）：按标题行库逐列语义（``column_keys``，与展示 / 审核同口径）选列。

    表头有空列名（没有表头文字的列可能属于相邻分组）⇒ 不种。期间：资产负债表项目取期末、利润表项目取本期；
    表里没有该期间的金额列时取同侧另一期间（未分配利润等资产负债表项目的附注用「本期金额」表头）。
    该期间的金额列（不含变动 / 比例 / 说明列）里：

    1. 纯期间列（期末余额 / 本期发生额，计量为空）唯一 ⇒ 取它；
    2. 否则按报表行口径取计量列（词表计量清单）：净额（``net``：公式里有减项，如固定资产 = 1601 − 1602）⇒ 唯一的
       账面价值列；毛额 ⇒ 唯一的账面余额 / 公允价值列，同期间又有账面价值列时只认账面余额（与账面价值并列的
       公允价值是另一项披露）。分组表的期末组首列多是账面余额，按组首列取会把净额种进毛额列；
    3. ``net`` 为 None（报表行公式展开不到科目，分不出净额 / 毛额）或计量列不唯一 ⇒ 不种，原因列出候选列。
    """
    vocab = load_vocabulary()
    keys = column_keys(table, vocab=vocab)
    blank = [k.label for k in keys[1:] if not k.path]
    if blank:   # 没有表头文字的列可能属于相邻分组（「本期数 | 空 | 上期数 | 空」），哪一列都定不了
        return None, f"表头有空列名（{'、'.join(blank)}），列不确定"
    periods = ("end", "cur") if report_type == "balance_sheet" else ("cur", "end")
    what = "期末" if periods[0] == "end" else "本期"
    candidates: list[ColumnKey] = []
    for period in periods:
        candidates = [k for k in keys[1:]
                      if k.kind == "amount" and k.period == period and movement_kind(k, vocab) is None]
        if candidates:
            break
    if not candidates:
        return None, f"没有{what}列（表头：{'、'.join(k.label for k in keys[1:])}）"
    pure = [k for k in candidates if not k.measure]
    if len(pure) == 1:
        return pure[0].index, None
    listing = "、".join(k.label for k in candidates)
    if pure:
        return None, f"{what}列不止一个（{listing}）"
    if net is None:
        return None, f"报表行公式展开不到科目，分不出净额 / 毛额，{what}列不确定（候选：{listing}）"
    note = ""
    if net:
        measures, word = vocab.net_measures, "账面价值"
    elif any(k.measure in vocab.net_measures for k in candidates):
        measures, word = vocab.gross_measures, "账面余额"
        aside = [k.label for k in candidates if k.measure in vocab.balance_measures - vocab.gross_measures]
        note = f"；与账面价值并列的{'、'.join(aside)}是另一项披露，不算余额" if aside else ""
    else:
        measures, word = vocab.balance_measures, "账面余额 / 公允价值"
    hits = [k for k in candidates if k.measure in measures]
    if len(hits) == 1:
        return hits[0].index, None
    side = "净额（公式有减项）" if net else "毛额"
    return None, f"报表行是{side}，{what}没有唯一的{word}列（候选：{listing}{note}）"


def _is_net(terms: dict[tuple, Decimal] | None) -> bool | None:
    """报表行（或表行自身取数）是不是净额：展开到科目后有负系数项；展开不到科目 ⇒ None（分不出）。"""
    return None if terms is None else any(coef < 0 for coef in terms.values())


def total_row(rows: Sequence[Any]) -> tuple[int | None, str | None]:
    hits = [i for i, r in enumerate(rows) if label_key(_first_cell(r)) in TOTAL_LABELS]
    if not hits:
        return None, "没有合计行"
    if len(hits) > 1:
        return None, "合计行不止一个"
    return hits[0], None


def _single_table(chapter_key: str, title: str, chapter_size: int, single: Sequence[dict]) -> dict | None:
    """单体附注模板里对应的表：章节名（或科目名）相同、表名相同；两边都只有一张表时不要求表名相同。"""
    for sec in single:
        if chapter_key not in {label_key(sec.get("section_title")), label_key(sec.get("account_name"))}:
            continue
        tables = sec.get("tables") or []
        named = [t for t in tables if label_key(t.get("name")) == label_key(title)]
        if named:
            return named[0]
        if len(tables) == 1 and chapter_size == 1:
            return tables[0]
    return None


def _term_formula(parts: list[tuple[Decimal, str, str]]) -> str:
    out = ""
    for coef, code, column in parts:
        call = f"TB('{code}','{column}')"
        if coef > 0:
            out += call if not out else f" + {call}"
        else:
            out += f"-{call}" if not out else f" - {call}"
    return out


def _codes_parts(
    codes: Sequence[str], terms: dict[tuple, Decimal],
) -> tuple[list[tuple[Decimal, str, str]] | None, str | None]:
    """表行科目 ⇒ 按报表行公式的系数与取数列取数的 (系数, 科目, 取数列)；每个科目须恰落在报表行一个取数项里且系数为 ±1。"""
    parts: list[tuple[Decimal, str, str]] = []
    for code in codes:
        code = str(code or "").strip()
        hits = [(t, c) for t, c in terms.items() if term_matches(t, code)]
        if len(hits) != 1:
            return None, f"科目 {code} 不在该章报表行的取数范围内" if not hits else f"科目 {code} 落在报表行多个取数项里"
        term, coef = hits[0]
        if abs(coef) != 1:
            return None, f"科目 {code} 在报表行公式里的系数是 {coef}"
        parts.append((coef, code, term[-1]))   # 取数项末位即取数列（tb / sum_tb 同形）
    return (parts, None) if parts else (None, "没有科目")


def plan_seed(
    template_type: str,
    tables: Sequence[dict],
    single: Sequence[dict],
    report_rows: Sequence[ReportRow],
) -> SeedPlan:
    """两类种子公式（纯函数，design §7.1 + 本任务的可确定性约束）。同一单元格两类都中 ⇒ 取第一类。"""
    plan = SeedPlan(template_type)
    lines, ambiguous = report_rows_by_name(report_rows)
    terms_of = row_account_terms(report_rows)
    chapters: dict[str, list[dict]] = {}
    for t in tables:
        chapters.setdefault(t.get("parent_section") or "", []).append(t)
    taken: set[tuple[str, int, int]] = set()

    def skip(table: dict, reason: str) -> None:
        plan.skipped.append({"section_id": table.get("section_id"), "parent_section": table.get("parent_section"),
                             "title": table.get("title"), "reason": reason})

    def add(cell: SeedCell) -> None:
        key = (cell.section_id, cell.row_index, cell.col_index)
        if key not in taken:
            taken.add(key)
            plan.cells.append(cell)

    for chapter, members in chapters.items():
        key = label_key(chapter)
        row = lines.get(key)
        if row is None:
            if key in ambiguous:
                skip(members[0], f"同名报表行公式不一致（{ambiguous[key]}），不确定取哪一行")
            continue
        terms = terms_of.get(row.row_code)
        # (a) 主表（该章第一张表）合计行 ⇒ 报表行；取数列按报表行是净额还是毛额（R6.7）
        main = members[0]
        col, why_col = value_column(main, row.report_type, net=_is_net(terms))
        override_col = _REPORT_TOTAL_COLUMN_OVERRIDES.get((template_type, str(main.get("section_id") or "")))
        if col is None and override_col is not None:
            col, why_col = override_col, None
        total, why_total = total_row(main.get("rows") or [])
        if col is None or total is None:
            skip(main, why_col or why_total or "")
        else:
            add(SeedCell(main["section_id"], total, col, f"REPORT('{row.row_code}')", KIND_REPORT_TOTAL,
                         f"自动种子：「{chapter}」合计 = 合并报表 {row.row_code}「{row.row_name}」"))
        # (b) 表行对上单体模板行的科目码，且科目都是本章报表行的取数项（按报表公式系数）；
        #     取数列逐行按该行自身取数定（固定资产 = 1601 − 1602 是净额，库存现金 = 1001 是毛额）
        if not terms:
            continue
        for table in members:
            source = _single_table(key, table.get("title") or "", len(members), single)
            if source is None:
                continue
            codes_of = {label_key(r.get("label")): r.get("account_codes") or []
                        for r in source.get("rows") or [] if isinstance(r, dict)}
            for i, cells in enumerate(table.get("rows") or []):
                codes = codes_of.get(label_key(_first_cell(cells)))
                if not codes:
                    continue
                label = _first_cell(cells).strip()
                parts, why = _codes_parts(codes, terms)
                if parts is None:
                    skip(table, f"「{label}」{why}")
                    continue
                col, why_col = value_column(table, row.report_type, net=any(coef < 0 for coef, _c, _t in parts))
                if col is None:
                    skip(table, f"「{label}」{why_col}")
                    continue
                add(SeedCell(table["section_id"], i, col, _term_formula(parts), KIND_ACCOUNT_CODES,
                             f"自动种子：「{label}」= 科目 {'、'.join(codes)}（按合并报表 {row.row_code} 的取数口径）"))
    return plan


def plan_seed_sub(
    template_type: str,
    tables: Sequence[dict],
) -> SeedPlan:
    """子表种子公式规划（纯函数，**不落库**）：每张有合计行的子表，合计行各数值列种 SUM 公式。

    ⚠️ 本函数产出的种子**不写入 consol_note_formulas 表**——子表合计行由
    ``formula_push.engine._push_note_total``（运行时）自动计算，不需要持久化公式。
    保留本函数供规划/统计/未来跨表引用复用。

    与 plan_seed 互补：plan_seed 只处理主表的报表行映射，plan_seed_sub 处理所有子表的
    表内合计勾稽。

    spec: note-sub-table-formula-and-cross-check Phase 2
    """
    plan = SeedPlan(template_type)
    chapters: dict[str, list[dict]] = {}
    for t in tables:
        chapters.setdefault(t.get("parent_section") or "", []).append(t)

    for chapter, members in chapters.items():
        # 跳过只有一张表（主表）的章节——主表合计由 plan_seed 处理
        if len(members) <= 1:
            continue
        # 子表 = members[1:]
        for table in members[1:]:
            rows = table.get("rows") or []
            if not rows:
                continue
            # 定位合计行
            total_idx, _why = total_row(rows)
            if total_idx is None:
                continue
            # 定位数值列：有 _column_groups 时取 start 列开始，否则从 col 1 开始
            cg = table.get("_column_groups")
            headers = table.get("headers") or []
            if not headers:
                continue
            # 数值列 = 非标签列（col >= 1）中有内容的列
            value_cols: list[int] = []
            if cg:
                for g in cg:
                    start = g.get("start", 1)
                    span = g.get("span", 1)
                    value_cols.extend(range(start, start + span))
            else:
                value_cols = list(range(1, len(headers)))

            sid = table.get("section_id", "")
            title = table.get("title", "")
            for col in value_cols:
                if col >= len(headers):
                    continue
                col_name = str(headers[col]).strip() if col < len(headers) else f"第{col}列"
                # 数据行范围：合计行之前的所有行（跳过子表头行——row[0] 通常是子表头）
                data_start = 0
                # 检测子表头行：如果 rows[0] 的第一列 == headers[0]，说明第一行是子表头
                if rows and isinstance(rows[0], list) and rows[0]:
                    if str(rows[0][0]).strip() == str(headers[0]).strip():
                        data_start = 1
                    # 多行子表头
                    while data_start < total_idx:
                        row = rows[data_start]
                        if isinstance(row, list) and row and str(row[0]).strip() == str(headers[0]).strip():
                            data_start += 1
                        else:
                            break

                formula = f"SUM_ROWS({data_start},{total_idx - 1},{col})"
                plan.cells.append(SeedCell(
                    section_id=sid,
                    row_index=total_idx,
                    col_index=col,
                    formula=formula,
                    kind=KIND_SUB_TABLE_TOTAL,
                    description=f"子表种子：「{title}」合计行{col_name} = 数据行之和",
                ))

    return plan


# ─────────────────────────────── 种子落库（幂等） ───────────────────────────────


@dataclass
class SeedResult:
    template_type: str
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0
    kept_manual: int = 0
    suppressed: int = 0            # 人工删过的单元格：不再补回
    skipped: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in (
            "template_type", "created", "updated", "unchanged", "removed", "kept_manual", "suppressed", "skipped")}


async def _advisory(db: AsyncSession, key: str) -> None:
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key})


#: ????????? advisory namespace?`b"cnsn"`??? `note_section_write_kernel`
#: ? `b"note"`?`consol_push` ??????`workpaper_sync` ? `0x7770` ?????
_CONSOL_NOTE_LOCK_NAMESPACE = 0x636E736E


async def _lock_note_section(
    db: AsyncSession, project_id: UUID, year: int, section_id: str, node_key: str | None,
) -> bool:
    """???????? + ???? PG ??? advisory ??? PG ???? False??????

    B1 ??????? C2/C3 ????`fill_by_formula` ? `consol_note_data` ?????
    ???????????? ??
      ? HTTP `fill-by-formula` / `refresh` ????? `check_consol_lock`???????
         **??** PG ?????
      ? ?? `consol_note_subtree_reaggregate`?? `_process_lock` + ???
         `_advisory_lock(consol_push:{pid}:{year})`?????????
    ??????? `(project, year, section, node)` ???PG ???????? ?
    **?-?-??????**?`fill_rows` ????? rows ?????? rows??

    ??????? + ?????????????? / ????????????
    ????????? ? ???reaggregate ??????????HTTP ?????
    ??????

    ?? ????? `fill_by_formula` ?????????????????????????
    ?????`preserve_pulled` ????????????????????????
    """
    if db.get_bind().dialect.name != "postgresql":
        return False
    key = f"consol_note:{project_id}:{year}:{section_id}:{node_key or ''}"
    await db.execute(
        sa.text("SELECT pg_advisory_xact_lock(:ns, hashtext(:k))"),
        {"ns": _CONSOL_NOTE_LOCK_NAMESPACE, "k": key},
    )
    return True


def _check_template(template_type: str) -> str:
    if template_type not in NOTE_TEMPLATE_TYPES:
        raise NoteFormulaError(f"模板类型只能是 {'/'.join(NOTE_TEMPLATE_TYPES)}，收到 {template_type!r}")
    return template_type


async def seed_note_formulas(
    db: AsyncSession, template_type: str, *, report_rows: Sequence[ReportRow] | None = None,
) -> SeedResult:
    """两类种子公式落库（只 flush）：新建 / 按规则更新 ``source='seed'``；人工公式不动；
    人工删过（该单元格有已删记录）的不补回；本次规则不再产出的种子行删除（种子是派生数据，不留软删记录，
    所以「已删记录」恒为人工删除）。

    子表种子（``source='seed_sub'``）在主表种子之后追加：同一单元格主表优先（不覆盖），
    子表种子的生命周期与主表种子相同（规则不再产出即删除）。
    """
    tt = _check_template(template_type)
    if report_rows is None:
        report_rows = await load_report_rows(db, f"{tt}_consolidated")
    tables = consol_note_tables(tt)
    plan = plan_seed(tt, tables, single_note_sections(tt), report_rows)
    # 注意：plan_seed_sub 的 SUM_ROWS 公式不落库——合计行由 _push_note_total（运行时）
    # 或前端渲染自动计算。子表种子只做规划，不写入 consol_note_formulas。
    await _advisory(db, f"consol_note_seed:{tt}")
    existing = (await db.execute(
        sa.select(ConsolNoteFormula).where(ConsolNoteFormula.template_type == tt)
    )).scalars().all()
    active = {(f.section_id, f.row_index, f.col_index): f for f in existing if not f.is_deleted}
    deleted = {(f.section_id, f.row_index, f.col_index) for f in existing if f.is_deleted}
    result = SeedResult(tt, skipped=plan.skipped)
    now = datetime.now(timezone.utc)  # 显式时间：服务端默认值 flush 后读取会在异步会话里懒加载
    planned = {(c.section_id, c.row_index, c.col_index): c for c in plan.cells}
    seed_sources = {"seed", "seed_sub"}
    for key, cell in planned.items():
        source_tag = "seed_sub" if cell.kind == KIND_SUB_TABLE_TOTAL else "seed"
        row = active.get(key)
        if row is None:
            if key in deleted:
                result.suppressed += 1
                continue
            db.add(ConsolNoteFormula(
                template_type=tt, section_id=cell.section_id, row_index=cell.row_index, col_index=cell.col_index,
                formula=cell.formula, source=source_tag, description=cell.description, created_at=now, updated_at=now,
            ))
            result.created += 1
        elif row.source not in seed_sources:
            result.kept_manual += 1
        elif (row.formula, row.description) != (cell.formula, cell.description):
            row.formula, row.description, row.source, row.updated_at = cell.formula, cell.description, source_tag, now
            row.version = (row.version or 1) + 1  # 派生配置更新：只升版本（编辑中的人再保存会 409），不经同步内核
            result.updated += 1
        else:
            result.unchanged += 1
    for key, row in active.items():
        if row.source in seed_sources and key not in planned:
            await db.delete(row)
            result.removed += 1
    await db.flush()
    return result


_SEEDED: dict[str, tuple] = {}


def _seed_signature(template_type: str, rows: Sequence[ReportRow]) -> tuple:
    files = (DATA_DIR / f"consol_note_sections_{template_type}.json", DATA_DIR / f"note_template_{template_type}.json")
    mtimes = tuple(p.stat().st_mtime if p.exists() else 0 for p in files)
    return mtimes, hash(tuple((r.report_type, r.row_code, r.row_name, r.formula) for r in rows))


async def ensure_seeded(db: AsyncSession, template_type: str) -> SeedResult | None:
    """按需种子化（读公式 / 求值前调用，只 flush，调用方提交）：模板文件与合并口径报表配置都没变、
    且库里已有该模板的记录 ⇒ 跳过。种子写在 SAVEPOINT 里：并发撞唯一索引只回滚这一段，不毒化调用方事务。"""
    tt = _check_template(template_type)
    rows = await load_report_rows(db, f"{tt}_consolidated")
    signature = _seed_signature(tt, rows)
    # 库里有任何记录（含人工删除的）⇒ 已种子化过；本进程用同一签名跑过 ⇒ 规则产出不变
    has_rows = (await db.execute(sa.select(ConsolNoteFormula.id).where(
        ConsolNoteFormula.template_type == tt,
    ).limit(1))).first() is not None
    if has_rows and _SEEDED.get(tt) == signature:
        return None
    try:
        async with db.begin_nested():
            result = await seed_note_formulas(db, tt, report_rows=rows)
    except IntegrityError:
        return None   # 另一请求同时在种子化：它会写入，下一次读再核对
    _SEEDED[tt] = signature
    return result


async def ensure_seeded_readonly(db: AsyncSession, template_type: str) -> SeedResult | None:
    """只读路径（GET 列公式）的按需种子化：**只补齐库里缺失的种子行（create-only），从不更新 / 删除**已有行。

    与 ``ensure_seeded`` 的区别 ——
    * ``ensure_seeded``（求值 / 写上下文用）会按模板文件 mtime + 报表配置签名判断漂移，缺失则 create、规则
      变了则 update、规则不再产出则 delete，是完整的"配置 → 种子"同步；
    * 本函数（GET 只读用）只按**库内状态**判断：计划的种子位里凡库中没有活动记录、也没有被人工删除过的，才
      在一个 SAVEPOINT 内 create 补齐；**绝不** update 或 delete 已有行。

    这样既保持了"打开面板能看到齐全的种子公式"这一契约（测试 / 前端依赖），又消除了读路径因配置漂移而改写
    模板级全局表的副作用（只读用户也能触发、违反 HTTP 语义），且判据是库内状态而非进程内 ``_SEEDED`` 缓存
    （多 worker 下不可靠）。"配置漂移 ⇒ update/delete 种子"的职责仍由求值路径（``_view_context`` /
    ``consol_note_subtree_reaggregate``，写上下文、调用方会提交）与显式 ``POST .../seed``（admin）承担。

    库里种子已齐 ⇒ 返回 None（纯只读、不写、不提交）。
    """
    tt = _check_template(template_type)
    rows = await load_report_rows(db, f"{tt}_consolidated")
    plan = plan_seed(tt, consol_note_tables(tt), single_note_sections(tt), rows)
    existing = (await db.execute(sa.select(ConsolNoteFormula).where(
        ConsolNoteFormula.template_type == tt,
    ))).scalars().all()
    present = {(f.section_id, f.row_index, f.col_index) for f in existing}  # 含人工删除的软删行：不补回
    missing = [c for c in plan.cells
               if c.kind != KIND_SUB_TABLE_TOTAL  # 子表合计不落库（运行时 / 前端算），与 seed_note_formulas 一致
               and (c.section_id, c.row_index, c.col_index) not in present]
    if not missing:
        return None
    now = datetime.now(timezone.utc)
    result = SeedResult(tt)
    try:
        async with db.begin_nested():
            for cell in missing:
                db.add(ConsolNoteFormula(
                    template_type=tt, section_id=cell.section_id, row_index=cell.row_index,
                    col_index=cell.col_index, formula=cell.formula, source="seed",
                    description=cell.description, created_at=now, updated_at=now,
                ))
                result.created += 1
            await db.flush()
    except IntegrityError:
        return None   # 并发种子化：另一请求已写入
    return result


# ─────────────────────────────── 公式增删改 ───────────────────────────────


def formula_to_dict(f: ConsolNoteFormula, table: dict | None = None) -> dict:
    headers = (table or {}).get("headers") or []
    rows = (table or {}).get("rows") or []
    col_name = header_key(headers[f.col_index]) if 0 <= f.col_index < len(headers) else f"第 {f.col_index} 列"
    row_label = _first_cell(rows[f.row_index]).strip() if 0 <= f.row_index < len(rows) else ""
    return {
        "id": str(f.id),
        "template_type": f.template_type,
        "section_id": f.section_id,
        "row_index": f.row_index,
        "col_index": f.col_index,
        "row_label": row_label or None,
        "col_name": col_name,
        "position": f"第 {f.row_index + 1} 行 · {col_name}" + (f"（{row_label}）" if row_label else ""),
        "formula": f.formula,
        "source": f.source,
        "source_label": SOURCE_LABELS.get(f.source, f.source),
        "description": f.description,
        "version": f.version or 1,  # formula-global-settings-sync：修改 / 删除须带回（CAS）
        "updated_at": f.updated_at.isoformat() if f.updated_at else None,
        "updated_by": str(f.updated_by) if f.updated_by else None,
    }


def validate_note_formula(formula: str) -> str:
    """附注公式按合并报表口径检查：能求值（取数函数、行引用形态）⇒ 去首尾空白的原文；否则 ``NoteFormulaError``。
    存原文（求值时由 ``analyze_formula`` 规范化）；行引用是否存在、取数列是否在口径内要在求值时才知道
    （依赖报表配置与本树科目），那里逐单元格给原因。"""
    text = (formula or "").strip()
    if not text:
        raise NoteFormulaError("公式不能为空")
    if len(text) > 2000:
        raise NoteFormulaError("公式过长（上限 2000 字符）")
    shape = analyze_formula(text)
    if shape.error:
        raise NoteFormulaError(f"公式不能在合并口径求值：{shape.error}")
    return text


def _check_cell(template_type: str, section_id: str, row_index: int, col_index: int) -> dict:
    table = find_table(template_type, section_id)
    if table is None:
        raise NoteFormulaError(f"合并附注模板（{template_type}）中没有表格 {section_id}", status=404)
    width = len(table.get("headers") or [])
    if not 1 <= col_index < width:
        raise NoteFormulaError(f"列号 {col_index} 超出表格范围（第 1~{width - 1} 列；第 0 列是项目名）")
    if not 0 <= row_index <= MAX_ROW_INDEX:
        raise NoteFormulaError(f"行号须在 0~{MAX_ROW_INDEX} 之间")
    return table


async def list_note_formulas(db: AsyncSession, template_type: str, section_id: str | None = None) -> dict:
    # GET 只读：仅库全空时自举一次，已有记录纯只读（不因配置变化在读路径写全局表 / commit）。
    tt = _check_template(template_type)
    await ensure_seeded_readonly(db, tt)
    stmt = sa.select(ConsolNoteFormula).where(
        ConsolNoteFormula.template_type == tt, ConsolNoteFormula.is_deleted == sa.false(),
    )
    if section_id:
        stmt = stmt.where(ConsolNoteFormula.section_id == section_id)
    formulas = (await db.execute(stmt)).scalars().all()
    tables = {t.get("section_id"): t for t in consol_note_tables(tt)}
    order = {sid: i for i, sid in enumerate(tables)}
    formulas = sorted(formulas, key=lambda f: (order.get(f.section_id, len(order)), f.section_id, f.row_index, f.col_index))
    by_section: dict[str, list[dict]] = {}
    for f in formulas:
        by_section.setdefault(f.section_id, []).append(formula_to_dict(f, tables.get(f.section_id)))
    sections = [
        {
            "section_id": sid,
            "title": (tables.get(sid) or {}).get("title"),
            "parent_section": (tables.get(sid) or {}).get("parent_section"),
            "formulas": items,
        }
        for sid, items in by_section.items()
    ]
    return {"template_type": tt, "count": len(formulas), "sections": sections}


# 增 / 改 / 删：formula-global-settings-sync 起经全局发布（版本 + 同步内核），见
# ``app.services.formula_settings.consol_note_settings``（create_formula / update_formula / delete_formula）。


async def _get_formula(db: AsyncSession, formula_id: UUID) -> ConsolNoteFormula:
    row = await db.get(ConsolNoteFormula, formula_id)
    if row is None or row.is_deleted:
        raise NoteFormulaError("公式不存在", status=404)
    return row


# ─────────────────────────────── 求值：附注差额（四度量 + 子节点贡献） ───────────────────────────────

NOTE_MEASURES: tuple[tuple[str, str], ...] = (
    (MEASURE_INDIVIDUAL, "个别数汇总"),
    (MEASURE_ADJUSTMENT, "调整"),
    ("elimination", "抵销"),
    (MEASURE_CONSOLIDATED, "合并数"),
)


def _cell_code(row_index: int, col_index: int) -> str:
    # 「~」排在全部报表行次之后：SUM_ROW('BS-001','BS-999') 这类区间不会把附注伪行算进去
    return f"~N:{row_index}:{col_index}"


def note_rows(formulas: Sequence[Any]) -> list[ReportRow]:
    """附注单元格 ⇒ 伪报表行（类型不在报表求值顺序里 ⇒ 排在全部报表行之后，``REPORT()`` 取到同一次求值的行值）。"""
    return [
        ReportRow(NOTE_ROW_TYPE, _cell_code(f.row_index, f.col_index), "", f.row_index * 1000 + f.col_index, f.formula)
        for f in formulas
    ]


def _amount(value: RowValue | None) -> str | None:
    return None if value is None or value.amount is None else str(value.amount)


async def note_cell_values(
    report_rows: Sequence[ReportRow],
    formulas: Sequence[Any],
    node_measure_values: dict[str, dict[str, Decimal]],
    *,
    categories: dict | None = None,
    children: Sequence[tuple[str, dict[str, Decimal]]] = (),
    hoisted: Any = None,
) -> list[dict]:
    """附注单元格四度量（纯求值，design §7.2）。抵销 = 权益抵销 + 往来交易抵销（两项都有值时才相加）。

    ``children``：直接子节点 (node_key, 合并数度量)；线性公式各子节点之和 = 该单元格合并数（同报表差额表 P4）。

    ``hoisted``：``HoistedReportValues``（spec ``consol-note-reaggregate-perf`` P0-2）。报表行的值与章节
    无关 ⇒ 传它之后只算本章节的附注行，报表行值直接复用（``REPORT()`` 由 ``seed`` 供数）。
    不传 ⇒ 走原路径（既有调用方零回归）。两条路径结果逐值相等。
    """
    note = note_rows(formulas)
    if hoisted is None:
        rows = [*report_rows, *note]
        by_measure = await node_report(rows, node_measure_values, categories=categories)
        per_child = [
            (key, await report_values(rows, values, categories=categories, require_linear=True))
            for key, values in children
        ]
    else:
        # 只算附注行；报表行值作 seed（与「报表行先算完」等价）
        by_measure = {m: hoisted.merged(m, await report_values(
            note, node_measure_values.get(m) or {}, categories=categories,
            require_linear=m != MEASURE_CONSOLIDATED, seed=hoisted.seed_for(m),
            seed_blank=hoisted.blank_for(m),
        )) for m in hoisted.by_measure} if note else hoisted.by_measure
        # 子节点同样要覆盖附注行（主表报表行部分复用快照）
        per_child = [
            (key, {**(hoisted.per_child.get(key) or {}), **await report_values(
                note, values, categories=categories, require_linear=True,
                seed=hoisted.child_seed(key), seed_blank=hoisted.child_blank(key),
            )} if note else (hoisted.per_child.get(key) or {}))
            for key, values in children
        ]
    out = []
    for f in formulas:
        code = _cell_code(f.row_index, f.col_index)
        cells = {m: by_measure[m][code] for m in by_measure}
        eq, tr = cells[MEASURE_ELIM_EQUITY], cells[MEASURE_ELIM_TRADE]
        elimination = None if eq.amount is None or tr.amount is None else to_cents(eq.amount + tr.amount)
        reasons = list(dict.fromkeys(v.reason for v in cells.values() if v.reason))
        out.append({
            "row_index": f.row_index,
            "col_index": f.col_index,
            "formula": f.formula,
            "source": getattr(f, "source", None),
            MEASURE_INDIVIDUAL: _amount(cells[MEASURE_INDIVIDUAL]),
            MEASURE_ADJUSTMENT: _amount(cells[MEASURE_ADJUSTMENT]),
            MEASURE_ELIM_EQUITY: _amount(eq),
            MEASURE_ELIM_TRADE: _amount(tr),
            "elimination": None if elimination is None else str(elimination),
            MEASURE_CONSOLIDATED: _amount(cells[MEASURE_CONSOLIDATED]),
            "linear": cells[MEASURE_CONSOLIDATED].linear,
            "note": "；".join(reasons) or None,
            "children": {key: _amount(values.get(code)) for key, values in per_child},
        })
    return out


async def resolve_note_template_type(
    db: AsyncSession, project_id: UUID, requested: str | None = None,
) -> str:
    """解析项目实际合并附注模板，并拒绝显式口径冲突。"""
    from app.services.consol_report_values import resolve_consol_standard

    actual = note_template_type(await resolve_consol_standard(db, project_id))
    if requested and note_template_type(requested) != actual:
        label = "上市版" if actual == "listed" else "国企版"
        raise NoteFormulaError(
            f"本项目合并附注按{label}模板（{actual}），不能按 {requested} 取数"
        )
    return actual


async def _project_template(db: AsyncSession, project_id: UUID, standard: str | None) -> str:
    """附注模板随项目口径；保留内部旧名称供现有调用方使用。"""
    return await resolve_note_template_type(db, project_id, standard)


async def _active_formulas_many(
    db: AsyncSession,
    template_type: str,
    section_ids: Sequence[str],
) -> dict[str, list[ConsolNoteFormula]]:
    sections = list(dict.fromkeys(section_ids))
    if not sections:
        return {}
    rows = (
        await db.execute(
            sa.select(ConsolNoteFormula)
            .where(
                ConsolNoteFormula.template_type == template_type,
                ConsolNoteFormula.section_id.in_(sections),
                ConsolNoteFormula.is_deleted == sa.false(),
            )
            .order_by(
                ConsolNoteFormula.section_id,
                ConsolNoteFormula.row_index,
                ConsolNoteFormula.col_index,
            )
        )
    ).scalars().all()
    grouped: dict[str, list[ConsolNoteFormula]] = {
        section: [] for section in sections
    }
    for row in rows:
        grouped.setdefault(row.section_id, []).append(row)
    return grouped


async def _active_formulas(db: AsyncSession, template_type: str, section_id: str) -> list[ConsolNoteFormula]:
    return (await _active_formulas_many(db, template_type, [section_id]))[section_id]


async def section_formulas_many(
    db: AsyncSession,
    project_id: UUID,
    template_type: str,
    section_ids: Sequence[str],
) -> dict[str, list[Any]]:
    """多章节有效公式：全局和项目层各一次查询。"""
    from app.services.formula_settings.consol_note_settings import (
        effective_formulas_many,
    )

    global_by_section = await _active_formulas_many(
        db,
        template_type,
        section_ids,
    )
    return await effective_formulas_many(db, project_id, global_by_section)


async def section_formulas(db: AsyncSession, project_id: UUID, template_type: str, section_id: str) -> list[Any]:
    """某章节的有效单元格公式：全局（模板级）被本项目适配覆盖、本项目停用的剔除。"""
    return (
        await section_formulas_many(
            db,
            project_id,
            template_type,
            [section_id],
        )
    )[section_id]


# ─────────────────────────────── 写入来源与公式值快照 ───────────────────────────────

#: 从单体附注拉来的数（明细映射 / 节点子树汇总）：后台按公式刷新只比对公式值、不改行（design §9）
PULLED_SOURCES = frozenset({"detail_mapping", "subtree_aggregate"})


def record_write_source(record: Any) -> str:
    """附注行最后一次写入来源：``data._last_write_source``；没有标记但有公式值快照 ⇒ ``formula``
    （来源标记出现之前「按公式填入」写的行；手工保存不写快照）；都没有 ⇒ ``manual``。"""
    data = getattr(record, "data", None)
    source = data.get("_last_write_source") if isinstance(data, dict) else None
    if source:
        return str(source)
    return "formula" if getattr(record, "last_formula_value", None) is not None else "manual"


def formula_snapshot(cells: Sequence[dict], now: datetime) -> dict:
    """公式值快照（V182 ``last_formula_value``）：有合并数的公式单元格。"""
    return {
        "cells": [
            {"row_index": c["row_index"], "col_index": c["col_index"], "value": c.get(MEASURE_CONSOLIDATED)}
            for c in cells
            if c.get(MEASURE_CONSOLIDATED) is not None
        ],
        "computed_at": now.isoformat(),
    }


def _snapshot_cells(snapshot: Any) -> dict[tuple[int, int], Any]:
    cells = snapshot.get("cells") if isinstance(snapshot, dict) else None
    out: dict[tuple[int, int], Any] = {}
    for c in cells if isinstance(cells, list) else []:
        try:
            out[(int(c["row_index"]), int(c["col_index"]))] = c.get("value")
        except (KeyError, TypeError, ValueError):
            continue
    return out


def snapshot_changed(old: Any, new: Any) -> bool:
    """两份快照的公式值是否不同（不比计算时间；没有旧快照 = 没有公式值）。"""
    return _snapshot_cells(old) != _snapshot_cells(new)


async def _context(
    db: AsyncSession,
    project_id: UUID,
    year: int | None,
    *,
    context: "ConsolContext | None" = None,
    tree: "TreeNode | None" = None,
):
    from app.services.consol_context_service import validate_context
    from app.services.consol_report_view_service import load_view_context

    if context is not None:
        if year is None:
            year = context.year
        validate_context(context, project_id, year, tree=tree)
    ctx = await load_view_context(
        db,
        project_id,
        year,
        context=context,
        tree=tree,
    )
    if ctx is None:
        raise NoteFormulaError("只有合并报表项目有合并附注差额（项目不存在、不是合并项目或没有审计年度）", status=404)
    return ctx


async def _note_data_record(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    section_id: str,
    *,
    node_key: str | None,
    is_root_consol: bool,
) -> ConsolNoteData | None:
    """按节点读取附注行；legacy NULL 回退只允许已验证的树根合并节点。"""
    target = (
        ConsolNoteData.node_key.is_(None)
        if node_key is None
        else ConsolNoteData.node_key == node_key
    )
    record = (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == project_id,
        ConsolNoteData.year == year,
        ConsolNoteData.section_id == section_id,
        target,
    ))).scalar_one_or_none()
    if record is not None or not node_key or not is_root_consol:
        return record

    return (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == project_id,
        ConsolNoteData.year == year,
        ConsolNoteData.section_id == section_id,
        ConsolNoteData.node_key.is_(None),
    ))).scalar_one_or_none()


async def _note_data_record_exact(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    section_id: str,
    *,
    node_key: str | None,
) -> ConsolNoteData | None:
    """读取写入目标行，不允许根节点把 legacy 行当成节点行。"""
    target = ConsolNoteData.node_key.is_(None) if node_key is None else ConsolNoteData.node_key == node_key
    return (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == project_id,
        ConsolNoteData.year == year,
        ConsolNoteData.section_id == section_id,
        target,
    ))).scalar_one_or_none()


async def _copy_note_data_record(
    db: AsyncSession,
    source: ConsolNoteData,
    *,
    project_id: UUID,
    year: int,
    section_id: str,
    node_key: str,
) -> ConsolNoteData:
    """把根节点 legacy 数据复制为节点专属行，避免填入覆盖项目级兼容行。"""
    from app.services.consol_note_stale_state import inherit_values

    record = ConsolNoteData(
        project_id=project_id,
        year=year,
        section_id=section_id,
        node_key=node_key,
        data=copy.deepcopy(source.data) if isinstance(source.data, dict) else {},
        **inherit_values(source),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(record)
    await db.flush()
    return record


async def note_breakdown(
    db: AsyncSession, project_id: UUID, year: int | None, section_id: str, *,
    node_key: str | None = None, standard: str | None = None,
    _include_internal_scope: bool = False,
    _view_context: "ViewContext | None" = None,
    context: "ConsolContext | None" = None,
    tree: "TreeNode | None" = None,
) -> dict:
    """某章节有公式的单元格：个别数汇总 / 调整 / 抵销 / 合并数，及所选汇总节点各直接子节点的贡献（需求 6.3）。

    ``_view_context``: 预构建的合并计算上下文（批量场景传入避免逐章节重建树）。
    """
    from app.services.consol_report_view_service import ViewError, find_node

    tt = await _project_template(db, project_id, standard)
    table = find_table(tt, section_id)
    if table is None:
        raise NoteFormulaError(f"合并附注模板（{tt}）中没有表格 {section_id}", status=404)
    await ensure_seeded(db, tt)
    ctx = (
        _view_context
        if _view_context is not None
        else await _context(db, project_id, year, context=context, tree=tree)
    )
    try:
        node = find_node(ctx.basis.tree, node_key)
    except ViewError as exc:
        raise NoteFormulaError(str(exc), status=exc.status) from exc
    measures = node_measures(ctx.basis)
    children = [
        (c.node_key, measures[c.node_key][MEASURE_CONSOLIDATED]) for c in node.children
    ] if node.kind == KIND_AGGREGATE else []
    formulas = await section_formulas(db, project_id, tt, section_id)
    cells = await note_cell_values(
        ctx.rows, formulas, measures[node.node_key], categories=ctx.basis.categories, children=children,
    )
    headers = table.get("headers") or []
    rows = table.get("rows") or []
    for cell in cells:
        r, c = cell["row_index"], cell["col_index"]
        cell["row_label"] = _first_cell(rows[r]).strip() if r < len(rows) else None
        cell["col_name"] = header_key(headers[c]) if c < len(headers) else None
    labels = {n.node_key: n.display_name or n.company_name for n in iter_nodes(ctx.basis.tree)}
    is_root_consol = node is ctx.basis.tree and node.role == "consol"
    result = {
        "project_id": str(project_id),
        "year": ctx.year,
        "template_type": tt,
        "section_id": section_id,
        "title": table.get("title"),
        "parent_section": table.get("parent_section"),
        "node_key": node.node_key,
        "node_label": labels.get(node.node_key),
        "columns": [{"key": k, "label": label} for k, label in NOTE_MEASURES],
        "children": [{"node_key": c.node_key, "label": labels.get(c.node_key), "kind": c.kind} for c in node.children]
        if children else [],
        "cells": cells,
    }
    if _include_internal_scope:
        result["_is_root_consol"] = is_root_consol
    return result


# ─────────────────────────────── 按公式填入 ───────────────────────────────


def _target_row(out: list[list[str]], template_rows: Sequence[Any], r: int) -> tuple[int | None, str | None]:
    """公式按模板行号登记；已保存数据可能插删过行 ⇒ 按项目名找行：同号同名优先，否则全表唯一同名行。"""
    want = label_key(_first_cell(template_rows[r])) if r < len(template_rows) else None
    if want is None:
        return (r, None) if r < len(out) else (None, f"模板没有第 {r + 1} 行")
    if r < len(out) and label_key(_first_cell(out[r])) == want:
        return r, None
    hits = [i for i, row in enumerate(out) if label_key(_first_cell(row)) == want]
    if len(hits) == 1:
        return hits[0], None
    name = _first_cell(template_rows[r]).strip() or f"第 {r + 1} 行"
    return None, f"已保存数据里找不到唯一的「{name}」行（插删过行），未填入" if not hits else \
        f"已保存数据里「{name}」行不止一个，未填入"


def _row_to_list(row: Any, width: int) -> list[str]:
    """把任意行形态转为定长 list[str]，用于公式填入的内部运算。"""
    if isinstance(row, (list, tuple)):
        cells = [str(v) if v is not None else "" for v in row]
    elif isinstance(row, dict):
        # 对象行按 values/cells dict 的 int 键或顺序值展开
        vals = row.get("values") or row.get("cells") or {}
        if isinstance(vals, dict):
            cells = [str(row.get("label") or "")]
            for i in range(1, width):
                cells.append(str(vals.get(str(i), vals.get(i, ""))))
        else:
            cells = [str(v) if v is not None else "" for v in (list(vals) if isinstance(vals, (list, tuple)) else [])]
    else:
        cells = []
    cells.extend([""] * (width - len(cells)))
    return cells[:width]


def _apply_to_dict_row(orig: dict, flat: list[str], width: int) -> dict:
    """把填入后的 flat list 写回对象行，保持对象行原始键结构。"""
    result = dict(orig)
    vals = orig.get("values") or orig.get("cells") or {}
    val_key = "values" if "values" in orig else "cells" if "cells" in orig else "values"
    if isinstance(vals, dict):
        result["label"] = flat[0] if flat else result.get("label", "")
        new_vals = dict(vals)
        for i in range(1, min(width, len(flat))):
            key = str(i) if str(i) in vals else i if i in vals else str(i)
            new_vals[key] = flat[i]
        result[val_key] = new_vals
    return result


def fill_rows(
    headers: Sequence[Any], rows: Sequence[Any], cells: Sequence[dict], manual: set[tuple[int, int]],
    template_rows: Sequence[Any], *, retired: Mapping[tuple[int, int], Any] | None = None,
) -> tuple[list, dict]:
    """把合并数写进行数据（纯函数，P10）：手工单元格不动；留空的公式不写（保留原值）并列出原因；
    行按项目名定位（``_target_row``），找不到不写。手工标记按已保存数据的实际行号。
    保持对象/二维数组原形状：若输入行是 dict，填入后还原为 dict。``retired``：已撤销公式的旧值（见 consol_note_retired_cells）。"""
    width = len(headers)
    is_dict_row = [isinstance(r, dict) for r in rows]
    out = [_row_to_list(r, width) for r in rows]
    filled, kept, blank = [], [], []
    for cell in cells:
        r, c = cell["row_index"], cell["col_index"]
        target, why = _target_row(out, template_rows, r)
        where = {"row_index": r, "col_index": c, "target_row": target}
        if target is None:
            blank.append({**where, "reason": why})
            continue
        if (target, c) in manual:
            kept.append({**where, "current": out[target][c], "formula_value": cell.get(MEASURE_CONSOLIDATED)})
            continue
        value = cell.get(MEASURE_CONSOLIDATED)
        if value is None:
            blank.append({**where, "reason": cell.get("note") or "取不到数"})
            continue
        if c >= width:
            blank.append({**where, "reason": f"已保存数据只有 {width} 列"})
            continue
        out[target][c] = value
        filled.append({**where, "value": value})
    cleared = clear_retired(out, template_rows, retired, manual, _target_row) if retired else []
    # 还原对象行原始形状
    result_rows: list = []
    for i, flat in enumerate(out):
        if i < len(is_dict_row) and is_dict_row[i] and i < len(rows):
            result_rows.append(_apply_to_dict_row(rows[i], flat, width))  # type: ignore[arg-type]
        else:
            result_rows.append(flat)
    return result_rows, {
        "filled": filled,
        "kept_manual": kept,
        "kept_manual_count": len(kept),
        "blank": blank,
        "cleared": cleared,
    }


async def fill_by_formula(
    db: AsyncSession, project_id: UUID, year: int, section_id: str, *,
    node_key: str | None = None, standard: str | None = None,
    template_type: str | None = None,
    _view_context: "ViewContext | None" = None,
    context: "ConsolContext | None" = None,
    tree: "TreeNode | None" = None,
    preserve_pulled: bool = False,
    _precomputed_cells: list[dict] | None = None,
    _precomputed_is_root_consol: bool = False,
    _preloaded_records: Mapping[tuple[str, str | None], "ConsolNoteData | None"] | None = None,
) -> dict:
    """「按公式填入」：按节点把合并数写入 ``consol_note_data``；旧调用不带节点键时使用项目级兼容行。

    ``_view_context``: 预构建的合并计算上下文（批量场景传入避免逐章节重建树）。``preserve_pulled``:
    后台刷新传 True —— 该行从单体附注拉来（``PULLED_SOURCES``）时不改行，公式值有变化只标
    ``is_stale``（design §9）。``_preloaded_records``: 批量调用方预取的记录，语义见 ``consol_note_preload``。
    """
    if standard and template_type and note_template_type(standard) != note_template_type(template_type):
        raise NoteFormulaError(
            f"standard={standard} 与 template_type={template_type} 指向不同附注模板"
        )
    requested_template = template_type or standard
    if _precomputed_cells is None:
        breakdown = await note_breakdown(
            db, project_id, year, section_id, node_key=node_key, standard=requested_template,
            _include_internal_scope=True,
            _view_context=_view_context,
            context=context,
            tree=tree,
        )
    else:
        # 子树重汇总已在内存中按当前 ViewContext 计算好公式单元格；这里只复用既有
        # 保护格/行定位/来源投影写入路径，不再重新建 context、查公式或读报表。
        if not requested_template:
            raise NoteFormulaError("预计算公式值必须带 template_type")
        breakdown = {
            "template_type": requested_template,
            "year": year,
            "node_key": node_key,
            "cells": _precomputed_cells,
            "_is_root_consol": _precomputed_is_root_consol,
        }
    tt = breakdown["template_type"]
    is_root_consol = bool(breakdown.get("_is_root_consol")) and breakdown["node_key"] == node_key
    table = find_table(tt, section_id) or {}
    # B1??? + ???????? ?? ????? consol_note_data ??????-?-??????
    await _lock_note_section(db, project_id, breakdown["year"], section_id, node_key)
    record = await resolve_record(
        db, preloaded=_preloaded_records, project_id=project_id, year=breakdown["year"],
        section_id=section_id, node_key=node_key, is_root_consol=is_root_consol,
        copy_record=_copy_note_data_record, query_record=_note_data_record,
        query_exact=_note_data_record_exact,
    )
    data = dict(record.data or {}) if record is not None and isinstance(record.data, dict) else {}
    headers = data.get("headers") or table.get("headers") or []
    rows = data.get("rows") if isinstance(data.get("rows"), list) and data.get("rows") else table.get("rows") or []
    # V182：locked 行整体跳过；locked_cells 合并进保护集合
    if record is not None and section_locked(record):
        return {
            "project_id": str(project_id),
            "year": breakdown["year"],
            "section_id": section_id,
            "node_key": getattr(record, "node_key", node_key),
            "legacy_null": getattr(record, "node_key", node_key) is None,
            "template_type": tt,
            "status": "skipped_locked",
            "record_id": str(record.id) if record.id else None,
            "reason": "整节被锁定（cell_state=locked），公式刷新不改写",
            "filled": [],
            "kept_manual": [],
            "kept_manual_count": 0,
            "blank": [],
            "is_stale": record.is_stale,
            "data": data,
        }
    now = datetime.now(timezone.utc)
    formula_values = formula_snapshot(breakdown.get("cells", []), now)
    if preserve_pulled and record is not None and record_write_source(record) in PULLED_SOURCES:
        stale_marked = snapshot_changed(record.last_formula_value, formula_values)
        if stale_marked:
            from app.services.consol_note_stale_state import ConsolNoteStaleSource, mark_stale

            mark_stale(record, ConsolNoteStaleSource.FORMULA_VALUE_CHANGED, now=now)
            record.last_formula_value = formula_values
            await db.flush()
        return {
            "project_id": str(project_id),
            "year": breakdown["year"],
            "section_id": section_id,
            "node_key": record.node_key,
            "legacy_null": record.node_key is None,
            "template_type": tt,
            "status": "kept_pulled",
            "record_id": str(record.id) if record.id else None,
            "reason": "本节点数据从单体附注拉取，后台按公式刷新不覆盖" + ("；公式值有变化，已标待更新" if stale_marked else ""),
            "stale_marked": stale_marked,
            "filled": [],
            "kept_manual": [],
            "kept_manual_count": 0,
            "blank": [],
            "is_stale": record.is_stale,
            "data": data,
        }
    try:
        protected_set = protected_cells(record, data)
    except ProtectionMetadataError as exc:
        raise NoteFormulaError(str(exc), status=exc.status) from exc
    retired = retired_cells(getattr(record, "last_formula_value", None), breakdown["cells"])
    if not breakdown["cells"] and not retired:  # 没有公式格也没有已撤销公式可清：不填、不打来源、不覆盖快照（C2 (a)）
        return await skip_no_formula(db, record, data, table, breakdown, project_id, section_id, node_key)
    new_rows, summary = fill_rows(headers, rows, breakdown["cells"], protected_set, table.get("rows") or [],
                                  retired=retired)
    data.update({"headers": headers, "rows": new_rows})
    # 写入来源标记：ConsolNoteTab 据此区分「🧮 公式计算」与「📋 明细映射」（后写覆盖先写）
    data["_last_write_source"] = "formula"
    # V182：保存公式值快照（用于"当前值 vs 公式值"对比）
    if record is None:
        record = ConsolNoteData(
            project_id=project_id, year=breakdown["year"], section_id=section_id,
            node_key=node_key, data=data, is_stale=False, updated_at=now,
            last_formula_value=formula_values,
        )
        db.add(record)
    else:
        record.data = data
        from app.services.consol_note_stale_state import clear_stale

        clear_stale(record)
        record.updated_at = now
        record.last_formula_value = formula_values
    # V243：来源投影
    from app.services.consol_note_source_projection import compute_source_mode, source_digest, update_source_projection

    mode = compute_source_mode(
        "formula",
        manual_cells=protected_set,
        written_cells={(r, c) for r, c, *_ in summary.get("filled", []) if isinstance(r, int)},
        previous_source=getattr(record, "source_mode", None),
    )
    update_source_projection(record, mode, digest=source_digest(data))
    await db.flush()
    return {
        "project_id": str(project_id),
        "year": breakdown["year"],
        "section_id": section_id,
        "node_key": record.node_key,
        "legacy_null": record.node_key is None,
        "template_type": tt,
        "status": "persisted",
        "record_id": str(record.id) if record.id else None,
        **summary,
        "is_stale": False,
        "data": data,
    }


async def fill_note_sections(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    section_ids: Sequence[str],
    *,
    node_key: str | None = None,
    standard: str | None = None,
    template_type: str | None = None,
    context: "ConsolContext | None" = None,
    tree: "TreeNode | None" = None,
    view_context: "ViewContext | None" = None,
    preserve_pulled: bool = False,
) -> dict:
    """逐章节调用 ``fill_by_formula``，以 SAVEPOINT 隔离单章失败。

    该编排器只负责节点/章节结果和事务边界，金额计算与行形状处理仍全部由
    ``fill_by_formula`` 完成；调用方在拿到结果后统一 commit。
    ``preserve_pulled`` 原样传给 ``fill_by_formula``（后台刷新不覆盖拉数结果）；保留的章节
    状态为 ``kept_pulled``，不计入 ``sections_updated``。
    """
    if standard and template_type and note_template_type(standard) != note_template_type(template_type):
        raise NoteFormulaError(
            f"standard={standard} 与 template_type={template_type} 指向不同附注模板"
        )
    requested_template = template_type or standard
    resolved_template = await resolve_note_template_type(db, project_id, requested_template)

    try:
        view_ctx = view_context
        if view_ctx is None:
            view_ctx = await _context(
                db,
                project_id,
                year,
                context=context,
                tree=tree,
            )
    except Exception:
        if context is not None or tree is not None:
            raise
        # 旧入口保留原有兼容语义：预构建失败时由每个章节自行解析。
        view_ctx = None

    results: list[dict] = []
    failures: list[dict] = []

    for section_id in dict.fromkeys(section_ids):
        try:
            async with db.begin_nested():
                result = await fill_by_formula(
                    db,
                    project_id,
                    year,
                    section_id,
                    node_key=node_key,
                    standard=resolved_template,
                    _view_context=view_ctx,
                    context=context,
                    tree=tree,
                    preserve_pulled=preserve_pulled,
                )
            results.append(result)
        except Exception as exc:  # noqa: BLE001 - 单章节失败不能污染其余章节
            failures.append({
                "section_id": section_id,
                "status": "failed",
                "error": str(exc),
            })

    kept_pulled = sum(1 for r in results if r.get("status") == "kept_pulled")
    persisted_results = sum(1 for r in results if r.get("status") == "persisted")
    skipped_results = len(results) - kept_pulled - persisted_results
    return {
        "project_id": str(project_id),
        "year": year,
        "node_key": node_key,
        "legacy_null": node_key is None,
        "template_type": resolved_template,
        "status": "failed" if failures else "persisted" if persisted_results else "skipped",
        "results": results,
        "failures": failures,
        "sections_processed": len(results) + len(failures),
        "sections_updated": persisted_results,
        "sections_kept_pulled": kept_pulled,
        "sections_skipped": skipped_results,
    }
