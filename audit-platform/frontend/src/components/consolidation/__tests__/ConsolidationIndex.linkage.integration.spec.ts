import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'

const mocks = vi.hoisted(() => ({
  route: { params: { projectId: 'p1' }, query: { year: '2025' } } as any,
  apiGet: vi.fn(),
  apiPost: vi.fn(),
  refreshStart: vi.fn(),
  runTransition: vi.fn(),
  workspaceDirty: { value: false },
  getTree: vi.fn(),
  getPushStatus: vi.fn(),
  noteClick: vi.fn(),
  messageSuccess: vi.fn(),
  messageWarning: vi.fn(),
  closeSse: vi.fn(),
  component: (name: string) => ({ default: { name, render: () => null } }),
}))

vi.mock('vue-router', () => ({
  useRoute: () => mocks.route,
  useRouter: () => ({ push: vi.fn(), currentRoute: { value: { path: '/projects/p1/consolidation', query: {} } } }),
  onBeforeRouteLeave: vi.fn(),
  onBeforeRouteUpdate: vi.fn(),
}))
vi.mock('element-plus', () => ({
  ElMessage: {
    success: mocks.messageSuccess,
    warning: mocks.messageWarning,
    error: vi.fn(),
    info: vi.fn(),
  },
  ElNotification: vi.fn(),
}))
vi.mock('@/services/apiProxy', () => ({
  api: {
    get: (...args: any[]) => mocks.apiGet(...args),
    post: (...args: any[]) => mocks.apiPost(...args),
  },
}))
vi.mock('@/services/consolidationApi', () => ({
  getWorksheetTree: (...args: any[]) => mocks.getTree(...args),
  getConsolPushStatus: (...args: any[]) => mocks.getPushStatus(...args),
  pushConsolidation: vi.fn(),
  createConsolArtifact: vi.fn(),
  consolArtifactDownloadUrl: vi.fn(),
}))
vi.mock('@/services/sse/projectEventStream', () => ({
  subscribeProjectEvent: () => ({ close: mocks.closeSse }),
}))
vi.mock('@/components/consolidation/composables/useConsolWorkspaceGuard', async () => {
  const { reactive, ref } = await import('vue')
  return {
    provideConsolWorkspaceGuard: () => ({
      state: reactive({}),
      hasDirty: mocks.workspaceDirty,
      hasPendingSave: ref(false),
      confirmTransition: vi.fn().mockResolvedValue(true),
      runTransition: (...args: any[]) => mocks.runTransition(...args),
      cancelPending: vi.fn(),
      decide: vi.fn(),
    }),
  }
})
vi.mock('@/components/consolidation/composables/useConsolWorkspaceAccess', async () => {
  const { ref } = await import('vue')
  return { useConsolWorkspaceAccess: () => ({ readonlyReason: ref(''), refreshLockStatus: vi.fn() }) }
})
vi.mock('@/composables/useNavigationStack', () => ({ useNavigationStack: () => ({ push: vi.fn() }) }))
vi.mock('@/composables/useProjectEvents', () => ({ useProjectEvents: () => ({ onAnyEvent: vi.fn() }) }))
vi.mock('@/components/consolidation/composables/useConsolRefreshTracking', async () => {
  const { reactive } = await import('vue')
  return {
    useConsolRefreshTracking: () => ({
      state: reactive({ report: 'idle', note: 'idle', noteReason: '' }),
      progress: reactive({ visible: false, total: 0, current: 0, step: '' }),
      start: mocks.refreshStart,
      stop: vi.fn(),
    }),
  }
})
vi.mock('@/composables/useCellSelection', async () => {
  const { reactive, ref } = await import('vue')
  return {
    useCellSelection: () => ({
      selectedCells: ref<any[]>([]),
      contextMenu: reactive({ visible: false, x: 0, y: 0, itemName: '', rowData: null }),
      setupTableDrag: vi.fn(), followTables: vi.fn(), selectionStats: () => ({}),
      closeContextMenu: vi.fn(), copySelectedValues: vi.fn(), cellClassName: () => '',
      selectCell: vi.fn(), kernelActive: () => false, isCellSelected: () => false,
      openContextMenu: vi.fn(), sumSelectedValues: () => 0,
    }),
  }
})
vi.mock('@/composables/useCellComments', () => ({
  useCellComments: () => ({ getComment: () => null, commentCellClass: () => '', loadComments: vi.fn() }),
}))
vi.mock('@/composables/useTableSearch', () => ({ useTableSearch: () => ({}) }))
vi.mock('@/stores/displayPrefs', () => ({
  useDisplayPrefsStore: () => ({ unitSuffix: '元', fontConfig: { tableFont: '12px' }, fmt: (value: unknown) => String(value ?? '') }),
}))
vi.mock('@/components/consolidation/composables/useConsolReportAddress', () => ({
  useConsolReportAddress: () => ({
    accountForRow: () => null,
    accountIndexRef: () => null,
    resolveAccountJump: vi.fn().mockResolvedValue({ found: false, jumpRoute: null }),
  }),
}))
vi.mock('@/views/composables/useReportColumns', async () => {
  const { ref } = await import('vue')
  return {
    useReportColumns: () => ({
      eqColumns: ref([]), eqTotalCols: ref([]), equitySpanMethod: vi.fn(),
      eqRowClassName: vi.fn(), eqCellVal: vi.fn(),
    }),
  }
})

vi.mock('@/components/consolidation/worksheets/ConsolWorksheetTabs.vue', () => mocks.component('ConsolWorksheetTabs'))
vi.mock('@/components/wizard/ConsolScopeConfigDialog.vue', () => mocks.component('ConsolScopeConfigDialog'))
vi.mock('@/components/consolidation/ConsolTrialBalanceTab.vue', () => mocks.component('ConsolTrialBalanceTab'))
vi.mock('@/components/consolidation/ConsolReportBreakdownView.vue', () => mocks.component('ConsolReportBreakdownView'))
vi.mock('@/components/consolidation/ConsolReadinessBar.vue', () => mocks.component('ConsolReadinessBar'))
vi.mock('@/components/consolidation/ConsolSnapshotPanel.vue', () => mocks.component('ConsolSnapshotPanel'))
vi.mock('@/components/common/PlatformJobProgress.vue', () => mocks.component('PlatformJobProgress'))
vi.mock('@/components/consolidation/OrgNode.vue', () => mocks.component('OrgNode'))
vi.mock('@/components/consolidation/ConsolElimNodePanel.vue', () => mocks.component('ConsolElimNodePanel'))
vi.mock('@/components/consolidation/ConsolNodeContextBar.vue', () => mocks.component('ConsolNodeContextBar'))
vi.mock('@/components/consolidation/ConsolEntityStandalonePanel.vue', () => mocks.component('ConsolEntityStandalonePanel'))
vi.mock('@/components/consolidation/ConsolWorkspaceGuardDialog.vue', () => mocks.component('ConsolWorkspaceGuardDialog'))
vi.mock('@/components/consolidation/ConsolTreeConflictDialog.vue', () => mocks.component('ConsolTreeConflictDialog'))
vi.mock('@/components/consolidation/ConsolNoteTab.vue', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    default: defineComponent({
      name: 'ConsolNoteTab',
      setup(_props, { expose }) {
        expose({
          onNoteNodeClick: mocks.noteClick,
          selectedNoteSection: { section_id: '五-1', title: '货币资金' },
        })
        return () => h('div', { 'data-testid': 'note-tab-stub' })
      },
    }),
  }
})

import { ElNotification } from 'element-plus'
import { eventBus } from '@/utils/eventBus'
import ConsolidationIndex from '@/views/ConsolidationIndex.vue'

const child = (key = 'child:consol') => ({
  node_key: key, company_code: 'C', company_name: '子企业', display_name: '子企业（合并）',
  kind: 'aggregate', role: 'consol', project_id: null, children: [],
}) as any
const root = (children = [child()]) => ({
  node_key: 'root:consol', company_code: 'G', company_name: '测试集团', display_name: '测试集团（合并）',
  kind: 'aggregate', role: 'consol', project_id: 'p1', children,
}) as any

function deferred<T = any>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

function reportCalls() {
  return mocks.apiGet.mock.calls.filter(([url]) => String(url).includes('/reports/'))
}

async function mountIndex() {
  const wrapper = shallowMount(ConsolidationIndex, {
    global: {
      directives: { loading: {} },
      stubs: {
        Teleport: true,
        ConsolNoteTab: false,
        'el-tabs': { template: '<div><slot /></div>', props: ['modelValue'] },
        'el-tab-pane': { template: '<div><slot /></div>' },
        'el-table': { template: '<div />' },
        'el-table-column': { template: '<div />' },
        'el-button': true,
        'el-alert': true,
        'el-link': true,
        'el-tag': true,
        'el-tooltip': true,
        'el-empty': true,
        'el-tree': true,
        'el-descriptions': true,
        'el-descriptions-item': true,
        'el-radio-group': true,
        'el-radio-button': true,
        'el-switch': true,
        'el-dialog': true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.runTransition.mockImplementation(async (_message: string, action: () => unknown) => {
    await action()
    return true
  })
  mocks.route.params.projectId = 'p1'
  mocks.workspaceDirty.value = false
  mocks.route.query.year = '2025'
  mocks.getTree.mockResolvedValue({ tree: root(), year: 2025, mode: 'subsidiary', diagnostics: [] })
  mocks.apiPost.mockResolvedValue({})
  mocks.getPushStatus.mockResolvedValue({ is_stale: false, stale_rows: 0, last_run: null })
  mocks.apiGet.mockImplementation((url: string) => {
    if (url.includes('/api/projects/')) return Promise.resolve({
      id: 'p1', client_name: '测试集团', audit_year: 2025,
      report_scope: 'consolidated', template_type: 'soe',
    })
    if (url.includes('/reports/')) return Promise.resolve({ rows: [{ row_code: 'A', row_name: '资产' }], report_run_id: null })
    if (url.includes('/consol-note-sections/')) return Promise.resolve([])
    return Promise.resolve({})
  })
  mocks.noteClick.mockResolvedValue({ status: 'done' })
})

describe('ConsolidationIndex 真实挂载联动', () => {
  it('中栏查看报表一次请求同时使用目标节点和目标 reportType', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'report', reportType: 'income_statement', standard: 'soe' })
    await flushPromises()
    mocks.apiGet.mockClear()

    eventBus.emit('consol-tree-select', {
      nodeKey: 'child:consol', companyCode: 'C', label: '子企业',
      isReport: true, reportType: 'balance_sheet',
    })
    await flushPromises()

    expect(reportCalls()).toHaveLength(1)
    expect(reportCalls()[0][1].params).toEqual(expect.objectContaining({
      node_key: 'child:consol', report_type: 'balance_sheet',
    }))
    wrapper.unmount()
  })

  it('refresh-all 完成后出现未保存修改时跳过持久化附注重读', async () => {
    const wrapper = await mountIndex()
    mocks.workspaceDirty.value = true
    const result = await (wrapper.vm as any).reloadNoteForRefresh({
      projectId: 'p1', year: 2025, nodeKey: 'root:consol', sectionId: '五-1', navigationEpoch: 0,
    })
    expect(result).toEqual(expect.objectContaining({ status: 'skipped' }))
    expect(result.reason).toContain('未保存修改')
    expect(mocks.noteClick).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('中栏重新读取在未保存协调取消时不提交新节点', async () => {
    const wrapper = await mountIndex()
    mocks.runTransition.mockResolvedValueOnce(false)
    await (wrapper.vm as any).onConsolRefreshEntity({
      nodeKey: 'child:consol', companyCode: 'C', companyName: '子企业', types: ['notes'],
    })
    expect((wrapper.vm as any).currentEntityNodeKey).toBe('root:consol')
    expect(mocks.noteClick).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('并发树最新请求失败时保留上次成功树的就绪状态', async () => {
    const wrapper = await mountIndex()
    const oldResponse = deferred()
    mocks.getTree.mockReturnValueOnce(oldResponse.promise).mockRejectedValueOnce(new Error('latest failed'))
    const oldLoad = (wrapper.vm as any).refreshGroupTree()
    await (wrapper.vm as any).refreshGroupTree()
    oldResponse.resolve({ tree: { ...root([]), display_name: '迟到旧树' }, year: 2025, mode: 'none', diagnostics: [] })
    await oldLoad
    expect((wrapper.vm as any).groupTreeLoaded).toBe(true)
    expect((wrapper.vm as any).groupTree[0].display_name).toContain('测试集团')
    wrapper.unmount()
  })

  it('refresh-all POST 等待期间树年度变化会释放按钮', async () => {
    const wrapper = await mountIndex()
    const pending = deferred()
    mocks.apiPost.mockReturnValueOnce(pending.promise)
    const submitting = (wrapper.vm as any).onRefreshAll()
    await flushPromises()
    ;(wrapper.vm as any).treeYear = 2026
    pending.resolve({ job_id: 'stale-year', project_id: 'p1', year: 2025 })
    await submitting
    expect((wrapper.vm as any).refreshAllLoading).toBe(false)
    wrapper.unmount()
  })

  it('推送成功但企业树刷新失败时不宣称当前视图已刷新', async () => {
    const wrapper = await mountIndex()
    mocks.getTree.mockRejectedValueOnce(new Error('tree down'))
    mocks.messageSuccess.mockClear()
    await (wrapper.vm as any).onConsolPushEvent(
      { project_id: 'p1', year: 2025, status: 'succeeded' },
      'consol.pushed',
    )
    expect(mocks.messageWarning).toHaveBeenCalledWith(expect.stringContaining('当前视图未刷新'))
    expect(mocks.messageSuccess).not.toHaveBeenCalledWith('合并推送完成，当前视图已刷新')
    wrapper.unmount()
  })

  it('子企业数据变化推送：清报表缓存并重读当前报表（原先开着的页面一直显示缓存的正式结果）', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'report', reportType: 'balance_sheet', standard: 'soe' })
    await flushPromises()
    ;(wrapper.vm as any).activeTab = 'consol_report'
    await flushPromises()
    // 同一视图再读一次走缓存，不发请求
    await (wrapper.vm as any).reloadConsolReportView()
    await flushPromises()
    mocks.apiGet.mockClear()
    mocks.getPushStatus.mockClear()

    await (wrapper.vm as any).onConsolPushEvent({ project_id: 'p1', year: 2025 }, 'consol.push_stale')
    await flushPromises()
    expect(mocks.getPushStatus).toHaveBeenCalledTimes(1)
    expect(reportCalls()).toHaveLength(1)

    // 别的项目的推送不处理
    mocks.apiGet.mockClear()
    await (wrapper.vm as any).onConsolPushEvent({ project_id: 'other', year: 2025 }, 'consol.push_stale')
    await flushPromises()
    expect(reportCalls()).toHaveLength(0)

    // 推送到达时不在报表页：之后回到报表页不能再读缓存的旧结果
    ;(wrapper.vm as any).activeTab = 'consol_note'
    await flushPromises()
    await (wrapper.vm as any).onConsolPushEvent({ project_id: 'p1', year: 2025 }, 'consol.push_stale')
    await flushPromises()
    mocks.apiGet.mockClear()
    await (wrapper.vm as any).reloadConsolReportView()
    await flushPromises()
    expect(reportCalls()).toHaveLength(1)
    wrapper.unmount()
  })

  it('完整推送失败后仅附注刷新成功不清横幅；仅附注刷新失败不拉起横幅', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'note', sectionId: '五-1', title: '货币资金', standard: 'soe' })
    await flushPromises()
    const fullFailed = { id: 'full', status: 'failed', is_full_run: true }
    const notesOk = { id: 'notes', status: 'succeeded', is_full_run: false, requested_actions: ['notes'] }
    mocks.getPushStatus.mockResolvedValue({ is_stale: false, stale_rows: 0, last_run: fullFailed, last_full_run: fullFailed })
    await (wrapper.vm as any).onConsolPushEvent(
      { project_id: 'p1', year: 2025, status: 'failed', is_full_run: true, warnings: ['报表公式错误'] },
      'consol.push_failed',
    )
    expect((wrapper.vm as any).consolPushFailure).toBe('报表公式错误')

    mocks.getPushStatus.mockResolvedValue({ is_stale: false, stale_rows: 0, last_run: notesOk, last_full_run: fullFailed })
    mocks.messageSuccess.mockClear()
    await (wrapper.vm as any).onConsolPushEvent(
      { project_id: 'p1', year: 2025, status: 'succeeded', is_full_run: false, requested_actions: ['notes'] },
      'consol.pushed',
    )
    expect((wrapper.vm as any).consolPushFailure).toBe('报表公式错误')
    expect(mocks.messageSuccess).toHaveBeenCalledWith('合并附注刷新完成，当前视图已刷新')

    ;(wrapper.vm as any).consolPushFailure = ''
    mocks.getPushStatus.mockRejectedValueOnce(new Error('status down')) // 横幅只由事件本身决定
    await (wrapper.vm as any).onConsolPushEvent(
      { project_id: 'p1', year: 2025, status: 'failed', is_full_run: false, warnings: ['附注公式错误'] },
      'consol.push_failed',
    )
    expect((wrapper.vm as any).consolPushFailure).toBe('')
    expect(vi.mocked(ElNotification)).toHaveBeenLastCalledWith(expect.objectContaining({
      title: '合并附注刷新失败', message: '附注公式错误', type: 'error',
    }))
    wrapper.unmount()
  })

  it('树删除当前节点时用户取消未保存协调，保留旧树和旧节点', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-tree-select', { nodeKey: 'child:consol', companyCode: 'C', label: '子企业' })
    await flushPromises()
    mocks.runTransition.mockResolvedValueOnce(false)
    mocks.getTree.mockResolvedValueOnce({ tree: root([]), year: 2025, mode: 'none', diagnostics: [] })

    expect(await (wrapper.vm as any).refreshGroupTree()).toBeUndefined()
    expect((wrapper.vm as any).currentEntityNodeKey).toBe('child:consol')
    expect((wrapper.vm as any).groupTree[0].children).toHaveLength(1)
    expect(mocks.runTransition).toHaveBeenLastCalledWith(
      expect.stringContaining('请先处理未保存修改'),
      expect.any(Function),
    )
    wrapper.unmount()
  })

  it('树读取失败保留上次成功树和当前节点', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-tree-select', { nodeKey: 'child:consol', companyCode: 'C', label: '子企业' })
    await flushPromises()
    mocks.getTree.mockRejectedValueOnce(new Error('network'))
    await (wrapper.vm as any).refreshGroupTree()
    expect((wrapper.vm as any).currentEntityNodeKey).toBe('child:consol')
    expect((wrapper.vm as any).groupTree[0].children).toHaveLength(1)
    wrapper.unmount()
  })

  it('树刷新删除当前节点时原子回根；同 key 保留时采用 fresh 对象', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-tree-select', { nodeKey: 'child:consol', companyCode: 'C', label: '子企业' })
    await flushPromises()

    mocks.getTree.mockResolvedValueOnce({ tree: root([]), year: 2025, mode: 'none', diagnostics: [] })
    await (wrapper.vm as any).refreshGroupTree()
    expect((wrapper.vm as any).currentEntityNodeKey).toBe('root:consol')

    const fresh = child('root:consol')
    fresh.display_name = '测试集团（新对象）'
    mocks.getTree.mockResolvedValueOnce({ tree: fresh, year: 2025, mode: 'none', diagnostics: [] })
    await (wrapper.vm as any).refreshGroupTree()
    expect((wrapper.vm as any).currentNode.display_name).toBe('测试集团（新对象）')
    wrapper.unmount()
  })

  it('树删除当前节点回根后恢复同一附注章节', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'note', sectionId: '五-1', title: '货币资金', standard: 'soe' })
    eventBus.emit('consol-tree-select', { nodeKey: 'child:consol', companyCode: 'C', label: '子企业' })
    await flushPromises()
    mocks.noteClick.mockClear()

    mocks.getTree.mockResolvedValueOnce({ tree: root([]), year: 2025, mode: 'none', diagnostics: [] })
    await (wrapper.vm as any).refreshGroupTree()
    expect((wrapper.vm as any).currentEntityNodeKey).toBe('root:consol')
    expect(mocks.noteClick).toHaveBeenCalledOnce()
    expect(mocks.noteClick).toHaveBeenCalledWith({ section_id: '五-1', title: '货币资金' })
    wrapper.unmount()
  })

  it('并发树刷新只提交最新响应，旧响应晚到不能覆盖', async () => {
    const wrapper = await mountIndex()
    const oldResponse = deferred(), latestResponse = deferred()
    mocks.getTree
      .mockReturnValueOnce(oldResponse.promise)
      .mockReturnValueOnce(latestResponse.promise)

    const oldLoad = (wrapper.vm as any).refreshGroupTree()
    const latestLoad = (wrapper.vm as any).refreshGroupTree()
    const latestRoot = root([])
    latestRoot.display_name = '最新企业树'
    oldResponse.resolve({ tree: { ...root([]), display_name: '迟到旧树' }, year: 2025, mode: 'none', diagnostics: [] })
    await oldLoad
    expect((wrapper.vm as any).treeRefreshing).toBe(true)

    latestResponse.resolve({ tree: latestRoot, year: 2025, mode: 'none', diagnostics: [] })
    await latestLoad
    expect((wrapper.vm as any).treeRefreshing).toBe(false)
    expect((wrapper.vm as any).currentNode.display_name).toBe('最新企业树')
    wrapper.unmount()
  })

  it('树请求期间的新节点选择优先，迟到树响应不回放旧节点', async () => {
    const wrapper = await mountIndex()
    const pendingTree = deferred()
    mocks.getTree.mockReturnValueOnce(pendingTree.promise)
    const refreshing = (wrapper.vm as any).refreshGroupTree()
    await flushPromises()

    eventBus.emit('consol-tree-select', { nodeKey: 'child:consol', companyCode: 'C', label: '子企业' })
    await flushPromises()
    expect((wrapper.vm as any).currentEntityNodeKey).toBe('child:consol')
    pendingTree.resolve({ tree: root([child()]), year: 2025, mode: 'subsidiary', diagnostics: [] })
    await refreshing
    expect((wrapper.vm as any).currentEntityNodeKey).toBe('child:consol')
    wrapper.unmount()
  })

  it('切回已缓存报表会取消旧请求并立即接管 loading', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'report', reportType: 'balance_sheet', standard: 'soe' })
    await flushPromises()

    const pending = deferred(), seenSignals: AbortSignal[] = []
    mocks.apiGet.mockImplementation((url: string, options?: any) => {
      if (url.includes('/api/projects/')) return Promise.resolve({
        id: 'p1', client_name: '测试集团', audit_year: 2025,
        report_scope: 'consolidated', template_type: 'soe',
      })
      if (url.includes('/reports/')) {
        if (options?.params?.report_type === 'income_statement') {
          seenSignals.push(options.signal)
          return pending.promise
        }
        return Promise.resolve({ rows: [{ row_code: 'A', row_name: '资产' }], report_run_id: null })
      }
      return Promise.resolve([])
    })
    eventBus.emit('consol-catalog-select', { type: 'report', reportType: 'income_statement', standard: 'soe' })
    await flushPromises()
    expect((wrapper.vm as any).consolReportLoading).toBe(true)

    eventBus.emit('consol-catalog-select', { type: 'report', reportType: 'balance_sheet', standard: 'soe' })
    await flushPromises()
    expect(seenSignals[0].aborted).toBe(true)
    expect((wrapper.vm as any).consolReportLoading).toBe(false)
    pending.resolve({ rows: [{ row_code: 'I', row_name: '收入' }] })
    await flushPromises()
    expect((wrapper.vm as any).consolReportType).toBe('balance_sheet')
    wrapper.unmount()
  })

  it('refresh-all POST 返回前切项目，不启动旧项目追踪', async () => {
    const wrapper = await mountIndex()
    const oldPost = deferred()
    mocks.apiPost.mockReturnValueOnce(oldPost.promise)
    const submitting = (wrapper.vm as any).onRefreshAll()
    await flushPromises()

    mocks.route.params.projectId = 'p2'
    mocks.apiGet.mockImplementation((url: string) => {
      if (url.includes('/api/projects/')) return Promise.resolve({
        id: 'p2', client_name: '新集团', audit_year: 2025,
        report_scope: 'consolidated', template_type: 'soe',
      })
      return Promise.resolve([])
    })
    mocks.getTree.mockResolvedValueOnce({ tree: { ...root([]), project_id: 'p2' }, year: 2025, mode: 'none', diagnostics: [] })
    await (wrapper.vm as any).reloadRouteScope()
    oldPost.resolve({ job_id: 'old-job', project_id: 'p1', year: 2025 })
    await submitting
    expect(mocks.refreshStart).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('项目 scope 重置使旧 push-status 响应失效', async () => {
    const wrapper = await mountIndex()
    const oldStatus = deferred()
    mocks.getPushStatus.mockReturnValueOnce(oldStatus.promise)
    const loadingOld = (wrapper.vm as any).loadConsolPushStatus()

    mocks.route.params.projectId = 'p2'
    mocks.apiGet.mockImplementation((url: string) => {
      if (url.includes('/api/projects/')) return Promise.resolve({
        id: 'p2', client_name: '新集团', audit_year: 2025,
        report_scope: 'consolidated', template_type: 'soe',
      })
      return Promise.resolve([])
    })
    mocks.getTree.mockResolvedValueOnce({ tree: { ...root([]), project_id: 'p2' }, year: 2025, mode: 'none', diagnostics: [] })
    await (wrapper.vm as any).reloadRouteScope()
    oldStatus.resolve({ is_stale: true, stale_rows: 99, last_run: { status: 'failed' } })
    await loadingOld
    expect((wrapper.vm as any).consolPushStatus).toBeNull()
    wrapper.unmount()
  })

  it('合并推送成功在附注页同时重读目录和当前章节', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'note', sectionId: '五-1', title: '货币资金', standard: 'soe' })
    await flushPromises()
    mocks.noteClick.mockClear()

    await (wrapper.vm as any).onConsolPushEvent(
      { project_id: 'p1', year: 2025, status: 'succeeded' },
      'consol.pushed',
    )
    expect(mocks.noteClick).toHaveBeenCalledOnce()
    expect(mocks.noteClick).toHaveBeenCalledWith({ section_id: '五-1', title: '货币资金' })
    wrapper.unmount()
  })

  it('推送刷新目录期间用户切章节，旧快照不覆盖新导航', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'note', sectionId: '五-1', title: '货币资金', standard: 'soe' })
    await flushPromises()
    mocks.noteClick.mockClear()
    const noteTree = deferred()
    mocks.apiGet.mockImplementation((url: string) => {
      if (url.includes('/consol-note-sections/')) return noteTree.promise
      if (url.includes('/api/projects/')) return Promise.resolve({
        id: 'p1', client_name: '测试集团', audit_year: 2025,
        report_scope: 'consolidated', template_type: 'soe',
      })
      return Promise.resolve({})
    })
    const pushed = (wrapper.vm as any).onConsolPushEvent(
      { project_id: 'p1', year: 2025, status: 'succeeded' },
      'consol.pushed',
    )
    await flushPromises()
    eventBus.emit('consol-catalog-select', { type: 'note', sectionId: '五-2', title: '应收账款', standard: 'soe' })
    await flushPromises()
    noteTree.resolve([])
    await pushed
    expect(mocks.noteClick).toHaveBeenCalledTimes(1)
    expect(mocks.noteClick).toHaveBeenCalledWith({ section_id: '五-2', title: '应收账款' })
    wrapper.unmount()
  })

  it('一次 catalog 附注点击只调用一次子页导航', async () => {
    const wrapper = await mountIndex()
    eventBus.emit('consol-catalog-select', { type: 'note', sectionId: '五-1', title: '货币资金', standard: 'soe' })
    await flushPromises()
    expect(mocks.noteClick).toHaveBeenCalledTimes(1)
    expect(mocks.noteClick).toHaveBeenCalledWith({ section_id: '五-1', title: '货币资金' })
    wrapper.unmount()
  })
})
