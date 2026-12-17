/**
 * H5 油气资产 — 公式引擎（纯函数，无副作用）
 * 科目：1631油气资产（借方/资产类）+ 1632累计折耗（贷方/备抵类）
 * 特征：折耗（非折旧）使用单位产量法；CAS 27，通常只在油气开采企业核算（不按行业拦截）
 * Spec: .kiro/specs/h5-oil-gas-assets/
 *
 * 边界约定：
 *  - 所有函数输入若为 NaN → 视为 0
 *  - 除法分母为 0 → 返回 0（不抛异常）
 */

// ─── 辅助 ───────────────────────────────────────────────────────────────────────

/** 将 NaN/undefined/null 安全转为 0 */
function safe(v: number): number {
  return Number.isFinite(v) ? v : 0
}

// ─── 公式函数 ─────────────────────────────────────────────────────────────────

/**
 * 审定数 = 未审数 + AJE调整 + RJE重分类
 * Requirements: 2.3
 *
 * @formula 未审数 + 账项调整(AJE) + 重分类调整(RJE)
 * @name 审定数
 * @category 计算
 * @sheet H5-1
 * @id h5-1.audited-amount
 * @order 10
 * @source 各行审定金额（calcAuditedAmount）
 */
export function calcAuditedAmount(unadj: number, aje: number, rje: number): number {
  return safe(unadj) + safe(aje) + safe(rje)
}

/**
 * 资产类期末余额（借方科目1631油气资产）
 * 期末 = 期初 + 借方发生 - 贷方发生
 * Requirements: 2.4
 *
 * @formula 期初余额 + 借方发生 − 贷方发生
 * @name 原值期末余额
 * @category 计算
 * @sheet H5-1
 * @id h5-1.asset-end-balance
 * @order 20
 * @source 借方资产科目 1631 期末（calcAssetEndBalance）
 *
 * @formula 期初 + 本期增加 − 本期减少
 * @name 原值期末
 * @category 计算
 * @sheet H5-2
 * @id h5-2.asset-end-balance
 * @order 10
 * @source 明细原值期末（calcAssetEndBalance）
 */
export function calcAssetEndBalance(begin: number, debit: number, credit: number): number {
  return safe(begin) + safe(debit) - safe(credit)
}

/**
 * 备抵类期末余额（贷方科目 累计折耗）
 * 期末 = 期初 + 贷方发生 - 借方发生
 * Requirements: 2.5
 *
 * @formula 期初余额 + 贷方发生(计提) − 借方发生(转销)
 * @name 累计折耗期末余额
 * @category 计算
 * @sheet H5-1
 * @id h5-1.contra-end-balance
 * @order 30
 * @source 备抵类 1632 期末（calcContraEndBalance）
 *
 * @formula 期初 + 本期计提 − 本期转回/转销
 * @name 累计折耗期末
 * @category 计算
 * @sheet H5-2
 * @id h5-2.contra-end-balance
 * @order 20
 * @source 明细折耗期末（calcContraEndBalance）
 * @owner useH5Detail
 */
export function calcContraEndBalance(begin: number, debit: number, credit: number): number {
  return safe(begin) + safe(credit) - safe(debit)
}

/**
 * 三角勾稽差额 = end - (begin + increase - decrease)
 * 返回 0 表示恒等（勾稽平衡），非 0 表示存在差异
 * Requirements: 2.6
 *
 * @formula 期末 − (期初 + 增加 − 减少)
 * @name 三角勾稽校验
 * @category logic_check
 * @sheet H5-1
 * @id h5-1.triangle-check
 * @order 60
 * @source 原值/折耗三角勾稽差额 = 期末 − (期初 + 增加 − 减少)，为 0 表示平衡（calcTriangleReconciliation）
 */
export function calcTriangleReconciliation(
  begin: number,
  increase: number,
  decrease: number,
  end: number,
): number {
  return safe(end) - (safe(begin) + safe(increase) - safe(decrease))
}

/**
 * 净值 = 原值 - 累计折耗 - 减值准备
 * Requirements: 8.4
 *
 * @formula 原值 − 累计折耗 − 减值准备
 * @name 净值
 * @category 计算
 * @sheet H5-1
 * @id h5-1.net-value
 * @order 40
 * @source 三区块净值（calcNetValue）
 *
 * @formula 原值 − 累计折耗 − 减值准备
 * @name 净值
 * @category 计算
 * @sheet H5-2
 * @id h5-2.net-value
 * @order 30
 * @source 明细净值（calcNetValue）
 */
export function calcNetValue(cost: number, accDepletion: number, impairment: number): number {
  return safe(cost) - safe(accDepletion) - safe(impairment)
}

/**
 * 合计 = Σarr；空数组返回 0
 * Requirements: 2.6
 *
 * @formula Σ 区块内明细行
 * @name 区块小计
 * @category 计算
 * @sheet H5-1
 * @id h5-1.subtotal
 * @order 50
 * @source 各区块小计（calcSubtotal）
 * @owner useH5Adjudication
 *
 * @formula Σ 各明细行
 * @name 合计
 * @category 计算
 * @sheet H5-2
 * @id h5-2.subtotal
 * @order 40
 * @source 明细合计（calcSubtotal）
 * @owner useH5Detail
 *
 * @formula Σ 各资产本期折耗
 * @name 本期折耗合计
 * @category 计算
 * @sheet H5-12
 * @id h5-12.subtotal
 * @order 60
 * @source 折耗合计（calcSubtotal）
 * @owner useH5Depletion
 */
export function calcSubtotal(arr: number[]): number {
  if (!arr || arr.length === 0) return 0
  return arr.reduce((sum, v) => sum + safe(v), 0)
}

/**
 * 变动率(%) = (本期 - 上期) / |上期| × 100
 * 上期为 0 时返回 0
 * Requirements: 2.6
 *
 * @formula (本期 − 上期) ÷ 上期 / 本期折耗 ÷ 原值
 * @name 变动率 / 折耗率
 * @category 计算
 * @sheet H5-6
 * @id h5-6.change-rate
 * @order 10
 * @source 分析比率（calcChangeRate）
 */
export function calcChangeRate(current: number, prior: number): number {
  const p = safe(prior)
  if (p === 0) return 0
  return ((safe(current) - p) / Math.abs(p)) * 100
}

/**
 * 价差率(%) = (交易价格 - 市场价格) / 市场价格 × 100
 * 市场价格为 0 时返回 0
 * Requirements: 8.4
 */
export function calcPriceDiffRate(transPrice: number, marketPrice: number): number {
  const mp = safe(marketPrice)
  if (mp === 0) return 0
  return ((safe(transPrice) - mp) / mp) * 100
}

/**
 * 租赁收益率(%) = 年租金收入 / 资产净值 × 100
 * 净值为 0 时返回 0
 * Requirements: 11.1
 */
export function calcLeaseReturnRate(annualRent: number, netValue: number): number {
  const nv = safe(netValue)
  if (nv === 0) return 0
  return (safe(annualRent) / nv) * 100
}
