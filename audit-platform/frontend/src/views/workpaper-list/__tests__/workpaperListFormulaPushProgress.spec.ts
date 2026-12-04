/**
 * 底稿管理页「⚡ 刷新全部公式」：后台任务进度就地显示。
 *
 * 原先拿到 job_id 就丢掉、只提示「请在公式管理中查看实时进度」，而公式管理的推送页只显示它自己发起的任务
 * （且要先选中一份底稿），用户无处看这次的进度。
 */
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { computed, defineComponent, h, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createMockContext } from '@/composables/useWorkpaperListContext'

const { mockPost, mockGet, mockGetWpIndex } = vi.hoisted(() => ({ mockPost: vi.fn(), mockGet: vi.fn(), mockGetWpIndex: vi.fn() }))
const project = reactive({
  projectId: 'test-proj', year: 2025, yearStatus: 'ready', projectStatus: 'execution',
  currentProjectContext: { projectId: 'test-proj', projectName: '某项目_2025' },
  clientName: '某项目_2025',
})

vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ role: 'admin', user: { id: 'u1', role: 'admin', username: 'test' }, token: 't' }),
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { projectId: 'test-proj' }, query: {} }),
  useRouter: () => ({ replace: vi.fn().mockResolvedValue(undefined), push: vi.fn() }),
}))
vi.mock('@/composables/useAuditContext', () => ({ useAuditContext: () => ({ onContextChange: vi.fn() }) }))
vi.mock('@/stores/project', () => ({ useProjectStore: () => project }))
vi.mock('@/composables/usePermissionMatrix', () => ({
  usePermissionMatrix: () => ({
    can: () => true, whyCannot: () => null, currentRole: computed(() => 'admin'),
    allowedOperations: computed(() => new Set()), canRole: () => true,
  }),
}))
vi.mock('@/stores/roleContext', () => ({ useRoleContextStore: () => ({ canEditInProject: true }) }))
vi.mock('@/services/workpaperApi', () => ({
  listWorkpapers: vi.fn().mockResolvedValue([]),
  getWpIndex: mockGetWpIndex,
  startWorkpaperPackExport: vi.fn(),
  getWorkpaperPackExportStatus: vi.fn(() => new Promise(() => {})),
  downloadWorkpaper: vi.fn(),
}))
vi.mock('@/services/commonApi', () => ({ listUsers: vi.fn().mockResolvedValue([]) }))
vi.mock('@/services/apiProxy', () => ({ api: { post: mockPost, get: mockGet, put: vi.fn().mockResolvedValue({}) } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: vi.fn() }))
vi.mock('@/utils/eventBus', () => ({ eventBus: { on: vi.fn(), off: vi.fn(), emit: vi.fn() } }))
vi.mock('@/views/workpaper-list/WorkpaperWorkbenchView.vue', () => ({
  __esModule: true,
  default: defineComponent({ name: 'WorkpaperWorkbenchView', setup: () => () => h('div') }),
}))

// 进度组件按真实 props / emits 形状替身：断言页面把 job_id 交给它、并响应它的终态事件
const ProgressStub = defineComponent({
  name: 'PlatformJobProgress',
  props: { projectId: String, jobId: String, title: String },
  emits: ['update:jobId', 'completed', 'failed'],
  setup: (props) => () => h('div', { class: 'progress-stub' }, `${props.title}:${props.jobId}`),
})

import WorkpaperList from '@/views/WorkpaperList.vue'

function mountList() {
  createMockContext({ viewMode: ref('workbench'), wpIndex: ref([]), wpList: ref([]), loading: ref(false) })
  const plain = { template: '<div><slot /><slot name="actions" /><slot name="left" /><slot name="right" /></div>' }
  return mount(WorkpaperList, {
    global: {
      stubs: {
        PlatformJobProgress: ProgressStub,
        WorkpaperBoardView: true, WorkpaperLifecycleView: true, WorkpaperDependencyGraph: true, WorkpaperDelegationMatrix: true,
        GtPageHeader: plain, GtToolbar: plain, ArchivedBanner: true, ConsolLockedBanner: true, BatchActionBar: true,
        BatchAssignDialog: true, UnifiedImportDialog: true, WpImportDialog: true, WpBatchExportDialog: true, WpBulkDialog: true,
        WpTemplateCopyDialog: true, GenerationPlanDialog: true, GtCustomWpBatchDialog: true, ExportProgressBar: true,
        ElRadioGroup: plain, ElRadioButton: true, ElButton: plain, ElInput: true, ElSelect: plain, ElOption: true,
        ElProgress: true, ElPagination: true, ElDropdown: plain, ElDropdownMenu: plain, ElDropdownItem: plain,
        ElIcon: plain, ElTooltip: plain, ElAlert: true, ElTag: plain, ElBadge: plain,
      },
    },
  })
}

describe('刷新全部公式：进度就地显示', () => {
  beforeEach(() => {
    mockPost.mockReset()
    mockGet.mockReset().mockResolvedValue({ job: null })
    mockGetWpIndex.mockReset().mockResolvedValue([])
  })
  function track<T extends { mockRestore: () => void }>(s: T): T { spies.push(s); return s }
  // 只还原本文件建的 ElMessage spy；vi.restoreAllMocks 会把 vi.mock 工厂里的桩（listWorkpapers 等）一起清掉
  const spies: Array<{ mockRestore: () => void }> = []
  afterEach(() => { spies.splice(0).forEach((s) => s.mockRestore()) })

  test('提交后把 job_id 交给进度组件；完成后进度消失、提示结果并重读列表', async () => {
    mockPost.mockResolvedValue({ accepted: true, job_id: 'job-42' })
    const info = track(vi.spyOn(ElMessage, 'info').mockImplementation(() => ({ close: vi.fn() }) as any))
    const success = track(vi.spyOn(ElMessage, 'success').mockImplementation(() => ({ close: vi.fn() }) as any))
    const wrapper = mountList()
    await flushPromises()
    expect(wrapper.findComponent(ProgressStub).exists()).toBe(false)

    await (wrapper.vm as any).onFormulaRefreshAll()
    await flushPromises()
    expect(mockPost).toHaveBeenCalledWith('/api/projects/test-proj/formula-push/run',
      expect.objectContaining({ year: 2025, dry_run: false, async_mode: true }))
    const progress = wrapper.findComponent(ProgressStub)
    expect(progress.props('jobId')).toBe('job-42')
    expect(progress.props('projectId')).toBe('test-proj')
    expect(String(info.mock.calls[0][0])).not.toContain('公式管理')

    const before = mockGetWpIndex.mock.calls.length
    progress.vm.$emit('completed', { status: 'succeeded', result_ref: { summary: { written_count: 12, kept_count: 3 } } })
    await flushPromises()
    expect(wrapper.findComponent(ProgressStub).exists()).toBe(false)
    expect(String(success.mock.calls.at(-1)?.[0])).toContain('写入 12 项，保留 3 项')
    expect(mockGetWpIndex.mock.calls.length).toBeGreaterThan(before)
    wrapper.unmount()
  })

  test('失败：进度消失并显示后端原因', async () => {
    mockPost.mockResolvedValue({ accepted: true, job_id: 'job-9' })
    track(vi.spyOn(ElMessage, 'info').mockImplementation(() => ({ close: vi.fn() }) as any))
    const error = track(vi.spyOn(ElMessage, 'error').mockImplementation(() => ({ close: vi.fn() }) as any))
    const wrapper = mountList()
    await flushPromises()
    await (wrapper.vm as any).onFormulaRefreshAll()
    await flushPromises()
    wrapper.findComponent(ProgressStub).vm.$emit('failed', { status: 'failed', error_message: '试算表为空' })
    await flushPromises()
    expect(wrapper.findComponent(ProgressStub).exists()).toBe(false)
    expect(error).toHaveBeenCalledWith('试算表为空')
    wrapper.unmount()
  })

  test('刷新页面后：查到本人进行中的推送任务就恢复进度条；没有则不显示', async () => {
    mockGet.mockResolvedValue({ job: { job_id: 'job-running', status: 'running' } })
    const wrapper = mountList()
    await flushPromises()
    expect(mockGet).toHaveBeenCalledWith('/api/projects/test-proj/formula-push/active-job', expect.anything())
    expect(wrapper.findComponent(ProgressStub).props('jobId')).toBe('job-running')
    wrapper.unmount()

    mockGet.mockResolvedValue({ job: null })
    const none = mountList()
    await flushPromises()
    expect(none.findComponent(ProgressStub).exists()).toBe(false)
    none.unmount()
  })

  test('查询失败不影响页面（不显示进度、不报错）', async () => {
    mockGet.mockRejectedValue(new Error('500'))
    const wrapper = mountList()
    await flushPromises()
    expect(wrapper.findComponent(ProgressStub).exists()).toBe(false)
    wrapper.unmount()
  })

  test('后端没接受（无 job_id）不显示进度', async () => {
    mockPost.mockResolvedValue({ accepted: false })
    const wrapper = mountList()
    await flushPromises()
    await (wrapper.vm as any).onFormulaRefreshAll()
    await flushPromises()
    expect(wrapper.findComponent(ProgressStub).exists()).toBe(false)
    wrapper.unmount()
  })
})
