"""L 循环（筹资）审定表值来源（spec l-cycle-formula-second-tier-closure 波次 2，R1 路径 B）。

L1~L8 与 I/H 循环同型：**不做审定表行同步**（行清单键真库全空，KEYS_FINAL 1.1 终裁），
本模块把审定表**锚点标量**原样透传进值来源库（键 ``wp:{wp_id}:{item}:_aggregate:{field}``，
形态同 :mod:`checklist_i_sources`），供公式管理「数据链路 / 值来源」回答 ``L{c}-1-tb-amount``
等键从哪来。

裁决依据 ``tmp_l_formula_review/KEYS_FINAL.md``（2026-12-18 现扫）：
* 只记 remark 为**可解析数值**的键（``read_number`` 判定，空白 / 非数值不记——宁缺勿造）；
* ``L6-L6-1-total-audited`` 双前缀键 = 现行推送规则 ``L6.tb_amount`` 的正式 target
  （formula_push_rules.json），**原样登记**，prune 前缀不得想当然写 ``L6-L6-1-tb-amount``；
* ``L7-1-tb-amount`` 不记：无 ``L7.tb_amount`` 推送规则（L7 无标准科目），历史存量（KEYS_FINAL 1.1）；
* ``L{c}-adj-1-*`` 审定行散键（E2E seed）/ 行清单键（``L1-2-rows`` 等真库 0 行）整类不做。

两个触发点（``linkage_l``）：统一刷新「底稿表间关联」步骤 + ``WORKPAPER_SAVED`` 保存事件。
本模块**不得**在顶层 import ``checklist_value_sources``（反向依赖成环，同 :mod:`i_cycle_registry` 注记）。
"""
from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：先主模块、后伴生模块，不要重排
from app.services.formula_hub.checklist_value_sources import _amount_atom  # isort: skip
from app.services.formula_hub.f_cycle_common import js_round2 as _r  # isort: skip
from app.services.formula_hub.value_provenance import wp_value_key
from app.services.formula_push.js_compat import parse_num, read_number

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]

#: 标量透传：科 → (条目, 字段, 标签)；值 = 推送规则 ``L{c}.tb_amount`` 落库的 remark 数值原文。
#: L 系绑定登记终裁为空（KEYS_FINAL 1.2：156 条元数据无「审定 vs TB 核对」语义条目），
#: 只记值来源让「数据链路 / 值来源」面板能回答键从哪来。
_SCALARS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "L1": (("L1-1-tb-amount", "value", "L1-1 试算表2001期末余额"),),
    "L2": (("L2-1-tb-amount", "value", "L2-1 试算表2231期末余额"),),
    "L3": (("L3-1-tb-amount", "value", "L3-1 试算表2501期末余额"),),
    "L4": (("L4-1-tb-amount", "value", "L4-1 试算表2502期末余额"),),
    "L5": (("L5-1-tb-amount", "value", "L5-1 试算表2701期末余额"),),
    # 🔴 L6 键名双前缀是规则正式命名（L6.tb_amount 的 target），不得"顺手"改成 L6-1-total-audited
    "L6": (("L6-L6-1-total-audited", "value", "L6-1 试算表2711期末余额"),),
    # L7 不登记：无 L7.tb_amount 推送规则，L7-1-tb-amount 是历史存量（KEYS_FINAL 1.1）
    "L8": (("L8-1-tb-amount", "value", "L8-1 试算表6603本期发生额"),),
}


def records(code: str, wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 L 底稿的值来源记录；没有数据 ⇒ []。纯标量透传（无行清单重算，KEYS_FINAL 终裁）。"""
    out: list[Record] = []
    for item, field, label in _SCALARS.get(code, ()):
        text = _scalar_text(responses, item)
        if text is None:
            continue
        value = parse_num(text)
        if not math.isfinite(value):
            continue
        key = wp_value_key(wp_id, item, "_aggregate", field)
        out.append((key, _r(value), [_amount_atom("WP_ROW", "推送规则已存锚点值", value)],
                    f"{label} · {field_name_cn(item, field)}",
                    "试算表更新时公式推送规则写入的审定表锚点，原样记录"))
    return out


def prune_items(code: str) -> list[str]:
    """该科拥有的检查表条目（清旧键用）；只含本模块记的标量条目。"""
    return list(dict.fromkeys(item for item, _field, _label in _SCALARS.get(code, ())))


def _scalar_text(responses: Mapping[str, Any], item: str) -> str | None:
    """标量条目原文（remark）。空白或解析不出数 ⇒ None。

    🔴 必须用 :func:`read_number`（非有限数返回 None）而不是 ``parse_num``：后者把
    「not-a-number」「Infinity」都折成 0，会让脏数据被当成「记了 0」写进值来源库（宁缺勿造）。
    """
    raw = responses.get(item)
    if not isinstance(raw, Mapping):
        return None
    text = raw.get("remark")
    if not isinstance(text, str) or not text.strip():
        return None
    return text if read_number(text) is not None else None


def field_name_cn(item: str, field: str) -> str:
    from app.services.formula_hub.value_source_field_names import field_name

    return field_name(item, field) or field