/**
 * D3 / D4 页面取数归一后的保存与核对守卫（spec d3-d4-formula-hub-linkage R6 / C5）
 *
 * - 公式管理在后台改了底稿（明细跟随四表、已审批调整带入）后，页面拿旧版本保存会被 CAS 拒（409 / 428）：
 *   被拒条目进 `conflictItems` 供「载入最新数据」提示；`reloadItems` 只重载点名条目、别的格保持当前值。
 * - D3-2 核对行只核对期末审定（合计 − 试算表 2203 期末审定），期初 / 期末未审等列不再减同一个期末数。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref, type Ref } from 'vue'

const { getMock, putMock } = vi.hoisted(() => ({ getMock: vi.fn(), putMock: vi.fn() }))

vi.mock('@/services/apiProxy', () => ({ api: { get: getMock, put: putMock, post: vi.fn() } }))
vi.mock('element-plus', () => ({ ElMessage: { warning: vi.fn(), error: vi.fn(), success: vi.fn() } }))
vi.mock('@/composables/useAgingConfig', async () => {
  const { ref: vref } = await import('vue')
  return {
    useAgingConfig: () => ({
      segments: vref([{ key: 'within1', label: '1年以内', dayFrom: 0, dayTo: 365 }]),
      bands: vref([]),
    }),
  }
})

import { useD3FormData, type ChecklistResponse } from '../useD3FormData'
import { useD4FormData } from '../useD4FormData'
import { useD3Detail } from '../useD3Detail'

const conflict = () => Object.assign(new Error('conflict'), { response: { status: 409 } })
const server = (items: Array<Record<string, unknown>>) => items.map((i) => ({ conclusion: null, version: 'v1', ...i }))

beforeEach(() => {
  getMock.mockReset()
  putMock.mockReset()
})

describe('D3 / D4 保存被 CAS 拒 ⇒ conflictItems，reloadItems 只重载点名条目', () => {
  it('D3', async () => {
    getMock.mockResolvedValue(server([
      { item_id: 'D3-det-rows', remark: '[]' },
      { item_id: 'D3-adj-note', remark: '旧说明' },
    ]))
    const scope = effectScope()
    const fd = scope.run(() => useD3FormData({ wpId: ref('wp-3'), projectId: ref('p-1') }))!
    await fd.loadAll()
    putMock.mockRejectedValueOnce(conflict())
    await fd.saveImmediate('D3-det-rows', { remark: '[{"rowId":"x"}]' })
    expect(fd.conflictItems.value).toEqual(['D3-det-rows'])

    fd.allResponses.value.set('D3-adj-note', { item_id: 'D3-adj-note', conclusion: null, remark: '本地未存' })
    getMock.mockResolvedValue(server([
      { item_id: 'D3-det-rows', remark: '[{"rowId":"后台"}]', version: 'v2' },
      { item_id: 'D3-adj-note', remark: '服务器' },
    ]))
    const reloaded = await fd.reloadItems(['D3-det-rows'])
    expect(reloaded).toEqual(['D3-det-rows'])
    expect(fd.allResponses.value.get('D3-det-rows')?.remark).toBe('[{"rowId":"后台"}]')
    expect(fd.allResponses.value.get('D3-adj-note')?.remark).toBe('本地未存')
    scope.stop()
  })

  it('D4：被拒后队列冻结，reloadItems 后解冻、带新版本重存', async () => {
    getMock.mockResolvedValue(server([{ item_id: 'D4-2-rows', remark: '[]' }]))
    const scope = effectScope()
    const fd = scope.run(() => useD4FormData({ wpId: ref('wp-4'), projectId: ref('p-1') }))!
    await fd.loadAll()
    putMock.mockRejectedValueOnce(conflict())
    await fd.saveImmediate('D4-2-rows', { remark: '[1]' }).catch(() => undefined)
    expect(fd.conflictItems.value).toEqual(['D4-2-rows'])

    getMock.mockResolvedValue(server([{ item_id: 'D4-2-rows', remark: '[2]', version: 'v2' }]))
    expect(await fd.reloadItems(['D4-2-rows'])).toEqual(['D4-2-rows'])
    expect(fd.allResponses.value.get('D4-2-rows')?.remark).toBe('[2]')
    putMock.mockResolvedValueOnce([])
    await fd.saveImmediate('D4-2-rows', { remark: '[3]' })
    const body = putMock.mock.calls.at(-1)?.[1] as { items: Array<Record<string, unknown>> }
    expect(body.items).toEqual([expect.objectContaining({ item_id: 'D4-2-rows', remark: '[3]', if_match: 'v2' })])
    scope.stop()
  })
})

describe('D3-2 核对行只核对期末审定', () => {
  it('期末审定 = 合计 − 试算表；其余金额列为 0', async () => {
    const allResponses = ref(new Map<string, ChecklistResponse>()) as Ref<Map<string, ChecklistResponse>>
    const row = { rowId: 'r1', customerName: '甲', priorUnadjusted: 50, debit: 30, credit: 100, endAje: 5, endRje: 0 }
    allResponses.value.set('D3-det-rows', { item_id: 'D3-det-rows', conclusion: null, remark: JSON.stringify([row]) })
    allResponses.value.set('D3-adj-trial-balance-amount', { item_id: 'D3-adj-trial-balance-amount', conclusion: null, remark: '120' })
    const scope = effectScope()
    const detail = scope.run(() => useD3Detail({
      allResponses, wpId: ref('wp-3'), projectId: ref('p-1'),
      saveImmediate: vi.fn(), debouncedSave: vi.fn(), isReadonly: ref(false), relatedParties: ref([]),
    } as any))!
    await nextTick()
    // 期末余额 O = H + N − M = 50 + 100 − 30 = 120；审定 T = Q + R + S = 120 + 5 = 125
    expect(detail.subtotalRow.value.endAudited).toBe(125)
    const v = detail.verificationRow.value
    expect(v.endAudited).toBe(5)
    expect([v.priorUnadjusted, v.priorAudited, v.endBalance, v.endUnadjusted]).toEqual([0, 0, 0, 0])
    scope.stop()
  })
})
