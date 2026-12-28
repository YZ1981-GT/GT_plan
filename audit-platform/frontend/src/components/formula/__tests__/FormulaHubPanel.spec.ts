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
      steps: { recalc_tb: { status: 'completed', label: '重算试算表' }, push_formulas: { status: 'completed', label: '公式推送', summary: { skip_categories: { config: 3, design: 10 }, review_reasons: [{ category: 'config', reason: '期末列无法定位', count: 3 }] } } } } } }
  if (url.endsWith('/trial-balance')) return [{ standard_account_code: '1002', account_name: '银行存款' }]
  if (url.endsWith('/formula-hub/sources')) return { wp_id: 'wp-1', wp_code: 'D1', items: [
    { domain: 'wp', key: 'wp:wp-1:D1-adj-rows:gross-bank:current-aud', label: 'D1-1 审定表 · 原值 · 银行承兑汇票 · 期末审定',
      value: '150', group: '底稿表间关联' },
    { domain: 'push', key: 'note://八、4/应收票据分类/银行承兑汇票.end', label: '附注 八、4 应收票据分类 · 银行承兑汇票（期末）',
      value: 150, group: '推送到附注' },
  ] }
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

  it('覆盖确认仅对当前运行范围和本次提交有效', async () => {
    const w = mountPanel()
    await flushPromises()
    const state = (w.vm as any).$.setupState
    state.pickedSteps = ['apply_runtime']
    await flushPromises()
    state.confirmOverwrite = true
    state.pickedScopes = ['D2']
    await flushPromises()
    expect(state.confirmOverwrite).toBe(false)
    state.confirmOverwrite = true
    await state.onSubmit()
    expect(post.mock.calls[0][1].confirm_overwrite).toBe(true)
    expect(state.confirmOverwrite).toBe(false)
    w.unmount()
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
    expect(w.find('[data-testid="hub-job"]').text()).toContain('刷新完成，待检查：配置缺口 3 项')
    expect(w.get('[data-testid="hub-review"]').text()).toContain('期末列无法定位')
    expect(w.emitted('refreshed')).toBeTruthy()
  })

  it('底稿关联冲突：结果表列出冲突底稿与原因，说明下游已暂停及重试办法', async () => {
    get.mockImplementation(async (url: string) => (url.includes('/refresh/job-1') ? { job: {
      job_id: 'job-1', status: 'succeeded', progress_current: 2, progress_total: 2,
      result_ref: { status: 'partially_failed', order: ['link_workpapers', 'push_formulas'], steps: {
        link_workpapers: { status: 'completed', label: '底稿关联', summary: {
          linkage_status: 'partially_failed', blocking_wp_codes: ['D1'],
          results: [{ wp_code: 'D1', status: 'conflict', reason: '条目 D1-adj-rows 刚被其他人修改，下次刷新再关联' },
            { wp_code: 'D2', status: 'linked' }] } },
        push_formulas: { status: 'skipped', label: '公式推送', reason: '依赖的底稿关联未完全成功' },
      } } } } : route(url)))
    const w = mountPanel()
    await flushPromises()
    await w.find('[data-testid="hub-refresh-submit"]').trigger('click')
    await flushPromises()
    const text = w.find('[data-testid="hub-job"]').text()
    expect(text).toContain('部分步骤失败')
    expect(text).toContain('1 张底稿未关联')
    expect(text).toContain('D1：条目 D1-adj-rows 刚被其他人修改')
    expect(text).toContain('未使用旧值')
    expect(text).toContain('重新执行统一刷新')
    expect(text).not.toContain('D2：')            // 成功关联的不列为冲突
    expect(text).not.toContain('linkage_status')  // 不露英文内部键
  })

  it('步骤级提示（损益未结转 / 离屏自动重建）显示在说明列（spec real-project-eval-defect-closure R5 R7）', async () => {
    get.mockImplementation(async (url: string) => (url.includes('/refresh/job-1') ? { job: {
      job_id: 'job-1', status: 'succeeded', progress_current: 2, progress_total: 2,
      result_ref: { status: 'completed', order: ['recalc_tb', 'refresh_notes'], steps: {
        recalc_tb: { status: 'completed', label: '重算试算表', summary: {
          notices: ['损益类调整净额 -58,000.00，未分配利润侧已反映 0.00，相差 -58,000.00：损益调整尚未结转到未分配利润，'
            + '资产负债表资产侧会比负债和所有者权益侧少 58,000.00。请到 M6 未分配利润底稿「从试算表取数」后发布，'
            + '把损益结转计入未分配利润。'],
          rows: 392 } },
        refresh_notes: { status: 'completed', label: '附注刷新', summary: {
          provider_count: 78, notices: ['离屏执行器构建产物已过期，本次已自动重建（耗时 42 秒）'], rebuilt: true } },
      } } } } : route(url)))
    const w = mountPanel()
    await flushPromises()
    await w.find('[data-testid="hub-refresh-submit"]').trigger('click')
    await flushPromises()
    const text = w.find('[data-testid="hub-job"]').text()
    expect(text).toContain('损益调整尚未结转到未分配利润')
    expect(text).toContain('M6 未分配利润底稿')
    expect(text).toContain('离屏执行器构建产物已过期，本次已自动重建')
    expect(text).not.toContain('notices')  // 不露英文内部键
    expect(text).not.toContain('。。')     // 提示自带句号，拼接不得再加一个
  })

  it('没有编辑权限：刷新按钮禁用', async () => {
    const w = mountPanel({ canEdit: false })
    await flushPromises()
    expect(w.find('[data-testid="hub-refresh-submit"]').attributes('disabled')).toBeDefined()
  })

  it('按科目查来源：科目从试算表选（不用手输），组装 tb 域 key', async () => {
    const w = mountPanel()
    await flushPromises()
    const state = (w.vm as any).$.setupState
    await state.loadTbAccounts()
    expect(get.mock.calls.some(([u]) => String(u) === '/api/projects/p1/trial-balance')).toBe(true)
    expect(state.tbAccounts).toEqual([{ code: '1002', name: '银行存款' }])
    state.lookupCode = '1002'
    await flushPromises()
    await w.find('[data-testid="hub-lookup"]').trigger('click')
    await flushPromises()
    const sourceCall = get.mock.calls.find(([u]) => String(u).endsWith('/source'))!
    expect(sourceCall[1].params).toMatchObject({ domain: 'tb', key: 'tb:001:1002:audited', year: 2025 })
  })

  it('从底稿打开：列出本底稿已有来源的值，点一行在下方看来源', async () => {
    const w = mountPanel({ wpId: 'wp-1', wpCode: 'D1' })
    await flushPromises()
    const call = get.mock.calls.find(([u]) => String(u).endsWith('/formula-hub/sources'))!
    expect(call[1].params).toEqual({ wp_id: 'wp-1', year: 2025 })
    const section = w.find('[data-testid="hub-wp-sources"]')
    expect(section.text()).toContain('D1-1 审定表 · 原值 · 银行承兑汇票 · 期末审定')
    expect(section.text()).toContain('附注 八、4 应收票据分类 · 银行承兑汇票（期末）')
    await section.findAll('.el-table__row')[1].trigger('click')
    await flushPromises()
    const sourceCall = get.mock.calls.filter(([u]) => String(u).endsWith('/source')).at(-1)!
    expect(sourceCall[1].params).toMatchObject({ domain: 'push', key: 'note://八、4/应收票据分类/银行承兑汇票.end' })
  })

  it('来源多时按关键字筛（项目或口径），显示筛后条数', async () => {
    const w = mountPanel({ wpId: 'wp-1', wpCode: 'D1' })
    await flushPromises()
    const section = w.find('[data-testid="hub-wp-sources"]')
    expect(section.findAll('.el-table__row')).toHaveLength(2)
    // el-input 把 data-testid 透传到内部 input 上
    await section.find('input[data-testid="hub-wp-sources-query"]').setValue('银行承兑汇票（期末）')
    await flushPromises()
    expect(section.findAll('.el-table__row')).toHaveLength(1)
    expect(section.text()).toContain('共 1 项')
  })

  it('本底稿来源「当前值」：有记录的 0 显示 0.00，空值显示「—」', async () => {
    get.mockImplementation(async (url: string) => (url.endsWith('/formula-hub/sources') ? { wp_id: 'wp-1', wp_code: 'D1', items: [
      { domain: 'wp', key: 'wp:wp-1:D1-pledge-rows:_aggregate:isPledgeWarning', label: 'D1-12 质押检查 · 预警', value: 0, group: '检查表' },
      { domain: 'wp', key: 'wp:wp-1:D1-x:r:y', label: '无值', value: null, group: '检查表' },
    ] } : route(url)))
    const w = mountPanel({ wpId: 'wp-1', wpCode: 'D1' })
    await flushPromises()
    const rows = w.find('[data-testid="hub-wp-sources"]').findAll('.el-table__row')
    expect(rows.map((r) => r.findAll('td').at(-1)!.text())).toEqual(['0.00', '—'])
  })

  it('没有底稿实例时不请求底稿来源清单', async () => {
    mountPanel()
    await flushPromises()
    expect(get.mock.calls.some(([u]) => String(u).endsWith('/formula-hub/sources'))).toBe(false)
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

  it('推送目标的口径显示规则的来源公式', async () => {
    get.mockImplementation(async () => ({
      domain: 'push', key: 'D1/D1-1/D1-adj-tb-amount', label: '试算平衡表数', value: '1',
      provenance: { value_state: 'auto', applied_attempt: { calculation_status: 'succeeded', inputs: [],
        definition_ref: { kind: 'push_rule' },
        definition_snapshot: { rule_id: 'D1.adj_tb_amount', source: { expression: "TB('1121','期末余额')" } } } },
      legacy: false, inputs_redacted: false, run: null, upstream: [],
    }))
    const w = mount(FormulaValueSourcePanel, {
      props: { projectId: 'p1', year: 2025, target: { domain: 'push', key: 'D1/D1-1/D1-adj-tb-amount' } },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    expect(w.text()).toContain("TB('1121','期末余额')")
  })

  it('当前值与取数明细：有记录的 0 显示 0.00，空值显示「—」', async () => {
    get.mockImplementation(async () => ({
      domain: 'wp', key: 'wp:wp-1:D1-adj-rows:bd-bank:current-aje', label: 'D1-1 审定表 · 坏账准备 · 期末审计调整', value: 0,
      provenance: { value_state: 'auto', applied_attempt: { calculation_status: 'succeeded', inputs: [] } },
      legacy: false, inputs_redacted: false, run: null,
      upstream: [
        { kind: 'MANUAL', label: '手工录入', value: 0, domain: null, key: null, drillable: false, source_ref: null },
        { kind: 'HINT', label: '说明', value: null, domain: null, key: null, drillable: false, source_ref: null },
      ],
    }))
    const w = mount(FormulaValueSourcePanel, {
      props: { projectId: 'p1', year: 2025, target: { domain: 'wp', key: 'wp:wp-1:D1-adj-rows:bd-bank:current-aje' } },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    expect(w.find('.gt-fvs-num').text()).toBe('0.00')
    const cells = w.findAll('.el-table__row').map((r) => r.findAll('td')[1].text())
    expect(cells).toEqual(['0.00', '—'])
  })

  it('当前值按后端反查的单位显示：笔数 3 不显示成 3.00，取数明细仍按金额', async () => {
    const key = 'wp:wp-1:D1-sampling-vouching-rows:_aggregate:checkedCount'
    get.mockImplementation(async () => ({
      domain: 'wp', key, label: 'D1-13 已核对笔数', value: 3, unit: 'count',
      provenance: { value_state: 'auto', applied_attempt: { calculation_status: 'succeeded', inputs: [] } },
      legacy: false, inputs_redacted: false, run: null,
      upstream: [{ kind: 'WP_ROW', label: '抽凭行', value: 1200, domain: null, key: null, drillable: false, source_ref: null }],
    }))
    const w = mount(FormulaValueSourcePanel, {
      props: { projectId: 'p1', year: 2025, target: { domain: 'wp', key } },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    expect(w.find('[data-testid="fvs-current-value"]').text()).toBe('3')
    expect(w.findAll('.el-table__row').map((r) => r.findAll('td')[1].text())).toEqual(['1,200.00'])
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
