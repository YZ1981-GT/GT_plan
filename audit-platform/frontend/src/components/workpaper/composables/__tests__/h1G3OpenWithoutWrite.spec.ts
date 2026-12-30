/**
 * 打开底稿不写库：H1-1 分类预填、H1-2 四表种子、G1-2 / G3-2 空表占位行只放内存
 * （spec page-4xx-and-open-without-write R2.1 / R2.2）。
 *
 * 医疗器械巡检：打开 H1 写了 H1-1 三块行清单 + H1-2-rows，打开 G3 写了只有一行空占位的 G3-2-detail-rows。
 */
import { describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))

const amounts = (n: number) => ({ begin: n, debit: 0, credit: 0, end: n, unadjusted: n })

describe('H1-1 分类预填', () => {
  async function setup(allResponses = ref(new Map<string, any>())) {
    const { useH1Adjudication } = await import('../useH1Adjudication')
    const { H1_FA_CATEGORIES } = await import('../h1CategoryClassify')
    const onSave = vi.fn()
    const cat = String(H1_FA_CATEGORIES[0])
    const categoryPrefill = ref({
      categories: [{ category: cat, cost: amounts(1000), dep: amounts(200), impair: amounts(0) }],
      totals: { cost1601: 1000, dep1602: 200, impair1603: 0 },
    })
    const scope = effectScope()
    const adj: any = scope.run(() => useH1Adjudication(ref('wp1'), ref('p1'), allResponses as any, {
      categoryPrefill: categoryPrefill as any,
      onSave,
      isReadonly: ref(false),
    }))
    await nextTick()
    const costRow = () => adj.costRows.value.find((r: any) => r.category === cat && !r.isSubtotal)
    return { adj, onSave, allResponses, costRow, stop: () => scope.stop() }
  }

  it('打开：预填进内存、不保存；第一次编辑三块行清单一起保存（含预填）', async () => {
    const { adj, onSave, costRow, stop } = await setup()
    expect(onSave).not.toHaveBeenCalled()
    expect(costRow().unadjusted).toBe(1000)

    adj.updateCell('cost', costRow().rowId, 'aje', 5)
    const saved = Object.fromEntries(onSave.mock.calls.map((c: any[]) => [c[0], c[1]]))
    expect(Object.keys(saved)).toEqual(expect.arrayContaining(['H1-1-cost-rows', 'H1-1-dep-rows', 'H1-1-impair-rows']))
    expect(saved['H1-1-cost-rows'].find((r: any) => r.category === costRow().category).unadjusted).toBe(1000)
    stop()
  })

  it('重新载入冲掉内存预填后再预填一次（仍不保存）', async () => {
    const { onSave, allResponses, costRow, stop } = await setup()
    allResponses.value = new Map([['H1-1-audit-note', { item_id: 'H1-1-audit-note', remark: 'x', conclusion: null }]])
    await nextTick()
    expect(costRow().unadjusted).toBe(1000)
    expect(onSave).not.toHaveBeenCalled()
    stop()
  })

  it('手动「从 TB 预填」照旧保存', async () => {
    const { adj, onSave, stop } = await setup()
    adj.applyCategoryPrefill(true)
    expect(onSave.mock.calls.map((c: any[]) => c[0])).toContain('H1-1-cost-rows')
    stop()
  })
})

describe('H1-2 四表种子 seedH1DetailRows', () => {
  it('persist=false 只写本地 Map；force（重新取数）与缺省照旧保存；已有明细不覆盖', async () => {
    const { seedH1DetailRows, H1_DETAIL_ROWS_ITEM } = await import('../h1FourTablePrefill')
    const seeds = [{ assetName: '设备甲' }]
    const responses = new Map<string, any>()
    const persistResponse = vi.fn()

    expect(seedH1DetailRows({ responses, seeds, force: false, persist: false, persistResponse })).toBe(1)
    expect(persistResponse).not.toHaveBeenCalled()
    expect(JSON.parse(responses.get(H1_DETAIL_ROWS_ITEM).remark)).toEqual(seeds)

    // 已有（内存）明细 ⇒ 不再种
    expect(seedH1DetailRows({ responses, seeds, force: false, persist: true, persistResponse })).toBe(0)
    expect(persistResponse).not.toHaveBeenCalled()

    expect(seedH1DetailRows({ responses: new Map(), seeds, force: false, persist: true, persistResponse })).toBe(1)
    expect(persistResponse).toHaveBeenCalledWith(H1_DETAIL_ROWS_ITEM, seeds)

    persistResponse.mockClear()
    seedH1DetailRows({ responses, seeds, force: true, persist: true, persistResponse })
    expect(persistResponse).toHaveBeenCalledTimes(1)
  })
})

describe.each([
  ['G1-2', async (): Promise<any> => (await import('../useG1Detail')).useG1Detail, async (): Promise<string> => (await import('../g1StorageContract')).G1_ITEM_IDS.G1_2_ROWS],
  ['G3-2', async (): Promise<any> => (await import('../useG3Detail')).useG3Detail, async (): Promise<string> => (await import('../g3Constants')).G3_DETAIL_ROWS_KEY],
])('%s 空表占位行', (_label, load, key) => {
  it('空表打开不保存占位行；编辑后保存；存量无 id 行仍补存身份', async () => {
    const useDetail = await load()
    const dataKey = await key()
    const debouncedSave = vi.fn()
    const scope = effectScope()
    const d: any = scope.run(() => useDetail({ allResponses: ref(new Map()), debouncedSave, isReadonly: ref(false) }))
    await nextTick()
    expect(debouncedSave).not.toHaveBeenCalled()
    expect(d.rows.value).toHaveLength(1)

    d.updateRow(d.rows.value[0].id, { remark: '改' })
    expect(debouncedSave.mock.calls.map((c: any[]) => c[0])).toContain(dataKey)
    scope.stop()

    const legacySave = vi.fn()
    const scope2 = effectScope()
    scope2.run(() => useDetail({
      allResponses: ref(new Map([[dataKey, { item_id: dataKey, conclusion: JSON.stringify([{ seq: 1 }]), remark: null }]])),
      debouncedSave: legacySave,
      isReadonly: ref(false),
    }))
    expect(legacySave.mock.calls.map((c: any[]) => c[0])).toContain(dataKey)
    scope2.stop()
  })
})
