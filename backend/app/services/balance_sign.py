"""余额按科目正常方向取正负（预填 / 取数共用）。

``tb_balance`` 的 ``opening_balance`` / ``closing_balance`` 是绝对值，方向在 ``opening_direction`` /
``closing_direction``（v2 口径）。按正常方向为正：负债类贷方余额为正、借方余额为负；资产类反之。
原先各处一律 ``abs()``，借方余额的负债子科目（待认证进项税额、多交税金、递延所得税负债借方余额）被当成正数加进来
（spec disclosure-dynamic-rows-from-workpaper R3 / R6）。

方向缺失（旧数据集）时按正常方向（即沿用 ``abs()`` 的旧口径），不猜。
"""
from __future__ import annotations

from typing import Any, Literal

Side = Literal["debit", "credit"]


def _num(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip() or 0)
    except (TypeError, ValueError):
        return 0.0


def signed_balance(value: Any, direction: Any, *, normal_side: Side) -> float:
    """余额按 ``normal_side`` 为正：方向与正常方向相反时为负；方向缺失按正常方向。"""
    amount = abs(_num(value))
    d = str(direction or "").strip().lower()
    if d in ("debit", "credit") and d != normal_side:
        return -amount
    return amount


def row_balances(row: Any, *, normal_side: Side,
                 opening_attr: str = "opening_balance", closing_attr: str = "closing_balance") -> tuple[float, float]:
    """一行 ``(期初, 期末)``，读行上的 ``opening_direction`` / ``closing_direction``（没有就按正常方向）。"""
    return (
        signed_balance(getattr(row, opening_attr, None), getattr(row, "opening_direction", None),
                       normal_side=normal_side),
        signed_balance(getattr(row, closing_attr, None), getattr(row, "closing_direction", None),
                       normal_side=normal_side),
    )
