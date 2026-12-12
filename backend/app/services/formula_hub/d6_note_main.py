"""D6 合同资产附注主表（国企 八、11「合同资产情况」/ 上市 五、10「合同资产」）推送取数（spec d5-d6-d7 §5）。

附注表是六列：期末 / 期初 × 账面余额 / 减值准备 / 账面价值（列键 ``end_book_balance / end_impairment /
end_book_value / prior_*``）；原规则只声明 ``end_amount / prior_amount``，这张表从未写对。推送只写「合计」行（单项 /
组合分行由底稿披露表同步）：

* 审定表模型完整（D6-2 有行）且原值合计 = 试算表 1141、坏账准备合计 = 试算表 1142 + 1231-05 ⇒ 账面余额 ← D6-1 原值
  合计审定、减值准备 ← D6-1 坏账准备合计审定、账面价值 = 二者之差；
* 否则取试算表并写明原因。
"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.services.formula_hub import d6_adjudication as model_mod

GROSS_CODES = ("1141",)
PROVISION_CODES = ("1142", "1231-05")
PERIODS = (("end", "current", "期末", "期末余额"), ("prior", "prior", "期初", "年初余额"))
FIELDS = ("book_balance", "impairment", "book_value")


def _tb(tb_data: Mapping[str, Mapping[str, Decimal]] | None, codes: tuple[str, ...], column: str) -> tuple[float, bool]:
    found = [tb_data[c] for c in codes if tb_data and c in tb_data]
    return float(sum(Decimal(str(b.get(column, 0) or 0)) for b in found)), bool(found)


def tb_gap(tb_data: Mapping[str, Mapping[str, Decimal]] | None, model: Mapping[str, Any]) -> str | None:
    for _side, prefix, name, column in PERIODS:
        for what, codes, block in (("原值", GROSS_CODES, "gross"), ("坏账准备", PROVISION_CODES, "provision")):
            value, ok = _tb(tb_data, codes, column)
            if not ok:
                continue
            mine = model[block]["total"][prefix]["audited"]
            diff = round(mine - value, 2)
            if abs(diff) >= 0.01:
                return (f"D6-1 {what}合计（{name}审定）{mine:,.2f} 与试算表 {value:,.2f} 差 {diff:,.2f}"
                        "（已审批调整没分配到 D6-2 / D6-3、明细与试算表不一致）")
    return None


def _gap(entries: Mapping[str, Any], tb_data) -> str | None:
    model = model_mod.totals_from_remarks(entries)
    return model_mod.gap_reason(model) or tb_gap(tb_data, model)


def note_rows(entries: Mapping[str, Any], tb_data: Mapping[str, Mapping[str, Decimal]] | None) -> list[dict]:
    from app.services.formula_inputs import emit

    if tb_data is None:
        return []
    gap = _gap(entries, tb_data)
    model = None if gap else model_mod.totals_from_remarks(entries)
    row: dict[str, Any] = {"key": "D6-note-total", "note_label": "合计", "label": "合计", "is_total": False,
                           "is_memo": False, "match_total": True}
    if gap:
        emit("HINT", f"附注取试算表：{gap}"[:500], None, None)
    for side, prefix, name, column in PERIODS:
        if model is not None:
            gross, provision = model["gross"]["total"][prefix]["audited"], model["provision"]["total"][prefix]["audited"]
            ok = True
            for field, label, block in (("book_balance", "原值合计", "block1"), ("impairment", "坏账准备合计", "block2")):
                emit("WP_ROW", f"D6-1 审定表 · {label} · {name}审定", round(gross if block == "block1" else provision, 2),
                     f"wp-item:D6-adj:{block}-total:{prefix}-aud#note:合计.{side}")
        else:
            gross, ok = _tb(tb_data, GROSS_CODES, column)
            provision, _p_ok = _tb(tb_data, PROVISION_CODES, column)
            for codes, value in ((GROSS_CODES, gross), (PROVISION_CODES, provision)):
                for code in codes:
                    if code in tb_data:
                        emit("TB", f"{code}|{column}", float(tb_data[code].get(column, 0) or 0),
                             f"trial_balance:{code}#note:合计.{side}")
        for field, value in (("book_balance", gross), ("impairment", provision), ("book_value", gross - provision)):
            row[f"{side}_{field}"] = round(value, 2)
            row[f"{side}_{field}_resolved"] = ok
    return [row] if row["end_book_balance_resolved"] or row["prior_book_balance_resolved"] else []


def warnings(entries: Mapping[str, Any], tb_data=None) -> list[str]:
    gap = _gap(entries, tb_data)
    return [f"D6：{gap}，附注主表按试算表列示"] if gap and "还没有行" not in gap else []
