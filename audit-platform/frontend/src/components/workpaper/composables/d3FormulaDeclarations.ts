/**
 * d3FormulaDeclarations — D3 公式元数据声明（只有注释，没有可执行代码）
 *
 * D3 公式标签原则上写在执行它的代码正上方（composable 内缩进的 computed / 函数也能挂，扫描器
 * `_DECL_RE` 匹配注释块后紧跟的 const / let / function）。这里只留**挂不到前端声明上**的条目：
 *
 * - d3-3.approved-adjustment-bringin（已审批调整带入明细）：执行代码只在后端
 *   `app.services.formula_hub.d3_adjustment_bringin`（统一刷新时把已审批 2203 调整按客户名
 *   带入 D3-2 期末账项/重分类调整），前端没有可挂标签的计算声明。
 *
 * 这里的条目必须显式写 @symbol（实际计算的标识符）与 @owner（执行这条公式的模块；
 * 后端实现以 `backend:` 开头，骨架判据据此豁免前端在用判据）。
 * 标签语法同函数旁的 JSDoc，见 backend/scripts/gen/gen_formula_meta.py。
 * 改了后端对应函数的算式，要同步改这里的 @formula，并重跑
 * `python backend/scripts/gen/gen_formula_meta.py --subject D3 --write`。
 */
export const D3_FORMULA_DECLARATIONS = true

// ─── D3-3 ────────────────────────────────────────────────────────

/**
 * 后端实现条目：app.services.formula_hub.d3_adjustment_bringin（统一刷新时执行）
 *
 * @formula 已审批 2203 调整按客户名带入 D3-2 期末账项/重分类调整
 * @name 已审批调整带入明细
 * @category 取数
 * @sheet D3-3
 * @id d3-3.approved-adjustment-bringin
 * @order 20
 * @source 后端统一刷新时带入，非前端汇总（d3_adjustment_bringin）
 * @symbol plan
 * @owner backend:app.services.formula_hub.d3_adjustment_bringin
 */