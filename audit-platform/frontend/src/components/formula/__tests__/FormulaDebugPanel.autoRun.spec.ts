/**
 * FormulaDebugPanel 自动试算（spec formula-ux-improvement-batch R1 / D1）。
 * 覆盖：autoRun=false 不自动发、防抖 800ms 内多次改只发一次、过期响应丢弃（请求序号）、卸载清 timer。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

const { post } = vi.hoisted(() => ({ post: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post } }))

import FormulaDebugPanel from '@/components/formula/FormulaDebugPanel.vue'

const state = (w: any) => w.vm.$.setupState

function deferred() {
  let resolve!: (v: any) => void
  let reject!: (e: any) => void
  const promise = new Promise<any>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

describe('FormulaDebugPanel autoRun 自动试算', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.useFakeTimers()
  })
  afterEach(() => vi.useRealTimers())

  it('同项目试算差异，清空公式时不保留旧结果', async () => {
    post.mockResolvedValueOnce({ ok: true, value: '112.25' }).mockResolvedValueOnce({ ok: true, value: '100' })
    const w = shallowMount(FormulaDebugPanel, {
      props: { formula: 'B', originalFormula: 'A', projectId: 'p1', year: 2025, autoRun: true },
      global: { plugins: [ElementPlus] },
    })
    vi.advanceTimersByTime(800)
    await flushPromises()
    expect(w.text()).toContain('原公式试算 100')
    expect(w.text()).toContain('差额 +12.25')
    await w.setProps({ formula: '' })
    expect(state(w).result).toBeNull()
    expect(w.text()).not.toContain('12.25')
    w.unmount()
  })

  it('autoRun 默认 false：改 formula prop 不发请求', async () => {
    post.mockResolvedValue({ ok: true, state: 'ok', value: 1, trace: [] })
    const w = shallowMount(FormulaDebugPanel, {
      props: { formula: 'A', projectId: 'p1', year: 2025 },
      global: { plugins: [ElementPlus] },
    })
    await w.setProps({ formula: 'B' })
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    w.unmount()
  })

  it('autoRun=true：800ms 内连续改 formula 只发一次请求，且是最后一次表达式', async () => {
    post.mockResolvedValue({ ok: true, state: 'ok', value: 1, trace: [] })
    const w = shallowMount(FormulaDebugPanel, {
      props: { formula: 'A', projectId: 'p1', year: 2025, autoRun: true },
      global: { plugins: [ElementPlus] },
    })
    await w.setProps({ formula: 'A1' })
    vi.advanceTimersByTime(300)
    await w.setProps({ formula: 'A2' })
    vi.advanceTimersByTime(300)
    await w.setProps({ formula: 'A3' })
    vi.advanceTimersByTime(800)
    await flushPromises()
    expect(post).toHaveBeenCalledTimes(1)
    expect(post).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ formula: 'A3' }), expect.anything())
    w.unmount()
  })

  it('过期响应丢弃：第一次 pending 时触发第二次，第一次返回后不覆盖结果', async () => {
    const first = deferred()
    const second = deferred()
    post.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    const w = shallowMount(FormulaDebugPanel, {
      props: { formula: 'A', projectId: 'p1', year: 2025, autoRun: true },
      global: { plugins: [ElementPlus] },
    })
    // immediate 挂载即调度，推过防抖窗口才发首请求
    vi.advanceTimersByTime(800)
    await flushPromises()
    expect(post).toHaveBeenCalledTimes(1)
    // 第二次变化 → 防抖到期后发第二个请求
    await w.setProps({ formula: 'B' })
    vi.advanceTimersByTime(800)
    await flushPromises()
    expect(post).toHaveBeenCalledTimes(2)
    // 第二次先返回，再让第一次（过期）返回
    second.resolve({ ok: true, state: 'ok', value: 'second', trace: [] })
    await flushPromises()
    expect(state(w).result.value).toBe('second')
    first.resolve({ ok: true, state: 'ok', value: 'first', trace: [] })
    await flushPromises()
    // 过期响应被丢弃，结果仍是第二次的
    expect(state(w).result.value).toBe('second')
    w.unmount()
  })

  it('autoRun 下年度缺失：不调度请求，面板显示缺失提示', async () => {
    const w = shallowMount(FormulaDebugPanel, {
      props: { formula: 'A', projectId: 'p1', year: null, autoRun: true },
      global: { plugins: [ElementPlus] },
    })
    await w.setProps({ formula: 'B' })
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
    expect(w.find('[data-testid="formula-debug-year-missing"]').exists()).toBe(true)
    w.unmount()
  })

  it('卸载清 timer 不报错，卸载后防抖到期不再发请求', async () => {
    post.mockResolvedValue({ ok: true, state: 'ok', value: 1, trace: [] })
    const w = shallowMount(FormulaDebugPanel, {
      props: { formula: 'A', projectId: 'p1', year: 2025, autoRun: true },
      global: { plugins: [ElementPlus] },
    })
    await w.setProps({ formula: 'B' })
    expect(() => w.unmount()).not.toThrow()
    vi.advanceTimersByTime(5000)
    await flushPromises()
    expect(post).not.toHaveBeenCalled()
  })
})