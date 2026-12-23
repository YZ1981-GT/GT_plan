"""I 循环（无形资产）的后端勾稽（spec i-cycle-formula-second-tier-closure 波次 3，R2）。

纯函数，输入是 checklist 快照 ``{条目: remark}``（推送叠加层，同 :mod:`d6_extra_checks`）与试算表行
``tb_rows``；``i{c}_subject_checks`` 是 ``formula_subjects.SUBJECTS["I{c}"].check_producer`` 的产出入口
（经 ``formula_push/bindings/{balance_adj,tier_a}.entry_checks`` 调用，结果进运行记录 ``detail.checks``）。

口径唯一来源 ``tmp_i_formula_review/CHECKS_FINAL.md``（2026-12-17 波次 1.2 逐条读前端钉死）：

🔴 **口径要点**（2026-12-22 按代码实际行为更正）：五条 ``tb_diff`` 比的都是**试算表审定数**。推送快照与门禁的
``tb_rows`` 都由 ``load_tb_audited`` 构造（「期末余额」= ``trial_balance.audited_amount``，损益类「本期发生额」
= 审定数 − 年初余额），本项目本年试算表有行时 TB 侧恒能取到。页面口径不全一样：I1/I3/I4/I6 页面的差异行比
TB **未审数**（差额 ≈ 账项调整净额），I2 页面比审定数。门禁取「审定 vs 审定」是对的：未审口径的差额就是调整
净额，有调整必不为 0，拿来拦截会恒红。原注释写「照抄前端未审口径、TB 侧取不到时不产出」，与代码不符。

十条勾稽（全部 ``warn=False``，只进运行记录与公式中心、不新增推送告警，同 D5/D6 样板）：

* ``i1.tb_diff``：三区块审定小计 − TB 1701/1702/1703 审定数（页面 ``useI1Adjudication.differenceRows``
  比未审数，见上；一条勾稽覆盖三段）；任一段行清单 / 某码 TB 缺 ⇒ 不产出；
* ``i1.triangle``：三区块逐行 期末 −（期初 + 增 − 减），|diff| < 0.01（前端 ``calcTriangleReconciliation``）；
  三段行清单全缺 ⇒ 不产出；
* ``i2.tb_diff``：I2-1 审定合计 − TB 1704；判定 |diff| ≤ 0.01（前端 ``hasTbDiff`` 严格大于才告警）；
* ``i2.check_balance``：I2-3 Σ借 − Σ贷，|diff| < 0.01（前端 ``useI2Adjustment.isBalanced``）；
* ``i3.tb_diff``：I3 审定合计 − TB 1711 审定数；**前端无告警阈值，后端按平台惯例 0.005**
  （CHECKS_FINAL 定稿，text 写明）；
* ``i4.tb_diff``：I4 审定合计 − TB 1801 审定数（同 I3，0.005）；
* ``i4.triangle``：同 I1 三角（0.01）；无行不产出；
* ``i6.tb_diff``：审定合计 − TB 6604 本期发生额（前端 ``useI6Adjudication.tbDifference``）；
  审定合计取行清单（页面每次编辑即落库），没有行清单才用点「保存」时写的 ``I6-adj-audited-total`` 标量；
* ``i6.validate_vri601``：费用化(I6) + 资本化(I2) = 研发总额，|diff| < 0.01（前端
  ``useI6FormulaEngine.validateVRI601``；旧 VR-I6-01 由本条承接退役）；任一键缺失不产出
  （「I2 未保存」语义 = 键缺失，同旧 VR 触发条件）；
* ``i6.check_balance``：I6-3 Σ借 − Σ贷，|diff| < 0.01（前端 ``useI6Adjustment.isBalanced``）。

I5 不建（无标准科目，``balance_adj.SPECS["I5"].no_account_reason``，TB 侧无权威值，CHECKS_FINAL 定稿）。
科目码出处：``formula_push.bindings.balance_adj.SPECS[code].account_codes``（I1=1701/1702/1703、
I2=1704、I3=1711、I4=1801、I6=6604 损益类发生额），与推送同源防口径分裂。
"""
from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from typing import Any

from app.services.formula_push.js_compat import parse_num

CHECK_I1_TB_DIFF = "i1.tb_diff"
CHECK_I1_TRIANGLE = "i1.triangle"
CHECK_I2_TB_DIFF = "i2.tb_diff"
CHECK_I2_BALANCE = "i2.check_balance"
CHECK_I3_TB_DIFF = "i3.tb_diff"
CHECK_I4_TB_DIFF = "i4.tb_diff"
CHECK_I4_TRIANGLE = "i4.triangle"
CHECK_I6_TB_DIFF = "i6.tb_diff"
CHECK_I6_VRI601 = "i6.validate_vri601"
CHECK_I6_BALANCE = "i6.check_balance"

#: 产出顺序 = 科目顺序（守卫按此比对）
EXTRA_CHECK_IDS = (
    CHECK_I1_TB_DIFF, CHECK_I1_TRIANGLE,
    CHECK_I2_TB_DIFF, CHECK_I2_BALANCE,
    CHECK_I3_TB_DIFF,
    CHECK_I4_TB_DIFF, CHECK_I4_TRIANGLE,
    CHECK_I6_TB_DIFF, CHECK_I6_VRI601, CHECK_I6_BALANCE,
)

#: 三角 / 借贷 / TB 核对 / VR-I6-01 容差（前端 ``Math.abs(diff) < 0.01`` 字面量）
_TOL = 0.01
#: I3/I4 TB 核对容差：前端无告警阈值，后端按平台 D 系 TB 核对惯例 0.005（CHECKS_FINAL 定稿）
_TB_TOL_STRICT = 0.005

#: I1 三区块行清单（前端 ``useI1Adjudication`` 落库已 filter isSubtotal ⇒ 存的都是明细行；
#: 小计行仍挡一次防旧数据双计，同 ``balance_adj_extract._SKIP_FLAGS``）
_I1_BLOCKS: tuple[tuple[str, str, str], ...] = (
    ("I1-adj-cost-rows", "无形资产原值", "1701"),
    ("I1-adj-amort-rows", "累计摊销", "1702"),
    ("I1-adj-impair-rows", "减值准备", "1703"),
)

#: I2-1 行金额字段组（同 ``balance_adj_extract.AUDITED_SOURCES["I2"]``：新行结构优先）
_I2_AMOUNT_GROUPS: tuple[tuple[str, ...], ...] = (("endUnadj", "endAdj"), ("unadjusted", "aje", "rje"))
#: 借贷字段的旧存档回退（``useI2Adjustment`` / ``useI6Adjustment`` normalize：``debitAmount ?? debit``）
_DEBIT_FALLBACKS = ("debitAmount", "debit")
_CREDIT_FALLBACKS = ("creditAmount", "credit")
#: 行清单里不计入的行名 / 标志（同 ``balance_adj_extract``）
_SKIP_NAMES = frozenset({"合计", "小计", "TB数据", "差异"})
_NAME_FIELDS = ("name", "category", "projectName", "investee")
_SKIP_FLAGS = ("isSubtotal", "isTotal")


def _quiet(check_id: str, ok: bool, diff: float | None, message: str) -> dict[str, Any]:
    return {"check_id": check_id, "ok": ok, "diff": None if diff is None else round(diff, 2), "message": message,
            "warn": False}


def _json_rows(remark: Any) -> list[dict[str, Any]] | None:
    """行清单 JSON 数组；键缺失 / 空白 / 解析失败 / 非数组 / 空数组 ⇒ ``None``（三态：不产出）。

    与 D5/D6 样板（空 ⇒ ``[]``）不同：I 系把「没存过」与「存了空数组」都视为无数据，
    勾稽一律不产出（宁缺勿造）。
    """
    if not remark or not isinstance(remark, str):
        return None
    try:
        data = json.loads(remark)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    rows = [r for r in data if isinstance(r, dict)]
    return rows if rows else None


def _counts(row: Mapping[str, Any]) -> bool:
    """剔除小计 / 合计行（防旧数据把前端已剔的行双计）。"""
    if any(row.get(flag) for flag in _SKIP_FLAGS):
        return False
    name = next((str(row[f]).strip() for f in _NAME_FIELDS if row.get(f) not in (None, "")), "")
    return name not in _SKIP_NAMES


def _sum_field(rows: list[dict[str, Any]], field: str) -> float:
    return sum(parse_num(r.get(field)) for r in rows)


def _row_amount(row: Mapping[str, Any], groups: tuple[tuple[str, ...], ...]) -> float:
    """行审定数：第一组在行里出现过的字段求和（``balance_adj_extract._row_amount`` 同口径）。"""
    for group in groups:
        if any(row.get(f) is not None for f in group):
            return round(sum(parse_num(row.get(f)) for f in group), 2)
    return 0.0


def _number(raw: Any) -> float | None:
    """标量条目原文 → 数；空 / 非数 / 非有限 ⇒ None（读不到，不当 0）。"""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        number = float(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _tb_ending(tb_rows: list[dict] | None, code: str) -> float | None:
    """``code_note_rows`` 里某码的期末值（损益类即本期发生额）；科目缺 / 未解析 ⇒ None。"""
    if not tb_rows:
        return None
    for row in tb_rows:
        key = str(row.get("key") or "")
        if key.rpartition("-note-")[2] == code and not row.get("is_total") and not row.get("is_memo"):
            return float(row.get("ending") or 0) if row.get("ending_resolved") else None
    return None


def _verdict(diff: float, tol: float) -> str:
    return " 一致" if abs(diff) < tol else f" 差 {diff:,.2f}"


def _triangle(entries: Mapping[str, Any], item: str) -> tuple[bool, float, list[str]] | None:
    """行级三角核对共用体：期末 −（期初 + 增 − 减），|diff| < 0.01；行清单缺失 / 空 ⇒ None。

    前端 ``useI1Adjudication.reconciliationResults``（行级 + 小计；后端只核明细行，前端落库已剔小计）。
    备抵区块前端公式统一为 end − (begin + increase − decrease)（increase 列即贷方发生），后端照抄。
    """
    rows = _json_rows(entries.get(item))
    if rows is None:
        return None
    worst = 0.0
    bad: list[str] = []
    for row in rows:
        if not _counts(row):
            continue
        diff = (parse_num(row.get("endBalance"))
                - (parse_num(row.get("beginBalance")) + parse_num(row.get("increase"))
                   - parse_num(row.get("decrease"))))
        if abs(diff) >= _TOL:
            name = str(row.get("category") or row.get("rowId") or "?")
            bad.append(f"「{name}」差 {round(diff, 2):,.2f}")
            worst = max(worst, abs(diff))
    return not bad, worst, bad


def _tb_diff_check(entries_total: float | None, tb_rows: list[dict] | None, code: str,
                   check_id: str, mine_label: str, tol: float,
                   ok_fn: "Callable[[float], bool]") -> dict[str, Any] | None:
    """审定合计 − TB 某码；两侧任一缺 ⇒ None。判定由 ``ok_fn`` 给（I2 用 ``<= tol``，
    其余用 ``< tol``；I3/I4 的 0.005 是后端自选平台惯例，text 里写明）。"""
    if entries_total is None:
        return None
    tb = _tb_ending(tb_rows, code)
    if tb is None:
        return None
    diff = round(entries_total - tb, 2)
    note = "（前端无告警阈值，后端按平台惯例 0.005）" if tol == _TB_TOL_STRICT else ""
    return _quiet(check_id, ok_fn(diff), diff,
                  f"{mine_label} {entries_total:,.2f} 与试算表 {code} {tb:,.2f}"
                  f"{_verdict(diff, tol)}{note}")


# ── i1.tb_diff / i1.triangle ────────────────────────────────────────────────


def i1_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """三区块审定小计 − TB 1701/1702/1703 审定数；任一段行清单 / 某码 TB 缺 ⇒ None。

    页面差异行比的是 TB 未审数（差额 ≈ 账项调整净额），门禁比审定数（见模块头注）。
    一条勾稽覆盖三段（同 H1 ``difference_check`` 先例）。
    """
    audited: dict[str, float] = {}
    for item, label, _code in _I1_BLOCKS:
        rows = _json_rows(entries.get(item))
        if rows is None:
            return None
        audited[label] = round(_sum_field([r for r in rows if _counts(r)], "audited"), 2)
    diffs: list[tuple[str, float]] = []
    for _item, label, code in _I1_BLOCKS:
        tb = _tb_ending(tb_rows, code)
        if tb is None:
            return None
        diffs.append((label, round(audited[label] - tb, 2)))
    ok = all(abs(d) < _TOL for _, d in diffs)
    detail = "；".join(f"{label} 差 {d:,.2f}" for label, d in diffs)
    worst = max((abs(d) for _, d in diffs), default=0.0)
    return _quiet(CHECK_I1_TB_DIFF, ok, worst,
                  f"I1-1 审定小计与试算表 1701/1702/1703 审定数核对：{detail}"
                  f"{' 全部一致' if ok else ' 存在差异，请核对'}")


def i1_triangle_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """三区块逐行三角核对，|diff| < 0.01；三段行清单全缺 ⇒ None（有一段就算，缺段不产出）。"""
    found = False
    worst = 0.0
    bad: list[str] = []
    for item, label, _code in _I1_BLOCKS:
        result = _triangle(entries, item)
        if result is None:
            continue
        found = True
        ok_all, block_worst, block_bad = result
        worst = max(worst, block_worst)
        bad.extend(f"{label}{text}" for text in block_bad)
    if not found:
        return None
    return _quiet(CHECK_I1_TRIANGLE, not bad, worst,
                  "I1-1 三段行级三角核对（期末=期初+增−减）："
                  + ("全部平衡" if not bad else "；".join(bad)))


# ── i2.tb_diff / i2.check_balance ────────────────────────────────────────────


def i2_audited_total(entries: Mapping[str, Any]) -> float | None:
    """I2-1 审定合计（行审定字段组求和）；无行 ⇒ None。

    字段组与 ``balance_adj_extract.AUDITED_SOURCES["I2"]`` 同源（新行结构 ``endUnadj+endAdj`` 优先，
    旧结构 ``unadjusted+aje+rje``）。前端 ``summarizeI2Adjudication`` 的 ``summary.endAudited`` 同口径。
    """
    rows = _json_rows(entries.get("I2-1-rows"))
    if rows is None:
        return None
    return round(sum(_row_amount(r, _I2_AMOUNT_GROUPS) for r in rows if _counts(r)), 2)


def i2_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """I2-1 审定合计 − TB 1704；判定 |diff| ≤ 0.01（前端 ``hasTbDiff`` 严格大于才告警）。

    前端回退链（|audited1717|≤0.005 ⇒ unadjusted+aje+rje）在推送快照上退化：``load_tb_audited``
    无未审 / aje / rje 列 ⇒ 回退链第二级取不到，只有审定列可用；审定列不可用则不产出。
    """
    return _tb_diff_check(i2_audited_total(entries), tb_rows, "1704", CHECK_I2_TB_DIFF,
                          "I2-1 审定合计", _TOL, lambda d: abs(d) <= _TOL)


def i2_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """I2-3 Σ借 − Σ贷，|diff| < 0.01；无分录行 ⇒ None。前端权威 ``useI2Adjustment.isBalanced``。"""
    return _balance_check(entries, "I2-3-rows", CHECK_I2_BALANCE, "I2-3")


# ── i3.tb_diff ───────────────────────────────────────────────────────────────


def i3_audited_total(entries: Mapping[str, Any]) -> float | None:
    """I3 审定合计（候选键序同前端 ``I3_ADJ_ROWS_CANDIDATES`` 与 ``AUDITED_SOURCES["I3"].alternates``）。"""
    for key in ("I3-adj-rows", "I3-1-adj-rows", "I3-1-rows"):
        rows = _json_rows(entries.get(key))
        if rows is not None:
            return round(sum(_row_amount(r, (("unadjusted", "aje", "rje"),))
                             for r in rows if _counts(r)), 2)
    return None


def i3_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """I3 审定合计 − TB 1711 审定数；|diff| < 0.005（前端无阈值，后端选平台惯例，text 写明）。"""
    return _tb_diff_check(i3_audited_total(entries), tb_rows, "1711", CHECK_I3_TB_DIFF,
                          "I3-1 审定合计", _TB_TOL_STRICT, lambda d: abs(d) < _TB_TOL_STRICT)


# ── i4.tb_diff / i4.triangle ─────────────────────────────────────────────────


def i4_audited_total(entries: Mapping[str, Any]) -> float | None:
    """I4 审定合计（``AUDITED_SOURCES["I4"]`` 同源：未审 + AJE + RJE）；无行 ⇒ None。"""
    rows = _json_rows(entries.get("I4-adj-rows"))
    if rows is None:
        return None
    return round(sum(_row_amount(r, (("unadjusted", "aje", "rje"),)) for r in rows if _counts(r)), 2)


def i4_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """I4 审定合计 − TB 1801 审定数；|diff| < 0.005（同 I3：前端无阈值，后端选平台惯例）。"""
    return _tb_diff_check(i4_audited_total(entries), tb_rows, "1801", CHECK_I4_TB_DIFF,
                          "I4-1 审定合计", _TB_TOL_STRICT, lambda d: abs(d) < _TB_TOL_STRICT)


def i4_triangle_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """I4 行级三角 期末 −（期初 + 增 − 减），|diff| < 0.01；无行 ⇒ None。

    前端无同型页面校验，CHECKS_FINAL 按 I1 三角同型建，供行清单数据成熟后留痕。
    """
    result = _triangle(entries, "I4-adj-rows")
    if result is None:
        return None
    ok_all, worst, bad = result
    return _quiet(CHECK_I4_TRIANGLE, ok_all, worst,
                  "I4-1 行级三角核对（期末=期初+增−减）："
                  + ("全部平衡" if not bad else "；".join(bad)))


# ── i6.tb_diff / i6.validate_vri601 / i6.check_balance ──────────────────────


#: I6-1 行的本期审定数 = 本期未审 + 本期AJE + 本期RJE（页面 ``computedRows`` 现算，不读行里存的「本期审定」）
_I6_CURRENT_FIELDS = ("本期未审", "本期AJE", "本期RJE")


def i6_audited_total(entries: Mapping[str, Any]) -> float | None:
    """I6 审定合计：行清单优先，没有行清单才用点「保存」时写的 ``I6-adj-audited-total`` 标量。

    行清单读 ``I6-1-rows``，该键缺 / 空白时读旧键 ``I6-adj-rows``（同页面 ``_loadRows``）；
    合计照页面 ``totalRow`` 现算：Σ(本期未审 + 本期AJE + 本期RJE)。
    🔴 2026-12-22 改为行优先：行清单每次编辑都落库，标量只在保存 / 发布时写；原先标量优先 ⇒ 保存后再改格子，
    门禁取的是旧值、页面显示的是新值。
    """
    raw = entries.get("I6-1-rows")
    if not (isinstance(raw, str) and raw.strip()):
        raw = entries.get("I6-adj-rows")
    rows = _json_rows(raw)
    if rows is not None:
        return round(sum(parse_num(r.get(f)) for r in rows if _counts(r) for f in _I6_CURRENT_FIELDS), 2)
    scalar = _number(entries.get("I6-adj-audited-total"))
    return None if scalar is None else round(scalar, 2)


def i6_tb_diff_check(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> dict[str, Any] | None:
    """I6 审定合计 − TB 6604 本期发生额；|diff| < 0.01（前端 ``tbDifference`` 无显式阈值，D 系惯例）。"""
    return _tb_diff_check(i6_audited_total(entries), tb_rows, "6604", CHECK_I6_TB_DIFF,
                          "I6-1 审定合计", _TOL, lambda d: abs(d) < _TOL)


def i6_vri601_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """费用化(I6) + 资本化(I2) = 研发总额，|diff| < 0.01（前端 ``validateVRI601`` 同型；旧 VR-I6-01 承接）。

    三态：任一键缺失不产出（「I2 未保存」语义 = ``I6-adj-capitalized-i2`` 键缺失，同旧 VR 触发条件
    「双底稿都保存才触发」）。研发总额 = ``I6-adj-expected-total`` 标量。
    """
    expense = _number(entries.get("I6-adj-audited-total"))
    capitalized = _number(entries.get("I6-adj-capitalized-i2"))
    expected = _number(entries.get("I6-adj-expected-total"))
    if expense is None or capitalized is None or expected is None:
        return None
    diff = round(expense + capitalized - expected, 2)
    ok = abs(diff) < _TOL
    return _quiet(CHECK_I6_VRI601, ok, diff,
                  f"I6 费用化 {expense:,.2f} + 资本化 {capitalized:,.2f} 与研发总额 {expected:,.2f}"
                  f"{_verdict(diff, _TOL)}")


def i6_balance_check(entries: Mapping[str, Any]) -> dict[str, Any] | None:
    """I6-3 Σ借 − Σ贷，|diff| < 0.01；无分录行 ⇒ None。前端权威 ``useI6Adjustment.isBalanced``。"""
    return _balance_check(entries, "I6-3-rows", CHECK_I6_BALANCE, "I6-3")


def _balance_check(entries: Mapping[str, Any], item: str, check_id: str, label: str) -> dict[str, Any] | None:
    """借贷平衡共用体（I2-3 / I6-3 同型）：Σ(``debitAmount ?? debit``) − Σ(``creditAmount ?? credit``)。"""
    rows = _json_rows(entries.get(item))
    if rows is None:
        return None
    debit = sum(parse_num(next((r[n] for n in _DEBIT_FALLBACKS if r.get(n) is not None), None)) for r in rows)
    credit = sum(parse_num(next((r[n] for n in _CREDIT_FALLBACKS if r.get(n) is not None), None)) for r in rows)
    diff = round(debit - credit, 2)
    ok = abs(diff) < _TOL
    return _quiet(check_id, ok, diff,
                  f"{label} 调整分录 Σ借方 {debit:,.2f} − Σ贷方 {credit:,.2f}"
                  f"{' 借贷平衡' if ok else f' 不平衡，差 {diff:,.2f}'}")


# ── Check_Producer 入口（每科一个，登记进 formula_subjects.SUBJECTS） ─────────


def i1_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """I1 的 Check_Producer（``formula_subjects.SUBJECTS["I1"].check_producer``）。"""
    out = [i1_tb_diff_check(entries, tb_rows), i1_triangle_check(entries)]
    return [c for c in out if c is not None]


def i2_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """I2 的 Check_Producer。"""
    out = [i2_tb_diff_check(entries, tb_rows), i2_balance_check(entries)]
    return [c for c in out if c is not None]


def i3_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """I3 的 Check_Producer。"""
    out = [i3_tb_diff_check(entries, tb_rows)]
    return [c for c in out if c is not None]


def i4_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """I4 的 Check_Producer。"""
    out = [i4_tb_diff_check(entries, tb_rows), i4_triangle_check(entries)]
    return [c for c in out if c is not None]


def i6_subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[dict[str, Any]]:
    """I6 的 Check_Producer。"""
    out = [i6_tb_diff_check(entries, tb_rows), i6_vri601_check(entries), i6_balance_check(entries)]
    return [c for c in out if c is not None]