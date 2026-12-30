"""K1 其他应收款附注主表期末：K1-1 审定表与试算表对不上时按试算表列示（spec trim-review-followup-closure R2）。

与 D2 / D3 / D7 的 ``*_note_main`` 同一原则：附注是报表的附注，审定表模型与试算表审定数不一致时附注主表跟试算表
（与报表同数），差额写进值来源与推送告警，等审定表编完再改回取审定表。原先只要 K1-1 存过任何条目就取模型净值，
批准调整分录、统一刷新后附注不变；2026-12-30 真库 7 个有 K1 的项目里 6 个 K1-1 净值与试算表不一致。

试算表是正数口径：其他应收款净值 = 原值（1221）− 其他应收款坏账准备（1231-03），只用 ``tb_data``
（``{标准码: {"期末余额": Decimal, …}}``）。
"""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.services._decimal_helpers import round_cents
from app.services.formula_push.bindings import k1_calc
from app.services.four_table.k_cycle_specs import K_CYCLE_SPECS

GROSS_CODE: str = K_CYCLE_SPECS["K1"].fallback_standard
PROVISION_CODES: tuple[str, ...] = tuple(K_CYCLE_SPECS["K1"].fallback_provision)
NOTE_LABEL = "其他应收款"
_TOL = 0.01
_REASON = "（已审批调整没带入 K1-1、试算表还没按调整重算，或组合行与试算表不一致）"

TbData = Mapping[str, Mapping[str, Decimal]]


def _tb(tb_data: TbData, code: str, column: str = "期末余额") -> float:
    return float(tb_data.get(code, {}).get(column, Decimal("0")) or 0)


def tb_net(tb_data: TbData, column: str = "期末余额") -> float:
    """试算表其他应收款净值（原值 − 其他应收款坏账准备）。"""
    return round_cents(_tb(tb_data, GROSS_CODE, column) - sum(_tb(tb_data, c, column) for c in PROVISION_CODES))


def tb_gap(entries: Mapping[str, Any], tb_data: TbData | None) -> str | None:
    """K1-1 原值 / 坏账准备审定合计与试算表期末对不上的原因；对得上、试算表没取到或 K1-1 没存过条目返回 None。"""
    if tb_data is None or not k1_calc.has_audited_inputs(entries):
        return None
    parts: list[str] = []
    for what, mine, code, tb_value in (
        ("原值审定合计", k1_calc.audited_receivable(entries), GROSS_CODE, _tb(tb_data, GROSS_CODE)),
        ("坏账准备审定合计", k1_calc.audited_baddebt(entries), "/".join(PROVISION_CODES),
         sum(_tb(tb_data, c) for c in PROVISION_CODES)),
    ):
        diff = round_cents(mine - tb_value)
        if abs(diff) >= _TOL:
            parts.append(f"K1-1 {what} {mine:,.2f} 与试算表 {code} {tb_value:,.2f} 差 {diff:,.2f}")
    return "；".join(parts) + _REASON if parts else None


def note_ending(entries: Mapping[str, Any], tb_data: TbData | None) -> tuple[float, bool]:
    """附注主表期末 ``(值, 是否取到)``。

    K1-1 没存过条目 ⇒ 试算表净值（试算表也没取到 ⇒ 未取到，引擎跳过不写 0）；
    试算表没取到 ⇒ K1-1 审定净值；两边对得上 ⇒ K1-1 审定净值；对不上 ⇒ 试算表净值，并记来源与原因。
    """
    if not k1_calc.has_audited_inputs(entries):
        return (tb_net(tb_data), True) if tb_data is not None else (0.0, False)
    gap = tb_gap(entries, tb_data)
    if gap is None:
        return k1_calc.audited_net(entries), True
    _emit_tb_sources(tb_data, gap)
    return tb_net(tb_data), True


def _emit_tb_sources(tb_data: TbData, gap: str) -> None:
    from app.services.formula_inputs import emit

    emit("HINT", f"附注取试算表：{gap}"[:500], None, None)
    for code in (GROSS_CODE, *PROVISION_CODES):
        emit("TB", f"{code}|期末余额", round(_tb(tb_data, code), 2),
             f"trial_balance:{code}#note:{NOTE_LABEL}.end")


def warnings(entries: Mapping[str, Any], tb_data: TbData | None) -> list[str]:
    gap = tb_gap(entries, tb_data)
    return [f"K1：{gap}，附注主表按试算表列示"] if gap else []
