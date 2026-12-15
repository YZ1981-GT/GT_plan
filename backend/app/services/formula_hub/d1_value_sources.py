"""D1 应收票据：底稿各值的来源记录（spec formula-hub-data-chain-closure §8.6）。

记录的链路（每一级都能在公式管理「数据链路」页签逐级追溯）：

* D1-2 原值明细 / D1-4 坏账明细的每一行 ← 四表叶子科目（行内容与本次四表种子相同）或手工录入 / 导入；
* D1-1 审定表每个票据种类的 期初 / 期末 未审 ← D1-2 / D1-4 明细行（有明细的种类一律跟随，D-3）或审定表人工录入
  （只有没有明细的种类）；
* 期末审计调整 / 重分类调整 ← 已审批调整分录组（台账 ``D1-adj-central-applied`` 记录的带入）+ 手工录入的差额；
* 期初 / 期末审定 = 未审 + 审计调整 + 重分类调整（三个分量可再追溯）。

值键 ``wp:{wp_id}:{条目}:{行}:{字段}``（:func:`value_provenance.wp_value_key`）；附注主表推送的输入引用
``…:D1-adj-rows:{gross|bd}-{种类}:{prior|current}-aud``，从附注一路追到四表。纯函数，写库在 :func:`save`。
"""
from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import linkage_d1 as m

logger = logging.getLogger(__name__)

BD_INDIVIDUAL_KEY = m.BD_INDIVIDUAL_KEY
BD_PORTFOLIO_KEY = m.BD_PORTFOLIO_KEY
DETAIL_FIELD = "row"
ITEM_LABELS = {
    m.CAT_ROWS_KEY: "D1-2 原值明细", BD_INDIVIDUAL_KEY: "D1-4 单项计提", BD_PORTFOLIO_KEY: "D1-4 按组合计提",
    m.ADJ_ROWS_KEY: "D1-1 审定表", "D1-cust-rows": "D1-3 原值明细（按客户）",
}
SECTION_LABELS = {"gross": "原值", "bd": "坏账准备"}
PERIOD_LABELS = {"prior": "期初", "current": "期末"}
PART_LABELS = {"unadj": "未审", "aje": "审计调整", "rje": "重分类调整", "aud": "审定"}
_CAMEL = {"unadj": "Unadjusted", "aje": "Aje", "rje": "Rje", "aud": "Audited"}

#: 一条记录 = (值键, 值, 输入原子, 展示名, 口径说明)
Record = tuple[str, float, list[dict[str, Any]], str, str]


def adj_value_key(wp_id: Any, section: str, slug: str, period: str, part: str) -> str:
    """审定表某格的值键（附注推送输入与本模块记录共用这一处拼法）。"""
    from app.services.formula_hub.value_provenance import wp_value_key

    return wp_value_key(wp_id, m.ADJ_ROWS_KEY, f"{section}-{slug}", f"{period}-{part}")


def _wp_ref(wp_id: Any, item: str, row_id: str, field: str) -> str:
    from app.services.formula_hub.value_provenance import wp_value_key

    return wp_value_key(wp_id, item, row_id, field)


def _manual(label: str, value: float) -> dict[str, Any]:
    return {"kind": "MANUAL", "key": label, "value": round(value, 2), "source_ref": None}


def _same_row(current: Mapping[str, Any], seeded: Mapping[str, Any]) -> bool:
    return m.seed_canonical(json.dumps([current])) == m.seed_canonical(json.dumps([seeded]))


def _leaf_atoms(leaves: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{
        "kind": "TB_BALANCE", "key": f"{lf.get('code') or ''} {lf.get('name') or ''}".strip() or "余额表叶子科目",
        "value": {"期初余额": round(float(lf.get("opening") or 0), 2), "借方发生额": round(float(lf.get("debit") or 0), 2),
                  "贷方发生额": round(float(lf.get("credit") or 0), 2), "期末余额": round(float(lf.get("closing") or 0), 2)},
        "source_ref": f"tb_balance:{lf.get('code') or ''}",
    } for lf in leaves]


def _detail_value(item: str, raw: Mapping[str, Any]) -> float:
    if item == m.CAT_ROWS_KEY:
        return m._n(raw.get("priorUnadjusted")) + m._n(raw.get("currentIncrease")) - m._n(raw.get("currentDecrease"))
    return m.bad_debt_row_amounts(raw)["currentUnadjusted"]


def detail_records(wp_id: Any, responses: m.Responses, seeds: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """明细行：与本次四表种子相同 ⇒ 叶子科目；否则手工录入 / 导入。"""
    out: list[Record] = []
    for item in (m.CAT_ROWS_KEY, BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY):
        for raw in m._json_array(responses, item):
            if not isinstance(raw, dict) or not m._js_str(raw.get("rowId")):
                continue
            value = round(_detail_value(item, raw), 2)
            seeded = (seeds.get(item) or {}).get(m._js_str(raw.get("rowId")))
            from_tb = seeded is not None and _same_row(raw, seeded["row"])
            if not from_tb and abs(value) < m.TOLERANCE:
                continue  # 全零的手工 / 骨架行不记
            name = m._js_str(raw.get("category") if item == m.CAT_ROWS_KEY else raw.get("label")).strip() or "明细行"
            inputs = _leaf_atoms(seeded["leaves"]) if from_tb else [_manual(f"{ITEM_LABELS[item]}手工录入或导入", value)]
            rule = ("期末未审 = 期初未审 + 本期增加 − 本期减少" if item == m.CAT_ROWS_KEY
                    else "期末未审 = 期初未审 + 计提 − 收回 − 转回 − 核销 + 其他")
            rule += "；取自四表叶子科目（与本次四表种子相同）" if from_tb else "；手工录入或导入"
            out.append((_wp_ref(wp_id, item, m._js_str(raw.get("rowId")), DETAIL_FIELD), value, inputs,
                        f"{ITEM_LABELS[item]} · {name} · 期末未审", rule))
    return out


def _members(responses: m.Responses) -> dict[str, dict[str, list[tuple[str, dict[str, Any]]]]]:
    """``{section: {slug: [(明细条目, 明细行)]}}``：原值 ← D1-2 同种类行；坏账 ← D1-4 明细行按所属票据种类。"""
    categories, with_balance = m.read_categories(responses), m.categories_with_balance(responses)
    out: dict[str, dict[str, list[tuple[str, dict[str, Any]]]]] = {"gross": {}, "bd": {}}
    for raw in m._json_array(responses, m.CAT_ROWS_KEY):
        if isinstance(raw, dict) and (slug := m.category_slug(m._js_str(raw.get("rowId")), m._js_str(raw.get("category")))):
            out["gross"].setdefault(slug, []).append((m.CAT_ROWS_KEY, raw))
    for item in (BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY):
        for raw in m._json_array(responses, item):
            if isinstance(raw, dict) and (slug := m.resolve_bad_debt_row_category(raw, categories, with_balance)["slug"]):
                out["bd"].setdefault(slug, []).append((item, raw))
    return out


def _detail_period_value(item: str, raw: Mapping[str, Any], period: str) -> float:
    return m._n(raw.get("priorUnadjusted")) if period == "prior" else _detail_value(item, raw)


def adjudication_records(wp_id: Any, responses: m.Responses, groups: list[Mapping[str, Any]]) -> list[Record]:
    """审定表各票据种类：期初 / 期末的未审、调整、审定。"""
    from app.services.formula_hub import d1_adjustment_bringin as bringin
    from app.services.formula_hub.d1_disclosure_extract import adjudication_totals

    from app.services.formula_hub.d1_disclosure_extract import provision_gap

    totals = adjudication_totals(responses)
    derived = {"gross": m.read_category_amounts(responses), "bd": m.read_bad_debt_by_note_type(responses)}
    members = _members(responses)
    ledger = bringin.read_ledger(responses)
    by_group = {str(g.get("group_id")): g for g in groups}
    existing = {r["rowId"] for r in m.read_adj_rows(responses)}
    # 公式中心按这些种类展开条目（实例服务 note_kinds 同源）：展开了就写，全 0 也写（R5.1，区分「是 0」与「没算」）
    expanded = {c["slug"] for c in m.read_categories(responses) if c["slug"]}
    gap = provision_gap(responses)
    out: list[Record] = []
    for section, amounts_by_slug in (("gross", totals["gross"]), ("bd", totals["provision"])):
        for cat in totals["categories"]:
            slug, amounts = cat["slug"], amounts_by_slug[cat["slug"]]
            row_key = f"{section}-{slug}"
            head = f"{ITEM_LABELS[m.ADJ_ROWS_KEY]} · {SECTION_LABELS[section]} · {cat['label']}"
            for period in ("prior", "current"):
                values = {p: round(m._n(amounts[f"{period}{c}"]), 2) for p, c in _CAMEL.items()}
                # 全零、审定表没有这一行、也不是展开种类才不记；有行或已展开的全零格也记
                # （附注 / 合计 / 公式中心引用它，点开要能看到「为什么是 0」）
                if (all(abs(v) < m.TOLERANCE for v in values.values()) and row_key not in existing
                        and slug not in expanded):
                    continue
                parts: dict[str, list[dict[str, Any]]] = {}
                rows = members[section].get(slug, [])
                follows = rows and m._eq(values["unadj"], round(m._n(derived[section].get(slug, {}).get(f"{period}Unadjusted")), 2))
                parts["unadj"] = ([{
                    "kind": "WP_ROW", "value": round(_detail_period_value(item, raw, period), 2),
                    "key": f"{ITEM_LABELS[item]} · {(m._js_str(raw.get('category') if item == m.CAT_ROWS_KEY else raw.get('label')) or '明细行')[:200]}",
                    "source_ref": _wp_ref(wp_id, item, m._js_str(raw.get("rowId")), DETAIL_FIELD),
                } for item, raw in rows] if follows else
                    [_manual("审定表人工录入（未跟随明细表）", values["unadj"])] if abs(values["unadj"]) >= m.TOLERANCE else [])
                if section == "bd" and gap and not rows:  # 坏账为 0 的原因：D1-4 明细行判不出票据种类
                    parts["unadj"].append({"kind": "HINT", "key": gap[:500], "value": None, "source_ref": None})
                for part in ("aje", "rje"):
                    atoms: list[dict[str, Any]] = []
                    if period == "current":
                        for gid, entry in ledger.items():
                            if entry.get("rowKey") == row_key and entry.get("field") == f"current-{part}":
                                g = by_group.get(gid) or {}
                                how = "后台自动带入" if entry.get("by") == "backend" else "「带入调整」手工分配"
                                atoms.append({"kind": "ADJUSTMENT", "value": round(m._n(entry.get("amount")), 2),
                                              "key": f"{g.get('no') or gid[:8]} 已审批调整分录（{how}）",
                                              "source_ref": f"adjustment_group:{gid}"})
                    rest = values[part] - sum(a["value"] for a in atoms)
                    if abs(rest) >= m.TOLERANCE:
                        atoms.append(_manual("审定表手工录入的调整", rest))
                    parts[part] = atoms
                for part in ("unadj", "aje", "rje"):
                    if part != "unadj" and abs(values[part]) < m.TOLERANCE:
                        continue
                    label = f"{head} · {PERIOD_LABELS[period]}{PART_LABELS[part]}"
                    out.append((adj_value_key(wp_id, section, slug, period, part), values[part], parts[part], label,
                                f"{PERIOD_LABELS[period]}{PART_LABELS[part]}"))
                aud_inputs = [{"kind": "WP_ROW", "key": f"{PERIOD_LABELS[period]}{PART_LABELS[p]}", "value": values[p],
                               "source_ref": adj_value_key(wp_id, section, slug, period, p)}
                              for p in ("unadj", "aje", "rje") if p == "unadj" or abs(values[p]) >= m.TOLERANCE]
                out.append((adj_value_key(wp_id, section, slug, period, "aud"), values["aud"], aud_inputs,
                            f"{head} · {PERIOD_LABELS[period]}审定", "审定 = 未审 + 审计调整 + 重分类调整"))
    return out


# ── 合计 / 小计 / 逐行审定（spec formula-center-generalization-and-coverage C9 B 类） ─────────────────
#
# 值与页面同口径：D1-1 净值 / 区块小计 / 变动额 = ``useD1Adjudication`` 的 buildRow / buildSubtotalRow（取
# ``readD1AdjudicationTotals``，后端移植 ``adjudication_totals``）；D1-2 逐行与合计 = ``useD1DetailCategory`` 的
# recalcRow / subtotalRow；D1-4 逐行与小计 = ``useD1BadDebt`` 的 recalcRow / subtotalRow（单项 + 组合全部行，含
# 「其中：」子行）、本期净计提 = ``calcSourceEclProfitLoss``（Σ本期计提 − |Σ本期转回|）、按票据种类小计 =
# ``deriveD1NoteTypeRows``。表里没有行的不记（宁缺勿造），有行的全零也记。

SUMMARY_KEY = "D1-adj-summary"
BD_TOTAL_KEY = "D1-bd-total"
BD_NOTETYPE_VALUES_KEY = "D1-bd-notetype"
AGGREGATE_ROW = "_aggregate"
CUST_ROWS_KEY = "D1-cust-rows"
#: 本记录器在原有四个条目之外新拥有的条目（:func:`save` 的清理前缀）
PRUNE_EXTRA_ITEMS = (SUMMARY_KEY, BD_TOTAL_KEY, BD_NOTETYPE_VALUES_KEY, CUST_ROWS_KEY)
#: 比率保留位数（同检查表 ``ROUND_RATE``）
_ROUND_RATE = 4
SECTION_LABELS_ALL = {**SECTION_LABELS, "net": "净值"}
_AMOUNTS = tuple(f"{period}{camel}" for period in PERIOD_LABELS for camel in _CAMEL.values())


def _sum_amounts(items: list[Mapping[str, float]]) -> dict[str, float]:
    """``d1SumAmounts`` / ``calcSubtotal``：逐列从 0 起依次相加。"""
    out = {k: 0.0 for k in _AMOUNTS}
    for item in items:
        for k in _AMOUNTS:
            out[k] = out[k] + m._n(item[k])
    return out


def _amount_records(wp_id: Any, item: str, row: str, amounts: Mapping[str, float], head: str,
                    refs: Mapping[str, list[dict[str, Any]]] | None = None) -> list[Record]:
    """一行的 期初 / 期末 × 未审 / 审计调整 / 重分类调整 / 审定 八个值（``refs[字段]`` 给该格的输入原子）。"""
    out: list[Record] = []
    for period in PERIOD_LABELS:
        for part, camel in _CAMEL.items():
            field, value = f"{period}-{part}", m._n(amounts[f"{period}{camel}"])
            inputs = (refs or {}).get(field) or [{"kind": "WP_ROW", "key": f"{PERIOD_LABELS[period]}{PART_LABELS[part]}",
                                                  "value": round(value, 2), "source_ref": None}]
            out.append((_wp_ref(wp_id, item, row, field), round(value, 2), inputs,
                        f"{head} · {PERIOD_LABELS[period]}{PART_LABELS[part]}", f"{PERIOD_LABELS[period]}{PART_LABELS[part]}"))
    return out


def _change_record(wp_id: Any, item: str, row: str, amounts: Mapping[str, float], head: str) -> Record:
    """变动额 = 期末审定 − 期初审定（``buildRow`` / ``buildSubtotalRow`` 的 ``change``）。"""
    prior, current = m._n(amounts["priorAudited"]), m._n(amounts["currentAudited"])
    return (_wp_ref(wp_id, item, row, "change"), round(current - prior, 2), [
        {"kind": "WP_ROW", "key": "期末审定", "value": round(current, 2), "source_ref": _wp_ref(wp_id, item, row, "current-aud")},
        {"kind": "WP_ROW", "key": "期初审定", "value": round(prior, 2), "source_ref": _wp_ref(wp_id, item, row, "prior-aud")},
    ], f"{head} · 变动额", "变动额 = 期末审定 − 期初审定")


def template_change_rate(prior: float, current: float) -> float | None:
    """``calcTemplateChangeRate``（D 循环口径，模板 ``IF(AND(E=0,I=0),"",IF(AND(E=0,I>0),1,J/E))``）：期初、期末都为 0
    ⇒ 不显示；期初为 0、期末为正 ⇒ 1；期初为 0、期末为负 ⇒ N/A；都返回 None 的情况不记值。"""
    if prior == 0:
        return 1.0 if current > 0 else None
    return (current - prior) / prior


def _change_records(wp_id: Any, item: str, row: str, amounts: Mapping[str, float], head: str) -> list[Record]:
    """变动额 + 变动率（``changeRate = calcChangeRate(期初审定, 期末审定)``，算不出的不记）。"""
    out = [_change_record(wp_id, item, row, amounts, head)]
    prior, current = m._n(amounts["priorAudited"]), m._n(amounts["currentAudited"])
    rate = template_change_rate(prior, current)
    if rate is not None:
        out.append((_wp_ref(wp_id, item, row, "change-rate"), round(rate, _ROUND_RATE), [
            {"kind": "WP_ROW", "key": "变动额", "value": round(current - prior, 2), "source_ref": _wp_ref(wp_id, item, row, "change")},
            {"kind": "WP_ROW", "key": "期初审定", "value": round(prior, 2), "source_ref": _wp_ref(wp_id, item, row, "prior-aud")},
        ], f"{head} · 变动率", "变动率 = 变动额 ÷ 期初审定；期初为 0、期末为正时取 100%，期初、期末都为 0 或期末为负时不计算"))
    return out


def _cell_refs(wp_id: Any, members: list[tuple[str, str, str, Mapping[str, float]]]) -> dict[str, list[dict[str, Any]]]:
    """合计行每格的输入 = 各成员行同一格：``members = [(条目, 行, 显示名, 金额)]``。"""
    out: dict[str, list[dict[str, Any]]] = {}
    for period in PERIOD_LABELS:
        for part, camel in _CAMEL.items():
            field = f"{period}-{part}"
            out[field] = [{"kind": "WP_ROW", "key": name[:200], "value": round(m._n(amounts[f"{period}{camel}"]), 2),
                           "source_ref": _wp_ref(wp_id, item, row, field)} for item, row, name, amounts in members]
    return out


def summary_records(wp_id: Any, responses: m.Responses) -> list[Record]:
    """D1-1：各种类净值、三区块小计、各行变动额（``D1-adj-summary`` 与 ``D1-adj-rows:*:change``）。"""
    from app.services.formula_hub.d1_disclosure_extract import adjudication_totals

    totals = adjudication_totals(responses)
    cats = totals["categories"]
    out: list[Record] = []
    net_rows: dict[str, dict[str, float]] = {}
    for c in cats:
        slug, label = c["slug"], c["label"]
        g, p = totals["gross"][slug], totals["provision"][slug]
        net = {k: m._n(g[k]) - m._n(p[k]) for k in _AMOUNTS}  # d1NetAmounts：逐列（审定列也逐列相减）
        net_rows[slug] = net
        head = f"{ITEM_LABELS[m.ADJ_ROWS_KEY]} · 净值 · {label}"
        refs = {f"{period}-{part}": [
            {"kind": "WP_ROW", "key": f"原值 · {label}（+）", "value": round(m._n(g[f"{period}{camel}"]), 2),
             "source_ref": adj_value_key(wp_id, "gross", slug, period, part)},
            {"kind": "WP_ROW", "key": f"坏账准备 · {label}（−）", "value": round(m._n(p[f"{period}{camel}"]), 2),
             "source_ref": adj_value_key(wp_id, "bd", slug, period, part)},
        ] for period in PERIOD_LABELS for part, camel in _CAMEL.items()}
        out += _amount_records(wp_id, SUMMARY_KEY, f"net-{slug}", net, head, refs)
        out += _change_records(wp_id, SUMMARY_KEY, f"net-{slug}", net, head)
        for section, amounts in (("gross", g), ("bd", p)):
            out += _change_records(wp_id, m.ADJ_ROWS_KEY, f"{section}-{slug}", amounts,
                                   f"{ITEM_LABELS[m.ADJ_ROWS_KEY]} · {SECTION_LABELS[section]} · {label}")
    for section, item, by_slug, row_of in (
            ("gross", m.ADJ_ROWS_KEY, totals["gross"], lambda s: f"gross-{s}"),
            ("bd", m.ADJ_ROWS_KEY, totals["provision"], lambda s: f"bd-{s}"),
            ("net", SUMMARY_KEY, net_rows, lambda s: f"net-{s}")):
        members = [(item, row_of(c["slug"]), c["label"], by_slug[c["slug"]]) for c in cats]
        subtotal = _sum_amounts([a for *_x, a in members])  # buildSubtotalRow：区块内各行逐列求和
        head = f"{ITEM_LABELS[m.ADJ_ROWS_KEY]} · {SECTION_LABELS_ALL[section]} · 小计"
        out += _amount_records(wp_id, SUMMARY_KEY, f"total-{section}", subtotal, head, _cell_refs(wp_id, members))
        out += _change_records(wp_id, SUMMARY_KEY, f"total-{section}", subtotal, head)
    return out


def _row_name(item: str, raw: Mapping[str, Any]) -> str:
    return m._js_str(raw.get("category") if item == m.CAT_ROWS_KEY else raw.get("label")).strip() or "明细行"


def _audited_records(wp_id: Any, item: str, row_id: str, amounts: Mapping[str, float], head: str) -> list[Record]:
    """明细行期初 / 期末审定（``recalcRow``：审定 = 未审 + 审计调整 + 重分类调整）。"""
    out: list[Record] = []
    for period in PERIOD_LABELS:
        inputs = [{"kind": "WP_ROW", "key": f"{PERIOD_LABELS[period]}{PART_LABELS[part]}",
                   "value": round(m._n(amounts[f"{period}{_CAMEL[part]}"]), 2),
                   "source_ref": _wp_ref(wp_id, item, row_id, DETAIL_FIELD) if (period, part) == ("current", "unadj")
                   else None} for part in ("unadj", "aje", "rje")]
        out.append((_wp_ref(wp_id, item, row_id, f"{period}-aud"), round(m._n(amounts[f"{period}Audited"]), 2), inputs,
                    f"{head} · {PERIOD_LABELS[period]}审定", "审定 = 未审 + 审计调整 + 重分类调整"))
    return out


def _cat_row_amounts(raw: Mapping[str, Any]) -> dict[str, float]:
    prior = m._n(raw.get("priorUnadjusted"))
    return m._with_audited({
        "priorUnadjusted": prior, "priorAje": m._n(raw.get("priorAje")), "priorRje": m._n(raw.get("priorRje")),
        "currentUnadjusted": prior + m._n(raw.get("currentIncrease")) - m._n(raw.get("currentDecrease")),
        "currentAje": m._n(raw.get("currentAje")), "currentRje": m._n(raw.get("currentRje")),
    })


def detail_total_records(wp_id: Any, responses: m.Responses) -> list[Record]:
    """D1-2 / D1-4 逐行期初 / 期末审定 + 合计 / 小计 + 本期净计提 + 按票据种类小计。"""
    out: list[Record] = []
    seen: set[tuple[str, str]] = set()  # 同一条目里 rowId 重复只记第一行（同一批写入不能有重复键）
    groups = ((m.CAT_ROWS_KEY, (m.CAT_ROWS_KEY,), _cat_row_amounts, "D1-2 原值明细 · 合计"),
              (BD_TOTAL_KEY, (BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY), m.bad_debt_row_amounts, "D1-4 坏账准备明细 · 小计"))
    for total_item, items, amounts_of, total_head in groups:
        rows = [(item, raw) for item in items for raw in m._json_array(responses, item) if isinstance(raw, dict)]
        if not rows:
            continue
        members = []
        for item, raw in rows:
            amounts = amounts_of(raw)
            members.append(amounts)
            row_id = m._js_str(raw.get("rowId")).strip()
            if row_id and (item, row_id) not in seen:
                seen.add((item, row_id))
                out += _audited_records(wp_id, item, row_id, amounts, f"{ITEM_LABELS[item]} · {_row_name(item, raw)}")
        out += _amount_records(wp_id, total_item, AGGREGATE_ROW, _sum_amounts(members), total_head)
        if total_item == BD_TOTAL_KEY:
            provision = sum(m._n(raw.get("currentProvision")) for _i, raw in rows)
            reversal = sum(m._n(raw.get("currentReversal")) for _i, raw in rows)
            out.append((_wp_ref(wp_id, BD_TOTAL_KEY, AGGREGATE_ROW, "net-provision"), round(provision - abs(reversal), 2), [
                {"kind": "WP_ROW", "key": "小计 · 本期计提", "value": round(provision, 2), "source_ref": None},
                {"kind": "WP_ROW", "key": "小计 · 本期转回（取绝对值）", "value": round(reversal, 2), "source_ref": None},
            ], "D1-4 坏账准备明细 · 本期净计提", "本期计提合计 − |本期转回合计|"))
            out += _note_type_records(wp_id, responses)
    return out


def _note_type_records(wp_id: Any, responses: m.Responses) -> list[Record]:
    """D1-4 按票据种类小计（明细行按票据种类逐列求和；找不到种类的行不进小计）。"""
    out: list[Record] = []
    for row in m.derive_note_type_rows(responses)["rows"]:
        slug = m.category_slug(row["rowId"], row["noteType"])
        if not slug:
            continue
        amounts = m._with_audited({f: row[f] for f in m._NOTETYPE_FIELDS})
        out += _amount_records(wp_id, BD_NOTETYPE_VALUES_KEY, slug, amounts,
                               f"D1-4 坏账准备明细 · 按票据种类小计 · {m._js_str(row['noteType'])}")
    return out


#: D1-3 按客户明细：(值字段, 页面字段, 显示名, 口径, 输入 [(页面字段, 显示名, 符号, 引用字段)])
_CUST_FIELDS = (
    ("prior-aud", "priorAudited", "期初审定数", "期初审定 = 期初未审 + 期初 AJE + 期初 RJE",
     (("priorUnadjusted", "期初未审", "+", None), ("priorAje", "期初 AJE", "+", None), ("priorRje", "期初 RJE", "+", None))),
    ("current-balance", "currentBalance", "期末余额", "期末余额 = 期初未审 + 本期增加 − 本期减少",
     (("priorUnadjusted", "期初未审", "+", None), ("currentIncrease", "本期增加", "+", None),
      ("currentDecrease", "本期减少", "−", None))),
    ("current-unadj", "currentUnadjusted", "期末未审数", "期末未审 = 期末余额 + 重分类",
     (("currentBalance", "期末余额", "+", "current-balance"), ("reclassification", "重分类", "+", None))),
    ("current-aud", "currentAudited", "期末审定数", "期末审定 = 期末未审 + AJE + RJE",
     (("currentUnadjusted", "期末未审", "+", "current-unadj"), ("currentAje", "AJE", "+", None),
      ("currentRje", "RJE", "+", None))),
)


def customer_records(wp_id: Any, responses: m.Responses) -> list[Record]:
    """D1-3 按客户明细逐行四列 + 小计（``useD1DetailCustomer.recalcRow`` / ``buildSubtotal``，全部行、不受页面搜索影响）。"""
    from app.services.formula_hub.d1_extra_checks import customer_row

    raws = [r for r in m._json_array(responses, CUST_ROWS_KEY) if isinstance(r, dict)]
    if not raws:
        return []
    head = ITEM_LABELS[CUST_ROWS_KEY]
    out: list[Record] = []
    seen: set[str] = set()
    rows = [customer_row(r) for r in raws]
    for raw, row in zip(raws, rows):
        row_id = m._js_str(raw.get("rowId")).strip()
        if not row_id or row_id in seen:
            continue  # 无主键或重复 ⇒ 键不唯一，不记（小计照常含这一行）
        seen.add(row_id)
        name = m._js_str(raw.get("customerName")).strip() or "未命名客户"
        for field, page_field, label, rule, parts in _CUST_FIELDS:
            inputs = [{"kind": "WP_ROW", "key": f"{part_label}（{sign}）", "value": round(row[pf], 2),
                       "source_ref": _wp_ref(wp_id, CUST_ROWS_KEY, row_id, ref) if ref else None}
                      for pf, part_label, sign, ref in parts]
            out.append((_wp_ref(wp_id, CUST_ROWS_KEY, row_id, field), round(row[page_field], 2), inputs,
                        f"{head} · {name} · {label}", rule))
    for field, page_field, label, _rule, _parts in _CUST_FIELDS:
        total = 0.0
        for row in rows:
            total = total + row[page_field]
        out.append((_wp_ref(wp_id, CUST_ROWS_KEY, AGGREGATE_ROW, field), round(total, 2),
                    [{"kind": "WP_ROW", "key": f"{len(rows)} 行{label}合计", "value": round(total, 2), "source_ref": None}],
                    f"{head} · 小计 · {label}", f"Σ 各客户行{label}"))
    return out


def all_records(wp_id: Any, responses: m.Responses, seeds: Mapping[str, Mapping[str, Any]],
                groups: list[Mapping[str, Any]]) -> list[Record]:
    return (detail_records(wp_id, responses, seeds) + adjudication_records(wp_id, responses, groups)
            + summary_records(wp_id, responses) + detail_total_records(wp_id, responses)
            + customer_records(wp_id, responses))


async def save(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, responses: m.Responses,
               triggered_by: uuid.UUID | None) -> int:
    """取本次四表种子来源与已审批分录组，组记录后批量写入；失败只记日志（来源记录不影响关联写入）。"""
    from types import SimpleNamespace

    from app.core.config import settings
    from app.services.formula_hub import d1_adjustment_bringin as bringin
    from app.services.formula_hub.value_provenance import (
        _create_run, _existing, build_record, prune_wp_values, upsert_values, wp_value_key,
    )
    from app.services.formula_provenance import definition_identity

    try:
        async with db.begin_nested():
            seeds: dict[str, Any] = {}
            if settings.D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED and settings.D_CYCLE_DETAIL_SEED_ENABLED:
                from app.services.d_cycle_extraction.d1_detail_seed import seed_sources

                seeds = await seed_sources(SimpleNamespace(db=db, project_id=project_id, year=year, wp_id=wp_id))
            records = all_records(wp_id, responses, seeds, await bringin.load_approved_groups(db, project_id, year))
            # 本次不再产生的旧记录（调整撤回 / 明细删行 / 金额变 0）一并删掉，来源清单与表上一致
            await prune_wp_values(db, project_id, year, [
                wp_value_key(wp_id, item) + ":" for item in (m.ADJ_ROWS_KEY, m.CAT_ROWS_KEY, BD_INDIVIDUAL_KEY,
                                                             BD_PORTFOLIO_KEY, *PRUNE_EXTRA_ITEMS)], {r[0] for r in records})
            if not records:
                return 0
            prior = await _existing(db, project_id, year, [r[0] for r in records])
            run_id = await _create_run(db, project_id, year, "wp", "table_linkage", triggered_by,
                                       {"wp_code": "D1", "values": len(records)})
            built = [build_record(
                key, key.rsplit(":", 1)[-1], value, inputs, prior.get(key), run_id=run_id, computed_by=triggered_by,
                domain="wp", identity=definition_identity(
                    version=1, layer="system", kind="wp_linkage", source_id="wp_table_linkage:D1",
                    snapshot={"wp_code": "D1", "label": label, "rule": rule},
                ),
            ) for key, value, inputs, label, rule in records]
            return await upsert_values(db, project_id, year, run_id, built)
    except Exception as exc:  # noqa: BLE001
        logger.warning("D1 来源记录失败: %s", exc)
        return 0
