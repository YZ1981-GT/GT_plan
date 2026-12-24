"""E1-1 货币资金审定表的行级值来源（spec e1-value-coverage-and-crosscheck R1/R4）。

转正背景：E1 的 ``REALTIME`` 对审定表 9 条写「后端没有存这个值」，但现扫坐实
``useE1Adjudication.aggregateAuditedByCode`` 早已把审定合计写进 ``E1-adj-total-{code}``，
且各行**输入**键（明细表合计 / 大厅已确认调整）在真库 8 个项目全部有值 —— 理由与事实不符。
本模块按前端权威口径在后端复刻逐行计算，让公式中心能回答「期末审定数 / 变动额 / 变动率是怎么来的」。

口径真源（改本模块前必须先读，禁凭记忆）：
* ``composables/useE1Adjudication.ts``：``ROW_MATRIX``（L99-115）、``buildRow``、``totalRow``（L438-451）、
  ``aggregateAuditedByCode``
* ``composables/useE1FormulaEngine.ts``：``calcAudited`` / ``calcChange`` / ``calcChangeRate``
* ``composables/e1AdjustmentFor.ts``：账项调整 = 本地 + 大厅（**相加不替换**，ADR-PUSH-001）

宁缺勿造：一行的输入键在 ``checklist_responses`` 一个都没有 ⇒ 整行不记；变动率落到
「期初零、期末负」分支（前端返回空串）⇒ 该字段不记，不得当 0 记。

实现分工（2026-12-22 收敛）：逐行的未审 / 调整 / 审定数**直接调推送层纯计算**
:func:`app.services.formula_push.bindings.e1_calc.adjudication_row`（它已与前端逐值对拍，夹具
``tests/fixtures/formula_push_e1_parity.json``）。本模块只补 e1_calc 没有的三件事：判「这一行在检查表里
有没有输入」、变动额 / 变动率、合计行。条目名一律经 e1_calc 的键函数取，不写字面量 —— 推送写入的
E1 独占键只许推送层持有（守卫 ``tests/test_formula_push_owned_keys_baseline.py``）。
"""

from __future__ import annotations

from typing import Any, Mapping

from app.services.formula_hub.d2_value_sources import Record, _atom, _key
from app.services.formula_push.bindings import e1_calc
from app.services.formula_push.js_compat import parse_num

#: 审定表行值的 checklist 条目名（值键 ``wp:{wp}:E1-adj-rows:{itemKey}:{field}``）
ADJ_ITEM = "E1-adj-rows"

#: 与 ``aggregateAuditedByCode`` 同源：已存的按科目码审定合计键（R4 勾稽的右值）
STORED_TOTAL_ITEMS: tuple[str, ...] = tuple(e1_calc.adj_total_key(code, "ending") for code in ("1001", "1002", "1012"))

ROUND_AMOUNT = 2
#: 变动率保留位数（与 D1 ``template_change_rate`` / D3 同口径）
ROUND_RATE = 4

#: 合计行只汇总这五行（``totalRow`` 的 ``summableKeys``）。
#: 🔴 ``finance_co`` / ``bank_institution`` / 应计利息四子项 / ``overseas`` 是「其中」子项，**不计入合计**。
SUMMABLE_KEYS: tuple[str, ...] = ("cash", "bank_principal", "other_mf", "digital", "accrued_interest")

#: itemKey → 显示名，行序同前端 ``ROW_MATRIX``；各行读哪些条目见 :func:`_unaudited_keys`。
ROW_MATRIX: tuple[tuple[str, str], ...] = (
    ("cash", "库存现金"),
    ("bank_principal", "银行存款（本金）"),
    ("finance_co", "其中：存放财务公司款项"),
    ("bank_institution", "银行机构存款"),
    ("other_mf", "其他货币资金（本金）"),
    ("digital", "数字货币（本金）"),
    ("accrued_interest", "应计利息"),
    ("accrued_finance", "其中：财务公司存款"),
    ("accrued_bank", "银行机构存款"),
    ("accrued_other", "其他货币资金"),
    ("accrued_digital", "数字货币"),
    ("overseas", "其中：存放在境外的款项总额"),
)

#: itemKey → 科目码（``ROW_MATRIX`` 的 ``accountCode``；没有码的行不参与 R4 汇总）
ACCOUNT_CODE_ROWS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # 🔴 1002 只取 bank_principal —— finance_co / bank_institution 是它的「其中」子项，不重复加
    ("1001", ("cash",)),
    ("1002", ("bank_principal",)),
    ("1012", ("other_mf", "digital")),
)

#: 记录的字段：(字段, 显示名, 计算口径)
VALUE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("openingUnadjusted", "期初未审数", "跨表取自各明细表期初合计"),
    ("endingUnadjusted", "期末未审数", "跨表取自各明细表期末合计"),
    ("openingAdjustment", "期初账项调整", "E1-5 按项目归集（期初无大厅调整）"),
    ("endingAdjustment", "期末账项调整", "E1-5 按项目归集 + 调整分录大厅已确认调整"),
    ("openingAudited", "期初审定数", "期初未审数 + 期初账项调整"),
    ("endingAudited", "期末审定数", "期末未审数 + 期末账项调整"),
    ("changeAmount", "变动额", "期末审定数 − 期初审定数"),
    ("changeRate", "变动率", "变动额 ÷ 期初审定数"),
)


def _flat(responses: Mapping[str, Any]) -> dict[str, Any]:
    """两种输入形状归一成 ``{item_id: remark}``（e1_calc 的入参形状）。

    平台两层喂进来的形状不同（实踩，探针第一版因此全算 0 行）：

    * 值来源层（``checklist_value_sources.records`` / 各 ``linkage_*``）：嵌套
      ``{item_id: {"remark": ..., "conclusion": ...}}``；
    * 勾稽层（``*_extra_checks.subject_checks``，推送叠加层）：扁平 ``{item_id: 值}``。

    本模块同时服务两层（:mod:`e1_extra_checks` 的审定合计改调这里，消除重复实现）⇒ 两种都认。
    值存 ``remark`` 列，不是 ``conclusion``。
    """
    return {key: entry.get("remark") if isinstance(entry, Mapping) else entry for key, entry in responses.items()}


def _has(flat: Mapping[str, Any], key: str) -> bool:
    """该条目在检查表里有非空值。"""
    value = flat.get(key)
    return value is not None and str(value).strip() != ""


def _unaudited_keys(item_key: str) -> dict[str, tuple[str, ...]]:
    """``e1_calc._unaudited`` 按期间读的条目（判「这行有没有输入」与拼取数分量用）。

    分支与 ``_unaudited`` 一一对应：现金 / 银行各分组 / 数字货币读明细表合计；应计利息读
    E1-20 行（``ACCRUED_ROWS_KEY``，只算期末）与手工键；其余手工补充行读 ``manual_unadj_key``。
    """
    if item_key == "cash":
        return {"opening": (e1_calc.CASH_TOTAL_KEYS["opening"],), "ending": (e1_calc.CASH_TOTAL_KEYS["ending"],)}
    if item_key in e1_calc.BANK_GROUP_OF_ITEM:
        group = e1_calc.BANK_GROUP_OF_ITEM[item_key]
        return {period: (e1_calc.bank_total_key(group, period),) for period in e1_calc.PERIODS}
    if item_key == "digital":
        return {"opening": (e1_calc.DIGITAL_TOTAL_KEYS["opening"],),
                "ending": (e1_calc.DIGITAL_TOTAL_KEYS["ending"],)}
    if item_key == "accrued_interest":
        children = e1_calc.ACCRUED_CHILDREN
        return {"opening": (e1_calc.manual_unadj_key(item_key, "opening"),
                            *(e1_calc.manual_unadj_key(c, "opening") for c in children)),
                "ending": (e1_calc.ACCRUED_ROWS_KEY, *(e1_calc.manual_unadj_key(c, "ending") for c in children))}
    if item_key in e1_calc.ACCRUED_CHILDREN:
        return {"opening": (e1_calc.manual_unadj_key(item_key, "opening"),),
                "ending": (e1_calc.ACCRUED_ROWS_KEY, e1_calc.manual_unadj_key(item_key, "ending"))}
    return {period: (e1_calc.manual_unadj_key(item_key, period),) for period in e1_calc.PERIODS}


def _adjustment_keys(item_key: str, period: str) -> tuple[str, ...]:
    """``e1_calc.adjustment_for`` 读的条目：E1-5 本地归集 + 大厅已确认调整（仅期末、仅三行）。

    🔴 两者**相加**不是替换（ADR-PUSH-001）。应计利息小计的调整严格汇总四子项、不读它自己的键。
    """
    items = e1_calc.ACCRUED_CHILDREN if item_key == "accrued_interest" else (item_key,)
    keys: list[str] = []
    for key in items:
        keys.append(e1_calc.local_adj_key(key, period))
        if period == "ending" and key in e1_calc.HALL_ADJ_ITEM_KEYS:
            keys.append(e1_calc.hall_adj_key(key))
    return tuple(keys)


def adjudication_input_items() -> set[str]:
    """会影响 E1-1 审定来源值的 checklist item 集，供 freshness 精确选时间戳。"""
    items: set[str] = set()
    for item_key, _item_name in ROW_MATRIX:
        for keys in _unaudited_keys(item_key).values():
            items.update(keys)
        for period in e1_calc.PERIODS:
            items.update(_adjustment_keys(item_key, period))
    return items


def _change_rate(change: float, opening_audited: float) -> float | None:
    """复刻 ``useE1FormulaEngine.calcChangeRate``（E1 专属边界，禁套用其他科目）。

    * 期初 0 且期末 0 ⇒ 0
    * 期初 0 且期末 > 0 ⇒ 1（从无到有）
    * 期初 0 且期末 < 0 ⇒ 前端返回空串 ⇒ 本层返回 ``None``（宁缺勿造，不记该字段）
    * 否则 ⇒ 变动额 ÷ 期初审定数（**比率，不乘 100**）
    """
    ending = opening_audited + change
    if opening_audited == 0:
        if ending == 0:
            return 0.0
        if ending > 0:
            return 1.0
        return None
    return change / opening_audited


class _Row:
    """一行审定表的八个值 + 它的输入键（拼取数分量用）。"""

    __slots__ = ("item_key", "item_name", "values", "sources")

    def __init__(self, item_key: str, item_name: str,
                 values: dict[str, float | None], sources: dict[str, tuple[str, ...]]) -> None:
        self.item_key = item_key
        self.item_name = item_name
        self.values = values
        self.sources = sources


def _build_row(flat: Mapping[str, Any], item_key: str, item_name: str) -> _Row | None:
    """复刻 ``buildRow``；该行的输入键一个都没有 ⇒ 返回 ``None``（宁缺勿造）。"""
    unadj = _unaudited_keys(item_key)
    adj = {period: _adjustment_keys(item_key, period) for period in e1_calc.PERIODS}
    if not any(_has(flat, key) for keys in (*unadj.values(), *adj.values()) for key in keys):
        return None  # 该行在检查表里一个输入都没有 ⇒ 不记（不得填 0 冒充）

    calc = e1_calc.adjudication_row(flat, item_key)        # 未审 / 调整 / 审定（calcAudited）
    opening_audited = calc["opening_audited"]
    ending_audited = calc["ending_audited"]
    change_amount = ending_audited - opening_audited       # calcChange
    return _Row(item_key, item_name, {
        "openingUnadjusted": calc["opening_unaudited"],
        "endingUnadjusted": calc["ending_unaudited"],
        "openingAdjustment": calc["opening_adjustment"],
        "endingAdjustment": calc["ending_adjustment"],
        "openingAudited": opening_audited,
        "endingAudited": ending_audited,
        "changeAmount": change_amount,
        "changeRate": _change_rate(change_amount, opening_audited),
    }, {
        "openingUnadjusted": unadj["opening"],
        "endingUnadjusted": unadj["ending"],
        "openingAdjustment": adj["opening"],
        "endingAdjustment": adj["ending"],
        "openingAudited": (*unadj["opening"], *adj["opening"]),
        "endingAudited": (*unadj["ending"], *adj["ending"]),
        "changeAmount": (),
        "changeRate": (),
    })


def _build_total(rows: dict[str, _Row]) -> _Row | None:
    """复刻 ``totalRow``：只汇总 :data:`SUMMABLE_KEYS` 五行；一行都没有 ⇒ ``None``。"""
    present = [rows[key] for key in SUMMABLE_KEYS if key in rows]
    if not present:
        return None

    def total(field: str) -> float:
        return sum(float(r.values[field] or 0.0) for r in present)

    opening_audited = total("openingAudited")
    ending_audited = total("endingAudited")
    change_amount = ending_audited - opening_audited
    return _Row("total", "合计", {
        "openingUnadjusted": total("openingUnadjusted"),
        "endingUnadjusted": total("endingUnadjusted"),
        "openingAdjustment": total("openingAdjustment"),
        "endingAdjustment": total("endingAdjustment"),
        "openingAudited": opening_audited,
        "endingAudited": ending_audited,
        "changeAmount": change_amount,
        # 🔴 合计的变动率对汇总后的期初期末再算，不是各行变动率相加
        "changeRate": _change_rate(change_amount, opening_audited),
    }, {field: () for field, _label, _rule in VALUE_FIELDS})


def _rows_from_flat(flat: Mapping[str, Any]) -> dict[str, _Row]:
    rows: dict[str, _Row] = {}
    for item_key, item_name in ROW_MATRIX:
        row = _build_row(flat, item_key, item_name)
        if row is not None:
            rows[item_key] = row
    total = _build_total(rows)
    if total is not None:
        rows["total"] = total
    return rows


def build_rows(responses: Mapping[str, Any]) -> dict[str, _Row]:
    """按 :data:`ROW_MATRIX` 组出有数据的行（含合计行）；全缺 ⇒ 空 dict。两种输入形状都认。"""
    return _rows_from_flat(_flat(responses))


def total_ending_audited(responses: Mapping[str, Any]) -> float | None:
    """E1-1 合计行的期末审定数；审定表一行都没有 ⇒ ``None``（供 :mod:`e1_extra_checks` 的 tb_diff 用）。

    🔴 这是 ``e1.tb_diff`` 的左值唯一真源 —— `e1_extra_checks` 原先自带一份同算法副本，
    且要求 ``E1-digital-*`` 两个键非空才肯出值；真库 8 个项目**全都没有**数字货币明细
    （企业无该业务是常态）⇒ 该勾稽 8/8 恒 ``not_executed``，而它还在门禁 blocking 白名单里。
    本函数按「行级宁缺勿造」：缺某行就不计该行（与前端 ``parseNum(undefined)===0`` 等效），
    只有一行都没有才返回 ``None``。真库实证：8/8 项目算出的合计与库里 ``E1-adj-total-*`` 之和分毫不差。
    """
    rows = build_rows(responses)
    total = rows.get("total")
    return round(float(total.values["endingAudited"]), ROUND_AMOUNT) if total is not None else None


def adjudication_records(wp_id: Any, responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """E1-1 审定表逐行八个值的来源记录。键 ``E1-adj-rows:{itemKey}:{field}``。"""
    out: list[Record] = []
    flat = _flat(responses)
    for row in _rows_from_flat(flat).values():
        for field, label, rule in VALUE_FIELDS:
            value = row.values.get(field)
            if value is None:
                continue  # 变动率落「期初零期末负」分支 ⇒ 前端显示空 ⇒ 不记
            digits = ROUND_RATE if field == "changeRate" else ROUND_AMOUNT
            parts = [_atom("WP_ROW", f"E1-1 审定表 · {row.item_name} · {key}",
                           parse_num(flat.get(key)), None)
                     for key in row.sources.get(field, ()) if _has(flat, key)]
            out.append((_key(wp_id, ADJ_ITEM, row.item_key, field), round(float(value), digits),
                        parts, f"E1-1 审定表 · {row.item_name} · {label}", rule))
    return out


def audited_by_code(responses: Mapping[str, Mapping[str, Any]]) -> dict[str, float] | None:
    """按 ``aggregateAuditedByCode`` 口径汇总三个科目码的期末审定数；明细行全缺 ⇒ ``None``。

    R4 勾稽的左值。1002 只取 ``bank_principal``（``finance_co`` / ``bank_institution`` 是其子项）。
    """
    rows = build_rows(responses)
    if not any(key in rows for code_rows in ACCOUNT_CODE_ROWS for key in code_rows[1]):
        return None
    return {code: sum(float(rows[key].values["endingAudited"]) for key in keys if key in rows)
            for code, keys in ACCOUNT_CODE_ROWS}


def prune_items() -> list[str]:
    """本模块拥有的检查表条目（linkage 清旧键用）。"""
    return [ADJ_ITEM]
