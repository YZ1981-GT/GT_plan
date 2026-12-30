/**
 * K1-4 从调整分录模块同步的口径（spec trim-review-followup-closure R2.3）：
 * 只取已审批分录组；只调 1231-03 的分录组也同步；坏账净额不计入 1231-01/02/04/05。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'

vi.mock('@/services/apiProxy', () => ({
  api: { get: vi.fn(), post: vi.fn() },
}))

import { api } from '@/services/apiProxy'
import { isK1BadDebtAccount, readK14AdjustmentNets, useK1Adjustment } from '../useK1Adjustment'

function line(code: string, debit: number, credit: number) {
  return { standard_account_code: code, account_name: code, debit_amount: debit, credit_amount: credit }
}

function setup() {
  const allResponses = ref(new Map<string, any>())
  const onSave = vi.fn((id: string, value: any) => {
    allResponses.value.set(id, { item_id: id, conclusion: null, remark: JSON.stringify(value) })
  })
  const state = useK1Adjustment({
    wpId: ref('wp-1'),
    projectId: ref('proj-1'),
    allResponses,
    isReadonly: ref(false),
    auditYear: ref(2025),
    onSave,
  })
  return { state, allResponses }
}

describe('K1-4 调整分录模块同步', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('请求只取已审批，且本地再过滤未审批分录组', async () => {
    ;(api.get as any).mockResolvedValue({
      items: [
        { entry_group_id: 'g-ok', adjustment_type: 'aje', review_status: 'approved', line_items: [line('1221', 1000, 0), line('1002', 0, 1000)] },
        { entry_group_id: 'g-draft', adjustment_type: 'aje', review_status: 'draft', line_items: [line('1221', 500, 0), line('1002', 0, 500)] },
      ],
    })
    const { state } = setup()
    const n = await state.syncFromAdjustmentModule()
    const params = (api.get as any).mock.calls[0][1].params
    expect(params.review_status).toBe('approved')
    expect(n).toBe(2)
    expect(new Set(state.rows.value.map((r) => r.sourceGroupId))).toEqual(new Set(['g-ok']))
  })

  it('只调 1231-03 的分录组也同步，坏账净额只计 1231-03', async () => {
    ;(api.get as any).mockResolvedValue({
      items: [
        { entry_group_id: 'g-bd', adjustment_type: 'aje', review_status: 'approved', line_items: [line('6702', 300, 0), line('1231-03', 0, 300)] },
        // 应收账款坏账准备调整：不属于 K1，整组不同步
        { entry_group_id: 'g-ar', adjustment_type: 'aje', review_status: 'approved', line_items: [line('6702', 800, 0), line('1231-02', 0, 800)] },
      ],
    })
    const { state, allResponses } = setup()
    expect(await state.syncFromAdjustmentModule()).toBe(2)
    expect(new Set(state.rows.value.map((r) => r.sourceGroupId))).toEqual(new Set(['g-bd']))
    expect(readK14AdjustmentNets(allResponses.value).badDebtAjeNet).toBe(-300)
  })

  it('同一分录组里的 1231-02 行不计入 K1 坏账净额', () => {
    const map = new Map<string, any>()
    map.set('K1-4-adj-entries', {
      item_id: 'K1-4-adj-entries',
      remark: JSON.stringify([
        { accountCode: '1221', debitAmount: 0, creditAmount: 1000, category: '账项调整' },
        { accountCode: '1231-03', debitAmount: 100, creditAmount: 0, category: '账项调整' },
        { accountCode: '1231-02', debitAmount: 400, creditAmount: 0, category: '账项调整' },
        { accountCode: '1231', debitAmount: 50, creditAmount: 0, category: '账项调整' },
      ]),
    })
    const nets = readK14AdjustmentNets(map)
    expect(nets.receivableAjeNet).toBe(-1000)
    expect(nets.badDebtAjeNet).toBe(150)
  })

  it('坏账科目判定', () => {
    expect(isK1BadDebtAccount('1231')).toBe(true)
    expect(isK1BadDebtAccount('1231-03')).toBe(true)
    expect(isK1BadDebtAccount('1231.03')).toBe(true)
    for (const code of ['1231-01', '1231-02', '1231-04', '1231-05', '123102', '1231.02']) {
      expect(isK1BadDebtAccount(code)).toBe(false)
    }
    expect(isK1BadDebtAccount('1221')).toBe(false)
  })
})
