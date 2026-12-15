"""D1 应收票据：审定表 → 披露表主表、D1 各底稿 → 披露表子表的后端取数（spec formula-hub-data-chain-closure R5/R6）。

两部分：

1. :func:`adjudication_totals` —— 前端 ``readD1AdjudicationTotals`` 的逐函数移植（审定表三区块唯一取数入口：
   原值 ← D1-2、坏账 ← D1-4 明细行按票据种类求和，逐格四态合并人工覆盖值，净值 = 原值 − 坏账）。附注主表推送
   ``D1.note.main`` 与披露表主表都读它，审定表上录的调整因此一并进附注。前后端对拍夹具
   ``backend/tests/fixtures/d1_adjudication_sync_parity.json``。
2. :func:`disclosure_value` —— 披露表子表从 D1 其他底稿取数（权威模板披露页这些子表没有跨表公式，平台原先全靠
   手工录入）。产出与 ``useD1Disclosure`` 持久化行同形（键 ``D1-disc-{soe|listed}-*``），由公式推送以「可编辑」
   策略写入：用户改过的表不覆盖（manual），首次已有不同手工数据的待确认（pending_confirm）。来源底稿没有数据时
   返回 ``None`` + 原因，不写零（宁缺勿造）。披露表 → 附注仍走离屏刷新（``buildD1SyncPayload``）。

各子表口径见 :data:`TABLES` 的说明；前端消费契约由 ``d1DisclosureExtractContract.spec.ts`` 用本模块产出的夹具
跑真 ``useD1Disclosure`` + ``buildD1SyncPayload`` 钉住。
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping
from typing import Any, NotRequired, TypedDict

from app.services.formula_hub import linkage_d1 as m
from app.services.formula_hub.d1_zero_confirmation import d1_zero_confirmed
from app.services.formula_push.js_compat import js_json_number, js_number_to_string, parse_num

PLEDGE_KEY = "D1-pledge-rows"
DISCOUNT_KEY = "D1-endorse-discount-rows"
ENDORSE_KEY = "D1-endorse-transfer-rows"
MEMO_KEY = "D1-memo-rows"
ECL_INDIVIDUAL_KEY = "D1-ecl-individual-rows"
BD_INDIVIDUAL_KEY = "D1-bd-individual-rows"
BD_PORTFOLIO_KEY = "D1-bd-portfolio-rows"
REVERSAL_KEY = "D1-writeoff-reversal-rows"
WRITEOFF_KEY = "D1-writeoff-writeoff-rows"
VARIANTS = ("soe", "listed")
_AMOUNT_KEYS = ("priorUnadjusted", "priorAje", "priorRje", "priorAudited",
                "currentUnadjusted", "currentAje", "currentRje", "currentAudited")


def disc_key(variant: str, name: str) -> str:
    return f"D1-disc-{variant}-{name}"


# ── 审定表三区块（readD1AdjudicationTotals） ─────────────────────────────────


def _display(responses: m.Responses, row_id: str, field: str, derived: float, rows: list[dict[str, Any]],
             follow: bool = False) -> float:
    """``resolveD1AdjCell(...).display``：S2 / S4 显示存储值（人工覆盖），否则显示派生值。

    ``follow``（D-3：该种类有明细、该格是未审数）⇒ 恒显示派生值，人工值不再覆盖。
    """
    if follow:
        return m._n(derived)
    row = next((r for r in rows if r["rowId"] == row_id), None) or {"rowId": row_id, "label": "", "source": "legacy"}
    stored = m.read_field_with_fallback(row, responses, field)
    snap = m._num_or_none((row.get("derivedSnapshot") or {}).get(field))
    if snap is None:
        return stored if abs(stored) > m.TOLERANCE else derived
    state = m.cell_state(stored, snap, derived)
    return m._n(stored if state in ("S2", "S4") else derived)


def _with_audited(a: dict[str, float]) -> dict[str, float]:
    return m._with_audited(a)


def _merged(responses, section: str, slug: str, derived: Mapping[str, float], rows, slugs=None) -> dict[str, float]:
    row_id = f"{section}-{slug}"
    slugs = m.detail_slugs(responses) if slugs is None else slugs
    picked = {camel: _display(responses, row_id, field, m._n(derived[camel]), rows,
                              m.follows_detail(section, slug, field, slugs))
              for field, camel in m.VALUE_FIELD_MAP}
    return _with_audited(picked)


def _row_amounts(responses, section: str, slug: str, rows) -> dict[str, float]:
    """``readD1AdjRowAmounts``：行对象优先，缺则回落 per-cell 锚点。"""
    row_id = f"{section}-{slug}"
    row = next((r for r in rows if r["rowId"] == row_id), None) or {"rowId": row_id, "label": "", "source": "legacy"}
    return _with_audited({camel: m.read_field_with_fallback(row, responses, field) for field, camel in m.VALUE_FIELD_MAP})


def _sum(items: list[dict[str, float]]) -> dict[str, float]:
    out = {k: 0.0 for k in _AMOUNT_KEYS}
    for item in items:
        for k in _AMOUNT_KEYS:
            out[k] = out[k] + m._n(item[k])
    return out


def adjudication_totals(responses: m.Responses) -> dict[str, Any]:
    """``readD1AdjudicationTotals``（不含逐格四态明细，调用方只需金额）。"""
    categories = m.read_categories(responses)
    cat_amounts = m.read_category_amounts(responses)
    bd_amounts = m.read_bad_debt_by_note_type(responses)
    rows = m.read_adj_rows(responses)
    slugs = m.detail_slugs(responses)
    gross: dict[str, dict[str, float]] = {}
    provision: dict[str, dict[str, float]] = {}
    for c in categories:
        slug = c["slug"]
        gross[slug] = (_merged(responses, "gross", slug, cat_amounts[slug], rows, slugs) if slug in cat_amounts
                       else _row_amounts(responses, "gross", slug, rows))
        provision[slug] = (_merged(responses, "bd", slug, bd_amounts[slug], rows, slugs) if slug in bd_amounts
                           else _row_amounts(responses, "bd", slug, rows))
    gross_total = _sum([gross[c["slug"]] for c in categories])
    provision_total = _sum([provision[c["slug"]] for c in categories])
    has_data = any(abs(v) > 0.005 for v in (
        gross_total["priorUnadjusted"], gross_total["currentUnadjusted"], provision_total["priorUnadjusted"],
        provision_total["currentUnadjusted"], gross_total["priorAudited"], gross_total["currentAudited"]))
    # D-2：已勾选「本期确认无业务」⇒ 全零是已确认值，页面不再显示「审定表数据未加载」、按 0 参与核对（``loaded``）；
    # ``hasData`` 仍只看金额（矛盾判定「勾了却有金额」要用它）
    zero_confirmed = d1_zero_confirmed(responses)
    return {"categories": categories, "gross": gross, "provision": provision, "grossTotal": gross_total,
            "provisionTotal": provision_total, "hasData": has_data, "zeroConfirmed": zero_confirmed,
            "loaded": has_data or zero_confirmed}


def summary_rows(responses: m.Responses, variant: str) -> list[dict[str, Any]] | None:
    """披露表主表行（``categorySummaryRows``）：审定表有数（或已确认无业务，按 0）取审定表；否则取手工 / 导入的主表；
    都没有返回 None。"""
    t = adjudication_totals(responses)
    if not t["loaded"]:
        imported = m._json_array(responses, disc_key(variant, "top-summary-rows"))
        if not imported:
            return None
        return [{
            "slug": str(r.get("rowId") or f"cat-import-{i}"), "category": str(r.get("category") or ""),
            **{k: m._n(r.get(k)) for k in ("endBalance", "endProvision", "endBookValue",
                                           "priorBalance", "priorProvision", "priorBookValue")},
        } for i, r in enumerate(imported) if isinstance(r, dict)]
    out = []
    for c in t["categories"]:
        g, p = t["gross"][c["slug"]], t["provision"][c["slug"]]
        out.append({
            "slug": c["slug"], "category": c["label"],
            "endBalance": g["currentAudited"], "endProvision": p["currentAudited"],
            "endBookValue": g["currentAudited"] - p["currentAudited"],
            "priorBalance": g["priorAudited"], "priorProvision": p["priorAudited"],
            "priorBookValue": g["priorAudited"] - p["priorAudited"],
        })
    return out


# ── 披露表子表 ────────────────────────────────────────────────────────────────


def _rows(responses: m.Responses, key: str) -> list[dict[str, Any]]:
    return [r for r in m._json_array(responses, key) if isinstance(r, dict)]


def _kind(note_type: Any) -> str:
    # 按票据种类的核心词认（「银行承兑」/「商业承兑」）；只认「银行」会把「银行信用证」等归进银行承兑
    text = re.sub(r"[\s\u3000]+", "", m._js_str(note_type))
    return "bank" if "银行承兑" in text else "commercial" if "商业承兑" in text else "other"


def _by_note_type(items: list[tuple[Any, dict[str, float]]], fixed: tuple[str, ...], prefix: str,
                  fields: tuple[str, ...]) -> list[dict[str, Any]]:
    """按票据类型汇总：银行承兑 / 商业承兑归固定行，其余按原票据类型名各成一行（动态行）。"""
    labels = {"bank": "银行承兑票据", "commercial": "商业承兑票据"}
    groups: dict[str, dict[str, Any]] = {}
    for kind in fixed:
        groups[kind] = {"rowId": f"{prefix}-fixed-{kind}", "rowType": "fixed", "category": labels[kind],
                        "isFixed": True, **{f: 0.0 for f in fields}}
    for note_type, amounts in items:
        kind = _kind(note_type)
        key = kind if kind in fixed else f"other:{m._js_str(note_type).strip() or labels.get(kind, '其他')}"
        if key not in groups:
            name = labels.get(kind) if kind != "other" else (m._js_str(note_type).strip() or "其他")
            groups[key] = {"rowId": f"{prefix}-auto-{len(groups)}", "rowType": "dynamic", "category": name,
                           "isFixed": False, **{f: 0.0 for f in fields}}
        for f, v in amounts.items():
            groups[key][f] = groups[key][f] + v
    return list(groups.values())


def build_pledged(responses, variant):
    src = _rows(responses, PLEDGE_KEY)
    if not src:
        return None, "D1-12 质押检查表没有质押票据行"
    items = [(r.get("noteType"), {"pledgedAmount": m._n(r.get("pledgeAmount"))}) for r in src]
    return _by_note_type(items, ("bank", "commercial"), "pledged", ("pledgedAmount",)), None


def build_endorsed(responses, variant):
    src = _rows(responses, DISCOUNT_KEY) + _rows(responses, ENDORSE_KEY)
    if not src:
        return None, "D1-8 贴现、背书未到期明细表没有行"
    items = []
    for r in src:
        amount = m._n(r.get("billAmount"))
        derecognized = m._js_str(r.get("isDerecognized")).strip() == "是"
        items.append((r.get("noteType"), {"derecognizedAmount": amount if derecognized else 0.0,
                                          "notDerecognizedAmount": 0.0 if derecognized else amount}))
    return _by_note_type(items, ("bank", "commercial"), "endorsed",
                         ("derecognizedAmount", "notDerecognizedAmount")), None


def build_transfer(responses, variant):
    raw = (responses.get(MEMO_KEY) or {}).get("remark")
    try:
        memo = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        memo = None
    src = [r for side in ("bankRows", "commercialRows") for r in ((memo or {}).get(side) or []) if isinstance(r, dict)] \
        if isinstance(memo, dict) else []
    if not src:
        return None, "D1-7 备查簿没有票据行"
    items = [(r.get("noteType") or ("银行承兑" if r.get("category") == "bank" else "商业承兑"),
              {"transferAmount": m._n(r.get("overdueTransferAmount"))})
             for r in src if m._js_str(r.get("isOverdue")).strip() == "是"]
    rows = _by_note_type(items, ("commercial",), "transfer", ("transferAmount",))
    return [r for r in rows if r["isFixed"] or abs(r["transferAmount"]) > 0.005], None


def build_individual_end(responses, variant):
    src = [r for r in _rows(responses, ECL_INDIVIDUAL_KEY)
           if m._js_str(r.get("debtor")).strip() or abs(m._n(r.get("balance"))) > 0.005]
    if not src:
        return None, "D1-15 坏账准备测试表没有单项计提行"
    out = []
    for i, r in enumerate(src):
        balance, provision = m._n(r.get("balance")), m._n(r.get("actualProvision"))
        out.append({"rowId": f"ind-auto-{m._js_str(r.get('id')) or i}", "rowType": "dynamic",
                    "name": m._js_str(r.get("debtor")).strip(), "isFixed": False, "balance": balance,
                    "provision": provision, "lossRate": provision / balance if balance else 0.0,
                    "basis": m._js_str(r.get("basis"))})
    return out, None


def build_reversal(responses, variant):
    src = [r for r in _rows(responses, REVERSAL_KEY)
           if m._js_str(r.get("unitName")).strip() or abs(m._n(r.get("reversalAmount"))) > 0.005]
    if not src:
        return None, "D1-16 转回核销检查表没有转回或收回行"
    out = []
    for i, r in enumerate(src):
        reason, method = m._js_str(r.get("reason")).strip(), m._js_str(r.get("recoveryMethod")).strip()
        out.append({
            "rowId": f"rv-auto-{m._js_str(r.get('id')) or i}", "rowType": "dynamic", "isFixed": False,
            "companyName": m._js_str(r.get("unitName")).strip(),
            # 国企只有「转回或收回原因、方式」一列：原因与方式合写
            "reversalReason": "、".join(x for x in (reason, method) if x) if variant == "soe" else reason,
            "originalMethod": method, "reversalBasis": m._js_str(r.get("originalBasis")).strip(),
            "amount": m._n(r.get("reversalAmount")), "cumulativeProvision": m._n(r.get("priorProvisionAmount")),
        })
    return out, None


def build_writeoff_rows(responses, variant):
    src = [r for r in _rows(responses, WRITEOFF_KEY)
           if m._js_str(r.get("unitName")).strip() or abs(m._n(r.get("writeoffAmount"))) > 0.005]
    if not src:
        return None, "D1-16 转回核销检查表没有核销行"
    return [{
        "rowId": f"wo-auto-{m._js_str(r.get('id')) or i}", "rowType": "dynamic", "isFixed": False,
        "companyName": m._js_str(r.get("unitName")).strip(), "noteType": m._js_str(r.get("noteNature")).strip(),
        "amount": m._n(r.get("writeoffAmount")), "reason": m._js_str(r.get("writeoffReason")).strip(),
        "procedure": m._js_str(r.get("writeoffProcedure")).strip(),
        "relatedPartyFlag": m._js_str(r.get("isRelatedPartyGenerated")).strip(),
    } for i, r in enumerate(src)], None


def _bad_debt_rows(responses) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return _rows(responses, BD_INDIVIDUAL_KEY), _rows(responses, BD_PORTFOLIO_KEY)


def build_writeoff_amount(responses, variant):
    individual, portfolio = _bad_debt_rows(responses)
    if individual or portfolio:  # 与变动表「本期核销」同源
        return sum(m._n(r.get("currentWriteOff")) for r in individual + portfolio), None
    rows = _rows(responses, WRITEOFF_KEY)
    if rows:
        return sum(m._n(r.get("writeoffAmount")) for r in rows), None
    return None, "D1-4 坏账准备明细表与 D1-16 核销区都没有数据"


def _movement(rows: list[dict[str, Any]], row_id: str, label: str) -> dict[str, Any]:
    """D1-4 行 → 披露变动表行。

    * 期初 = D1-4 期初审定（未审 + 期初调整）；期末 = D1-4 期末审定（``recalcRow``：期末未审 = 期初**未审** + 计提 −
      收回 − 转回 − 核销 + 其他，再加本期 AJE / RJE）；
    * 本期计提含本期 AJE / RJE；收回并入「收回或转回」；
    * 「其他」按披露口径（减项）轧差 = 期初 + 计提 − 收回或转回 − 核销 − 期末：含 D1-4「其他」（增项，取相反数）
      与「期初调整不滚入期末」的差额，保证期末数与 D1-4、审定表一致。
    """
    s = lambda k: sum(m._n(r.get(k)) for r in rows)  # noqa: E731
    prior = s("priorUnadjusted") + s("priorAje") + s("priorRje")
    provision = s("currentProvision") + s("currentAje") + s("currentRje")
    reversal = s("currentReversal") + s("currentRecovery")
    write_off = s("currentWriteOff")
    end = (s("priorUnadjusted") + s("currentProvision") - s("currentRecovery") - s("currentReversal")
           - s("currentWriteOff") + s("currentOther") + s("currentAje") + s("currentRje"))
    return {"rowId": row_id, "rowType": "fixed", "label": label, "isFixed": True, "priorBalance": prior,
            "provision": provision, "reversal": reversal, "writeOff": write_off, "transfer": 0.0,
            "other": prior + provision - reversal - write_off - end, "endBalance": end}


def build_movement(responses, variant):
    individual, portfolio = _bad_debt_rows(responses)
    if not individual and not portfolio:
        return None, "D1-4 坏账准备明细表没有行"
    if variant == "listed":
        return [_movement(individual + portfolio, "mv-total", "合计")], None
    return [_movement(individual, "mv-individual", "按单项计提"), _movement(portfolio, "mv-portfolio", "按组合计提"),
            _movement(individual + portfolio, "mv-total", "合计")], None


def bad_debt_totals(responses: m.Responses) -> dict[str, float] | None:
    """D1-4 坏账准备合计（``readD1BadDebtTotal``：按单项 + 按组合全部行）的期初 / 期末审定；没有行返回 None。"""
    individual, portfolio = _bad_debt_rows(responses)
    if not individual and not portfolio:
        return None
    mv = _movement(individual + portfolio, "", "")
    return {"priorAudited": mv["priorBalance"], "currentAudited": mv["endBalance"]}


class CheckResult(TypedDict):
    """一项勾稽的结构化结果（spec d1-formula-center-value-and-binding-closure R6.1）：进运行记录 ``detail.checks``。"""

    check_id: str
    ok: bool
    #: 两侧之差，按分取整（JSONB 不落浮点尾数）；是否一致按未取整的差额判。判定型勾稽（没有数值差额）为 None
    diff: float | None
    message: str
    #: 对不上时是否产生运行告警；缺省 = True（spec formula-center-generalization-and-coverage C5：新增勾稽一律 False）
    warn: NotRequired[bool]


#: 勾稽标识（公式中心 ``CHECK_BINDINGS`` 按它对应元数据条目）
CHECK_PROVISION_GAP = "d1.provision_gap"
CHECK_PRIOR_ADJUSTMENT = "d1.prior_adjustment_not_rolled"
CHECK_WRITEOFF = "d1.writeoff_d14_vs_d16"
_TOL = 0.005


def _check(check_id: str, diff: float, message: str) -> CheckResult:
    return {"check_id": check_id, "ok": abs(diff) <= _TOL, "diff": round(diff, 2), "message": message}


def _provision_gap_check(responses: m.Responses) -> CheckResult | None:
    """审定表坏账区（D1-4 明细行按票据种类求和）vs D1-4 坏账准备合计；没有 D1-4 返回 None（无从比较）。

    差额 = 审定表坏账准备合计 − D1-4 坏账准备合计（``provisionTotal`` vs :func:`bad_debt_totals`），先比期末审定、
    期末一致再比期初审定，取第一个对不上的一侧；两侧都一致时取期末一侧的差额。
    """
    d14 = bad_debt_totals(responses)
    if d14 is None:
        return None
    adj = adjudication_totals(responses)["provisionTotal"]
    for col, label in (("currentAudited", "期末"), ("priorAudited", "期初")):
        if abs(adj[col] - d14[col]) > _TOL:
            unknown = m.derive_note_type_rows(responses)["unclassified"]
            why = (f"D1-4 有 {unknown['count']} 行明细没有票据种类（{'、'.join(unknown['labels'])}），未计入按票据种类小计"
                   if unknown["count"] else "审定表坏账准备被人工改过")
            return _check(CHECK_PROVISION_GAP, adj[col] - d14[col],
                          f"审定表坏账准备{label} {adj[col]:,.2f} 与 D1-4 坏账准备合计 {d14[col]:,.2f} 不一致（{why}）")
    return _check(CHECK_PROVISION_GAP, adj["currentAudited"] - d14["currentAudited"],
                  "审定表坏账准备期末、期初与 D1-4 坏账准备合计一致")


def provision_gap(responses: m.Responses) -> str | None:
    """审定表坏账区（D1-4 明细行按票据种类求和）与 D1-4 合计对不上时的说明；对得上或没有 D1-4 返回 None。"""
    c = _provision_gap_check(responses)
    return c["message"] if c is not None and not c["ok"] else None


def disclosure_checks(responses: m.Responses) -> list[CheckResult]:
    """披露子表取数时的勾稽（结构化）；两侧缺一无从比较的项不产出。:func:`disclosure_warnings` 由它派生。"""
    out = [c] if (c := _provision_gap_check(responses)) is not None else []
    individual, portfolio = _bad_debt_rows(responses)
    rows = individual + portfolio
    if rows:
        prior_adj = sum(m._n(r.get("priorAje")) + m._n(r.get("priorRje")) for r in rows)
        # 不一致时的文字进运行告警，是对外契约，逐字不改；一致时只进运行记录，用平实口吻
        rolled = abs(prior_adj) <= _TOL
        out.append(_check(CHECK_PRIOR_ADJUSTMENT, prior_adj,
                          f"D1-4 期初调整合计 {prior_adj:,.2f}，没有需要并入「其他」的期初调整" if rolled else
                          f"D1-4 期初调整合计 {prior_adj:,.2f} 不滚入期末，坏账准备变动表把它并入「其他」，请核对"))
    d16 = _rows(responses, WRITEOFF_KEY)
    if rows and d16:
        d14_wo, d16_wo = (sum(m._n(r.get("currentWriteOff")) for r in rows),
                          sum(m._n(r.get("writeoffAmount")) for r in d16))
        # 对不上的文字同上是告警契约，逐字不改；对得上时原先也写「不一致」（任务 4 隔离样本实测），改平实口吻
        consistent = abs(d16_wo - d14_wo) <= _TOL
        out.append(_check(CHECK_WRITEOFF, d16_wo - d14_wo,  # 与元数据 d1-16.writeoff-diff「本表 − D1-4」同向
                          f"D1-4 本期核销 {d14_wo:,.2f} 与 D1-16 核销区合计 {d16_wo:,.2f} 一致" if consistent else
                          f"D1-4 本期核销 {d14_wo:,.2f} 与 D1-16 核销区合计 {d16_wo:,.2f} 不一致（披露核销金额取 D1-4）"))
    return out


def warnings_of(checks: list[CheckResult]) -> list[str]:
    """勾稽结果 → 运行告警文字：对不上且 ``warn`` 为真（缺省为真）的项的说明。"""
    return [c["message"] for c in checks if not c["ok"] and c.get("warn", True)]


def disclosure_warnings(responses: m.Responses) -> list[str]:
    """披露子表取数时口径上需要人核对的地方（不阻断推送）：:func:`disclosure_checks` 中对不上的说明。"""
    return warnings_of(disclosure_checks(responses))


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[CheckResult]:
    """D1 的 Check_Producer（``formula_subjects.SUBJECTS["D1"].check_producer``）：推送叠加层 ``{条目: remark}`` → 勾稽结果。

    = :func:`disclosure_checks` + C 类勾稽（spec formula-center-generalization-and-coverage C9，一律 ``warn=False``：
    只进运行记录与公式中心，不新增告警）。``tb_rows`` 是推送已取的试算表附注行（``note_direct.code_note_rows``，
    D1 = 1121 与 1231-01 各一行 + 合计行），只有两条试算表勾稽读它；为 None 或缺 1121 行时这两条不产出。
    """
    from app.services.formula_hub.d1_extra_checks import extra_checks  # 明细 / 检查表勾稽（伴生模块）

    responses = {k: {"remark": v, "conclusion": None} for k, v in entries.items()}
    extra = [_gross_vs_d1_2_check(responses), *_tb_checks(responses, tb_rows), _note_type_check(responses),
             _ecl_check(responses), _sampling_check(responses), _reversal_check(responses),
             _writeoff_provision_check(responses)]
    return disclosure_checks(responses) + [c for c in extra if c is not None] + extra_checks(responses)


# ── C 类勾稽（两侧都在后端已有同口径值；diff = 元数据公式左侧 − 右侧） ─────────────────────────

CHECK_GROSS_VS_D1_2 = "d1.gross_vs_d1_2"
CHECK_TB_CURRENT = "d1.tb_check_current"
CHECK_TB_PRIOR = "d1.tb_check_prior"
CHECK_NOTE_TYPE = "d1.note_type_vs_subtotal"
CHECK_ECL = "d1.ecl_vs_d1_4"
CHECK_SAMPLING = "d1.sampling_exceeds_tolerance"
CHECK_REVERSAL = "d1.reversal_vs_d1_4"
CHECK_WRITEOFF_PROVISION = "d1.writeoff_vs_provision"
ECL_PORTFOLIO_KEY = "D1-ecl-portfolio-rows"
SAMPLING_KEY = "D1-sampling-vouching-rows"
TOLERABLE_RATE_KEY = "D1-sampling-tolerable-rate"
_TB_GROSS_CODE, _TB_CONTRA_CODE = "1121", "1231-01"
_NOTE_TYPE_TOL = 0.01  # 元数据 d1-4.note-type-check「差额 ≤ 0.01 为一致」
_ECL_TOL = 1.0  # 元数据 d1-15.ecl-vs-d1-4「|差异| > 1 时提示」


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> CheckResult:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _verdict(ok: bool) -> str:
    return "一致" if ok else "不一致"


def skeleton_manual_conflicts(responses: m.Responses, totals: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """``readD1SkeletonManualConflicts``：D1-2 该种类只有金额全 0 的行（不算有明细、审定表不跟随），审定表该种类
    原值未审数却非零 ⇒ ``[{slug, label, prior, current}]``。审定表与明细对不上，交勾稽提示，不静默清零人工值。"""
    cat = m.read_category_amounts(responses)
    with_amount = m.gross_detail_slugs(responses)
    t = totals if totals is not None else adjudication_totals(responses)
    out = []
    for c in t["categories"]:
        slug = c["slug"]
        if slug not in cat or slug in with_amount:
            continue
        g = t["gross"][slug]
        prior, current = m._n(g["priorUnadjusted"]), m._n(g["currentUnadjusted"])
        if abs(prior) > _TOL or abs(current) > _TOL:
            out.append({"slug": slug, "label": c["label"], "prior": prior, "current": current})
    return out


def skeleton_conflict_text(conflicts: list[dict[str, Any]]) -> str:
    """不一致提示里的逐种类说明（前端 ``d1SkeletonConflictText`` 同文）。"""
    return "；".join(f"{c['label']}在 D1-2 只有金额全为 0 的行，审定表未审数期初 {c['prior']:,.2f}、期末 {c['current']:,.2f}"
                    f"未跟随明细，请在 D1-2 补录该种类金额或核对审定表" for c in conflicts)


def _gross_vs_d1_2_check(responses: m.Responses) -> CheckResult | None:
    """审定表原值小计期末未审 − D1-2 合计期末未审（``crossCheckRows`` 的 gross-vs-d1-2）；D1-2 没有行不产出。

    D1-2 某种类只有全 0 行而审定表该种类未审数非零（:func:`skeleton_manual_conflicts`）⇒ 即使合计碰巧相等也判不一致，
    说明里逐种类写明（审定表不能和明细对不上，也不能因模板骨架把人工值清零）。
    """
    cat = m.read_category_amounts(responses)
    if not cat:
        return None
    detail = m._sum_list(list(cat.values()))["currentUnadjusted"]
    totals = adjudication_totals(responses)
    adj = totals["grossTotal"]["currentUnadjusted"]
    conflicts = skeleton_manual_conflicts(responses, totals)
    ok = abs(adj - detail) <= _TOL and not conflicts
    message = f"审定表原值小计期末未审 {adj:,.2f} 与 D1-2 合计期末未审 {detail:,.2f} {_verdict(ok)}"
    if conflicts:
        message += f"（{skeleton_conflict_text(conflicts)}）"
    return _quiet(CHECK_GROSS_VS_D1_2, ok, adj - detail, message)


#: 试算表取数科目（余额、坏账准备），:func:`tb_net_amounts` 的输入行按此取（附注导出核对也用）
TB_CODES = (_TB_GROSS_CODE, _TB_CONTRA_CODE)


def tb_net_amounts(tb_rows: list[dict]) -> dict[str, float | None]:
    """试算表 1121 − 1231-01 的期末（``ending``）/ 期初（``opening``）；没有 1121 行或该期 1121 未取到数为 None。

    ``tb_rows`` = ``note_direct.code_note_rows`` 产出（合计行不算）；1231-01 没有行按 0。
    """
    by_code = {str(r.get("key") or "").rsplit("-note-", 1)[-1]: r for r in tb_rows if not r.get("is_total")}
    gross, contra = by_code.get(_TB_GROSS_CODE), by_code.get(_TB_CONTRA_CODE)
    return {side: None if gross is None or not gross.get(f"{side}_resolved")
            else float(gross[side]) - (float(contra[side]) if contra is not None else 0.0)
            for side in ("ending", "opening")}


def adjudication_net_amounts(responses: m.Responses) -> dict[str, float] | None:
    """审定表 D1-1 净值小计（原值审定 − 坏账审定）的 ``currentAudited`` / ``priorAudited``；审定表还没有数为 None。"""
    t = adjudication_totals(responses)
    if not t["hasData"]:
        return None
    return {col: t["grossTotal"][col] - t["provisionTotal"][col] for col in ("currentAudited", "priorAudited")}


def confirmed_net_amounts(responses: m.Responses) -> dict[str, float] | None:
    """同 :func:`adjudication_net_amounts`，但已确认无业务（``loaded``）时不返回 None、按审定表实算净额。"""
    t = adjudication_totals(responses)
    if not t["loaded"]:
        return None
    return {col: t["grossTotal"][col] - t["provisionTotal"][col] for col in ("currentAudited", "priorAudited")}


def _tb_checks(responses: m.Responses, tb_rows: list[dict] | None) -> list[CheckResult]:
    """净值小计审定数 − 试算平衡表数（1121 − 1231-01，与 ``_d1_total_from_tb`` 同取法），期末 / 期初各一条。

    试算表没取到、没有 1121 行或该期 1121 未取到数 ⇒ 该条不产出；审定表还没有数（``hasData`` 假）⇒ 都不产出，
    但编制人已勾选「本期确认无业务」时 0 是已确认值，按审定表实算净额（坏账只有调整时可能非零）与试算表核对。
    """
    if not tb_rows:
        return []
    nets = confirmed_net_amounts(responses)
    if nets is None:
        return []
    tb_nets = tb_net_amounts(tb_rows)
    out = []
    for check_id, col, side, label in ((CHECK_TB_CURRENT, "currentAudited", "ending", "期末"),
                                       (CHECK_TB_PRIOR, "priorAudited", "opening", "期初")):
        tb = tb_nets[side]
        if tb is None:
            continue
        net = nets[col]
        ok = abs(net - tb) <= _TOL
        out.append(_quiet(check_id, ok, net - tb,
                          f"净值小计{label}审定数 {net:,.2f} 与试算平衡表数 {tb:,.2f}（1121 − 1231-01）{_verdict(ok)}"))
    return out


def _note_type_check(responses: m.Responses) -> CheckResult | None:
    """D1-4 按票据种类合计 − 本表小计（期初 / 期末未审，先比期末再比期初，容差 0.01）；D1-4 没有明细金额不产出。"""
    derived = m.derive_note_type_rows(responses)
    if not derived["has_detail"]:
        return None
    individual, portfolio = _bad_debt_rows(responses)
    amounts = [m.bad_debt_row_amounts(r) for r in individual + portfolio]
    diffs = []
    for col, label in (("currentUnadjusted", "期末"), ("priorUnadjusted", "期初")):
        note_type = sum(r[col] for r in derived["rows"])
        subtotal = sum(a[col] for a in amounts)
        diffs.append((note_type - subtotal, label))
    bad = next(((d, label) for d, label in diffs if abs(d) > _NOTE_TYPE_TOL), None)
    if bad is None:
        return _quiet(CHECK_NOTE_TYPE, True, diffs[0][0], "D1-4 按票据种类合计与本表小计期末、期初未审一致")
    count = derived["unclassified"]["count"]
    return _quiet(CHECK_NOTE_TYPE, False, bad[0],
                  f"D1-4 按票据种类合计与本表小计{bad[1]}未审差 {bad[0]:,.2f}（{count} 行明细没有票据种类）")


def _ecl_check(responses: m.Responses) -> CheckResult | None:
    """D1-15 ECL 应计提合计（单项 + 组合，余额 × 损失率）− D1-4 小计期末审定，容差 1；ECL 或 D1-4 没有行不产出。"""
    ecl = _rows(responses, ECL_INDIVIDUAL_KEY) + _rows(responses, ECL_PORTFOLIO_KEY)
    d14 = bad_debt_totals(responses)
    if not ecl or d14 is None:
        return None
    should = sum(m._n(r.get("balance")) * m._n(r.get("lossRate")) for r in ecl)
    diff = should - d14["currentAudited"]
    ok = abs(diff) <= _ECL_TOL
    return _quiet(CHECK_ECL, ok, diff, f"D1-15 ECL 应计提合计 {should:,.2f} 与 D1-4 小计期末审定 "
                                       f"{d14['currentAudited']:,.2f} {'一致（差额不超过 1 元）' if ok else '不一致'}")


def _sampling_check(responses: m.Responses) -> CheckResult | None:
    """D1-13：任一例外占比 > 可容忍误差率 ⇒ 不一致（判定型，``diff=None``）；没有已核查金额不产出。

    口径同 ``checklist_value_sources._aggregate_d1_sampling``（核查金额 = 三项检查至少一项非空且非「不适用」的行），
    占比不取整（前端 ``hasExceedingException`` 比的是未取整占比）。
    """
    checks = ("existenceCheck", "accuracyCheck", "appropriatenessCheck")
    exceptions = {"存在性": ("existenceCheck", "未核实"), "准确性": ("accuracyCheck", "金额不一致"),
                  "记录恰当性": ("appropriatenessCheck", "不恰当")}
    checked = 0.0
    amounts = dict.fromkeys(exceptions, 0.0)
    for r in _rows(responses, SAMPLING_KEY):
        if not any(isinstance(r.get(f), str) and r[f].strip() and r[f].strip() != "不适用" for f in checks):
            continue
        amount = parse_num(r.get("amount"))
        checked += amount
        for kind, (field, flag) in exceptions.items():
            if r.get(field) == flag:
                amounts[kind] += amount
    if checked == 0:
        return None
    raw = (responses.get(TOLERABLE_RATE_KEY) or {}).get("remark")
    parsed = parse_num(raw) if isinstance(raw, str) and raw.strip() else 0.0
    tolerable = parsed if math.isfinite(parsed) and parsed != 0 else 0.05
    over = [f"{kind} {amounts[kind] / checked:.2%}" for kind in exceptions if amounts[kind] / checked > tolerable]
    if not over:
        return _quiet(CHECK_SAMPLING, True, None, f"D1-13 各类例外占比均未超过可容忍误差率 {tolerable:.2%}")
    return _quiet(CHECK_SAMPLING, False, None, f"D1-13 例外占比超过可容忍误差率 {tolerable:.2%}：{'、'.join(over)}")


def bad_debt_change_totals(responses: m.Responses) -> dict[str, float] | None:
    """``readD1BadDebtChangeTotals``：D1-4 本期计提（不含本期 AJE / RJE）/ 转回（含收回）/ 核销合计；没有行返回 None。"""
    individual, portfolio = _bad_debt_rows(responses)
    rows = individual + portfolio
    if not rows:
        return None
    s = lambda *ks: sum(m._n(r.get(k)) for r in rows for k in ks)  # noqa: E731
    return {"provision": s("currentProvision"), "reversal": s("currentReversal", "currentRecovery"),
            "writeOff": s("currentWriteOff")}


def _reversal_check(responses: m.Responses) -> CheckResult | None:
    """D1-16 转回合计 − D1-4 本期转回与收回合计（容差 0.005）；D1-4 或 D1-16 转回区没有行不产出。"""
    d14, d16 = bad_debt_change_totals(responses), _rows(responses, REVERSAL_KEY)
    if d14 is None or not d16:
        return None
    total = sum(m._n(r.get("reversalAmount")) for r in d16)
    ok = abs(total - d14["reversal"]) <= _TOL
    return _quiet(CHECK_REVERSAL, ok, total - d14["reversal"],
                  f"D1-16 转回合计 {total:,.2f} 与 D1-4 本期转回与收回合计 {d14['reversal']:,.2f} {_verdict(ok)}")


def _writeoff_provision_check(responses: m.Responses) -> CheckResult | None:
    """D1-16 核销合计 > D1-4 本期计提合计 ⇒ 不一致（``isWriteoffExceedsProvision``，diff = 核销 − 计提）。

    D1-4 没有行、本期计提合计 ≤ 0（前端「未判定」）或 D1-16 核销区没有行 ⇒ 不产出。
    """
    d14, d16 = bad_debt_change_totals(responses), _rows(responses, WRITEOFF_KEY)
    if d14 is None or d14["provision"] <= 0 or not d16:
        return None
    total = sum(m._n(r.get("writeoffAmount")) for r in d16)
    ok = not total > d14["provision"]
    return _quiet(CHECK_WRITEOFF_PROVISION, ok, total - d14["provision"],
                  f"D1-16 核销合计 {total:,.2f} {'未超过' if ok else '超过'} D1-4 本期计提合计 {d14['provision']:,.2f}")


def _class(responses, variant, period: str):
    """按计提方法分类：只在全部按组合计提时取数（单项余额拆不到票据种类）。组合-{票据种类} = 审定表同类审定数。"""
    if [r for r in _rows(responses, ECL_INDIVIDUAL_KEY) if abs(m._n(r.get("balance"))) > 0.005] or any(
            abs(m._n(r.get(k))) > 0.005 for r in _bad_debt_rows(responses)[0]
            for k in ("priorUnadjusted", "currentProvision", "currentAje", "currentRje")):
        return None, "存在单项计提，单项余额无法拆到票据种类，分类表请在披露表手工填写"
    t = adjudication_totals(responses)
    if not t["hasData"]:
        return None, "审定表 D1-1 还没有数"
    gap = provision_gap(responses)
    if gap:  # 分类表坏账要与变动表期末一致，对不上就不写（宁缺勿造）
        return None, gap
    col = "currentAudited" if period == "end" else "priorAudited"

    def row(kind: str, label: str, slug: str | None, fixed: bool = True) -> dict[str, Any]:
        bal = t["gross"][slug][col] if slug else 0.0
        prov = t["provision"][slug][col] if slug else 0.0
        return {"rowId": f"class-{period}-{kind}", "rowType": "fixed" if fixed else "dynamic", "label": label,
                "isFixed": fixed, "balance": round(bal, 2), "ratio": 0, "provision": round(prov, 2), "lossRate": 0,
                "bookValue": 0}  # 按分取整：逐行求和的浮点尾数（12460611.290000021）不落库

    # 每个实际票据种类一行「按组合计提-{种类}」（同前端 useD1Disclosure.withCategoryClassRows）：
    # 银承 / 商承恒在，财务公司承兑汇票、信用证等按审定表的种类出行（原先遇到其他种类整表不取数）
    return [row("individual", "按单项计提", None)] + [
        row(f"portfolio-{c['slug']}", f"按组合计提-{c['label']}", c["slug"], bool(c["isFixed"]))
        for c in t["categories"]], None


#: 子表名（``D1-disc-{variant}-`` 之后的部分）→ (取数函数, 来源说明)
TABLES: dict[str, tuple[Callable[..., tuple[Any, str | None]], str]] = {
    "pledged-rows": (build_pledged, "D1-12 质押检查：按票据类型汇总质押金额"),
    "endorsed-rows": (build_endorsed, "D1-8 贴现区 + 背书区：按票据类型汇总票面金额，按是否终止确认分列"),
    "transfer-rows": (build_transfer, "D1-7 备查簿：逾期标「是」的逾期转应收金额，按票据类型汇总"),
    "class-end-rows": (lambda r, v: _class(r, v, "end"), "审定表 D1-1 期末审定数（仅全部按组合计提时）"),
    "class-prior-rows": (lambda r, v: _class(r, v, "prior"), "审定表 D1-1 期初审定数（仅全部按组合计提时）"),
    "individual-end-rows": (build_individual_end, "D1-15 单项计提区：债务人 / 余额 / 实际计提 / 依据"),
    "movement-rows": (build_movement, "D1-4 坏账准备明细：期初审定、计提（含本期调整）、收回或转回、核销、其他"),
    "reversal-rows": (build_reversal, "D1-16 转回区：单位 / 原因 / 方式 / 金额 / 转回前累计计提"),
    "writeoff-amount": (build_writeoff_amount, "D1-4 本期核销合计（无 D1-4 时取 D1-16 核销区合计）"),
    "writeoff-rows": (build_writeoff_rows, "D1-16 核销区：单位 / 性质 / 金额 / 原因 / 程序 / 是否关联交易"),
}


#: 子表 → 取数来源条目（来源记录用：公式管理里看到披露子表取自哪几张底稿表）
TABLE_SOURCES: dict[str, tuple[str, ...]] = {
    "pledged-rows": (PLEDGE_KEY,), "endorsed-rows": (DISCOUNT_KEY, ENDORSE_KEY), "transfer-rows": (MEMO_KEY,),
    "class-end-rows": (m.ADJ_ROWS_KEY,), "class-prior-rows": (m.ADJ_ROWS_KEY,),
    "individual-end-rows": (ECL_INDIVIDUAL_KEY,), "movement-rows": (BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY),
    "reversal-rows": (REVERSAL_KEY,), "writeoff-amount": (BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY, WRITEOFF_KEY),
    "writeoff-rows": (WRITEOFF_KEY,),
}


def _normalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    if isinstance(value, float):
        return js_json_number(value)
    return value


def canonical(value: Any) -> str:
    """推送值 / 比较值的规范串：数值同 ``JSON.stringify``、键排序（前端改键序不算改动）。"""
    return json.dumps(_normalize(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def canonical_current(table: str, raw: Any) -> Any:
    """当前存储值的规范形态（便于与推送值语义比较）；解析不了原样返回。"""
    if raw is None or raw == "":
        return raw
    if table == "writeoff-amount":
        return raw
    try:
        return canonical(json.loads(raw))
    except (TypeError, ValueError):
        return raw


def disclosure_value(table: str, responses: m.Responses, variant: str) -> tuple[str | None, str | None]:
    """子表推送值（规范串）或 ``(None, 不取数原因)``。"""
    if variant not in VARIANTS:
        raise ValueError(f"未知披露表版本 {variant!r}")
    fn, _doc = TABLES[table]
    value, reason = fn(responses, variant)
    if value is None:
        return None, reason
    if table == "writeoff-amount":
        return js_number_to_string(value), None
    return canonical(value), None
