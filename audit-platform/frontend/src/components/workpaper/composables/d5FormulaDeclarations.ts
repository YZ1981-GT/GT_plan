/**
 * d5FormulaDeclarations — D5 公式元数据声明（只有注释，没有可执行代码）
 *
 * D5 公式标签原则上写在执行它的代码正上方。这里只留**挂不到前端声明上**的条目：
 *
 * - d5-3.approved-adjustment-bringin（已审批调整带入明细）：执行代码只在后端
 *   `app.services.formula_hub.d5_linkage_parts`（统一刷新时把已审批 1124 调整按往来单位带入 D5-2 明细的
 *   期末账项 / 重分类调整），前端没有可挂标签的计算声明。
 *
 * 这里的条目必须显式写 @symbol（实际计算的标识符）与 @owner（后端实现以 `backend:` 开头）。
 * 改了后端对应函数的算式，要同步改这里的 @formula，并重跑
 * `python backend/scripts/gen/gen_formula_meta.py --subject D5 --write`。
 *
 * @formula 已审批 1124 调整按往来单位带入 D5-2 明细的期末账项/重分类调整，审定表随明细聚合
 * @name 已审批调整带入明细
 * @category 取数
 * @sheet D5-3
 * @id d5-3.approved-adjustment-bringin
 * @order 20
 * @source 后端统一刷新时带入，账项调整进期末账项调整、重分类进期末重分类调整，审定表随明细聚合（d5_linkage_parts）
 * @owner backend:app.services.formula_hub.d5_linkage_parts
 * @symbol plan_bringin
 */
export const D5_FORMULA_DECLARATIONS = true
