/**
 * D5-1 逐格覆盖状态机的判据 —— **跑同步器**运行时判据（真正实例化 useD5Adjudication）。
 *
 * spec: d567-sync-coverage-via-row-table-engine · Requirements 4.4 / 4.5 / 4.6；d5-d6-d7-formula-hub-linkage §4
 *
 * 上游 = D5-2 明细（应收票据 / 应收账款期末未审 = 同类别「期末未审余额」之和）与 D5-4 公允价值（OCI 期末 = D5-4 各行
 * （票面 − 公允价值）合计，2026-12-16 起只计测算了的项目）。🔴 原先未审取明细审定、调整再加 D5-3 合计（两行都加）+ 会话累加
 * ⇒ 调整算两遍以上。
 */
import { describe, it, expect } from 'vitest'
import { ref, effectScope, nextTick, type Ref } from 'vue'
import { useD5Adjudication } from '../useD5Adjudication'
import type { ChecklistResponse } from '../useD5FormData'

type Responses = Ref<Map<string, ChecklistResponse>>
const itemId = (rowKey: string, field: string) => `D5-1-adj-${rowKey}-${field}`

function setRaw(responses: Responses, id: string, raw: string | number): void {
  responses.value.set(id, { item_id: id, conclusion: null, remark: String(raw) })
  responses.value = new Map(responses.value)
}
const raw = (responses: Responses, id: string) => String(responses.value.get(id)?.remark ?? '')

function detail(notes: number, accounts: number, notesAje = 0) {
  return JSON.stringify([
    { category: '应收票据', endUnadjusted: notes, endAje: notesAje, endAudited: notes + notesAje, priorUnadjusted: 10 },
    { category: '应收账款', endUnadjusted: accounts, endAudited: accounts },
  ])
}

/** D5-4 两类各测一行：票面 100 / 300，公允价值 90 / 260 ⇒ OCI 变动 = Σ(票面 − 公允价值) = 50 */
const FAIR_VALUE_ROWS = [
  { category: '应收票据', faceValue: 100, fairValue: 90 },
  { category: '应收账款', faceValue: 300, fairValue: 260 },
]

function mount(withFairValue = false) {
  const responses = ref(new Map<string, ChecklistResponse>()) as Responses
  setRaw(responses, 'D5-2-rows', detail(100, 300))
  if (withFairValue) setRaw(responses, 'D5-4-rows', JSON.stringify(FAIR_VALUE_ROWS))
  const scope = effectScope()
  const saved: string[] = []
  const debouncedSave = (id: string, data: Partial<ChecklistResponse>) => {
    saved.push(id)
    const existing = responses.value.get(id) || { item_id: id, conclusion: null, remark: null }
    responses.value.set(id, { ...existing, ...data } as ChecklistResponse)
  }
  const api = scope.run(() => useD5Adjudication({
    allResponses: responses, wpId: ref('wp'), projectId: ref('p'), saveImmediate: async () => {}, debouncedSave,
    isReadonly: ref(false),
  }))!
  const row = (k: string) => api.rows.value.find((r) => r.rowKey === k)!
  return { api, responses, row, saved, dispose: () => scope.stop() }
}

describe('D5-P8 跑同步器：真实 composable 里派生格四态可达', () => {
  it('挂载即 S1：两类别取明细期末未审、期初取明细；OCI = D5-4 各行（票面 − 公允价值）合计', async () => {
    const { row, dispose } = mount(true)
    try {
      await nextTick()
      expect(row('notes-receivable').currentUnadjusted).toBe(100)
      expect(row('notes-receivable').priorUnadjusted).toBe(10)
      expect(row('oci-change').currentUnadjusted).toBe(50)
      expect(row('fv-total').currentAudited).toBe(350)
      expect(row('notes-receivable').cellOverrides).toBeUndefined()
    } finally { dispose() }
  })

  it('调整只取 D5-2（D5-3 与审定表手工调整都不参与）', async () => {
    const { row, responses, dispose } = mount()
    try {
      setRaw(responses, 'D5-2-rows', detail(100, 300, 20))
      setRaw(responses, 'D5-3-rows', JSON.stringify([{ category: '账项调整', debitAmount: 999 }]))
      setRaw(responses, itemId('notes-receivable', 'currentAje'), 555)
      await nextTick()
      expect(row('notes-receivable').currentAje).toBe(20)
      expect(row('accounts-receivable').currentAje).toBe(0)
      expect(row('subtotal').currentAudited).toBe(420)
    } finally { dispose() }
  })

  it('S2 → S4：覆盖后上游再变 ⇒ 显示覆盖值、snap 冻结；恢复取数当场写对', async () => {
    const { row, responses, api, dispose } = mount()
    try {
      await nextTick()
      // 经页面编辑覆盖：updateCell 同时记下此刻派生值为 snap（spec page-4xx-and-open-without-write R2）
      api.updateCell('notes-receivable', 'currentUnadjusted', 1100)
      await nextTick()
      expect(row('notes-receivable').cellOverrides?.currentUnadjusted?.state).toBe('S2')
      setRaw(responses, 'D5-2-rows', detail(250, 300))
      await nextTick()
      const cell = row('notes-receivable').cellOverrides?.currentUnadjusted
      expect([cell?.state, cell?.stored, cell?.snap, cell?.derived]).toEqual(['S4', 1100, 100, 250])
      expect(row('subtotal').currentUnadjusted).toBe(1400)
      api.restoreDerivedValue('notes-receivable')
      expect(raw(responses, itemId('notes-receivable', 'currentUnadjusted'))).toBe('250')
      await nextTick()
      expect(row('notes-receivable').cellOverrides).toBeUndefined()
    } finally { dispose() }
  })

  it('没有 D5-4 行 ⇒ OCI 期末是手工格（不把整个小计当 OCI）', async () => {
    const { row, responses, dispose } = mount()
    try {
      await nextTick()
      expect(row('oci-change').currentUnadjusted).toBe(0)
      expect(row('fv-total').currentAudited).toBe(400)
      setRaw(responses, itemId('oci-change', 'currentUnadjusted'), 30)
      await nextTick()
      expect(row('fv-total').currentAudited).toBe(370)
      expect(row('oci-change').cellOverrides).toBeUndefined()
    } finally { dispose() }
  })

  it('打开与上游变化都不往 store 写派生格 / snap（spec page-4xx-and-open-without-write R2）；Excel 导入式只写主值仍判 S2', async () => {
    const { row, responses, dispose } = mount(true)
    try {
      await nextTick()
      setRaw(responses, 'D5-2-rows', detail(250, 300))
      await nextTick()
      expect(row('notes-receivable').currentUnadjusted).toBe(250)
      const written = [...responses.value.keys()].filter((k) => k.startsWith('D5-1-adj-'))
      expect(written).toEqual([])
      setRaw(responses, itemId('notes-receivable', 'currentUnadjusted'), 900)
      await nextTick()
      expect(row('notes-receivable').cellOverrides?.currentUnadjusted?.state).toBe('S2')
      expect(row('notes-receivable').currentUnadjusted).toBe(900)
    } finally { dispose() }
  })

  it('宿主重载（已存审计说明变了）不把读回的说明再存一次', async () => {
    const { responses, saved, dispose } = mount()
    try {
      await nextTick()
      setRaw(responses, 'D5-1-note-conclusion', '别人改过的结论')
      await nextTick()
      await nextTick()
      expect(saved.filter((id) => id.startsWith('D5-1-note-'))).toEqual([])
    } finally { dispose() }
  })

  it('publishAdjudicated 不再把审定合计写进试算平衡表数', async () => {
    const { api, responses, dispose } = mount()
    try {
      api.publishAdjudicated()
      expect(responses.value.has('D5-1-tb-amount')).toBe(false)
    } finally { dispose() }
  })
})
