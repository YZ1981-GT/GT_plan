# -*- coding: utf-8 -*-
"""利率类字段越界软提示（导入路径）。

背景：贴现率 / 票面利率约定以**小数**录入（5% 填 0.05）。审计员若按百分数填成 5，
系统会当成 500% 算出巨额利息且静默无提示（2026-12-12 公式管理验证发现）。
前端在单元格编辑时用 ElMessage 提示；批量导入走不到那条路径，故在解析层记 warning。

只提示不阻断：确有极端约定利率 >100% 的合理场景（如违约票据），是否合理由审计员判断。
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 越界阈值（含）——利率字段以小数录入，超过它几乎总是误填百分比
RATE_SANITY_THRESHOLD = 1.0

_HINT = "可能误以百分比填入，应以小数录入（如 5%% 填 0.05）"


def warn_rate_out_of_range(sheet: str, field_label: str, value: float) -> None:
    """``value`` 超过阈值时记一条 warning（未越界不做任何事）。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return
    if v > RATE_SANITY_THRESHOLD:
        logger.warning("%s 导入：%s %s 超过 %s（即 100%%），%s。",
                       sheet, field_label, v, RATE_SANITY_THRESHOLD, _HINT)