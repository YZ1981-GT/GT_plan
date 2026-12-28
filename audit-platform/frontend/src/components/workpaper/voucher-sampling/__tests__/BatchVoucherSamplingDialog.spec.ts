import { shallowMount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import BatchVoucherSamplingDialog from '../BatchVoucherSamplingDialog.vue'

const { post, success, warning, confirm } = vi.hoisted(() => ({ post: vi.fn(), success: vi.fn(), warning: vi.fn(), confirm: vi.fn() }))
const { get, subscribe, cancel, retry } = vi.hoisted(() => ({ get: vi.fn(), subscribe: vi.fn(), cancel: vi.fn(), retry: vi.fn() }))
const { push } = vi.hoisted(() => ({ push: vi.fn() }))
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
  get.mockResolvedValue({ data: { targets: [] } })
})

async function openDialog() {
  const w = shallowMount(BatchVoucherSamplingDialog, { props: { modelValue: true, projectId: 'p' }, global: { directives: { loading: {} }, stubs: { ElDialog: true, ElTable: true, ElOption: true, ElSelect: true, ElInputNumber: true, ElRadio: true, ElRadioGroup: true, ElTableColumn: true, ElProgress: true, ElButton: true } } })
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
  expect(push).toHaveBeenCalledWith('/projects/p/mapping')
  state.goFix(state.targets[2].actions[0])
  expect(push).toHaveBeenCalledWith('/projects/p/ledger-import')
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
