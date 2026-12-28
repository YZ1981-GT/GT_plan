import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'

const mocks = vi.hoisted(() => ({
  handlers: new Map<string, (data: any, event?: string) => void>(),
  close: vi.fn(),
  get: vi.fn(),
  success: vi.fn(),
  warning: vi.fn(),
  error: vi.fn(),
  emit: vi.fn(),
}))

vi.mock('@/services/apiProxy', () => ({ api: { get: mocks.get } }))
vi.mock('@/services/sse/projectEventStream', () => ({
  subscribeProjectEvent: (_projectId: string, event: string, handler: any) => {
    mocks.handlers.set(event, handler)
    return { close: mocks.close }
  },
}))
vi.mock('element-plus', () => ({
  ElMessage: { success: mocks.success, warning: mocks.warning, error: mocks.error },
}))
vi.mock('@/utils/eventBus', () => ({ eventBus: { emit: mocks.emit } }))

import { useConsolRefreshTracking, type RefreshContext } from '../composables/useConsolRefreshTracking'

const context: RefreshContext = {
  projectId: 'p1', year: 2025, nodeKey: 'root:consol', sectionId: '五-1',
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.handlers.clear()
})

describe('useConsolRefreshTracking 完成编排', () => {
  it('轮询与推送给出相同的全量回执，下一次刷新及离开后清空', async () => {
    vi.useFakeTimers()
    const tracking = useConsolRefreshTracking({
      loadGroupTree: async () => true, reloadReportView: vi.fn(), reloadNoteForRefresh: vi.fn(),
      captureRefreshContext: () => context, getActiveTab: () => 'trial', isContextCurrent: () => true,
    })
    const result = {
      steps_completed: ['tree', 'worksheet', 'trial', 'reconcile', 'report', 'notes'],
      duration_ms: 233344, nodes_refreshed: 10, reconciliation: { is_reconciled: true, diff_count: 0 },
    }
    try {
      mocks.get.mockResolvedValueOnce({ status: 'completed', result, steps_completed: result.steps_completed })
      tracking.start('poll', context)
      await vi.advanceTimersByTimeAsync(3000)
      const summary = '全量刷新完成 · 6/6 步 · 10 个节点 · 对账无差异 · 耗时 3 分 53 秒'
      expect(tracking.receipt.value?.summary).toBe(summary)
      tracking.start('push', context)
      expect(tracking.receipt.value).toBeNull()
      mocks.handlers.get('consol.refresh.completed')?.({ job_id: 'push', ...result }, 'consol.refresh.completed')
      expect(tracking.receipt.value?.summary).toBe(summary)
      tracking.stop()
      expect(tracking.receipt.value).toBeNull()
    } finally {
      tracking.stop()
      vi.useRealTimers()
    }
  })

  it('部分失败和跳过按步骤列出，缺少对账不视为无差异', async () => {
    const tracking = useConsolRefreshTracking({
      loadGroupTree: async () => true, reloadReportView: vi.fn(), reloadNoteForRefresh: vi.fn(),
      captureRefreshContext: () => context, getActiveTab: () => 'trial', isContextCurrent: () => true,
    })
    tracking.start('partial', context)
    mocks.handlers.get('consol.refresh.completed')?.({
      job_id: 'partial', operation_status: 'partial', steps_completed: ['tree', 'worksheet', 'trial', 'report'],
      steps_skipped: ['notes'], errors: [{ step: 'reconcile', error: '缺少数据' }],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(tracking.receipt.value?.summary).toContain('全量刷新部分完成 · 4/6 步')
    expect(tracking.receipt.value?.summary).not.toContain('无差异')
    expect(tracking.receipt.value?.details).toContain('核对合并结果：失败（缺少数据）')
    expect(tracking.receipt.value?.details).toContain('刷新合并附注：已跳过')
    expect(mocks.success).not.toHaveBeenCalled()
  })

  it('先提交企业树，再按 fresh 节点等候报表，最后重读附注', async () => {
    const order: string[] = []
    const tracking = useConsolRefreshTracking({
      loadGroupTree: vi.fn(async () => { order.push('tree'); return true }),
      reloadReportView: vi.fn(async () => { order.push('report') }),
      reloadNoteForRefresh: vi.fn(async () => { order.push('note'); return { status: 'done' } }),
      captureRefreshContext: () => context,
      getActiveTab: () => 'consol_report',
      isContextCurrent: () => true,
      onSettled: () => { order.push('settled') },
    })
    tracking.start('job-1', context)
    mocks.handlers.get('consol.refresh.completed')?.({
      job_id: 'job-1', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()

    expect(order).toEqual(['tree', 'report', 'note', 'settled'])
    expect(tracking.state.tree).toBe('done')
    expect(tracking.state.note).toBe('done')
  })

  it('企业树未提交时跳过附注重读并释放外层 loading', async () => {
    const reloadNote = vi.fn()
    const onSettled = vi.fn()
    const tracking = useConsolRefreshTracking({
      loadGroupTree: vi.fn(async () => false),
      reloadReportView: vi.fn(),
      reloadNoteForRefresh: reloadNote,
      captureRefreshContext: () => context,
      getActiveTab: () => 'consol_note',
      isContextCurrent: () => true,
      onSettled,
    })
    tracking.start('tree-cancelled', context)
    mocks.handlers.get('consol.refresh.completed')?.({
      job_id: 'tree-cancelled', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(reloadNote).not.toHaveBeenCalled()
    expect(tracking.state.tree).toBe('failed')
    expect(tracking.state.note).toBe('skipped')
    expect(onSettled).toHaveBeenCalledOnce()
  })

  it('fresh 树回根时用新 nodeKey 恢复原章节', async () => {
    const reloadNote = vi.fn(async () => ({ status: 'done' }))
    const freshContext: RefreshContext = {
      ...context,
      nodeKey: 'root:consol',
      sectionId: '',
      navigationEpoch: 3,
    }
    const originalContext: RefreshContext = {
      ...context,
      nodeKey: 'deleted:consol',
      navigationEpoch: 3,
    }
    const tracking = useConsolRefreshTracking({
      loadGroupTree: vi.fn(async () => true),
      reloadReportView: vi.fn(),
      reloadNoteForRefresh: reloadNote,
      captureRefreshContext: () => freshContext,
      getActiveTab: () => 'consol_note',
      isContextCurrent: () => true,
    })
    tracking.start('root-fallback-job', originalContext)
    mocks.handlers.get('consol.refresh.completed')?.({
      job_id: 'root-fallback-job', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(reloadNote).toHaveBeenCalledWith(expect.objectContaining({
      nodeKey: 'root:consol',
      sectionId: '五-1',
      navigationEpoch: 3,
    }))
  })

  it('树提交使上下文失效时仍释放当前 generation 的外层 loading', async () => {
    let current = true
    const onSettled = vi.fn()
    const tracking = useConsolRefreshTracking({
      loadGroupTree: vi.fn(async () => { current = false; return true }),
      reloadReportView: vi.fn(),
      reloadNoteForRefresh: vi.fn(),
      captureRefreshContext: () => context,
      getActiveTab: () => 'consol_report',
      isContextCurrent: () => current,
      onSettled,
    })
    tracking.start('year-changed', context)
    mocks.handlers.get('consol.refresh.completed')?.({
      job_id: 'year-changed', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(onSettled).toHaveBeenCalledOnce()
  })

  it('旧 generation 的 SSE 晚到不能结算或关闭新任务', async () => {
    const loadTree = vi.fn(async () => true)
    const tracking = useConsolRefreshTracking({
      loadGroupTree: loadTree,
      reloadReportView: vi.fn(),
      reloadNoteForRefresh: vi.fn(async () => ({ status: 'done' })),
      captureRefreshContext: () => context,
      getActiveTab: () => 'consol_report',
      isContextCurrent: () => true,
    })
    tracking.start('old-job', context)
    const oldHandler = mocks.handlers.get('consol.refresh.completed')!
    tracking.start('new-job', context)
    const newHandler = mocks.handlers.get('consol.refresh.completed')!
    loadTree.mockClear()

    oldHandler({
      job_id: 'old-job', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(loadTree).not.toHaveBeenCalled()
    expect(tracking.state.tree).toBe('pending')

    newHandler({
      job_id: 'new-job', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(loadTree).toHaveBeenCalledOnce()
    expect(tracking.state.tree).toBe('done')
  })

  it('scope 已变化时终态在任何状态或树副作用前返回', async () => {
    const loadTree = vi.fn(async () => true)
    const tracking = useConsolRefreshTracking({
      loadGroupTree: loadTree,
      reloadReportView: vi.fn(),
      reloadNoteForRefresh: vi.fn(),
      captureRefreshContext: () => context,
      getActiveTab: () => 'consol_report',
      isContextCurrent: () => false,
    })
    tracking.start('job-stale', context)
    mocks.handlers.get('consol.refresh.completed')?.({
      job_id: 'job-stale', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(loadTree).not.toHaveBeenCalled()
    expect(tracking.state.tree).toBe('pending')
    expect(mocks.success).not.toHaveBeenCalled()
  })

  it('没有 SSE 事件时，轮询显示排队、当前步骤和实际完成步数', async () => {
    vi.useFakeTimers()
    const tracking = useConsolRefreshTracking({
      loadGroupTree: vi.fn(), reloadReportView: vi.fn(), reloadNoteForRefresh: vi.fn(),
      captureRefreshContext: () => context, getActiveTab: () => 'consol_report',
      isContextCurrent: () => true,
    })
    try {
      mocks.get.mockResolvedValueOnce({ status: 'queued', total_steps: 6 })
        .mockResolvedValueOnce({ status: 'running', current_step: 'report', current_node: '集团',
          total_steps: 6, steps_completed: ['tree', 'worksheet', 'trial'], steps_skipped: ['reconcile'] })
      tracking.start('poll-only', context)
      await vi.advanceTimersByTimeAsync(3000)
      expect(tracking.progress).toMatchObject({ visible: true, step: '等待执行', current: 0, total: 6 })
      await vi.advanceTimersByTimeAsync(3000)
      expect(tracking.progress).toMatchObject({ visible: true, step: '生成合并报表', current: 3, total: 6, node: '集团' })
    } finally {
      tracking.stop()
      vi.useRealTimers()
    }
  })

  it('轮询耗尽形成失败终态并释放外层 loading', async () => {
    vi.useFakeTimers()
    try {
      mocks.get.mockResolvedValue({ status: 'running' })
      const onSettled = vi.fn()
      const tracking = useConsolRefreshTracking({
        loadGroupTree: vi.fn(),
        reloadReportView: vi.fn(),
        reloadNoteForRefresh: vi.fn(),
        captureRefreshContext: () => context,
        getActiveTab: () => 'consol_report',
        isContextCurrent: () => true,
        onSettled,
      })
      tracking.start('timeout-job', context)
      for (let i = 0; i < 120; i++) {
        await vi.advanceTimersByTimeAsync(3000)
      }
      expect(tracking.state.tree).toBe('failed')
      expect(tracking.state.treeReason).toContain('超时')
      expect(onSettled).toHaveBeenCalledOnce()
    } finally {
      vi.useRealTimers()
    }
  })

  it('stop 后旧 scope 完成事件不再刷新当前页面', async () => {
    const loadTree = vi.fn(async () => true)
    const tracking = useConsolRefreshTracking({
      loadGroupTree: loadTree,
      reloadReportView: vi.fn(),
      reloadNoteForRefresh: vi.fn(),
      captureRefreshContext: () => context,
      getActiveTab: () => 'consol_report',
      isContextCurrent: () => false,
    })
    tracking.start('job-2', context)
    tracking.stop()
    mocks.handlers.get('consol.refresh.completed')?.({
      job_id: 'job-2', project_id: 'p1', year: 2025,
      steps_completed: ['tree', 'notes'], steps_skipped: [], errors: [],
    }, 'consol.refresh.completed')
    await flushPromises()
    expect(loadTree).not.toHaveBeenCalled()
  })
})
