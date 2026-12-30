/**
 * H1-13 / H8-9 / I1-9 折旧（摊销）分配表：打开页面时自动拉的对方底稿数、H8 旧比例结构迁移
 * 只进内存，随本页第一次用户写一起保存；用户点「刷新对方底稿数」照常保存。
 *
 * spec: .kiro/specs/page-4xx-and-open-without-write/
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { nextTick, ref } from 'vue'
import { useH1DepreciationAlloc } from '../useH1DepreciationAlloc'
import { useH8DepreciationAlloc } from '../useH8DepreciationAlloc'
import { useI1AmortizationAlloc } from '../useI1AmortizationAlloc'

function mapOf(entries: Record<string, unknown>): Map<string, any> {
  const m = new Map<string, any>()
  for (const [k, v] of Object.entries(entries)) {
    m.set(k, { item_id: k, conclusion: null, remark: typeof v === 'string' ? v : JSON.stringify(v) })
  }
  return m
}

const PULLED: any = {
  productionCost: { amount: 100, message: 'ok', matchedLabel: '甲', status: 'ok' },
  sellingExpense: { amount: 200, message: 'ok', matchedLabel: '乙', status: 'ok' },
}

interface Host {
  key: string
  make: (m: ReturnType<typeof ref<Map<string, any>>>, saved: Array<[string, any]>) => any
  /** 一次普通的用户写 */
  userWrite: (api: any) => void
}

const HOSTS: Record<string, Host> = {
  H1: {
    key: 'H1-13-counterpart-amounts',
    make: (m, saved) => useH1DepreciationAlloc(ref('wp'), ref('p'), m as any, {
      onSave: (id, v) => { saved.push([id, v]) },
    }),
    userWrite: (api) => api.saveNote('说明'),
  },
  H8: {
    key: 'H8-9-counterpart-amounts',
    make: (m, saved) => useH8DepreciationAlloc({
      wpId: ref('wp'),
      projectId: ref('p'),
      allResponses: m as any,
      onSave: (id, v) => { saved.push([id, v]) },
    }),
    userWrite: (api) => api.savePriorAssessment('Y', '一致'),
  },
  I1: {
    key: 'I1-9-counterpart-amounts',
    make: (m, saved) => useI1AmortizationAlloc({
      allResponses: m as any,
      onSave: (id, v) => { saved.push([id, v]) },
    }),
    userWrite: (api) => api.savePriorAssessment('Y', '一致'),
  },
}

function setup(name: keyof typeof HOSTS, entries: Record<string, unknown> = {}) {
  const host = HOSTS[name]
  const saved: Array<[string, any]> = []
  const map = ref(mapOf(entries))
  const api = host.make(map as any, saved)
  const savesOf = (k: string) => saved.filter(([id]) => id === k)
  return { host, api, map, saved, savesOf }
}

describe.each(Object.keys(HOSTS) as Array<keyof typeof HOSTS>)('%s 对方底稿数', (name) => {
  it('打开时自动拉取（persist=false）：显示拉到的数，不保存', () => {
    const { api, saved } = setup(name)
    api.applyCounterpartPull(PULLED, { persist: false })
    expect(saved).toEqual([])
    expect(api.counterpartPulledAt.value).toBeTruthy()
  })

  it('第一次用户写时补存一次，且在用户写之前', () => {
    const { host, api, saved, savesOf } = setup(name)
    api.applyCounterpartPull(PULLED, { persist: false })
    host.userWrite(api)
    const snaps = savesOf(host.key)
    expect(snaps).toHaveLength(1)
    expect(snaps[0][1].productionCost).toBe(100)
    expect(saved[0][0]).toBe(host.key)
    const n = saved.length
    host.userWrite(api)
    expect(savesOf(host.key)).toHaveLength(1)
    expect(saved.length).toBeGreaterThan(n)
  })

  it('flushPending 补存一次，再调不重复', () => {
    const { host, api, savesOf } = setup(name)
    api.applyCounterpartPull(PULLED, { persist: false })
    api.flushPending()
    api.flushPending()
    expect(savesOf(host.key)).toHaveLength(1)
  })

  it('用户点「刷新对方底稿数」（默认 persist）照常立即保存', () => {
    const { host, api, savesOf } = setup(name)
    api.applyCounterpartPull(PULLED)
    expect(savesOf(host.key)).toHaveLength(1)
  })

  it('打开拉取后用户再点刷新：只存刷新那一次', () => {
    const { host, api, savesOf } = setup(name)
    api.applyCounterpartPull(PULLED, { persist: false })
    api.applyCounterpartPull(PULLED)
    expect(savesOf(host.key)).toHaveLength(1)
    api.flushPending()
    expect(savesOf(host.key)).toHaveLength(1)
  })

  it('重新载入（库里仍没有）：继续显示内存里的数，补存照常', async () => {
    const { host, api, map, savesOf } = setup(name)
    api.applyCounterpartPull(PULLED, { persist: false })
    const at = api.counterpartPulledAt.value
    map.value = mapOf({ 'other-key': 'x' })
    await nextTick()
    expect(api.counterpartPulledAt.value).toBe(at)
    api.flushPending()
    expect(savesOf(host.key)).toHaveLength(1)
  })

  it('重新载入（库里已有，别处存过）：以库为准，不再补存', async () => {
    const { host, api, map, savesOf } = setup(name)
    api.applyCounterpartPull(PULLED, { persist: false })
    map.value = mapOf({ [host.key]: { _pulledAt: '2026-01-01T00:00:00Z', productionCost: 7 } })
    await nextTick()
    expect(api.counterpartPulledAt.value).toBe('2026-01-01T00:00:00Z')
    api.flushPending()
    expect(savesOf(host.key)).toHaveLength(0)
  })
})

describe('H8-9 旧比例结构迁移', () => {
  const LEGACY = [{ expenseType: '管理费用', allocRatio: 1, allocAmount: 500 }]

  it('打开时迁移只进内存，不保存', () => {
    const { api, saved } = setup('H8', { 'H8-9-alloc-rows': LEGACY })
    expect(api.rows.value.length).toBeGreaterThan(0)
    expect(saved).toEqual([])
  })

  it('第一次用户写时把迁移后的新结构一起保存', () => {
    const { api, savesOf } = setup('H8', { 'H8-9-alloc-rows': LEGACY })
    api.savePriorAssessment('Y', '一致')
    const rows = savesOf('H8-9-alloc-rows')
    expect(rows).toHaveLength(1)
    expect(rows[0][1].every((r: any) => 'category' in r)).toBe(true)
  })

  it('用户改格：新结构只存一次（不被补存重复）', () => {
    const { api, savesOf } = setup('H8', { 'H8-9-alloc-rows': LEGACY })
    api.updateCell(api.rows.value[0].rowId, 'admin', 1)
    expect(savesOf('H8-9-alloc-rows')).toHaveLength(1)
  })

  it('重新载入成新结构：不再补存迁移', async () => {
    const { api, map, savesOf } = setup('H8', { 'H8-9-alloc-rows': LEGACY })
    map.value = mapOf({ 'H8-9-alloc-rows': [{ rowId: 'r1', category: '房屋及建筑物', depTotal: 1 }] })
    await nextTick()
    api.flushPending()
    expect(savesOf('H8-9-alloc-rows')).toHaveLength(0)
  })
})

describe('分配表组件：打开不写、组件自己发的保存先补存（结构守卫）', () => {
  const WP = resolve(__dirname, '../..')
  const TABS = [
    ['h1/depreciation/H1TabDepreciationAlloc.vue', 'handleRefreshCounterparts', ['saveAuditNote', 'saveAllocConclusion']],
    ['h8/depreciation/H8TabDepreciationAlloc.vue', 'handleRefreshCounterparts', ['saveAuditNote', 'saveAllocConclusion']],
    ['i1/amortization/I1TabAmortizationAlloc.vue', 'handleRefreshCounterpart', ['saveAuditNote', 'saveAuditConclusion']],
  ] as const

  function fnBody(src: string, fn: string): string {
    const start = src.indexOf(`function ${fn}(`)
    expect(start).toBeGreaterThan(-1)
    const end = src.indexOf('\n}', start)
    return src.slice(start, end)
  }

  it.each(TABS)('%s', (rel, refresh, saves) => {
    const src = readFileSync(resolve(WP, rel), 'utf-8')
    const mounted = src.slice(src.indexOf('onMounted(() => {'))
    expect(mounted.slice(0, mounted.indexOf('\n})'))).toContain(`${refresh}({ persist: false })`)
    expect(fnBody(src, refresh)).toContain('{ persist: opts?.persist !== false }')
    for (const fn of saves) {
      const b = fnBody(src, fn)
      expect(b.indexOf('flushPending()')).toBeGreaterThan(-1)
      expect(b.indexOf('flushPending()')).toBeLessThan(Math.max(b.indexOf("emit('save'"), b.indexOf('saveResponse(')))
    }
  })

  it('I1 主组件：摊销分支只在用户点分段时保存（不再 watch 分支值）', () => {
    const src = readFileSync(resolve(WP, 'GtI1IntangibleAssets.vue'), 'utf-8')
    expect(src).toContain('@change="onAmortBranchPicked"')
    expect(src).not.toMatch(/watch\(amortizationBranch/)
    expect(fnBody(src, 'onAmortBranchPicked')).toContain("handleChildSave('I1-amort-branch', b)")
  })
})
