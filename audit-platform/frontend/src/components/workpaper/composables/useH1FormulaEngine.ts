/**
 * H1 固定资产 — 公式引擎（纯函数，无副作用）
 * 科目：1601固定资产（借方/资产类）+ 1602累计折旧（贷方/资产备抵类）
 * Spec: .kiro/specs/h1-fixed-assets/
 */

/**
 * 审定数 = 未审数 + AJE调整 + RJE重分类
 *
 * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet H1-1
 * @id h1-1.audited-amount
 * @order 10
 * @source 各行审定金额（calcAuditedAmount）
 */
export function calcAuditedAmount(unadj: number, aje: number, rje: number): number {
  return unadj + aje + rje
}

/**
 * 资产类期末余额（借方科目1601）：期末 = 期初 + 借方发生 - 贷方发生
 *
 * @formula 期初余额 + 借方发生 − 贷方发生
 * @name 原值期末余额
 * @category 计算
 * @sheet H1-1
 * @id h1-1.asset-end-balance
 * @order 20
 * @source 借方资产科目 1601 期末（calcAssetEndBalance）
 *
 * @formula 期初未审 + 本期增加 − 本期减少
 * @name 原值期末未审
 * @category 计算
 * @sheet H1-2
 * @id h1-2.asset-end-balance
 * @order 10
 * @source 借方科目期末未审（calcAssetEndBalance、recalcDetailRow、costEndUnadj）
 * @owner useH1Detail
 */
export function calcAssetEndBalance(begin: number, debit: number, credit: number): number {
  return begin + debit - credit
}

/**
 * 备抵类期末余额（贷方科目1602累计折旧）：期末 = 期初 + 贷方发生 - 借方发生
 *
 * @formula 期初余额 + 贷方发生(增加) − 借方发生(减少)
 * @name 累计折旧/减值期末余额
 * @category 计算
 * @sheet H1-1
 * @id h1-1.contra-end-balance
 * @order 30
 * @source 备抵类科目 1602/1603 期末（calcContraEndBalance）
 *
 * @formula 期初 + (计提+其他增) − (处置+其他减)
 * @name 累计折旧期末
 * @category 计算
 * @sheet H1-2
 * @id h1-2.contra-end-balance
 * @order 30
 * @source 备抵类期末（calcContraEndBalance、depEndUnadj、depEndAud）
 */
export function calcContraEndBalance(begin: number, debit: number, credit: number): number {
  return begin + credit - debit
}

/**
 * 三角勾稽校验：差额 = 期末 - (期初 + 增加 - 减少)
 * 返回0表示勾稽平衡，非0表示存在差异
 *
 * @formula 期末 − (期初 + 增加 − 减少)
 * @name 三角勾稽校验
 * @category logic_check
 * @sheet H1-1
 * @id h1-1.triangle-reconciliation
 * @order 80
 * @source 原值/累计折旧/减值三角勾稽差额应为 0（calcTriangleReconciliation / reconciliationResults）
 */
export function calcTriangleReconciliation(begin: number, increase: number, decrease: number, end: number): number {
  return end - (begin + increase - decrease)
}

/**
 * 净值 = 原值 - 累计折旧 - 减值准备
 *
 * @formula 原值审定 − 累计折旧审定 − 减值准备审定
 * @name 固定资产净值
 * @category 计算
 * @sheet H1-1
 * @id h1-1.net-value
 * @order 40
 * @source 四、净值按分类派生（calcNetValue / netValueAudited / netRows）
 * @owner useH1Adjudication
 *
 * @formula 原值 − 累计折旧 − 减值准备（期初/期末 × 未审/审定）
 * @name 净值
 * @category 计算
 * @sheet H1-2
 * @id h1-2.net-value
 * @order 50
 * @source 逐行净值（：）（calcNetValue、netBeginUnadj、netBeginAud、netEndUnadj、netEndAud）
 * @owner useH1Detail
 *
 * @formula 原值 − 累计折旧 − 减值准备
 * @name 净值
 * @category 计算
 * @sheet H1-7
 * @id h1-7.net-value
 * @order 10
 * @source 样本行净值（calcNetValue / _recalcRow）
 * @owner useH1AdditionCheck
 *
 * @formula 原值 − 累计折旧 − 减值准备
 * @name 净值
 * @category 计算
 * @sheet H1-8
 * @id h1-8.net-value
 * @order 10
 * @source 样本行净值（calcNetValue）
 * @owner useH1DisposalCheck
 */
export function calcNetValue(originalCost: number, accDepreciation: number, impairment: number): number {
  return originalCost - accDepreciation - impairment
}

/**
 * 变动率(%) = (本期 - 上期) / 上期 × 100；上期为0时返回null
 *
 * @formula (期末审定净值 − 期初审定净值) ÷ 期初审定净值
 * @name 变动率
 * @category 计算
 * @sheet H1-1
 * @id h1-1.change-rate
 * @order 70
 * @source 期初=0 返 null；|变动率|≥30% 须说明（=30）（calcChangeRate、CHANGE_RATE_THRESHOLD）
 *
 * @formula 本期增加 ÷ 期初原值 / (期末 − 期初) ÷ 期初
 * @name 增减率 / 净变动率
 * @category 计算
 * @sheet H1-6
 * @id h1-6.change-rate
 * @order 90
 * @source 变动分析；>50% 变动幅度提示（calcChangeRate）
 * @owner useH1Analysis
 */
export function calcChangeRate(current: number, prior: number): number | null {
  if (prior === 0) return null
  return (current - prior) / prior * 100
}

/**
 * 合计 = SUM(数组)；空数组返回0
 *
 * @formula Σ 区块内明细行
 * @name 区块小计
 * @category 计算
 * @sheet H1-1
 * @id h1-1.subtotal
 * @order 50
 * @source 原值/累计折旧/减值各区块小计（calcSubtotal / _sumRows）
 * @owner useH1Adjudication
 *
 * @formula Σ 各明细行
 * @name 合计
 * @category 计算
 * @sheet H1-2
 * @id h1-2.subtotal
 * @order 60
 * @source 明细合计（calcSubtotal / subtotalRow）
 * @owner useH1Detail
 */
export function calcSubtotal(arr: number[]): number {
  return arr.reduce((a, b) => a + b, 0)
}

/**
 * 占比(%) = 项目 / 合计 × 100；合计为0时返回null
 *
 * @formula 本类净值 ÷ 净值合计 × 100%
 * @name 占比
 * @category 计算
 * @sheet H1-6
 * @id h1-6.proportion
 * @order 80
 * @source 结构分析占比（calcProportion）
 */
export function calcProportion(item: number, total: number): number | null {
  if (total === 0) return null
  return item / total * 100
}

/**
 * 成新率(%) = 净值 / 原值 × 100；原值为0时返回null
 *
 * @formula 净值 ÷ 原值 × 100%
 * @name 成新率
 * @category 计算
 * @sheet H1-6
 * @id h1-6.new-rate
 * @order 60
 * @source 结构分析成新率，<20% 老旧资产提示（calcNewRate）
 */
export function calcNewRate(netValue: number, originalCost: number): number | null {
  if (originalCost === 0) return null
  return netValue / originalCost * 100
}

/**
 * 平均使用年限(年) = 原值 / 年折旧额；年折旧为0时返回null
 *
 * @formula 原值 ÷ 年折旧额 / 净值 ÷ 年折旧额
 * @name 平均使用年限 / 剩余年限
 * @category 计算
 * @sheet H1-6
 * @id h1-6.avg-useful-life
 * @order 70
 * @source 结构分析（calcAvgUsefulLife / calcRemainingLife）
 */
export function calcAvgUsefulLife(originalCost: number, annualDepreciation: number): number | null {
  if (!(annualDepreciation > 0)) return null
  return originalCost / annualDepreciation
}

/** 剩余年限(年) = 净值 / 年折旧额；年折旧为0时返回null */
export function calcRemainingLife(netValue: number, annualDepreciation: number): number | null {
  if (!(annualDepreciation > 0)) return null
  return netValue / annualDepreciation
}

/**
 * 比率(%) = 分子 / 分母 × 100；分母为0时返回null
 *
 * @formula 净值 ÷ 资产总额 × 100%
 * @name 固定资产净值/资产总额
 * @category 计算
 * @sheet H1-6
 * @id h1-6.ratio-pct
 * @order 10
 * @source 比率分析①（calcRatioPct）
 *
 * @formula 本期计提折旧 ÷ 期末原值 × 100%
 * @name 本期计提折旧/原值
 * @category 计算
 * @sheet H1-6
 * @id h1-6.ratio-pct-2
 * @order 20
 * @source 比率分析②，识别少提/多提（calcRatioPct）
 * @owner useH1Analysis
 *
 * @formula 累计折旧 ÷ 期末原值 × 100%
 * @name 累计折旧/原值
 * @category 计算
 * @sheet H1-6
 * @id h1-6.ratio-pct-3
 * @order 30
 * @source 比率分析③资产老化（calcRatioPct）
 * @owner useH1Analysis
 *
 * @formula 减值准备余额 ÷ 期末原值 × 100%
 * @name 减值准备/原值
 * @category 计算
 * @sheet H1-6
 * @id h1-6.ratio-pct-4
 * @order 40
 * @source 比率分析④减值充分性（calcRatioPct）
 * @owner useH1Analysis
 */
export function calcRatioPct(numerator: number, denominator: number): number | null {
  if (!(denominator > 0)) return null
  return numerator / denominator * 100
}

/**
 * 比率倍数 = 分子 / 分母；分母为0时返回null（如原值/产量）
 *
 * @formula 期末原值 ÷ 本期产品产量
 * @name 原值/本期产量
 * @category 计算
 * @sheet H1-6
 * @id h1-6.ratio-multiple
 * @order 50
 * @source 比率分析⑤产能匹配（calcRatioMultiple）
 * @owner useH1Analysis
 */
export function calcRatioMultiple(numerator: number, denominator: number): number | null {
  if (!(denominator > 0)) return null
  return numerator / denominator
}

/**
 * 处置损益 = 处置收入 - 净值 - 处置费用
 *
 * @formula 处置收入 − 净值 − 处置费用
 * @name 处置净损益
 * @category 计算
 * @sheet H1-8
 * @id h1-8.disposal-gain-loss
 * @order 20
 * @source 处置损益（calcDisposalGainLoss）
 */
export function calcDisposalGainLoss(income: number, netValue: number, disposalCost: number): number {
  return income - netValue - disposalCost
}

/** 关联价格差异率(%) = (交易价格 - 公允价值) / 公允价值 × 100；公允价值为0时返回null */
export function calcPriceDiffRate(transactionPrice: number, fairValue: number): number | null {
  if (fairValue === 0) return null
  return (transactionPrice - fairValue) / fairValue * 100
}

/** 权属差异 = 账面价值 - 证载价值 */
export function calcTitleDiff(bookValue: number, certValue: number): number {
  return bookValue - certValue
}

/**
 * 租赁收益率(%) = 净收益 / 原值 × 100；原值为0时返回null
 *
 * @formula 净收益 ÷ 原值 × 100%
 * @name 租赁收益率
 * @category 计算
 * @sheet H1-19
 * @id h1-19.lease-return-rate
 * @order 10
 * @source 经营租出收益率（calcLeaseReturnRate）
 */
export function calcLeaseReturnRate(netIncome: number, originalCost: number): number | null {
  if (originalCost === 0) return null
  return netIncome / originalCost * 100
}

/**
 * 应收融资租赁款 = 最低租赁收款额 + 初始直接费用（出租人初始计量，对齐 H1-20）
 *
 * @formula 最低租赁收款额 + 初始直接费用
 * @name 应收融资租赁款
 * @category 计算
 * @sheet H1-20
 * @id h1-20.finance-lease-receivable
 * @order 10
 * @source 出租人初始计量（calcFinanceLeaseReceivable）
 */
export function calcFinanceLeaseReceivable(minLeaseReceipt: number, initialDirectCosts: number): number {
  return (Number(minLeaseReceipt) || 0) + (Number(initialDirectCosts) || 0)
}

/**
 * 毛投资额 = 最低租赁收款额 + 未担保余值（可再加初始直接费用，由调用方决定）
 *
 * @formula 最低租赁收款额 + 未担保余值 + 初始直接费用
 * @name 毛投资额
 * @category 计算
 * @sheet H1-20
 * @id h1-20.gross-lease-investment
 * @order 20
 * @source 租赁投资总额（calcGrossLeaseInvestment）
 */
export function calcGrossLeaseInvestment(
  minLeaseReceipt: number,
  unguaranteedResidual = 0,
  initialDirectCosts = 0,
): number {
  return (Number(minLeaseReceipt) || 0)
    + (Number(unguaranteedResidual) || 0)
    + (Number(initialDirectCosts) || 0)
}

/**
 * 未确认融资收益 = (最低租赁收款额 + 未担保余值) − 租赁投资净额
 * 未担保余值缺省为 0，兼容旧口径。
 *
 * @formula (最低租赁收款额 + 未担保余值) − 租赁投资净额
 * @name 未确认融资收益
 * @category 计算
 * @sheet H1-20
 * @id h1-20.unearned-finance-income
 * @order 30
 * @source 未确认融资收益（calcUnearnedFinanceIncome）
 */
export function calcUnearnedFinanceIncome(
  minLeaseReceipt: number,
  netInvestment: number,
  unguaranteedResidual = 0,
): number {
  return (Number(minLeaseReceipt) || 0)
    + (Number(unguaranteedResidual) || 0)
    - (Number(netInvestment) || 0)
}

/**
 * 现值/公允价值占比(%)；公允价值为0时返回null。≥90%通常满足融资租赁第④项
 *
 * @formula 租赁付款额现值 ÷ 公允价值 × 100%
 * @name 现值/公允价值占比
 * @category logic_check
 * @sheet H1-20
 * @id h1-20.pv-to-fv-ratio
 * @order 40
 * @source ≥90% 通常满足融资租赁第④项（calcPvToFvRatio）
 */
export function calcPvToFvRatio(presentValue: number, fairValue: number): number | null {
  if (!(Number(fairValue) > 0)) return null
  return (Number(presentValue) || 0) / Number(fairValue) * 100
}

/** 融资租赁摊销期次（实际利率法） */
export interface FinanceLeaseAmortPeriod {
  periodNo: number
  date: string
  rent: number
  financeIncome: number
  netDecrease: number
  netBalance: number
}

/**
 * 租赁内含利率 NPV（小数利率）。
 * NPV(r) = −净投资 + Σ租金/(1+r)^t + 未担保余值/(1+r)^n
 */
export function calcLeaseNpv(opts: {
  netInvestment: number
  annualRent: number
  periodCount: number
  rateDecimal: number
  unguaranteedResidual?: number
}): number {
  const n = Math.max(0, Math.floor(Number(opts.periodCount) || 0))
  const rent = Number(opts.annualRent) || 0
  const residual = Number(opts.unguaranteedResidual) || 0
  const r = Number(opts.rateDecimal) || 0
  let npv = -(Number(opts.netInvestment) || 0)
  if (n <= 0) return npv + residual
  for (let t = 1; t <= n; t++) {
    const df = (1 + r) ** t
    npv += rent / df
    if (t === n) npv += residual / df
  }
  return npv
}

/**
 * 牛顿法 + 二分兜底求解租赁内含利率（返回百分数，如 10.25 表示 10.25%）。
 * 净投资通常取「公允价值 + 初始直接费用」或已录入的租赁投资净额。
 * 无解/参数不足时返回 null。
 *
 * @formula 求解 r 使 NPV(r)=0：−净投资 + Σ租金/(1+r)^t + 未担保余值/(1+r)^n = 0
 * @name 租赁内含利率
 * @category 计算
 * @sheet H1-20
 * @id h1-20.solve-lease-implicit-rate-pct
 * @order 50
 * @source 牛顿法 + 二分兜底（solveLeaseImplicitRatePct / calcLeaseNpv）
 */
export function solveLeaseImplicitRatePct(opts: {
  netInvestment: number
  annualRent: number
  periodCount: number
  unguaranteedResidual?: number
}): number | null {
  const net = Number(opts.netInvestment) || 0
  const rent = Number(opts.annualRent) || 0
  const n = Math.floor(Number(opts.periodCount) || 0)
  const residual = Number(opts.unguaranteedResidual) || 0
  if (!(net > 0) || n <= 0 || (!(rent > 0) && !(residual > 0))) return null

  const totalCash = rent * n + residual
  if (totalCash <= net) return null // 无正利率解

  const f = (rate: number) => calcLeaseNpv({
    netInvestment: net,
    annualRent: rent,
    periodCount: n,
    rateDecimal: rate,
    unguaranteedResidual: residual,
  })

  // 牛顿法
  let rate = Math.min(0.5, Math.max(0.001, (totalCash / net - 1) / n))
  for (let i = 0; i < 40; i++) {
    const y = f(rate)
    if (Math.abs(y) < 0.01) {
      return Math.round(rate * 10000) / 100 // 百分数，保留 2 位小数对应 4 位利率精度的百分数×100→2位
    }
    const y2 = f(rate + 1e-6)
    const dy = (y2 - y) / 1e-6
    if (Math.abs(dy) < 1e-12) break
    const next = rate - y / dy
    if (next <= -0.99 || next > 5 || Number.isNaN(next)) break
    rate = next
  }
  if (Math.abs(f(rate)) < 1) {
    return Math.round(rate * 10000) / 100
  }

  // 二分兜底：利率 0% ~ 200%
  let lo = 0
  let hi = 2
  if (f(lo) * f(hi) > 0) return null
  for (let i = 0; i < 60; i++) {
    const mid = (lo + hi) / 2
    const fm = f(mid)
    if (Math.abs(fm) < 0.01) {
      return Math.round(mid * 10000) / 100
    }
    if (f(lo) * fm <= 0) hi = mid
    else lo = mid
  }
  return Math.round(((lo + hi) / 2) * 10000) / 100
}

/**
 * 按实际利率法编制未确认融资收益分配表。
 * ③融资收入 = 期初净投资 × 内含利率；④净额减少 = 租金 − 融资收入；⑤期末 = 期初 − ④
 * 若有未担保余值，并入最后一期现金流入（不改变合同租金列示时可看 tip）。
 *
 * @formula 融资收入 = 期初净投资 × 内含利率；净额减少 = 租金 − 融资收入；期末 = 期初 − 净额减少
 * @name 融资租赁摊销表
 * @category 计算
 * @sheet H1-20
 * @id h1-20.build-finance-lease-amortization
 * @order 60
 * @source 实际利率法分配（buildFinanceLeaseAmortization）
 */
export function buildFinanceLeaseAmortization(opts: {
  openingNetInvestment: number
  annualRent: number
  implicitRatePct: number
  periodCount: number
  startYear?: number
  unguaranteedResidual?: number
}): FinanceLeaseAmortPeriod[] {
  const rate = (Number(opts.implicitRatePct) || 0) / 100
  const rent = Number(opts.annualRent) || 0
  const residual = Number(opts.unguaranteedResidual) || 0
  const n = Math.max(0, Math.min(40, Math.floor(Number(opts.periodCount) || 0)))
  // 起始年度只用来标「日期」列：起租日没填时日期留空、金额照算 —— 不按今年猜，也不能丢掉整张分配表
  // （调用方用首期 / 末期取本期融资收入、本金收回、期末余额）
  const startYear = opts.startYear
  let balance = Number(opts.openingNetInvestment) || 0
  const rows: FinanceLeaseAmortPeriod[] = []
  for (let i = 0; i < n; i++) {
    const financeIncome = Math.round(balance * rate * 100) / 100
    const cashIn = i === n - 1 ? rent + residual : rent
    const netDecrease = Math.round((cashIn - financeIncome) * 100) / 100
    const netBalance = Math.round((balance - netDecrease) * 100) / 100
    rows.push({
      periodNo: i + 1,
      date: startYear != null ? `${startYear + i}-12-31` : '',
      rent: cashIn,
      financeIncome,
      netDecrease,
      netBalance,
    })
    balance = netBalance
  }
  return rows
}
