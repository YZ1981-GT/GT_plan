# -*- coding: utf-8 -*-
"""footer 共享公式成员的有效公式。从 excel_materialize 拆出，避免行数门。"""
from __future__ import annotations

import re
from typing import Any, Mapping

from openpyxl.formula.translate import Translator, TranslatorError


def effective_footer_formula_text(*, coord: str, view: Any, groups: Mapping[int, Any]) -> str:
    """有公式文本就用它；否则按共享组主格平移到成员坐标。"""
    if view.formula_text:
        return view.formula_text
    if "shared" not in view.formula_attrs:
        return ""
    si_match = re.search(r'\bsi="(\d+)"', view.formula_attrs)
    if si_match is None:
        return ""
    group = groups.get(int(si_match.group(1)))
    if group is None or coord not in group.member_coords or not group.master_text:
        return ""
    try:
        translated = Translator(f"={group.master_text}", origin=group.master_coord).translate_formula(coord)
    except TranslatorError as exc:
        from app.services.workpaper_sync.excel_materialize import FooterFormulaRangeError

        raise FooterFormulaRangeError(
            f"footer 格 {coord} 属共享公式组 si={group.si}，但主格 {group.master_coord} "
            f"公式 {group.master_text!r} 无法平移：{exc}"
        ) from exc
    return translated[1:] if translated.startswith("=") else translated
