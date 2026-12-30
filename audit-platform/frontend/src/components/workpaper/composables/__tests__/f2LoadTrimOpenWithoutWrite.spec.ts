/**
 * F2 系明细表：加载时裁掉历史预留空行 / 升级旧格式只改本地 Map，不在打开时保存，
 * 随第一次用户编辑一起保存。
 *
 * spec: .kiro/specs/page-4xx-and-open-without-write/
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { ref, type Ref } from 'vue'

vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), put: vi.fn(), post: vi.fn() } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('element-plus', () => ({
  ElMessage: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
  ElMessageBox: { confirm: vi.fn(), prompt: vi.fn() },
}))

import { useF2CapacityEnergy } from '../useF2CapacityEnergy'
import { useF2ContractCost } from '../useF2ContractCost'
import { useF2ContractCostCheck } from '../useF2ContractCostCheck'
import { useF2CostAllocation } from '../useF2CostAllocation'
import { useF2Impairment } from '../useF2Impairment'
import { useF2ImpairmentReversal } from '../useF2ImpairmentReversal'
import { useF2ImpairmentTest } from '../useF2ImpairmentTest'
import { useF2LossContract } from '../useF2LossContract'
import { useF2ObsoleteInventory } from '../useF2ObsoleteInventory'
import { useF2PurchasePrice } from '../useF2PurchasePrice'
import { useF2RelatedPurchase } from '../useF2RelatedPurchase'
import { useF2UnitPrice } from '../useF2UnitPrice'
import { emptyContractCostProject } from '../useF2ContractCostFormulas'
import { emptyReversalItem } from '../useF2ImpairmentReversalFormulas'
import { emptyImpairmentProduct } from '../useF2ImpairmentTestFormulas'
import { emptyObsoleteItem } from '../useF2ObsoleteInventoryFormulas'
import { emptyRelatedPurchaseItem } from '../useF2RelatedPurchaseFormulas'

type Make = (allResponses: Ref<Map<string, any>>) => unknown

const HOSTS: Array<[string, string, Make]> = [
  ['useF2CapacityEnergy', 'F2-63-rows', (m) => useF2CapacityEnergy({ allResponses: m, isReadonly: ref(false) })],
  ['useF2ContractCost', 'F2-55-rows', (m) => useF2ContractCost({ allResponses: m, isReadonly: ref(false) })],
  ['useF2ContractCostCheck', 'F2-56-rows',
    (m) => useF2ContractCostCheck({ allResponses: m, isReadonly: ref(false), projectId: 'p' } as any)],
  ['useF2CostAllocation', 'F2-44-rows', (m) => useF2CostAllocation({ allResponses: m, isReadonly: ref(false) })],
  ['useF2Impairment', 'F2-57-rows', (m) => useF2Impairment({ allResponses: m, isReadonly: ref(false) })],
  ['useF2ImpairmentReversal', 'F2-49-rows', (m) => useF2ImpairmentReversal({ allResponses: m, isReadonly: ref(false) })],
  ['useF2ImpairmentTest', 'F2-47-rows', (m) => useF2ImpairmentTest({ allResponses: m, isReadonly: ref(false) })],
  ['useF2LossContract', 'F2-58-rows', (m) => useF2LossContract({ allResponses: m, isReadonly: ref(false) })],
  ['useF2ObsoleteInventory', 'F2-48-rows', (m) => useF2ObsoleteInventory({ allResponses: m, isReadonly: ref(false) })],
  ['useF2PurchasePrice', 'F2-61-rows', (m) => useF2PurchasePrice({ allResponses: m, isReadonly: ref(false) })],
  ['useF2RelatedPurchase', 'F2-52-rows', (m) => useF2RelatedPurchase({ allResponses: m, isReadonly: ref(false) })],
  ['useF2UnitPrice', 'F2-62-rows', (m) => useF2UnitPrice({ allResponses: m, isReadonly: ref(false) })],
]

/** 历史数据形态：旧数组格式 / 带预留空行的对象格式 */
const BLANKS = [{}, {}, {}, {}]
const four = <T>(make: () => T): T[] => [make(), make(), make(), make()]
const CANDIDATES: unknown[] = [
  BLANKS,
  {
    products: BLANKS, projects: BLANKS, samples: BLANKS, materials: BLANKS,
    capacityRows: BLANKS, storageRows: BLANKS, energyRows: BLANKS, productEnergyRows: BLANKS,
    supplierGroups: BLANKS, materialGroups: BLANKS, specGroups: BLANKS,
  },
  { products: four(emptyContractCostProject) },
  { products: four(emptyReversalItem) },
  { products: four(emptyImpairmentProduct) },
  { products: four(emptyObsoleteItem) },
  { products: four(emptyRelatedPurchaseItem) },
]

function seeded(key: string, payload: unknown): Ref<Map<string, any>> {
  const raw = JSON.stringify(payload)
  return ref(new Map([[key, { item_id: key, conclusion: null, remark: raw }]])) as Ref<Map<string, any>>
}

let dispatched: string[] = []
const realDispatch = window.dispatchEvent.bind(window)

beforeEach(() => {
  vi.useFakeTimers()
  dispatched = []
  vi.spyOn(window, 'dispatchEvent').mockImplementation((e: Event) => {
    dispatched.push(e.type)
    return realDispatch(e)
  })
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('F2 明细表加载裁剪不写库', () => {
  it.each(HOSTS)('%s：打开时裁剪 / 升级只进本地 Map，不发保存', (_name, key, make) => {
    let hit = false
    for (const payload of CANDIDATES) {
      const m = seeded(key, payload)
      const before = m.value.get(key).remark
      dispatched = []
      make(m)
      vi.advanceTimersByTime(5000)
      if (m.value.get(key).remark === before) continue
      hit = true
      expect(dispatched.filter((t) => t.endsWith(':save-items'))).toEqual([])
    }
    // 候选里至少一种历史形态走到了裁剪分支（否则本用例测不到东西）
    expect(hit).toBe(true)
  })

  it('裁剪后的内容随第一次用户编辑保存', () => {
    const m = seeded('F2-55-rows', { products: four(emptyContractCostProject) })
    const api = useF2ContractCost({ allResponses: m, isReadonly: ref(false) }) as any
    vi.advanceTimersByTime(5000)
    expect(dispatched).not.toContain('f2-spe:save-items')
    const id = api.sheet.value.products[0].id
    const events: CustomEvent[] = []
    const onSave = (e: Event) => events.push(e as CustomEvent)
    window.addEventListener('f2-spe:save-items', onSave)
    try {
      api.updateProduct(id, { projectName: '甲' })
      vi.advanceTimersByTime(3000)
      expect(events).toHaveLength(1)
      const saved = events[0].detail.items.find((i: any) => i.item_id === 'F2-55-rows')
      expect(JSON.parse(saved.remark).products.length).toBeLessThan(BLANKS.length)
    } finally {
      window.removeEventListener('f2-spe:save-items', onSave)
    }
  })
})

describe('F2 明细表 load 的裁剪分支里没有保存调用（结构守卫）', () => {
  const DIR = resolve(__dirname, '..')
  it.each(HOSTS.map(([n]) => n))('%s', (name) => {
    const src = readFileSync(resolve(DIR, `${name}.ts`), 'utf-8')
    const m = /if \(!readonly\.value && [^\n]*beforeCount >[^\n]*\{/.exec(src)
    expect(m).not.toBeNull()
    let i = m!.index + m![0].length
    let depth = 1
    while (depth && i < src.length) {
      if (src[i] === '{') depth++
      else if (src[i] === '}') depth--
      i++
    }
    const block = src.slice(m!.index, i)
    expect(block).not.toMatch(/flushSave|debounceSave|setTimeout|persist\(/)
  })
})
