"""G 循环（金融资产投资）审定表值来源（spec g-cycle-formula-second-tier-closure 波次 3，R2 路径 B）。

G1~G14 无审定表行同步（行清单键真库全 NULL/'[]'，ROI_TABLE B2 终裁），本模块只把审定表
**前端已保存的审定结论键**原样透传进值来源库（键 ``wp:{wp_id}:{item}:_aggregate:{field}``，
形态同 :mod:`checklist_i_sources` / :mod:`checklist_l_sources`），供公式管理「数据链路 / 值来源」
回答键从哪来，并为波次 4 勾稽（``g{c}_extra_checks``）提供审定侧读值。

裁决依据 ``tmp_g_value_coverage/ROI_TABLE.md``（2026-12-18 现扫，用户已拍板「确认，继续」）：
* A1 六科审定结论键 ``G{c}-1-adjudicated-amount``（G2/G3/G4/G5/G9/G10，🔴 值存 **conclusion 列**
  非 remark——写入方 ``GtG{c}*.vue`` / ``useG{c}Adjudication.notifyAdjudicated`` 落 conclusion）；
* A2/A3 修正（2026-12-18 实施中核实）：ROI 表原列的 ``G8/G9/G11-adj-tb-writeback`` 是 RG-10
  模板化拼接键，旧自动回写路径已随 spec ``tb-writeback-explicit-publish-gate`` 退役（全前端
  字面量零命中），**不登记**；A2 改记 ``G8-1-adjudicated-amount``（写方
  ``useG8Adjudication.notifyAdjudicated`` 活路径）、A3 即 ``G11-1-adjudicated-amount``；
* 🔴 G1/G6 结论键不登记（``balance_adj_extract.AUDITED_SOURCES`` 已裁 ``Unavailable``：
  G1 宿主只收科目码 1501 的事件、G6 发布码 1505 vs 监听 1503，键从未写入；缺陷记录不修，
  design §8.1~8.2）；
* 不做：G7 附注主键（A4）/ 披露键（B1）/ 行清单键（B2）/ ``G{c}-1-tb-amount`` 推送快照（B3，
  照 M/N 先例）。

三态纪律：结论列读不到 / 空白 / 解析不出数不产出，不写 0（宁缺勿造）。
两个触发点（``linkage_gcyc``）：统一刷新「底稿表间关联」步骤 + ``WORKPAPER_SAVED`` 保存事件。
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

#: 审定结论键：科 → (条目, 字段, 标签)。值 = 前端审定确认写入 conclusion 列的审定合计原文。
#: G8 系 A2 修正项（writeback 键退役）；G11 系 A3；G1/G6 有意不登记（Unavailable，见文件头）。
_CONCLUSIONS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "G2": (("G2-1-adjudicated-amount", "value", "G2-1 应收利息审定合计"),),
    "G3": (("G3-1-adjudicated-amount", "value", "G3-1 应收股利审定合计"),),
    "G4": (("G4-1-adjudicated-amount", "value", "G4-1 债权投资审定合计"),),
    "G5": (("G5-1-adjudicated-amount", "value", "G5-1 长期应收款审定合计"),),
    "G8": (("G8-1-adjudicated-amount", "value", "G8-1 其他权益工具投资审定合计"),),
    "G9": (("G9-1-adjudicated-amount", "value", "G9-1 其他非流动金融资产审定合计"),),
    "G10": (("G10-1-adjudicated-amount", "value", "G10-1 交易性金融负债审定合计"),),
    "G11": (("G11-1-adjudicated-amount", "value", "G11-1 投资收益审定合计"),),
}


def records(code: str, wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 G 底稿的值来源记录；没有数据 ⇒ []。纯结论键透传（无行清单重算，B2 终裁）。"""
    out: list[Record] = []
    for item, field, label in _CONCLUSIONS.get(code, ()):
        text = _conclusion_text(responses, item)
        if text is None:
            continue
        value = parse_num(text)
        if not math.isfinite(value):
            continue
        key = wp_value_key(wp_id, item, "_aggregate", field)
        out.append((key, _r(value), [_amount_atom("WP_ROW", "前端已存审定合计", value)],
                    f"{label} · {field_name_cn(item, field)}", "审定确认时前端写入结论列的审定合计，原样记录"))
    return out


def prune_items(code: str) -> list[str]:
    """该科拥有的检查表条目（清旧键用）；只含本模块记的结论键条目。"""
    return list(dict.fromkeys(item for item, _field, _label in _CONCLUSIONS.get(code, ())))


def _conclusion_text(responses: Mapping[str, Any], item: str) -> str | None:
    """审定结论键原文（conclusion 列优先，remark 兜底——写入方一律 conclusion，兜底防口径漂移）。

    🔴 必须用 :func:`read_number`（非有限数返回 None）而不是 ``parse_num``：后者把
    「not-a-number」「Infinity」都折成 0，会让脏数据被当成「记了 0」写进值来源库（宁缺勿造）。
    """
    raw = responses.get(item)
    if not isinstance(raw, Mapping):
        return None
    text = raw.get("conclusion") or raw.get("remark")
    if not isinstance(text, str) or not text.strip():
        return None
    return text if read_number(text) is not None else None


def field_name_cn(item: str, field: str) -> str:
    from app.services.formula_hub.value_source_field_names import field_name

    return field_name(item, field) or field