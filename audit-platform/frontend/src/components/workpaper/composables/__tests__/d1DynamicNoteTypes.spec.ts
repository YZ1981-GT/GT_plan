/**
 * D1 票据种类按实际内容出行（不写死银承 / 商承）+ D1 明细之间的勾稽 / 检查比例 + D1-1 期初试算差异。
 *
 * spec: formula-hub-data-chain-closure · design §8.5
 */
import { ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'

import {
  matchD1NoteTypeCategory,
  readD1Categories,
  readD1NoteTypeOptions,
  D1_ADJ_TB_AMOUNT_PRIOR_KEY,
} from '../d1AdjudicationModel'
import {
  d1CustomerVsCategoryChecks,
  d1InspectionRatios,
  d1PledgeVsMemoCheck,
  readD1MemoPledgedAmount,
} from '../d1DetailCrossChecks'
import { d1PortfolioClassRows } from '../d1DisclosureSnapshot'
import { d1DateValue, useD1EndorsementDetail } from '../useD1EndorsementDetail'
import { emptyMemoRow, groupMemoRowsByNoteType, memoBucketOf, type MemoRow } from '../useD1MemoReconciliation'
import { useD1Adjudication } from '../useD1Adjudication'

type Resp = { item_id: string; conclusion: string | null; remark: string | null }

function mapOf(seed: Record<string, unknown>): Map<string, Resp> {
  const m = new Map<string, Resp>()
  for (const [k, v] of Object.entries(seed)) {
    m.set(k, { item_id: k, conclusion: null, remark: typeof v === 'string' ? v : JSON.stringify(v) })
  }
  return m
}

const CAT_ROWS = [
  { rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 800, currentIncrease: 500, currentDecrease: 300 },
  { rowId: 'fixed-finance', category: '财务公司承兑汇票' },
  { rowId: 'fixed-commercial', category: '商业承兑汇票', priorUnadjusted: 200, currentIncrease: 100 },
  { rowId: 'dynamic-lc', category: '信用证', priorUnadjusted: 50, currentIncrease: 10, currentDecrease: 20 },
]

describe('票据种类候选与审定表种类', () => {
  it('模板预置的财务公司承兑汇票没有数时不进审定表，有数时进', () => {
    const labels = readD1Categories(mapOf({ 'D1-cat-rows': CAT_ROWS })).map((c) => c.label)
    expect(labels).toEqual(['银行承兑汇票', '商业承兑汇票', '信用证'])
    const withFinance = CAT_ROWS.map((r) => (r.rowId === 'fixed-finance' ? { ...r, priorUnadjusted: 7 } : r))
    expect(readD1Categories(mapOf({ 'D1-cat-rows': withFinance })).map((c) => c.label)).toContain('财务公司承兑汇票')
  })

  it('明细表下拉 = D1-2 实际种类 + 模板预置种类 + 行里已填的种类', () => {
    const opts = readD1NoteTypeOptions(mapOf({ 'D1-cat-rows': CAT_ROWS }), ['保函', '信用证', ''])
    expect(opts).toEqual(['银行承兑汇票', '商业承兑汇票', '信用证', '财务公司承兑汇票', '保函'])
    // D1-2 还没保存过：模板三类可选
    expect(readD1NoteTypeOptions(mapOf({}))).toEqual(['银行承兑汇票', '商业承兑汇票', '财务公司承兑汇票'])
  })

  it('票据种类按最长命中匹配（「银行承兑」归银行承兑汇票，不被短名抢先）', () => {
    const cats = readD1Categories(mapOf({ 'D1-cat-rows': CAT_ROWS }))
    expect(matchD1NoteTypeCategory('银行承兑', cats)?.label).toBe('银行承兑汇票')
    expect(matchD1NoteTypeCategory(' 信用证 ', cats)?.label).toBe('信用证')
    expect(matchD1NoteTypeCategory('保函', cats)).toBeNull()
  })
})

describe('D1-7 备查簿按实际票据种类分组', () => {
  function row(noteType: string, amount: number, extra: Partial<MemoRow> = {}): MemoRow {
    return { ...emptyMemoRow(memoBucketOf(noteType), 'dynamic', noteType), amount, ...extra }
  }

  it('分桶：银承进区一，其余种类（含财务公司 / 信用证）进区二', () => {
    expect(memoBucketOf('银行承兑汇票')).toBe('bank')
    expect(memoBucketOf('财务公司承兑汇票')).toBe('commercial')
    expect(memoBucketOf('信用证')).toBe('commercial')
  })

  it('组序 = D1-2 种类顺序，银承 / 商承恒在，其余种类有行才出组，小计按组求和', () => {
    const rows = [row('信用证', 10), row('银行承兑', 5), row('财务公司承兑汇票', 3), row('信用证', 2)]
    const groups = groupMemoRowsByNoteType(rows, ['银行承兑汇票', '商业承兑汇票', '信用证', '保函'])
    expect(groups.map((g) => g.label)).toEqual(['银行承兑汇票', '商业承兑汇票', '信用证', '财务公司承兑汇票'])
    expect(groups.map((g) => g.subtotal.amount)).toEqual([5, 0, 12, 3])
    expect(groups[2].subtotal.noteType).toBe('信用证小计')
  })
})

describe('附注分类表「按组合计提-{种类}」行', () => {
  it('每个实际票据种类一行，slug / 种类名从 rowId / 行名取', () => {
    const rows = [
      { rowId: 'class-end-individual', label: '按单项计提', balance: 0, provision: 0 },
      { rowId: 'class-end-portfolio-bank', label: '按组合计提-银行承兑汇票', balance: 1000, provision: 0 },
      { rowId: 'class-end-portfolio-c-lc', label: '按组合计提-信用证', balance: 40, provision: 1 },
    ]
    expect(d1PortfolioClassRows(rows, 'end').map((p) => [p.slug, p.label])).toEqual([
      ['bank', '银行承兑汇票'],
      ['c-lc', '信用证'],
    ])
    expect(d1PortfolioClassRows(rows, 'prior')).toEqual([])
  })
})

describe('D1 明细之间的勾稽与检查比例', () => {
  const map = mapOf({ 'D1-cat-rows': CAT_ROWS })

  it('D1-3 合计 ↔ D1-2 合计（含信用证等全部种类）', () => {
    // D1-2：期初审定 800+0+200+50 = 1050；期末审定 1000+0+300+40 = 1340
    const [prior, current] = d1CustomerVsCategoryChecks(map, { priorAudited: 1050, currentAudited: 1340.004 })
    expect([prior.reference, prior.matched]).toEqual([1050, true])
    expect([current.reference, current.matched, current.diff]).toEqual([1340, true, 0])
    const bad = d1CustomerVsCategoryChecks(map, { priorAudited: 1000, currentAudited: 1340 })
    expect([bad[0].matched, bad[0].diff]).toEqual([false, -50])
  })

  it('D1-12 质押金额 ↔ D1-7「是否质押 = 是」，两个分桶都算、小计行不算', () => {
    const memo = {
      bankRows: [{ amount: 100, isPledged: '是' }, { amount: 7, isPledged: '否' }],
      commercialRows: [{ amount: 30, isPledged: '是', noteType: '信用证' }, { amount: 130, isPledged: '是', rowType: 'summary' }],
    }
    const m = mapOf({ 'D1-memo-rows': memo })
    expect(readD1MemoPledgedAmount(m)).toBe(130)
    expect(d1PledgeVsMemoCheck(m, 130).matched).toBe(true)
    expect(d1PledgeVsMemoCheck(m, 100).diff).toBe(-30)
    expect(readD1MemoPledgedAmount(mapOf({}))).toBe(0)
  })

  it('D1-13 检查比例：账面取 D1-2 本期增加 / 本期减少 / 期末审定，账面为 0 留空，4 位小数', () => {
    const rows = d1InspectionRatios(map, { debit: 205, credit: 0, ending: 1000 })
    expect(rows.map((r) => [r.direction, r.bookAmount, r.ratio])).toEqual([
      ['本期借方', 610, 0.3361],
      ['本期贷方', 320, 0],
      ['期末余额', 1340, 0.7463],
    ])
    expect(d1InspectionRatios(mapOf({}), { debit: 5, credit: 5, ending: 5 }).every((r) => r.ratio === null)).toBe(true)
  })
})

describe('D1-8 从备查簿导入只带截止日尚未到期的票据', () => {
  it('d1DateValue 只认 年-月-日 前缀', () => {
    expect(d1DateValue('2025-12-31')).toBe(Date.UTC(2025, 11, 31))
    expect(d1DateValue('2025/1/5 00:00')).toBe(Date.UTC(2025, 0, 5))
    expect(d1DateValue('')).toBeNull()
    expect(d1DateValue('次年')).toBeNull()
  })

  it('到期日早于截止日的跳过；到期日没填的仍带入；没有截止日不过滤', () => {
    const api = useD1EndorsementDetail({
      allResponses: ref(new Map()),
      wpId: ref('wp'),
      projectId: ref('p'),
      saveImmediate: vi.fn(async () => {}),
      isReadonly: ref(false),
    } as never)
    const memo = (maturityDate: string, noteNumber: string) =>
      ({ ...emptyMemoRow('bank', 'dynamic', '银行承兑汇票'), status: '背书', maturityDate, noteNumber }) as MemoRow
    const src = [memo('2025-06-30', 'A'), memo('2026-03-31', 'B'), memo('', 'C'), memo('2025-12-31', 'D')]
    expect(api.importFromMemo('endorse', src, '2025-12-31')).toEqual({ imported: 3, skippedMatured: 1 })
    expect(api.endorseRows.value.map((r) => r.noteNumber)).toEqual(['B', 'C', 'D'])
    expect(api.importFromMemo('endorse', src, '')).toEqual({ imported: 4, skippedMatured: 0 })
  })
})

describe('D1-1 期初试算平衡表差异（模板 E20 = E18 − E19）', () => {
  function setup(seed: Record<string, unknown>, opening: number) {
    return useD1Adjudication({
      allResponses: ref(mapOf(seed)),
      wpId: ref('wp-1'),
      projectId: ref('proj-1'),
      saveImmediate: vi.fn(async () => {}),
      loadSubWorkpaperData: vi.fn(async () => ({})),
      isReadonly: ref(false),
      tbSeedAmount: ref(0),
      tbSeedOpeningAmount: ref(opening),
    } as unknown as Parameters<typeof useD1Adjudication>[0])
  }

  it('期初审定净值对期初 TB 净额，手工录入优先', () => {
    const api = setup({ 'D1-cat-rows': CAT_ROWS }, 1050)
    expect(api.trialBalanceDiffPrior.value).toMatchObject({ tbAmount: 1050, auditedAmount: 1050, diff: 0, matched: true })
    const manual = setup({ 'D1-cat-rows': CAT_ROWS, [D1_ADJ_TB_AMOUNT_PRIOR_KEY]: '1000' }, 1050)
    expect(manual.trialBalanceDiffPrior.value).toMatchObject({ tbAmount: 1000, diff: 50, matched: false })
    // 期末差异不受期初影响
    expect(manual.trialBalanceDiff.value.auditedAmount).toBe(1340)
  })
})
