/**
 * d4FormulaDeclarations — D4 公式元数据声明（只有注释，没有可执行代码）
 *
 * D4 公式标签原则上写在执行它的代码正上方。这里只留**挂不到前端声明上**的条目：
 *
 * - d4-4.approved-adjustment-bringin（已审批调整带入明细）：执行代码只在后端
 *   `app.services.formula_hub.d4_adjustment_bringin`（统一刷新时把已审批 6001 调整按产品带入 D4-2 本期审计调整、
 *   6051 调整按项目带入 D4-3 账项调整），前端没有可挂标签的计算声明。原「D4-4 调整分录按科目分拆回写 D4-1」
 *   挂的前端 computed 全仓零调用、借贷方向与收入科目相反，已不登记。
 *
 * 这里的条目必须显式写 @symbol（实际计算的标识符）与 @owner（后端实现以 `backend:` 开头）。
 * 改了后端对应函数的算式，要同步改这里的 @formula，并重跑
 * `python backend/scripts/gen/gen_formula_meta.py --subject D4 --write`。
 *
 * @formula 已审批 6001 调整按产品带入 D4-2 本期审计调整、6051 调整按项目带入 D4-3 账项调整，金额 = 贷方 − 借方，重分类调整不带入
 * @name 已审批调整带入明细
 * @category 取数
 * @sheet D4-4
 * @id d4-4.approved-adjustment-bringin
 * @order 20
 * @source 后端统一刷新时带入，审定表随明细聚合；重分类调整明细没有列，需在 D4-1 行上录入（d4_adjustment_bringin）
 * @owner backend:app.services.formula_hub.d4_adjustment_bringin
 * @symbol plan
 */
export const D4_FORMULA_DECLARATIONS: boolean = true
