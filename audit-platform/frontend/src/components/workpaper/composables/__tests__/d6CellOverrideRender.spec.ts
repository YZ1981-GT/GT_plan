/**
 * D6-1 逐格覆盖状态机的判据 —— **跑同步器**运行时判据（真正实例化 useD6Adjudication）。
 *
 * spec: d567-sync-coverage-via-row-table-engine · Requirements 4.4 / 4.5 / 4.6；d5-d6-d7-formula-hub-linkage §5
 *
 * 上游 = D6-2 明细（一、原值按合同类型：期末未审 = 同类型「期末未审」之和）与 D6-3 坏账明细（二、坏账准备按计提方式）。
 * 四态只在期末未审（期初直接取明细）。🔴 原先未审取明细审定、审定表行上的调整再叠加 ⇒ 调整算两遍；期初也走四态，
 *    明细一改期初就被标成「已人工覆盖」。
 */
import { describe, it, expect } from 'vitest'
import { ref, effectScope, nextTick, type Ref } from 'vue'
import { useD6Adjudication } from '../useD6Adjudication'
import type { ChecklistResponse } from '../useD6FormData'

type Responses = Ref<Map<string, ChecklistResponse>>
const itemId = (block: string, rowKey: string, field: string) => `D6-1-adj-${block}-${rowKey}-${field}`

function setRaw(responses: Responses, id: string, raw: string | number): void {
  responses.value.set(id, { item_id: id, conclusion: null, remark: String(raw) })
  responses.value = new Map(responses.value)
}
const raw = (responses: Responses, id: string) => String(responses.value.get(id)?.remark ?? '')

function gross(a: number, b = 300, aje = 0) {
  return JSON.stringify([
    { contractType: '工程施工', endUnadjusted: a, endAje: aje, endAudited: a + aje, priorUnadjusted: 40, priorAudited: 40 },
    { contractType: '', endUnadjusted: b, endAudited: b },
  ])
}
function provision(single: number) {
  return JSON.stringify([
    { category: 'single', endUnadjusted: single, endAudited: single },
    { category: 'group', endUnadjusted: 5, endAudited: 5 },
  ])
}

function mount() {
  const responses = ref(new Map<string, ChecklistResponse>()) as Responses
  setRaw(responses, 'D6-2-rows', gross(100))
  setRaw(responses, 'D6-3-rows', provision(20))
  const saves: string[] = []
  const store = (id: string, data: Partial<ChecklistResponse>) => {
    saves.push(id)
    const existing = responses.value.get(id) || { item_id: id, conclusion: null, remark: null }
    responses.value.set(id, { ...existing, ...data } as ChecklistResponse)
    responses.value = new Map(responses.value)
  }
  const scope = effectScope()
  const api = scope.run(() => useD6Adjudication({
    allResponses: responses, wpId: ref('wp'), projectId: ref('p'),
    saveImmediate: async (id, data) => store(id, data), debouncedSave: store,
    crossSheet: { netValueValidation: ref({ isValid: true, diff: 0 }) } as any,
    isReadonly: ref(false),
  }))!
  const block = (k: string) => api.blocks.value.find((b) => b.blockKey === k)!
  const row = (b: string, k: string) => block(b).rows.find((r) => r.rowKey === k)!
  return { api, responses, saves, block, row, dispose: () => scope.stop() }
}

describe('D6-P8 跑同步器：真实 composable 里派生格四态可达', () => {
  it('挂载即 S1：原值按合同类型（空记「其他」）、坏账按计提方式，期初取明细，净值 = 原值 − 坏账', async () => {
    const { row, block, dispose } = mount()
    try {
      await nextTick()
      expect(row('block1', '工程施工').currentUnadjusted).toBe(100)
      expect(row('block1', '工程施工').priorUnadjusted).toBe(40)
      expect(row('block1', '其他').currentUnadjusted).toBe(300)
      expect(row('block2', 'single').label).toBe('按单项评估计提')
      expect(row('block2', 'single').currentUnadjusted).toBe(20)
      expect(block('block1').blockTotalRow.currentAudited).toBe(400)
      expect(block('block3').blockTotalRow.currentAudited).toBe(375)
      expect(row('block1', '工程施工').cellOverrides).toBeUndefined()
      expect(row('block1', '工程施工').detailDriven).toBe(true)
    } finally { dispose() }
  })

  it('调整只取 D6-2（D6-4 与审定表行上的手工调整都不参与）', async () => {
    const { row, block, responses, dispose } = mount()
    try {
      setRaw(responses, 'D6-2-rows', gross(100, 300, 25))
      setRaw(responses, 'D6-4-rows', JSON.stringify([{ debitAmount: 999, creditAmount: 888 }]))
      setRaw(responses, itemId('block1', '工程施工', 'currentAje'), 555)
      await nextTick()
      expect(row('block1', '工程施工').currentAje).toBe(25)
      expect(block('block1').subtotalRow.currentAudited).toBe(425)
    } finally { dispose() }
  })

  it('S2 → S4：覆盖后上游再变 ⇒ 显示覆盖值、snap 冻结；恢复取数当场写对', async () => {
    const { row, block, responses, api, dispose } = mount()
    try {
      await nextTick()
      // 经页面编辑覆盖：updateCell 同时记下此刻派生值为 snap（spec page-4xx-and-open-without-write R2）
      api.updateCell('block1', '工程施工', 'currentUnadjusted', 1100)
      await nextTick()
      expect(row('block1', '工程施工').cellOverrides?.currentUnadjusted?.state).toBe('S2')
      setRaw(responses, 'D6-2-rows', gross(250))
      await nextTick()
      const cell = row('block1', '工程施工').cellOverrides?.currentUnadjusted
      expect([cell?.state, cell?.stored, cell?.snap, cell?.derived]).toEqual(['S4', 1100, 100, 250])
      // block3 用覆盖后的显示值重算，自身不产生覆盖标记
      expect(block('block3').rows.find((r) => r.rowKey === '工程施工')!.currentUnadjusted).toBe(1100)
      expect(block('block3').rows.every((r) => r.cellOverrides === undefined)).toBe(true)
      api.restoreDerivedValue('block1', '工程施工', 'currentUnadjusted')
      expect(raw(responses, itemId('block1', '工程施工', 'currentUnadjusted'))).toBe('250')
      await nextTick()
      expect(row('block1', '工程施工').cellOverrides).toBeUndefined()
    } finally { dispose() }
  })

  it('坏账区同样四态：覆盖 single 期末未审 ⇒ S2', async () => {
    const { row, responses, dispose } = mount()
    try {
      await nextTick()
      setRaw(responses, itemId('block2', 'single', 'currentUnadjusted'), 77)
      await nextTick()
      expect(row('block2', 'single').cellOverrides?.currentUnadjusted?.state).toBe('S2')
      expect(row('block2', 'single').currentUnadjusted).toBe(77)
      expect(row('block2', 'group').cellOverrides).toBeUndefined()
    } finally { dispose() }
  })

  it('打开不落派生格（spec page-4xx-and-open-without-write R2），上游变化照样驱动显示', async () => {
    const { row, responses, saves, dispose } = mount()
    try {
      await nextTick()
      expect(raw(responses, itemId('block1', '工程施工', 'currentUnadjusted'))).toBe('')
      expect(saves).toEqual([])
      setRaw(responses, 'D6-2-rows', gross(180))
      await nextTick()
      expect(row('block1', '工程施工').currentUnadjusted).toBe(180)
      expect(row('block1', '工程施工').cellOverrides).toBeUndefined()
    } finally { dispose() }
  })

  it('手工行：加行进行键清单、金额取手工格；删行连快照键一起清', async () => {
    const { api, block, responses, dispose } = mount()
    try {
      await nextTick()
      api.addDynamicRow('block1')
      await nextTick()
      const manual = block('block1').rows.find((r) => !r.detailDriven)!
      expect(manual).toBeTruthy()
      api.updateCell('block1', manual.rowKey, 'currentUnadjusted', 60)
      setRaw(responses, itemId('block1', manual.rowKey, 'currentUnadjusted-snap'), 60)
      await nextTick()
      expect(block('block1').subtotalRow.currentUnadjusted).toBe(460)
      api.removeDynamicRow('block1', manual.rowKey)
      await nextTick()
      expect(block('block1').rows.some((r) => r.rowKey === manual.rowKey)).toBe(false)
      expect(raw(responses, itemId('block1', manual.rowKey, 'currentUnadjusted'))).toBe('')
      expect(raw(responses, itemId('block1', manual.rowKey, 'currentUnadjusted-snap'))).toBe('')
    } finally { dispose() }
  })
})
