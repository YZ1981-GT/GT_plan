/**
 * D2 审定表「带入调整」落到 D2-2 客户行（spec formula-hub-data-chain-closure §8.11）。
 *
 * 判据：①明细有行时目标是客户行、写进该行 AJE / RJE 并重算期末审定，D2-1 SUMIF 跟着变（原先写审定表分类格，明细有行时不生效）
 * ②猜目标按最长客户名、猜不到留空（不默认落到末行）③台账与后端同形，只记实际选了目标的分录组。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import {
  detailBringInRows, readD2CentralAppliedGroupIds, recordD2ManualCentralApplied, setDetailAdjustment,
} from '../d2DetailBringIn'
import { guessTargetRowKey } from '../useAdjudicationAdjustmentPull'
import { readD2AdjudicationTotals } from '../d2AdjudicationModel'
import AdjudicationBringInDialog from '@/components/adjustment/AdjudicationBringInDialog.vue'

const DETAIL = JSON.stringify([
  { rowId: 'r1', customerName: '阜阳市人民医院', creditRiskClassification: '账龄组合', priorUnadjusted: 100, priorAje: 0,
    priorRje: 0, debitOccurrence: 0, creditOccurrence: 0, reclassification: 0, currentUnadjusted: 100, currentAje: 0,
    currentRje: 0, currentAudited: 100 },
  { rowId: 'r2', customerName: '人民医院', creditRiskClassification: '单项计提', priorUnadjusted: 50, currentUnadjusted: 50,
    currentAje: 2, currentRje: 0, currentAudited: 52 },
  { rowId: '', customerName: '无行号' },
])

describe('D2 带入调整 → D2-2 客户行', () => {
  it('目标是有行号、有客户名的明细行', () => {
    expect(detailBringInRows(DETAIL)).toEqual([
      { rowKey: 'r1', name: '阜阳市人民医院', aje: 0, rje: 0 }, { rowKey: 'r2', name: '人民医院', aje: 2, rje: 0 }])
    expect(detailBringInRows('[]')).toEqual([])
    expect(detailBringInRows('{bad')).toEqual([])
  })

  it('写进客户行并重算期末审定，D2-1 账龄组合 AJE 跟着变', () => {
    const raw = setDetailAdjustment(DETAIL, 'r1', 'aje', 30)
    const row = JSON.parse(raw).find((r: any) => r.rowId === 'r1')
    expect(row.currentAje).toBe(30)
    expect(row.currentAudited).toBe(130)
    const totals = readD2AdjudicationTotals((id) => (id === 'D2-detail-rows' ? raw : null))
    expect(totals.classes.find((c) => c.rowKey === 'aging')!.current.aje).toBe(30)
    expect(setDetailAdjustment(DETAIL, 'nope', 'rje', 1)).toBe(DETAIL)
  })

  it('猜目标：最长客户名优先；明细模式猜不到留空', () => {
    const rows = detailBringInRows(DETAIL)
    expect(guessTargetRowKey({ description: '调整阜阳市人民医院坏账', accountNames: [] }, rows)).toBe('r1')
    expect(guessTargetRowKey({ description: '跨期收入', accountNames: ['应收账款'] }, rows, { fallback: false })).toBe('')
    // 分类行模式（默认）仍兜底末行
    expect(guessTargetRowKey({ description: '跨期收入', accountNames: ['应收账款'] }, rows)).toBe('r2')
  })

  it('台账与后端同形：已有组不改，_cells 保留', () => {
    const raw = recordD2ManualCentralApplied('{"_cells":{"r1|currentAje":[0,30]},"g1":{"by":"backend"}}', ['g1', 'g2'],
      [{ rowKey: 'r1', aje: 5, rje: 0 }])
    expect(Object.keys(JSON.parse(raw))).toEqual(['_cells', 'g1', 'g2'])
    expect(JSON.parse(raw).g2.by).toBe('manual')
    expect(readD2CentralAppliedGroupIds(raw)).toEqual(['g1', 'g2'])
  })

  it('弹窗只上报实际选了目标行的分录组', async () => {
    const matches = [
      { entry_group_id: 'g1', adjustment_no: 'AJE-1', adjustment_type: 'aje', description: '阜阳市人民医院', accountNames: [], net: 30 },
      { entry_group_id: 'g2', adjustment_no: 'AJE-2', adjustment_type: 'aje', description: '无名', accountNames: [], net: 5 },
    ]
    const w = mount(AdjudicationBringInDialog, {
      props: { modelValue: true, matches: matches as any, rowOptions: detailBringInRows(DETAIL), noFallbackGuess: true },
      global: { stubs: { 'el-dialog': { template: '<div><slot /><slot name="footer" /></div>' }, 'el-table': true,
        'el-empty': true, 'el-tag': true, 'el-button': { template: '<button @click="$emit(\'click\')"><slot /></button>' } } },
    })
    await w.findAll('button')[1].trigger('click')
    const [payload] = w.emitted('apply')![0] as any[]
    expect(payload.groupIds).toEqual(['g1'])
    expect(payload.allocations).toEqual([{ rowKey: 'r1', aje: 30, rje: 0 }])
  })
})
