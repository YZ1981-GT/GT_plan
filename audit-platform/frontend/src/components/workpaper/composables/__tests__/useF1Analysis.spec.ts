/**
 * useF1Analysis 纯函数单测 — F1-4 实质性分析
 */
import { describe, it, expect } from 'vitest'
import {
  recalcSupplierRow,
  withPeriodMetrics,
  aggregateDetailByAnalysisNature,
  computeTop5,
  createEmptySupplierRow,
  NATURE_TO_ANALYSIS,
} from '../useF1Analysis'

describe('useF1Analysis pure helpers', () => {
  it('recalcSupplierRow: 期末=期初+借−贷，账面价值=期末−坏账', () => {
    const row = recalcSupplierRow({
      ...createEmptySupplierRow(),
      priorBalance: 100,
      debit: 50,
      credit: 30,
      badDebt: 10,
    })
    expect(row.endBalance).toBe(120)
    expect(row.bookValue).toBe(110)
  })

  it('withPeriodMetrics: 变动额与变动率', () => {
    const m = withPeriodMetrics({ current: 130, prior: 100 })
    expect(m.changeAmount).toBe(30)
    expect(m.changeRate).toBeCloseTo(0.3, 6)
  })

  it('withPeriodMetrics: 上期为 0 返回 N/A', () => {
    expect(withPeriodMetrics({ current: 10, prior: 0 }).changeRate).toBe('N/A')
  })

  it('aggregateDetailByAnalysisNature maps F1-2 nature to analysis buckets', () => {
    const rows = [
      { nature: '货款', endAudited: 100, priorAudited: 80, debit: 40 },
      { nature: '工程款', endAudited: 50, priorAudited: 20, debit: 10 },
      { nature: '服务费', endAudited: 30, priorAudited: 10, debit: 5 },
      { nature: '其他', endAudited: 20, priorAudited: 5, debit: 2 },
    ]
    const bal = aggregateDetailByAnalysisNature(rows, 'balance')
    expect(bal.inventory.current).toBe(100)
    expect(bal.construction.current).toBe(50)
    expect(bal.expense.current).toBe(30)
    expect(bal.other.current).toBe(20)
    expect(bal.inventory.prior).toBe(80)

    const deb = aggregateDetailByAnalysisNature(rows, 'debit')
    expect(deb.inventory.current).toBe(40)
    expect(deb.construction.current).toBe(10)
  })

  it('NATURE_TO_ANALYSIS covers F1 payment natures', () => {
    expect(NATURE_TO_ANALYSIS['货款']).toBe('inventory')
    expect(NATURE_TO_ANALYSIS['设备款']).toBe('construction')
  })

  it('computeTop5 sorts by endAudited and warns when concentration > 50%', () => {
    const rows = [
      { customerName: 'A', endAudited: 600, priorAudited: 500 },
      { customerName: 'B', endAudited: 200, priorAudited: 100 },
      { customerName: 'C', endAudited: 100, priorAudited: 100 },
      { customerName: 'D', endAudited: 50, priorAudited: 50 },
      { customerName: 'E', endAudited: 30, priorAudited: 30 },
      { customerName: 'F', endAudited: 20, priorAudited: 20 },
    ]
    const { top5, concentrationWarning, majorCandidates } = computeTop5(rows, 5)
    expect(top5).toHaveLength(5)
    expect(top5[0].customerName).toBe('A')
    expect(concentrationWarning).toMatch(/集中度/)
    expect(majorCandidates[0].supplierName).toBe('A')
    expect(majorCandidates[0].endBalance).toBe(600)
  })

  it('computeTop5 returns empty for empty input', () => {
    const r = computeTop5([])
    expect(r.top5).toEqual([])
    expect(r.concentrationWarning).toBeNull()
  })

  it('buildCrossCycleHints warns when purchase missing / turnover high / payable compare', async () => {
    const { buildCrossCycleHints } = await import('../useF1Analysis')
    expect(
      buildCrossCycleHints({
        prepaidEndCurrent: 100,
        prepaidEndPrior: 80,
        inventoryRelatedDebit: 50,
        inventoryPurchaseCurrent: 0,
        inventoryBalanceCurrent: 0,
        payableBalanceCurrent: 0,
      }).some(h => h.includes('存货采购金额')),
    ).toBe(true)

    const turnoverHints = buildCrossCycleHints({
      prepaidEndCurrent: 500,
      prepaidEndPrior: 500,
      inventoryRelatedDebit: 10,
      inventoryPurchaseCurrent: 200,
      inventoryBalanceCurrent: 100,
      payableBalanceCurrent: 50,
    })
    expect(turnoverHints.some(h => h.includes('周转'))).toBe(true)
    expect(turnoverHints.some(h => h.includes('应付'))).toBe(true)
  })
})

describe('useF1Analysis.fillCrossCycleFromTb（从试算表带入锚点余额）', () => {
  async function setup(isReadonlyVal = false) {
    const { ref } = await import('vue')
    const { useF1Analysis } = await import('../useF1Analysis')
    const allResponses = ref(new Map())
    const api = useF1Analysis({
      allResponses: allResponses as any,
      wpId: ref('wp1') as any,
      projectId: ref('p1') as any,
      saveImmediate: async () => {},
      debouncedSave: () => {},
      crossSheet: {} as any,
      isReadonly: ref(isReadonlyVal) as any,
    })
    return api
  }

  it('锚点为空时填入存货/应付余额', async () => {
    const api = await setup()
    const r = api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 })
    expect(r.inventoryFilled).toBe(true)
    expect(r.payableFilled).toBe(true)
    expect(api.payableBalance.value.current).toBe(500)
    const inv = api.balanceRows.value.find((x: any) => x.rowKey === 'inventoryBalance')
    expect(inv?.current).toBe(1000)
  })

  it('已有数值时不覆盖', async () => {
    const api = await setup()
    api.updateInventoryBalance('current', 888)
    const r = api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 0 })
    expect(r.inventoryFilled).toBe(false)
    const inv = api.balanceRows.value.find((x: any) => x.rowKey === 'inventoryBalance')
    expect(inv?.current).toBe(888)
  })

  it('只读模式不填入', async () => {
    const api = await setup(true)
    const r = api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 })
    expect(r.inventoryFilled).toBe(false)
    expect(r.payableFilled).toBe(false)
  })
})

// spec page-4xx-and-open-without-write：打开时从试算表带入锚点只进内存
describe('useF1Analysis 打开时带入锚点不写库', () => {
  async function setupWithSave() {
    const { ref, nextTick } = await import('vue')
    const { useF1Analysis } = await import('../useF1Analysis')
    const allResponses = ref(new Map<string, any>())
    const saves: Array<[string, any]> = []
    const api = useF1Analysis({
      allResponses: allResponses as any,
      wpId: ref('wp1') as any,
      projectId: ref('p1') as any,
      saveImmediate: async () => {},
      debouncedSave: (id: string, data: any) => { saves.push([id, data]) },
      crossSheet: {} as any,
      isReadonly: ref(false) as any,
    })
    return { api, saves, allResponses, nextTick }
  }

  it('persist=false：填入显示，不保存', async () => {
    const { api, saves } = await setupWithSave()
    const r = api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 }, { persist: false })
    expect(r.inventoryFilled).toBe(true)
    expect(api.payableBalance.value.current).toBe(500)
    expect(saves).toEqual([])
  })

  it('第一次用户编辑时带入值随整包保存', async () => {
    const { api, saves } = await setupWithSave()
    api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 }, { persist: false })
    api.updateInventoryPurchase('current', 7)
    expect(saves).toHaveLength(1)
    const pack = JSON.parse(saves[0][1].remark)
    expect(pack.inventoryBalance.current).toBe(1000)
    expect(pack.payableBalance.current).toBe(500)
  })

  it('重新载入（库里仍无锚点）后带入值仍在', async () => {
    const { api, allResponses, nextTick, saves } = await setupWithSave()
    api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 }, { persist: false })
    allResponses.value = new Map([['F1-ana-pack', { item_id: 'F1-ana-pack', conclusion: null, remark: JSON.stringify({ conclusion: '旧结论' }) }]])
    await nextTick()
    expect(api.payableBalance.value.current).toBe(500)
    expect(saves).toEqual([])
  })

  it('用户点「从试算表带入」（默认）照常保存', async () => {
    const { api, saves } = await setupWithSave()
    api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 0 })
    expect(saves).toHaveLength(1)
  })

  it('保存过之后重新载入不再套打开时的带入（以库为准）', async () => {
    const { api, allResponses, nextTick } = await setupWithSave()
    api.fillCrossCycleFromTb({ inventoryBalance: 1000, payableBalance: 500 }, { persist: false })
    api.updatePayableBalance('current', 0)
    allResponses.value = new Map([['F1-ana-pack', { item_id: 'F1-ana-pack', conclusion: null, remark: JSON.stringify({ conclusion: '' }) }]])
    await nextTick()
    expect(api.payableBalance.value.current).toBe(0)
  })

  it('F1TabAnalysis 挂载时传 persist: false', async () => {
    const { readFileSync } = await import('node:fs')
    const { resolve } = await import('node:path')
    const src = readFileSync(resolve(__dirname, '../../f1/F1TabAnalysis.vue'), 'utf-8')
    const mounted = src.slice(src.indexOf('onMounted(() => {'))
    expect(mounted.slice(0, mounted.indexOf('\n})'))).toContain('{ persist: false }')
  })
})
