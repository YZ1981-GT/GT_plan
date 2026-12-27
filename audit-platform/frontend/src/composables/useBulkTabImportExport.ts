/**
 * useBulkTabImportExport — 项目级底稿批量 Tab 导入导出 composable
 *
 * Spec: .kiro/specs/workpaper-bulk-tab-import-export/
 * Task: 6.4
 * Requirements: 5.1, 5.2, 5.3
 *
 * 职责：
 * - 封装 5 个后端端点（走 http/axios 带 Authorization，不用原生 fetch）：
 *   - POST /api/projects/{project_id}/bulk-tab/export-templates — 导出全部模板 ZIP
 *   - POST /api/projects/{project_id}/bulk-tab/export-data      — 导出全部数据 ZIP
 *   - POST /api/projects/{project_id}/bulk-tab/import            — 上传 ZIP（multipart），返回 ImportReport
 *   - POST /api/projects/{project_id}/bulk-tab/import/rollback   — 回滚
 *   - GET  /api/projects/{project_id}/bulk-tab/progress/{task_id} — SSE 进度
 *
 * - ZIP 下载：responseType: 'blob' + URL.createObjectURL + <a> click
 * - ZIP 上传：FormData with File
 * - SSE 进度：复用 @/utils/sse 的 createSSE（fetch + ReadableStream，Authorization header）
 * - 中文文件名：从 Content-Disposition 解析 RFC5987 编码
 * - loading / error 状态管理
 *
 * 工程铁律：
 * - 必须用 http (axios) 不能用原生 fetch（Authorization header → 401）
 * - SSE 例外：进度订阅用 @/utils/sse createSSE（内部 fetch + Authorization header）
 */
import { ref, computed, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import http, { type GtRequestConfig } from '@/utils/http'
import { newUuid } from '@/utils/uuid'
import { createSSE, type SSEConnection } from '@/utils/sse'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 导入报告中每个 sheet 的状态（与后端 bulk_import_service.SheetStatus 对齐） */
export type SheetImportStatus =
  | 'success'
  | 'partial'
  | 'failed'
  | 'missing'
  | 'unlisted'
  | 'blocked_by_status'
  | 'conflict_rejected'
  | 'skipped'
  /** 与导出时一致：未写库（回填没动过的表不覆盖库中数据） */
  | 'unchanged'

/** 导入报告中单个 sheet 的结果 */
export interface SheetReportItem {
  sheet_code: string
  status: SheetImportStatus
  rows?: number
  warnings?: string[]
  reason?: string
  errors?: string[]
}

/** 快照记录 */
export interface SnapshotEntry {
  wp_id: string
  snapshot_id: string
}

/** 导入报告汇总（后端只回显 count>0 的键，故除已知外均可选） */
export interface ImportReportSummary {
  success?: number
  partial?: number
  failed?: number
  blocked?: number
  missing?: number
  unlisted?: number
  conflict_rejected?: number
  skipped?: number
  unchanged?: number
}

/** 完整导入报告 */
export interface ImportReport {
  import_id: string
  strategy: string
  dry_run: boolean
  snapshots: SnapshotEntry[]
  sheets: SheetReportItem[]
  summary: ImportReportSummary
  /** 失败回滚标记（all-or-nothing 策略触发） */
  rolled_back?: boolean
}

/** 冲突策略 */
export type ConflictStrategy = 'overwrite' | 'fill-empty' | 'reject'

/** 导入选项 */
export interface BulkImportOptions {
  dryRun?: boolean
  strategy?: ConflictStrategy
  /** 循环多选（仅记录，导入范围以 ZIP manifest 为准） */
  cycles?: string[]
}

/** SSE 进度事件数据 */
export interface BulkProgressEvent {
  task_id?: string
  type?: 'progress' | 'complete' | 'error'
  current: number
  total: number
  message?: string
  status?: 'running' | 'completed' | 'failed'
  error?: string
}

// ─── API 路径 ────────────────────────────────────────────────────────────────

function buildPaths(projectId: string) {
  const base = `/api/projects/${projectId}/bulk-tab`
  return {
    exportTemplates: `${base}/export-templates`,
    exportData: `${base}/export-data`,
    import: `${base}/import`,
    importAsync: `${base}/import/async`,
    importResult: (taskId: string) => `${base}/import/${taskId}/result`,
    importCancel: (taskId: string) => `${base}/import/${taskId}/cancel`,
    rollback: `${base}/import/rollback`,
    progress: (taskId: string) => `${base}/progress/${taskId}`,
  }
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

/**
 * 从 Content-Disposition 解析文件名（支持 RFC5987 编码的中文名）
 */
function parseFilename(contentDisposition: string | undefined | null, fallback: string): string {
  if (!contentDisposition) return fallback

  // 优先匹配 filename*=UTF-8''xxx（RFC5987）
  const rfc5987Match = contentDisposition.match(/filename\*=UTF-8''(.+?)(?:;|$)/i)
  if (rfc5987Match?.[1]) {
    try {
      return decodeURIComponent(rfc5987Match[1])
    } catch {
      // 解码失败用 fallback
    }
  }

  // 兜底 filename="xxx"
  const plainMatch = contentDisposition.match(/filename="?(.+?)"?(?:;|$)/)
  if (plainMatch?.[1]) return plainMatch[1]

  return fallback
}

/**
 * 下载 Blob 为文件（URL.createObjectURL + <a> click）
 */
function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

/**
 * blob 下载失败时的错误提取：错误体同样是 Blob（responseType: 'blob'），
 * 同步的 `extractError` 读不到里面的 `{code, message}`，只能拿到 axios 的英文
 * `Request failed with status code …`。这里先解析 blob 里的中文原因（如「密码保护不可用」），
 * 解析不到再退回同步版。
 */
async function extractBlobError(err: unknown, fallback: string): Promise<string> {
  // 两个导出请求带 `_silent`（见下），拦截器不再为它们弹超时 / 断网提示 ⇒ 这里补中文原因。
  // 加 `_silent` 的理由：① 4xx 拦截器会用同一句再弹一次，与 composable 的提示重复；
  // ② 5xx 拦截器会把整次导出（超时 5 分钟）自动重跑两遍 —— 加密不可用、零 Tab、
  // 密码违规这类确定性错误重跑毫无意义，只是让用户多等十分钟。
  const e = err as { code?: string; response?: { data?: unknown } }
  if (e?.code === 'ECONNABORTED') {
    return '导出超时（已等待 5 分钟）。请缩小导出范围（减少循环）或稍后重试。'
  }
  if (!e?.response && typeof navigator !== 'undefined' && navigator.onLine === false) {
    return '网络已断开，导出未完成。恢复网络后请重试。'
  }

  const data = e?.response?.data
  if (data instanceof Blob) {
    try {
      const parsed = JSON.parse(await data.text())
      const detail = parsed?.detail ?? parsed?.message
      if (typeof detail === 'string' && detail) return detail
    } catch {
      // 非 JSON 错误体（网关 HTML 等）：不把原始字节甩给用户
    }
    return fallback
  }
  return extractError(err, fallback)
}

/**
 * 从 axios 错误提取 detail 信息
 */
function extractError(err: unknown, fallback: string): string {
  const e = err as {
    response?: { data?: { detail?: unknown; message?: unknown } }
    message?: string
  }
  const detail = e?.response?.data?.detail ?? e?.response?.data?.message
  if (typeof detail === 'string') return detail
  if (e?.message) return e.message
  return fallback
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useBulkTabImportExport(projectId: Ref<string>) {
  const loading = ref(false)
  const error = ref<string | null>(null)
  const downloadProgress = ref(0)
  let sseConnection: SSEConnection | null = null

  /** 当前是否正在执行操作 */
  const busy = computed(() => loading.value)

  // ─── 导出模板 ZIP ───────────────────────────────────────────────────────

  /**
   * 导出全部模板 ZIP
   * POST /api/projects/{project_id}/bulk-tab/export-templates
   * @param cycles 可选循环筛选（如 ['D'] 或 ['D','K']），空则导出全部
   * @param password ZIP 密码保护（可选）。🔴 对话框对模板导出同样显示密码框，
   *   漏传即「设了密码却拿到明文 ZIP」（后端 ExportTemplatesRequest 早已支持该字段）
   */
  async function exportTemplates(cycles?: string[], password?: string): Promise<void> {
    loading.value = true
    error.value = null
    downloadProgress.value = 0
    try {
      const paths = buildPaths(projectId.value)
      const config: GtRequestConfig = {
        responseType: 'blob',
        // 错误提示单一出口（Req 8.6）：不与全局拦截器重复弹、5xx 不自动重跑
        _silent: true,
        timeout: 300000,  // 5 min timeout for large exports
        onDownloadProgress: (evt: any) => {
          if (evt.total) {
            downloadProgress.value = Math.round((evt.loaded / evt.total) * 100)
          }
        },
      }
      const response = await http.post(
        paths.exportTemplates,
        { cycles: cycles || null, password: password || null },
        config,
      )
      const contentDisposition = response.headers?.['content-disposition'] as string | undefined
      const filename = parseFilename(contentDisposition, '底稿批量模板.zip')
      downloadBlob(response.data as Blob, filename)
      ElMessage.success('模板 ZIP 已导出')
    } catch (e: unknown) {
      const msg = await extractBlobError(e, '导出模板失败')
      error.value = msg
      ElMessage.error(msg)
      throw e
    } finally {
      loading.value = false
      downloadProgress.value = 0
    }
  }

  // ─── 导出数据 ZIP ──────────────────────────────────────────────────────

  /**
   * 导出全部数据 ZIP
   * POST /api/projects/{project_id}/bulk-tab/export-data
   * @param cycles 可选循环筛选
   * @param onlyWithData 仅导出有数据的 Tab（跳过空表）
   * @param incremental 增量导出（跳过未变更 Tab）
   * @param password ZIP 密码保护（可选）
   */
  async function exportData(
    cycles?: string[],
    onlyWithData?: boolean,
    incremental?: boolean,
    password?: string,
  ): Promise<void> {
    loading.value = true
    error.value = null
    downloadProgress.value = 0
    try {
      const paths = buildPaths(projectId.value)
      const config: GtRequestConfig = {
        responseType: 'blob',
        // 错误提示单一出口（Req 8.6）：不与全局拦截器重复弹、5xx 不自动重跑
        _silent: true,
        timeout: 300000,  // 5 min timeout for large exports
        onDownloadProgress: (evt: any) => {
          if (evt.total) {
            downloadProgress.value = Math.round((evt.loaded / evt.total) * 100)
          }
        },
      }
      const response = await http.post(
        paths.exportData,
        {
          cycles: cycles || null,
          only_with_data: onlyWithData ?? false,
          incremental: incremental ?? false,
          password: password || null,
        },
        config,
      )
      const contentDisposition = response.headers?.['content-disposition'] as string | undefined
      const filename = parseFilename(contentDisposition, '底稿批量数据.zip')
      downloadBlob(response.data as Blob, filename)
      ElMessage.success('数据 ZIP 已导出')
    } catch (e: unknown) {
      const msg = await extractBlobError(e, '导出数据失败')
      error.value = msg
      ElMessage.error(msg)
      throw e
    } finally {
      loading.value = false
      downloadProgress.value = 0
    }
  }

  // ─── 导入 ZIP（含 DryRun）──────────────────────────────────────────────

  /**
   * 导入 ZIP（正式或 DryRun 预检）
   * POST /api/projects/{project_id}/bulk-tab/import (multipart/form-data)
   * @param file 上传的 ZIP 文件
   * @param options dryRun / strategy
   */
  async function importData(
    file: File,
    options: BulkImportOptions = {},
  ): Promise<ImportReport | null> {
    loading.value = true
    error.value = null
    try {
      const paths = buildPaths(projectId.value)
      const formData = new FormData()
      formData.append('file', file)
      // 后端用 FastAPI Form(...) 读取，必须放 multipart 表单体（放 query 无法命中）
      formData.append('dry_run', String(options.dryRun ?? false))
      formData.append('strategy', options.strategy ?? 'overwrite')
      if (options.cycles && options.cycles.length > 0) {
        formData.append('cycles', JSON.stringify(options.cycles))
      }

      const response = await http.post(paths.import, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      const data = (response.data?.data ?? response.data) as ImportReport

      if (options.dryRun) {
        ElMessage.info('预检完成，请查看报告')
      } else {
        const s = data.summary
        const unchanged = s.unchanged ? `，未修改跳过 ${s.unchanged}` : ''
        ElMessage.success(
          `导入完成：成功 ${s.success ?? 0}，部分 ${s.partial ?? 0}，失败 ${s.failed ?? 0}${unchanged}`,
        )
      }
      return data
    } catch (e: unknown) {
      const msg = extractError(e, '导入失败')
      error.value = msg
      ElMessage.error(msg)
      return null
    } finally {
      loading.value = false
    }
  }

  async function startImportData(
    file: File,
    options: BulkImportOptions = {},
  ): Promise<string | null> {
    loading.value = true
    error.value = null
    try {
      const paths = buildPaths(projectId.value)
      const formData = new FormData()
      formData.append('file', file)
      formData.append('strategy', options.strategy ?? 'overwrite')
      formData.append('all_or_nothing', 'false')
      const response = await http.post(paths.importAsync, formData, {
        headers: {
          'Content-Type': 'multipart/form-data',
          'Idempotency-Key': newUuid(),
        },
      })
      const data = response.data?.data ?? response.data
      const taskId = String(data?.task_id ?? '').trim()
      if (!taskId) throw new Error('后端未返回任务 ID')
      ElMessage.info('导入任务已提交，可在进度条中查看处理状态')
      return taskId
    } catch (e: unknown) {
      const msg = extractError(e, '导入任务提交失败')
      error.value = msg
      ElMessage.error(msg)
      return null
    } finally {
      loading.value = false
    }
  }

  async function getImportResult(taskId: string): Promise<ImportReport | null> {
    try {
      const paths = buildPaths(projectId.value)
      const response = await http.get(paths.importResult(taskId), {
        _background: true,
        _silent: true,
      } as any)
      const data = response.data?.data ?? response.data
      return data?.status === 'complete' ? data.report as ImportReport : null
    } catch {
      return null
    }
  }

  async function cancelImport(taskId: string): Promise<boolean> {
    try {
      const paths = buildPaths(projectId.value)
      await http.post(paths.importCancel(taskId), undefined, { _silent: true } as any)
      ElMessage.info('已请求取消导入')
      return true
    } catch (e: unknown) {
      ElMessage.error(extractError(e, '取消导入失败'))
      return false
    }
  }

  // ─── 回滚 ─────────────────────────────────────────────────────────────

  /**
   * 回滚导入
   * POST /api/projects/{project_id}/bulk-tab/import/rollback
   * @param importId 导入 ID
   * @param snapshots 快照列表（来自 ImportReport.snapshots）
   */
  async function rollback(importId: string, snapshots: SnapshotEntry[]): Promise<boolean> {
    loading.value = true
    error.value = null
    try {
      const paths = buildPaths(projectId.value)
      await http.post(paths.rollback, {
        import_id: importId,
        snapshots,
      })
      ElMessage.success('回滚成功，数据已恢复到导入前状态')
      return true
    } catch (e: unknown) {
      const msg = extractError(e, '回滚失败')
      error.value = msg
      ElMessage.error(msg)
      return false
    } finally {
      loading.value = false
    }
  }

  // ─── SSE 进度订阅 ─────────────────────────────────────────────────────

  /**
   * 订阅异步任务进度（SSE）
   * GET /api/projects/{project_id}/bulk-tab/progress/{task_id}
   *
   * 使用 @/utils/sse createSSE（fetch + ReadableStream + Authorization header）
   * @param taskId 异步任务 ID
   * @param onProgress 进度回调
   * @returns cleanup 函数，组件卸载时调用
   */
  function subscribeProgress(
    taskId: string,
    onProgress: (data: BulkProgressEvent) => void,
  ): () => void {
    // 关闭已有连接
    if (sseConnection) {
      sseConnection.close()
      sseConnection = null
    }

    const paths = buildPaths(projectId.value)
    const sseUrl = paths.progress(taskId)

    sseConnection = createSSE(sseUrl, { maxRetries: 3, retryInterval: 2000 })

    sseConnection.onMessage((data: unknown) => {
      if (data && typeof data === 'object') {
        onProgress(data as BulkProgressEvent)
      }
    })

    sseConnection.onError(() => {
      // SSE 断开，createSSE 内部有自动重连逻辑
    })

    // 返回 cleanup 函数
    return () => {
      if (sseConnection) {
        sseConnection.close()
        sseConnection = null
      }
    }
  }

  /**
   * 关闭 SSE 连接（组件卸载时调用）
   */
  function closeProgress(): void {
    if (sseConnection) {
      sseConnection.close()
      sseConnection = null
    }
  }

  return {
    // 状态
    loading,
    error,
    busy,
    downloadProgress,
    // 导出
    exportTemplates,
    exportData,
    // 导入
    importData,
    startImportData,
    getImportResult,
    cancelImport,
    // 回滚
    rollback,
    // SSE 进度
    subscribeProgress,
    closeProgress,
  }
}

export default useBulkTabImportExport
