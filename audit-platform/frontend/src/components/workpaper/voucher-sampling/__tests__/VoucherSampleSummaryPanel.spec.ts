/**
 * 抽凭台账「抽凭小结」（spec voucher-evidence-recognition-ai R4.2）：按抽凭表读、生成、确认。
 * 服务端写入成功才改本页状态；状态始终显示待复核。
 */
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, inject, provide } from 'vue'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn() },
  ElMessageBox: { alert: vi.fn(async () => undefined) },
}))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))

import { ElMessage, ElMessageBox } from 'element-plus'
import http from '@/utils/http'
import VoucherSampleSummaryPanel from '../VoucherSampleSummaryPanel.vue'

const SHEETS = [
  { wp_id: 'wp-d1', wp_code: 'D1', sheet_name: '凭证核对', item_id: 'D1-sampling-vouching-rows' },
  { wp_id: 'wp-k1', wp_code: 'K1', sheet_name: '凭证检查', item_id: 'K1-12-voucher-check' },
]
const DRAFT = { conclusion_message: '【AI 草稿】样本 1 笔', review_status: '待复核', conclusion_confirmed: false, by: '张三' }

// 表格按行渲染各列插槽（经 provide 把行交给列），按钮可点
const RowScope = defineComponent({
  props: { row: { type: Object, required: true } },
  setup(props, { slots }) {
    provide('stubRow', props.row)
    return () => h('div', { class: 'row' }, slots.default?.())
  },
})
const stubs = {
  ElTable: defineComponent({
    props: { data: { type: Array, default: () => [] } },
    setup(props, { slots }) {
      return () => h('div', (props.data as object[]).map((row, i) => h(RowScope, { row, key: i }, () => slots.default?.())))
    },
  }),
  ElTableColumn: defineComponent({
    setup(_props, { slots }) {
      const row = inject('stubRow', {})
      return () => h('span', slots.default?.({ row }))
    },
  }),
  ElButton: { template: '<button v-bind="$attrs"><slot /></button>' },
  ElTag: { template: '<span><slot /></span>' },
}

function mountPanel() {
  return mount(VoucherSampleSummaryPanel, {
    props: { projectId: 'p1', sheets: SHEETS, batchIds: ['b1'] },
    global: { stubs },
  })
}

describe('抽凭小结', () => {
  beforeEach(() => {
    vi.mocked(http.get).mockReset()
    vi.mocked(http.post).mockReset()
    vi.mocked(ElMessage.warning).mockReset()
  })

  it('按抽凭表逐张读小结', async () => {
    vi.mocked(http.get).mockImplementation(async (_url: string, cfg: any) => (
      { data: { summary: cfg.params.wp_id === 'wp-d1' ? DRAFT : null } }
    ) as never)
    const w = mountPanel()
    await flushPromises()
    expect(http.get).toHaveBeenCalledTimes(2)
    expect(vi.mocked(http.get).mock.calls[0][0]).toBe('/api/projects/p1/sampling/ledger/drafts/sample-summary')
    const statuses = w.findAll('[data-testid="ledger-summary-status"]').map((s) => s.text())
    expect(statuses[0]).toContain('待复核')
    expect(statuses[0]).toContain('草稿')
    expect(statuses[1]).toBe('未生成')
  })

  it('生成：服务端写入后才显示，未写入时提示原因且状态不变', async () => {
    vi.mocked(http.get).mockResolvedValue({ data: { summary: null } } as never)
    vi.mocked(http.post).mockResolvedValueOnce({ data: { written: false, reason: '错报上限与样本不符' } } as never)
    const w = mountPanel()
    await flushPromises()
    await w.findAll('[data-testid="ledger-summary-generate"]')[1].trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith('/api/projects/p1/sampling/ledger/drafts/sample-summary',
      { wp_id: 'wp-k1', item_id: 'K1-12-voucher-check', batch_ids: ['b1'] }, expect.anything())
    expect(ElMessage.warning).toHaveBeenCalledWith('错报上限与样本不符')
    expect(w.findAll('[data-testid="ledger-summary-status"]')[1].text()).toBe('未生成')

    vi.mocked(http.post).mockResolvedValueOnce({ data: { written: true, summary: DRAFT } } as never)
    await w.findAll('[data-testid="ledger-summary-generate"]')[1].trigger('click')
    await flushPromises()
    expect(w.findAll('[data-testid="ledger-summary-text"]')[1].text()).toBe(DRAFT.conclusion_message)
    expect(w.findAll('[data-testid="ledger-summary-confirm"]')).toHaveLength(1)
  })

  it('确认去掉草稿前缀，状态仍是待复核；查看弹出全文', async () => {
    vi.mocked(http.get).mockImplementation(async (_url: string, cfg: any) => (
      { data: { summary: cfg.params.wp_id === 'wp-d1' ? DRAFT : null } }
    ) as never)
    const confirmed = { ...DRAFT, conclusion_message: '样本 1 笔' }
    vi.mocked(http.post).mockResolvedValue({ data: { written: true, summary: confirmed } } as never)
    const w = mountPanel()
    await flushPromises()
    await w.get('[data-testid="ledger-summary-confirm"]').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith('/api/projects/p1/sampling/ledger/drafts/sample-summary/confirm',
      { wp_id: 'wp-d1', item_id: 'D1-sampling-vouching-rows' }, expect.anything())
    const status = w.findAll('[data-testid="ledger-summary-status"]')[0].text()
    expect(status).toContain('待复核')
    expect(status).not.toContain('草稿')
    expect(w.find('[data-testid="ledger-summary-confirm"]').exists()).toBe(false)
    await w.get('[data-testid="ledger-summary-view"]').trigger('click')
    expect(vi.mocked(ElMessageBox.alert).mock.calls[0][0]).toContain('样本 1 笔')
  })
})
