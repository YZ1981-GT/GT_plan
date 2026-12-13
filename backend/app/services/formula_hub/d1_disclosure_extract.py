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
import re
from collections.abc import Callable, Mapping
from typing import Any, NotRequired, TypedDict

from app.services.formula_hub import linkage_d1 as m
from app.services.formula_push.js_compat import js_json_number, js_number_to_string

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


def _display(responses: m.Responses, row_id: str, field: str, derived: float, rows: list[dict[str, Any]]) -> float:
    """``resolveD1AdjCell(...).display``：S2 / S4 显示存储值（人工覆盖），否则显示派生值。"""
    row = next((r for r in rows if r["rowId"] == row_id), None) or {"rowId": row_id, "label": "", "source": "legacy"}
    stored = m.read_field_with_fallback(row, responses, field)
    snap = m._num_or_none((row.get("derivedSnapshot") or {}).get(field))
    if snap is None:
        return stored if abs(stored) > m.TOLERANCE else derived
    state = m.cell_state(stored, snap, derived)
    return m._n(stored if state in ("S2", "S4") else derived)


def _with_audited(a: dict[str, float]) -> dict[str, float]:
    return m._with_audited(a)


def _merged(responses, section: str, slug: str, derived: Mapping[str, float], rows) -> dict[str, float]:
    row_id = f"{section}-{slug}"
    picked = {camel: _display(responses, row_id, field, m._n(derived[camel]), rows) for field, camel in m.VALUE_FIELD_MAP}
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
    gross: dict[str, dict[str, float]] = {}
    provision: dict[str, dict[str, float]] = {}
    for c in categories:
        slug = c["slug"]
        gross[slug] = (_merged(responses, "gross", slug, cat_amounts[slug], rows) if slug in cat_amounts
                       else _row_amounts(responses, "gross", slug, rows))
        provision[slug] = (_merged(responses, "bd", slug, bd_amounts[slug], rows) if slug in bd_amounts
                           else _row_amounts(responses, "bd", slug, rows))
    gross_total = _sum([gross[c["slug"]] for c in categories])
    provision_total = _sum([provision[c["slug"]] for c in categories])
    has_data = any(abs(v) > 0.005 for v in (
        gross_total["priorUnadjusted"], gross_total["currentUnadjusted"], provision_total["priorUnadjusted"],
        provision_total["currentUnadjusted"], gross_total["priorAudited"], gross_total["currentAudited"]))
    return {"categories": categories, "gross": gross, "provision": provision, "grossTotal": gross_total,
            "provisionTotal": provision_total, "hasData": has_data}


def summary_rows(responses: m.Responses, variant: str) -> list[dict[str, Any]] | None:
    """披露表主表行（``categorySummaryRows``）：审定表有数取审定表；否则取手工 / 导入的主表；都没有返回 None。"""
    t = adjudication_totals(responses)
    if not t["hasData"]:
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
    diff: float  # 两侧之差，按分取整（JSONB 不落浮点尾数）；是否一致按未取整的差额判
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
        out.append(_check(CHECK_PRIOR_ADJUSTMENT, prior_adj,
                          f"D1-4 期初调整合计 {prior_adj:,.2f} 不滚入期末，坏账准备变动表把它并入「其他」，请核对"))
    d16 = _rows(responses, WRITEOFF_KEY)
    if rows and d16:
        d14_wo, d16_wo = (sum(m._n(r.get("currentWriteOff")) for r in rows),
                          sum(m._n(r.get("writeoffAmount")) for r in d16))
        out.append(_check(CHECK_WRITEOFF, d16_wo - d14_wo,  # 与元数据 d1-16.writeoff-diff「本表 − D1-4」同向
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

    ``tb_rows`` 是推送已取的试算表附注行（``note_direct.code_note_rows``），供试算表类勾稽用；现有勾稽不读它。
    """
    return disclosure_checks({k: {"remark": v, "conclusion": None} for k, v in entries.items()})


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
