/**
 * 打开底稿不写库：K1-1 默认组合名称 / 四表预填、K1 附注首次取数只放内存，第一次用户写时补存
 * （spec page-4xx-and-open-without-write R2.1 / R2.2）。
 *
 * 医疗器械巡检：只打开 K1 就写了 receivable-count、8 个组合名称、K1-8 测算合计、K1-note-listed-rows。
 */
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))

async function setup() {
  const { useK1Adjudication } = await import('../useK1Adjudication')
  const onSave = vi.fn()
  const allResponses = ref(new Map<string, any>())
  const adj = useK1Adjudication({ wpId: ref('wp1'), projectId: ref('p1'), allResponses, onSave })
  const ids = () => onSave.mock.calls.map((c: any[]) => c[0])
  return { adj, onSave, allResponses, ids }
}

const PREFILL = { receivable_total: { opening: 10, closing: 30, debit: 25, credit: 5 } }

describe('K1-1 打开时补默认组合名称、套四表预填', () => {
  it('prefillOnOpen：只写内存、不保存', async () => {
    const { adj, onSave, allResponses } = await setup()
    adj.prefillOnOpen(PREFILL)
    expect(onSave).not.toHaveBeenCalled()
    expect(allResponses.value.get('K1-1-receivable-count')?.remark).toBeTruthy()
    expect(allResponses.value.get('K1-1-receivable-r0-label')?.remark).toBeTruthy()
    expect(allResponses.value.get('K1-1-receivable-r1-unadj')?.remark).toBe('30')
  })

  it('第一次用户写：先补存全部预填格（取当前值），再存编辑格；之后不重复补存', async () => {
    const { adj, onSave, ids } = await setup()
    adj.prefillOnOpen(PREFILL)
    adj.writeRowField('receivable', 'r1', 'aje', 5)
    const saved = ids()
    expect(saved).toEqual(expect.arrayContaining([
      'K1-1-receivable-count', 'K1-1-receivable-r0-label', 'K1-1-baddebt-r0-label',
      'K1-1-receivable-r1-begin', 'K1-1-receivable-r1-unadj', 'K1-1-audited-receivable',
    ]))
    expect(saved.at(-1)).toBe('K1-1-receivable-r1-aje')
    expect(onSave.mock.calls.find((c: any[]) => c[0] === 'K1-1-receivable-r1-unadj')?.[1]).toEqual({ remark: '30' })

    onSave.mockClear()
    adj.writeRowField('receivable', 'r1', 'aje', 6)
    expect(ids()).toEqual(['K1-1-receivable-r1-aje'])
  })

  it('宿主直接存的写（审计说明等）先调 flushStaged 也补存', async () => {
    const { adj, ids } = await setup()
    adj.prefillOnOpen(null)
    adj.flushStaged()
    expect(ids()).toEqual(expect.arrayContaining(['K1-1-receivable-count', 'K1-1-receivable-r0-label']))
  })

  it('点「从四表库带入」照旧直接保存', async () => {
    const { adj, ids } = await setup()
    adj.applyAdjudicationPrefill(PREFILL)
    expect(ids()).toEqual(expect.arrayContaining(['K1-1-receivable-r1-unadj', 'K1-1-audited-receivable']))
  })
})

describe('K1-8 坏账测算页签', () => {
  it('打开：测算合计只放内存；保存测算时一起保存', async () => {
    const { shallowMount } = await import('@vue/test-utils')
    const { default: K1TabBadDebtCalc } = await import('../../k1/impairment/K1TabBadDebtCalc.vue')
    const allResponses = new Map<string, any>()
    const wrapper = shallowMount(K1TabBadDebtCalc, {
      props: { wpId: 'wp1', projectId: 'p1', allResponses, isReadonly: false },
      global: { stubs: { 'el-table': { template: '<div />' }, 'el-table-column': { template: '<div />' } } },
    })
    await Promise.resolve()
    expect(wrapper.emitted('save')).toBeUndefined()
    expect(allResponses.has('K1-8-calc-provision-total')).toBe(true)

    ;(wrapper.vm as any).persist()
    expect((wrapper.emitted('save') ?? []).map((e: any[]) => e[0])).toContain('K1-8-calc-provision-total')
    wrapper.unmount()
  })
})

describe('K1 附注首次取数', () => {
  it.each([
    ['上市', '../useK1DisclosureListed', 'useK1DisclosureListed'],
    ['国企', '../useK1DisclosureSoe', 'useK1DisclosureSoe'],
  ])('%s：initialFillFromSources 只改内存，refreshFromSources 照旧保存', async (_l, path, fn) => {
    const mod: any = await import(/* @vite-ignore */ path)
    const onSave = vi.fn()
    const disc = mod[fn]({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: ref(new Map()),
      isReadonly: ref(false),
      onSave,
    })
    expect(disc.initialFillFromSources()).toBe(true)
    expect(onSave).not.toHaveBeenCalled()
    disc.refreshFromSources(true)
    expect(onSave).toHaveBeenCalled()
  })
})
