"""F5 营业成本「检查表值来源」（范式同 :mod:`checklist_f1_sources` / :mod:`checklist_f4_sources`）。

对账表见 ``tmp_f_cycle_spec/W1_RECONCILE.md``（2026-12-17 现扫，逐条核过前端 STORAGE_KEY 与 persist 链）。
五张表（逐行，口径逐函数对照前端权威实现）：

* F5-2 月度明细（``F5-2-monthly-rows``，存 months 数组 + m1..m12 扁平，读取优先 months 数组、
  回退 ``m{i} ?? month{i}``，``normalizeMonths`` 同构）：
  本期未审 = Σ 各月；本期审定 = 未审 + 本期AJE + 本期RJE；上期审定同式（``computeF5MonthlyRow``）；
* F5-3 其他业务成本（``F5-3-other-cost-rows``）：本期 / 上期审定（``computeF5OtherCostRow`` 的
  calcAdjustedAmount 两值）；结构占比分母是全表合计 ⇒ 不记；
* F5-7 成本倒轧（``F5-7-cost-rollforward``，🔴 唯一非数组结构 ``{rows:{rowKey:{…}},version:2}``，
  只认新形状、旧扁平不读，宁缺勿造同 F2 products 先例）：
  录入行审定 = 未审 + 调整；公式行（⑹⑽⒀⒇）按倒轧链未审 / 调整两列各自轧差、审定 = 两链之和
  （``computeF57RowViews``，与源表 G=SUM(G) 一致）；
* F5-1 审定表两区（``F5-1-adj-main-rows`` / ``F5-1-adj-other-rows``，存 stored 行，行主键 ``rowKey``）：
  本期 / 上期审定（``useF5Adjudication.computeRow`` 的 calcAdjustedAmount 两值）。

不记的表：F5-4 调整分录（无逐行派生值，勾稽直接读 responses）、F5-5 比较分析（迁移分支多收益低）、
F5-6 数量核对（数量类）、F5-8 重大调整（唯一派生为借−贷减法、含抽凭元数据）。
合计 / 占比 / 变动率行不落库、不记录（变动率 'N/A' 三态与 0/±100 专属口径留页面现算）。
口径铁律同 :mod:`checklist_value_sources`：空白行（名称空且全部金额字段为 0）不记、金额 round 2 位。
"""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：先主模块、后伴生模块（理由见 checklist_f2_sources 文件头），不要重排
from app.services.formula_hub.checklist_value_sources import _amount_atom  # isort: skip
from app.services.formula_hub.checklist_aggregates import (  # isort: skip
    _emit,
    _is_summary_row,
    _row_label,
)
from app.services.formula_hub.f_cycle_common import js_round2 as _r
from app.services.formula_push.js_compat import parse_num

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]
Computed = list[tuple[str, float, list[dict[str, Any]]]]

MONTHLY_ITEM = "F5-2-monthly-rows"
OTHER_COST_ITEM = "F5-3-other-cost-rows"
ROLLFORWARD_ITEM = "F5-7-cost-rollforward"
ADJ_MAIN_ITEM = "F5-1-adj-main-rows"
ADJ_OTHER_ITEM = "F5-1-adj-other-rows"


def prune_items() -> list[str]:
    return [MONTHLY_ITEM, OTHER_COST_ITEM, ROLLFORWARD_ITEM, ADJ_MAIN_ITEM, ADJ_OTHER_ITEM]


def _num(row: Mapping[str, Any], *keys: str) -> float:
    for key in keys:
        if row.get(key) is not None:
            return parse_num(row.get(key))
    return 0.0


def _row_id_any(row: Mapping[str, Any]) -> str:
    """行主键：月度 / 其他成本用 ``id``，审定表两区用 ``rowKey``。"""
    for field in ("rowId", "id", "rowKey"):
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


# ── F5-2 月度明细 ──────────────────────────────────────────────────────────────


def _months(row: Mapping[str, Any]) -> list[float]:
    """``normalizeMonths``：数组优先（不足补 0、超 12 截断），旧宽表回退 ``m{i} ?? month{i}``。"""
    raw = row.get("months")
    if isinstance(raw, list):
        values = [parse_num(v) for v in raw][:12]
        return values + [0.0] * (12 - len(values))
    return [parse_num(row.get(f"m{i}") if row.get(f"m{i}") is not None else row.get(f"month{i}"))
            for i in range(1, 13)]


def compute_f5_monthly(row: Mapping[str, Any]) -> Computed:
    months = _months(row)
    current_unaudited = sum(months)
    current_aje, current_rje = _num(row, "currentAje"), _num(row, "currentRje")
    prior_unaudited = _num(row, "priorUnaudited", "priorYearTotal", "priorTotal")
    prior_aje, prior_rje = _num(row, "priorAje"), _num(row, "priorRje")
    current_audited = current_unaudited + current_aje + current_rje
    prior_audited = prior_unaudited + prior_aje + prior_rje
    return [
        ("currentUnaudited", _r(current_unaudited), [
            _amount_atom("WP_ROW", "各月发生额合计", current_unaudited),
        ]),
        ("currentAudited", _r(current_audited), [
            _amount_atom("WP_ROW", "本期未审数", current_unaudited),
            _amount_atom("WP_ROW", "本期账项调整", current_aje),
            _amount_atom("WP_ROW", "本期重分类调整", current_rje),
        ]),
        ("priorAudited", _r(prior_audited), [
            _amount_atom("WP_ROW", "上期未审数", prior_unaudited),
            _amount_atom("WP_ROW", "上期账项调整", prior_aje),
            _amount_atom("WP_ROW", "上期重分类调整", prior_rje),
        ]),
    ]


_MONTHLY_AMOUNT_KEYS = (("currentAje",), ("currentRje",),
                        ("priorUnaudited", "priorYearTotal", "priorTotal"),
                        ("priorAje",), ("priorRje",))


def _is_blank_monthly(row: Mapping[str, Any]) -> bool:
    return not (str(row.get("product") or "").strip()
                or any(_months(row)) or any(_num(row, *keys) for keys in _MONTHLY_AMOUNT_KEYS))


# ── F5-3 其他业务成本 ──────────────────────────────────────────────────────────


def compute_f5_other_cost(row: Mapping[str, Any]) -> Computed:
    current_unaudited = _num(row, "currentUnaudited", "currentAmount", "currentAmt", "currentUnadjusted")
    current_aje, current_rje = _num(row, "currentAje"), _num(row, "currentRje")
    prior_unaudited = _num(row, "priorUnaudited", "priorAmount", "priorAmt", "priorUnadjusted")
    prior_aje, prior_rje = _num(row, "priorAje"), _num(row, "priorRje")
    return [
        ("currentAudited", _r(current_unaudited + current_aje + current_rje), [
            _amount_atom("WP_ROW", "本期未审数", current_unaudited),
            _amount_atom("WP_ROW", "本期账项调整", current_aje),
            _amount_atom("WP_ROW", "本期重分类调整", current_rje),
        ]),
        ("priorAudited", _r(prior_unaudited + prior_aje + prior_rje), [
            _amount_atom("WP_ROW", "上期未审数", prior_unaudited),
            _amount_atom("WP_ROW", "上期账项调整", prior_aje),
            _amount_atom("WP_ROW", "上期重分类调整", prior_rje),
        ]),
    ]


_OTHER_AMOUNT_KEYS = (("currentUnaudited", "currentAmount", "currentAmt", "currentUnadjusted"),
                      ("currentAje",), ("currentRje",),
                      ("priorUnaudited", "priorAmount", "priorAmt", "priorUnadjusted"),
                      ("priorAje",), ("priorRje",))


def _is_blank_other_cost(row: Mapping[str, Any]) -> bool:
    return not (str(row.get("item") or "").strip()
                or any(_num(row, *keys) for keys in _OTHER_AMOUNT_KEYS))


# ── F5-7 成本倒轧 ──────────────────────────────────────────────────────────────

#: 公式行 rowKey → 前端标签（倒轧链在 chain() 内联实现，公式逐字对齐
#: useF5CosOfFormulaEngine，由 test_rollforward_formula_chains 手算值钉住）。
_FORMULA_ROWS: tuple[tuple[str, str], ...] = (
    ("directMaterialCost", "⑹ 直接材料成本"),
    ("productProductionCost", "⑽ 产品生产成本"),
    ("finishedGoodsCost", "⒀ 产成品成本"),
    ("mainBusinessCOGS", "⒇ 主营业务成本"),
)

#: 录入行 rowKey → (前端标签, 参与倒轧链的位次 None=不进链)。标签仅用于来源面板显示。
_INPUT_LABELS: dict[str, str] = {
    "openingMaterial": "⑴ 期初原材料余额",
    "materialPurchaseNet": "⑵ 本期购入材料净额",
    "materialOtherIncrease": "⑶ 其他增加额",
    "closingMaterial": "⑷ 期末原材料余额",
    "materialOtherIssue": "⑸ 其他原材料发出额",
    "directLabor": "⑺ 直接人工成本",
    "manufacturingOverhead": "⑻ 制造费用",
    "overheadMaterialTransfer": "⑻ 其中：材料费用（不计入合计）",
    "specialTooling": "⑼ 专用工模具",
    "openingWIP": "⑾ 在产品期初余额",
    "closingWIP": "⑿ 在产品期末余额",
    "openingFG": "⒁ 产成品期初余额",
    "fgOtherIncrease": "⒂ 产成品其他增加额",
    "closingFG": "⒃ 产成品期末余额",
    "selfUseProductCost": "⒄ 自制自用产品成本",
    "internalUseProductCost": "⒅ 内部领用产品成本",
    "fgOtherIssue": "⒆ 其他产成品发出额",
}

def _rollforward_rows(payload: Any) -> dict[str, dict[str, float]]:
    """解 ``{rows:{rowKey:{unadjusted,aje,prior}}}`` 新形状 ⇒ 录入行金额（行内字段回退 E/F/H）。

    旧扁平单金额形状不读（宁缺勿造，等页面迁移重写后再记）；formula 行若在载荷里出现一律忽略。
    """
    if not isinstance(payload, Mapping):
        return {}
    rows = payload.get("rows")
    if not isinstance(rows, Mapping):
        return {}
    amounts: dict[str, dict[str, float]] = {}
    for key in _INPUT_LABELS:
        entry = rows.get(key)
        if not isinstance(entry, Mapping):
            continue
        amounts[key] = {
            "unadjusted": parse_num(entry.get("unadjusted") if entry.get("unadjusted") is not None else entry.get("E")),
            "aje": parse_num(entry.get("aje") if entry.get("aje") is not None else entry.get("F")),
            "prior": parse_num(entry.get("prior") if entry.get("prior") is not None else entry.get("H")),
        }
    return amounts


def compute_f5_rollforward(amounts: Mapping[str, Mapping[str, float]]) -> Computed:
    """整表倒轧：录入行审定 + 四个公式行三列（未审 / 调整 / 审定 = 两链之和）。"""
    def amt(key: str, field: str) -> float:
        return amounts.get(key, {}).get(field, 0.0)

    def chain(field: str) -> dict[str, float]:
        dm = amt("openingMaterial", field) + amt("materialPurchaseNet", field) \
            + amt("materialOtherIncrease", field) - amt("closingMaterial", field) \
            - amt("materialOtherIssue", field)
        pc = dm + amt("directLabor", field) + amt("manufacturingOverhead", field) + amt("specialTooling", field)
        fg = pc + amt("openingWIP", field) - amt("closingWIP", field)
        cogs = (fg + amt("openingFG", field) + amt("fgOtherIncrease", field)
                - amt("closingFG", field) - amt("selfUseProductCost", field)
                - amt("internalUseProductCost", field) - amt("fgOtherIssue", field))
        return {"directMaterialCost": dm, "productProductionCost": pc,
                "finishedGoodsCost": fg, "mainBusinessCOGS": cogs}

    out: Computed = []
    for key, label in _INPUT_LABELS.items():
        unadjusted, aje = amt(key, "unadjusted"), amt(key, "aje")
        out.append((f"{key}.audited", _r(unadjusted + aje), [
            _amount_atom("WP_ROW", f"{label} 未审数", unadjusted),
            _amount_atom("WP_ROW", f"{label} 调整", aje),
        ]))
    chains = {field: chain(field) for field in ("unadjusted", "aje")}
    for key, label in _FORMULA_ROWS:
        u, a = chains["unadjusted"][key], chains["aje"][key]
        out.append((f"{key}.audited", _r(u + a), [
            _amount_atom("WP_ROW", f"{label} 未审轧差", u),
            _amount_atom("WP_ROW", f"{label} 调整轧差", a),
        ]))
    return out


def _is_blank_rollforward(amounts: Mapping[str, Mapping[str, float]]) -> bool:
    return not any(v for entry in amounts.values() for v in entry.values())


# ── F5-1 审定表两区 ────────────────────────────────────────────────────────────


def compute_f5_adjudication(row: Mapping[str, Any]) -> Computed:
    current_unaudited = _num(row, "currentUnadjusted")
    current_aje, current_rje = _num(row, "currentAje"), _num(row, "currentRje")
    prior_unaudited = _num(row, "priorUnadjusted")
    prior_aje, prior_rje = _num(row, "priorAje"), _num(row, "priorRje")
    return [
        ("currentAdjusted", _r(current_unaudited + current_aje + current_rje), [
            _amount_atom("WP_ROW", "本期未审数", current_unaudited),
            _amount_atom("WP_ROW", "本期账项调整", current_aje),
            _amount_atom("WP_ROW", "本期重分类调整", current_rje),
        ]),
        ("priorAdjusted", _r(prior_unaudited + prior_aje + prior_rje), [
            _amount_atom("WP_ROW", "上期未审数", prior_unaudited),
            _amount_atom("WP_ROW", "上期账项调整", prior_aje),
            _amount_atom("WP_ROW", "上期重分类调整", prior_rje),
        ]),
    ]


_ADJ_AMOUNT_KEYS = (("currentUnadjusted",), ("currentAje",), ("currentRje",),
                    ("priorUnadjusted",), ("priorAje",), ("priorRje",))


def _is_blank_adj(row: Mapping[str, Any]) -> bool:
    return not any(_num(row, *keys) for keys in _ADJ_AMOUNT_KEYS)


# ── 对外入口 ───────────────────────────────────────────────────────────────────


def _rows(responses: Mapping[str, Any], item: str) -> list[Mapping[str, Any]]:
    raw = responses.get(item)
    text = raw.get("remark") if isinstance(raw, Mapping) else raw
    if not isinstance(text, str) or not text.strip():
        return []
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return []
    return [r for r in parsed if isinstance(r, Mapping)] if isinstance(parsed, list) else []


def records(wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 F5 底稿检查表的来源记录；没有数据 ⇒ []。"""
    out: list[Record] = []
    plan = (
        (MONTHLY_ITEM, "F5-2 月度明细", "product", compute_f5_monthly, _is_blank_monthly),
        (OTHER_COST_ITEM, "F5-3 其他业务成本", "item", compute_f5_other_cost, _is_blank_other_cost),
        (ADJ_MAIN_ITEM, "F5-1 审定表（主营）", "label", compute_f5_adjudication, _is_blank_adj),
        (ADJ_OTHER_ITEM, "F5-1 审定表（其他）", "label", compute_f5_adjudication, _is_blank_adj),
    )
    for item, label, label_field, compute, blank in plan:
        for row in _rows(responses, item):
            row_id = _row_id_any(row)
            if not row_id or row_id.startswith("__") or _is_summary_row(row) or blank(row):
                continue
            try:
                computed = compute(row)
            except Exception as exc:  # noqa: BLE001 —— 行结构演进 / 脏数据：跳过该行
                logger.debug("F5 检查表行重算失败 %s/%s: %s", item, row_id, exc)
                continue
            out.extend(_emit(wp_id, item, label, _row_label(row, label_field, row_id), row_id, computed))
    # F5-7 倒轧表是「一行一表」结构：整表一条记录（row_id 用公式行 mainBusinessCOGS，
    # 键形态与其他表一致 {item}:{row_id}:{field}）
    raw_rf = responses.get(ROLLFORWARD_ITEM)
    text = raw_rf.get("remark") if isinstance(raw_rf, Mapping) else raw_rf
    if isinstance(text, str) and text.strip():
        try:
            payload = json.loads(text)
        except (TypeError, ValueError):
            payload = None
        amounts = _rollforward_rows(payload)
        if not _is_blank_rollforward(amounts):
            try:
                computed = compute_f5_rollforward(amounts)
            except Exception as exc:  # noqa: BLE001
                logger.debug("F5 倒轧表重算失败: %s", exc)
            else:
                out.extend(_emit(wp_id, ROLLFORWARD_ITEM, "F5-7 成本倒轧", "成本倒轧表",
                                 "mainBusinessCOGS", computed))
    return out