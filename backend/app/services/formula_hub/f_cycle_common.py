"""F 循环伴生模块共用的纯函数（无任何 formula_hub 依赖，可在任意位置 import，不会成环）。"""
from __future__ import annotations

import math


def js_round2(value: float) -> float:
    """JS ``Math.round(v * 100) / 100``：四舍五入到正无穷方向（``floor(x + 0.5)``）。

    不用 Python ``round``：它是银行家舍入，0.125 → 0.12，而页面是 0.13（差 0.01）。
    """
    return math.floor(value * 100 + 0.5) / 100
