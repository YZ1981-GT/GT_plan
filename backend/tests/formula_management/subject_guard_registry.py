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
#: D7 无计算的表 → 理由（spec formula-center-subject-rollout 批 1：从 wp_surfaced_d 搬出）
D7_NO_COMPUTATION: dict[str, str] = {
    "D7A": "审计程序表：只记录程序执行状态与结论",
}
#: D4 无计算的表 → 理由（spec formula-center-subject-rollout 批 1：从 wp_surfaced_d 搬出）
D4_NO_COMPUTATION: dict[str, str] = {
    "D4A": "审计程序表：只记录程序执行状态与结论",
    "D4-6": "重要指标分析：后端 d4_analysis_follow 自动写种子，页面只展示",
    "D4-13": "ERP 系统核对：逐行核对记录，无聚合公式",
    "D4-20": "销售退货检查：检查记录，无聚合公式",
    "D4-22A": "IPO 审计程序表：只记录程序执行状态与结论",
    "D4-22": "IPO 重要指标分析：展示表，无独立公式",
    "D4-24": "第三方回款检查：检查记录，无聚合公式",
    "D4-25": "经销商检查：检查记录，无聚合公式",
    "D4-26": "境外销售收入检查：检查记录，无聚合公式",
    "D4-27": "未披露关联方识别：识别记录，无聚合公式",
    "D4-28": "客户信息核查清单：清单类，无聚合公式",
    "D4-31T": "访谈记录模板：示例模板，无数据",
    # 迁移时删掉的幽灵条目（「审定数」只因类型引用落进页面闭包）后，D4-5 只剩问卷式段落评价
    "D4-5": "会计政策检查：问卷式段落评价，无数值公式",
}
#: D5 无计算的表 → 理由（spec formula-center-subject-rollout 批 1：从 wp_surfaced_d 搬出）
D5_NO_COMPUTATION: dict[str, str] = {
    "D5A": "审计程序表：只记录程序执行状态与结论",
}
#: D6 无计算的表 → 理由（spec formula-center-subject-rollout 批 1：从 wp_surfaced_d 搬出）
D6_NO_COMPUTATION: dict[str, str] = {
    "D6A": "实质性程序表：只记录程序执行状态与结论",
    "D6-7": "减值准备会计政策检查：问卷式段落评价，无数值公式",
}
#: F3 无计算的表 → 理由（spec formula-center-subject-rollout 批 2：从 test_f3_surfaced_catalog_parity 搬出）
F3_NO_COMPUTATION: dict[str, str] = {
    "F3A": "审计程序表：只记录程序执行状态与结论",
}
#: F4 无计算的表 → 理由（spec formula-center-subject-rollout 批 2：从 test_f4_surfaced_catalog_parity 搬出）
F4_NO_COMPUTATION: dict[str, str] = {
    "F4A": "审计程序表：只记录程序执行状态与结论",
}
#: F5 无计算的表 → 理由（spec formula-center-subject-rollout 批 2：从 test_f5_surfaced_catalog_parity 搬出）
F5_NO_COMPUTATION: dict[str, str] = {
    "F5A": "审计程序表：只记录程序执行状态与结论",
}
