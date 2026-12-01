/**
 * FormulaPropagationStatus —— 公式变更联动状态（spec formula-management-repair-closure R1.4）
 *
 * 守护：失败显示条数与死信、可展开看原因；读取失败如实显示「联动状态未知」；处理中按 3 秒轮询、完成后停；
 * 切项目时上一个项目晚到的响应不覆盖；宿主调用 refresh 重新开始轮询。
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent } from 'vue'
import ElementPlus from 'element-plus'

const { api } = vi.hoisted(() => ({
  api: { propagation: vi.fn(), retryPropagation: vi.fn(), requeueDeadLetters: vi.fn() },
}))
vi.mock('@/services/formulaSettingsApi', () => ({ formulaSettingsApi: api }))

import FormulaPropagationStatus from '../FormulaPropagationStatus.vue'

const PopoverStub = defineComponent({
  name: 'ElPopover',
  props: { disabled: { type: Boolean, default: false } },
  template: '<div><slot name="reference" /><div v-if="!disabled" class="pop"><slot /></div></div>',
})

function status(over: Record<string, unknown> = {}) {
  return {
    project_id: 'p1', window: 200, state: 'idle', counts: { pending: 0, failed: 0, published: 3 },
    retrying: 0, gave_up: 0, dead_letter: 0, max_attempts: 20, last_published_at: '2026-11-03T08:02:05',
    recent_failures: [], ...over,
  }
}

const FAILURES = [
  { outbox_id: 'o1', domain: 'cross_check', domain_label: '表间审核', source: 'global_publish', slot_count: 2,
    attempt_count: 20, gave_up: true, last_error: '表间审核重跑失败', created_at: '2026-11-03T08:05:00' },
  { outbox_id: 'o2', domain: 'report', domain_label: '报表', source: 'project_edit', slot_count: 1,
    attempt_count: 2, gave_up: false, last_error: '报表重算失败（过期标记已保留，将自动重试）：注入', created_at: null },
]

function mountIt(projectId = 'p1', canEdit = false) {
  return mount(FormulaPropagationStatus, {
    props: { projectId, canEdit },
    global: { plugins: [ElementPlus], stubs: { ElPopover: PopoverStub } },
  })
}

function tagText(w: ReturnType<typeof mountIt>) {
  return w.find('[data-testid="fm-propagation-status"]').text()
}

beforeEach(() => {
  api.propagation.mockReset()
  api.retryPropagation.mockReset()
  api.requeueDeadLetters.mockReset()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('联动状态标签', () => {
  it('有失败：显示失败条数与需人工处理的死信，展开列出类别 / 次数 / 原因', async () => {
    api.propagation.mockResolvedValue(status({
      state: 'failed', counts: { pending: 0, failed: 2, published: 3 }, retrying: 1, gave_up: 1, dead_letter: 1,
      recent_failures: FAILURES,
    }))
    const w = mountIt()
    await flushPromises()
    expect(tagText(w)).toBe('联动失败 2，1 条需人工处理')
    const detail = w.find('[data-testid="fm-propagation-detail"]')
    expect(detail.exists()).toBe(true)
    expect(detail.text()).toContain('表间审核')
    expect(detail.text()).toContain('20 次·已停止')
    expect(detail.text()).toContain('将自动重试')
    expect(detail.text()).toContain('自动重试中 1、已停止 1')
    // retrying=1 ⇒ 现在会继续轮询（R5），卸载以免真实 3 秒定时器串到后面的用例
    w.unmount()
  })

  it('读取失败：显示「联动状态未知」，不当作正常', async () => {
    api.propagation.mockRejectedValue({ response: { status: 500, data: { detail: '数据库不可用' } } })
    const w = mountIt()
    await flushPromises()
    expect(tagText(w)).toBe('联动状态未知')
    expect(w.find('[data-testid="fm-propagation-detail"]').exists()).toBe(false)
  })

  it('全部完成：显示「联动已完成」，没有可展开的明细', async () => {
    api.propagation.mockResolvedValue(status())
    const w = mountIt()
    await flushPromises()
    expect(tagText(w)).toBe('联动已完成')
    expect(w.find('[data-testid="fm-propagation-detail"]').exists()).toBe(false)
  })
})

describe('轮询与竞态', () => {
  it('处理中每 3 秒重取，完成后停止', async () => {
    vi.useFakeTimers()
    api.propagation
      .mockResolvedValueOnce(status({ state: 'running', counts: { pending: 2, failed: 0, published: 1 } }))
      .mockResolvedValueOnce(status({ state: 'running', counts: { pending: 1, failed: 0, published: 2 } }))
      .mockResolvedValue(status())
    const w = mountIt()
    await flushPromises()
    expect(tagText(w)).toBe('联动处理中 2')
    await vi.advanceTimersByTimeAsync(3000)
    expect(tagText(w)).toBe('联动处理中 1')
    await vi.advanceTimersByTimeAsync(3000)
    expect(tagText(w)).toBe('联动已完成')
    await vi.advanceTimersByTimeAsync(9000)
    expect(api.propagation).toHaveBeenCalledTimes(3)
  })

  it('切项目：上一个项目晚到的响应不覆盖', async () => {
    let releaseOld!: (v: unknown) => void
    api.propagation
      .mockImplementationOnce(() => new Promise((r) => { releaseOld = r }))
      .mockResolvedValueOnce(status({ project_id: 'p2' }))
    const w = mountIt('p1')
    await w.setProps({ projectId: 'p2' })
    await flushPromises()
    releaseOld(status({ state: 'failed', counts: { pending: 0, failed: 9, published: 0 }, recent_failures: FAILURES }))
    await flushPromises()
    expect(tagText(w)).toBe('联动已完成')
    expect(api.propagation.mock.calls.map((c) => c[0])).toEqual(['p1', 'p2'])
  })

  it('宿主保存后调用 refresh：重新取状态', async () => {
    api.propagation.mockResolvedValueOnce(status()).mockResolvedValueOnce(status({
      state: 'running', counts: { pending: 1, failed: 0, published: 3 },
    }))
    const w = mountIt()
    await flushPromises()
    await (w.vm as any).refresh()
    expect(tagText(w)).toBe('联动处理中 1')
    w.unmount() // 处理中会排下一轮轮询：卸载时必须清掉，不能串到别的用例
    expect(api.propagation).toHaveBeenCalledTimes(2)
  })
})

/**
 * spec formula-explainability-and-operability-closure R5
 * —— 后台仍在自动重试时不能停轮询；只读不给重投入口；人工重试 / 死信重投如实回报。
 */
describe('R5 后台自动重试期间的轮询', () => {
  it('state=failed 但 retrying>0：继续轮询（后台重试成功后界面会自己变绿）', async () => {
    vi.useFakeTimers()
    api.propagation
      .mockResolvedValueOnce(status({
        state: 'failed', counts: { pending: 0, failed: 1, published: 2 }, retrying: 1,
        recent_failures: [FAILURES[1]],
      }))
      .mockResolvedValue(status())
    const w = mountIt()
    await flushPromises()
    expect(tagText(w)).toBe('联动失败 1')
    await vi.advanceTimersByTimeAsync(3000)
    expect(api.propagation).toHaveBeenCalledTimes(2)
    expect(tagText(w)).toBe('联动已完成')
    w.unmount()
  })

  it('state=failed 且 retrying=0（全部已停止自动重试）：不再轮询', async () => {
    vi.useFakeTimers()
    api.propagation.mockResolvedValue(status({
      state: 'failed', counts: { pending: 0, failed: 1, published: 2 }, retrying: 0, gave_up: 1,
      recent_failures: [FAILURES[0]],
    }))
    const w = mountIt()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(12000)
    expect(api.propagation).toHaveBeenCalledTimes(1)
    w.unmount()
  })
})

describe('R5 人工重试与死信重投', () => {
  const failedStatus = (over: Record<string, unknown> = {}) => status({
    state: 'failed', counts: { pending: 0, failed: 2, published: 3 }, retrying: 0, gave_up: 2,
    dead_letter: 1, recent_failures: FAILURES, ...over,
  })

  it('宿主没传 canEdit：按只读处理（Boolean prop 不传会被转成 false，缺省值就是真实行为）', async () => {
    api.propagation.mockResolvedValue(failedStatus())
    const w = mount(FormulaPropagationStatus, {
      props: { projectId: 'p1' }, // 刻意不传 canEdit
      global: { plugins: [ElementPlus], stubs: { ElPopover: PopoverStub } },
    })
    await flushPromises()
    expect(w.find('[data-testid="fm-propagation-retry"]').exists()).toBe(false)
    expect(w.find('[data-testid="fm-propagation-readonly"]').exists()).toBe(true)
    w.unmount()
  })

  it('只读：不给重投入口，明确说明要找谁', async () => {
    api.propagation.mockResolvedValue(failedStatus())
    const w = mountIt('p1', false)
    await flushPromises()
    expect(w.find('[data-testid="fm-propagation-retry"]').exists()).toBe(false)
    expect(w.find('[data-testid="fm-propagation-requeue"]').exists()).toBe(false)
    expect(w.find('[data-testid="fm-propagation-readonly"]').text()).toContain('只读权限不能重投')
    w.unmount()
  })

  it('可编辑：两个按钮都在；没有对应条目时各自禁用', async () => {
    api.propagation.mockResolvedValue(failedStatus({ dead_letter: 0 }))
    const w = mountIt('p1', true)
    await flushPromises()
    const retry = w.find('[data-testid="fm-propagation-retry"]')
    expect(retry.text()).toContain('重试失败项（2）')
    expect(retry.attributes('disabled')).toBeUndefined()
    // 死信为 0 ⇒ 重投按钮在但禁用（不是藏起来，否则用户不知道有这个能力）
    expect(w.find('[data-testid="fm-propagation-requeue"]').attributes('disabled')).toBeDefined()
    expect(w.find('[data-testid="fm-propagation-readonly"]').exists()).toBe(false)
    w.unmount()
  })

  it('点「重试失败项」：调重试接口、如实回报成功与仍失败条数、并重新取状态', async () => {
    api.propagation.mockResolvedValueOnce(failedStatus()).mockResolvedValue(status())
    api.retryPropagation.mockResolvedValue({
      project_id: 'p1', requested: 2, succeeded: 1, failed: 1,
      items: [{ outbox_id: 'o1', ok: true }, { outbox_id: 'o2', ok: false, last_error: '下游仍然失败' }],
    })
    const w = mountIt('p1', true)
    await flushPromises()
    await w.find('[data-testid="fm-propagation-retry"]').trigger('click')
    await flushPromises()
    expect(api.retryPropagation).toHaveBeenCalledWith('p1')
    expect(w.find('[data-testid="fm-propagation-action-note"]').text())
      .toBe('已重投 2 条：成功 1 条，仍失败 1 条（见上方原因）。')
    expect(api.propagation).toHaveBeenCalledTimes(2)
    w.unmount()
  })

  it('重试接口报错：显示原因，不显示成功文案', async () => {
    api.propagation.mockResolvedValue(failedStatus())
    api.retryPropagation.mockRejectedValue({ response: { status: 500, data: { detail: '下游服务不可用' } } })
    const w = mountIt('p1', true)
    await flushPromises()
    await w.find('[data-testid="fm-propagation-retry"]').trigger('click')
    await flushPromises()
    const note = w.find('[data-testid="fm-propagation-action-note"]').text()
    expect(note).toContain('下游服务不可用')
    expect(note).not.toContain('已重投')
    w.unmount()
  })

  it('重试时窗口里已无失败条目：如实说可能已被后台重试成功，不报成功条数', async () => {
    api.propagation.mockResolvedValue(failedStatus())
    api.retryPropagation.mockResolvedValue(
      { project_id: 'p1', requested: 0, succeeded: 0, failed: 0, items: [] })
    const w = mountIt('p1', true)
    await flushPromises()
    await w.find('[data-testid="fm-propagation-retry"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="fm-propagation-action-note"]').text())
      .toBe('没有可重投的失败条目（可能已被后台重试成功）。')
    w.unmount()
  })

  it('点「重新入队死信」：调重投接口并回报条数', async () => {
    api.propagation.mockResolvedValue(failedStatus())
    api.requeueDeadLetters.mockResolvedValue({
      project_id: 'p1', requeued: 1,
      items: [{ dlq_id: 'd1', outbox_id: 'o9', year: 2025, failure_reason: '重放耗尽' }],
    })
    const w = mountIt('p1', true)
    await flushPromises()
    await w.find('[data-testid="fm-propagation-requeue"]').trigger('click')
    await flushPromises()
    expect(api.requeueDeadLetters).toHaveBeenCalledWith('p1')
    expect(w.find('[data-testid="fm-propagation-action-note"]').text())
      .toBe('已把 1 条死信重新入队，稍后自动投递。')
    w.unmount()
  })

  it('窗口内没有失败但有死信：弹层仍可展开（否则死信入口点不到）', async () => {
    api.propagation.mockResolvedValue(status({ dead_letter: 2, recent_failures: [] }))
    const w = mountIt('p1', true)
    await flushPromises()
    expect(w.find('[data-testid="fm-propagation-detail"]').exists()).toBe(true)
    expect(w.find('[data-testid="fm-propagation-requeue"]').attributes('disabled')).toBeUndefined()
    w.unmount()
  })

  it('重试进行中：重试自身不可重入，死信重投也被挡住（不并发重投）', async () => {
    api.propagation.mockResolvedValue(failedStatus())
    let release!: (v: unknown) => void
    api.retryPropagation.mockImplementation(() => new Promise((r) => { release = r }))
    const w = mountIt('p1', true)
    await flushPromises()
    await w.find('[data-testid="fm-propagation-retry"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="fm-propagation-requeue"]').attributes('disabled')).toBeDefined()
    await w.find('[data-testid="fm-propagation-retry"]').trigger('click')
    expect(api.retryPropagation).toHaveBeenCalledTimes(1)
    release({ project_id: 'p1', requested: 1, succeeded: 1, failed: 0, items: [] })
    await flushPromises()
    w.unmount()
  })

  /**
   * 🔴 反方向同样要测：自我重入是 `:loading` 挡住的（Element Plus 的 loading 按钮不可点），
   * `:disabled` 里的 `!!acting` 真正负责的是**跨动作互斥**。只测「重试中点重试」时，
   * 把重试按钮的 `:disabled="!!acting || …"` 改成 `"failedCount === 0"` 照样全绿。
   */
  it('死信重投进行中：重试按钮也被挡住（跨动作互斥）', async () => {
    api.propagation.mockResolvedValue(failedStatus())
    let release!: (v: unknown) => void
    api.requeueDeadLetters.mockImplementation(() => new Promise((r) => { release = r }))
    const w = mountIt('p1', true)
    await flushPromises()
    await w.find('[data-testid="fm-propagation-requeue"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="fm-propagation-retry"]').attributes('disabled')).toBeDefined()
    await w.find('[data-testid="fm-propagation-retry"]').trigger('click')
    expect(api.retryPropagation).not.toHaveBeenCalled()
    release({ project_id: 'p1', requeued: 1, items: [] })
    await flushPromises()
    w.unmount()
  })
})
