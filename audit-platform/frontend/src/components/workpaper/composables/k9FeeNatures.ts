/**
 * k9FeeNatures — K9 管理费用「费用性质」单一枚举源
 *
 * 2026-07-23 统一：此前 useK9Adjudication(25项)/K9TabDisclosureListed(36项)/
 * K9TabDisclosureSoe(40项) 三套费用性质命名不一致（如「研发费用 vs 研发费」
 * 「低值易耗品 vs 低值易耗品摊销」「聘请专家费 vs 聘请审计费」），导致 K9-1 审定表
 * 与附注按 projectName 精确匹配失败。收敛为单一枚举源后：
 * - 无 tb 明细预填时，K9-1 默认行与附注默认行命名完全一致 → 附注自动取数精确匹配
 * - 有 tb 明细预填时，K9-1 用真实科目名，附注侧仍靠归一化(normName)兜底
 *
 * 口径对齐财报附注「管理费用—按费用性质」列示（上市/国企通用 + 国企特有项）。
 */

/** 通用费用性质（上市 & 国企共用；「其他」恒为末项） */
export const K9_FEE_NATURES: readonly string[] = [
  '职工薪酬', '办公费', '折旧费', '摊销费', '修理费',
  '中介机构费', '咨询费', '研发费', '税金', '差旅费',
  '业务招待费', '物料消耗', '租赁费', '水电费', '通讯费',
  '运输费', '保险费', '劳动保护费', '物业管理费', '低值易耗品摊销',
  '无形资产摊销', '长期待摊费用摊销', '董事会经费', '聘请审计费', '诉讼费',
  '绿化费', '排污费', '房产税', '土地使用税', '车船使用税',
  '印花税', '技术转让费', '技术开发费', '存货盘亏（减盘盈）', '坏账损失',
  '其他',
]

/** 国企特有追加项（在「其他」之前插入） */
const K9_FEE_NATURES_SOE_EXTRA: readonly string[] = [
  '工会经费', '职工教育经费', '住房公积金', '党建经费',
]

/**
 * 国企版费用性质（= 通用项 + 国企特有项，「其他」恒为末项）
 *
 * @formula 读 K9-1-audited-by-item(含国企特有项)：本期=audited，上期=prior
 * @name 从K9-1审定表构建披露行
 * @category 取数
 * @sheet 附注国企
 * @id note.k9-fee-natures-soe
 * @order 10
 * @source 命名（K9_FEE_NATURES_SOE、buildRowsFromK81、applyAutoFill）
 */
export const K9_FEE_NATURES_SOE: readonly string[] = [
  ...K9_FEE_NATURES.filter((n) => n !== '其他'),
  ...K9_FEE_NATURES_SOE_EXTRA,
  '其他',
]

export default K9_FEE_NATURES
