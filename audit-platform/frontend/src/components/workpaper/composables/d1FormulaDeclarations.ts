/**
 * d1FormulaDeclarations — D1 公式元数据声明（只有注释，没有可执行代码）
 *
 * D1 公式标签原则上写在执行它的代码正上方（composable 内缩进的 computed / 函数也能挂，扫描器
 * `_DECL_RE` 匹配注释块后紧跟的 const / let / function）；spec d1-formula-center-value-and-binding-closure
 * 任务 2.1 已把其余条目搬回各 composable。这里只留**挂不到声明上**的条目，每条写明理由：
 *
 * - d1-4.net-provision（本期净计提，推送 G14）：执行函数 calcSourceEclProfitLoss 定义在
 *   gCycleSourceEcl.ts（G 循环共用），不在 D1 扫描范围 SCAN_GLOBS 内；不把共用文件加进扫描范围，
 *   以免扫到其他循环的标签（spec 决策 D1）。
 *
 * 这里的条目必须显式写 @symbol（页面上实际计算的标识符）与 @owner（执行这条公式的模块）。
 * 标签语法同函数旁的 JSDoc，见 backend/scripts/gen/gen_d1_formula_meta.py。
 * 改了对应函数的算式，要同步改这里的 @formula，并重跑
 * `python backend/scripts/gen/gen_d1_formula_meta.py --write`。
 */
export const D1_FORMULA_DECLARATIONS = true

// ─── D1-4 ────────────────────────────────────────────────────────

/**
 * gCycleSourceEcl.ts（G 循环共用，不在 D1 扫描范围）
 *
 * @formula 本表小计本期计提 − |本期转回|
 * @name 本期净计提（推送 G14）
 * @category 计算
 * @sheet D1-4
 * @id d1-4.net-provision
 * @order 80
 * @source 计入信用减值损失（calcSourceEclProfitLoss）
 * @owner useD1BadDebt
 * @symbol calcSourceEclProfitLoss
 */
