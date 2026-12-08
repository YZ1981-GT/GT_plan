/**
 * 公式管理「数据链路」页签（spec formula-hub-data-chain-closure R1 / R3 / R4）：链路状态、统一刷新、来源追溯。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const { get, post, push } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), push: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: (...a: any[]) => get(...a), post: (...a: any[]) => post(...a) } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))

import ElementPlus from 'element-plus'
import FormulaHubPanel from '../panels/FormulaHubPanel.vue'
import FormulaValueSourcePanel from '../panels/FormulaValueSourcePanel.vue'

const STEPS = {
  steps: [
    { key: 'recalc_tb', label: '重算试算表', depends_on: [], default: true },
    { key: 'push_formulas', label: '公式推送', depends_on: ['recalc_tb'], default: true },
    { key: 'apply_runtime', label: '应用公式运行时', depends_on: [], default: false },
  ],
}
const CHAIN = { stages: [
  { stage: 'four_table', label: '四表', available: true, summary: '余额表 5 行' },
  { stage: 'report', label: '报表', available: true, summary: '报表 10 行，过期 2 行', stale: 2 },
  { stage: 'note', label: '附注', available: false, summary: '查询失败：X' },
] }

function route(url: string) {
  if (url.endsWith('/chain-status')) return CHAIN
  if (url.endsWith('/refresh/steps')) return STEPS
  if (url.endsWith('/refresh/active')) return { job: null }
  if (url.includes('/refresh-scopes')) return { items: [{ key: 'report', label: '报表' }, { key: 'note', label: '附注' }] }
  if (url.includes('/refresh/job-1')) return { job: { job_id: 'job-1', status: 'succeeded', progress_current: 2, progress_total: 2,
    result_ref: { status: 'completed', order: ['recalc_tb', 'push_formulas'],
      steps: { recalc_tb: { status: 'completed', label: '重算试算表' }, push_formulas: { status: 'completed', label: '公式推送' } } } } }
  if (url.endsWith('/source')) return {
    domain: 'tb', key: 'tb:001:1002:audited', label: '1002 银行存款 · 审定数', value: '57700',
    provenance: { value_state: 'auto', applied_attempt: { calculation_status: 'succeeded', input_count: 2, inputs: [] } },
    legacy: false, inputs_redacted: false, run: null,
    upstream: [
      { kind: 'TB_COMPONENT', label: '未审数', value: '57000', domain: 'tb', key: 'tb:001:1002:unadjusted', drillable: true, source_ref: null },
      { kind: 'TB_BALANCE', label: 'C1002 工行', value: '35000', domain: 'four_table', key: 'C1002', drillable: false, source_ref: null },
    ],
  }
  throw new Error(`未预期请求 ${url}`)
}

beforeEach(() => {
  get.mockReset().mockImplementation(async (url: string) => route(url))
  post.mockReset().mockResolvedValue({ job_id: 'job-1', status: 'queued', steps: ['recalc_tb', 'push_formulas'] })
  push.mockReset()
})

function mountPanel(props: Record<string, unknown> = {}) {
  return mount(FormulaHubPanel, { props: { projectId: 'p1', year: 2025, canEdit: true, ...props }, global: { plugins: [ElementPlus] } })
}

describe('FormulaHubPanel', () => {
  it('显示七环链路状态（失败环单独标出）并默认勾选默认步骤', async () => {
    const w = mountPanel()
    await flushPromises()
    expect(w.find('[data-testid="hub-stage-report"]').text()).toContain('过期 2 行')
    expect(w.find('[data-testid="hub-stage-note"]').classes()).toContain('is-bad')
    expect((w.vm as any).$?.setupState?.pickedSteps ?? null).not.toBeNull()
  })

  it('提交统一刷新：唯一入口 /formula-hub/refresh，并轮询到结束', async () => {
    const w = mountPanel()
    await flushPromises()
    await w.find('[data-testid="hub-refresh-submit"]').trigger('click')
    await flushPromises()
    const [url, body] = post.mock.calls[0]
    expect(url).toBe('/api/projects/p1/formula-hub/refresh')
    expect(body).toMatchObject({ year: 2025, steps: ['recalc_tb', 'push_formulas'], runtime_scopes: [] })
    expect(body.operation_id).toBeTruthy()
    expect(w.find('[data-testid="hub-job"]').text()).toContain('刷新完成')
    expect(w.emitted('refreshed')).toBeTruthy()
  })

  it('没有编辑权限：刷新按钮禁用', async () => {
    const w = mountPanel({ canEdit: false })
    await flushPromises()
    expect(w.find('[data-testid="hub-refresh-submit"]').attributes('disabled')).toBeDefined()
  })

  it('按科目查来源：组装 tb 域 key', async () => {
    const w = mountPanel()
    await flushPromises()
    await w.find('input[placeholder="标准科目码，如 1122"]').setValue('1002')
    await w.find('[data-testid="hub-lookup"]').trigger('click')
    await flushPromises()
    const sourceCall = get.mock.calls.find(([u]) => String(u).endsWith('/source'))!
    expect(sourceCall[1].params).toMatchObject({ domain: 'tb', key: 'tb:001:1002:audited', year: 2025 })
  })
})

describe('FormulaValueSourcePanel', () => {
  it('取数明细可继续追溯，四表明细跳查账页', async () => {
    const w = mount(FormulaValueSourcePanel, {
      props: { projectId: 'p1', year: 2025, target: { domain: 'tb', key: 'tb:001:1002:audited' } },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    expect(w.text()).toContain('1002 银行存款 · 审定数')
    const buttons = w.findAll('button').filter((b) => b.text() === '继续追溯')
    await buttons[0].trigger('click')
    await flushPromises()
    const keys = get.mock.calls.filter(([u]) => String(u).endsWith('/source')).map(([, c]) => c.params.key)
    expect(keys).toEqual(['tb:001:1002:audited', 'tb:001:1002:unadjusted'])
    expect((w.vm as any).trail.length).toBe(2)
    const ledger = w.findAll('button').find((b) => b.text() === '查四表')!
    await ledger.trigger('click')
    expect(push).toHaveBeenCalledWith({ path: '/projects/p1/ledger', query: { account: 'C1002', year: 2025 } })
  })

  it('无权查看：显示中文提示', async () => {
    get.mockImplementation(async () => { throw { response: { status: 403 } } })
    const w = mount(FormulaValueSourcePanel, {
      props: { projectId: 'p1', year: 2025, target: { domain: 'report', key: 'balance_sheet:BS-001' } },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    expect(w.text()).toContain('无权查看该来源')
  })
})
