"""D2 → 附注 八、5（国企）/ 五、5（上市）离屏同步各格的来源（spec formula-hub-data-chain-closure §8.10 / §8.11）。

附注的账龄、分类、组合分表、单项明细、变动、转回、核销、前五名、终止确认、继续涉入各表由底稿披露表离屏同步写进
``sub_table_data``，没有附注公式来源信封。这里按披露表同一口径（``useD2DisclosureNote`` 取数 + ``d2DisclosureDerive``
派生 + ``buildD2SyncPayload`` 成表）算出每格应有的值并记来源：

* 键 ``wp:{wp_id}:note-sync:{附注表名}|{行名}:{列}``（同表同名的第 n 行记 ``行名#n``，n 只数同步后留在附注里的行），
  ``note_cell_sources.diagnose_cell`` 按投影格的表名 / 行名 / 列找回这条记录（``sync_origin``），当前值与它比对；
* 上游指向 D2-2 账龄段、D2-1 分类审定、D2-3 小计 / 变动列这些已记录的值键，可以一路追到试算表；
* 披露表手工覆盖的格记「披露表手工覆盖」，用户在披露表自己录的行记「披露表录入」；比例 / 损失率记由哪两格算出；
* 金额与比例列都记；文字列不记。前端 ``d2NoteSyncParity.spec.ts`` 走离屏同步真实路径生成夹具，
  ``test_d2_note_sync_parity.py`` 双向比对（每条来源对得上载荷格、载荷里每个数字格都有来源）。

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
        "other_portfolio": "采用余额百分比或其他组合方法计提坏账准备的应收账款",
        "movement": "（3）本期计提、收回或转回的坏账准备情况",
        "reversal": "收回或转回的坏账准备",
        "writeoff": "（4）本期实际核销的应收账款",
        "top5": "（5）按欠款方归集的期末余额前五名的应收账款",
        "derecognized": "（6）由金融资产转移而终止确认的应收账款",
        "continued": "（7）应收账款转移继续涉入形成的资产、负债的金额",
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
        "derecognized": "因金融资产转移而终止确认的应收账款情况",
        "continued": "转移应收账款且继续涉入形成的资产、负债的金额",
    },
}
PORTFOLIO_PREFIX = "组合计提项目："
SOE_PRIOR_SUFFIX = "（续：期初数）"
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
#: 账龄段：(key, 段名) 或 (key, 段名, 起始天数)；起始天数 < 366 的段多于一个时附注有「1年以内小计：」
Segment = tuple


def _key(wp_id: Any, item: str, row: str, field: str) -> str:
    from app.services.formula_hub.value_provenance import wp_value_key

    return wp_value_key(wp_id, item, row, field)


def sync_key(wp_id: Any, table: str, label: str, field: str) -> str:
    """附注投影格的来源键（``note_cell_sources.diagnose_cell`` 用同一函数查）。"""
    from app.services.formula_hub.value_provenance import note_sync_key

    return note_sync_key(wp_id, table, label, field)


def atom(kind: str, key: str, value: Any, ref: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "key": key[:500], "value": round(value, 2) if isinstance(value, float) else value,
            "source_ref": ref}


def load_json(raw: Any, default: Any) -> Any:
    if not isinstance(raw, str) or not raw:
        return default
    try:
        value = json.loads(raw)
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def text(value: Any) -> str:
    return str(value if value is not None else "").strip()


def rate(numerator: float, denominator: float) -> float:
    """前端 ``lossRateOf``：分母 0 → 0。"""
    return numerator / denominator * 100 if denominator != 0 else 0.0


def disclosure_aging_label(key: str, label: str, variant: str) -> str:
    if variant == "soe" and key == "within1":
        return SOE_WITHIN1
    return AGING_LABELS.get(key) or label or key


class Builder:
    def __init__(self, wp_id: Any, variant: str, remarks: Mapping[str, Any]):
        self.wp_id, self.variant, self.remarks = wp_id, variant, remarks
        self.section = SECTIONS[variant]
        self.tables = dict(TABLES[variant])
        self.overrides = load_json(remarks.get(f"D2-disc-{variant}-overrides"), {})
        #: D2-3 有小计行才有 ``D2-bd`` 值记录（d2_value_sources / movement_records）；没有时上游不给可追的键
        self.has_bd = any(fixed_rows(remarks).values())
        self.out: list[Record] = []

    def user_rows(self, name: str) -> list[dict[str, Any]]:
        return [r for r in load_json(self.remarks.get(f"D2-disc-{self.variant}-{name}"), []) if isinstance(r, dict)]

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
            column: str, *, digits: int = 2) -> str:
        name = self.tables.get(table, table)
        key = sync_key(self.wp_id, name, row, field)
        self.out.append((key, round(value, digits), inputs, f"附注 {self.section} · {name} · {row} · {column}", rule))
        return key

    def add_rate(self, table: str, row: str, field: str, num: tuple[str, float], den: tuple[str, float],
                 column: str, rule: str) -> None:
        """百分比格：由同一行（或合计）的两格算出，上游指向那两格。"""
        value = rate(num[1], den[1])
        self.add(table, row, field, value, [atom("DERIVED", "分子", round(num[1], 2), num[0]),
                                             atom("DERIVED", "分母", round(den[1], 2), den[0])],
                 rule, column, digits=6)

    def resolve(self, auto: float, inputs: list[dict[str, Any]], rule: str,
                *cell_keys: str) -> tuple[float, list[dict[str, Any]], str]:
        """有披露表手工覆盖 ⇒ 覆盖值（附带自动取数时的值作说明）；否则自动值。"""
        manual = self.override(*cell_keys) if cell_keys else None
        if manual is None:
            return auto, inputs, rule
        hint = atom("HINT", f"披露表手工覆盖了这一格（自动取数为 {auto:,.2f}）；在 D2 披露表点 ↩ 恢复自动取数", None)
        return manual, [atom("MANUAL", "披露表手工覆盖", manual), hint], "披露表手工覆盖"

    def add_auto(self, table: str, row: str, field: str, auto: float, inputs: list[dict[str, Any]], rule: str,
                 column: str, *cell_keys: str) -> tuple[str, float]:
        value, ins, rul = self.resolve(auto, inputs, rule, *cell_keys)
        return self.add(table, row, field, value, ins, rul, column), value


def fixed_rows(remarks: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for area, item in m.BD_KEYS.items():
        fixed = next((r for r in m._array(remarks.get(item)) if m._truthy(r.get("isFixed"))), None)
        out[area] = fixed or {}
    return out


def movement_records(wp_id: Any, remarks: Mapping[str, Any]) -> list[Record]:
    """D2-3 各区小计行的本期计提 / 转回 / 核销（附注变动表的上游；期初 / 期末审定已由 d2_value_sources 记录）。"""
    fixed = fixed_rows(remarks)
    if not any(fixed.values()):
        return []
    out: list[Record] = []
    for area, label in AREA_LABELS.items():
        for field, component, name, _col, _seg in MOVES:
            value = round(m.parse_num(fixed[area].get(field)), 2)
            out.append((_key(wp_id, "D2-bd", area, component), value,
                        [atom("WP_ROW", f"D2-3 坏账准备明细表 · {label}小计行 · {name}", value)],
                        f"D2-3 坏账准备 · {label}小计 · {name}", f"D2-3 小计行{name}"))
    return out


def add_total(b: Builder, table: str, field: str, parts: list[tuple[dict[str, Any], float]], column: str,
              row: str = TOTAL) -> tuple[str, float]:
    """合计行：按未取整的各行值相加（与前端先求和、同步时再按分取整同序）。"""
    total = 0.0
    for _atom, raw in parts:
        total += raw
    return b.add(table, row, field, total, [a for a, _raw in parts], "合计 = 各行之和", column), total


def _aging(b: Builder, rows: list[dict[str, Any]], segments: list[Segment], provision: Mapping[str, Any]) -> None:
    sums = {"end": 0.0, "prior": 0.0}
    seg_keys: dict[str, list[tuple[dict[str, Any], float]]] = {"end": [], "prior": []}
    within1: dict[str, list[tuple[dict[str, Any], float]]] = {"end": [], "prior": []}
    for seg in segments:
        key, label = seg[0], seg[1]
        row = disclosure_aging_label(key, label, b.variant)
        for period, nested, field, name in (("end", "agingAudited", "end_amount", "期末审定"),
                                            ("prior", "agingPrior", "prior_amount", "期初审定")):
            auto = 0.0
            for r in rows:
                box = r.get(nested)
                auto += m.parse_num(box.get(key)) if isinstance(box, dict) else 0.0
            src = b.ref(m.DETAIL_ITEM, f"aging-{key}", nested)
            k, value = b.add_auto("aging", row, field, auto,
                                  [atom("WP_ROW", f"D2-2 明细表 · 账龄 {label} · {name}", round(auto, 2), src)],
                                  f"D2-2 各行{name}账龄「{label}」之和", "期末余额" if period == "end" else "期初余额",
                                  f"aging:{period}:{key}")
            sums[period] += value
            seg_keys[period].append((atom("WP_ROW", row, round(value, 2), k), value))
            if len(seg) > 2 and seg[2] is not None and seg[2] < 366:
                within1[period].append((atom("WP_ROW", row, round(value, 2), k), value))
    for period, field, prefix, column in (("end", "end_amount", "current", "期末余额"),
                                          ("prior", "prior_amount", "prior", "期初余额")):
        if len(within1[period]) > 1:
            add_total(b, "aging", field, within1[period], column, row="1年以内小计：")
        sub, _sub_value = add_total(b, "aging", field, seg_keys[period], column, row="小 计")
        bd_inputs = [atom("WP_ROW", f"D2-3 坏账准备 · {label}小计 · {PERIOD_NAMES[prefix]}审定",
                          round(provision[area][prefix], 2), b.ref("D2-bd", area, f"{prefix}-aud"))
                     for area, label in AREA_LABELS.items()]
        bd_key, bd = b.add_auto("aging", "减：坏账准备", field, provision["total"][prefix], bd_inputs,
                                "D2-3 三区小计行审定之和", column, f"aging:{period}:__badDebt")
        b.add("aging", TOTAL, field, sums[period] - bd, [
            atom("WP_ROW", "小 计", round(sums[period], 2), sub), atom("WP_ROW", "减：坏账准备", round(bd, 2), bd_key),
        ], "合计 = 小计 − 坏账准备", column)


def _class_sub_rows(b: Builder, cat: str, period: str) -> list[tuple[str, float, float, list, list]]:
    """分类表「其中：」子行：单项计提展开披露表录入的单项行，账龄组合后展开各组合分表（与前端 buildClassWideRows 同）。"""
    from app.services.formula_hub.d2_note_sync_lists import portfolio_groups

    out = []
    if cat == "individual":
        for r in b.user_rows("individual-rows"):
            book = m.parse_num(r.get("endAmount" if period == "current" else "priorAmount"))
            prov = m.parse_num(r.get("provision" if period == "current" else "priorProvision"))
            name = text(r.get("name")) or "（未命名）"
            note = [atom("MANUAL", f"披露表「单项计提明细」录入 · {name}", round(book, 2))]
            out.append((f"  其中：{name}", book, prov, note, [atom("MANUAL", f"披露表「单项计提明细」录入 · {name}", round(prov, 2))]))
    if cat == "aging":
        for g in portfolio_groups(b):
            book = sum(m.parse_num(r.get("endAmount" if period == "current" else "priorAmount")) for r in g["rows"])
            prov = sum(m.parse_num(r.get("provision" if period == "current" else "priorProvision")) for r in g["rows"])
            src = f"组合分表「{g['table']}」各账龄段之和"
            out.append((f"  其中：{g['name'] or '（未命名组合）'}", book, prov, [atom("WP_ROW", src, round(book, 2))],
                        [atom("WP_ROW", src, round(prov, 2))]))
    return out


def _classes(b: Builder, model: Mapping[str, Any]) -> None:
    by_row = {c["rowKey"]: c for c in model["classes"]}
    for period, table, column in (("current", "class_end", "期末"), ("prior", "class_prior", "期初")):
        from app.services.formula_hub.d2_note_sync_lists import row_identities

        name = PERIOD_NAMES[period]
        cands: list[dict[str, Any]] = []
        for cat, label, row_key in CATEGORIES:
            book = b.resolve(by_row[row_key][period]["audited"],
                             [atom("WP_ROW", f"D2-1 审定表 · {by_row[row_key]['label']} · {name}审定",
                                   round(by_row[row_key][period]["audited"], 2), b.ref("D2-adj", row_key, f"{period}-aud"))],
                             f"D2-1 审定表{name}审定", f"classWide:{period}:{cat}:book", f"soeClass:{period}:{cat}:book")
            prov = b.resolve(model["provision"][cat][period],
                             [atom("WP_ROW", f"D2-3 坏账准备 · {AREA_LABELS[cat]}小计 · {name}审定",
                                   round(model["provision"][cat][period], 2), b.ref("D2-bd", cat, f"{period}-aud"))],
                             f"D2-3 小计行{name}审定", f"classWide:{period}:{cat}:prov", f"soeClass:{period}:{cat}:prov")
            cands.append({"label": label, "book": book, "prov": prov, "cat": True})
            for sub_label, sub_book, sub_prov, book_in, prov_in in _class_sub_rows(b, cat, period):
                cands.append({"label": sub_label, "book": (sub_book, book_in, "披露表明细之和"),
                              "prov": (sub_prov, prov_in, "披露表明细之和"), "cat": False})
        total_book = sum(c["book"][0] for c in cands if c["cat"])
        total_prov = sum(c["prov"][0] for c in cands if c["cat"])
        rows: list[tuple[str, str, float, str, float, bool]] = []  # (行身份, 账面键, 账面, 坏账键, 坏账, 是否类别行)
        has_content = lambda c: abs(c["book"][0]) >= m.TOLERANCE or abs(c["prov"][0]) >= m.TOLERANCE  # noqa: E731
        for ident, c in row_identities(cands, has_content):
            bk = b.add(table, ident, "book_amount", c["book"][0], c["book"][1], c["book"][2], f"{column}账面余额")
            pk = b.add(table, ident, "provision", c["prov"][0], c["prov"][1], c["prov"][2], f"{column}坏账准备")
            rows.append((ident, bk, c["book"][0], pk, c["prov"][0], c["cat"]))
        cats = [r for r in rows if r[5]]
        total_book_key = b.add(table, TOTAL, "book_amount", total_book,
                               [atom("WP_ROW", r[0], round(r[2], 2), r[1]) for r in cats], "合计 = 各类别之和", f"{column}账面余额")
        total_prov_key = b.add(table, TOTAL, "provision", total_prov,
                               [atom("WP_ROW", r[0], round(r[4], 2), r[3]) for r in cats], "合计 = 各类别之和", f"{column}坏账准备")
        for label, book_key, book, prov_key, prov, _is_cat in rows:
            b.add(table, label, "carrying_value", book - prov, [
                atom("WP_ROW", "账面余额", round(book, 2), book_key), atom("WP_ROW", "坏账准备", round(prov, 2), prov_key),
            ], "账面价值 = 账面余额 − 坏账准备", f"{column}账面价值")
            b.add_rate(table, label, "ratio", (book_key, book), (total_book_key, total_book), f"{column}账面余额比例",
                       "比例 = 账面余额 ÷ 各类别账面余额合计 × 100")
            b.add_rate(table, label, "loss_rate", (prov_key, prov), (book_key, book), f"{column}预期信用损失率",
                       "预期信用损失率 = 坏账准备 ÷ 账面余额 × 100")
        b.add(table, TOTAL, "carrying_value", total_book - total_prov, [
            atom("WP_ROW", "账面余额合计", round(total_book, 2), total_book_key),
            atom("WP_ROW", "坏账准备合计", round(total_prov, 2), total_prov_key),
        ], "账面价值 = 账面余额 − 坏账准备", f"{column}账面价值")
        b.add(table, TOTAL, "ratio", 100.0, [atom("HINT", "合计行比例恒为 100", None)], "合计 = 100", f"{column}账面余额比例",
              digits=6)
        b.add_rate(table, TOTAL, "loss_rate", (total_prov_key, total_prov), (total_book_key, total_book),
                   f"{column}预期信用损失率", "预期信用损失率 = 坏账准备合计 ÷ 账面余额合计 × 100")


def _movement(b: Builder, remarks: Mapping[str, Any], provision: Mapping[str, Any]) -> None:
    fixed = fixed_rows(remarks)
    if b.variant == "soe":
        cols = [("prior_amount", "prior", "期初余额", "prior-aud", "priorAudited")]
        cols += [(col, seg, name, component, field) for field, component, name, col, seg in MOVES]
        cols.append(("end_amount", "end", "期末余额", "current-aud", "currentAudited"))
        totals: dict[str, list[tuple[dict[str, Any], float]]] = {c[0]: [] for c in cols}
        for cat, label, _rk in CATEGORIES:
            for col, seg, name, component, field in cols:
                auto = m.parse_num(fixed[cat].get(field))
                k, value = b.add_auto("movement", label, col, auto, [atom(
                    "WP_ROW", f"D2-3 坏账准备 · {AREA_LABELS[cat]}小计 · {name}", round(auto, 2),
                    b.ref("D2-bd", cat, component))], f"D2-3 {AREA_LABELS[cat]}小计行{name}", name,
                    f"movementCat:{seg}:{cat}")
                totals[col].append((atom("WP_ROW", label, round(value, 2), k), value))
        for col, _seg, name, _c, _f in cols:
            add_total(b, "movement", col, totals[col], name)
        return
    sums = {field: sum(m.parse_num(fixed[a].get(field)) for a in AREA_LABELS) for field in
            ("priorAudited", "currentProvision", "currentReversal", "currentWriteOff",
             "currentOtherIncrease", "currentOtherDecrease")}

    def areas(component: str, name: str) -> list[dict[str, Any]]:
        field = next(f for f, comp, _n, _c, _s in MOVES if comp == component)
        return [atom("WP_ROW", f"D2-3 坏账准备 · {label}小计 · {name}", round(m.parse_num(fixed[a].get(field)), 2),
                     b.ref("D2-bd", a, component)) for a, label in AREA_LABELS.items()]

    # 上年年末余额：账龄表「减：坏账准备」期初（含覆盖）非 0 时取它，否则 D2-3 期初审定合计（源模板 B117=C19）
    aging_bd = b.override("aging:prior:__badDebt")
    aging_bd = provision["total"]["prior"] if aging_bd is None else aging_bd
    prior_auto = aging_bd if aging_bd != 0 else sums["priorAudited"]
    prior_inputs = [atom("WP_ROW", "账龄表 · 减：坏账准备 · 期初余额", round(aging_bd, 2),
                         sync_key(b.wp_id, b.tables["aging"], "减：坏账准备", "prior_amount"))]
    rows_def = (
        ("上年年末余额", "priorBalance", prior_auto, prior_inputs, "= 账龄表「减：坏账准备」期初余额"),
        ("本期计提", "provision", sums["currentProvision"], areas("current-provision", "本期计提"), "D2-3 本期计提合计"),
        ("本期收回或转回", "reversal", sums["currentReversal"], areas("current-reversal", "本期收回或转回"), "D2-3 本期转回合计"),
        ("本期核销", "writeOff", sums["currentWriteOff"], areas("current-writeoff", "本期核销"), "D2-3 本期核销合计"),
        ("本期转销", "transfer", 0.0, [atom("HINT", "D2-3 没有转销列，取 0（需要时在披露表覆盖）", None)], "取 0"),
        ("其他", "other", sums["currentOtherIncrease"] - sums["currentOtherDecrease"],
         [atom("WP_ROW", "D2-3 其他增加合计", round(sums["currentOtherIncrease"], 2)),
          atom("WP_ROW", "D2-3 其他减少合计", round(sums["currentOtherDecrease"], 2))], "其他增加 − 其他减少"),
    )
    values: dict[str, tuple[str, float]] = {}
    for row, cell, auto, inputs, rule in rows_def:
        values[cell] = b.add_auto("movement", row, "amount", auto, inputs, rule, "金额", f"movement:{cell}")
    signs = {"priorBalance": 1, "provision": 1, "reversal": -1, "writeOff": -1, "transfer": -1, "other": 1}
    end = sum(signs[c] * v for c, (_k, v) in values.items())
    b.add("movement", "期末余额", "amount", end, [atom("WP_ROW", cell, round(v, 2), k) for cell, (k, v) in values.items()],
          "期末余额 = 期初 + 计提 − 转回 − 核销 − 转销 + 其他", "金额")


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
                      segments: list[Segment]) -> list[Record]:
    """离屏同步到附注各数字格的来源记录；``variant`` 不是 soe / listed 时不记。"""
    from app.services.formula_hub import d2_note_sync_lists as lists

    if variant not in SECTIONS:
        return []
    model = m.totals_from_remarks(remarks)
    detail = [r for r in m._array(remarks.get(m.DETAIL_ITEM)) if isinstance(r, dict)]
    b = Builder(wp_id, variant, remarks)
    if segments:
        _aging(b, detail, list(segments), model["provision"])
    _classes(b, model)
    lists.portfolios(b)
    _movement(b, remarks, model["provision"])
    lists.individual(b, detail)
    lists.top5(b, detail, model["total"]["current"]["audited"])
    lists.reversal_writeoff(b, sum(m.parse_num(f.get("currentWriteOff")) for f in fixed_rows(remarks).values()))
    lists.other_tables(b)
    return b.out
