/**
 * D7-1 逐格覆盖状态机的判据 —— 纯函数反证式（Property 8）+ **跑同步器**运行时判据。
 *
 * spec: d567-sync-coverage-via-row-table-engine · Requirements 4.4 / 4.5 / 4.6；d5-d6-d7-formula-hub-linkage §3
 *
 * 判据构造法（同 D3）：不写死聚合口径，先挂载拿 S1 态的派生值当基准，再据它构造覆盖 / 上游变化。
 * 上游 = D7-2 明细（审定表期末未审派生值：按性质 = 同性质「期末未审余额」之和，按账龄 = 审定账龄之和 − 手工调整）。
 * 🔴 期初直接取 D7-2 明细（E / F / G），不再是派生格（原先两列四态 + 调整取 D7-3 汇总表 ⇒ 调整算两遍）。
 */
import { describe, it, expect } from 'vitest'
import { ref, effectScope, nextTick, type Ref } from 'vue'
import * as fc from 'fast-check'
import { resolveCellState, displayValueForCellState } from '../shared/dynamicAdjudicationRows'
import { useD7Adjudication } from '../useD7Adjudication'
import { PRESET_SEGMENTS } from '@/composables/useAgingConfig'
import type { ChecklistResponse } from '../useD7FormData'

type Responses = Ref<Map<string, ChecklistResponse>>

const SEGS = PRESET_SEGMENTS.THREE_YEAR
const itemId = (block: string, rowKey: string, field: string) => `D7-1-adj-${block}-${rowKey}-${field}`
const snapId = (block: string, rowKey: string, field: string) => `${itemId(block, rowKey, field)}-snap`

function detail(rows: Array<{ natureType: string; endUnadjusted: number; within1?: number; priorUnadjusted?: number }>) {
  return JSON.stringify(rows.map((r) => ({
    natureType: r.natureType, endUnadjusted: r.endUnadjusted, endAudited: r.endUnadjusted,
    priorUnadjusted: r.priorUnadjusted ?? 0, priorAudited: r.priorUnadjusted ?? 0,
    agingAudited: { within1: r.within1 ?? r.endUnadjusted },
  })))
}

function setRaw(responses: Responses, id: string, raw: string | number): void {
  responses.value.set(id, { item_id: id, conclusion: null, remark: String(raw) })
  responses.value = new Map(responses.value)
}
function readRawValue(responses: Responses, id: string): string {
  return String(responses.value.get(id)?.remark ?? '')
}

function run(responses: Responses, saved: string[] = []) {
  const scope = effectScope()
  const debouncedSave = (id: string, data: Partial<ChecklistResponse>) => {
    saved.push(id)
    const existing = responses.value.get(id) || { item_id: id, conclusion: null, remark: null }
    responses.value.set(id, { ...existing, ...data } as ChecklistResponse)
  }
  const api = scope.run(() => useD7Adjudication({
    allResponses: responses,
    crossSheet: { agingSegments: ref(SEGS) } as any,
    saveImmediate: async () => {},
    debouncedSave,
    wpId: ref('wp-test'),
    projectId: ref('proj-test'),
    isReadonly: ref(false),
  }))!
  return { api, dispose: () => scope.stop() }
}

type Api = ReturnType<typeof useD7Adjudication>
const natureRow = (api: Api, rowKey: string) => api.natureRows.value.find((r) => r.rowKey === rowKey)!
const agingRow = (api: Api, rowKey: string) => api.agingRows.value.find((r) => r.rowKey === rowKey)!
function marks(api: Api): number {
  return [...api.natureRows.value, ...api.agingRows.value].filter((r) => r.cellOverrides).length
}

function mount(rows = [{ natureType: '预收货款', endUnadjusted: 100, priorUnadjusted: 10 },
  { natureType: '预收工程款', endUnadjusted: 300 }]) {
  const responses = ref(new Map<string, ChecklistResponse>()) as Responses
  setRaw(responses, 'D7-2-rows', detail(rows))
  return { responses, ...run(responses) }
}

describe('D7-P8 反证式（纯函数）：只改 derived 不改 stored/snap ⇒ 零覆盖标记', () => {
  it('stored==snap ⇒ 覆盖标记数(S2+S4)恒为 0', () => {
    fc.assert(fc.property(
      fc.array(fc.record({
        base: fc.double({ min: -1e9, max: 1e9, noNaN: true, noDefaultInfinity: true }),
        newDerived: fc.double({ min: -1e9, max: 1e9, noNaN: true, noDefaultInfinity: true }),
      }), { minLength: 1, maxLength: 20 }),
      (cells) => cells.every(({ base, newDerived }) => !['S2', 'S4'].includes(resolveCellState(base, base, newDerived))),
    ), { numRuns: 5 })
  })

  it('对照：真改了 stored（stored≠snap）⇒ 覆盖标记出现', () => {
    expect(resolveCellState(100, 50, 50)).toBe('S2')
    expect(resolveCellState(100, 50, 999)).toBe('S4')
    expect(displayValueForCellState('S4', 100, 999)).toBe(100)
  })
})

describe('D7 宿主重载（spec page-4xx-and-open-without-write R2）', () => {
  it('已存审计说明变了不把读回的说明再存一次', async () => {
    const responses = ref(new Map<string, ChecklistResponse>()) as Responses
    setRaw(responses, 'D7-2-rows', detail([{ natureType: '预收货款', endUnadjusted: 100 }]))
    setRaw(responses, 'D7-1-note-conclusion', '结论A')
    const saved: string[] = []
    const { dispose } = run(responses, saved)
    try {
      await nextTick()
      setRaw(responses, 'D7-1-note-conclusion', '结论B')
      await nextTick()
      await nextTick()
      expect(saved.filter((id) => id.startsWith('D7-1-note-'))).toEqual([])
    } finally { dispose() }
  })
})

describe('D7-P8 跑同步器：真实 composable 里派生格四态可达', () => {
  it('挂载即 S1：性质 / 账龄两区都显示派生值，期初取明细，零覆盖标记', async () => {
    const { api, dispose } = mount()
    try {
      await nextTick()
      expect(natureRow(api, 'revenue').currentUnadjusted).toBe(100)
      expect(natureRow(api, 'revenue').priorUnadjusted).toBe(10)
      expect(agingRow(api, 'within-1-year').currentUnadjusted).toBe(400)
      expect(marks(api)).toBe(0)
    } finally { dispose() }
  })

  it('只改上游（D7-2）⇒ 跟随，零覆盖标记；打开与上游变化都不往 store 写派生格 / snap（spec page-4xx-and-open-without-write R2）', async () => {
    const { api, responses, dispose } = mount()
    try {
      await nextTick()
      setRaw(responses, 'D7-2-rows', detail([{ natureType: '预收货款', endUnadjusted: 250 },
        { natureType: '预收工程款', endUnadjusted: 300 }]))
      await nextTick()
      expect(natureRow(api, 'revenue').currentUnadjusted).toBe(250)
      expect(marks(api)).toBe(0)
      expect(readRawValue(responses, snapId('nature', 'revenue', 'currentUnadjusted'))).toBe('')
      expect(readRawValue(responses, itemId('nature', 'revenue', 'currentUnadjusted'))).toBe('')
    } finally { dispose() }
  })

  it('S2 → S4：覆盖后上游再变 ⇒ 三值互不相等、显示覆盖值、snap 在 store 冻结', async () => {
    const { api, responses, dispose } = mount()
    try {
      await nextTick()
      // 经页面编辑覆盖：updateCell 同时记下此刻派生值为 snap
      api.updateCell('revenue', 'currentUnadjusted', 1100)
      await nextTick()
      expect(natureRow(api, 'revenue').cellOverrides?.currentUnadjusted?.state).toBe('S2')
      setRaw(responses, 'D7-2-rows', detail([{ natureType: '预收货款', endUnadjusted: 250 },
        { natureType: '预收工程款', endUnadjusted: 300 }]))
      await nextTick()
      const cell = natureRow(api, 'revenue').cellOverrides?.currentUnadjusted
      expect(cell?.state).toBe('S4')
      expect([cell!.stored, cell!.snap, cell!.derived]).toEqual([1100, 100, 250])
      expect(natureRow(api, 'revenue').currentUnadjusted).toBe(1100)
      expect(readRawValue(responses, snapId('nature', 'revenue', 'currentUnadjusted'))).toBe('100')
    } finally { dispose() }
  })

  it('覆盖值参与小计 / 合同负债合计；账龄区覆盖参与账龄合计', async () => {
    const { api, responses, dispose } = mount()
    try {
      await nextTick()
      expect(natureRow(api, 'nature-subtotal').currentUnadjusted).toBe(400)
      setRaw(responses, itemId('nature', 'revenue', 'currentUnadjusted'), 1100)
      setRaw(responses, itemId('nature', 'non-current-deduction', 'currentUnadjusted'), 50)
      setRaw(responses, itemId('aging', 'within-1-year', 'currentUnadjusted'), 1500)
      await nextTick()
      expect(natureRow(api, 'nature-subtotal').currentUnadjusted).toBe(1400)
      expect(natureRow(api, 'contract-liability-total').currentUnadjusted).toBe(1350)
      expect(agingRow(api, 'aging-total').currentUnadjusted).toBe(1500)
    } finally { dispose() }
  })

  it('恢复取数只影响被点那一格，当场写对；期初字段不受理', async () => {
    const { api, responses, dispose } = mount()
    try {
      await nextTick()
      setRaw(responses, itemId('nature', 'revenue', 'currentUnadjusted'), 1100)
      setRaw(responses, itemId('nature', 'engineering', 'currentUnadjusted'), 900)
      await nextTick()
      api.restoreDerivedValue('nature', 'revenue', 'priorUnadjusted')
      expect(readRawValue(responses, itemId('nature', 'revenue', 'priorUnadjusted'))).toBe('')
      api.restoreDerivedValue('nature', 'revenue', 'currentUnadjusted')
      expect(readRawValue(responses, itemId('nature', 'revenue', 'currentUnadjusted'))).toBe('100')
      await nextTick()
      expect(natureRow(api, 'revenue').cellOverrides).toBeUndefined()
      expect(natureRow(api, 'engineering').cellOverrides?.currentUnadjusted?.state).toBe('S2')
    } finally { dispose() }
  })

  it('审定表手工调整在明细有行时不参与性质行（调整取 D7-2）', async () => {
    const { api, responses, dispose } = mount()
    try {
      setRaw(responses, itemId('nature', 'revenue', 'currentAje'), 999)
      await nextTick()
      expect(natureRow(api, 'revenue').currentAje).toBe(0)
      expect(natureRow(api, 'revenue').currentAudited).toBe(100)
    } finally { dispose() }
  })
})
