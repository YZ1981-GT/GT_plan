/**
 * d6FormulaDeclarations — D6 公式元数据声明（只有注释，没有可执行代码）
 *
 * D6 公式标签原则上写在执行它的代码正上方。这里只留**挂不到前端声明上**的条目：
 *
 * - d6-1.approved-adjustment-bringin（已审批调整带入明细）：执行代码只在后端
 *   `app.services.formula_hub.d6_linkage_parts`（统一刷新时 1141 调整按客户带入 D6-2、1142 / 1231-05 按项目带入 D6-3）。
 * - note.listed-groups-push（附注按组合明细期末段）：执行代码只在后端公式推送
 *   `app.services.formula_hub.d6_disclosure_extract.groups_target`（规则 D6.disc.listed.groups）。
 *
 * 这里的条目必须显式写 @symbol（实际计算的标识符）与 @owner（后端实现以 `backend:` 开头）。
 * 改了后端对应函数的算式，要同步改这里的 @formula，并重跑
 * `python backend/scripts/gen/gen_formula_meta.py --subject D6 --write`。
 *
 * @formula 1141 调整按客户带入 D6-2 / 1142·1231-05 按项目带入 D6-3 的 AJE/RJE 列
 * @name 已审批调整带入明细
 * @category 取数
 * @sheet D6-1
 * @id d6-1.approved-adjustment-bringin
 * @order 80
 * @source 统一刷新时由后端带入明细行，审定表随明细聚合（d6_linkage_parts）
 * @owner backend:app.services.formula_hub.d6_linkage_parts
 * @symbol gross_bringin_spec
 *
 * @formula D6-8 账龄组合各段审定余额 / 应计提 / 损失率 → 披露键 D6-note-listed-section4-groups
 * @name 按组合明细（期末段）
 * @category 取数
 * @sheet 附注上市
 * @id note.listed-groups-push
 * @order 50
 * @source 统一刷新时后端公式推送写入期末段；上年段手录不碰，用户改过的期末段不覆盖，国企模板不写（d6_disclosure_extract）
 * @owner backend:app.services.formula_hub.d6_disclosure_extract
 * @symbol groups_target
 */
export const D6_FORMULA_DECLARATIONS = true
