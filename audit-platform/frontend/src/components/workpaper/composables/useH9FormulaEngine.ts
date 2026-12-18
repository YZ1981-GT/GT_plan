/**
 * H9 租赁负债 — 公式引擎（纯函数，无副作用）
 * 科目：2205租赁负债（贷方/负债类）+ 未确认融资费用（借方/负债备抵类）
 * ⚠️ 负债类贷方科目：期末=期初+贷方-借方（与资产类 H1~H8 相反！）
 * Spec: .kiro/specs/h9-lease-liabilities/
 * Requirements: 2.3-2.5
 */

/**
 * 审定数 = 未审数 + AJE调整 + RJE重分类
 * Source: H9-1 审定数 D=B+C (未审+调整); I=G+H (期末审定=未审+AJE)
 *
 * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet H9-1
 * @id h9-1.audited-amount
 * @order 10
 * @source 审定数 D=B+C / I=G+H（calcAuditedAmount）
 * @owner useH9Adjudication
 */
export function calcAuditedAmount(unadj: number, aje: number, rje: number): number {
  return unadj + aje + rje
}

/**
 * 负债类期末余额（贷方科目2205租赁负债）：期末 = 期初 + 贷方发生(增加) - 借方发生(减少)
 * ⚠️ CRITICAL: 与资产类相反！负债增加在贷方、减少在借方
 * Source: H9-2 E=B-C+D 重构为 end=begin+credit-debit
 *         H9-1 审定期末 L=I-J+K (审定期初-审定借+审定贷)
 *
 * @formula 期初余额 + 贷方发生额(增加) − 借方发生额(减少)（负债贷方科目2205）
 * @name 租赁负债期末余额
 * @category 计算
 * @sheet H9-1
 * @id h9-1.liability-end-balance
 * @order 20
 * @source 审定期末 L=I−J+K（calcLiabilityEndBalance）
 * @owner useH9Adjudication
 *
 * @formula 期初余额 − 本期偿还(借方减少) + 本期利息(贷方增加)（负债贷方 E=B−C+D）
 * @name 期末余额
 * @category 计算
 * @sheet H9-2
 * @id h9-2.liability-end-balance
 * @order 10
 * @source （calcLiabilityEndBalance）
 * @owner useH9Detail
 *
 * @formula 审定期初 − 审定偿还 + 审定利息（L=I−J+K）
 * @name 审定期末
 * @category 计算
 * @sheet H9-2
 * @id h9-2.liability-end-balance-2
 * @order 50
 * @source （calcLiabilityEndBalance）
 * @owner useH9Detail
 */
export function calcLiabilityEndBalance(begin: number, credit: number, debit: number): number {
  return begin + credit - debit
}

/**
 * 备抵类期末余额（借方/负债备抵：未确认融资费用）：期末 = 期初 + 借方发生 - 贷方发生
 * 未确认融资费用是负债的备抵科目，余额在借方，增加在借方、减少（摊销确认）在贷方
 * Source: H9-3 E=B+C-D (借方备抵: 期初+借-贷)
 *         H9-3 审定期末 M=J+K-L
 *
 * @formula 期初余额 + 借方发生额(增加) − 贷方发生额(摊销确认减少)（负债备抵借方科目1802）
 * @name 未确认融资费用期末余额
 * @category 计算
 * @sheet H9-1
 * @id h9-1.contra-liability-end-balance
 * @order 30
 * @source 审定期末 M=J+K−L（calcContraLiabilityEndBalance）
 * @owner useH9Adjudication
 *
 * @formula 期初余额 + 本期增加(借方) − 本期确认(贷方转利息费用)（借方备抵 E=B+C−D）
 * @name 期末余额
 * @category 计算
 * @sheet H9-3
 * @id h9-3.contra-liability-end-balance
 * @order 10
 * @source （calcContraLiabilityEndBalance）
 * @owner useH9FinanceCost
 *
 * @formula 审定期初 + 审定增加 − 审定确认（M=J+K−L）
 * @name 审定期末
 * @category 计算
 * @sheet H9-3
 * @id h9-3.contra-liability-end-balance-2
 * @order 50
 * @source （calcContraLiabilityEndBalance）
 * @owner useH9FinanceCost
 */
export function calcContraLiabilityEndBalance(begin: number, debit: number, credit: number): number {
  return begin + debit - credit
}

/**
 * 净额 = 租赁负债原值 - 未确认融资费用
 * 即账面上的租赁负债净额（附注披露金额）
 * Source: H9-1 row18=row8-row13 (原值-未确认融资费用)
 *
 * @formula 租赁负债原值审定合计 − 未确认融资费用审定合计（附注披露金额）
 * @name 租赁负债净额
 * @category 计算
 * @sheet H9-1
 * @id h9-1.net-liability
 * @order 40
 * @source 租赁负债净额＝原值审定合计−未确认融资费用审定合计（calcNetLiability、netAudited）
 * @owner useH9Adjudication
 */
export function calcNetLiability(liability: number, unearnedFinanceCost: number): number {
  return liability - unearnedFinanceCost
}

/**
 * 报表数 = 审定数 − 重分类至一年内到期
 * Source: H9-1 F=D-E / K=I-J
 *
 * @formula 审定数 − 减一年内到期重分类
 * @name 报表数
 * @category 计算
 * @sheet H9-1
 * @id h9-1.fs-amount
 * @order 50
 * @source F=D−E / K=I−J（calcFsAmount）
 * @owner useH9Adjudication
 */
export function calcFsAmount(audited: number, reclassification: number): number {
  return audited - reclassification
}

/**
 * 本期审定 vs 上期审定：变动额 = 期末报表数 − 期初报表数
 * Source: H9-1 L=K-F
 *
 * @formula 本期期末报表数 − 期初报表数
 * @name 变动额
 * @category 计算
 * @sheet H9-1
 * @id h9-1.change-amount
 * @order 60
 * @source L=K−F（calcChangeAmount）
 * @owner useH9Adjudication
 */
export function calcChangeAmount(endFs: number, beginFs: number): number {
  return endFs - beginFs
}

/**
 * 变动率：对齐 Excel H9-1 M列
 * IF(期初=0且变动=0)→0；IF(期初=0且变动>0)→1；否则 变动/期初
 * 返回小数（0.3 = 30%），UI 再格式化为百分比
 *
 * @formula 变动额 ÷ 期初报表数（期初为0特殊处理，>30%高亮）
 * @name 变动率
 * @category 计算
 * @sheet H9-1
 * @id h9-1.change-rate
 * @order 70
 * @source M列（calcChangeRate）
 * @owner useH9Adjudication
 */
export function calcChangeRate(beginFs: number, changeAmt: number): number {
  if (beginFs === 0 && changeAmt === 0) return 0
  if (beginFs === 0 && changeAmt > 0) return 1
  if (beginFs === 0) return changeAmt < 0 ? -1 : 1
  return changeAmt / beginFs
}

/**
 * 到期日分析四档合计应等于最终审定（±1 元容差）
 *
 * @formula 1年以内 + 1–2年 + 2–3年 + 3年以上，应等于最终审定（±1元容差）
 * @name 到期日分析四档合计
 * @category logic_check
 * @sheet H9-2
 * @id h9-2.maturity-buckets-sum
 * @order 90
 * @source （calcMaturityBucketsSum）
 */
export function calcMaturityBucketsSum(
  within1Y: number,
  y1to2: number,
  y2to3: number,
  over3Y: number,
): number {
  return within1Y + y1to2 + y2to3 + over3Y
}

/**
 * 合计 = SUM(数组)；空数组返回0
 * Source: H9-1 row11=SUM(row8:row10), H9-2 row14=SUM(9:13), etc.
 *
 * @formula 各区块(租赁负债原值/未确认融资费用)各列求和
 * @name 区块小计
 * @category 计算
 * @sheet H9-1
 * @id h9-1.subtotal
 * @order 80
 * @source （calcSubtotal、liabilitySubtotal、unearnedSubtotal）
 * @owner useH9Adjudication
 *
 * @formula 全期利息合计 = Σ各期利息；本期利息 = 前min(12,期数)期利息之和(年报口径)
 * @name 利息合计
 * @category 计算
 * @sheet H9摊销表
 * @id h9-x.subtotal
 * @order 70
 * @source 摊销参数逐列求和（calcSubtotal）
 * @owner useH9Amortization
 */
export function calcSubtotal(arr: number[]): number {
  return arr.reduce((a, b) => a + b, 0)
}

/**
 * 价差率(%) = (实际租金 - 市场租金) / 市场租金 × 100
 * 用于H9-6关联交易检查表，评估关联方租赁价格公允性
 * 当market=0时返回0避免除零
 * Source: Requirement 5.3 (关联交易价差率)
 *
 * @formula 价差率(%) = (实际租金 − 市场租金) ÷ 市场租金 × 100（评估关联方租赁定价公允性）
 * @name 关联租赁价差率
 * @category 计算
 * @sheet H9-6
 * @id h9-6.price-diff-rate
 * @order 10
 * @source （calcPriceDiffRate）
 */
export function calcPriceDiffRate(actual: number, market: number): number {
  if (market === 0) return 0
  return (actual - market) / market * 100
}
