"""D4 营业收入附注主表（国企 八、64「营业收入、营业成本」/ 上市 五、62「营业收入和营业成本」）推送取数。

表结构：行 主营业务 / 其他业务 / 合计，列 本期发生额 × 收入 / 成本、上期发生额 × 收入 / 成本（规则字段
``end_revenue / end_cost / prior_revenue / prior_cost``，按模板列键认列）。取数（spec d3-d4-formula-hub-linkage §4.3）：

* 收入：主营 = 试算表 6001、其他业务 = 6051（本期取本期发生额，上期取上年试算表发生额）；D4-2 / D4-3 明细完整且合计
  （未审 + 审计调整）= 试算表时来源指向 D4-1 审定表小计，否则来源写明试算表与原因；
* 成本：主营 = 6401、其他业务 = 6402（成本审定在 F 循环，D4 不另算，恒取试算表）；
* 合计行由推送引擎按「合计 = 上方各行」重算。
"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.services.formula_hub import d4_adjudication as model_mod

#: (附注行, 收入科目, 成本科目, 明细区)
LINES = (("主营业务", "6001", "6401", "main"), ("其他业务", "6051", "6402", "other"))
COST_CODES = ("6401", "6402")
PERIODS = (("end", "current", "本期"), ("prior", "prior", "上期"))


def _emit(kind: str, key: str, value: float | None, ref: str | None, label: str, side: str) -> None:
    from app.services.formula_inputs import emit

    emit(kind, key, None if value is None else round(value, 2), None if ref is None else f"{ref}#note:{label}.{side}")


def revenue_ref(section: str, prefix: str) -> str:
    return f"wp-item:D4-adj:{section}-total:{prefix}-aud"


def _value(tb_data, prior_pl, code: str, side: str) -> tuple[float, bool, str | None]:
    from app.services.formula_push.bindings.note_direct import _tb_value, opening_value

    if side == "end":
        value, ok = _tb_value(tb_data, code, "本期发生额")
        return value, ok, None
    return opening_value(tb_data, prior_pl, code)


def revenue_gap(model: Mapping[str, Any], section: str, side: str, tb_value: float) -> str | None:
    """该区该期明细合计与试算表对不上的原因；对得上返回 None。"""
    gap = model_mod.gap_reason(model, section)
    if gap:
        return gap
    prefix = "current" if side == "end" else "prior"
    mine = model["total"][section][f"{prefix}Audited"]
    diff = round(mine - tb_value, 2)
    if abs(diff) >= 0.01:
        sheet = "D4-2" if section == "main" else "D4-3"
        return (f"{sheet} 合计（{'本期' if side == 'end' else '上期'}未审 + 审计调整）{mine:,.2f} 与试算表 {tb_value:,.2f}"
                f" 差 {diff:,.2f}（明细不含重分类调整；有重分类调整时差额即重分类金额）")
    return None


def note_rows(entries: Mapping[str, Any], tb_data: Mapping[str, Mapping[str, Decimal]] | None,
              prior_pl: Any) -> list[dict]:
    """两行数据行（主营 / 其他业务）+ 合计行；试算表没取到不推。"""
    from app.services.formula_inputs import emit

    if tb_data is None:
        return []
    model = model_mod.aggregates_from_remarks(entries)
    rows: list[dict] = []
    for label, rev_code, cost_code, section in LINES:
        row: dict[str, Any] = {"key": f"D4-note-{section}", "label": label, "note_label": label, "is_total": False,
                               "is_memo": False}
        for side, prefix, name in PERIODS:
            rev, rev_ok, rev_reason = _value(tb_data, prior_pl, rev_code, side)
            cost, cost_ok, cost_reason = _value(tb_data, prior_pl, cost_code, side)
            row[f"{side}_revenue"], row[f"{side}_revenue_resolved"] = round(rev, 2), rev_ok
            row[f"{side}_cost"], row[f"{side}_cost_resolved"] = round(cost, 2), cost_ok
            for field, reason in ((f"{side}_revenue", rev_reason), (f"{side}_cost", cost_reason)):
                if reason:
                    row[f"{field}_reason"] = reason
            if rev_ok:
                gap = revenue_gap(model, section, side, rev)
                if gap is None:
                    _emit("WP_ROW", f"D4-1 审定表 · {label}收入小计 · {name}审定", rev, revenue_ref(section, prefix),
                          label, side)
                else:
                    column = "本期发生额" if side == "end" else "上年本期发生额"
                    _emit("TB", f"{rev_code}|{column}", rev, f"trial_balance:{rev_code}", label, side)
                    if "还没有行" not in gap:
                        emit("HINT", f"{label}收入取试算表：{gap}"[:500], None, None)
            if cost_ok:
                column = "本期发生额" if side == "end" else "上年本期发生额"
                _emit("TB", f"{cost_code}|{column}", cost, f"trial_balance:{cost_code}", label, side)
        rows.append(row)
    total: dict[str, Any] = {"key": "D4-note-total", "label": "合计", "note_label": "合计", "is_total": True,
                             "is_memo": False}
    for side, _prefix, _name in PERIODS:
        for kind in ("revenue", "cost"):
            field = f"{side}_{kind}"
            total[field] = round(sum(r[field] for r in rows), 2)
            total[f"{field}_resolved"] = all(r[f"{field}_resolved"] for r in rows)
    return rows + [total]


def warnings(entries: Mapping[str, Any], tb_data: Mapping[str, Mapping[str, Decimal]] | None,
             prior_pl: Any = None) -> list[str]:
    """明细完整但与试算表本期对不上时告警（附注收入跟试算表）。"""
    if tb_data is None:
        return []
    from app.services.formula_push.bindings.note_direct import _tb_value

    model = model_mod.aggregates_from_remarks(entries)
    out = []
    for label, rev_code, _cost, section in LINES:
        if not model[section]:
            continue
        rev, ok = _tb_value(tb_data, rev_code, "本期发生额")
        gap = revenue_gap(model, section, "end", rev) if ok else None
        if gap:
            out.append(f"D4：{gap}，附注{label}收入按试算表列示")
    return out
