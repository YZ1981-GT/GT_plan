import type { Ref } from 'vue'
import { api } from '@/services/apiProxy'
import { consolidation as P_consol, consolNoteSections as P_cn } from '@/services/apiPaths'
import type { ConsolReportEnvelope, ConsolReportMode } from '@/services/consolidationApi'
import {
  reportCacheKey as makeReportCacheKey,
  noteCacheKey as makeNoteCacheKey,
  clearEntityCache as clearScopedEntityCache,
} from '@/components/consolidation/composables/consolCacheKeys'
import { createConsolRequestGuard, isAborted } from '@/components/consolidation/composables/consolRequestGuard'

interface ReportState {
  loading: Ref<boolean>
  error: Ref<string>
  rows: Ref<any[]>
  operationId: Ref<string | null>
  operationRevision: Ref<number | null>
  runId: Ref<string | null>
  rowDigest: Ref<string | null>
  notice: Ref<string>
  /** 正式结果已过期（仍可查看、不能导出 / 签字）；null = 未过期或不是正式结果 */
  stale?: Ref<ConsolReportStale | null>
  /** 当前正式结果是否企业树根节点（中间层节点不开放合并底稿导出与签字） */
  isRoot?: Ref<boolean>
}

export interface ConsolReportStale {
  reason: string
  at: string | null
}

interface ReportMeta {
  stale: ConsolReportStale | null
  isRoot: boolean
  notice: string
}

interface NoteTreeState {
  loading: Ref<boolean>
  error: Ref<string>
  tree: Ref<any[]>
}

interface LoaderOptions {
  projectId: () => string
  year: () => number | null
  nodeKey: () => string
  isStandalone: () => boolean
  /** 当前节点能否看正式结果：根节点与中间层汇总节点（spec consol-five-feature-closure R2） */
  isPublishableReportNode: () => boolean
  reportType: () => string
  reportTemplateType: () => string
  reportMode: Ref<ConsolReportMode>
  report: ReportState
  loadReportComments: (sheetKey: string) => void
  noteTemplateType: () => string
  note: NoteTreeState
}

interface ReportRequest {
  projectId: string
  year: number
  nodeKey: string
  reportType: string
  templateType: string
  mode: ConsolReportMode
  runId: string | null
}

interface NoteTreeRequest {
  projectId: string
  year: number | null
  nodeKey: string
  templateType: string
}

export function useConsolContentLoaders(options: LoaderOptions) {
  const reportCache = new Map<string, any[]>()
  // 缓存命中时恢复过期标记与提示（只缓存行会让过期结果从缓存读出后看起来像未过期）
  const reportMeta = new Map<string, ReportMeta>()
  const noteCache = new Map<string, any[]>()

  const reportGuard = createConsolRequestGuard(() => ({
    projectId: options.projectId(),
    year: options.year(),
    nodeKey: options.nodeKey(),
    reportType: options.reportType(),
    templateType: options.reportTemplateType(),
    mode: options.reportMode.value,
  }))
  const noteGuard = createConsolRequestGuard(() => ({
    projectId: options.projectId(),
    year: options.year(),
    nodeKey: options.nodeKey(),
    templateType: options.noteTemplateType(),
  }))

  function reportKey(request: ReportRequest): string {
    const base = makeReportCacheKey(
      request.projectId, request.year, request.nodeKey,
      request.reportType, request.templateType,
    )
    return `${base}|${request.mode}|${request.runId || 'latest'}`
  }

  function noteKey(request: NoteTreeRequest): string {
    return makeNoteCacheKey(
      request.projectId, request.year, request.nodeKey, request.templateType,
    )
  }

  function resetPublishedRun(): void {
    options.report.operationId.value = null
    options.report.operationRevision.value = null
    options.report.runId.value = null
    options.report.rowDigest.value = null
    if (options.report.stale) options.report.stale.value = null
    if (options.report.isRoot) options.report.isRoot.value = true
  }

  function applyMeta(meta: ReportMeta | undefined): void {
    if (options.report.stale) options.report.stale.value = meta?.stale ?? null
    if (options.report.isRoot) options.report.isRoot.value = meta?.isRoot ?? true
    if (meta) options.report.notice.value = meta.notice
  }

  async function loadReport(forceRefresh = false): Promise<void> {
    const year = options.year()
    if (!year || options.isStandalone()) {
      reportGuard.abort()
      options.report.loading.value = false
      return
    }
    const mode: ConsolReportMode = options.isPublishableReportNode()
      ? options.reportMode.value
      : 'preview'
    if (options.reportMode.value !== mode) options.reportMode.value = mode
    if (forceRefresh && mode === 'published') resetPublishedRun()
    const request: ReportRequest = {
      projectId: options.projectId(), year, nodeKey: options.nodeKey(),
      reportType: options.reportType(), templateType: options.reportTemplateType(),
      mode, runId: options.report.runId.value,
    }
    const cacheKey = reportKey(request)
    if (!forceRefresh && reportCache.has(cacheKey)) {
      reportGuard.abort()
      options.report.rows.value = reportCache.get(cacheKey)!
      applyMeta(reportMeta.get(cacheKey))
      options.report.loading.value = false
      options.report.error.value = ''
      return
    }
    const ticket = reportGuard.startRequest()
    options.report.loading.value = true
    options.report.error.value = ''
    try {
      const params: Record<string, string | number> = {
        report_type: request.reportType,
        node_key: request.nodeKey,
        mode: request.mode,
      }
      if (request.mode === 'published' && request.runId) params.report_run_id = request.runId
      const envelope = await api.get(
        P_consol.reports.list(request.projectId, request.year),
        { params, signal: ticket.signal },
      ) as ConsolReportEnvelope
      if (reportGuard.isStale(ticket)) return
      const rows = Array.isArray(envelope?.rows) ? envelope.rows : []
      const responseRunId = envelope?.report_run_id || null
      options.report.rows.value = rows
      options.report.operationId.value = envelope?.operation_id || null
      options.report.operationRevision.value = envelope?.operation_revision ?? null
      options.report.runId.value = responseRunId
      options.report.rowDigest.value = envelope?.row_digest || null
      const meta: ReportMeta = {
        stale: envelope?.stale
          ? { reason: envelope.stale_reason || '正式结果已过期', at: envelope.stale_at || null }
          : null,
        isRoot: envelope?.is_root ?? true,
        notice: envelope?.notice || '',
      }
      applyMeta(meta)
      reportCache.set(reportKey({ ...request, runId: responseRunId }), rows)
      reportMeta.set(reportKey({ ...request, runId: responseRunId }), meta)
      options.loadReportComments(`report_${request.reportType}`)
    } catch (error: any) {
      if (reportGuard.isStale(ticket) || isAborted(error)) return
      const status = error?.response?.status
      const detail = error?.response?.data?.detail
      const message = detail?.message || detail || error?.message || '合并报表读取失败'
      if (status === 404) {
        options.report.rows.value = []
        reportCache.delete(cacheKey)
      }
      options.report.error.value = message
      if (status === 409 && request.mode === 'published') {
        resetPublishedRun()
        options.report.notice.value = message || '尚无正式结果，可切换到“实时预览”查看当前计算值'
      }
    } finally {
      if (!reportGuard.isStale(ticket)) options.report.loading.value = false
    }
  }

  async function loadNoteTree(forceRefresh = false): Promise<void> {
    const request: NoteTreeRequest = {
      projectId: options.projectId(), year: options.year(),
      nodeKey: options.nodeKey(), templateType: options.noteTemplateType(),
    }
    const cacheKey = noteKey(request)
    if (!forceRefresh && noteCache.has(cacheKey)) {
      noteGuard.abort()
      options.note.tree.value = noteCache.get(cacheKey)!
      options.note.loading.value = false
      options.note.error.value = ''
      return
    }
    const ticket = noteGuard.startRequest()
    options.note.loading.value = true
    options.note.error.value = ''
    try {
      const data = await api.get(P_cn.list(request.templateType), {
        validateStatus: (status: number) => status < 600,
        signal: ticket.signal,
      })
      if (noteGuard.isStale(ticket)) return
      const groups = Array.isArray(data) ? data : (data ?? [])
      const tree = Array.isArray(groups) ? groups.map((group: any) => ({
        label: `${group.parent_seq}. ${group.label}`,
        parent_seq: group.parent_seq,
        table_count: group.table_count,
        children: (group.children || []).map((child: any) => ({
          section_id: child.section_id,
          label: child.title,
          title: child.title,
          seq: child.seq,
          // 对应的单体附注章节 / 表：选中数据节点时右侧单体附注据此联动
          standalone: child.standalone ?? null,
        })),
      })) : []
      options.note.tree.value = tree
      noteCache.set(cacheKey, tree)
    } catch (error: any) {
      if (noteGuard.isStale(ticket) || isAborted(error)) return
      options.note.error.value = error?.message || '合并附注目录读取失败'
    } finally {
      if (!noteGuard.isStale(ticket)) options.note.loading.value = false
    }
  }

  function clearAll(): void {
    reportGuard.abort()
    noteGuard.abort()
    reportCache.clear()
    reportMeta.clear()
    noteCache.clear()
  }

  function resetScope(): void {
    clearAll()
    options.report.rows.value = []
    options.reportMode.value = 'published'
    resetPublishedRun()
    options.report.notice.value = ''
    options.note.tree.value = []
  }

  function clearEntity(nodeKey: string, types?: string[]): void {
    clearScopedEntityCache(
      reportCache, noteCache,
      options.projectId(), options.year(), nodeKey, types,
    )
  }

  /** 只清报表缓存（子企业数据变化后正式结果过期；附注目录不受影响、也不打断正在读的附注）。 */
  function clearReports(): void {
    reportCache.clear()
    reportMeta.clear()
  }

  return {
    loadReport,
    loadNoteTree,
    clearAll,
    clearReports,
    resetScope,
    clearEntity,
    abortReport: reportGuard.abort,
    abortNoteTree: noteGuard.abort,
  }
}
