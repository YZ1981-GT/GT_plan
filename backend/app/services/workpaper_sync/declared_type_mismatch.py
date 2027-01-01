# -*- coding: utf-8 -*-
"""契约类型读不懂时，按原值判断是不是同一个数。

N5 明细 F10 的税率 0.25 落在 text 备注列。``normalize_value`` 拒绝 float，
但提交与反读可以是同一个数。往返等值与客户端刷新共用这一处，
两边都不 import 对方。
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


def same_declared_type_mismatch(left: Any, right: Any) -> bool:
    """规范化失败时，两侧原值是否仍是同一个值。

    同类型逐字相等，或两边都是同一个数（float / Decimal / 数字字符串）。
    bool 不与 0/1 判等。读不懂就返回 False，调用方保持 fail closed。
    """
    if type(left) is type(right) and left == right:
        return True
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    try:
        return Decimal(str(left)) == Decimal(str(right))
    except (InvalidOperation, ValueError, TypeError):
        return False
