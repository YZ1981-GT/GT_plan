"""按行名把报表行映射落到项目「当前实际在用」的报表行编码（D5~D7 实测 2026-12-11）。

背景：``account_to_report_line_seed.json`` 的行编码按 ``report_config_seed.json`` 的版式生成，
而共享库运行时的 ``report_config``（报表生成、穿透、过期标记都按它的 row_code）自 2026-04
起已是另一套版式 ⇒ 编码对不上、行名对得上（例：1122 应收账款 seed 给 BS-008，运行时
BS-008 是预付款项）。映射以行名为准，编码一律按项目有效配置现解析。

同名多行（国企资产负债表两套版式混排，如「存货」BS-010 / BS-018）时取被合计行引用的
那一行（主表口径），仍不唯一再取行号最小的；找不到同名行返回 ``None``（宁缺勿造）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.four_table.report_config_account_names import normalize_name
from app.services.four_table.report_line_accounts import extract_signed_codes

_ROW_REF = re.compile(r"ROW\(\s*'([^']+)'\s*\)")
_SUM_ROW_REF = re.compile(r"SUM_ROW\(\s*'([^']+)'\s*,\s*'([^']+)'\s*\)")
_SPACE = re.compile(r"[\s\u3000]+")


def _match_len(code: str, formula_code: str) -> int:
    """科目码落在公式科目（``1221`` 前缀 / ``1401~1415`` 区间）里时返回匹配长度，否则 0。"""
    if "~" in formula_code:
        lo, _, hi = formula_code.partition("~")
        head = code[:len(lo)]
        return len(lo) if lo and len(head) == len(lo) and lo <= head <= hi else 0
    return len(formula_code) if formula_code and code.startswith(formula_code) else 0


def _compact(name: str | None) -> str:
    return _SPACE.sub("", str(name or ""))


@dataclass(frozen=True)
class _Line:
    row_code: str
    row_name: str
    row_number: int


@dataclass
class ReportLineIndex:
    """一个项目某张报表的有效行（行名 → 候选行）+ 被合计行引用的行集合。"""

    by_compact: dict[str, list[_Line]] = field(default_factory=dict)
    by_normalized: dict[str, list[_Line]] = field(default_factory=dict)
    referenced: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)
    #: 非合计行公式里的 TB 科目：row_code → [(科目码, ±1)]
    formula_codes: dict[str, list[tuple[str, int]]] = field(default_factory=dict)

    def rows_for_account(self, code: str) -> list[tuple[str, str, int]]:
        """科目会进哪些行（按报表公式）：``[(row_code, row_name, ±1)]``。

        公式科目码等于该科目或是它的前缀（``TB('1221')`` 覆盖 ``122101``），取最长前缀；
        同名两套版式都写了同一公式时只留进合计的那行（主表口径）。
        """
        code = (code or "").strip()
        best_len, hits = 0, []
        for row_code, items in self.formula_codes.items():
            for fc, sign in items:
                n = _match_len(code, fc)
                if not n:
                    continue
                if n > best_len:
                    best_len, hits = n, []
                if n == best_len:
                    hits.append((row_code, self.names.get(row_code, ""), sign))
        main = [h for h in hits if h[0] in self.referenced]
        return main or hits

    def resolve(self, line_name: str) -> tuple[str, str] | None:
        """行名 → (row_code, row_name)。

        候选 = 去空白同名 ∪ 归一同名（``实收资本`` 与 ``实收资本（或股本）``）；
        排序：被合计行引用（主表口径）> 去空白同名 > 行号小。
        """
        exact = {h.row_code for h in self.by_compact.get(_compact(line_name), [])}
        hits = {h.row_code: h for h in self.by_compact.get(_compact(line_name), [])}
        for h in self.by_normalized.get(normalize_name(line_name), []) if normalize_name(line_name) else []:
            hits.setdefault(h.row_code, h)
        if not hits:
            return None
        best = min(hits.values(), key=lambda h: (
            h.row_code not in self.referenced, h.row_code not in exact, h.row_number, h.row_code,
        ))
        return best.row_code, best.row_name


def build_line_index(rows) -> ReportLineIndex:
    """``rows``：同一报表类型的有效 ``ReportConfig``（或具备同名属性的对象）。"""
    idx = ReportLineIndex()
    ordered = sorted(rows, key=lambda r: (r.row_number or 0, r.row_code or ""))
    number_of = {r.row_code: (r.row_number or 0) for r in ordered}
    for r in ordered:
        if not r.row_code:
            continue
        idx.names[r.row_code] = r.row_name or ""
        if getattr(r, "is_total_row", False):
            formula = r.formula or ""
            idx.referenced.update(_ROW_REF.findall(formula))
            for lo, hi in _SUM_ROW_REF.findall(formula):
                a, b = number_of.get(lo), number_of.get(hi)
                if a is None or b is None:
                    continue
                idx.referenced.update(
                    code for code, n in number_of.items() if min(a, b) <= n <= max(a, b)
                )
            continue  # 合计行不作映射目标
        codes = extract_signed_codes(r.formula)
        if codes:
            idx.formula_codes[r.row_code] = codes
        line = _Line(r.row_code, r.row_name or "", r.row_number or 0)
        if _compact(line.row_name):
            idx.by_compact.setdefault(_compact(line.row_name), []).append(line)
        if normalize_name(line.row_name):
            idx.by_normalized.setdefault(normalize_name(line.row_name), []).append(line)
    return idx


async def load_project_line_indexes(db, project_id, applicable_standard: str) -> dict[str, ReportLineIndex]:
    """项目有效报表配置（准则行 ⊕ 本项目行）按报表类型建索引，键为 report_type 值。"""
    from app.services.formula_settings.effective_report import (
        group_by_type,
        load_effective_report_configs,
    )

    rows = await load_effective_report_configs(
        db, standard=applicable_standard, project_id=project_id,
    )
    return {
        getattr(rt, "value", str(rt)): build_line_index(items)
        for rt, items in group_by_type(rows).items()
    }
