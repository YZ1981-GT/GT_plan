/**
 * useF1Detail — 核对行（合计 − TB 数）的 TB 数来源
 *
 * 2026-12-12 浏览器实测缺陷：F1-2 核对行只读 `F1-adj-trial-balance-amount` 的持久值，
 * 没有持久值时 TB 数按 0 算 ⇒「合计 − TB 数」恒等于合计。F1-1 审定表有后端 render 种子回退，
 * F1-2 没有。修复后三种来源的优先级：持久值 > 后端种子 > 0。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref, nextTick } from 'vue'
import { useF1Detail } from '../useF1Detail'
import type { ChecklistResponse } from '../useF1FormData'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
}))

vi.mock('@/services/apiProxy', () => ({
  api: { get: vi.fn().mockRejectedValue(new Error('no aging api')), post: vi.fn() },
}))

vi.mock('@/composables/useAgingConfig', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/composables/useAgingConfig')>()
  return {
    ...actual,
    useAgingConfig: () => ({
      segments: ref(actual.PRESET_SEGMENTS.THREE_YEAR),
      bands: ref([]),
      preset: ref('THREE_YEAR' as const),
      loading: ref(false),
      refresh: vi.fn(),
    }),
  }
})

const TB_KEY = 'F1-adj-trial-balance-amount'

/** 一条期末审定 1,000 的明细行（priorUnadjusted 0，借方 1,000） */
const DETAIL_ROW = {
  rowId: 'r1', customerName: '甲', companyCode: '', relationType: '非关联方', nature: '货款',
  priorUnadjusted: 0, priorAdjustment: 0, priorReclass: 0, priorAudited: 0,
  debit: 1000, credit: 0, endBalance: 1000, entityReclass: 0, endUnadjusted: 1000,
  endAje: 0, endRje: 0, endAudited: 1000,
  agingPrior: {}, agingCurrent: {}, agingAudited: { within1: 1000 },
  postPeriodSettlement: 0, isConfirmed: '', remark: '',
}

describe('useF1Detail verificationRow 的 TB 数来源', () => {
  beforeEach(() => {
    vi.spyOn(window, 'addEventListener').mockImplementation(() => undefined)
    vi.spyOn(window, 'removeEventListener').mockImplementation(() => undefined)
  })

  function setup(extra: Array<[string, string]> = [], seed?: number) {
    const map = new Map<string, ChecklistResponse>([
      ['F1-det-rows', { item_id: 'F1-det-rows', conclusion: null, remark: JSON.stringify([DETAIL_ROW]) }],
      ...extra.map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }] as [string, ChecklistResponse]),
    ])
    const save = vi.fn()
    return useF1Detail({
      allResponses: ref(map),
      wpId: ref('wp-1'),
      projectId: ref('p1'),
      saveImmediate: save,
      debouncedSave: save,
      isReadonly: ref(false),
      relatedParties: ref([]),
      ...(seed === undefined ? {} : { tbAmountSeed: ref(seed) }),
    })
  }

  it('没有持久值时回退后端种子：核对 = 合计 − 种子', async () => {
    const api = setup([], 400)
    await nextTick()
    expect(api.verificationRow.value.endAudited).toBe(600)
  })

  it('持久值优先于种子', async () => {
    const api = setup([[TB_KEY, '250']], 400)
    await nextTick()
    expect(api.verificationRow.value.endAudited).toBe(750)
  })

  it('持久值为 0 也算持久值，不回退种子（用户明确填了 0）', async () => {
    const api = setup([[TB_KEY, '0']], 400)
    await nextTick()
    expect(api.verificationRow.value.endAudited).toBe(1000)
  })

  it('没有持久值也没有种子 ⇒ 按 0（兼容单独挂载）', async () => {
    const api = setup()
    await nextTick()
    expect(api.verificationRow.value.endAudited).toBe(1000)
  })
})
