/**
 * h8FormulaDeclarations — H8 公式元数据声明（只有注释，没有可执行代码）。
 *
 * H8-8 折旧引擎与 H8-11 折现率的实现函数定义在 H1 / H4 的共用模块
 * （useH1DepreciationEngine.ts 文件头 re-export、h4RecoverableModel.ts 从 h4 re-export）；
 * 那两个文件已挂 H1 / H4 的公式标签，把 H8 标签写进去会污染对方科目的扫描范围
 * （生成器按科目清单校验 @sheet）⇒ 这 6 条挂不进声明上方的条目落这里，写明真实执行位置。
 *
 * 这里的条目必须显式写 @symbol（页面上实际计算的标识符）与 @owner（执行这条公式的模块）。
 * 标签语法同函数旁的 JSDoc，见 backend/scripts/gen/gen_formula_meta.py。
 * 改了对应函数的算式，要同步改这里的 @formula，并重跑
 * `python backend/scripts/gen/gen_formula_meta.py --subject H8 --write`。
 */
export const H8_FORMULA_DECLARATIONS = true
// ─── H8-8 折旧测算（真身 useH1DepreciationEngine.ts，H1 共用引擎） ───────────────
/**
 * useH1DepreciationEngine.ts（H1/H8 共用折旧引擎，不在 H8 子目录扫描范围内）
 *
 * @formula (原值 − 预计净残值) ÷ 折旧期
 * @name 月折旧额(直线法)
 * @category 计算
 * @sheet H8-8
 * @id h8-8.monthly-depreciation
 * @order 20
 * @source 直线法月折旧 = (原值 − 预计净残值) ÷ 折旧期（calcStraightLine）
 * @owner useH8Depreciation
 * @symbol calcStraightLine
 */
/**
 * useH1DepreciationEngine.ts（H1/H8 共用折旧引擎，不在 H8 子目录扫描范围内）
 *
 * @formula 本期折旧=月折旧×本期计提月数；累计折旧按起止日期分段计算
 * @name 本期折旧与累计折旧
 * @category 计算
 * @sheet H8-8
 * @id h8-8.period-depreciation
 * @order 30
 * @source 本期折旧 = 月折旧 × 本期计提月数；累计折旧按起止日期分段计算（calcStraightLineTest）
 * @owner useH8Depreciation
 * @symbol calcStraightLineTest
 */
/**
 * useH1DepreciationEngine.ts（H1/H8 共用折旧引擎，不在 H8 子目录扫描范围内）
 *
 * @formula 减值日前按原月折旧、减值日后按(账面−残值)÷剩余折旧期重算
 * @name 含减值分段折旧
 * @category 计算
 * @sheet H8-8
 * @id h8-8.impairment-depreciation
 * @order 40
 * @source 含减值分段折旧：减值日前按原月折旧、减值日后按（账面 − 残值）÷ 剩余折旧期重算（calcWithImpairmentTest）
 * @owner useH8Depreciation
 * @symbol calcWithImpairmentTest
 */
// ─── H8-11 可收回金额折现率（真身 h4RecoverableModel.ts，H4 共用模型） ───────────
/**
 * h4RecoverableModel.ts（H4/H8 共用可收回金额模型，不在 H8 子目录扫描范围内）
 *
 * @formula 无风险利率 + β×(市场收益率 − 无风险利率)
 * @name 权益资本成本(CAPM)
 * @category 计算
 * @sheet H8-11
 * @id h8-11.cost-of-equity
 * @order 20
 * @source 权益资本成本（资本资产定价模型）= 无风险利率 + 贝塔 × (市场收益率 − 无风险利率)（calcCostOfEquity）
 * @owner useH8Recoverable
 * @symbol calcCostOfEquity
 */
/**
 * h4RecoverableModel.ts（H4/H8 共用可收回金额模型，不在 H8 子目录扫描范围内）
 *
 * @formula (权益/(债务+权益))×Ke + (债务/(债务+权益))×Kd×(1−税率)
 * @name 税后加权平均资本成本
 * @category 计算
 * @sheet H8-11
 * @id h8-11.wacc-after-tax
 * @order 30
 * @source 税后加权平均资本成本 = 权益占比 × 权益成本 + 债务占比 × 债务成本 × (1 − 税率)（calcWaccAfterTax）
 * @owner useH8Recoverable
 * @symbol calcWaccAfterTax
 */
/**
 * h4RecoverableModel.ts（H4/H8 共用可收回金额模型，不在 H8 子目录扫描范围内）
 *
 * @formula 由税后WACC按税率还原为税前折现率
 * @name 税前折现率
 * @category 计算
 * @sheet H8-11
 * @id h8-11.pre-tax-discount-rate
 * @order 40
 * @source 税前折现率由税后加权平均资本成本按税率还原（calcPreTaxDiscountRate）
 * @owner useH8Recoverable
 * @symbol calcPreTaxDiscountRate
 */
