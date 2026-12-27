import { ref, computed, type ComputedRef, type Ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/services/apiProxy'
import http from '@/utils/http'
import { projects as P_proj, reportConfig as P_rc, disclosureNotes as P_dn } from '@/services/apiPaths'
import {
  generateReports, getReport, getReportConsistencyCheck,
  type ReportRow, type ReportConsistencyCheck,
} from '@/services/auditPlatformApi'
import { withLoading } from '@/composables/useLoading'
import { handleApiError } from '@/utils/errorHandler'
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'
import { getReportBalancePresentation, type ReportBalanceResult } from '@/services/reportCheckPresentation'
import { useReportRequestFence, type ReportRequest } from './useReportRequestFence'
import { roundCents } from '@/utils/decimal'

/**
 * 附注里有内容的章节编号（报表行「附注」列标就绪用；best-effort）。
 * 项目没填审计年度（null）不请求、取数失败不影响报表渲染 —— 两种情况都返回 null（调用方保留原值）。
 * 从 ReportView 抽出（行数上限 1950）。
 */
export async function fetchNoteSectionsWithData(projectId: string, year: number | null): Promise<Set<string> | null> {
  if (year == null) return null // 不拼 /null/ 路径
  try {
    // 附注目录端点是 GET /api/disclosure-notes/{pid}/{year}（每项带 note_section / has_data）。
    // 原先拼的 …/{year}/notes-tree 后端没有，被章节详情路由当成章节号「notes-tree」⇒ 恒 404「附注章节不存在」，
    // 报表「附注」列标与「金额为 0 但附注有内容」的行显示从未生效（2026-11-09 浏览器实测）。
    const { data } = await http.get(P_dn.tree(projectId, year), { _silent: true } as any)
    const sections = data?.data || data || []
    const set = new Set<string>()
    for (const node of (Array.isArray(sections) ? sections : [])) {
      if (node.has_data && node.note_section) set.add(node.note_section)
      // 子节点
      for (const child of (Array.isArray(node.children) ? node.children : [])) {
        if (child.has_data && child.note_section) set.add(child.note_section)
      }
    }
    return set
  } catch { return null /* fail-open: 拿不到附注数据不影响报表渲染 */ }
}

// ─── Interfaces ─────────────────────────────────────────────────────────────

export interface UseReportDataOptions {
  projectId: ComputedRef<string>
  /** 审计年度；项目没填为 null ⇒ 取数静默跳过、生成 / 审核提示去填（不按今年兜底） */
  year: ComputedRef<number | null>
  activeTab: Ref<string>
  reportMode: Ref<'audited' | 'unadjusted' | 'compare'>
  currentApplicableStandard: ComputedRef<string>
}

export interface UseReportDataReturn {
  // State
  rows: Ref<ReportRow[]>
  compareRows: Ref<any[]>
  equityCompareAudited: Ref<ReportRow[]>
  equityCompareUnadjusted: Ref<ReportRow[]>
  loading: Ref<boolean>
  genLoading: Ref<boolean>
  checkLoading: Ref<boolean>
  syncLoading: Ref<boolean>
  balanceCheckResult: Ref<ReportBalanceResult | null>
  consistencyResult: Ref<ReportConsistencyCheck | null>
  tableMaxHeight: Ref<number>

  // Actions
  fetchReport: () => Promise<void>
  onGenerate: () => Promise<void>
  onConsistencyCheck: () => Promise<ReportCheckCompletion | null>
  runBalanceCheck: () => Promise<void>
  loadTemplateRows: () => Promise<void>
  ensureProjectYear: () => Promise<void>
  reloadReportContext: () => Promise<void>

  // Derived
  activeTabLabel: ComputedRef<string>
  coverageSummary: ComputedRef<{ total: number; withData: number; text: string } | null>

  // Project metadata (populated by ensureProjectYear)
  projectName: Ref<string>
  reportScope: Ref<string>
  templateType: Ref<string>
  isConsolidated: ComputedRef<boolean>

  // Internal (for main file sync of projectYear)
  _fetchedAuditYear: Ref<number | null>
}

export interface ReportCheckCompletion {
  result: ReportConsistencyCheck
  isCurrent: () => boolean
}

// ─── Implementation ─────────────────────────────────────────────────────────

/**
 * Inline row type detection for coverageSummary computation.
 * Mirrors the logic in useReportColumns.getRowType but avoids circular dependency.
 */
function _getRowType(row: ReportRow): string {
  if (row.row_name && (row.row_name.includes('：') || row.row_name.includes(':'))) return 'header'
  if (row.is_total_row) return 'total'
  if (row.row_name && (row.row_name.startsWith('△') || row.row_name.startsWith('▲'))) return 'special'
  if (!row.formula_used && row.current_period_amount === '0') return 'manual'
  if (parseFloat(row.current_period_amount || '0') === 0 && !row.current_period_amount?.includes('.')) return 'zero'
  return 'data'
}

export function useReportData(options: UseReportDataOptions): UseReportDataReturn {
  const { projectId, year, activeTab, reportMode, currentApplicableStandard } = options
  const router = useRouter()

  // ─── State ──────────────────────────────────────────────────────────────────
  const rows = ref<ReportRow[]>([])
  const compareRows = ref<any[]>([])
  const equityCompareAudited = ref<ReportRow[]>([])
  const equityCompareUnadjusted = ref<ReportRow[]>([])
  const loading = ref(false)
  const genLoading = ref(false)
  const checkLoading = ref(false)
  const syncLoading = ref(false)
  const balanceCheckResult = ref<ReportBalanceResult | null>(null)
  const consistencyResult = ref<ReportConsistencyCheck | null>(null)
  const tableMaxHeight = ref(500)

  // Project metadata
  const projectName = ref<string>('')
  const reportScope = ref<string>('standalone')
  const templateType = ref<string>('soe')
  const isConsolidated = computed(() => reportScope.value === 'consolidated')
  /** Internal: fetched audit_year from project API (for main file to sync projectYear) */
  const _fetchedAuditYear = ref<number | null>(null)

  function clearRows() {
    rows.value = []
    compareRows.value = []
    equityCompareAudited.value = []
    equityCompareUnadjusted.value = []
  }
  const reviewFence = useReportRequestFence(
    () => [projectId.value, year.value, currentApplicableStandard.value],
    () => { consistencyResult.value = null; balanceCheckResult.value = null; checkLoading.value = false },
  )
  const rowsFence = useReportRequestFence(
    () => [projectId.value, year.value, currentApplicableStandard.value, activeTab.value, reportMode.value],
    () => { clearRows(); loading.value = false },
  )
  const metadataFence = useReportRequestFence(() => [projectId.value], () => {
    projectName.value = ''; reportScope.value = 'standalone'; templateType.value = ''; _fetchedAuditYear.value = null
  })
  let balanceRevision = 0
  function applyBalance(result: ReportConsistencyCheck) {
    const checks = Array.isArray(result.checks) ? result.checks : []
    if (result.noResult && !checks.length) {
      balanceRevision++
      balanceCheckResult.value = null
      return
    }
    if (!checks.length && balanceCheckResult.value?.checks.length) return
    balanceRevision++
    balanceCheckResult.value = getReportBalancePresentation(result)
  }

  // ─── Derived ────────────────────────────────────────────────────────────────
  const activeTabLabel = computed(() => {
    const m: Record<string, string> = {
      balance_sheet: '资产负债表',
      income_statement: '利润表',
      cash_flow_statement: '现金流量表',
      equity_statement: '所有者权益变动表',
      cash_flow_supplement: '现金流附表',
      impairment_provision: '资产减值准备表',
    }
    return m[activeTab.value] || ''
  })

  /**
   * F28: 计算报表数据覆盖率摘要
   */
  const coverageSummary = computed(() => {
    if (!rows.value || rows.value.length === 0) return null
    const total = rows.value.length
    let withData = 0
    let headerRows = 0
    let manualRows = 0

    for (const row of rows.value) {
      const type = _getRowType(row)
      if (type === 'header') {
        headerRows++
      } else if (type === 'manual') {
        manualRows++
      } else {
        const amt = parseFloat(row.current_period_amount || '0')
        if (amt !== 0) withData++
      }
    }

    return {
      total,
      withData,
      headerRows,
      manualRows,
      text: `${total} 行，${withData} 行有数据，${headerRows} 行标题行，${manualRows} 行待填列`,
    }
  })

  // ─── Actions ────────────────────────────────────────────────────────────────

  async function runBalanceCheck() {
    const y = year.value
    if (y == null) return
    const pid = projectId.value
    const request = reviewFence.begin('summary')
    const revision = balanceRevision
    try {
      const res = await api.get(`/api/projects/${pid}/data-quality/check?checks=report_balance&year=${y}`)
      const rb = res?.results?.report_balance
      // 摘要不含逐项证据；不能把其 passed/message 当作已验证，更不能覆盖完整明细。
      if (!request.isCurrent() || revision !== balanceRevision || !rb || balanceCheckResult.value?.checks.length) return
      balanceCheckResult.value = getReportBalancePresentation(null)
    } catch {
      // 静默失败，不阻断，也不抹掉已取得的审核明细。
    }
  }

  async function ensureProjectYear() {
    const pid = projectId.value
    const request = metadataFence.begin()
    try {
      // 直接调用项目详情 + wizard 获取完整信息
      const projRaw = await api.get(P_proj.detail(pid), {
        validateStatus: (s: number) => s < 600,
      })
      if (!request.isCurrent()) return
      const proj = projRaw?.data ?? projRaw
      projectName.value = proj?.client_name || proj?.name || ''
      reportScope.value = proj?.report_scope || 'standalone'
      templateType.value = proj?.template_type || ''
      _fetchedAuditYear.value = Number(proj?.audit_year) || null

      // 从 wizard_state 补充 template_type
      const wizRaw = await api.get(P_proj.wizard(pid), {
        validateStatus: (s: number) => s < 600,
      })
      if (!request.isCurrent()) return
      const ws = wizRaw?.data ?? wizRaw
      const bi = ws?.steps?.basic_info?.data
      if (bi?.template_type) templateType.value = bi.template_type
      if (bi?.report_scope) reportScope.value = bi.report_scope
      if (bi?.client_name && !projectName.value) projectName.value = bi.client_name

      if (!templateType.value) templateType.value = 'soe'
    } catch {
      if (request.isCurrent()) _fetchedAuditYear.value = null
    }
  }

  // 有效的报表类型（只有这些 tab 才需要调后端报表接口）
  const VALID_REPORT_TYPES = new Set([
    'balance_sheet', 'income_statement', 'cash_flow_statement',
    'equity_statement', 'cash_flow_supplement', 'impairment_provision',
  ])

  function captureRowsContext() {
    return { pid: projectId.value, y: year.value, tab: activeTab.value, mode: reportMode.value, std: currentApplicableStandard.value }
  }

  async function loadTemplateFor(request: ReportRequest, context: ReturnType<typeof captureRowsContext>) {
    try {
      const configs = await api.get(P_rc.list, {
        params: { report_type: context.tab, project_id: context.pid, applicable_standard: context.std },
      })
      if (!request.isCurrent()) return
      rows.value = Array.isArray(configs) ? configs.map((r: any) => ({
        row_code: r.row_code || '', row_name: r.row_name || '',
        current_period_amount: null, prior_period_amount: null,
        indent_level: r.indent_level || 0, is_total_row: r.is_total || false,
        formula_used: r.formula || null, source_accounts: null,
      })) : []
    } catch {
      if (request.isCurrent()) rows.value = []
    }
  }

  async function loadTemplateRows() {
    const request = rowsFence.begin('rows')
    const context = captureRowsContext()
    if (!VALID_REPORT_TYPES.has(context.tab)) {
      clearRows()
      loading.value = false
      return
    }
    loading.value = true
    clearRows()
    try { await loadTemplateFor(request, context) }
    finally { if (request.isCurrent()) loading.value = false }
  }

  async function fetchReport() {
    const request = rowsFence.begin('rows')
    const context = captureRowsContext()
    const { pid, y, tab, mode, std } = context
    if (!VALID_REPORT_TYPES.has(tab) || y == null) {
      clearRows()
      loading.value = false
      return
    }
    loading.value = true
    try {
      try {
        if (mode === 'compare') {
          const [audited, unadjusted] = await Promise.all([
            getReport(pid, y, tab, false, std), getReport(pid, y, tab, true, std),
          ])
          if (!request.isCurrent()) return
          if (tab === 'equity_statement') {
            equityCompareAudited.value = audited
            equityCompareUnadjusted.value = unadjusted
            rows.value = audited
            compareRows.value = []
          } else {
            equityCompareAudited.value = []
            equityCompareUnadjusted.value = []
            const uMap = new Map(unadjusted.map(r => [r.row_code, r]))
            compareRows.value = audited.map(r => {
              const u = uMap.get(r.row_code)
              const uAmt = parseFloat(u?.current_period_amount || '0')
              const aAmt = parseFloat(r.current_period_amount || '0')
              return { ...r, unadjusted_amount: uAmt, audited_amount: aAmt,
                adjustment: roundCents(aAmt - uAmt) }
            })
            rows.value = audited
          }
        } else {
          const fetched = await getReport(pid, y, tab, mode === 'unadjusted', std)
          if (!request.isCurrent()) return
          rows.value = fetched
          compareRows.value = []
          equityCompareAudited.value = []
          equityCompareUnadjusted.value = []
        }
      } catch (err: any) {
        if (!request.isCurrent()) return
        clearRows()
        // 模板回退沿用同一请求票据及快照，不能覆盖切换后的报表。
        if (err?.response?.status === 404) await loadTemplateFor(request, context)
      }
      if (!request.isCurrent() || !rows.value.length) return
      // 静默校对只更新横幅；同上下文刷新/溯源不清除人工审核会话。
      const detailRequest = reviewFence.begin('detail')
      try {
        const result = await getReportConsistencyCheck(pid, y)
        if (request.isCurrent() && detailRequest.isCurrent() && result) applyBalance(result)
      } catch { /* 静默失败不改写已有明细 */ }
    } finally {
      if (request.isCurrent()) loading.value = false
    }
  }


  // F26: 前置条件错误处理——显示错误信息 + "去完成"跳转按钮
  const PREREQUISITE_ROUTE_MAP: Record<string, string> = {
    recalc: 'trial-balance',
    auto_match: 'mapping',
    generate_reports: 'reports',
    select_template: 'settings',
  }

  async function handlePrerequisiteError(message: string, action: string | null) {
    const routeKey = action ? PREREQUISITE_ROUTE_MAP[action] : null
    if (routeKey) {
      try {
        await ElMessageBox.confirm(
          message,
          '前置条件未满足',
          {
            confirmButtonText: '去完成',
            cancelButtonText: '取消',
            type: 'warning',
          },
        )
        // Navigate to the prerequisite page
        const targetPath = `/projects/${projectId.value}/${routeKey}`
        router.push(targetPath)
      } catch {
        // User cancelled
      }
    } else {
      ElMessage.warning(message || '前置条件未满足')
    }
  }

  async function onGenerate() {
    const y = year.value
    if (y == null) {
      ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
      return
    }
    const { showGuide } = await import('@/composables/useWorkflowGuide')
    const ok = await showGuide(
      'report_generate',
      '📊 刷新报表数据',
      `<div style="line-height:1.8;font-size: var(--gt-font-size-sm)">
        <p>将根据试算表审定数重新计算生成六张财务报表。</p>
        <p style="color: var(--gt-color-info);font-size: var(--gt-font-size-xs);margin-top:6px">请确认以下准备工作已完成：</p>
        <ul style="padding-left:18px;margin:4px 0">
          <li><span style="color: var(--gt-color-wheat)">⚠</span> 已完成账套数据导入（科目余额表、序时账）</li>
          <li><span style="color: var(--gt-color-wheat)">⚠</span> 已完成科目映射（客户科目 → 标准科目）</li>
          <li><span style="color: var(--gt-color-wheat)">⚠</span> 调整分录已录入并审批（如有）</li>
        </ul>
        <p style="color: var(--gt-color-info);font-size: var(--gt-font-size-xs);margin-top:6px">💡 如果试算表数据为空，报表金额将全部为零</p>
      </div>`,
      '开始生成',
    )
    if (!ok) return
    await withLoading(genLoading, async () => {
      try {
        const result = await generateReports(projectId.value, y)
        const summary = result?.summary
        if (summary && summary.total_rows > 0) {
          ElMessage.success(`报表生成完成：${summary.total_rows} 行，${summary.non_zero_rows} 行有数据`)
        } else {
          ElMessage.success('报表生成完成')
        }
        const generationWarnings: string[] = Array.isArray(result?.warnings)
          ? Array.from(new Set<string>(result.warnings
            .map((item: any) => typeof item === 'string' ? item : item?.message)
            .filter((message: unknown): message is string => typeof message === 'string' && message.trim().length > 0)))
          : []
        for (const message of generationWarnings) {
          ElMessage.warning(message)
        }
        await fetchReport()
        // F29/D10: 报表生成后自动执行报表平衡检查
        await runBalanceCheck()
      } catch (err: any) {
        const detail = err?.response?.data?.detail || err?.response?.data?.message
        if (err?.response?.status === 400 && detail) {
          const msg = typeof detail === 'object' ? detail.message : detail
          const action = typeof detail === 'object' ? detail.prerequisite_action : null
          await handlePrerequisiteError(msg, action)
        } else {
          handleApiError(err, '报表生成')
        }
      }
    })()
  }

  async function onConsistencyCheck(): Promise<ReportCheckCompletion | null> {
    // 在动态导入/确认弹窗之前冻结上下文；A→B→A 也不能沿用旧确认。
    const request = reviewFence.begin('manual')
    const pid = projectId.value
    const y = year.value
    checkLoading.value = false
    if (y == null) {
      ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
      return null
    }
    const { showGuide } = await import('@/composables/useWorkflowGuide')
    if (!request.isCurrent()) return null
    const ok = await showGuide(
      'report_audit',
      '✅ 报表审核校验',
      `<div style="line-height:1.8;font-size: var(--gt-font-size-sm)">
        <p>将对报表执行逻辑审核和合理性检查。</p>
        <ul style="padding-left:18px;margin:4px 0">
          <li><span style="color: var(--gt-color-wheat)">⚠</span> 请先确认报表数据已生成（点击"刷新数据"）</li>
        </ul>
        <p style="color: var(--gt-color-success);font-size: var(--gt-font-size-xs);margin-top:6px">✓ 校验结果将按公式分类展示，可点击溯源跳转到具体位置</p>
      </div>`,
      '开始审核',
    )
    if (!ok || !request.isCurrent()) return null
    const detailRequest = reviewFence.begin('detail')
    checkLoading.value = true
    try {
      const result = await getReportConsistencyCheck(pid, y)
      if (!request.isCurrent() || !result) return null
      consistencyResult.value = result
      if (detailRequest.isCurrent()) applyBalance(result)
      const appliedResult = consistencyResult.value
      return { result: appliedResult, isCurrent: () => request.isCurrent() && consistencyResult.value === appliedResult }
    } catch (err) {
      if (request.isCurrent()) handleApiError(err, '报表审核')
      return null
    } finally {
      if (request.isCurrent()) checkLoading.value = false
    }
  }

  async function reloadReportContext() {
    await ensureProjectYear()
    await fetchReport()
  }

  // ─── Return ─────────────────────────────────────────────────────────────────
  return {
    // State
    rows,
    compareRows,
    equityCompareAudited,
    equityCompareUnadjusted,
    loading,
    genLoading,
    checkLoading,
    syncLoading,
    balanceCheckResult,
    consistencyResult,
    tableMaxHeight,

    // Actions
    fetchReport,
    onGenerate,
    onConsistencyCheck,
    runBalanceCheck,
    loadTemplateRows,
    ensureProjectYear,
    reloadReportContext,

    // Derived
    activeTabLabel,
    coverageSummary,

    // Project metadata
    projectName,
    reportScope,
    templateType,
    isConsolidated,

    // Internal (for main file sync)
    _fetchedAuditYear,
  }
}
