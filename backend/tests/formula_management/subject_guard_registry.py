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
#: F1 无计算的表 → 理由（spec formula-center-subject-rollout 批 2 遗留退役：从 wp_surfaced_f 搬出）
F1_NO_COMPUTATION: dict[str, str] = {
    "F1A": "审计程序表：只记录程序执行状态与结论",
}
#: E1 无计算的表 → 理由（spec formula-center-subject-rollout 批 2 遗留退役：元数据 56 条覆盖 14 表，
#: 页签清单其余表登记于此。E1A/E26A 程序表与 5 张 IPO/信用报告/承诺书表无页面数值计算）
E1_NO_COMPUTATION: dict[str, str] = {
    "E1A": "审计程序表：只记录程序执行状态与结论",
    "E26A": "实质性程序表：只记录程序执行状态与结论",
    "E1-9": "银行存单盘点表：只登记存单要素与金额清单，差异核对在 E1-1 审定表",
    "E1-11": "银行账户情况承诺：被审计单位书面承诺，无计算",
    "E1-18": "企业信用报告信息查询记录：查询记录登记，无计算",
    "E1-19": "企业信用报告信息与账面核对记录：人工核对记录，无页面公式",
    "E1-23": "收支检查情况表：凭证级逐笔录入（方向/科目/金额/是否异常手工勾选），无聚合公式",
    "E1-27": "现金截止测试：凭证逐笔核对标记，无聚合公式",
    "E1-28": "现金收支检查表：凭证级逐笔录入，无聚合公式",
    "E1-29": "银行账户分析：清单登记与人工分析，无页面公式",
    "E1-30": "存款规模与利息收入匹配性分析：人工分析记录，无页面公式",
    "E1-31": "银行流水双向核对表：流水逐笔双向标记，无聚合公式",
    "E1-32": "董监高及关键岗位流水核查：流水核查记录，无页面公式",
}
#: F2 无计算的表 → 理由（spec formula-center-subject-rollout 批 2 遗留退役：元数据只覆盖有真实公式
#: 依据的核心 sheet；其余表（监盘/截止/检查/关联方核查等）多为登记/问卷/人工核对，无页面聚合公式）
#: F2 无计算的表 → 理由（spec formula-center-subject-rollout 批 2 退役稿；2026-12-19 F-3 现扫修正：
#: 原 44 键里 24 键「无独立公式」的主张被页面闭包证伪——明细/截止/检查/分析/估值/Special 各组
#: 页面闭包经各自 composable 引擎有真实计算，只是 @formula 标签未搬、元数据未生成条目。
#: 修正后只留真无计算的 20 键；有计算的 24 键移到 F2 守卫的 ``pending_tag_migration``（第四态）。
#: 证据：tmp_formula_audit/_probe_f2all.py / _probe_f2spe.py（2026-12-19 现扫）。
F2_NO_COMPUTATION: dict[str, str] = {
    "F2A": "审计程序表：只记录程序执行状态与结论",
    "F2-16": "会计政策、核算流程：政策登记，无计算",
    "F2-21A": "存货监盘程序表：只记录程序执行状态与结论",
    "F2-21": "盘点计划问卷：问卷登记，无计算",
    "F2-22": "监盘计划：计划登记，无计算",
    "F2-23": "监盘小结：小结登记，无计算",
    "F2-24": "存货账面余额与仓储台账核对记录：人工核对记录（闭包仅经监盘 OCR 的 parseNum 纯转换，无聚合公式）",
    "F2-25": "抽盘结果汇总表：抽盘结果登记（同上，仅 parseNum 纯转换）",
    "F2-26": "盘点倒轧表：倒轧由页面按盘点数据现算展示，无持久公式条目（引擎导出仅 parseNum 纯转换）",
    "F2-55A": "合同履约成本实质性程序表：只记录程序执行状态与结论",
    "F2-61A": "程序表：只记录程序执行状态与结论",
    "F2-63": "存货产量与产能、能耗分析表：分析记录，无页面公式",
    "F2-65": "关联方采购定价公允性核查（询价函）：核查记录，无页面公式",
    "F2-66": "关联方采购定价公允性核查（市场价）：核查记录，无页面公式",
    "F2-67": "识别未披露的关联方：识别记录，无聚合公式",
    "F2-68": "重要供应商结构分析：结构分析记录，无页面公式",
    "F2-69": "供应商核查清单：核查清单登记，无聚合公式",
    "F2-70": "供应商信息核查表：信息核查登记，无聚合公式",
    "F2-71": "供应商访谈记录汇总表：访谈记录登记，无聚合公式",
    "F2-72": "供应商访谈记录：访谈记录登记，无聚合公式",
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

#: G1 无计算的表 → 理由（spec g-cycle-formula-second-tier-closure 波次 1 修订：
#: G1-4/G1-7/G1-11 核实有真计算已移出并补条目；G1-9/G1-14 页面仅引用数值清洗工具 parseNum
#: 无派生公式，属判据对「工具函数清洗」的已知边界，理由写明供审计员理解）
G1_NO_COMPUTATION: dict[str, str] = {
    "G1A": "实质性程序表：只记录程序执行状态与结论",
    "G1-8": "业务模式分析：人工判断记录，无页面公式",
    "G1-9": "分类的适当性检查表：检查项逐行判断，仅数值清洗工具、无派生公式",
    "G1-10": "合同现金流量特征分析：人工判断记录，无页面公式",
    "G1-14": "衍生金融工具核查表：核查记录登记，仅数值清洗工具、无派生公式",
}
#: G2 无计算的表 → 理由（spec g-cycle-formula-second-tier-closure 波次 1 修订：
#: G2-3/G2-6/G2-8 核实有真计算已补条目；G2-7 页签与 G2-3 共用同一页面组件
#: G2TabBadDebtDetail.vue，改走 shared_sheets 共用 G2-3 的条目，不再登记「无计算」）
G2_NO_COMPUTATION: dict[str, str] = {
    "G2A": "实质性程序表：只记录程序执行状态与结论",
}
#: G3 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 2 张表，多为程序表 / 检查记录 / 人工判断登记）
G3_NO_COMPUTATION: dict[str, str] = {
    "G3A": "实质性程序表：只记录程序执行状态与结论",
    "G3-4": "测算及检查表：测算记录登记，无页面聚合公式",
}
#: G4 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 7 张表，多为程序表 / 检查记录 / 人工判断登记）
G4_NO_COMPUTATION: dict[str, str] = {
    "G4A": "实质性程序表：只记录程序执行状态与结论",
    "G4-5": "业务模式分析：人工判断记录，无页面公式",
    "G4-6": "合同现金流量特征分析：人工判断记录，无页面公式",
    "G4-7": "有价证券盘点表：盘点结果登记，无聚合公式",
    "G4-8": "盘点倒轧表：倒轧由页面按盘点数据现算展示，无持久公式条目",
    "G4-12": "减值准备转回、核销检查表：检查记录登记，无聚合公式",
    "G4-13": "凭证检查表：凭证逐笔核对标记，无聚合公式",
}
#: G5 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 8 张表，多为程序表 / 检查记录 / 人工判断登记）
G5_NO_COMPUTATION: dict[str, str] = {
    "G5A": "实质性程序表：只记录程序执行状态与结论",
    "G5-7": "保理业务核查表：核查记录登记，无聚合公式",
    "G5-8": "会计政策检查表：问卷式段落评价，无数值公式",
    "G5-9": "三阶段划分：阶段判断记录，无聚合公式",
    "G5-10": "坏账准备测算表：测算记录登记，元数据条目挂在减值测算表",
    "G5-11": "坏账准备转回核销检查表：检查记录登记，无聚合公式",
    "G5-12": "凭证检查表：凭证逐笔核对标记，无聚合公式",
}
#: G6 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 12 张表，多为程序表 / 检查记录 / 人工判断登记）
G6_NO_COMPUTATION: dict[str, str] = {
    "G6A": "实质性程序表：只记录程序执行状态与结论",
    "G6-5": "公允价值测试表：测试记录登记，无页面聚合公式",
    "G6-6": "利息测算表：测算记录登记，元数据条目挂在利息测算相关页",
    "G6-7": "业务模式分析：人工判断记录，无页面公式",
    "G6-8": "合同现金流量特征分析：人工判断记录，无页面公式",
    "G6-9": "有价证券盘点表：盘点结果登记，无聚合公式",
    "G6-10": "盘点倒轧表：倒轧由页面按盘点数据现算展示，无持久公式条目",
}
#: G7 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 1 张表，多为程序表 / 检查记录 / 人工判断登记）
G7_NO_COMPUTATION: dict[str, str] = {
    "G7A": "实质性程序表：只记录程序执行状态与结论",
}
#: G8 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 3 张表，多为程序表 / 检查记录 / 人工判断登记）
G8_NO_COMPUTATION: dict[str, str] = {
    "G8A": "实质性程序表：只记录程序执行状态与结论",
}
#: G9 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 3 张表，多为程序表 / 检查记录 / 人工判断登记）
G9_NO_COMPUTATION: dict[str, str] = {
    "G9A": "实质性程序表：只记录程序执行状态与结论",
}
#: G10 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 5 张表，多为程序表 / 检查记录 / 人工判断登记）
G10_NO_COMPUTATION: dict[str, str] = {
    "G10A": "实质性程序表：只记录程序执行状态与结论",
}
#: G11 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 1 张表；G11-5 凭证检查表 2026-12-18 已补 g11-5.credit-total
#: 条目——页面真用 calcSubtotal 算贷方合计，「无计算」登记不成立，照 G10-8 先例撤登记补条目）
G11_NO_COMPUTATION: dict[str, str] = {
    "G11A": "实质性程序表：只记录程序执行状态与结论",
}
#: G12 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 1 张表；G12-4 公允价值测试表 2026-12-18 已补 g12-4.fv-change
#: 条目、G12-6 凭证检查表已补 g12-6.is-debit-credit-balanced 条目——两表页面都真用
#: 共享计算（calcFVChange / calcSubtotal+isBalanced），「无计算」登记不成立，
#: 照 G10-8 先例撤登记补条目）
G12_NO_COMPUTATION: dict[str, str] = {
    "G12A": "审计程序表：只记录程序执行状态与结论",
}
#: G13 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 1 张表，多为程序表 / 检查记录 / 人工判断登记）
G13_NO_COMPUTATION: dict[str, str] = {
    "G13A": "审计程序表：只记录程序执行状态与结论",
}
#: G14 无计算的表 → 理由（spec formula-center-subject-rollout 批 3：现扫页签清单
#: 减去元数据覆盖后的 1 张表，多为程序表 / 检查记录 / 人工判断登记）
G14_NO_COMPUTATION: dict[str, str] = {
    "G14A": "审计程序表：只记录程序执行状态与结论",
}
#: H 循环十科（spec h-cycle-formula-second-tier-closure 任务 5.3，2026-12-18 现算：
#: 各守卫页签清单（*FormulaSheets.ts）减 h{c}.json 元数据覆盖 sheets 与 shared_sheets；
#: 程序表 / 监盘等宿主分发键经守卫 _HOST_ONLY_KEYS 剔除、本就不进公式中心页签清单）。
#: 十科元数据 @sheet 已全覆盖各自页签清单 ⇒ 「无计算」候选集全部为空；
#: 按「registry 无就地空表」验收，以下登记为空表并注明依据，后续科目录入新页签时在此补登记。
H1_NO_COMPUTATION: dict[str, str] = {}
#: H1 例外：H1-4 / H1-5 在页签清单里但元数据无条目，登记在守卫文件本地（其闭包引用
#: useH1FormulaEngine 共享计算模块，迁入 registry 会触发骨架共享模块判据，见守卫文件注释）。
H2_NO_COMPUTATION: dict[str, str] = {}
H3_NO_COMPUTATION: dict[str, str] = {}
H4_NO_COMPUTATION: dict[str, str] = {}
H5_NO_COMPUTATION: dict[str, str] = {}
H6_NO_COMPUTATION: dict[str, str] = {}
#: H7 例外：前端审定表未实现（extract Unavailable，spec 复核修订 #2），页签清单只含
#: 已实现的 H7-1/H7-2/H7-11/H7-14 四表且元数据全覆盖，无「无计算」候选。
H7_NO_COMPUTATION: dict[str, str] = {}
H8_NO_COMPUTATION: dict[str, str] = {}
#: H9 例外：审定值在 conclusion 列（spec 复核修订 #2），现算候选集为空。
H9_NO_COMPUTATION: dict[str, str] = {}
H10_NO_COMPUTATION: dict[str, str] = {}
#: I1 无计算的表 → 理由（spec i-cycle-formula-second-tier-closure 波次 5.3：
#: roster 含程序表 I1A，宿主 GtI1IntangibleAssets.vue 用共享组件 CycleTabProcedure 渲染）
I1_NO_COMPUTATION: dict[str, str] = {
    "I1A": "实质性程序表：只记录程序执行状态与结论",
}
#: I2 无计算的表 → 理由（同上，宿主 GtI2DevelopmentExpenditure.vue 用 CycleTabProcedure）
I2_NO_COMPUTATION: dict[str, str] = {
    "I2A": "实质性程序表：只记录程序执行状态与结论",
}
#: I3 无计算的表 → 理由（同上；特例：宿主 GtI3Goodwill.vue 程序表走 GtOnlyOfficeSheet OO fallback；
#: I3-8 复核公司减值测试过程：检查项清单 + 结论登记页（crossSheetWarnings 只读跨表告警），无派生公式）
I3_NO_COMPUTATION: dict[str, str] = {
    "I3A": "实质性程序表：只记录程序执行状态与结论",
    "I3-8": "复核公司减值测试过程及结论：检查项清单与结论登记，无派生公式",
}
#: I4 无计算的表 → 理由（同上，宿主 GtI4LongTermPrepaid.vue 用 CycleTabProcedure；
#: I4-6/I4-7 摊销测算表元数据条目已删——JSDoc 死标签清理，页面实现走 useI4AmortizationEngine 纯函数）
I4_NO_COMPUTATION: dict[str, str] = {
    "I4A": "实质性程序表：只记录程序执行状态与结论",
    "I4-6": "摊销测算（直线法）：整行测算引擎纯函数（useI4AmortizationEngine），无公式元数据条目",
    "I4-7": "摊销测算（工作量法）：测算纯函数（useI4AmortizationEngine），无公式元数据条目",
}
#: I5 无计算的表 → 理由（同上，宿主 GtI5OtherNoncurrentAssets.vue 用 CycleTabProcedure）
I5_NO_COMPUTATION: dict[str, str] = {
    "I5A": "实质性程序表：只记录程序执行状态与结论",
}
#: I6 无计算的表 → 理由（同上，宿主 GtI6ResearchDevelopmentExpense.vue 用 CycleTabProcedure；
#: I6-6 不登记：其页面闭包经 useCycleCutoff → useI2FormulaEngine 真实调用跨期/金额计算函数
#: （calcDateDiffDays / isCrossPeriod / calcCrossPeriodAmount），证伪判据成立，不是「无计算」表）
I6_NO_COMPUTATION: dict[str, str] = {
    "I6A": "实质性程序表：只记录程序执行状态与结论",
}


#: L1 无计算的表 → 理由（spec l-cycle-formula-second-tier-closure 波次 5.1：
#: 页签清单 − 元数据覆盖现算，八科候选全部只有程序表 L{c}A；宿主 GtL*.vue 程序表页签
#: 经 CycleTabProcedure 共享组件渲染，闭包无计算函数引用）
L1_NO_COMPUTATION: dict[str, str] = {
    "L1A": "实质性程序表：只记录程序执行状态与结论",
}
L2_NO_COMPUTATION: dict[str, str] = {
    "L2A": "实质性程序表：只记录程序执行状态与结论",
}
L3_NO_COMPUTATION: dict[str, str] = {
    "L3A": "实质性程序表：只记录程序执行状态与结论",
}
L4_NO_COMPUTATION: dict[str, str] = {
    "L4A": "实质性程序表：只记录程序执行状态与结论",
}
L5_NO_COMPUTATION: dict[str, str] = {
    "L5A": "实质性程序表：只记录程序执行状态与结论",
}
L6_NO_COMPUTATION: dict[str, str] = {
    "L6A": "实质性程序表：只记录程序执行状态与结论",
}
L7_NO_COMPUTATION: dict[str, str] = {
    "L7A": "实质性程序表：只记录程序执行状态与结论",
}
L8_NO_COMPUTATION: dict[str, str] = {
    "L8A": "实质性程序表：只记录程序执行状态与结论",
}
#: M1~M10 无计算的表 → 理由（spec m-n-cycle-formula-second-tier-closure 波次 5.2：
#: 页签清单 − 元数据覆盖现算十五科候选全部只有程序表 M{c}A；宿主 GtM*.vue 程序表页签
#: 经 CycleTabProcedure 共享组件渲染，闭包无计算函数引用）
M1_NO_COMPUTATION: dict[str, str] = {
    "M1A": "审计程序表：只记录程序执行状态与结论",
}
M2_NO_COMPUTATION: dict[str, str] = {
    "M2A": "审计程序表：只记录程序执行状态与结论",
}
M3_NO_COMPUTATION: dict[str, str] = {
    "M3A": "审计程序表：只记录程序执行状态与结论",
}
M4_NO_COMPUTATION: dict[str, str] = {
    "M4A": "审计程序表：只记录程序执行状态与结论",
}
M5_NO_COMPUTATION: dict[str, str] = {
    "M5A": "审计程序表：只记录程序执行状态与结论",
}
M6_NO_COMPUTATION: dict[str, str] = {
    "M6A": "审计程序表：只记录程序执行状态与结论",
}
M7_NO_COMPUTATION: dict[str, str] = {
    "M7A": "审计程序表：只记录程序执行状态与结论",
}
M8_NO_COMPUTATION: dict[str, str] = {
    "M8A": "审计程序表：只记录程序执行状态与结论",
}
M9_NO_COMPUTATION: dict[str, str] = {
    "M9A": "审计程序表：只记录程序执行状态与结论",
}
M10_NO_COMPUTATION: dict[str, str] = {
    "M10A": "审计程序表：只记录程序执行状态与结论",
}
#: N1~N5 无计算的表 → 理由（同上；N1A 在 N1 守卫 roster 里、其余四科程序表键在各自页签清单）
N1_NO_COMPUTATION: dict[str, str] = {
    "N1A": "审计程序表：只记录程序执行状态与结论",
}
N2_NO_COMPUTATION: dict[str, str] = {
    "N2A": "审计程序表：只记录程序执行状态与结论",
}
N3_NO_COMPUTATION: dict[str, str] = {
    "N3A": "审计程序表：只记录程序执行状态与结论",
}
N4_NO_COMPUTATION: dict[str, str] = {
    "N4A": "审计程序表：只记录程序执行状态与结论",
}
N5_NO_COMPUTATION: dict[str, str] = {
    "N5A": "审计程序表：只记录程序执行状态与结论",
}