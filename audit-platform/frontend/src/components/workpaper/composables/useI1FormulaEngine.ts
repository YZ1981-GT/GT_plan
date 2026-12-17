/**
 * I1 无形资产 — 公式引擎（纯函数，无副作用）
 * 科目：1701无形资产（借方/资产类）+ 1702累计摊销（贷方/资产备抵类）+ 1703无形资产减值准备（贷方/资产备抵类）
 * Spec: .kiro/specs/i1-intangible-assets/
 */

/**
 * 审定数 = 未审数 + AJE调整 + RJE重分类
 *
 * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet I1-1
 * @id i1-1.audited-amount
 * @order 10
 * @source 各行审定金额（calcAuditedAmount）
 */
export function calcAuditedAmount(unadj: number, aje: number, rje: number): number {
  return unadj + aje + rje
}

/**
 * 资产类期末余额（借方科目1701无形资产）：期末 = 期初 + 借方发生 - 贷方发生
 *
 * @formula 期初余额 + 本期增加 − 本期减少
 * @name 原值期末余额(1701)
 * @category 计算
 * @sheet I1-1
 * @id i1-1.asset-end-balance
 * @order 20
 * @source 资产类借方科目期末余额（calcAssetEndBalance）
 */
export function calcAssetEndBalance(begin: number, debit: number, credit: number): number {
  return begin + debit - credit
}

/**
 * 备抵类期末余额（贷方科目1702累计摊销/1703减值准备）：期末 = 期初 + 贷方发生 - 借方发生
 *
 * @formula 期初余额 + 增加(贷方) − 减少(借方)
 * @name 摊销/减值期末余额(1702/1703)
 * @category 计算
 * @sheet I1-1
 * @id i1-1.contra-end-balance
 * @order 30
 * @source 备抵类贷方科目期末余额（calcContraEndBalance）
 */
export function calcContraEndBalance(begin: number, debit: number, credit: number): number {
  return begin + credit - debit
}

/**
 * 三角勾稽校验：差额 = 期末 - (期初 + 增加 - 减少)
 * 返回0表示勾稽平衡，非0表示存在差异
 *
 * @formula 期末 − (期初 + 增加 − 减少) = 0
 * @name 三角勾稽校验
 * @category logic_check
 * @sheet I1-1
 * @id i1-1.triangle-reconciliation
 * @order 90
 * @source 各行及三区块小计勾稽平衡（容差 0.01）（calcTriangleReconciliation）
 */
export function calcTriangleReconciliation(begin: number, increase: number, decrease: number, end: number): number {
  return end - (begin + increase - decrease)
}

/**
 * 净值 = 原值 - 累计摊销 - 减值准备
 *
 * @formula 原值小计审定 − 累计摊销小计审定 − 减值准备小计审定
 * @name 无形资产净值合计
 * @category 计算
 * @sheet I1-1
 * @id i1-1.net-value
 * @order 50
 * @source 末行净值联动（calcNetValue）
 *
 * @formula 原值 − 累计摊销 − 减值准备
 * @name 净值
 * @category 计算
 * @sheet I1-2
 * @id i1-2.net-value
 * @order 40
 * @source 明细行净值（calcNetValue）
 */
export function calcNetValue(cost: number, accAmort: number, impairment: number): number {
  return cost - accAmort - impairment
}

/**
 * 变动率(%) = (本期 - 上期) / 上期 × 100；上期为0时返回null
 *
 * @formula (期末净值 − 期初净值) ÷ 期初净值 × 100
 * @name 净值变动率
 * @category 计算
 * @sheet I1-1
 * @id i1-1.change-rate
 * @order 70
 * @source 期初为 0 时返回空值；变动幅度达到 30% 及以上高亮标记重大变动（calcChangeRate）
 */
export function calcChangeRate(current: number, prior: number): number | null {
  if (prior === 0) return null
  return (current - prior) / prior * 100
}

/**
 * 合计 = SUM(数组)；空数组返回0
 *
 * @formula Σ 区块内明细行各列
 * @name 区块小计
 * @category 计算
 * @sheet I1-1
 * @id i1-1.subtotal
 * @order 40
 * @source 原值/累计摊销/减值准备三区块各自小计（calcSubtotal）
 * @owner useI1Adjudication
 */
export function calcSubtotal(arr: number[]): number {
  return arr.reduce((a, b) => a + b, 0)
}

/** 占比(%) = 项目 / 合计 × 100；合计为0时返回null */
export function calcProportion(item: number, total: number): number | null {
  if (total === 0) return null
  return item / total * 100
}

/** 处置损益 = 处置收入 - 净值 */
export function calcDisposalGainLoss(income: number, netValue: number): number {
  return income - netValue
}

/** 权属差异 = 账面价值 - 权证价值 */
export function calcTitleDiff(bookValue: number, certValue: number): number {
  return bookValue - certValue
}

/**
 * 借贷平衡检查：借方合计 === 贷方合计（精度0.01）
 *
 * @formula Σ 借方金额 = Σ 贷方金额（容差 0.01）
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet I1-3
 * @id i1-3.is-balanced
 * @order 10
 * @source 调整分录借贷平衡（isBalanced）
 */
export function isBalanced(entries: { debit: number; credit: number }[]): boolean {
  const totalDebit = entries.reduce((s, e) => s + e.debit, 0)
  const totalCredit = entries.reduce((s, e) => s + e.credit, 0)
  return Math.abs(totalDebit - totalCredit) < 0.01
}

/** 分配合计：各分配项之和 */
export function calcAllocTotal(allocations: number[]): number {
  return allocations.reduce((s, a) => s + a, 0)
}
