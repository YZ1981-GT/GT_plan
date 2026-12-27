/**
 * h0LowerReviewWiring.spec.ts — H0-1 下区「💬 复核」按钮真的能打开复核对话
 *
 * 缺陷（frontend-type-debt-zero 任务 21）：按钮发 `wp:review-request` 事件，全仓没有订阅方
 * ⇒ 点了没反应；且按钮随只读禁用，只读的复核人（质控 / EQCR）点不了。
 * 修法：直接调用宿主 provide 的 `openReviewDialog`；复核按钮不再随只读禁用。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { shallowMount, flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'

const msg = vi.hoisted(() => ({ info: vi.fn(), success: vi.fn(), warning: vi.fn(), error: vi.fn() }))
vi.mock('element-plus', async (importOriginal) => ({
  ...(await importOriginal<typeof import('element-plus')>()),
  ElMessage: Object.assign(vi.fn(), msg),
}))
vi.mock('@/utils/http', () => ({
  default: {
    get: vi.fn(async () => ({ data: {} })),
    post: vi.fn(async () => ({ data: {} })),
    put: vi.fn(async () => ({ data: {} })),
  },
}))
vi.mock('@/services/apiProxy', () => ({
  api: { get: vi.fn(async () => ({})), post: vi.fn(async () => ({})), put: vi.fn(async () => ({})) },
}))

import GtConfirmationSummary from '../GtConfirmationSummary.vue'
import H0SummaryLowerZone from '../H0SummaryLowerZone.vue'
import { H0_AUDIT_NOTE_SECTIONS, H0_LOWER_ZONE_BLOCKS } from '../h0SummaryLowerZone'

function mountSummary(provide: Record<string, unknown>) {
  return shallowMount(GtConfirmationSummary, {
    props: {
      // 下区只在「有数据」分支渲染
      htmlData: { _format: 'confirmation-v1', rows: [{ _row_id: 'r1', account_type: '在建工程' }] },
      readonly: true,
      wpId: 'wp-h0',
      projectId: 'proj-1',
      wpCode: 'H0-1',
    },
    global: { plugins: [createPinia()], provide },
  })
}

describe('H0-1 下区复核按钮', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('打开宿主提供的复核对话：sectionId 沿用 H0-1-lower-{key}，标签取小节标题', async () => {
    const open = vi.fn()
    const wrapper = mountSummary({ openReviewDialog: open })
    await flushPromises()
    const lower = wrapper.findComponent(H0SummaryLowerZone)
    expect(lower.exists(), 'H0 下区未渲染').toBe(true)

    const first = H0_AUDIT_NOTE_SECTIONS[0]
    lower.vm.$emit('review', first.key)
    lower.vm.$emit('review', 'conclusion')
    expect(open).toHaveBeenNthCalledWith(1, {
      sectionId: `H0-1-lower-${first.key}`,
      sectionLabel: `函证结果汇总 · ${first.title}`,
    })
    expect(open).toHaveBeenNthCalledWith(2, {
      sectionId: 'H0-1-lower-conclusion',
      sectionLabel: `函证结果汇总 · ${H0_LOWER_ZONE_BLOCKS.conclusion.title}`,
    })
    wrapper.unmount()
  })

  it('没有复核对话 provider 时给提示，不静默', async () => {
    const wrapper = mountSummary({})
    await flushPromises()
    wrapper.findComponent(H0SummaryLowerZone).vm.$emit('review', 'conclusion')
    expect(msg.info).toHaveBeenCalledWith('当前页面未提供复核对话')
    wrapper.unmount()
  })

  it('只读时复核按钮仍可点（只读的复核人要用它）', async () => {
    const wrapper = shallowMount(H0SummaryLowerZone, {
      props: { rows: [], readonly: true },
      // 表格列的作用域插槽在桩里拿不到 row，不渲染
      global: {
        plugins: [createPinia()],
        stubs: {
          'el-table': true,
          'el-table-column': true,
          // 审计结论的复核按钮在卡片 header 插槽里
          'el-card': { template: '<div><slot name="header" /><slot /></div>' },
        },
      },
    })
    await flushPromises()
    // 未全局注册 Element Plus ⇒ el-button 渲染成同名自定义元素，绑定的 disabled 会落成属性
    const reviewButtons = wrapper.findAll('el-button').filter((b) => b.text().includes('复核'))
    expect(reviewButtons.length).toBe(H0_AUDIT_NOTE_SECTIONS.length + 1)
    for (const b of reviewButtons) expect(b.attributes('disabled')).toBeUndefined()
    await reviewButtons[reviewButtons.length - 1].trigger('click')
    expect(wrapper.emitted('review')?.at(-1)).toEqual(['conclusion'])
    wrapper.unmount()
  })
})
