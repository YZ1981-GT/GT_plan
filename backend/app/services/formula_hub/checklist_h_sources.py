"""H 循环审定表值来源（spec h-cycle-formula-second-tier-closure 波次 2，R1 路径 B）。

H2~H10 无审定表行同步（H1 走 ``wp_table_linkage`` 路径 A、H7 前端未实现），本模块把审定表
**前端已保存的标量**原样透传 + **行清单**按前端权威实现重算后写进值来源库，口径逐函数对照前端
（键名/行字段全部从前端源码字面量摘录，裁决记录见 ``tmp_h_formula_review/KEYS_FINAL.md``）：

* H2 在建工程：``H2-1-rows`` / ``H2-1-impair-rows`` 逐行审定（``calcAuditedAmount`` = 未审 + 调整，
  与 ``useH2Adjudication._applyFormulas`` 同式）；``H2-1-materials`` 工程物资审定标量；
* H3 投资性房地产（仅成本轨）：``H3-1-cost-*`` 三区块逐行审定；选轨标量 ``H3-measurement-model``
  读它判轨（公允轨不做，design §8 已定死）；
* H4 工程物资：``H4-1-rows`` 一个数组分原值 / 减值两段（行内 ``section`` 字段，缺省 original），
  逐行审定 + 净值合计标量 ``H4-1-adjudicated-total``（= 原值审定 − 减值审定，前端 ``netTotalRow.endAudited``）；
* H5 油气资产：三区块逐行审定 + 前端已存四标量（cost-total / cost-debit / cost-credit / depletion-credit）；
* H6 固定资产清理：逐行审定 + 三标量（end-balance-audited / disposal-gain-loss / H6-2 subtotal-gain-loss）；
* H8 使用权资产：三区块逐行审定 + ``_writeTotals`` 九标量透传（含旧兼容键）；
* H9 租赁负债：逐行审定 + 四标量透传；
* H10 资产处置损益：审定合计标量 ``H10-1-adjudicated-amount``（🔴 值存 conclusion 列非 remark，特判）。

铁律同 :mod:`checklist_value_sources`：宁缺勿造（空白行 / 非有限数不记）、合计 / 小计行跳过、
金额 round 2 位（JS 同款舍入）、行结构演进导致重算抛错 ⇒ 跳过该行。
🔴 导入顺序：先主模块、后本模块（同 ``checklist_f1_sources`` 文件头），不要重排。
"""
from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：先主模块、后伴生模块（理由见 checklist_f2_sources 文件头），不要重排
from app.services.formula_hub.checklist_value_sources import ROUND_AMOUNT, _amount_atom  # isort: skip
from app.services.formula_hub.checklist_aggregates import (  # isort: skip
    _emit,
    _is_summary_row,
    _row_id,
    _row_label,
    _rows_of,
    _scalar_of,
)
from app.services.formula_hub.f_cycle_common import js_round2 as _r
from app.services.formula_hub.value_provenance import wp_value_key
from app.services.formula_push.js_compat import parse_num, read_number

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]
Computed = list[tuple[str, float, list[dict[str, Any]]]]

# ── 行清单科（重算逐行审定）────────────────────────────────────────────────────

#: 科 → (条目, 行标签, 标签说明)；行审定 = 未审 + 账项调整 + 重分类（calcAuditedAmount 同式）
_ROW_SHEETS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "H2": (("H2-1-rows", "name", "H2-1 在建工程审定表"),
           ("H2-1-impair-rows", "name", "H2-1 减值准备审定")),
    # H3 公允轨不做（design §8）；行结构三类不同 ⇒ 单独计算（见 _compute_h3_*）
    "H4": (("H4-1-rows", "name", "H4-1 工程物资审定表"),),
    "H5": (("H5-1-cost-rows", "category", "H5-1 油气资产原值审定"),
           ("H5-1-depletion-rows", "category", "H5-1 累计折耗审定"),
           ("H5-1-impairment-rows", "category", "H5-1 减值准备审定")),
    "H6": (("H6-1-rows", "name", "H6-1 固定资产清理审定表"),),
    "H8": (("H8-1-cost-rows", "category", "H8-1 使用权资产原值审定"),
           ("H8-1-dep-rows", "category", "H8-1 累计折旧审定"),
           ("H8-1-impair-rows", "category", "H8-1 减值准备审定")),
    "H9": (("H9-1-rows", "name", "H9-1 租赁负债审定表"),),
}

#: 标量透传：科 → (条目, 字段, 标签)；值 = 前端 onSave 落库的 remark 原文，非有限数不记
_SCALARS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "H2": (("H2-1-materials", "audited", "H2-1 工程物资审定数"),),
    "H4": (("H4-1-adjudicated-total", "value", "H4-1 净值审定合计"),
           ("H4-1-end-total", "value", "H4-1 净值期末审定"),
           ("H4-1-begin-total", "value", "H4-1 净值期初审定")),
    "H5": (("H5-1-cost-total", "value", "H5-1 原值审定合计"),
           ("H5-1-cost-debit", "value", "H5-1 原值本期借方"),
           ("H5-1-cost-credit", "value", "H5-1 原值本期贷方"),
           ("H5-1-depletion-credit", "value", "H5-1 累计折耗本期贷方")),
    "H6": (("H6-1-end-balance-audited", "value", "H6-1 期末审定合计"),
           ("H6-1-begin-balance-audited", "value", "H6-1 期初审定合计"),
           ("H6-1-disposal-gain-loss", "value", "H6-1 清理净损益"),
           ("H6-2-subtotal-gain-loss", "value", "H6-2 清理净损益合计")),
    "H8": (("H8-1-cost-audited-total", "value", "H8-1 原值审定合计"),
           ("H8-1-dep-audited-total", "value", "H8-1 累计折旧审定合计"),
           ("H8-1-impair-audited-total", "value", "H8-1 减值准备审定合计"),
           ("H8-1-net-audited", "value", "H8-1 净额审定"),
           ("H8-1-cost-begin-total", "value", "H8-1 原值期初审定合计"),
           ("H8-1-dep-begin-total", "value", "H8-1 累计折旧期初审定合计"),
           ("H8-1-dep-current-provision", "value", "H8-1 折旧本期计提"),
           ("H8-1-cost-audited", "value", "H8-1 原值审定数（旧兼容键）"),
           ("H8-1-accdep-audited", "value", "H8-1 累计折旧审定数（旧兼容键）")),
    "H9": (("H9-1-liability-audited", "value", "H9-1 租赁负债审定合计"),
           ("H9-1-unearned-audited", "value", "H9-1 未确认融资费用审定合计"),
           ("H9-1-net-audited", "value", "H9-1 租赁负债净额审定"),
           ("H9-1-fs-amount", "value", "H9-1 租赁负债报表数")),
}

#: H10 审定合计（值存 conclusion 列非 remark，:func:`_scalar_text` 特判）
_H10_ADJUDICATED_ITEM = "H10-1-adjudicated-amount"

#: 逐科 prune 条目清单（= 行清单条目 + 标量条目 + H10 特例）
def prune_items(code: str) -> list[str]:
    out = [item for item, _label, _head in _ROW_SHEETS.get(code, ())]
    out += [item for item, _field, _label in _SCALARS.get(code, ())]
    if code == "H3":
        # H3 行清单在 records() 里特判（三区块），但 prune 须覆盖
        out += ["H3-1-cost-original-rows", "H3-1-cost-dep-rows", "H3-1-cost-impair-rows"]
    if code == "H10":
        out.append(_H10_ADJUDICATED_ITEM)
    return list(dict.fromkeys(out))


def _num(row: Mapping[str, Any], *keys: str) -> float:
    """``Number(raw.a) || 0`` 链：按顺序取第一个能解析出非零数的键（前端旧字段名回退）。"""
    for key in keys:
        value = row.get(key)
        if value is not None:
            parsed = parse_num(value)
            if parsed:
                return parsed
    return 0.0


def _scalar_text(responses: Mapping[str, Any], item: str, *, conclusion_ok: bool = False) -> str | None:
    """标量条目原文（remark；H10 审定合计读 conclusion）。空白或解析不出数 ⇒ None。

    🔴 必须用 :func:`read_number`（非有限数返 None）而不是 ``parse_num``：``parse_num`` 把
    「not-a-number」「  」都折成 0，会让脏数据被当成「记了 0」写进值来源库（宁缺勿造）。
    """
    raw = responses.get(item)
    if not isinstance(raw, Mapping):
        return None
    text = raw.get("remark") if not conclusion_ok else (raw.get("conclusion") or raw.get("remark"))
    if not isinstance(text, str) or not text.strip():
        return None
    return text if read_number(text) is not None else None


def _is_blank_row(row: Mapping[str, Any], keys: tuple[str, ...]) -> bool:
    return not any(parse_num(row.get(k)) for k in keys)


# ── 各科行计算（口径逐函数对照前端，不另起算法）────────────────────────────────


def _compute_unadj_adj(row: Mapping[str, Any]) -> Computed:
    """未审 + 账项调整（+ 重分类）型：H2 / H6 / H9 行审定。

    新格式取 ``endUnadjusted`` / ``endAdjustment``；旧格式回退 ``unadjusted / endBalance`` +
    ``aje + rje``（H6 / H9 normalize 同型，H2 前端无旧格式回退但多认无害——旧字段解析不出即 0）。
    """
    has_new = row.get("endUnadjusted") is not None or row.get("beginUnadjusted") is not None
    if has_new:
        end_unadj, end_adj = parse_num(row.get("endUnadjusted")), parse_num(row.get("endAdjustment"))
    else:
        end_unadj = _num(row, "unadjusted", "endBalance")
        end_adj = parse_num(row.get("aje")) + parse_num(row.get("rje"))
    audited = end_unadj + end_adj
    return [("endAudited", _r(audited), [
        _amount_atom("WP_ROW", "期末未审数", end_unadj),
        _amount_atom("WP_ROW", "期末账项调整", end_adj),
    ])]


def _compute_h3_row(row: Mapping[str, Any], block: str) -> Computed:
    """H3 成本轨行审定（三区块同式：unadjusted + aje + rje；期末余额各区块结构不同，只记审定）。"""
    unadj = parse_num(row.get("unadjusted"))
    aje = parse_num(row.get("aje"))
    rje = parse_num(row.get("rje"))
    return [("audited", _r(unadj + aje + rje), [
        _amount_atom("WP_ROW", "期末未审数", unadj),
        _amount_atom("WP_ROW", "账项调整", aje),
        _amount_atom("WP_ROW", "重分类调整", rje),
    ])]


def _blank_fields(code: str, item: str) -> tuple[str, ...]:
    """判断行是否空白的字段集合（任一字段的 parse_num 非 0 ⇒ 非空白）。

    H5/H8/H9 的审定表前端实现有两套行格式：
    - 旧格式：``unadjusted`` / ``aje`` / ``rje``（或 ``creditAmount`` / ``debitAmount``）；
    - 新格式：``endUnadjusted`` / ``endAdjustment``（H2 也用这套）。
    空白检查须同时看两套字段，否则新格式行会被误判空白跳过（真库刷新时新格式数据无法入库）。
    """
    if code == "H5":
        # H5 三区块（原值/折耗/减值）：旧格式三字段 + 新格式两字段
        return ("beginBalance", "debit", "credit", "unadjusted", "aje", "rje",
                "endUnadjusted", "endAdjustment")
    if code in ("H8", "H9"):
        # H8 三区块 / H9 单表：旧格式五字段 + 新格式两字段
        return ("beginBalance", "creditAmount", "debitAmount", "unadjusted", "aje",
                "endUnadjusted", "endAdjustment")
    # H2 / H4 / H6：默认三字段（H2 已全用新格式，H4/H6 可能混用）
    return ("beginUnadjusted", "endUnadjusted", "unadjusted", "endAdjustment")


def records(code: str, wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 H 底稿的值来源记录；没有数据 ⇒ []。"""
    out: list[Record] = []
    if code == "H3":
        # 选轨标量是**裸字符串**（``saveImmediate(ITEM_ID, target)`` ⇒ remark = "fair_value"/"cost"，
        # 缺省即 cost）。🔴 不走 :func:`_scalar_text`：它做 ``read_number`` 校验（数值标量专用），
        # 选轨值是非数文本会被判 None ⇒ 恒按成本轨处理。
        raw_model = responses.get("H3-measurement-model")
        model = raw_model.get("remark") if isinstance(raw_model, Mapping) else (
            raw_model if isinstance(raw_model, str) else None)
        if isinstance(model, str) and model.strip() == "fair_value":
            return out  # 公允轨：成本轨键不产出（宁缺勿造）；公允轨条目留 REALTIME（design §8）
        for item, head in (("H3-1-cost-original-rows", "H3-1 投资性房地产原值审定"),
                           ("H3-1-cost-dep-rows", "H3-1 投资性房地产累计折旧审定"),
                           ("H3-1-cost-impair-rows", "H3-1 投资性房地产减值准备审定")):
            out += _row_records(code, item, head, "category", wp_id, responses, _compute_h3_row)
    else:
        for item, label_field, head in _ROW_SHEETS.get(code, ()):
            out += _row_records(code, item, head, label_field, wp_id, responses, _compute_unadj_adj)
    for item, field, label in _SCALARS.get(code, ()):
        text = _scalar_text(responses, item)
        if text is None:
            continue
        value = parse_num(text)
        if not math.isfinite(value):
            continue
        key = wp_value_key(wp_id, item, "_aggregate", field)
        out.append((key, _r(value), [_amount_atom("WP_ROW", "前端已存审定值", value)],
                    f"{label} · {_field_cn(code, item, field)}", "审定表保存时前端写入的审定值，原样记录"))
    if code == "H10":
        text = _scalar_text(responses, _H10_ADJUDICATED_ITEM, conclusion_ok=True)
        if text is not None:
            value = parse_num(text)
            if math.isfinite(value):
                key = wp_value_key(wp_id, _H10_ADJUDICATED_ITEM, "_aggregate", "value")
                out.append((key, _r(value), [_amount_atom("WP_ROW", "前端已存审定合计", value)],
                            "H10-1 审定合计 · 审定数", "审定表保存时前端写入结论列的审定合计，原样记录"))
    # ── 资产处置损益（H10 特例）：值存 conclusion 列非 remark ─────────────────
    # H10 审定合计标量（spec h-cycle-formula-second-tier-closure R1 路径 B）：
    # 前端 useH10Adjudication.emitAdjudicated 把审定合计存进 conclusion 列（非 remark），
    # 记录器读 conclusion 并原样记入值来源库（宁缺勿造：空白或解析失败不记）。
    return out


def _field_cn(code: str, item: str, field: str) -> str:
    from app.services.formula_hub.value_source_field_names import field_name

    return field_name(item, field) or field


def _row_records(code: str, item: str, head: str, label_field: str, wp_id: Any,
                 responses: Mapping[str, Any], compute) -> list[Record]:
    out: list[Record] = []
    blank = _blank_fields(code, item)
    for row in _rows_of(responses, item):
        row_id = _row_id(row)
        if not row_id or row_id.startswith("__") or _is_summary_row(row) or row.get("isSubtotal") \
                or row.get("isTotal") or _is_blank_row(row, blank):
            continue
        try:
            computed = compute(row) if code != "H3" else compute(row, item)
        except Exception as exc:  # noqa: BLE001 —— 行结构演进 / 脏数据：跳过该行
            logger.debug("H 审定表行重算失败 %s/%s: %s", item, row_id, exc)
            continue
        out.extend(_emit(wp_id, item, head, _row_label(row, label_field, row_id), row_id, computed))
    return out