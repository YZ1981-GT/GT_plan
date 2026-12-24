"""E1-3 银行存款明细的行级值来源（spec e1-value-coverage-and-crosscheck R2 / 任务 3）。

口径真源（改本模块前必须先读，禁凭记忆）：``composables/useE1BankDetail.ts``

* ``loadFromResponses``：行字段归一（段 / 组回落、汇率三态、缺 id 时页面每次加载随机补一个）；
* ``recalcRow``：多币种版按 ``classifyFxForm`` 分三种形态——只有本位币列的行按本位币链式计算；
  原币权威与外币待录入的行一律「原币 × 期末汇率」派生本位币六列。仅人民币版按本位币链式计算；
* ``crossSheetValues``：存款本金合计 = 存款本金段银行机构组 + 财务公司组的期末余额小计，
  其他货币资金合计 = 存款本金段其他货币资金组的期末余额小计（页面写进 E1-1 取数的跨表键）。

字段归一与形态判定直接用推送层 :mod:`e1_calc`（``normalize_bank_row`` / ``classify_fx_form`` /
``bank_variant``）。两个合计直接调 :func:`e1_calc.bank_group_totals`：推送写跨表键用的也是它，
公式中心的合计与 E1-1 取到的数出自同一个函数。本模块只补推送层不算的列（本期增加 / 减少、审计调整、审定数）。

记录（条目 = 页面持久化键 ``E1-bank-detail-rows``）：

* ``{rowId}:ending``（e1-3.ending-balance）、``{rowId}:audited``（e1-3.audited）；
* 多币种版原币权威行另记 ``{rowId}:endingRmb``（e1-3.fx-convert，= 期末原币 × 期末汇率）；
* ``_aggregate:principalTotal`` / ``_aggregate:otherTotal``（e1-3.principal-total / e1-3.other-total），
  取数分量 = 各组期末余额小计。

宁缺勿造（R2.3）：

* 行数组缺失 / 解析失败 / 非数组 / 空数组 ⇒ 一条不记（页面退回默认空行，那不是用户数据）；
* 外币行缺原币或汇率（多币种版的外币待录入行、汇率为 0 的原币行）⇒ 该行不记：页面上它的本位币各列全是 0，
  那是「待录入」不是余额。空白行（银行名称 / 账号 / 总账银行 / 账户类型都空、金额全 0）同样不记；
* 缺 id 的行：页面每次加载给它随机 id ⇒ 键不稳定，不记行级值；重复 id 只记第一行（页面按 id 定位行时也取第一行）。
  这两类行照样计入合计（页面合计含它们）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from app.services.formula_hub.checklist_value_sources import (  # isort: skip —— 先主模块后伴生
    ROUND_AMOUNT,
    Record,
    _amount_atom,
    _atom,
)
from app.services.formula_hub.e1_adjudication_values import _flat
from app.services.formula_hub.value_provenance import wp_value_key
from app.services.formula_push.bindings import e1_calc
from app.services.formula_push.js_compat import parse_num

#: 值来源条目 = 页面持久化键（不是推送独占键，守卫 ``test_formula_push_owned_keys_baseline``）
BANK_ROWS_ITEM = e1_calc.BANK_ROWS_KEY
#: 合计记录的行段（同 ``formula_value_bindings.AGGREGATE_ROW``；本模块不 import 绑定层）
AGGREGATE_ROW = "_aggregate"

_SECTION_TAGS = {"principal": "", "accrued": "应计利息·"}
_GROUP_NAMES = {"institution": "银行机构", "finance": "财务公司", "other": "其他货币资金"}
#: 空白行判据：这些文字列都空且下列金额列全 0 ⇒ 页面上的空行，不是一个账户
_TEXT_FIELDS = ("bankName", "accountNo", "totalLedgerBank", "accountType")
_AMOUNT_FIELDS = ("opening", "increase", "decrease", "adjustment",
                  "openingFc", "increaseFc", "decreaseFc", "adjustmentFc")


@dataclass(frozen=True)
class BankRow:
    """一行银行明细：归一后的标识 + ``recalcRow`` 重算后的各列。"""

    #: 原始 id；空串 = 页面加载时会随机补 id
    row_id: str
    section: str
    group: str
    #: 银行名称（账号）；都空时退回行 id
    label: str
    #: ``"rmb"``（仅人民币版）或 ``classifyFxForm`` 的三态
    form: str
    fx_currency: str
    fx_rate: float
    blank: bool
    #: opening / increase / decrease / ending / adjustment / audited / endingFc / auditedFc
    values: dict[str, float]


def _text(raw: Mapping[str, Any], field: str) -> str:
    """``String(r[field] || '')``，再去首尾空白。"""
    value = raw.get(field)
    return "" if value is None or value is False or value == "" or value == 0 else str(value).strip()


def _normalize(raw: Mapping[str, Any]) -> dict[str, Any]:
    """推送层公开字段归一 + 它不取的 ``adjustment``。"""
    norm = e1_calc.normalize_bank_row(raw)
    norm["adjustment"] = parse_num(raw.get("adjustment"))
    return norm


def recalc_row(norm: Mapping[str, Any], variant: str) -> tuple[str, dict[str, float]]:
    """``recalcRow`` 逐列复刻；返回 (形态, 重算后的各列)。"""
    if variant == "multi":
        form = e1_calc.classify_fx_form(norm)
        if form == "base-identity":
            # 形态 A：只有本位币列 ⇒ 本位币六列保留录入值，原币小计镜像本位币
            ending = norm["opening"] + norm["increase"] - norm["decrease"]
            return form, {"opening": norm["opening"], "increase": norm["increase"], "decrease": norm["decrease"],
                          "ending": ending, "adjustment": norm["adjustment"], "audited": ending + norm["adjustment"],
                          "endingFc": ending, "auditedFc": ending + norm["adjustmentFc"]}
        # 形态 B（外币待录入）/ C（原币权威）：本位币六列 = 原币 × 汇率（calcFxConvert）
        rate = norm["fxRate"]
        ending_fc = norm["openingFc"] + norm["increaseFc"] - norm["decreaseFc"]
        audited_fc = ending_fc + norm["adjustmentFc"]
        return form, {"opening": norm["openingFc"] * rate, "increase": norm["increaseFc"] * rate,
                      "decrease": norm["decreaseFc"] * rate, "ending": ending_fc * rate,
                      "adjustment": norm["adjustmentFc"] * rate, "audited": audited_fc * rate,
                      "endingFc": ending_fc, "auditedFc": audited_fc}
    ending = norm["opening"] + norm["increase"] - norm["decrease"]
    ending_fc = norm["openingFc"] + norm["increaseFc"] - norm["decreaseFc"]
    return "rmb", {"opening": norm["opening"], "increase": norm["increase"], "decrease": norm["decrease"],
                   "ending": ending, "adjustment": norm["adjustment"], "audited": ending + norm["adjustment"],
                   "endingFc": ending_fc, "auditedFc": ending_fc + norm["adjustmentFc"]}


def bank_rows(entries: Mapping[str, Any]) -> list[BankRow] | None:
    """``loadFromResponses`` + ``recalcRow``；没有持久化行 ⇒ None（同 :func:`e1_calc.load_bank_rows`）。

    ``entries`` 是扁平的 ``{item_id: remark}``。
    """
    parsed = e1_calc.parse_row_list(entries.get(BANK_ROWS_ITEM))
    if parsed is None:
        return None
    variant, _ = e1_calc.bank_variant(entries)
    out: list[BankRow] = []
    for item in parsed:
        raw = item if isinstance(item, Mapping) else {}
        norm = _normalize(raw)
        form, values = recalc_row(norm, variant)
        name, account = _text(raw, "bankName"), _text(raw, "accountNo")
        label = f"{name}（{account}）" if name and account else (name or account or f"未命名账户 {norm['id']}".strip())
        blank = not any(_text(raw, f) for f in _TEXT_FIELDS) and all(norm[f] == 0 for f in _AMOUNT_FIELDS)
        out.append(BankRow(norm["id"], norm["section"], norm["group"], label, form,
                           norm["fxCurrency"], norm["fxRate"], blank, values))
    return out


def _pending(row: BankRow) -> bool:
    """外币行缺原币或汇率：页面本位币各列全 0 是「待录入」，不是余额。"""
    return row.form == "foreign-pending" or (row.form == "fc-authoritative" and row.fx_rate == 0)


def _row_records(wp_id: Any, row: BankRow) -> list[Record]:
    v = row.values
    fc = row.form == "fc-authoritative"
    suffix = "（原币折算）" if fc else ""
    note = "（多币种版：各列 = 原币 × 期末汇率）" if fc else ""
    head = f"E1-3 银行存款明细 · {_SECTION_TAGS[row.section]}{_GROUP_NAMES[row.group]} · {row.label}"
    ending_key = wp_value_key(wp_id, BANK_ROWS_ITEM, row.row_id, "ending")
    out: list[Record] = [
        (ending_key, round(v["ending"], ROUND_AMOUNT),
         [_amount_atom("WP_ROW", f"{row.label} · 期初余额{suffix}", v["opening"]),
          _amount_atom("WP_ROW", f"{row.label} · 本期增加{suffix}", v["increase"]),
          _amount_atom("WP_ROW", f"{row.label} · 本期减少{suffix}", v["decrease"])],
         f"{head} · 期末余额", f"期初余额 + 本期增加 − 本期减少{note}"),
        (wp_value_key(wp_id, BANK_ROWS_ITEM, row.row_id, "audited"), round(v["audited"], ROUND_AMOUNT),
         [_amount_atom("WP_ROW", f"{row.label} · 期末余额{suffix}", v["ending"], ending_key),
          _amount_atom("WP_ROW", f"{row.label} · 审计调整{suffix}", v["adjustment"])],
         f"{head} · 审定数", f"期末余额 + 审计调整{note}"),
    ]
    if fc:
        out.append((wp_value_key(wp_id, BANK_ROWS_ITEM, row.row_id, "endingRmb"), round(v["ending"], ROUND_AMOUNT),
                    [_amount_atom("WP_ROW", f"{row.label} · 期末余额（原币）", v["endingFc"]),
                     _atom("WP_ROW", f"{row.label} · 期末汇率", row.fx_rate)],
                    f"{head} · 期末折算人民币", "期末余额（原币）× 期末汇率"))
    return out


def _total_records(wp_id: Any, entries: Mapping[str, Any]) -> list[Record]:
    """两个跨表合计；口径与推送写跨表键同一个函数（:func:`e1_calc.bank_group_totals`）。"""
    variant, _ = e1_calc.bank_variant(entries)
    rows = e1_calc.load_bank_rows(entries.get(BANK_ROWS_ITEM), variant)
    if rows is None:
        return []
    groups = e1_calc.bank_group_totals(rows)
    inst, fin, other = (groups[g]["ending"] for g in ("institution", "finance", "other"))
    return [
        (wp_value_key(wp_id, BANK_ROWS_ITEM, AGGREGATE_ROW, "principalTotal"),
         round(groups["principal"]["ending"], ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "存款本金 · 银行机构期末余额小计", inst),
          _amount_atom("WP_ROW", "存款本金 · 财务公司期末余额小计", fin)],
         "E1-3 银行存款明细 · 存款本金合计（期末未审）",
         "银行机构 + 财务公司期末余额小计（存款本金段），写入 E1-1 银行存款取数"),
        (wp_value_key(wp_id, BANK_ROWS_ITEM, AGGREGATE_ROW, "otherTotal"), round(other, ROUND_AMOUNT),
         [_amount_atom("WP_ROW", "存款本金 · 其他货币资金期末余额小计", other)],
         "E1-3 银行存款明细 · 其他货币资金合计（期末未审）",
         "其他货币资金组期末余额小计（存款本金段），写入 E1-1 其他货币资金取数"),
    ]


def bank_detail_records(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """E1-3 逐行期末余额 / 折算 / 审定数 + 两个跨表合计的来源记录（规则见模块 docstring）。"""
    flat = _flat(responses)
    rows = bank_rows(flat)
    if rows is None:
        return []
    out: list[Record] = []
    seen: set[str] = set()
    for row in rows:
        if not row.row_id or row.row_id == AGGREGATE_ROW or row.row_id in seen:
            continue
        seen.add(row.row_id)
        if not row.blank and not _pending(row):
            out.extend(_row_records(wp_id, row))
    return out + _total_records(wp_id, flat)


def prune_items() -> list[str]:
    """本模块拥有的检查表条目（linkage 清旧键用）。"""
    return [BANK_ROWS_ITEM]
