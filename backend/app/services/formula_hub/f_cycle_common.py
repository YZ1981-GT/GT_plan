"""F 循环伴生模块共用的纯函数（无任何 formula_hub 依赖，可在任意位置 import，不会成环）。"""
from __future__ import annotations

from app.services._decimal_helpers import round_cents


def js_round2(value: float) -> float:
    """页面金额按分取整（前端 ``roundCents``）的后端同式，算法见 :func:`round_cents`。

    名字沿用（十余个值来源模块按 ``_r`` 引用）。原实现 ``floor(x * 100 + 0.5) / 100`` 复刻的是旧前端
    ``Math.round(v * 100) / 100``（二进制先乘 100：1.005 → 1.00），前端统一为 ``roundCents`` 后同步改。
    不用 Python ``round``：它是银行家舍入，0.125 → 0.12，而页面是 0.13。
    """
    return round_cents(value)
