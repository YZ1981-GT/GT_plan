import { shallowMount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import BatchVoucherSamplingDialog from '../BatchVoucherSamplingDialog.vue'

const { post, success, warning, confirm } = vi.hoisted(() => ({ post: vi.fn(), success: vi.fn(), warning: vi.fn(), confirm: vi.fn() }))
const { get, subscribe, cancel, retry } = vi.hoisted(() => ({ get: vi.fn(), subscribe: vi.fn(), cancel: vi.fn(), retry: vi.fn() }))
const { push, open } = vi.hoisted(() => ({ push: vi.fn(), open: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('@/utils/http', () => ({ default: { post, get } }))
vi.mock('@/services/platformJobs', () => ({
  subscribePlatformJob: subscribe, cancelPlatformJob: cancel, retryPlatformJob: retry,
  isPlatformJobFailed: (s: string) => ['failed', 'cancelled'].includes(s),
  isPlatformJobTerminal: (s: string) => ['succeeded', 'failed', 'cancelled'].includes(s),
}))
const job = { job_id: 'j', project_id: 'p', status: 'running', progress_current: 0, progress_total: 2, version: 1 }
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('element-plus', () => ({ ElMessage: { success, warning }, ElMessageBox: { confirm } }))
vi.mock('../VoucherSamplingLedgerDialog.vue', () => ({ default: {} }))
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('open', open)
  get.mockResolvedValue({ data: { targets: [] } })
})

async function openDialog() {
  const w = shallowMount(BatchVoucherSamplingDialog, { props: { modelValue: true, projectId: 'p' }, global: { directives: { loading: {} }, stubs: { ElDialog: true, ElTable: true, ElOption: true, ElSelect: true, ElInputNumber: true, ElRadio: true, ElRadioGroup: true, ElTableColumn: true, ElProgress: true, ElButton: true, ElButtonGroup: true, ElCheckbox: true } } })
  await w.vm.$nextTick()
  const state = (w.vm as any).$.setupState
  state.selected = [{ wp_code: 'D2', item_id: 'a' }, { wp_code: 'K1', item_id: 'b' }]
  return { w, state }
}

it('默认追加先预检，零样本解释总体为空，仍可确认有出样的表', async () => {
  const { w, state } = await openDialog()
  post.mockResolvedValueOnce({ data: { ...job, operation: 'voucher_sampling_preview', status: 'succeeded', result_ref: { rows: [
    { item_id: 'a', ok: true, preview: true, write_mode: 'append', population_count: 0, sample_count: 0, added: 0, kept: 0, replaced: 0 },
    { item_id: 'b', ok: true, preview: true, write_mode: 'append', population_count: 8, sample_count: 5, added: 4, kept: 2, replaced: 0 },
  ] } } })
  await state.run()
  expect(post).toHaveBeenCalledTimes(1)
  expect(post.mock.calls[0][0]).toBe('/api/projects/p/sampling/batch-jobs')
  expect(post.mock.calls[0][1].targets.map((t: any) => t.write_mode)).toEqual(['append', 'append'])
  expect(post.mock.calls[0][1].preview).toBe(true)
  expect(state.progress[0].message).toContain('当前口径下总体为零')
  expect(state.receipt).toMatch(/预计新增 4.*保留 2.*替换 0.*未写入/)
  expect(state.canConfirm).toBe(true)
  w.unmount()
})

it('恢复后台抽凭，取消保留台账，重试不重新提交选中表', async () => {
  const { w, state } = await openDialog()
  const close = vi.fn()
  subscribe.mockReturnValue({ close })
  get.mockResolvedValue({ data: { latest_job: job, targets: [] } })
  await state.load()
  expect(state.running).toBe(true)
  cancel.mockResolvedValue({ ...job, status: 'cancelled', version: 2, progress_current: 1,
    result_ref: { rows: [{ item_id: 'a', ok: true, sample_count: 2, batch_id: 'b1' }] } })
  await state.cancelJob()
  expect(cancel).toHaveBeenCalledWith('p', 'j')
  expect(state.runBatchIds).toEqual(['b1'])
  expect(state.receipt).toContain('已取消')
  retry.mockResolvedValue({ ...job, job_id: 'j2' })
  await state.retryJob()
  expect(retry).toHaveBeenCalledWith('p', 'j')
  expect(post).not.toHaveBeenCalled()
  expect(state.running).toBe(true)
  w.unmount()
  expect(close).toHaveBeenCalled()
})

const preview = { ...job, operation: 'voucher_sampling_preview', status: 'succeeded', progress_current: 2,
  result_ref: { rows: ['a', 'b'].map((item_id, i) => ({ item_id, ok: true, preview: true, write_mode: 'replace',
    sample_count: 5, added: 5, kept: 2, replaced: i + 2, population_count: 100, amount_coverage_rate: '8.50' })) } }

it('后台预检一次提交，确认只引用任务，关闭弹窗不取消任务，旧回调不污染新项目', async () => {
  const { w, state } = await openDialog()
  state.writeMode = 'replace'
  const close = vi.fn()
  subscribe.mockReturnValue({ close })
  post.mockResolvedValueOnce({ data: preview }).mockResolvedValueOnce({ data: { ...job, job_id: 'write' } })
  confirm.mockResolvedValueOnce('ok')
  await state.run()
  expect(post).toHaveBeenCalledTimes(1)
  expect(post.mock.calls[0][1].preview).toBe(true)
  expect(post.mock.calls[0][1].targets).toHaveLength(2)
  expect(state.receipt).toContain('未写入')
  expect(state.progress[0].message).toContain('8.50%')
  await state.confirmPreview()
  expect(post.mock.calls[1]).toEqual(['/api/projects/p/sampling/batch-jobs/j/confirm'])
  const snapshot = subscribe.mock.calls[0][2]
  await w.setProps({ modelValue: false })
  expect(close).toHaveBeenCalled()
  expect(cancel).not.toHaveBeenCalled()
  await w.setProps({ modelValue: true, projectId: 'another' })
  snapshot({ ...job, status: 'succeeded', result_ref: { rows: [{ ok: true, sample_count: 1, batch_id: 'old' }] } })
  expect(state.runBatchIds).toEqual([])
  w.unmount()
})

it('重新打开恢复预检，不完整结果禁止确认，切换项目使旧确认失效', async () => {
  const { w, state } = await openDialog()
  const partial = { ...preview, result_ref: { rows: preview.result_ref.rows.slice(0, 1) } }
  get.mockResolvedValueOnce({ data: { latest_job: partial } })
  await state.load()
  await state.confirmPreview()
  expect(confirm).not.toHaveBeenCalled()
  get.mockResolvedValueOnce({ data: { latest_job: preview } })
  await state.load()
  expect(state.receipt).toContain('重抽预检')
  expect(state.canConfirm).toBe(true)
  let accept!: () => void
  confirm.mockReturnValueOnce(new Promise<void>(resolve => { accept = resolve }))
  const pending = state.confirmPreview()
  await w.setProps({ projectId: 'other' })
  accept()
  await pending
  expect(post).not.toHaveBeenCalled()
  w.unmount()
})

it('取消重抽不发请求，保留上次台账入口', async () => {
  const { w, state } = await openDialog()
  state.writeMode = 'replace'
  state.runBatchIds = ['prior']
  state.track(preview, false)
  confirm.mockRejectedValueOnce('cancel')
  await state.confirmPreview()
  expect(confirm).toHaveBeenCalledOnce()
  expect(post).not.toHaveBeenCalled()
  expect(confirm.mock.calls[0][0]).toContain('替换 5 条')
  expect(state.runBatchIds).toEqual(['prior'])
  w.unmount()
})

it('目标列表区分未映射与无本级明细账，给修正入口，未预检不承诺可抽取', async () => {
  const { w, state } = await openDialog()
  get.mockResolvedValueOnce({ data: { targets: [
    { wp_code: 'D2', item_id: 'a', ready: true, population_status: 'pending_precheck',
      population_status_label: '待预检', population_reason: '已配置科目 1122；是否有可抽分录以预检为准', actions: [] },
    { wp_code: 'D4', item_id: 'b', ready: false, population_status: 'unmapped',
      population_status_label: '未映射科目', population_reason: '未映射科目：6001 在科目映射中没有对应关系',
      actions: [{ kind: 'mapping', label: '去科目映射', href: '/projects/p/mapping' }] },
    { wp_code: 'E1', item_id: 'c', ready: false, population_status: 'no_ledger',
      population_status_label: '无项目本级明细账', population_reason: '无项目本级明细账：2025 年项目本级有效序时账未导入或为空',
      actions: [{ kind: 'import_ledger', label: '去导入明细账', href: '/projects/p/ledger-import' }] },
    { wp_code: 'D2', item_id: 'd', ready: true, population_status: 'no_ledger_rows',
      population_status_label: '明细账无该科目分录', population_reason: '明细账无该科目分录：未找到科目 1122 的分录',
      actions: [{ kind: 'ledger_filter', label: '查看序时账', href: '/projects/p/ledger?year=2025&account=1122' }] },
    { wp_code: 'D2', item_id: 'e', ready: false, population_status: 'no_balance',
      population_status_label: '科目无余额/无分录', population_reason: '科目无余额/无分录：试算表科目 1122 余额为 0，且明细账无分录',
      actions: [{ kind: 'view_tb', label: '查看试算表', href: '/projects/p/trial-balance?year=2025' }] },
  ] } })
  await state.load()
  expect(state.summaryText).toContain('待预检 1 张')
  expect(state.summaryText).toContain('未映射科目 1 张')
  expect(state.summaryText).toContain('无项目本级明细账 1 张')
  expect(state.summaryText).toContain('明细账无该科目分录 1 张')
  expect(state.summaryText).toContain('科目无余额/无分录 1 张')
  expect(state.summaryText).toContain('未预检不代表可抽取')
  expect(state.summaryText).not.toContain('可抽取 1 张')
  expect(state.canSelect(state.targets[0])).toBe(true)
  expect(state.canSelect(state.targets[1])).toBe(false)
  expect(state.canSelect(state.targets[2])).toBe(false)
  state.goFix(state.targets[1].actions[0])
  expect(open).toHaveBeenCalledWith('/projects/p/mapping', '_blank', 'noopener')
  state.goFix(state.targets[2].actions[0])
  expect(open).toHaveBeenCalledWith('/projects/p/ledger-import', '_blank', 'noopener')
  w.unmount()
})

it('预检空抽按原因分类汇总，全部空抽时禁止确认写入', async () => {
  const { w, state } = await openDialog()
  const rows = [
    { item_id: 'a', ok: true, preview: true, write_mode: 'append', population_count: 0, sample_count: 0,
      added: 0, kept: 0, replaced: 0, population_status: 'unmapped',
      population_reason: '未映射科目：1122 在科目映射中没有对应关系，且项目本级明细账中未找到该科目分录；原表未改动' },
    { item_id: 'b', ok: true, preview: true, write_mode: 'append', population_count: 0, sample_count: 0,
      added: 0, kept: 0, replaced: 0, population_status: 'filtered_zero',
      population_reason: '筛选后总体为零：科目 1122 在当前审计期间、借贷方向及已抽排除条件下无符合条件的分录；原表未改动' },
  ]
  state.track({ ...job, operation: 'voucher_sampling_preview', status: 'succeeded', progress_current: 2,
    result_ref: { rows } }, false)
  expect(state.progress[0].message).toContain('未映射科目')
  expect(state.progress[1].message).toContain('筛选后总体为零')
  expect(state.receipt).toContain('空抽原因：未映射科目 1、筛选后总体为零 1')
  expect(state.receipt).toContain('未写入')
  expect(state.canConfirm).toBe(false)
  await state.confirmPreview()
  expect(confirm).not.toHaveBeenCalled()
  expect(post).not.toHaveBeenCalled()
  w.unmount()
})

it('只看可抽取筛选、可抽取计数与预检设置变更失效', async () => {
  const { w, state } = await openDialog()
  get.mockResolvedValueOnce({ data: { targets: [
    { wp_code: 'D2', item_id: 'a', ready: true },
    { wp_code: 'D4', item_id: 'b', ready: false },
  ] } })
  await state.load()
  expect(state.readyCount).toBe(1)
  state.onlyReady = true
  await w.vm.$nextTick()
  expect(state.filteredTargets.map((t: any) => t.item_id)).toEqual(['a'])
  state.track(preview, false)
  expect(state.canConfirm).toBe(true)
  state.method = 'mus'
  await w.vm.$nextTick()
  expect(state.job).toBeNull()
  expect(state.receipt).toContain('重新预检')
  w.unmount()
})

// ── spec voucher-sampling-subject-rules 任务 9：方式切换、参数组装、预检作废、上次参数回显 ──
const ruleDefaults = { method: 'mus', risk: 'medium', key_ratio: 0.5, key_cap: 20, key_top_n: 5, scale: '1', sample_size: null }
const planTargets = [
  { wp_code: 'D2', item_id: 'D2-a', wp_id: 'w1', ready: true, rule: { kind: 'detail', label: '细节测试' },
    defaults: ruleDefaults, last_plan: null, cutoff_params: null },
  { wp_code: 'I2', item_id: 'I2-13-rows', wp_id: 'w2', ready: true, rule: { kind: 'cutoff', label: '截止测试' },
    defaults: { ...ruleDefaults, cutoff: { days_before: 5, days_after: 5, exclude_closing: true, amount_min: 0, window_side: 'pre' } },
    last_plan: null,
    cutoff_params: { cutoff_date: '2025-12-31', days_before: 5, days_after: 5, window_side: 'pre', exclude_closing: true, amount_min: '0' } },
  { wp_code: 'K1', item_id: 'K1-a', wp_id: 'w3', ready: true, rule: { kind: 'detail', label: '细节测试' },
    defaults: ruleDefaults,
    last_plan: { mode: 'rule', method: 'random', risk: 'high', sample_size: 12, key_ratio: '0.3', key_cap: null, key_top_n: null, cutoff: null, scale: '1' },
    cutoff_params: null },
]
const previewOf = (ids: string[]) => ({ ...job, operation: 'voucher_sampling_preview', status: 'succeeded',
  progress_current: ids.length, progress_total: ids.length,
  result_ref: { rows: ids.map(item_id => ({ item_id, ok: true, preview: true, write_mode: 'append',
    sample_count: 2, added: 2, kept: 0, replaced: 0, population_count: 50, seed: 7,
    plan_resolved: { kind: 'detail', key_taken: 1, sample_size_used: 1, threshold_source: 'top_n', notes: [] },
    samples: [{ voucher_date: '2025-12-30', voucher_no: '记-1' }, { voucher_date: '2025-12-30', voucher_no: '记-1' }] })) } })

async function openWithPlans() {
  const { w, state } = await openDialog()
  get.mockResolvedValueOnce({ data: { targets: structuredClone(planTargets) } })
  await state.load()
  state.onSelect(state.targets)
  return { w, state }
}
const bodyTargets = () => post.mock.calls[0][1].targets as any[]

it('按科目规则：只带与默认不同的字段，截止参数没改不传，上次参数回显并沿用', async () => {
  const { w, state } = await openWithPlans()
  expect(state.samplingMode).toBe('rule')
  expect(state.drafts['K1-a']).toMatchObject({ method: 'random', risk: 'high', sample_size: 12, key_ratio: 0.3, key_cap: 20 })
  post.mockResolvedValueOnce({ data: previewOf(['D2-a', 'I2-13-rows', 'K1-a']) })
  await state.run()
  const [d2, i2, k1] = bodyTargets()
  expect(d2.plan).toEqual({ mode: 'rule' })
  expect(i2.plan).toEqual({ mode: 'rule' })
  expect(k1.plan).toEqual({ mode: 'rule', method: 'random', risk: 'high', key_ratio: 0.3, sample_size: 12 })
  expect(k1.sampling_method).toBe('random')
  expect(Number.isInteger(d2.random_seed)).toBe(true)
  expect(state.workloadInfo).toEqual({ lines: 6, vouchers: 1, partial: false })
  expect(state.needsMateriality).toBe(true)
  w.unmount()
})

it('截止日只在改过时才传；改天数时带其余窗口参数', async () => {
  const { w, state } = await openWithPlans()
  const base = state.drafts['I2-13-rows']
  state.onPlanChange('I2-13-rows', { ...base, cutoff: { ...base.cutoff, days_after: 8 } })
  post.mockResolvedValueOnce({ data: previewOf(['D2-a']) })
  await state.run()
  expect(bodyTargets()[1].plan.cutoff).toEqual({ days_before: 5, days_after: 8, window_side: 'pre', exclude_closing: true, amount_min: 0 })
  post.mockReset()
  const now = state.drafts['I2-13-rows']
  state.onPlanChange('I2-13-rows', { ...now, cutoff: { ...now.cutoff, cutoff_date: '2025-12-25' } })
  post.mockResolvedValueOnce({ data: previewOf(['D2-a']) })
  await state.run()
  expect(bodyTargets()[1].plan.cutoff.cutoff_date).toBe('2025-12-25')
  w.unmount()
})

it('统一笔数不带 plan；逐表自定义显式带全部参数且不带 scale', async () => {
  const { w, state } = await openWithPlans()
  state.samplingMode = 'uniform'
  state.method = 'mus'
  state.sampleSize = 7
  state.uniformSeed = 99
  post.mockResolvedValueOnce({ data: previewOf(['D2-a']) })
  await state.run()
  expect(bodyTargets()[0]).toMatchObject({ sampling_method: 'mus', sample_size: 7, random_seed: 99 })
  expect(bodyTargets().every(t => !('plan' in t))).toBe(true)
  post.mockReset()
  state.samplingMode = 'custom'
  state.scale = '1.5'
  post.mockResolvedValueOnce({ data: previewOf(['D2-a']) })
  await state.run()
  expect(bodyTargets()[0].plan).toEqual({ mode: 'custom', method: 'mus', risk: 'medium', key_ratio: 0.5, key_cap: 20, key_top_n: 5 })
  w.unmount()
})

it('改勾选整批作废；改一张表参数只作废该表并可单独重新预检', async () => {
  const { w, state } = await openWithPlans()
  state.track(previewOf(['D2-a', 'I2-13-rows', 'K1-a']), false)
  expect(state.canConfirm).toBe(true)
  const d2 = state.drafts['D2-a']
  state.onPlanChange('D2-a', { ...d2, sample_size: 9 })
  expect(state.staleItems).toEqual(['D2-a'])
  expect(state.job).not.toBeNull()
  expect(state.progress).toHaveLength(3)
  expect(state.canConfirm).toBe(false)
  post.mockResolvedValueOnce({ data: { ...previewOf(['D2-a', 'I2-13-rows', 'K1-a']), job_id: 'j2' } })
  await state.repreviewItem('D2-a')
  expect(post.mock.calls[0][0]).toBe('/api/projects/p/sampling/batch-jobs/j/repreview')
  expect(post.mock.calls[0][1].target).toMatchObject({ item_id: 'D2-a', write_mode: 'append', plan: { mode: 'rule', sample_size: 9 } })
  expect(state.staleItems).toEqual([])
  expect(state.canConfirm).toBe(true)
  state.onSelect(state.targets.slice(0, 2))
  expect(state.job).toBeNull()
  expect(state.receipt).toContain('勾选已变更')
  w.unmount()
})

// ── spec trim-refresh-sampling-defect-closure R2.1：所在页签已裁剪的表不可勾选、全选不选、汇总里单列 ──
it('所在页签已裁剪的表不可勾选，全选可抽取不选它，汇总单列已裁剪张数', async () => {
  const { w, state } = await openDialog()
  get.mockResolvedValueOnce({ data: { targets: [
    { wp_code: 'K8', item_id: 'K8-8-voucher-check', ready: true, population_status: 'pending_precheck' },
    { wp_code: 'K8', item_id: 'K8-5-amort-rows', ready: false, population_status: 'pending_precheck',
      trimmed: true, trim_key: 'K8-5', trim_reason: 'C 类简化' },
  ] } })
  await state.load()
  state.selected = []
  const [kept, trimmed] = state.targets
  expect(state.canSelect(kept)).toBe(true)
  expect(state.canSelect(trimmed)).toBe(false)
  state.selectAllReady()
  expect(state.readyCount).toBe(1)
  expect(state.summaryText).toContain('所在页签已裁剪 1 张')
  w.unmount()
})

// ── spec trim-refresh-sampling-defect-closure R7：重要性前置、风险整批设置 ──
async function openRendered() {
  // 弹窗桩渲染插槽，才能断言弹窗里的提示（其余组件仍是浅渲染）
  const stubs = Object.fromEntries(['ElTable', 'ElOption', 'ElSelect', 'ElInputNumber', 'ElRadio', 'ElRadioGroup',
    'ElTableColumn', 'ElProgress', 'ElButton', 'ElButtonGroup', 'ElCheckbox'].map(name => [name, true]))
  const w = shallowMount(BatchVoucherSamplingDialog, { props: { modelValue: true, projectId: 'p' }, global: {
    directives: { loading: {} }, stubs: { ...stubs, ElDialog: { template: '<div><slot /><slot name="footer" /></div>' } } } })
  await w.vm.$nextTick()
  return { w, state: (w.vm as any).$.setupState }
}

it('打开即显示有没有实际执行的重要性（不等预检）', async () => {
  const { w, state } = await openRendered()
  get.mockResolvedValueOnce({ data: { targets: structuredClone(planTargets), materiality: { performance: null } } })
  await state.load()
  await w.vm.$nextTick()
  expect(state.materialityLoaded).toBe(true)
  expect(w.find('[data-testid="batch-materiality"]').text()).toContain('未录实际执行的重要性')
  get.mockResolvedValueOnce({ data: { targets: structuredClone(planTargets), materiality: { performance: 19411.48 } } })
  await state.load()
  await w.vm.$nextTick()
  expect(w.find('[data-testid="batch-materiality"]').text()).toContain('19,411.48')
  state.samplingMode = 'uniform'
  await w.vm.$nextTick()
  expect(w.find('[data-testid="batch-materiality"]').exists()).toBe(false)
  w.unmount()
})

it('旧接口不带重要性时不提示', async () => {
  const { w, state } = await openRendered()
  get.mockResolvedValueOnce({ data: { targets: structuredClone(planTargets) } })
  await state.load()
  expect(state.materialityLoaded).toBe(false)
  expect(w.find('[data-testid="batch-materiality"]').exists()).toBe(false)
  w.unmount()
})

it('全部表风险：写到已选的每张表（逐表仍可改），作废已有预检，选择框回到逐表设置', async () => {
  const { w, state } = await openWithPlans()
  state.track(previewOf(['D2-a', 'I2-13-rows', 'K1-a']), false)
  state.applyBulkRisk('high')
  expect(['D2-a', 'I2-13-rows', 'K1-a'].map(id => state.drafts[id].risk)).toEqual(['high', 'high', 'high'])
  expect(state.staleItems.sort()).toEqual(['D2-a', 'I2-13-rows'])  // K1 原本就是 high，没变
  expect(state.bulkRisk).toBe('')
  state.onPlanChange('D2-a', { ...state.drafts['D2-a'], risk: 'low' })
  expect(state.drafts['D2-a'].risk).toBe('low')
  post.mockResolvedValueOnce({ data: previewOf(['D2-a']) })
  await state.run()
  expect(bodyTargets().map(t => t.plan.risk)).toEqual(['low', 'high', 'high'])
  w.unmount()
})

it('全部表风险跳过穿行测试表', async () => {
  const { w, state } = await openDialog()
  const walk = { ...planTargets[0], item_id: 'D4-14', wp_code: 'D4', rule: { kind: 'walkthrough', label: '穿行测试' } }
  get.mockResolvedValueOnce({ data: { targets: [structuredClone(planTargets[0]), walk] } })
  await state.load()
  state.onSelect(state.targets)
  const before = state.drafts['D4-14'].risk
  state.applyBulkRisk('low')
  expect(state.drafts['D2-a'].risk).toBe('low')
  expect(state.drafts['D4-14'].risk).toBe(before)
  expect(state.receipt).toBe('已把 1 张表的风险设为低')
  w.unmount()
})
