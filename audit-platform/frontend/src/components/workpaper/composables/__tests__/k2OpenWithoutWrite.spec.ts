/**
 * K2-1 打开底稿不写库：四表预填 / 历史行迁移 / 孤儿空键清理只进本地 Map，
 * 随本页签第一次用户写一起保存。
 *
 * spec: .kiro/specs/page-4xx-and-open-without-write/
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { nextTick, ref } from 'vue'
import { serializeRows } from '../shared/dynamicAdjudicationRows'
import { useK2Adjudication } from '../useK2Adjudication'

function mapOf(entries: Record<string, string>) {
  const m = new Map<string, any>()
  for (const [k, v] of Object.entries(entries)) {
    m.set(k, { item_id: k, conclusion: null, remark: v })
  }
  return m
}

const PREFILL = [
  { name: '待摊费用', code: '1901.01', opening_balance: 100, closing_balance: 250 },
  { name: '待抵扣进项税', code: '1901.02', opening_balance: 0, closing_balance: 80 },
]

function setup(entries: Record<string, string> = {}, prefill?: any[]) {
  const saved: Array<[string, string]> = []
  const removed: string[] = []
  const map = ref(mapOf(entries))
  const pf = ref<any[] | undefined>(prefill)
  const api = useK2Adjudication(map as any, {
    prefill: pf as any,
    onSave: (id, v) => { saved.push([id, String(v)]) },
    onRemove: (ids) => { removed.push(...ids) },
  })
  const savedKeys = () => saved.map(([k]) => k)
  const lastSaved = (k: string) => [...saved].reverse().find(([id]) => id === k)?.[1]
  return { api, map, pf, saved, savedKeys, lastSaved, removed }
}

describe('K2-1 打开不写库', () => {
  it('四表预填：打开时建行、带值，但一条都不保存', () => {
    const { api, map, saved } = setup({}, PREFILL)
    expect(api.rows.value.map((r) => r.label)).toEqual(['待摊费用', '待抵扣进项税'])
    expect(api.rows.value[0].unadjusted).toBe(250)
    expect(map.value.has('K2-1-rows')).toBe(true)
    expect(saved).toEqual([])
  })

  it('第一次用户改格：行清单 + 预填值 + 改的那格一起保存', () => {
    const { api, savedKeys, lastSaved } = setup({}, PREFILL)
    const [r1, r2] = api.rows.value.map((r) => r.rowKey)
    api.updateField(r2, 'aje', 5)
    const keys = savedKeys()
    expect(keys).toContain('K2-1-rows')
    expect(keys).toContain(`K2-1-${r1}-begin`)
    expect(keys).toContain(`K2-1-${r1}-unadj`)
    expect(keys).toContain(`K2-1-${r2}-unadj`)
    expect(keys).toContain(`K2-1-${r2}-aje`)
    expect(lastSaved(`K2-1-${r1}-unadj`)).toBe('250')
    expect(lastSaved('K2-1-rows')).toContain('待抵扣进项税')
  })

  it('补存只发生一次：第二次改格只存那一格', () => {
    const { api, saved } = setup({}, PREFILL)
    const r1 = api.rows.value[0].rowKey
    api.updateField(r1, 'aje', 1)
    const n = saved.length
    api.updateField(r1, 'rje', 2)
    expect(saved.slice(n)).toEqual([[`K2-1-${r1}-rje`, '2']])
  })

  it('用户改的格以用户值为准，且只存一次（不被补存的预填值盖回）', () => {
    const { api, saved, lastSaved } = setup({}, PREFILL)
    const r1 = api.rows.value[0].rowKey
    api.updateField(r1, 'unadj', 999)
    expect(lastSaved(`K2-1-${r1}-unadj`)).toBe('999')
    expect(saved.filter(([k]) => k === `K2-1-${r1}-unadj`)).toHaveLength(1)
  })

  it('预填稍后到达（watch）同样只进内存', async () => {
    const { api, pf, saved } = setup({})
    pf.value = PREFILL
    await nextTick()
    expect(api.rows.value).toHaveLength(2)
    expect(saved).toEqual([])
  })

  it('「刷新取数」按钮路径（不带 stage）照常保存', () => {
    const { api, savedKeys } = setup({}, PREFILL)
    api.seedFromPrefill({ overwrite: false })
    expect(savedKeys()).toContain('K2-1-rows')
    expect(savedKeys().some((k) => k.endsWith('-unadj'))).toBe(true)
  })

  it('历史固定行迁移：打开不保存，备注 / 结论保存前的 flushSeed 才保存清单', () => {
    const { api, saved, lastSaved } = setup({ 'K2-1-deposit-unadj': '50000' })
    expect(api.rows.value.map((r) => r.rowKey)).toEqual(['deposit'])
    expect(saved).toEqual([])
    api.flushSeed()
    expect(lastSaved('K2-1-rows')).toBeTruthy()
  })

  it('孤儿空键清理只改本地 Map，不调 onRemove', () => {
    const { map, removed, saved } = setup({
      'K2-1-rows': serializeRows([{ rowId: 'r-a', label: '甲', source: 'manual' }] as any),
      'K2-1-r-a-unadj': '10',
      'K2-1-r-zz-unadj': '',
    })
    expect(map.value.has('K2-1-r-zz-unadj')).toBe(false)
    expect(removed).toEqual([])
    expect(saved).toEqual([])
  })

  it('重新载入（换了 Map）：旧 Map 的暂存作废，按新 Map 重放，补存取新 Map 的值', async () => {
    const { api, map, savedKeys, lastSaved } = setup({}, PREFILL)
    const rowsJson = serializeRows(api.rowDefs.value)
    const [r1] = api.rows.value.map((r) => r.rowKey)
    // 库里已有行清单和 r1 的未审数 300（别处保存过），预填只该补 r1 期初和 r2
    map.value = mapOf({ 'K2-1-rows': rowsJson, [`K2-1-${r1}-unadj`]: '300' })
    await nextTick()
    expect(api.rows.value[0].unadjusted).toBe(300)
    api.updateField(r1, 'aje', 1)
    expect(lastSaved(`K2-1-${r1}-unadj`)).toBeUndefined()
    expect(savedKeys()).toContain(`K2-1-${r1}-begin`)
    expect(savedKeys()).not.toContain('K2-1-rows')
  })

  it('删行：被删行暂存的预填值不补存', () => {
    const { api, savedKeys } = setup({}, PREFILL)
    const [r1, r2] = api.rows.value.map((r) => r.rowKey)
    expect(api.removeRow(r1).ok).toBe(true)
    expect(savedKeys().some((k) => k.startsWith(`K2-1-${r1}-`))).toBe(false)
    expect(savedKeys()).toContain(`K2-1-${r2}-unadj`)
  })

  it('新增行 / 改名都会补存', () => {
    const a = setup({}, PREFILL)
    a.api.addRow('委托贷款')
    expect(a.savedKeys().some((k) => k.endsWith('-unadj'))).toBe(true)
    const b = setup({}, PREFILL)
    b.api.renameRow(b.api.rows.value[0].rowKey, '待摊费用（改）')
    expect(b.savedKeys().some((k) => k.endsWith('-unadj'))).toBe(true)
  })

  it('从 K2-2 带入会补存', () => {
    const { api, savedKeys } = setup(
      { 'K2-2-rows': JSON.stringify([{ rowId: 'd1', name: '委托贷款', endBalance: 500 }]) },
      PREFILL,
    )
    api.pullFromDetail()
    expect(savedKeys().filter((k) => k.endsWith('-begin')).length).toBeGreaterThan(0)
  })
})

describe('K2TabAdjudication：组件自己发的保存先补存', () => {
  const src = readFileSync(
    resolve(__dirname, '../../k2/core/K2TabAdjudication.vue'),
    'utf-8',
  )

  function body(fn: string): string {
    const start = src.indexOf(`function ${fn}(`)
    expect(start).toBeGreaterThan(-1)
    return src.slice(start, src.indexOf('\n}\n', start))
  }

  it.each(['saveNote', 'saveConclusion'])('%s 在 emit 前调 flushSeed', (fn) => {
    const b = body(fn)
    const f = b.indexOf('flushSeed()')
    expect(f).toBeGreaterThan(-1)
    expect(f).toBeLessThan(b.indexOf("emit('save'"))
  })

  it('publishToTb 在发布请求前调 flushSeed', () => {
    const b = body('publishToTb')
    const f = b.indexOf('flushSeed()')
    expect(f).toBeGreaterThan(-1)
    expect(f).toBeLessThan(b.indexOf('api.post('))
  })
})
