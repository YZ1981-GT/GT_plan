/**
 * 打开底稿不写库：K3-1 按明细子科目预填性质行只放内存，审定合计变化不保存；
 * 本页签第一次用户写时补存预填格与当时的合计（spec page-4xx-and-open-without-write R2.1 / R2.2）。
 *
 * 医疗器械巡检：只打开 K3 就写了 57 条（nature-count、每行 label/begin/unadj、audited-total）。
 */
import { describe, expect, it, vi } from 'vitest'
import { nextTick, reactive, ref } from 'vue'
import { shallowMount } from '@vue/test-utils'

const debouncedSave = vi.hoisted(() => vi.fn())
const bringIn = vi.hoisted(() => ({ opts: null as any }))

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/components/workpaper/composables/useK3FormData', () => ({
  useK3FormData: () => ({ writebackTB: vi.fn(), debouncedSave }),
}))
vi.mock('@/composables/useAgingConfig', () => ({ useAgingConfig: () => ({ segments: ref([]) }) }))
vi.mock('@/composables/useAuditContext', () => ({ useAuditContext: () => ({ year: ref(2025) }) }))
vi.mock('@/components/workpaper/composables/useAdjudicationBringIn', () => ({
  useAdjudicationBringIn: (opts: any) => {
    bringIn.opts = opts
    return {
      adjPull: { matches: ref([]), loading: ref(false), error: ref(null) },
      visible: ref(false), rowOptions: ref([]), open: vi.fn(), apply: vi.fn(),
    }
  },
}))

import K3TabAdjudication from '../K3TabAdjudication.vue'

const PREFILL = [
  { name: '押金', opening_balance: 10, closing_balance: 30 },
  { name: '往来款', opening_balance: 0, closing_balance: 70 },
]

async function mountTab(prefill: typeof PREFILL | null = PREFILL) {
  debouncedSave.mockClear()
  // 宿主传的是响应式 Map（ref 包着），预填写进去要能驱动合计重算
  const allResponses = reactive(new Map<string, any>())
  const wrapper = shallowMount(K3TabAdjudication, {
    props: {
      wpId: 'wp1',
      projectId: 'p1',
      allResponses,
      tbData: { unadjusted2241: 0, audited2241: 0 },
      prefill: prefill ?? undefined,
      isReadonly: false,
    },
    global: {
      provide: { openReviewDialog: () => {} },
      // 表格列带作用域插槽，原样渲染会以空参数执行插槽；只测保存行为，表格整块替成空元素
      stubs: { 'el-table': { template: '<div />' }, 'el-table-column': { template: '<div />' } },
    },
  })
  await nextTick()
  await nextTick()
  const savedIds = () => (wrapper.emitted('save') ?? []).map((e: any[]) => e[0])
  const totalSaves = () => debouncedSave.mock.calls.filter((c: any[]) => c[0] === 'K3-1-audited-total')
  return { wrapper, allResponses, savedIds, totalSaves }
}

describe('K3TabAdjudication 打开不写库', () => {
  it('打开：性质行按预填显示，不发保存、不存审定合计', async () => {
    const { allResponses, savedIds, totalSaves } = await mountTab()
    expect(allResponses.get('K3-1-nature-r1-unadj')?.remark).toBe('70')
    expect(savedIds()).toEqual([])
    expect(totalSaves()).toEqual([])
    expect(debouncedSave).not.toHaveBeenCalled()
  })

  it('预填在挂载之后才到：合计在内存里变化，仍不保存', async () => {
    const { wrapper, allResponses, savedIds, totalSaves } = await mountTab(null)
    await wrapper.setProps({ prefill: PREFILL })
    await nextTick()
    await nextTick()
    expect(allResponses.get('K3-1-nature-r1-unadj')?.remark).toBe('70')
    expect(allResponses.get('K3-1-audited-total')?.remark).toBe('100')
    expect(savedIds()).toEqual([])
    expect(totalSaves()).toEqual([])
  })

  it('第一次用户写（审计结论）：补存全部预填格与当时的合计', async () => {
    const { wrapper, savedIds, totalSaves } = await mountTab()
    ;(wrapper.vm as any).saveConclusion()
    expect(savedIds()).toEqual(expect.arrayContaining([
      'K3-1-nature-count',
      'K3-1-nature-r0-label', 'K3-1-nature-r0-begin', 'K3-1-nature-r0-unadj',
      'K3-1-nature-r1-label', 'K3-1-nature-r1-begin', 'K3-1-nature-r1-unadj',
    ]))
    expect(totalSaves()).toEqual([['K3-1-audited-total', { remark: '100' }]])
  })

  it('编辑格（带入调整）：先补存预填，再存编辑值；之后合计变化照常保存', async () => {
    const { savedIds, totalSaves } = await mountTab()
    bringIn.opts.updateCell('r0', 'aje', 5)
    const ids = savedIds()
    expect(ids.indexOf('K3-1-nature-r0-unadj')).toBeGreaterThanOrEqual(0)
    expect(ids.indexOf('K3-1-nature-r0-aje')).toBeGreaterThan(ids.indexOf('K3-1-nature-r0-unadj'))
    await nextTick()
    expect(totalSaves().at(-1)).toEqual(['K3-1-audited-total', { remark: '105' }])
  })
})
