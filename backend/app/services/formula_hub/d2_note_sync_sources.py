"""D2 → 附注 八、5（国企）/ 五、5（上市）离屏同步各格的来源（spec formula-hub-data-chain-closure §8.10）。

附注的账龄、分类、单项明细、变动、转回、核销、前五名各表由底稿披露表离屏同步写进 ``sub_table_data``，没有附注
公式来源信封，公式管理原先追到「底稿披露表同步」就断了。这里按披露表同一口径（``useD2DisclosureNote`` 的取数 +
``d2DisclosureDerive`` 的派生）算出每格应有的值并记来源：

* 键 ``wp:{wp_id}:note-sync:{附注表名}|{行名}:{列}``，``note_cell_sources.diagnose_cell`` 按投影格的表名 / 行名 / 列
  找回这条记录（``sync_origin``），当前值与它比对；
* 上游指向 D2-2 账龄段、D2-1 分类审定、D2-3 小计 / 变动列这些已记录的值键，可以一路追到试算表；
* 披露表手工覆盖的格记「披露表手工覆盖」，用户在披露表自己录的明细行记「披露表录入」；
* 只记金额列；比例、损失率这类由金额派生的百分比列不记。

只依赖底稿条目，不读附注：关联在「附注从底稿披露表刷新」之前跑，附注此刻可能还是上次同步的值。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import d2_adjudication as m
from app.services.formula_hub.d2_note_main import AREA_LABELS

SECTIONS = {"soe": "八、5", "listed": "五、5"}
TOTAL = "合 计"
#: 与前端 ``D2_TABLE_NAMES`` 逐字一致（表名即 ``sub_table_data`` 的键）
TABLES: dict[str, dict[str, str]] = {
    "soe": {
        "aging": "（1）按账龄披露应收账款",
        "class_end": "（2）按坏账准备计提方法分类披露应收账款",
        "class_prior": "（2）按坏账准备计提方法分类披露应收账款（续：期初数）",
        "individual_end": "期末单项计提坏账准备的应收账款",
        "movement": "（3）本期计提、收回或转回的坏账准备情况",
        "reversal": "收回或转回的坏账准备",
        "writeoff": "（4）本期实际核销的应收账款",
        "top5": "（5）按欠款方归集的期末余额前五名的应收账款",
    },
    "listed": {
        "aging": "按账龄披露",
        "class_end": "按坏账计提方法分类披露",
        "class_prior": "按坏账计提方法分类披露（续：上年年末余额）",
        "individual_end": "按单项计提坏账准备的应收账款",
        "individual_prior": "按单项计提坏账准备的应收账款（续：上年年末余额）",
        "movement": "本期计提、收回或转回的坏账准备情况",
        "reversal": "转回或收回金额重要的坏账准备",
        "writeoff_amount": "本期实际核销的应收账款情况",
        "writeoff": "重要的应收账款核销情况（逐项披露）",
        "top5": "按欠款方归集的应收账款和合同资产期末余额前五名单位情况",
    },
}
#: 账龄段 key → 披露口径（前端 ``DISCLOSURE_AGING_LABELS`` + 国企首档覆盖 ``SOE_AGING_OVERRIDES``）
AGING_LABELS = {"within1": "1年以内", "y1to2": "1至2年", "y2to3": "2至3年", "y3to4": "3至4年", "y4to5": "4至5年",
                "over1": "1年以上", "over3": "3年以上", "over5": "5年以上"}
SOE_WITHIN1 = "1年以内（含1年）"
#: (披露表类别 key, 行名, 审定表 rowKey)；坏账准备区 key 与类别 key 相同
CATEGORIES = (("individual", "按单项计提坏账准备", "individual"), ("aging", "按账龄组合计提坏账准备", "aging"),
              ("customerType", "按客户类型组合计提坏账准备", "customer-type"))
#: D2-3 小计行的变动列 → (值键分量, 名称, 国企变动表列, 覆盖键段)
MOVES = (("currentProvision", "current-provision", "本期计提", "provision_amount", "provision"),
         ("currentReversal", "current-reversal", "本期收回或转回", "reversal_amount", "reversal"),
         ("currentWriteOff", "current-writeoff", "本期核销", "writeoff_amount", "writeoff"))
PERIOD_NAMES = {"current": "期末", "prior": "期初"}

Record = tuple[str, float, list[dict[str, Any]], str, str]


def _key(wp_id: Any, item: str, row: str, field: str) -> str:
    from app.services.formula_hub.value_provenance import wp_value_key

    return wp_value_key(wp_id, item, row, field)


def sync_key(wp_id: Any, table: str, label: str, field: str) -> str:
    """附注投影格的来源键（``note_cell_sources.diagnose_cell`` 用同一函数查）。"""
    from app.services.formula_hub.value_provenance import note_sync_key

    return note_sync_key(wp_id, table, label, field)


def _atom(kind: str, key: str, value: Any, ref: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "key": key[:500], "value": round(value, 2) if isinstance(value, float) else value,
            "source_ref": ref}


def _json(raw: Any, default: Any) -> Any:
    if not isinstance(raw, str) or not raw:
        return default
    try:
        value = json.loads(raw)
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def _text(value: Any) -> str:
    return str(value if value is not None else "").strip()


def disclosure_aging_label(key: str, label: str, variant: str) -> str:
    if variant == "soe" and key == "within1":
        return SOE_WITHIN1
    return AGING_LABELS.get(key) or label or key


class _Builder:
    def __init__(self, wp_id: Any, variant: str, remarks: Mapping[str, Any]):
        self.wp_id, self.variant, self.remarks = wp_id, variant, remarks
        self.section = SECTIONS[variant]
        self.tables = TABLES[variant]
        self.overrides = _json(remarks.get(f"D2-disc-{variant}-overrides"), {})
        #: D2-3 有小计行才有 ``D2-bd`` 值记录（d2_value_sources / movement_records）；没有时上游不给可追的键
        self.has_bd = any(_fixed_rows(remarks).values())
        self.out: list[Record] = []

    def ref(self, item: str, row: str, field: str) -> str | None:
        if item == "D2-bd" and not self.has_bd:
            return None
        return _key(self.wp_id, item, row, field)

    def override(self, *cell_keys: str) -> float | None:
        for cell_key in cell_keys:
            value = self.overrides.get(cell_key)
            if value is not None:
                return m.parse_num(value)
        return None

    def add(self, table: str, row: str, field: str, value: float, inputs: list[dict[str, Any]], rule: str,
            column: str) -> str:
        key = sync_key(self.wp_id, self.tables[table], row, field)
        self.out.append((key, round(value, 2), inputs,
                         f"附注 {self.section} · {self.tables[table]} · {row} · {column}", rule))
        return key

    def add_auto(self, table: str, row: str, field: str, auto: float, inputs: list[dict[str, Any]], rule: str,
                 column: str, *cell_keys: str) -> tuple[str, float]:
        """有披露表手工覆盖 ⇒ 记覆盖值（附带自动取数时的值作说明）；否则记自动值。"""
        manual = self.override(*cell_keys) if cell_keys else None
        if manual is not None:
            hint = _atom("HINT", f"披露表手工覆盖了这一格（自动取数为 {auto:,.2f}）", None)
            return self.add(table, row, field, manual, [_atom("MANUAL", "披露表手工覆盖", manual), hint],
                            "披露表手工覆盖", column), manual
        return self.add(table, row, field, auto, inputs, rule, column), auto


def _fixed_rows(remarks: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for area, item in m.BD_KEYS.items():
        fixed = next((r for r in m._array(remarks.get(item)) if m._truthy(r.get("isFixed"))), None)
        out[area] = fixed or {}
    return out


def movement_records(wp_id: Any, remarks: Mapping[str, Any]) -> list[Record]:
    """D2-3 各区小计行的本期计提 / 转回 / 核销（附注变动表的上游；期初 / 期末审定已由 d2_value_sources 记录）。"""
    fixed = _fixed_rows(remarks)
    if not any(fixed.values()):
        return []
    out: list[Record] = []
    for area, label in AREA_LABELS.items():
        for field, component, name, _col, _seg in MOVES:
            value = round(m.parse_num(fixed[area].get(field)), 2)
            out.append((_key(wp_id, "D2-bd", area, component), value,
                        [_atom("WP_ROW", f"D2-3 坏账准备明细表 · {label}小计行 · {name}", value)],
                        f"D2-3 坏账准备 · {label}小计 · {name}", f"D2-3 小计行{name}"))
    return out


def _add_total(b: _Builder, table: str, field: str, parts: list[tuple[dict[str, Any], float]], column: str) -> None:
    """合计行：按未取整的各行值相加（与前端先求和、同步时再按分取整同序）。"""
    total = 0.0
    for _atom_, raw in parts:
        total += raw
    b.add(table, TOTAL, field, total, [a for a, _raw in parts], "合计 = 各行之和", column)


def _aging(b: _Builder, rows: list[dict[str, Any]], segments: list[tuple[str, str]],
           provision: Mapping[str, Any]) -> None:
    sums = {"end": 0.0, "prior": 0.0}
    seg_keys: dict[str, list[dict[str, Any]]] = {"end": [], "prior": []}
    for key, label in segments:
        row = disclosure_aging_label(key, label, b.variant)
        for period, nested, field, name in (("end", "agingAudited", "end_amount", "期末审定"),
                                            ("prior", "agingPrior", "prior_amount", "期初审定")):
            auto = 0.0
            for r in rows:
                box = r.get(nested)
                auto += m.parse_num(box.get(key)) if isinstance(box, dict) else 0.0
            src = b.ref(m.DETAIL_ITEM, f"aging-{key}", nested)
            k, value = b.add_auto("aging", row, field, auto, [_atom("WP_ROW", f"D2-2 明细表 · 账龄 {label} · {name}", round(auto, 2), src)],
                                  f"D2-2 各行{name}账龄「{label}」之和", "期末余额" if period == "end" else "期初余额",
                                  f"aging:{period}:{key}")
            sums[period] += value
            seg_keys[period].append(_atom("WP_ROW", f"{row}", round(value, 2), k))
    for period, field, prefix, column in (("end", "end_amount", "current", "期末余额"),
                                          ("prior", "prior_amount", "prior", "期初余额")):
        sub = b.add("aging", "小 计", field, sums[period], seg_keys[period], "小计 = 各账龄段之和", column)
        bd_inputs = [_atom("WP_ROW", f"D2-3 坏账准备 · {label}小计 · {PERIOD_NAMES[prefix]}审定",
                           round(provision[area][prefix], 2), b.ref("D2-bd", area, f"{prefix}-aud"))
                     for area, label in AREA_LABELS.items()]
        bd_key, bd = b.add_auto("aging", "减：坏账准备", field, provision["total"][prefix], bd_inputs,
                                "D2-3 三区小计行审定之和", column, f"aging:{period}:__badDebt")
        b.add("aging", TOTAL, field, sums[period] - bd, [
            _atom("WP_ROW", "小 计", round(sums[period], 2), sub), _atom("WP_ROW", "减：坏账准备", round(bd, 2), bd_key),
        ], "合计 = 小计 − 坏账准备", column)


def _classes(b: _Builder, model: Mapping[str, Any]) -> None:
    by_row = {c["rowKey"]: c for c in model["classes"]}
    for period, table, column in (("current", "class_end", "期末"), ("prior", "class_prior", "期初")):
        totals: dict[str, list[tuple[dict[str, Any], float]]] = {"book_amount": [], "provision": [], "carrying_value": []}
        for cat, label, row_key in CATEGORIES:
            name = PERIOD_NAMES[period]
            book_key, book = b.add_auto(
                table, label, "book_amount", by_row[row_key][period]["audited"],
                [_atom("WP_ROW", f"D2-1 审定表 · {by_row[row_key]['label']} · {name}审定",
                       round(by_row[row_key][period]["audited"], 2), b.ref("D2-adj", row_key, f"{period}-aud"))],
                f"D2-1 审定表{name}审定", f"{column}账面余额",
                f"classWide:{period}:{cat}:book", f"soeClass:{period}:{cat}:book")
            prov_key, prov = b.add_auto(
                table, label, "provision", model["provision"][cat][period],
                [_atom("WP_ROW", f"D2-3 坏账准备 · {AREA_LABELS[cat]}小计 · {name}审定",
                       round(model["provision"][cat][period], 2), b.ref("D2-bd", cat, f"{period}-aud"))],
                f"D2-3 小计行{name}审定", f"{column}坏账准备",
                f"classWide:{period}:{cat}:prov", f"soeClass:{period}:{cat}:prov")
            carry_key = b.add(table, label, "carrying_value", book - prov, [
                _atom("WP_ROW", "账面余额", round(book, 2), book_key), _atom("WP_ROW", "坏账准备", round(prov, 2), prov_key),
            ], "账面价值 = 账面余额 − 坏账准备", f"{column}账面价值")
            for field, k, v in (("book_amount", book_key, book), ("provision", prov_key, prov),
                                ("carrying_value", carry_key, book - prov)):
                totals[field].append((_atom("WP_ROW", label, round(v, 2), k), v))
        for field, name in (("book_amount", "账面余额"), ("provision", "坏账准备"), ("carrying_value", "账面价值")):
            _add_total(b, table, field, totals[field], f"{column}{name}")


def _movement(b: _Builder, remarks: Mapping[str, Any], provision: Mapping[str, Any]) -> None:
    fixed = _fixed_rows(remarks)
    if b.variant == "soe":
        cols = [("prior_amount", "prior", "期初余额", "prior-aud", "priorAudited")]
        cols += [(col, seg, name, component, field) for field, component, name, col, seg in MOVES]
        cols.append(("end_amount", "end", "期末余额", "current-aud", "currentAudited"))
        totals: dict[str, list[tuple[dict[str, Any], float]]] = {c[0]: [] for c in cols}
        for cat, label, _rk in CATEGORIES:
            for col, seg, name, component, field in cols:
                auto = m.parse_num(fixed[cat].get(field))
                k, value = b.add_auto("movement", label, col, auto, [_atom(
                    "WP_ROW", f"D2-3 坏账准备 · {AREA_LABELS[cat]}小计 · {name}", round(auto, 2),
                    b.ref("D2-bd", cat, component))], f"D2-3 {AREA_LABELS[cat]}小计行{name}", name,
                    f"movementCat:{seg}:{cat}")
                totals[col].append((_atom("WP_ROW", label, round(value, 2), k), value))
        for col, _seg, name, _c, _f in cols:
            _add_total(b, "movement", col, totals[col], name)
        return
    sums = {field: sum(m.parse_num(fixed[a].get(field)) for a in AREA_LABELS) for field in
            ("priorAudited", "currentProvision", "currentReversal", "currentWriteOff",
             "currentOtherIncrease", "currentOtherDecrease")}

    def areas(component: str, name: str) -> list[dict[str, Any]]:
        field = next(f for f, comp, _n, _c, _s in MOVES if comp == component)
        return [_atom("WP_ROW", f"D2-3 坏账准备 · {label}小计 · {name}", round(m.parse_num(fixed[a].get(field)), 2),
                      b.ref("D2-bd", a, component)) for a, label in AREA_LABELS.items()]

    # 上年年末余额：账龄表「减：坏账准备」期初（含覆盖）非 0 时取它，否则 D2-3 期初审定合计（源模板 B117=C19）
    aging_bd = b.override("aging:prior:__badDebt")
    aging_bd = provision["total"]["prior"] if aging_bd is None else aging_bd
    prior_auto = aging_bd if aging_bd != 0 else sums["priorAudited"]
    prior_inputs = [_atom("WP_ROW", "账龄表 · 减：坏账准备 · 期初余额", round(aging_bd, 2),
                          sync_key(b.wp_id, b.tables["aging"], "减：坏账准备", "prior_amount"))]
    rows_def = (
        ("上年年末余额", "priorBalance", prior_auto, prior_inputs, "= 账龄表「减：坏账准备」期初余额"),
        ("本期计提", "provision", sums["currentProvision"], areas("current-provision", "本期计提"), "D2-3 本期计提合计"),
        ("本期收回或转回", "reversal", sums["currentReversal"], areas("current-reversal", "本期收回或转回"), "D2-3 本期转回合计"),
        ("本期核销", "writeOff", sums["currentWriteOff"], areas("current-writeoff", "本期核销"), "D2-3 本期核销合计"),
        ("本期转销", "transfer", 0.0, [_atom("HINT", "D2-3 没有转销列，取 0（需要时在披露表覆盖）", None)], "取 0"),
        ("其他", "other", sums["currentOtherIncrease"] - sums["currentOtherDecrease"],
         [_atom("WP_ROW", "D2-3 其他增加合计", round(sums["currentOtherIncrease"], 2)),
          _atom("WP_ROW", "D2-3 其他减少合计", round(sums["currentOtherDecrease"], 2))], "其他增加 − 其他减少"),
    )
    values: dict[str, tuple[str, float]] = {}
    for row, cell, auto, inputs, rule in rows_def:
        values[cell] = b.add_auto("movement", row, "amount", auto, inputs, rule, "金额", f"movement:{cell}")
    signs = {"priorBalance": 1, "provision": 1, "reversal": -1, "writeOff": -1, "transfer": -1, "other": 1}
    end = sum(signs[c] * v for c, (_k, v) in values.items())
    b.add("movement", "期末余额", "amount", end, [_atom("WP_ROW", cell, round(v, 2), k) for cell, (k, v) in values.items()],
          "期末余额 = 期初 + 计提 − 转回 − 核销 − 转销 + 其他", "金额")


def _list_rows(b: _Builder, table: str, rows: list[dict[str, Any]], fields: tuple[tuple[str, str, str], ...],
               manual: bool, source: str, upstream: Any = None) -> None:
    """逐项明细表：每行各金额列 + 合计。``fields`` = (附注列, 行内取值键, 列名)；``upstream(row, value_key)`` 给派生行的上游。"""
    sums: dict[str, list[tuple[dict[str, Any], float]]] = {f[0]: [] for f in fields}
    seen: set[str] = set()
    for r in rows:
        label = _text(r.get("_label"))
        if label in seen:
            continue  # 同名行在附注里按行名定位不到第二行；只记第一行
        if all(abs(m.parse_num(r.get(vk))) < m.TOLERANCE for _c, vk, _n in fields):
            continue  # 金额全为 0 的明细行同步时不进附注（安徽单项计提 70 户进附注 46 户），不记来源
        seen.add(label)
        for col, value_key, name in fields:
            value = m.parse_num(r.get(value_key))
            inputs = ([_atom("MANUAL", f"披露表录入 · {label or '（未命名）'}", round(value, 2))] if manual
                      else (upstream(r, value_key) if upstream else [_atom("WP_ROW", f"{source} · {label}", round(value, 2))]))
            k = b.add(table, label, col, value, inputs, "披露表录入" if manual else f"取自 {source}", name)
            sums[col].append((_atom("WP_ROW", label, round(value, 2), k), value))
    for col, _vk, name in fields:
        _add_total(b, table, col, sums[col], name)


def _individual(b: _Builder, remarks: Mapping[str, Any], detail: list[dict[str, Any]]) -> None:
    user = [r for r in _json(remarks.get(f"D2-disc-{b.variant}-individual-rows"), []) if isinstance(r, dict)]
    balances: dict[str, list[dict[str, Any]]] = {}
    for r in detail:
        name = _text(r.get("customerName"))
        cls = _text(r.get("creditRiskClassification") or r.get("AI"))
        if name and cls == "单项计提":
            balances.setdefault(name, []).append(r)
    if user:
        rows = [{**r, "_label": _text(r.get("name"))} for r in user]
    else:
        rows = []
        for r in m._array(remarks.get(m.BD_KEYS["individual"])):
            if not (m._truthy(r.get("isSubRow")) and _text(r.get("label"))):
                continue
            name = _text(r.get("label"))
            hits = balances.get(name, [])
            rows.append({"_label": name, "provision": m.parse_num(r.get("currentAudited")),
                         "priorProvision": m.parse_num(r.get("priorAudited")),
                         "endAmount": sum(m.parse_num(h.get("currentAudited")) for h in hits),
                         "priorAmount": sum(m.parse_num(h.get("priorAudited")) for h in hits)})

    def upstream(row: Mapping[str, Any], value_key: str) -> list[dict[str, Any]]:
        name, value = row["_label"], m.parse_num(row.get(value_key))
        if value_key in ("provision", "priorProvision"):
            period = "期末审定" if value_key == "provision" else "期初审定"
            return [_atom("WP_ROW", f"D2-3 坏账准备 · 单项计提 · {name} · {period}", round(value, 2))]
        field = "currentAudited" if value_key == "endAmount" else "priorAudited"
        hits = balances.get(name, [])
        if not hits:
            return [_atom("HINT", f"D2-2 没有「{name}」的单项计提明细行，账面余额为 0（需在 D2-2 填信用风险组合方式或在披露表录入）", None)]
        return [_atom("WP_ROW", f"D2-2 · {name} · {'期末审定' if field == 'currentAudited' else '期初审定'}",
                      round(m.parse_num(h.get(field)), 2)) for h in hits]

    source = "D2-3 单项计提子行 + D2-2 同名单项明细"
    if b.variant == "soe":
        _list_rows(b, "individual_end", rows, (("end_amount", "endAmount", "期末账面余额"), ("provision", "provision", "期末坏账准备")),
                   bool(user), source, upstream)
    else:
        _list_rows(b, "individual_end", rows, (("book_amount", "endAmount", "期末账面余额"), ("provision", "provision", "期末坏账准备")),
                   bool(user), source, upstream)
        _list_rows(b, "individual_prior", rows, (("book_amount", "priorAmount", "上年年末账面余额"),
                                                  ("provision", "priorProvision", "上年年末坏账准备")), bool(user), source, upstream)


def _top5(b: _Builder, remarks: Mapping[str, Any], detail: list[dict[str, Any]]) -> None:
    user = [r for r in _json(remarks.get(f"D2-disc-{b.variant}-top5-rows"), []) if isinstance(r, dict)]
    fields = (("ar_amount", "arAmount", "应收账款期末余额"), ("provision", "provision", "坏账准备期末余额"))
    if user:
        _list_rows(b, "top5", [{**r, "_label": _text(r.get("companyName"))} for r in user], fields, True, "")
        return
    top10 = [r for r in m._array(remarks.get("D2-analysis-top10")) if _text(r.get("customerName"))]
    if top10:
        ranked = sorted(top10, key=lambda r: -m.parse_num(r.get("endBalance")))[:5]
        rows = [{"_label": _text(r.get("customerName")), "arAmount": m.parse_num(r.get("endBalance")), "provision": 0.0}
                for r in ranked]
        _list_rows(b, "top5", rows, fields, False, "D2-5 分析表 · 期末前十名")
        return
    balances: dict[str, list[dict[str, Any]]] = {}
    for r in detail:
        name = _text(r.get("customerName"))
        if name:
            balances.setdefault(name, []).append(r)
    provisions: dict[str, float] = {}
    for r in m._array(remarks.get(m.BD_KEYS["individual"])):
        if m._truthy(r.get("isSubRow")) and _text(r.get("label")):
            provisions[_text(r.get("label"))] = provisions.get(_text(r.get("label")), 0.0) + m.parse_num(r.get("currentAudited"))
    totals = {n: sum(m.parse_num(h.get("currentAudited")) for h in hits) for n, hits in balances.items()}
    ranked_names = sorted((n for n, v in totals.items() if v != 0), key=lambda n: (-totals[n], n))[:5]
    rows = [{"_label": n, "arAmount": totals[n], "provision": provisions.get(n, 0.0)} for n in ranked_names]

    def upstream(row: Mapping[str, Any], value_key: str) -> list[dict[str, Any]]:
        name = row["_label"]
        if value_key == "provision":
            if name in provisions:
                return [_atom("WP_ROW", f"D2-3 坏账准备 · 单项计提 · {name} · 期末审定", round(provisions[name], 2))]
            return [_atom("HINT", f"「{name}」按组合计提，没有逐户坏账准备，取 0（需在披露表录入）", None)]
        return [_atom("WP_ROW", f"D2-2 · {name} · 期末审定", round(m.parse_num(h.get("currentAudited")), 2))
                for h in balances[name]] + [_atom("HINT", "D2-5 前十名没有录入，按 D2-2 客户期末审定取前 5 名", None)]

    _list_rows(b, "top5", rows, fields, False, "D2-2 明细表", upstream)


def _detail_lists(b: _Builder, remarks: Mapping[str, Any], provision_writeoff: float) -> None:
    """转回、核销明细：披露表录入优先，否则取 D2-11（核销检查表）。"""
    for table, user_key, source_item, source, fields in (
        ("reversal", "reversal-rows", "D2-writeoff-reversal-rows", "D2-11 转回明细", (("amount", "amount", "转回或收回金额"),)),
        ("writeoff", "writeoff-rows", "D2-writeoff-writeoff-rows", "D2-11 核销明细", (("amount", "amount", "核销金额"),)),
    ):
        user = [r for r in _json(remarks.get(f"D2-disc-{b.variant}-{user_key}"), []) if isinstance(r, dict)]
        if user:
            _list_rows(b, table, [{**r, "_label": _text(r.get("companyName"))} for r in user], fields, True, "")
            continue
        rows = [{"_label": _text(r.get("debtorName")), "amount": m.parse_num(r.get("amount"))}
                for r in m._array(remarks.get(source_item)) if _text(r.get("debtorName")) or m.parse_num(r.get("amount"))]
        _list_rows(b, table, rows, fields, False, source)
    if b.variant == "listed":
        b.add_auto("writeoff_amount", "实际核销的应收账款", "amount", provision_writeoff,
                   [_atom("WP_ROW", "D2-3 本期核销合计", round(provision_writeoff, 2))], "D2-3 本期核销合计", "金额",
                   "writeoff:amount")


async def prune_stale(db, project_id: Any, year: int, wp_id: Any, keep: set[str]) -> int:
    """删掉本底稿不再产生的 note-sync 记录（客户改名、明细删行、金额变 0 后旧行留在来源清单里）；失败只记日志。"""
    import logging

    import sqlalchemy as sa

    from app.models.formula_value_models import FormulaValueProvenance as P
    from app.services.formula_hub.value_provenance import note_sync_key

    prefix = note_sync_key(wp_id, "", "", "x").split("|", 1)[0]  # wp:{wp}:note-sync:
    try:
        async with db.begin_nested():
            stale = [k for k in (await db.execute(sa.select(P.value_key).where(
                P.project_id == project_id, P.year == year, P.domain == "wp", P.value_key.like(f"{prefix}%"),
            ))).scalars().all() if k not in keep]
            for start in range(0, len(stale), 500):
                await db.execute(sa.delete(P).where(
                    P.project_id == project_id, P.year == year, P.domain == "wp",
                    P.value_key.in_(stale[start:start + 500])))
            return len(stale)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("D2 附注同步来源清理失败: %s", exc)
        return 0


def note_sync_records(wp_id: Any, variant: str, remarks: Mapping[str, Any],
                      segments: list[tuple[str, str]]) -> list[Record]:
    """离屏同步到附注各金额格的来源记录；``variant`` 不是 soe / listed 时不记。"""
    if variant not in SECTIONS:
        return []
    model = m.totals_from_remarks(remarks)
    detail = [r for r in m._array(remarks.get(m.DETAIL_ITEM)) if isinstance(r, dict)]
    b = _Builder(wp_id, variant, remarks)
    if segments:
        _aging(b, detail, segments, model["provision"])
    _classes(b, model)
    _movement(b, remarks, model["provision"])
    _individual(b, remarks, detail)
    _top5(b, remarks, detail)
    writeoff = sum(m.parse_num(f.get("currentWriteOff")) for f in _fixed_rows(remarks).values())
    _detail_lists(b, remarks, writeoff)
    return b.out
