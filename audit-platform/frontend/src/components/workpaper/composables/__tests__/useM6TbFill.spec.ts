import { describe, expect, it } from 'vitest'
import type { TrialBalanceRow } from '@/services/trialBalanceRows'
import { computeM6TbFigures } from '../useM6TbFill'

function row(code: string, direction: 'debit' | 'credit', v: Partial<TrialBalanceRow>): TrialBalanceRow {
  return {
    standard_account_code: code, account_name: null, account_category: null, direction,
    unadjusted_amount: '0', rje_adjustment: '0', aje_adjustment: '0', audited_amount: '0', opening_balance: '0',
    exceeds_materiality: false, below_trivial: false, updated_at: null,
    wp_adjustment: null, wp_publish_base: null, wp_published_at: null, ...v,
  }
}

// 【测试】安徽项目真实形态：损益调整 收入 −1,000,000、费用 +900,000，4104 本身无调整
const rows: TrialBalanceRow[] = [
  row('4101', 'credit', { unadjusted_amount: '150', opening_balance: '100' }),
  row('410102', 'credit', { unadjusted_amount: '20', opening_balance: '10' }),
  row('4104', 'credit', {
    unadjusted_amount: '1000', opening_balance: '900', audited_amount: '1000',
    period_debit: '60', period_credit: '160',
  }),
  row('6001', 'credit', { unadjusted_amount: '5000', aje_adjustment: '-1000000' }),
  row('6401', 'debit', { unadjusted_amount: '4800', aje_adjustment: '600000' }),
  row('6602', 'debit', { unadjusted_amount: '100', aje_adjustment: '300000', rje_adjustment: '7' }),
  row('1001', 'debit', { unadjusted_amount: '99999', aje_adjustment: '123' }),
  // 现行科目表的 5xxx 是成本类（生产成本），不进净利润
  row('5001', 'debit', { unadjusted_amount: '777', aje_adjustment: '55' }),
]

describe('computeM6TbFigures', () => {
  const fig = computeM6TbFigures(rows)

  it('净利润三列 = 贷方损益 − 借方损益（资产类不计入）', () => {
    expect(fig.netProfit).toEqual({ unadjusted: 100, aje: -1900000, rje: -7 })
  })

  it('4104 期初 / 发生额 / 未审 / 审定原样取', () => {
    expect(fig.opening).toBe(900)
    expect(fig.periodDebit).toBe(60)
    expect(fig.periodCredit).toBe(160)
    expect(fig.account).toEqual({ unadjusted: 1000, aje: 0, rje: 0, audited: 1000 })
  })

  it('提取盈余公积按本期增加额，任意盈余公积单列', () => {
    // 4101 族增加 (150+20)-(100+10)=60，其中 410102 增加 10
    expect(fig.discretionarySurplus).toBe(10)
    expect(fig.statutorySurplus).toBe(50)
  })

  it('结转差异只算不补：1000 − (900 + 100 − 60) = 60', () => {
    expect(fig.rollforwardGap).toBe(60)
  })

  it('旧制科目表（没有 6xxx）按 5xxx 损益取', () => {
    const old = computeM6TbFigures([
      row('5101', 'credit', { unadjusted_amount: '300', aje_adjustment: '-10' }),
      row('5401', 'debit', { unadjusted_amount: '200' }),
    ])
    expect(old.netProfit).toEqual({ unadjusted: 100, aje: -10, rje: 0 })
  })
})
