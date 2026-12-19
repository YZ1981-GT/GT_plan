"""I 循环（无形资产）审定表值来源（spec i-cycle-formula-second-tier-closure 波次 2，R1 路径 B）。

I1~I6 无审定表行同步（I1 走 ``wp_table_linkage.json`` 路径 A），本模块把审定表**前端已保存的锚点
标量**原样透传进值来源库（键 ``wp:{wp_id}:{item}:_aggregate:{field}``，形态同 :mod:`checklist_h_sources`
的 ``_SCALARS``），供公式中心绑定亮值与波次 3 勾稽（``i_extra_checks``）读 TB 侧。

裁决依据 ``tmp_i_formula_review/KEYS_FINAL.md``（2026-12-17 现扫）：
* 只记 remark 为**可解析数值**的键（``read_number`` 判定，空白/脏数据不记——宁缺勿造）；
* ``I1-1-audited-net`` 等派生键 remark=空串不记（推送侧写了空值，等推送引擎落真值）；
* ``I5-1-tb-amount`` 不记：无标准科目、无绑定消费方、勾稽不建（KEYS_FINAL 二）；
* 行清单键（``I2-1-rows`` 等）真库全 0 行，**不做行清单重算**（波次 1.1 终裁）。

I6 三键（``I6-adj-audited-total`` / ``-capitalized-i2`` / ``-expected-total``）是 ``useI6Adjudication``
``onSave`` 写的审定合计 / 资本化拆分 / 预期总额标量，供 VR-I6-01 公式中心承接勾稽（波次 3）消费。

两个触发点（``linkage_i``）：统一刷新「底稿表间关联」步骤 + ``WORKPAPER_SAVED`` 保存事件。
本模块**不得**在顶层 import ``checklist_value_sources``（反向依赖成环，同 :mod:`h_cycle_registry` 注记）。
"""
from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：先主模块、后伴生模块（含 checklist_f1_sources 文件夹），不要重排
from app.services.formula_hub.checklist_value_sources import _amount_atom  # isort: skip
from app.services.formula_hub.f_cycle_common import js_round2 as _r  # isort: skip
from app.services.formula_hub.value_provenance import wp_value_key
from app.services.formula_push.js_compat import parse_num, read_number

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]

#: 标量透传：科 → (条目, 字段, 标签)；值 = 前端 onSave / 推送落库的 remark 数值原文，非有限数不记。
#: meta_id 映射见各 ``i{c}_value_bindings``（绑定只登记有元数据条目的 7 条；I5 不登记——无条目）。
_SCALARS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "I1": (
        ("I1-1-tb-cost", "value", "I1-1 试算表1701原值期末"),
        ("I1-1-tb-amort", "value", "I1-1 试算表1702摊销期末"),
        ("I1-1-tb-impair", "value", "I1-1 试算表1703减值期末"),
    ),
    "I2": (("I2-1-tb-amount", "value", "I2-1 试算表1704期末余额"),),
    "I3": (("I3-1-tb-amount", "value", "I3-1 试算表1711期末余额"),),
    "I4": (("I4-1-tb-amount", "value", "I4-1 试算表1801期末余额"),),
    "I6": (
        ("I6-1-tb-amount", "value", "I6-1 试算表6604本期发生额"),
        ("I6-adj-audited-total", "value", "I6-1 研发费用审定合计"),
        ("I6-adj-capitalized-i2", "value", "I6-1 资本化金额（I2 转入）"),
        ("I6-adj-expected-total", "value", "I6-1 研发投入预期总额"),
    ),
}


def records(code: str, wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 I 底稿的值来源记录；没有数据 ⇒ []。纯标量透传（无行清单重算，波次 1.1 终裁）。"""
    out: list[Record] = []
    for item, field, label in _SCALARS.get(code, ()):
        text = _scalar_text(responses, item)
        if text is None:
            continue
        value = parse_num(text)
        if not math.isfinite(value):
            continue
        key = wp_value_key(wp_id, item, "_aggregate", field)
        out.append((key, _r(value), [_amount_atom("WP_ROW", "前端已存审定值", value)],
                    f"{label} · {field_name_cn(item, field)}", "审定表保存 / 试算表更新时前端写入的数值，原样记录"))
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
