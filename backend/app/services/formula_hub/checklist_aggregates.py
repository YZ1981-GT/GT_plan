"""检查表聚合器 —— checklist_value_sources 的伴生模块（行数门禁拆分，2026-12-12）。

行读取助手（_rows_of / _is_summary_row / _row_id / _row_label / _as_bool / _scalar_of /
_scalar_mapping）+ 组记录助手（_row_records / _emit / _records_from）+ 聚合器
（D2-10 / D2-12 / D2-7 / D4-14 / D6-6 / D7-3 / D7-7 / D4 截止日）。
D1-13 抽样聚合与全部 compute / SPECS 留在主模块。
口径与宁缺勿造铁律见 :mod:`checklist_value_sources` docstring；公共 API 不变。
"""
from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.services.formula_hub.checklist_value_sources import (
    ROUND_AMOUNT,
    ROUND_RATE,
    _SUMMARY_ROW_ID,
    _amount_atom,
    _atom,
    _compute_d2_migration,
)
from app.services.formula_hub.formula_subjects import subject_for_item
from app.services.formula_hub.formula_value_bindings import label_ref
from app.services.formula_hub.value_provenance import wp_value_key
from app.services.formula_hub.value_source_field_names import field_name
from app.services.formula_push.js_compat import parse_num

if TYPE_CHECKING:  # 只给注解用；运行时主模块与本模块互相导入，不在模块级取
    from app.services.formula_hub.checklist_value_sources import ChecklistSpec

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]


#: 逐行重算记录的口径说明（来源面板「口径」列；原为英文标识 ``checklist_compute:{条目}``）
ROW_RULE = "检查表逐行重算（与页面同口径）"


def _field_label(item: str, field: str) -> str:
    """来源标签里的项目名：登记了元数据的取元数据 ``name``，否则查字段中文名表，再否则原样用字段名。

    按条目前缀在 ``formula_subjects.SUBJECTS[*].item_prefixes`` 找科目，再查该科目的值绑定登记（D1 在
    :mod:`d1_value_bindings`，spec formula-center-generalization-and-coverage C4）；没有元数据名称的字段查
    :mod:`value_source_field_names`（C10，全循环登记；D1 那一节的理由见守卫 ``test_d1_formula_text_single_source``）。

    元数据里 id 不见了（标签改名）/ 中文名表漏登记 ⇒ 回退字段名、不抛错（来源记录 fail-open）；守卫
    ``test_value_source_labels_chinese`` 负责把漏项打红。
    """
    subject = subject_for_item(item)
    ref = label_ref(subject, item, field) if subject else None
    if ref is not None:
        from app.services.formula_hub.formula_meta import meta_name

        name = meta_name(subject, ref[0], ref[1])
        if name:
            return name
    return field_name(item, field) or field


# ── 行数据读取 ───────────────────────────────────────────────────────────────


def _rows_of(responses: Mapping[str, Mapping[str, Any] | str], item: str) -> list[dict[str, Any]]:
    """读 ``checklist_responses`` 里条目的行 JSON。

    兼容两种上游格式：
    * D1 ``_read_responses``：``{item_id: {"remark": json_str, "conclusion": ..., "version": ...}}``
    * D5/D6 ``_read_entries`` + comprehension：``{item_id: raw_json_str}``
    """
    raw = responses.get(item)
    if isinstance(raw, Mapping):
        remark = raw.get("remark")
    elif isinstance(raw, str):
        remark = raw
    else:
        return []
    if not isinstance(remark, str) or not remark.strip():
        return []
    try:
        parsed = json.loads(remark)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [r for r in parsed if isinstance(r, Mapping)]


def _is_summary_row(row: Mapping[str, Any]) -> bool:
    """合计行跳过（派生值由各行来源展开，合计是另一层聚合、不属本记录器）。"""
    return row.get("rowType") == "summary" or row.get("rowId") == _SUMMARY_ROW_ID


def _row_id(row: Mapping[str, Any]) -> str:
    """行主键：各表命名不一（D1-9/D5-4 用 ``rowId``，D1-15/D1-16 用 ``id``），两个都试。"""
    for field in ("rowId", "id"):
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _row_label(row: Mapping[str, Any], field: str, row_id: str) -> str:
    value = row.get(field)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return row_id


def _as_bool(value: Any) -> bool:
    """布尔原子解析：真值 / ``"true"`` / ``"Y"`` → True（前端 ``value === true || 'true' || 'Y'`` 同口径）。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "y", "是")
    return False


def _scalar_of(response: Mapping[str, Any] | None) -> Any:
    """从 ``{item: {remark|str}}`` 或裸字符串形状里取标量原文（聚合分母常用单值键）。

    linkage 传的 remarks 快照是 ``{item: remark原文}`` 裸字符串形状（同 :func:`_rows_of` 的双形状兼容），
    只认 Mapping 会让单值键恒取不到（2026-12-17 真库实测发现的假绿：单测全用 Mapping 形状）。
    """
    if isinstance(response, Mapping):
        raw = response.get("remark")
        return raw if isinstance(raw, str) else (response if isinstance(raw, (int, float)) else None)
    return response if isinstance(response, str) else None


def _scalar_mapping(responses: Mapping[str, Mapping[str, Any]], item: str) -> Mapping[str, Any]:
    """取某条目的原始 JSON（对象形状，如抽样参数 ``{targetSampleSize: …}``）；解析失败 → {}。"""
    raw = responses.get(item)
    if isinstance(raw, Mapping):
        text = raw.get("remark")
    elif isinstance(raw, str):
        text = raw
    else:
        return {}
    if not isinstance(text, str) or not text.strip():
        return {}
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, Mapping) else {}

def _emit(wp_id: Any, item: str, label: str, row_label: str, row_id: str,
          computed: list[tuple[str, float, list[dict[str, Any]]]]) -> list[Record]:
    """把 compute 输出转成 Record 列表（与 :func:`_row_records` 同键格式，供聚合器复用）。"""
    return _records_from(wp_id, item, label, row_label, row_id, computed)


def _records_from(wp_id: Any, item: str, label: str, row_label: str, row_id: str,
                  computed: list[tuple[str, float, list[dict[str, Any]]]]) -> list[Record]:
    out: list[Record] = []
    for field, value, inputs in computed:
        if not math.isfinite(value):  # 宁缺勿造：NaN / ±∞ 不记
            continue
        ref = [dict(inp) for inp in inputs]
        for i, inp in enumerate(ref):
            if inp.get("source_ref") is None:
                ref[i]["source_ref"] = wp_value_key(wp_id, item, row_id, field)
        out.append((wp_value_key(wp_id, item, row_id, field), float(value), ref,
                    f"{label} · {row_label} · {_field_label(item, field)}", ROW_RULE))
    return out

# ── 组记录 ───────────────────────────────────────────────────────────────────


def _row_records(wp_id: Any, spec: ChecklistSpec, row: Mapping[str, Any],
                 row_id: str, label: str) -> list[Record]:
    """按 spec 重算一行并组来源记录（compute 抛错 ⇒ 跳过该行，不让单行问题影响整表）。"""
    try:
        computed = spec.compute(row)
    except Exception as exc:  # noqa: BLE001 —— 行结构演进 / 脏数据：跳过该行
        logger.debug("检查表行重算失败 %s/%s: %s", spec.item, row_id, exc)
        return []
    out: list[Record] = []
    for field, value, inputs in computed:
        if not math.isfinite(value):  # 宁缺勿造：NaN / ±∞ 不记
            continue
        ref = [dict(inp) for inp in inputs]
        for i, inp in enumerate(ref):
            if inp.get("source_ref") is None:
                # 行内输入原子指向同表同格来源键（该 field 若也入库则可下钻；不入库时只是标识）
                ref[i]["source_ref"] = wp_value_key(wp_id, spec.item, row_id, field)
        key = wp_value_key(wp_id, spec.item, row_id, field)
        out.append((key, float(value), ref, f"{spec.label} · {label} · {_field_label(spec.item, field)}",
                    ROW_RULE))
    return out

#: D6-6 检查金额列 → 中文（原子名里不露英文字段名）
_D6_AMOUNT_NAMES = {"debitAmount": "借方金额", "creditAmount": "贷方金额"}


def _aggregate_d6_ratio(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D6-6 检查比例（三方向，分母按方向拆分）。

    权威实现 ``useD6Inspection.checkRatioSummary``：本期借方分母 = D6-2 Σ``debitAmount``、本期贷方分母
    = Σ``creditAmount``、期后结转分母 = Σ``endAudited``；检查金额取 D6-6 block1 借 / block1 贷 / block2 贷。
    分母 ≤ 0 ⇒ 该方向不记（前端 ratio 记 0，本层宁缺勿造）。
    """
    d62 = _rows_of(responses, "D6-2-rows")
    if not d62:
        return []
    denominators = {
        "本期借方": sum(parse_num(r.get("debitAmount")) for r in d62),
        "本期贷方": sum(parse_num(r.get("creditAmount")) for r in d62),
        "期后结转": sum(parse_num(r.get("endAudited")) for r in d62),
    }
    block1 = _rows_of(responses, "D6-6-block1-rows")
    block2 = _rows_of(responses, "D6-6-block2-rows")
    checks = {
        "本期借方": (sum(parse_num(r.get("debitAmount")) for r in block1), "D6-6-block1-rows", "debitAmount"),
        "本期贷方": (sum(parse_num(r.get("creditAmount")) for r in block1), "D6-6-block1-rows", "creditAmount"),
        "期后结转": (sum(parse_num(r.get("creditAmount")) for r in block2), "D6-6-block2-rows", "creditAmount"),
    }
    out: list[Record] = []
    for direction, book_amount in denominators.items():
        check_amount, item, field = checks[direction]
        if book_amount <= 0:
            continue  # 分母不可用 ⇒ 该方向不记
        ratio = check_amount / book_amount
        key = wp_value_key(wp_id, item, "_aggregate", f"ratio_{direction}")
        inputs = [
            _amount_atom("WP_ROW", f"检查金额 Σ{_D6_AMOUNT_NAMES[field]}", check_amount),
            _amount_atom("CROSS_SHEET", f"D6-2 账面金额（{direction}）", book_amount,
                         wp_value_key(wp_id, "D6-2-rows", "_aggregate", field)),
        ]
        out.append((key, round(ratio, ROUND_RATE), inputs,
                    f"D6-6 检查比例 · {_field_label(item, f'ratio_{direction}')}",
                    f"检查金额 ÷ D6-2 {direction}账面金额"))
    return out


def _aggregate_d2_migration(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D2-10 迁徙率矩阵：逐行 avgRate / expectedLossRate（后续行均值链）。

    矩阵是**有序行数组**（每行一个账龄段，expectedLossRate = 本行 avgRate × 后续各行 avgRate 连乘），
    不能走通用逐行 spec（compute 拿不到后续行）⇒ 在这里整体重算，复用 :func:`_compute_d2_migration`。
    """
    rows = [r for r in _rows_of(responses, "D2-ecl-migration-matrix") if not _is_summary_row(r)]
    if not rows:
        return []
    avgs: list[float] = []
    for row in rows:
        rates = [r for r in (parse_num(row.get("year1Rate")), parse_num(row.get("year2Rate")),
                             parse_num(row.get("year3Rate"))) if r > 0]
        avgs.append(sum(rates) / len(rates) if rates else 0.0)
    out: list[Record] = []
    for idx, row in enumerate(rows):
        row_id = _row_id(row)
        if not row_id:
            continue
        computed = _compute_d2_migration(row, subsequent=avgs[idx + 1:])
        out.extend(_emit(wp_id, "D2-ecl-migration-matrix", "D2-10 迁徙率矩阵",
                         _row_label(row, "agingBand", row_id), row_id, computed))
    return out


def _aggregate_d2_pledge(wp_id: Any, responses: Mapping[str, Mapping[str, Any]],
                         pledge_denominator: float | None = None) -> list[Record]:
    """D2-12 质押情况：质押金额合计 / 期末余额合计 / 质押比例（跨表审定总额）。

    权威实现 ``useD2PledgeCheck``：``pledgeTotal`` = Σ``pledgeAmount``、``pledgeEndBalanceTotal`` =
    Σ``endBalance``、``pledgeRatio`` = ``calculatePledgeRatio(pledgeTotal, auditedTotal)``（审定总额 0 → 0）。
    🔴 审定总额两级回退（spec d-cycle-formula-second-tier-closure 任务 5.1，同前端回退链）：
    ①主键 ``D2-adj-total-audited``（全仓无写入方，前端注释已知）；②调用方传入的 ``pledge_denominator``
    （值来源库 D2-1 原值合计期末审定键 ``D2-adj:total:current-aud``，写入方 ``d2_value_sources``，
    与页面 crossSheet 注入 adjudicationForDisclosure.total.current 同源同口径；同步纯函数读不了库，
    由 ``save_and_prune`` D2 分支查好经 ``records`` 传入）。两级都没有 ⇒ 比例不记（前端此时显示 N/A）。
    """
    rows = _rows_of(responses, "D2-pledge-rows")
    if not rows:
        return []
    pledge_total = sum(parse_num(r.get("pledgeAmount")) for r in rows)
    end_balance_total = sum(parse_num(r.get("endBalance")) for r in rows)
    audited_total = parse_num(_scalar_of(responses.get("D2-adj-total-audited")))
    denominator_ref = wp_value_key(wp_id, "D2-adj-total-audited")
    if audited_total <= 0 and pledge_denominator is not None:
        audited_total = float(pledge_denominator)
        from app.services.formula_hub.d2_value_sources import _key as _d2_key

        denominator_ref = _d2_key(wp_id, "D2-adj", "total", "current-aud")
    item = "D2-pledge-rows"
    out: list[Record] = [
        (wp_value_key(wp_id, item, "_aggregate", "pledgeTotal"), round(pledge_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "质押金额合计", pledge_total)],
         f"D2-12 质押情况 · {_field_label(item, 'pledgeTotal')}", "Σ 质押金额"),
        (wp_value_key(wp_id, item, "_aggregate", "pledgeEndBalanceTotal"), round(end_balance_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "质押客户期末余额合计", end_balance_total)],
         f"D2-12 质押情况 · {_field_label(item, 'pledgeEndBalanceTotal')}", "Σ 质押客户期末余额"),
    ]
    if audited_total > 0:  # 分母不可得 ⇒ 比例不记（前端此时显示 N/A）
        ratio = pledge_total / audited_total  # calculatePledgeRatio
        out.append((wp_value_key(wp_id, item, "_aggregate", "pledgeRatio"), round(ratio, ROUND_RATE),
                    [_amount_atom("WP_ROW", "质押金额合计", pledge_total),
                     _amount_atom("CROSS_SHEET", "审定表应收账款审定总额", audited_total,
                                  denominator_ref)],
                    f"D2-12 质押情况 · {_field_label(item, 'pledgeRatio')}", "质押金额合计 ÷ 审定总额"))
    return out


def _aggregate_d2_factoring(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D2-12 保理业务：CAS 23 终止确认判定（逐行）+ 终止确认笔数（聚合）。

    权威实现 ``useD2PledgeCheck.determineDerecognition``（解析行时现算、不信任持久化值）：
    风险已转移 → 终止确认；风险未转移且未保留控制 → 终止确认；其他 → 不终止确认。
    """
    rows = _rows_of(responses, "D2-factoring-rows")
    if not rows:
        return []
    item = "D2-factoring-rows"
    out: list[Record] = []
    derecognized = 0
    for row in rows:
        row_id = _row_id(row)
        if not row_id:
            continue
        risk = _as_bool(row.get("riskTransferred"))
        control = _as_bool(row.get("controlRetained"))
        conclusion = "终止确认" if (risk or not control) else "不终止确认"
        if conclusion == "终止确认":
            derecognized += 1
        out.append((wp_value_key(wp_id, item, row_id, "derecognition_str"), 1.0 if conclusion == "终止确认" else 0.0,
                    [_atom("WP_ROW", "风险已转移", risk),
                     _atom("WP_ROW", "保留控制", control)],
                    f"D2-12 保理业务 · {_row_label(row, 'debtorName', row_id)} · "
                    f"{_field_label(item, 'derecognition_str')}（1=终止确认）",
                    "CAS 23：风险已转移 或 风险未转移且未保留控制 → 终止确认"))
    out.append((wp_value_key(wp_id, item, "_aggregate", "derecognizedCount"), float(derecognized),
                [_amount_atom("WP_ROW", "终止确认笔数", derecognized)],
                f"D2-12 保理业务 · {_field_label(item, 'derecognizedCount')}", "终止确认判定为「终止确认」的行数"))
    return out


def _aggregate_d2_voucher_summary(wp_id: Any, responses: Mapping[str, Mapping[str, Any]],
                                  coverage_denominator: float | None = None) -> list[Record]:
    """D2-7 抽凭双区统计：已检查金额 / 笔数 / 异常笔数 / 异常金额 / 异常率 / 覆盖率。

    权威实现 ``useD2VcAuditSummary.computeAuditSummary``（本期 + 期后两区合并）：
    行金额 = ``debitAmount`` + ``creditAmount``；异常 = ``isAbnormal`` 非空字符串；
    ``abnormalRate`` = 异常笔数 / 总笔数 × 100（百分比值，无行 → 不记）；
    ``coverageRatio`` = 已检查金额 / 试算表 1122 本期借方发生额 × 100（百分比值，分母 0 → 0，
    同前端 ``occurrenceAmount > 0`` 才除）。分母由调用方（:func:`checklist_value_sources.save_and_prune`
    的 D2 分支）查 TB 叶子汇总传入；查不到（``None``）⇒ 不记覆盖率（宁缺勿造）。
    """
    rows = _rows_of(responses, "D2-vc-current-rows") + _rows_of(responses, "D2-vc-post-rows")
    if not rows:
        return []
    item = "D2-vc-current-rows"
    checked_amount = 0.0
    abnormal_amount = 0.0
    abnormal_count = 0
    for row in rows:
        amount = parse_num(row.get("debitAmount")) + parse_num(row.get("creditAmount"))
        checked_amount += amount
        flag = row.get("isAbnormal")
        if isinstance(flag, str) and flag.strip():
            abnormal_count += 1
            abnormal_amount += amount
    checked_count = len(rows)
    head = "D2-7 抽凭检查"
    out: list[Record] = [
        (wp_value_key(wp_id, item, "_aggregate", "checkedAmount"), round(checked_amount, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "已检查金额合计 Σ(借+贷)", checked_amount)],
         f"{head} · {_field_label(item, 'checkedAmount')}", "两区 Σ(借方金额 + 贷方金额)"),
        (wp_value_key(wp_id, item, "_aggregate", "checkedCount"), float(checked_count),
         [_amount_atom("WP_ROW", "已检查笔数", checked_count)],
         f"{head} · {_field_label(item, 'checkedCount')}", "两区行数"),
        (wp_value_key(wp_id, item, "_aggregate", "abnormalCount"), float(abnormal_count),
         [_amount_atom("WP_ROW", "异常笔数", abnormal_count)],
         f"{head} · {_field_label(item, 'abnormalCount')}", "「是否异常」已填的行数"),
        (wp_value_key(wp_id, item, "_aggregate", "abnormalAmount"), round(abnormal_amount, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "异常金额合计", abnormal_amount)],
         f"{head} · {_field_label(item, 'abnormalAmount')}", "异常行 Σ(借方金额 + 贷方金额)"),
    ]
    if checked_count > 0:
        rate = (abnormal_count / checked_count) * 100.0  # 百分比值（前端同 ×100）
        out.append((wp_value_key(wp_id, item, "_aggregate", "abnormalRate"), round(rate, ROUND_RATE),
                    [_amount_atom("WP_ROW", "异常笔数", abnormal_count),
                     _amount_atom("WP_ROW", "已检查笔数", checked_count)],
                    f"{head} · {_field_label(item, 'abnormalRate')}", "异常笔数 ÷ 已检查笔数 × 100"))
    if coverage_denominator is not None and coverage_denominator > 0:
        coverage = (checked_amount / coverage_denominator) * 100.0  # 百分比值（前端同 ×100，不封顶）
        out.append((wp_value_key(wp_id, item, "_aggregate", "coverageRatio"), round(coverage, ROUND_RATE),
                    [_amount_atom("WP_ROW", "已检查金额合计", checked_amount),
                     _amount_atom("TB", "1122|本期借方发生额", coverage_denominator,
                                  "trial_balance:1122")],
                    f"{head} · {_field_label(item, 'coverageRatio')}",
                    "已检查金额 ÷ 试算表 1122 本期借方发生额 × 100"))
    return out


def _aggregate_d4_walkthrough(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D4-14 穿行测试：检查金额 / 覆盖率 / 异常率 / 抽样进度。

    权威实现 ``useD4WalkthroughTest``：``totalVoucherAmount`` = Σ``voucher.amount``；
    ``coverageRate`` = min(检查金额 / 营业收入审定合计 × 100, 100)，分母 = D4-2 Σ(``months``)+``auditAdjustment``
    + D4-3（``currentAudited`` 优先，否则 ``currentUnadjusted``+``currentAdjustment``）；分母 ≤ 0 → 0；
    ``anomalyRate`` = 异常笔数 / 总笔数 × 100（``isAnomalous`` 布尔真）；
    ``samplingProgress`` = min(笔数 / 目标样本量 × 100, 100)（目标 ≤ 0 → 0）。
    """
    rows = _rows_of(responses, "D4-14-transactions")
    if not rows:
        return []
    item = "D4-14-transactions"
    voucher_total = 0.0
    anomaly_count = 0
    for row in rows:
        voucher = row.get("voucher") if isinstance(row.get("voucher"), Mapping) else {}
        voucher_total += parse_num(voucher.get("amount"))
        if _as_bool(row.get("isAnomalous")):
            anomaly_count += 1
    revenue_total = _d4_revenue_audited(responses)
    checked_count = len(rows)
    head = "D4-14 穿行测试"
    out: list[Record] = [
        (wp_value_key(wp_id, item, "_aggregate", "totalVoucherAmount"), round(voucher_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "检查凭证金额合计", voucher_total)],
         f"{head} · {_field_label(item, 'totalVoucherAmount')}", "Σ 各事项凭证金额"),
    ]
    if revenue_total > 0:
        coverage = min((voucher_total / revenue_total) * 100.0, 100.0)
        out.append((wp_value_key(wp_id, item, "_aggregate", "coverageRate"), round(coverage, ROUND_RATE),
                    [_amount_atom("WP_ROW", "检查凭证金额合计", voucher_total),
                     _amount_atom("CROSS_SHEET", "营业收入审定合计", revenue_total,
                                  wp_value_key(wp_id, "D4-2-rows", "_aggregate", "periodUnadjusted"))],
                    f"{head} · {_field_label(item, 'coverageRate')}", "检查金额 ÷ 收入审定合计 × 100（最高 100）"))
    if checked_count > 0:
        anomaly_rate = (anomaly_count / checked_count) * 100.0
        out.append((wp_value_key(wp_id, item, "_aggregate", "anomalyRate"), round(anomaly_rate, ROUND_RATE),
                    [_amount_atom("WP_ROW", "异常笔数", anomaly_count),
                     _amount_atom("WP_ROW", "事项总笔数", checked_count)],
                    f"{head} · {_field_label(item, 'anomalyRate')}", "异常笔数 ÷ 总笔数 × 100"))
    target = parse_num(_scalar_mapping(responses, "D4-14-sampling").get("targetSampleSize"))
    if target > 0:
        progress = min((checked_count / target) * 100.0, 100.0)
        out.append((wp_value_key(wp_id, item, "_aggregate", "samplingProgress"), round(progress, ROUND_RATE),
                    [_amount_atom("WP_ROW", "已抽事项笔数", checked_count),
                     _atom("CROSS_SHEET", "目标样本量", target,
                           wp_value_key(wp_id, "D4-14-sampling"))],
                    f"{head} · {_field_label(item, 'samplingProgress')}", "笔数 ÷ 目标样本量 × 100（最高 100）"))
    return out


def _d4_revenue_audited(responses: Mapping[str, Mapping[str, Any]]) -> float:
    """D4-14 分母：营业收入审定合计（D4-2 Σmonths+auditAdjustment，D4-3 currentAudited 优先）。"""
    total = 0.0
    for row in _rows_of(responses, "D4-2-rows"):
        months = row.get("months")
        monthly = sum(parse_num(m) for m in months) if isinstance(months, list) else 0.0
        total += monthly + parse_num(row.get("auditAdjustment"))
    for row in _rows_of(responses, "D4-3-rows"):
        audited = row.get("currentAudited")
        total += (parse_num(audited) if audited is not None and audited != ""
                  else parse_num(row.get("currentUnadjusted")) + parse_num(row.get("currentAdjustment")))
    return total


def _aggregate_d4_adjustment_balance(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D4-4 调整分录借贷平衡：借方合计 / 贷方合计 / 差额 / 是否平衡。

    权威实现 ``useD4Adjustment``：``debitTotal`` = Σ``debitAmount``、``creditTotal`` = Σ``creditAmount``、
    ``balanceDiff`` = 借 − 贷、``isBalanced`` = |差额| < 0.005（严格小于，与 D7-3 的 ≤ 0.01 不同）。
    """
    rows = _rows_of(responses, "D4-4-rows")
    if not rows:
        return []
    item = "D4-4-rows"
    debit_total = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit_total = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = debit_total - credit_total
    balanced = 1.0 if abs(diff) < 0.005 else 0.0
    head = "D4-4 审计调整"
    return [
        (wp_value_key(wp_id, item, "_aggregate", "debitTotal"), round(debit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方合计", debit_total)],
         f"{head} · {_field_label(item, 'debitTotal')}", "Σ 借方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "creditTotal"), round(credit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "贷方合计", credit_total)],
         f"{head} · {_field_label(item, 'creditTotal')}", "Σ 贷方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "balanceDiff"), round(diff, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方合计", debit_total),
          _amount_atom("WP_ROW", "贷方合计", credit_total)],
         f"{head} · {_field_label(item, 'balanceDiff')}", "借方合计 − 贷方合计"),
        (wp_value_key(wp_id, item, "_aggregate", "isBalanced"), balanced,
         [_amount_atom("WP_ROW", "借贷差额", diff)],
         f"{head} · {_field_label(item, 'isBalanced')}(1=平衡)", "|差额| < 0.005"),
    ]


def _aggregate_d7_adjustment_balance(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D7-3 调整分录借贷平衡：借方合计 / 贷方合计 / 差额 / 是否平衡。

    权威实现 ``useD7Adjustment``：``debitTotal`` = Σ``debitAmount``、``creditTotal`` = Σ``creditAmount``、
    ``balanceDiff`` = 借 − 贷、``isBalanced`` = |差额| ≤ 0.01（1=平衡）。
    """
    rows = _rows_of(responses, "D7-3-rows")
    if not rows:
        return []
    item = "D7-3-rows"
    debit_total = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit_total = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = debit_total - credit_total
    balanced = 1.0 if abs(diff) <= 0.01 else 0.0
    head = "D7-3 审计调整"
    return [
        (wp_value_key(wp_id, item, "_aggregate", "debitTotal"), round(debit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方合计", debit_total)],
         f"{head} · {_field_label(item, 'debitTotal')}", "Σ 借方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "creditTotal"), round(credit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "贷方合计", credit_total)],
         f"{head} · {_field_label(item, 'creditTotal')}", "Σ 贷方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "balanceDiff"), round(diff, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方合计", debit_total),
          _amount_atom("WP_ROW", "贷方合计", credit_total)],
         f"{head} · {_field_label(item, 'balanceDiff')}", "借方合计 − 贷方合计"),
        (wp_value_key(wp_id, item, "_aggregate", "isBalanced"), balanced,
         [_amount_atom("WP_ROW", "借贷差额", diff)],
         f"{head} · {_field_label(item, 'isBalanced')}(1=平衡)", "|差额| ≤ 0.01"),
    ]


def _aggregate_d7_voucher_summary(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D7-7 凭证检查（本期增减变动 + 期后结转）：已检查 / 异常笔数 / 异常率。

    权威实现 ``useD7VoucherCheck``：``checkedCount`` = 两区行数、``abnormalCount`` = 两区
    ``isAbnormal`` 为 true 的行数、``abnormalRate`` = 异常 ÷ 已检查（前端 ×100 显示；这里同 ×100
    保持与 D2-7 / D4 一致口径）。无行 ⇒ 不记。
    """
    rows = _rows_of(responses, "D7-7-period-rows") + _rows_of(responses, "D7-7-post-rows")
    if not rows:
        return []
    item = "D7-7-period-rows"
    abnormal_count = sum(1 for r in rows if _as_bool(r.get("isAbnormal")))
    checked_count = len(rows)
    head = "D7-7 凭证检查"
    out: list[Record] = [
        (wp_value_key(wp_id, item, "_aggregate", "checkedCount"), float(checked_count),
         [_amount_atom("WP_ROW", "已检查笔数", checked_count)],
         f"{head} · {_field_label(item, 'checkedCount')}", "两区行数"),
        (wp_value_key(wp_id, item, "_aggregate", "abnormalCount"), float(abnormal_count),
         [_amount_atom("WP_ROW", "异常笔数", abnormal_count)],
         f"{head} · {_field_label(item, 'abnormalCount')}", "「是否异常」为是的行数"),
    ]
    if checked_count > 0:
        rate = (abnormal_count / checked_count) * 100.0
        out.append((wp_value_key(wp_id, item, "_aggregate", "abnormalRate"), round(rate, ROUND_RATE),
                    [_amount_atom("WP_ROW", "异常笔数", abnormal_count),
                     _amount_atom("WP_ROW", "已检查笔数", checked_count)],
                    f"{head} · {_field_label(item, 'abnormalRate')}", "异常笔数 ÷ 已检查笔数 × 100"))
    return out

def _d4_cutoff_date(responses: Mapping[str, Mapping[str, Any]], item: str) -> str | None:
    """D4-17 / D4-18 的截止日：宿主本地 ref（默认 ``2025-12-31``）**不入库** ⇒ 这里只认显式落库值。

    现读结论（2026-12-12）：``D4TabCutoffForward`` L68 ``const cutoffDate = ref('2025-12-31')``，
    ``persistAll`` 只写 ``D4-17-rows`` / ``-note`` / ``-conclusion`` 三个键，截止日不在其中。
    若某条目落了 ``cutoffDate`` 键（后端侧扩展或未来前端补写）则按它算，否则整表不记跨期天数
    ——不按前端默认值猜（那会把「审计师没设截止日」当成「截止日就是 12-31」）。
    """
    text = _scalar_of(responses.get(item.replace("-rows", "-cutoff-date")))
    return text.strip() if isinstance(text, str) and text.strip() else None
# ── D1 检查表扩展聚合（2026-12-12：D1-5 / D1-7 / D1-12，spec 公式管理 E1/D1 缺口收口） ──


def _aggregate_d1_entry_balance(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D1-5 调整分录汇总：借方合计 / 贷方合计 / 差额 / 是否平衡 / AJE·RJE 归集。

    权威实现 ``useD1Adjustment``：``debitTotal`` = Σ``debitAmount``、``creditTotal`` = Σ``creditAmount``、
    ``balanceDiff`` = 借 − 贷、``isBalanced`` = |差额| < 0.005（🔴 BALANCE_TOLERANCE，严格小于，
    与 D7-3 的 ≤0.01 不同）；``ajeTotal`` / ``rjeTotal`` 按 ``mapCategory`` 归一后分别
    Σ max(借, 贷)（AJE/账项调整 → 账项调整；RJE/报表调整 → 报表调整；其余原样）。
    """
    item = "D1-entry-rows"
    rows = _d1_entry_rows(_rows_of(responses, item))
    if not rows:
        return []
    out: list[Record] = []
    for row in rows:  # 逐行借 / 贷：只记行 id 稳定的新格式行（旧行迁移时前端每次重新生成 id）
        if row.get("_stable") and row["rowId"]:
            debit, credit = row["debitAmount"], row["creditAmount"]
            out.extend(_emit(wp_id, item, "D1-5 调整分录", _row_label(row, "accountName", row["rowId"]),
                             row["rowId"], [
                                 ("debitAmount", round(debit, ROUND_AMOUNT),
                                  [_amount_atom("WP_ROW", "借方金额", debit)]),
                                 ("creditAmount", round(credit, ROUND_AMOUNT),
                                  [_amount_atom("WP_ROW", "贷方金额", credit)]),
                             ]))
    map_category = _d1_map_category

    debit_total = sum(parse_num(r.get("debitAmount")) for r in rows)
    credit_total = sum(parse_num(r.get("creditAmount")) for r in rows)
    diff = debit_total - credit_total
    balanced = 1.0 if abs(diff) < 0.005 else 0.0
    aje_total = sum(max(parse_num(r.get("debitAmount")), parse_num(r.get("creditAmount")))
                    for r in rows if map_category(r.get("category")) == "账项调整")
    rje_total = sum(max(parse_num(r.get("debitAmount")), parse_num(r.get("creditAmount")))
                    for r in rows if map_category(r.get("category")) == "报表调整")
    return out + [
        (wp_value_key(wp_id, item, "_aggregate", "debitTotal"), round(debit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方金额合计", debit_total)],
         f"D1-5 调整分录 · {_field_label(item, 'debitTotal')}", "Σ 借方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "creditTotal"), round(credit_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "贷方金额合计", credit_total)],
         f"D1-5 调整分录 · {_field_label(item, 'creditTotal')}", "Σ 贷方金额"),
        (wp_value_key(wp_id, item, "_aggregate", "balanceDiff"), round(diff, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "借方合计", debit_total),
          _amount_atom("WP_ROW", "贷方合计", credit_total)],
         f"D1-5 调整分录 · {_field_label(item, 'balanceDiff')}", "借方合计 − 贷方合计"),
        (wp_value_key(wp_id, item, "_aggregate", "isBalanced"), balanced,
         [_amount_atom("WP_ROW", "借贷差额", diff)],
         f"D1-5 调整分录 · {_field_label(item, 'isBalanced')}(1=平衡)", "|差额| < 0.005"),
        (wp_value_key(wp_id, item, "_aggregate", "ajeTotal"), round(aje_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "账项调整行 Σ借贷较大者", aje_total)],
         f"D1-5 调整分录 · {_field_label(item, 'ajeTotal')}", "账项调整类 Σ 借方与贷方中较大者"),
        (wp_value_key(wp_id, item, "_aggregate", "rjeTotal"), round(rje_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "报表调整行 Σ借贷较大者", rje_total)],
         f"D1-5 调整分录 · {_field_label(item, 'rjeTotal')}", "报表调整类 Σ 借方与贷方中较大者"),
    ]


def _d1_map_category(raw: Any) -> str:
    """``useD1Adjustment.mapCategory``：AJE / 账项调整 → 账项调整；RJE / 报表调整 → 报表调整；空 → 账项调整。"""
    s = raw if isinstance(raw, str) else ("" if raw is None else str(raw))
    if s in ("AJE", "账项调整"):
        return "账项调整"
    if s in ("RJE", "报表调整"):
        return "报表调整"
    return s or "账项调整"


def _d1_entry_rows(raw_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``useD1Adjustment.safeParseRows`` → ``migrateLegacyRow`` 逐行移植（旧格式拆成借 / 贷行）。

    新格式（有 debitAmount / creditAmount / accountName 任一）原样一行，``_stable`` = 行 id 可作来源键；
    旧格式（只有 amount + debitAccount / creditAccount）按前端规则拆行，前端给拆出的行随机 id ⇒ 不稳定。
    """
    out: list[dict[str, Any]] = []
    for raw in raw_rows:
        if raw.get("debitAmount") is not None or raw.get("creditAmount") is not None or raw.get("accountName"):
            out.append({"rowId": str(raw.get("rowId") or ""), "_stable": bool(raw.get("rowId")),
                        "category": _d1_map_category(raw.get("category") or raw.get("type") or "账项调整"),
                        "accountName": str(raw.get("accountName") or ""),
                        "debitAmount": parse_num(raw.get("debitAmount")),
                        "creditAmount": parse_num(raw.get("creditAmount"))})
            continue
        amount = parse_num(raw.get("amount"))
        category = _d1_map_category(raw.get("type") or raw.get("entryType") or "AJE")
        debit = raw.get("debitAccount") or raw.get("debit") or ""
        credit = raw.get("creditAccount") or raw.get("credit") or ""
        split: list[dict[str, Any]] = []
        if debit and amount:
            split.append({"accountName": str(debit), "debitAmount": amount, "creditAmount": 0.0})
        if credit and amount:
            split.append({"accountName": str(credit), "debitAmount": 0.0, "creditAmount": amount})
        if not split:
            split.append({"accountName": str(debit or credit), "debitAmount": amount if debit else 0.0,
                          "creditAmount": amount if (credit and not debit) else 0.0})
        out.extend({"rowId": "", "_stable": False, "category": category, **r} for r in split)
    return out


def _memo_rows_of(responses: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """D1-7 备查簿两桶合并行（``D1-memo-rows`` = ``{bankRows: [...], commercialRows: [...]}``）。"""
    payload = _scalar_mapping(responses, "D1-memo-rows")
    out: list[dict[str, Any]] = []
    for key in ("bankRows", "commercialRows"):
        raw = payload.get(key)
        if isinstance(raw, list):
            out.extend(r for r in raw if isinstance(r, Mapping))
    return out


def _aggregate_d1_memo(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D1-7 备查簿核对：逐行 Q~W 派生列（行 compute 见主模块 :func:`_compute_d1_memo_row`）。

    截止日期读 ``D1-memo-cutoff-date``（前端持久化键，可为空串——空串时前端按 YEAR(空白)=1900 /
    memoDateKey(空白)=0 计算，本层同口径，不属「猜默认值」）。
    """
    rows = _memo_rows_of(responses)
    if not rows:
        return []
    cutoff_raw = _scalar_of(responses.get("D1-memo-cutoff-date"))
    cutoff = cutoff_raw if isinstance(cutoff_raw, str) else ""
    from app.services.formula_hub.checklist_value_sources import _compute_d1_memo_row

    out: list[Record] = []
    for row in rows:
        row_id = _row_id(row)
        if not row_id or _is_summary_row(row):
            continue
        out.extend(_emit(wp_id, "D1-memo-rows", "D1-7 备查簿核对",
                         _row_label(row, "noteNumber", row_id), row_id,
                         _compute_d1_memo_row(row, cutoff=cutoff)))
    return out


def _aggregate_d1_pledge(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """D1-12 质押检查聚合：票据金额合计 / 质押金额合计 / 质押比例（分母 = D1-1 净值期末审定合计）。

    权威实现 ``useD1PledgeCheck``：``sumNoteAmount`` / ``sumPledgeAmount`` 为行 Σ；
    ``pledgeRatio`` = ``d1InspectionFormulas.computePledgeRatio(质押合计, adjBookValue)``——
    分母现算 ``readD1AdjudicationTotals().netTotal.currentAudited``（净值 = 原值审定 − 坏账审定，
    后端逐函数移植于 ``d1_disclosure_extract.adjudication_totals``），``hasData`` 为假或分母为 0
    ⇒ 前端显示 N/A ⇒ 比例不记（宁缺勿造）；预警口径 > 0.5 同记一条布尔。
    """
    rows = _rows_of(responses, "D1-pledge-rows")
    if not rows:
        return []
    item = "D1-pledge-rows"
    note_total = sum(parse_num(r.get("noteAmount")) for r in rows)
    pledge_total = sum(parse_num(r.get("pledgeAmount")) for r in rows)
    out: list[Record] = [
        (wp_value_key(wp_id, item, "_aggregate", "noteAmountTotal"), round(note_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "票据金额合计", note_total)],
         f"D1-12 质押检查 · {_field_label(item, 'noteAmountTotal')}", "Σ 票据金额"),
        (wp_value_key(wp_id, item, "_aggregate", "pledgeAmountTotal"), round(pledge_total, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "质押金额合计", pledge_total)],
         f"D1-12 质押检查 · {_field_label(item, 'pledgeAmountTotal')}", "Σ 质押金额"),
    ]
    from app.services.formula_hub import d1_disclosure_extract as disc

    totals = disc.adjudication_totals(responses)
    net_audited = (totals["grossTotal"]["currentAudited"] - totals["provisionTotal"]["currentAudited"]
                   if totals["loaded"] else None)  # 已确认无业务同 adjBookValue 按实算（D-2）
    if net_audited is None or net_audited == 0:
        return out  # 前端 adjBookValue = null / 0 → N/A ⇒ 比例与预警不记
    ratio = pledge_total / net_audited
    from app.services.formula_hub.d1_value_sources import adj_value_key

    # 分母逐个票据种类展开：原值审定（+）与坏账审定（−）都指向 d1_value_sources 记录的审定格 ⇒ 可下钻到 D1-1
    inputs = [_amount_atom("WP_ROW", "质押金额合计", pledge_total)]
    for c in totals["categories"]:
        slug, label = c["slug"], c.get("label") or c["slug"]
        inputs.append(_amount_atom("CROSS_SHEET", f"D1-1 原值·{label} 期末审定（+）",
                                   totals["gross"][slug]["currentAudited"],
                                   adj_value_key(wp_id, "gross", slug, "current", "aud")))
        inputs.append(_amount_atom("CROSS_SHEET", f"D1-1 坏账准备·{label} 期末审定（−）",
                                   totals["provision"][slug]["currentAudited"],
                                   adj_value_key(wp_id, "bd", slug, "current", "aud")))
    out.append((wp_value_key(wp_id, item, "_aggregate", "pledgeRatio"), round(ratio, ROUND_RATE), inputs,
                f"D1-12 质押检查 · {_field_label(item, 'pledgeRatio')}",
                "质押金额合计 ÷ D1-1 净值期末审定合计（原值审定 − 坏账审定）"))
    warning = 1.0 if ratio > 0.5 else 0.0
    out.append((wp_value_key(wp_id, item, "_aggregate", "isPledgeWarning"), warning,
                [_amount_atom("WP_ROW", "质押比例", ratio)],
                f"D1-12 质押检查 · {_field_label(item, 'isPledgeWarning')}(1=超50%)", "质押比例 > 0.5"))
    return out
