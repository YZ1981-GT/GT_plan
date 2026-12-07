/**
 * D1 集中调整带入台账（spec formula-hub-data-chain-closure R5）
 *
 * 后端公式中枢自动带入分配无歧义的已审批调整并记 `by: 'backend'`；「带入调整」弹窗手工带入后记 `by: 'manual'`。
 * 台账里的分录组弹窗不再列出，两边都不会重复带入。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { defineComponent, h } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

import {
  D1_ADJ_CENTRAL_APPLIED_KEY,
  readD1CentralAppliedGroupIds,
  recordD1ManualCentralApplied,
} from '../d1AdjudicationModel'

const h0 = vi.hoisted(() => ({ list: vi.fn() }))
vi.mock('@/services/auditPlatformApi', () => ({ listAdjustments: h0.list }))
vi.mock('element-plus', () => ({ ElMessage: { info: vi.fn(), success: vi.fn(), warning: vi.fn() } }))
vi.mock('@/utils/eventBus', () => ({ eventBus: { emit: vi.fn() } }))

const map = (remark: string | null) =>
  new Map(remark === null ? [] : [[D1_ADJ_CENTRAL_APPLIED_KEY, { item_id: D1_ADJ_CENTRAL_APPLIED_KEY, remark, conclusion: null }]])

describe('D1 集中调整台账', () => {
  it('读出后端与手工两类已带入分录组；坏台账按空', () => {
    expect(readD1CentralAppliedGroupIds(map('{"g1":{"by":"backend"},"g2":{"by":"manual"}}'))).toEqual(['g1', 'g2'])
    expect(readD1CentralAppliedGroupIds(map('not json'))).toEqual([])
    expect(readD1CentralAppliedGroupIds(map(null))).toEqual([])
  })

  it('后端写入检查点 _cells 不算分录组，手工带入时原样保留', () => {
    const ledger = '{"_cells":{"gross-bank|current-aje":[0,30]},"g1":{"by":"backend"}}'
    expect(readD1CentralAppliedGroupIds(map(ledger))).toEqual(['g1'])
    const raw = recordD1ManualCentralApplied(map(ledger), ['g2'], [])
    expect(JSON.parse(raw)._cells).toEqual({ 'gross-bank|current-aje': [0, 30] })
    expect(Object.keys(JSON.parse(raw))).toEqual(['_cells', 'g1', 'g2'])
  })

  it('手工带入只补新组、不改已有组，键排序（与后端台账同形）', () => {
    const raw = recordD1ManualCentralApplied(map('{"g9":{"by":"backend","amount":3}}'), ['g9', 'g2'], [
      { rowKey: 'gross-bank', aje: 5, rje: 0 },
    ])
    expect(JSON.parse(raw)).toEqual({
      g2: { by: 'manual', allocations: [{ rowKey: 'gross-bank', aje: 5, rje: 0 }] },
      g9: { by: 'backend', amount: 3 },
    })
    expect(Object.keys(JSON.parse(raw))).toEqual(['g2', 'g9'])
  })
})

describe('带入调整弹窗不列出台账里的分录组', () => {
  beforeEach(() => {
    h0.list.mockReset()
    h0.list.mockResolvedValue({ items: [
      { entry_group_id: 'g1', adjustment_no: 'AJE-1', adjustment_type: 'aje', line_items: [{ standard_account_code: '1121', debit_amount: 30, credit_amount: 0 }] },
      { entry_group_id: 'g2', adjustment_no: 'AJE-2', adjustment_type: 'aje', line_items: [{ standard_account_code: '1121', debit_amount: 7, credit_amount: 0 }] },
    ] })
  })

  it('打开时去掉已带入组；手工带入回调拿到本次分录组与分配', async () => {
    const { useAdjudicationBringIn } = await import('../useAdjudicationBringIn')
    const applied: Array<[string[], unknown]> = []
    let api: ReturnType<typeof useAdjudicationBringIn> | null = null
    const Host = defineComponent({
      setup() {
        api = useAdjudicationBringIn({
          projectId: 'p', year: 2025, subjectPrefix: '1121', direction: 'debit', subjectCode: '1121', wpCode: 'D1',
          subjectLabel: '应收票据', rows: { value: [{ rowKey: 'gross-bank', name: '银行承兑汇票', aje: 0, rje: 0 }] } as any,
          updateCell: () => {}, totalAudited: () => 0,
          excludeGroupIds: () => ['g1'],
          onApplied: (ids, allocs) => applied.push([ids, allocs]),
        })
        return () => h('div')
      },
    })
    mount(Host)
    await flushPromises()
    expect(api!.adjPull.matches.value.map((m) => m.entry_group_id)).toEqual(['g2'])
    await api!.open()
    expect(api!.adjPull.matches.value.map((m) => m.entry_group_id)).toEqual(['g2'])
    api!.apply({ allocations: [{ rowKey: 'gross-bank', aje: 7, rje: 0 }] })
    expect(applied).toEqual([[['g2'], [{ rowKey: 'gross-bank', aje: 7, rje: 0 }]]])
  })
})
