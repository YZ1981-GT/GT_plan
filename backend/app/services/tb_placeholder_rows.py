# -*- coding: utf-8 -*-
"""拿掉试算表里没有映射余额的示例明细。

科目对应把客户科目归到标准码，报表行和底稿都按这些码取数。标准科目表里的
示例明细（人民币存款、直接材料）没有余额却挂在上级下面，上级就会变成空骨架。
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.services.tb_leaf_codes import LEAF_DIFF_TOLERANCE, unmapped_detail_codes


def _still_used(row) -> Decimal:
    for value in (
        row.unadjusted_amount, row.opening_balance,
        row.aje_adjustment, row.rje_adjustment, row.wp_adjustment,
    ):
        number = Decimal("0") if value is None else value
        if abs(number) > LEAF_DIFF_TOLERANCE:
            return Decimal("1")
    return Decimal("0")


def drop_unmapped_detail_rows(existing_rows: dict, new_rows: list, mapped) -> list:
    """软删已有的空示例明细，并去掉准备新建的同类行。返回仍要插入的新行。"""
    presence = {code: _still_used(existing_rows[code]) for code in existing_rows}
    for row in new_rows:
        presence[row.standard_account_code] = _still_used(row)
    drop = unmapped_detail_codes(presence, mapped)
    if not drop:
        return new_rows
    now = datetime.now(timezone.utc)
    for code in drop:
        row = existing_rows.get(code)
        if row is not None:
            row.is_deleted = True
            row.deleted_at = now
    return [row for row in new_rows if row.standard_account_code not in drop]
