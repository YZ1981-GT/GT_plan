/**
 * spec consol-five-feature-closure R3：内部现金流抵消表项目来自本项目现金流量表明细行（存行次编码），
 * 不再在前端本地生成分录；付款 ≠ 收款时生成前写明差异并确认。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'

const getCashFlowItems = vi.fn()
vi.mock('@/services/consolidationApi', () => ({ getCashFlowItems: (...a: any[]) => getCashFlowItems(...a) }))
vi.mock('@/composables/useExcelIO', () => ({ useExcelIO: () => ({ exportTemplate: vi.fn(), exportData: vi.fn(), onFileSelected: vi.fn() }) }))
vi.mock('@/stores/displayPrefs', () => ({ useDisplayPrefsStore: () => ({ fmt: (v: any) => String(v) }) }))

import InternalCashFlowSheet from '@/components/consolidation/worksheets/InternalCashFlowSheet.vue'
import { cashflowDiffText, cashflowDiffs } from '@/components/consolidation/composables/elimSheet'

const ITEMS = [
  { row_code: 'CFS-002', row_name: '销售商品、提供劳务收到的现金', direction: 'in' },
  { row_code: 'CFS-006', row_name: '购买商品、接受劳务支付的现金', direction: 'out' },
]

describe('InternalCashFlowSheet', () => {
  beforeEach(() => { getCashFlowItems.mockReset() })

  it('项目来自接口并按方向分；旧数据只有名称时按名称补编码，对不上的不补', async () => {
    getCashFlowItems.mockResolvedValue(ITEMS)
    const wrapper = shallowMount(InternalCashFlowSheet, {
      props: {
        companies: [{ name: '甲', code: 'A', ratio: 1 }], projectId: 'p1',
        initialRows: [
          { payerCompany: '甲', receiverCompany: '母公司', payerItem: '购买商品、接受劳务支付的现金', payerAmount: 10,
            receiverItem: '销售商品、提供劳务收到的现金', receiverAmount: 10 },
          { payerCompany: '甲', receiverCompany: '母公司', payerItem: '销售商品、提供劳务收到的现金', payerAmount: 5,
            receiverItem: '自己写的项目', receiverAmount: 5 },
        ],
      },
      global: { stubs: { GtEditableTable: true } },
    })
    await flushPromises()
    expect(getCashFlowItems).toHaveBeenCalledWith('p1')
    const vm = wrapper.vm as any
    expect(vm.payerOptions.map((i: any) => i.row_code)).toEqual(['CFS-006'])
    expect(vm.receiverOptions.map((i: any) => i.row_code)).toEqual(['CFS-002'])
    expect([vm.rows[0].payerItemCode, vm.rows[0].receiverItemCode]).toEqual(['CFS-006', 'CFS-002'])
    expect([vm.rows[1].payerItemCode, vm.rows[1].receiverItemCode]).toEqual([undefined, undefined])
    vm.pickItem(vm.rows[1], 'receiver', 'CFS-002')
    expect([vm.rows[1].receiverItemCode, vm.rows[1].receiverItem]).toEqual(['CFS-002', '销售商品、提供劳务收到的现金'])
    expect(wrapper.emitted('entries-changed')).toBeUndefined()
  })
})

describe('内部现金流差异确认', () => {
  it('从预览摘要读差异并逐行写明按较小金额抵销', () => {
    const diffs = cashflowDiffs({ source_summary: { cashflow_diffs: [
      { row: 1, payer: '甲', receiver: '乙', payer_amount: '50.00', receiver_amount: '40.00', difference: '10.00', used_amount: '40.00' },
    ] } } as any)
    expect(diffs).toHaveLength(1)
    const text = cashflowDiffText(diffs)
    expect(text).toContain('第 1 行 甲 → 乙：付款 50.00、收款 40.00，差异 10.00，按 40.00 抵销')
    expect(cashflowDiffs({} as any)).toEqual([])
  })
})
