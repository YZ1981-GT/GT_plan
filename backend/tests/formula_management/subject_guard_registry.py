"""公式中心科目守卫共用的「无计算」登记（非测试模块，不含用例）。

读元数据的科目把「无计算」登记从 ``app.routers.wp_surfaced_d`` 搬出后放这里（D2 起，spec
formula-center-generalization-and-coverage 任务 15.2）：本科目守卫与 D0 函证豁免守卫
``test_d0_surfaced_catalog_exemption.py`` 都从这里取，不互相 import 测试模块（测试模块改名或挪目录时 import 方会断）。
D1 的登记仍在 ``app.routers.wp_surfaced_d1``，D3~D7 仍在 ``app.routers.wp_surfaced_d``。
"""
from __future__ import annotations

#: D2 无计算的表 → 理由（守卫判据 4 证伪：其页面闭包不得引用 D2 共享计算模块的导出函数）
D2_NO_COMPUTATION: dict[str, str] = {
    "D2A": "审计程序表：只记录程序执行状态与结论",
}

#: D3 无计算的表 → 理由（spec d3-formula-center-onboarding-pilot 任务 6.2：从 wp_surfaced_d 搬出）
D3_NO_COMPUTATION: dict[str, str] = {
    "D3A": "实质性程序表：只记录程序执行状态与结论，无金额计算",
}
