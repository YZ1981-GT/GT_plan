/**
 * K1-2 / F1-2 打开时四表库自动归集：结果只进内存时回调 `onStaged`（宿主据此登记「带入未保存」），
 * 后端照旧落库（旧版本不认 persist=false）时不回调（spec page-4xx-and-open-without-write R4.4）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

const h = vi.hoisted(() => ({ httpPost: vi.fn(), apiPost: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { post: h.httpPost, get: vi.fn() } }))
vi.mock('@/services/apiProxy', () => ({ api: { post: h.apiPost, get: vi.fn(), put: vi.fn() } }))

import { autoSeedK1DetailFromAux, K1_DETAIL_ITEM_ID } from '../useK1DetailAutoSeed'
import { autoSeedF1DetailFromAux, F1_DETAIL_ITEM_ID } from '../useF1DetailAutoSeed'

const ROWS = [{ counterparty: '甲公司', endBalance: 100 }]

beforeEach(() => {
  h.httpPost.mockReset()
  h.apiPost.mockReset()
})

describe('K1-2 自动归集 onStaged', () => {
  it('只进内存：回调一次，Map 里有归集行', async () => {
    h.httpPost.mockResolvedValue({ data: { imported_count: 1, rows: ROWS, merged_rows: ROWS, persisted: false } })
    const map = new Map<string, any>()
    const onStaged = vi.fn()
    const r = await autoSeedK1DetailFromAux({ wpId: 'wp', allResponses: map, reload: vi.fn(), onStaged })
    expect(r.imported).toBe(1)
    expect(onStaged).toHaveBeenCalledTimes(1)
    expect(map.get(K1_DETAIL_ITEM_ID)?.remark).toContain('甲公司')
  })

  it('后端已落库（走 reload）或非空表：不回调', async () => {
    h.httpPost.mockResolvedValue({ data: { imported_count: 1, rows: ROWS } })
    const onStaged = vi.fn()
    const reload = vi.fn(async () => {})
    await autoSeedK1DetailFromAux({ wpId: 'wp', allResponses: new Map(), reload, onStaged })
    expect(reload).toHaveBeenCalledTimes(1)
    const full = new Map([[K1_DETAIL_ITEM_ID, { remark: JSON.stringify(ROWS) }]])
    await autoSeedK1DetailFromAux({ wpId: 'wp', allResponses: full, reload, onStaged })
    expect(onStaged).not.toHaveBeenCalled()
  })
})

describe('F1-2 自动归集 onStaged', () => {
  function deps(onStaged = vi.fn(), remark: string | undefined = '[]') {
    const allResponses = ref(new Map<string, any>(remark === undefined ? [] : [[F1_DETAIL_ITEM_ID, { item_id: F1_DETAIL_ITEM_ID, remark, conclusion: null }]]))
    return {
      opts: { wpId: ref('wp'), projectId: ref('p'), isReadonly: ref(false), allResponses, reloadAll: vi.fn(async () => {}), onStaged },
      onStaged, allResponses,
    }
  }

  it('只进内存：回调一次', async () => {
    h.apiPost.mockResolvedValue({ data: { rows: ROWS, merged_rows: ROWS, persisted: false } })
    const { opts, onStaged, allResponses } = deps()
    expect(await autoSeedF1DetailFromAux(opts)).toBe(true)
    expect(onStaged).toHaveBeenCalledTimes(1)
    expect(allResponses.value.get(F1_DETAIL_ITEM_ID)?.remark).toContain('甲公司')
  })

  it('后端已落库（走 reload）：不回调', async () => {
    h.apiPost.mockResolvedValue({ data: { rows: ROWS } })
    const { opts, onStaged } = deps()
    expect(await autoSeedF1DetailFromAux(opts)).toBe(true)
    expect(opts.reloadAll).toHaveBeenCalledTimes(1)
    expect(onStaged).not.toHaveBeenCalled()
  })
})
