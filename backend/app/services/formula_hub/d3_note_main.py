"""D3 预收账款附注主表（国企 八、38 / 上市 五、38「预收款项」）推送取数：读审定表模型，模型不完整时取试算表。

推送只写合计行（账龄 / 性质分行由底稿披露表同步）。来源（公式管理「数据链路」逐格可追溯）：

* 审定表模型完整（``d3_adjudication.gap_reason`` 为 None）且按性质合计审定 = 试算表 ⇒ 合计 ← D3-1 按性质合计期初 /
  期末审定（值键见 :mod:`d3_value_sources`）；
* 否则取试算表 2203，来源写明原因（不按不完整的审定表写 0 —— D1 复盘 §8.7 #2、D2 §8.8 同款）。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import d3_adjudication as model_mod

TOTAL_LABELS = ("合  计", "合 计", "合计")
PERIODS = (("end", "current", "期末"), ("prior", "prior", "期初"))


def total_ref(prefix: str) -> str:
    """审定表按性质合计审定数的底稿值引用（推送时换成 ``wp:{wp_id}:…``，与 d3_value_sources 同键）。"""
    return f"wp-item:D3-adj:nature-total:{prefix}-aud"


def _emit(kind: str, key: str, value: float | None, ref: str | None, side: str) -> None:
    from app.services.formula_inputs import emit

    for label in TOTAL_LABELS:
        emit(kind, key, None if value is None else round(value, 2), None if ref is None else f"{ref}#note:{label}.{side}")


def tb_gap(tb_rows: list[dict], model: Mapping[str, Any]) -> str | None:
    """审定表与试算表审定数对不上的原因；对得上或试算表没取到数返回 None。"""
    row = next((r for r in tb_rows if not r.get("is_total")), None)
    if row is None:
        return None
    for side, prefix, name in PERIODS:
        col = "ending" if side == "end" else "opening"
        if not row.get(f"{col}_resolved"):
            continue
        mine = model["nature"]["total"][prefix]["audited"]
        diff = round(mine - float(row.get(col) or 0), 2)
        if abs(diff) >= 0.01:
            return (f"D3-1 按性质合计（{name}审定）{mine:,.2f} 与试算表 {float(row.get(col) or 0):,.2f} 差 {diff:,.2f}"
                    "（已审批调整没分配到 D3-2 客户行、明细与试算表不一致，或四表辅助余额期初方向有误）")
    return None


def _model_rows(tb_rows: list[dict], model: Mapping[str, Any]) -> list[dict]:
    rows = [dict(r) for r in tb_rows]
    for side, prefix, name in PERIODS:
        col = "ending" if side == "end" else "opening"
        value = round(model["nature"]["total"][prefix]["audited"], 2)
        for row in rows:
            row[col] = value
            row[f"{col}_resolved"] = True
            row.pop(f"{col}_reason", None)
        _emit("WP_ROW", f"D3-1 审定表 · 按性质合计 · {name}审定", value, total_ref(prefix), side)
    return rows


def _tb_rows(tb_rows: list[dict], gap: str) -> list[dict]:
    from app.services.formula_inputs import emit

    emit("HINT", f"附注取试算表：{gap}"[:500], None, None)
    for row in tb_rows:
        if row.get("is_total"):
            continue
        for side, _prefix, _name in PERIODS:
            col = "ending" if side == "end" else "opening"
            if row.get(f"{col}_resolved"):
                column = "期末余额" if side == "end" else "年初余额"
                _emit("TB", f"2203|{column}", float(row[col]), "trial_balance:2203", side)
    return tb_rows


def _gap(entries: Mapping[str, Any], tb_rows: list[dict] | None, segments: Sequence[Sequence[Any]]) -> str | None:
    model = model_mod.totals_from_remarks(entries, segments)
    return model_mod.gap_reason(model) or (tb_gap(tb_rows, model) if tb_rows else None)


def note_rows(entries: Mapping[str, Any], tb_rows: list[dict], segments: Sequence[Sequence[Any]] = ()) -> list[dict]:
    """``tb_rows`` = ``note_direct.code_note_rows`` 的试算表行（2203）；没有则不推。"""
    if not tb_rows:
        return []
    gap = _gap(entries, tb_rows, segments)
    return _tb_rows(tb_rows, gap) if gap else _model_rows(tb_rows, model_mod.totals_from_remarks(entries, segments))


def warnings(entries: Mapping[str, Any], tb_rows: list[dict] | None = None,
             segments: Sequence[Sequence[Any]] = ()) -> list[str]:
    gap = _gap(entries, tb_rows, segments)
    return [f"D3：{gap}，附注主表按试算表列示"] if gap and "还没有行" not in gap else []
