"""合并附注种子规划：同名报表行组里的版式别名行不算「公式不一致」（PHASE3A 报告 C2 (b)，2026-12-22）。

2026-12-11 报表版式归一（提交 ``ca69fb9d5``，``backend/scripts/fix/unify_report_layout.py``）把同名重复行改成版式别名行
（``formula_source='layout_alias'``，公式 ``ROW('<主行>')``）。``report_rows_by_name`` 要求同名各行公式规范化后相同，
别名行与主行的取数公式写法不同 ⇒ 整组判「不确定」，``plan_seed`` 整章不种，``seed_note_formulas`` 随即删掉原有种子：
国企合并 13 章、上市合并 2 章的合计格从此没有公式，旧数留在表里（重庆医药集团实测）。

收窄规则：只在同一名称组内，去掉公式恰为「同组另一行」的行（``ROW('X')`` / ``REPORT('X')``，系数 1、没有常数，X 是同组
另一行的行次）；去掉后组里还有行才去，否则原样返回（全是互相引用的别名 ⇒ 仍按原规则判）。

不误删：别名目标不在本组（名字不同，或目标行没有公式、不进分组）的行照常参与判定。国企合并 BS-059 衍生金融负债
= ``ROW('BS-043')``、BS-117 专项储备 = ``ROW('BS-086')``，目标行都没有公式，组里只剩别名行自己，照旧种
``REPORT('BS-059')`` / ``REPORT('BS-117')``；「去掉全部 layout_alias 行」会把这两章丢掉。判据只看公式本身，
不读 ``formula_source``。
"""

from __future__ import annotations

from collections.abc import Sequence

from app.services.consol_report_values import ReportRow, analyze_formula


def alias_target(formula: str | None) -> str | None:
    """公式恰为一个行引用（系数 1、没有常数）⇒ 被引用的行次；其余 ⇒ None。"""
    shape = analyze_formula((formula or "").strip())
    if not shape.linear or shape.constant or len(shape.terms) != 1:
        return None
    (term, coef), = shape.terms
    return term[1] if term[0] == "row" and coef == 1 else None


def drop_layout_aliases(members: Sequence[ReportRow]) -> list[ReportRow]:
    """同名组 ⇒ 去掉公式恰为同组另一行的版式别名行；没有别名、或去掉后一行不剩 ⇒ 原样返回。"""
    codes = {row.row_code for row in members}
    kept = [row for row in members if alias_target(row.formula) not in codes - {row.row_code}]
    return kept if kept and len(kept) < len(members) else list(members)


__all__ = ["alias_target", "drop_layout_aliases"]
