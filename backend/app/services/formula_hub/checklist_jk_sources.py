"""J/K 循环审定表值来源（spec jk-cycle-formula-second-tier-closure 波次 2，R1 路径 B）。

J1/J2/K1~K13（J3 不适用）无审定表行同步，本模块把审定表**前端已保存的锚点标量**原样透传进值来源库
（键 ``wp:{wp_id}:{item}:_aggregate:{field}``，形态同 :mod:`checklist_i_sources` 的 ``_SCALARS``），
供公式中心绑定亮值与波次 3 勾稽（``jk_extra_checks``）消费。

裁决依据 ``tmp_jk_formula_review/KEYS_BASE.md`` / ``PATHS.md``（2026-12-18 现扫）：
* 只记 remark 为**可解析数值**的键（``read_number`` 判定，空白/脏数据/JSON 不记——宁缺勿造）；
* 推送规则（``formula_push_rules.json``）已派生的值**透传优先**：写入方直接读 responses 里推送写入的
  数值透传进 provenance，禁止写第二份同口径汇总公式（design §2.2；K1 的 detail_combo / audited_total
  系列由推送 ``k1_detail_combo_*`` / ``k1_audited_total`` 派生，本模块只透传）；
* 行清单类条目（``K1-2-detail-rows`` / ``K2-1-rows`` / ``K9-1-rows`` 等）不派生合计（PATHS 终裁）；
* K2 逐行动态键 ``K2-1-r-{randomId}-*`` 不登记（rowId 随机后缀不稳定）；
* ``K9-1-audited-total`` 是前端手输键（无推送规则），数值才记；
* K7 特例：``K7-1-audited-total`` 是推送读侧声明（balance_adj_extract），真库无此键、prune 不含。

两个触发点（``linkage_jk``）：统一刷新「底稿表间关联」步骤 + ``WORKPAPER_SAVED`` 保存事件。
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

#: 标量透传：科 → (条目, 字段, 标签)；值 = 前端 onSave / 推送落库的 remark 数值原文，非有限数不记。
#: meta_id 映射见各 ``{code}_value_bindings``（绑定只登记有元数据条目且同口径的键）。
_SCALARS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "J1": (("J1-1-tb-amount", "value", "J1-1 试算表2211期末"),),
    "J2": (("J2-1-tb-amount", "value", "J2-1 试算表2705期末"),),
    "K1": (
        ("K1-1-audited-net", "value", "K1-1 其他应收款净值审定合计"),
        ("K1-1-audited-baddebt", "value", "K1-1 坏账准备审定合计"),
        ("K1-1-audited-receivable", "value", "K1-1 其他应收款原值审定合计"),
        ("K1-1-receivable-r0-unadj", "value", "K1-1 单项计提原值未审数"),
        ("K1-1-receivable-r1-unadj", "value", "K1-1 账龄组合原值未审数"),
        ("K1-1-receivable-r2-unadj", "value", "K1-1 客户类型组合原值未审数"),
        ("K1-1-receivable-r3-unadj", "value", "K1-1 其他组合原值未审数"),
        ("K1-1-baddebt-r0-unadj", "value", "K1-1 单项计提准备未审数"),
        ("K1-1-baddebt-r1-unadj", "value", "K1-1 账龄组合准备未审数"),
        ("K1-1-baddebt-r2-unadj", "value", "K1-1 客户类型组合准备未审数"),
        ("K1-1-baddebt-r3-unadj", "value", "K1-1 其他组合准备未审数"),
    ),
    "K2": (
        ("K2-1-tb-amount", "value", "K2-1 试算表1901期末"),
        ("K2-1-hall-adj-ending", "value", "K2-1 1901 账项调整净额"),
        ("K2-1-audited-net", "value", "K2-1 审定净值合计"),
        ("K2-1-audited-receivable", "value", "K2-1 审定原值合计"),
    ),
    "K3": (
        ("K3-1-tb-amount", "value", "K3-1 试算表2241期末"),
        ("K3-1-audited-net", "value", "K3-1 审定净值合计"),
        ("K3-1-audited-receivable", "value", "K3-1 审定原值合计"),
    ),
    "K4": (
        ("K4-1-audited-net", "value", "K4-1 审定净值合计"),
        ("K4-1-audited-receivable", "value", "K4-1 审定原值合计"),
    ),
    "K5": (
        ("K5-1-tb-amount", "value", "K5-1 试算表2801期末"),
        ("K5-1-audited-net", "value", "K5-1 审定净值合计"),
        ("K5-1-audited-receivable", "value", "K5-1 审定原值合计"),
    ),
    "K6": (
        ("K6-1-tb-amount", "value", "K6-1 试算表1481期末"),
        ("K6-1-audited-asset", "value", "K6-1 资产审定合计"),
        ("K6-1-audited-liab", "value", "K6-1 负债审定合计"),
    ),
    # 🔴 K7 不登记 K7-1-audited-total（推送读侧声明、真库无此键，PATHS 终裁）
    "K7": (
        ("K7-1-tb-amount", "value", "K7-1 试算表2401期末"),
        ("K7-1-audited-net", "value", "K7-1 审定净值合计"),
        ("K7-1-audited-receivable", "value", "K7-1 审定原值合计"),
    ),
    "K8": (("K8-1-tb-amount", "value", "K8-1 试算表6601本期发生"),),
    "K9": (
        ("K9-1-tb-amount", "value", "K9-1 试算表6602本期发生"),
        ("K9-1-audited-total", "value", "K9-1 审定合计"),
    ),
    "K10": (("K10-1-tb-amount", "value", "K10-1 试算表6117本期发生"),),
    "K11": (("K11-1-tb-amount", "value", "K11-1 试算表6701本期发生"),),
    "K12": (("K12-1-tb-amount", "value", "K12-1 试算表6301本期发生"),),
    "K13": (("K13-1-tb-amount", "value", "K13-1 试算表6711本期发生"),),
}


def records(code: str, wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 J/K 底稿的值来源记录；没有数据 ⇒ []。纯标量透传（无行清单重算，PATHS 终裁）。"""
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
                    f"{label} · {field_name_cn(item, field)}", "审定表保存 / 试算表更新时写入的数值，原样记录"))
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