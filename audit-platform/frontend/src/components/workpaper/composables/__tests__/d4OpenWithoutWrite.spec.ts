/**
 * 打开底稿不写库：D4-1 派生行（按 D4-2 产品聚合）打开时只同步进内存，不发保存
 * （spec page-4xx-and-open-without-write R2.1 / design §3.3）。
 *
 * 医疗器械巡检：只打开 D4 就写了 `D4-1-rows`（1745 B）。
 * 在线编辑投影读 `D4-1-rows` 里的派生行 ⇒ 切在线编辑前（桥调 flushPendingWrites → flushPendingSave）补落一次；
 * 用户第一次编辑时保存读 Map 当前值，派生行随之一起保存。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { useD4Adjudication } from '../useD4Adjudication'
import { flushPendingWrites } from '../../sync/pendingWrites'
import { saveStagedPrefill, stagedPrefillLabels } from '../../sync/stagedPrefill'
import type { ChecklistResponse } from '../useD4FormData'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))

const monthRow = (product: string, monthVal: number) => ({
  rowId: `r-${product}`, product, months: Array(12).fill(monthVal),
  auditAdjustment: 0, priorUnadjusted: 0, priorAdjustment: 0,
})

function setup(extra: Array<[string, string]> = []) {
  const map = new Map<string, ChecklistResponse>([
    ['D4-2-rows', { item_id: 'D4-2-rows', conclusion: null, remark: JSON.stringify([monthRow('产品A', 100)]) }],
  ])
  for (const [id, remark] of extra) map.set(id, { item_id: id, conclusion: null, remark })
  const allResponses = ref(map)
  const batches: string[][] = []
  const onSave = (e: Event) => {
    batches.push(((e as CustomEvent).detail?.items ?? []).map((it: any) => it.item_id))
  }
  window.addEventListener('d4:save-items', onSave)
  const scope = effectScope()
  const api = scope.run(() => useD4Adjudication({
    wpId: ref('wp1'), projectId: ref('p1'), allResponses, isReadonly: ref(false),
  }))!
  const derivedRow = () => api.sections.value[0].rows.find((r) => r.isFromCrossSheet)
  return {
    api, allResponses, batches, derivedRow,
    dispose: () => { scope.stop(); window.removeEventListener('d4:save-items', onSave) },
  }
}

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

describe('D4-1 打开不写库', () => {
  it('打开：派生行进 D4-1-rows（内存），等防抖窗口过去也不发保存', async () => {
    const { allResponses, batches, derivedRow, dispose } = setup()
    try {
      await nextTick()
      await vi.advanceTimersByTimeAsync(5000)
      expect(derivedRow()?.currentUnadjusted).toBe(1200)
      expect(allResponses.value.get('D4-1-rows')?.remark).toContain('xsheet-main-')
      expect(batches).toEqual([])
    } finally { dispose() }
  })

  it('已存的说明 / 结论载入、宿主重载（已存说明变了）都不触发保存', async () => {
    const { allResponses, batches, dispose } = setup([['D4-1-adj-note', '说明'], ['D4-1-adj-conclusion', '结论']])
    try {
      await nextTick()
      const next = new Map(allResponses.value)
      next.set('D4-1-adj-note', { item_id: 'D4-1-adj-note', conclusion: null, remark: '别人改过的说明' })
      allResponses.value = next
      await nextTick()
      await vi.advanceTimersByTimeAsync(5000)
      expect(batches).toEqual([])
    } finally { dispose() }
  })

  it('切在线编辑前（flushPendingWrites）：派生行只在内存里也落一次，之后不再重复', async () => {
    const { batches, dispose } = setup()
    try {
      await nextTick()
      await flushPendingWrites()
      expect(batches).toHaveLength(1)
      expect(batches[0]).toContain('D4-1-rows')
      await flushPendingWrites()
      expect(batches).toHaveLength(1)
    } finally { dispose() }
  })

  it('标题栏提示：打开后登记「D4 审定表」有带入未保存；点保存落一次后消失（R4.4）', async () => {
    const { batches, dispose } = setup()
    try {
      await nextTick()
      expect(stagedPrefillLabels('wp1')).toEqual(['D4 审定表'])
      expect(stagedPrefillLabels('wp-other')).toEqual([])
      await saveStagedPrefill('wp1')
      expect(batches).toHaveLength(1)
      expect(batches[0]).toContain('D4-1-rows')
      expect(stagedPrefillLabels('wp1')).toEqual([])
    } finally { dispose() }
    expect(stagedPrefillLabels('wp1'), '页签卸载后登记应注销').toEqual([])
  })

  it('用户第一次编辑：保存里带着派生行', async () => {
    const { api, allResponses, batches, dispose } = setup()
    try {
      await nextTick()
      api.auditNote.value = '新说明'
      await nextTick()
      await vi.advanceTimersByTimeAsync(3000)
      expect(batches).toHaveLength(1)
      expect(batches[0]).toEqual(expect.arrayContaining(['D4-1-rows', 'D4-1-adj-note']))
      expect(allResponses.value.get('D4-1-rows')?.remark).toContain('xsheet-main-')
    } finally { dispose() }
  })
})
