/**
 * useCutoffAutoSampling — 截止测试自动提取核心 composable
 *
 * Spec: .kiro/specs/cutoff-test-auto-sampling/
 * Task: 6.1
 *
 * 职责：
 * - 定义所有 TypeScript 接口：CutoffConfig、ExtractedVoucher、ExtractStats、FillMode、ExtractionLogEntry
 * - config 响应式初始化（从 props.accountCode 解析默认科目；截止日默认项目审计期末、前后各 5 天、
 *   取侧两侧、排除结转凭证 —— spec voucher-sampling-subject-rules R4.1 / R4.4 / R4.13）
 * - 两个按钮（开始提取 / 一键取数）同一判定 cutoffStatusOf（R4.7）
 * - validateConfig() — 校验 cutoffDate 非空 + accountCodes 非空
 * - dateRangeText computed — 显示 "2025-12-26 至 2026-01-10" 格式
 * - triggerExtraction() — 调用 POST /cutoff-extract → 填充 extractedVouchers → 打开预览
 * - 选中统计 computed：selectedVouchers、selectedCount、cutoffErrorCount、selectedDebitTotal、selectedCreditTotal
 * - confirmFill(mode) — 按 fill mode 生成新 samples → emit 'filled' → 调用 POST /cutoff-fill 记录日志
 * - 三种 fill mode 逻辑：append（拼接）、replace（替换）、merge（按 voucher_no 去重）
 * - loadHistory() — 调用 GET /cutoff-history
 * - undoLastExtraction(logId) — 调用 POST /cutoff-undo → emit 'filled' with before_data
 *
 * Requirements: 1.2, 1.3, 1.5, 3.3, 3.5, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 5.3, 5.6, 5.8, 7.5, 8.4, 9.1, 9.5
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
// 说明：readonly 支持 Ref 或 ComputedRef（组件侧多以 computed 传入）
import { ElMessage } from 'element-plus'
import http from '@/utils/http'
import { exclusionCaveats } from '@/utils/voucherIdentity'
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'
import {
  cutoffStatusOf, sideQueryRange,
  type CutoffDirection, type CutoffStatus, type CutoffWindowSide,
} from './cutoffJudgment'
import { inWindow as canonicalInWindow, judgeCrossPeriod as canonicalJudge } from './cutoffCanonical'
import { DEFAULT_CUTOFF_DAYS, loadProjectPeriodEnd, parseStored } from './cutoffParams'
import { newEntriesOnly } from './shared/voucherCheckFill'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface CutoffConfig {
  cutoffDate: string          // YYYY-MM-DD；默认项目审计期末（R4.1，不再拼「年度-12-31」）
  daysBefore: number          // 默认5
  daysAfter: number           // 默认5（R4.4，原 10）
  /** 窗口取侧：截止日前 / 截止日后 / 两侧（ADR-8；与判定模式 cutoffDirection 无关），默认两侧 */
  windowSide: CutoffWindowSide
  /** 排除结转损益凭证（R4.2），默认排除 */
  excludeClosing: boolean
  amountThreshold: number     // 默认0(不限)
  accountCodes: string[]      // 科目列表(前缀匹配)
  directionFilter: 'debit' | 'credit' | 'all'
  voucherTypeFilter: string[] // 记/收/付/转
  summaryKeyword: string
  excludeExtracted: boolean   // 默认true
}

export interface ExtractedVoucher {
  /** 凭证键 / 分录指纹（后端 voucher_identity）；回填留痕 filled_voucher_keys / filled_line_fps，排除已提取按它 */
  voucherKey?: string | null
  lineFp?: string | null
  voucherNo: string
  voucherDate: string
  summary: string | null
  debitAmount: string | null    // Decimal字符串
  creditAmount: string | null
  accountCode: string
  accountName: string | null
  counterpartAccount: string | null
  /** 对方科目名称（后端 counterpart_account_name） */
  counterpartAccountName?: string | null
  voucherType: string | null
  cutoffStatus: CutoffStatus
  remark: string
  selected: boolean
}

export interface ExtractStats {
  totalCount: number
  debitTotal: string
  creditTotal: string
  byVoucherType: Record<string, number>
  truncated: boolean
}

export type FillMode = 'append' | 'replace' | 'merge'

export interface ExtractionLogEntry {
  id: string
  createdAt: string
  userId: string
  fillMode: FillMode
  filledCount: number
  totalMatched: number
  extractionCriteria: CutoffConfig
  isUndone: boolean
}

export interface CutoffAutoSamplingOptions {
  projectId: Ref<string>
  /** 审计年度；项目没填为 null（一键取数提示补填） */
  year: Ref<number | null>
  workpaperId: Ref<string>
  accountCode: string                       // 关联科目编码
  /** 判定模式（历史参数）：两个按钮已统一按 cutoffStatusOf 双日期判定（R4.7），这里不再参与判定 */
  cutoffDirection: CutoffDirection
  /** 项目审计期末（截止日默认值）；不给时按项目自取（useProjectAuditPhase） */
  periodEnd?: Ref<string | null | undefined>
  /** 本页对应的一键抽凭截止表（如 I2-13-rows）：随提取请求与填充日志带上，两种抽法按表互相排除已抽（ADR-13） */
  itemId?: string
  defaultConditions?: Partial<CutoffConfig>  // 默认条件覆盖
  /** 当前已有 samples（用于 merge/before_data 快照） */
  existingSamples?: Ref<ExtractedVoucher[]>
  /** 填充回调（父组件决定如何集成到自身数据结构） */
  onFilled?: (payload: { samples: ExtractedVoucher[]; fillMode: FillMode }) => void
  /** 只读态：为真时禁用一键取数与回写（R25.6）；只读时不报告参数变化 */
  readonly?: Ref<boolean> | ComputedRef<boolean>
  /**
   * 宿主已保存的面板参数。变化时只把不同字段合并进 config，合并期间不报告
   * （spec cutoff-panel-params-persistence R1.2 / ADR-2）。科目范围不从这里覆盖。
   */
  persistedConfig?: Ref<Partial<CutoffConfig> | null | undefined>
  /** 用户改动参数后报告（500 毫秒节流）。打开面板、宿主回填、补默认截止日都不调用 */
  onConfigChange?: (config: CutoffConfig) => void
}

/** 落库的面板参数：六项截止参数 + 四个筛选项。科目范围由宿主按映射给，不保存（R2.6） */
export const PANEL_PARAM_KEYS = [
  'cutoffDate', 'daysBefore', 'daysAfter', 'windowSide', 'excludeClosing', 'amountThreshold',
  'directionFilter', 'voucherTypeFilter', 'summaryKeyword', 'excludeExtracted',
] as const
export type PanelParamKey = typeof PANEL_PARAM_KEYS[number]
export type PanelParams = Pick<CutoffConfig, PanelParamKey>

export function toPanelParams(config: CutoffConfig): PanelParams {
  return {
    cutoffDate: config.cutoffDate,
    daysBefore: config.daysBefore,
    daysAfter: config.daysAfter,
    windowSide: config.windowSide,
    excludeClosing: config.excludeClosing,
    amountThreshold: config.amountThreshold,
    directionFilter: config.directionFilter,
    voucherTypeFilter: [...config.voucherTypeFilter],
    summaryKeyword: config.summaryKeyword,
    excludeExtracted: config.excludeExtracted,
  }
}

function samePanelField(a: unknown, b: unknown): boolean {
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b)
      && a.length === b.length && a.every((v, i) => v === b[i])
  }
  return Object.is(a, b)
}

/** 只合并与当前值不同的面板字段；不碰科目范围 */
export function mergePanelParams(current: CutoffConfig, patch: Partial<CutoffConfig> | null | undefined): CutoffConfig | null {
  if (!patch) return null
  const next: CutoffConfig = { ...current, accountCodes: current.accountCodes, voucherTypeFilter: current.voucherTypeFilter }
  let changed = false
  for (const key of PANEL_PARAM_KEYS) {
    const incoming = patch[key]
    if (incoming === undefined || samePanelField(current[key], incoming)) continue
    if (key === 'voucherTypeFilter' && Array.isArray(incoming)) {
      next.voucherTypeFilter = [...incoming]
    } else {
      (next as Record<PanelParamKey, PanelParams[PanelParamKey]>)[key] = incoming as PanelParams[PanelParamKey]
    }
    changed = true
  }
  return changed ? next : null
}

/** 从 checklist remark 读回面板参数；没有或坏掉返回 null（不拿默认值冒充已保存） */
export function readStoredPanelParams(raw: unknown): Partial<CutoffConfig> | null {
  const parsed = parseStored(raw)
  if (!parsed) return null
  const out: Partial<CutoffConfig> = {}
  const date = parsed.cutoffDate
  if (typeof date === 'string' && date) out.cutoffDate = date
  if (parsed.daysBefore != null && parsed.daysBefore !== '') {
    const n = Number(parsed.daysBefore)
    if (Number.isFinite(n)) out.daysBefore = n
  }
  if (parsed.daysAfter != null && parsed.daysAfter !== '') {
    const n = Number(parsed.daysAfter)
    if (Number.isFinite(n)) out.daysAfter = n
  }
  if (parsed.windowSide === 'pre' || parsed.windowSide === 'post' || parsed.windowSide === 'both') {
    out.windowSide = parsed.windowSide
  }
  if (typeof parsed.excludeClosing === 'boolean') out.excludeClosing = parsed.excludeClosing
  if (parsed.amountThreshold != null && parsed.amountThreshold !== '') {
    const n = Number(parsed.amountThreshold)
    if (Number.isFinite(n)) out.amountThreshold = n
  }
  if (parsed.directionFilter === 'debit' || parsed.directionFilter === 'credit' || parsed.directionFilter === 'all') {
    out.directionFilter = parsed.directionFilter
  }
  if (Array.isArray(parsed.voucherTypeFilter)) {
    out.voucherTypeFilter = parsed.voucherTypeFilter.map((v) => String(v))
  }
  if (typeof parsed.summaryKeyword === 'string') out.summaryKeyword = parsed.summaryKeyword
  if (typeof parsed.excludeExtracted === 'boolean') out.excludeExtracted = parsed.excludeExtracted
  return Object.keys(out).length ? out : null
}

// ─── Pure Function: applyFillMode（独立导出供 PBT 测试） ─────────────────────

/**
 * 填充策略纯函数
 *
 * - append: [...existing, ...selected]
 * - replace: [...selected]
 * - merge: existing + selected 中不在 existing 里的分录（按分录指纹认同一笔；没有指纹的按凭证号 + 日期 + 金额，
 *   与底稿回填同口径 shared/voucherCheckFill.newEntriesOnly。以前只按凭证号，同号别日 / 别凭证字的会被丢掉）
 */
export function applyFillMode(
  existing: ExtractedVoucher[],
  selected: ExtractedVoucher[],
  mode: FillMode,
): ExtractedVoucher[] {
  switch (mode) {
    case 'append':
      return [...existing, ...selected]
    case 'replace':
      return [...selected]
    case 'merge':
      return [...existing, ...newEntriesOnly(existing, selected)]
    default:
      return [...existing, ...selected]
  }
}

// ─── 截止窗口纯函数（供一键取数与 PBT 复用；design C.2 / Property 11·12）────
//
// spec: voucher-check-sampling-integration, Task 10 基座（Task 3 先行落地以供属性测试）
// 纯函数、无 Vue 依赖，泛型保持调用方凭证结构不变。

/**
 * 基准日 ±N 天窗口过滤（纯函数）。
 *
 * 仅保留记账日期 d 满足 `cutoffDate − daysBefore ≤ d ≤ cutoffDate + daysAfter` 的凭证；
 * 窗口外或日期非法者一律排除。
 *
 * Requirements: 25.1, 25.3（design C.2 / Property 11）
 */
export function filterByCutoffWindow<T extends { voucherDate: string }>(
  vouchers: T[],
  cutoffDate: string,
  daysBefore: number,
  daysAfter: number,
): T[] {
  // 薄封装：委托 cutoffCanonical.inWindow（单一真源）。行为等价（P10 已锁定）。
  const list = Array.isArray(vouchers) ? vouchers : []
  return list.filter((v) => canonicalInWindow(v?.voucherDate, cutoffDate, daysBefore, daysAfter))
}

/**
 * 跨期判定（纯函数）。
 *
 * 当记账日期(voucherDate)与业务发生日期(businessDate)分居基准日两侧时为 true，
 * 同侧为 false；判定仅依赖各日期相对基准日的位置（> 基准日为"期后"，≤ 基准日为"期内/当日"）。
 * 单日期降级：缺业务发生日期时，退化为"记账日期落在基准日之后即需人工判断的跨期疑点"，
 * 位置判定语义不变。
 *
 * Requirements: 25.5（design C.2 / Property 12）
 */
export function markCutoffCrossPeriod(
  v: { voucherDate: string; businessDate?: string | null },
  cutoffDate: string,
): boolean {
  // 薄封装：委托 cutoffCanonical.judgeCrossPeriod（cutoff-boundary 模式）。
  // 双侧齐全→XOR；仅单侧(或另一侧非法)→单日期降级(晚于截止日为疑点)；均缺→false。
  // 行为等价 legacy（P8/P9 已锁定，含非法 businessDate 降级）。
  const verdict = canonicalJudge(
    { bookDate: v?.voucherDate ?? '', documentDate: v?.businessDate ?? '' },
    cutoffDate,
    'cutoff-boundary',
  )
  return verdict === 'crossing' || verdict === 'suspect'
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useCutoffAutoSampling(options: CutoffAutoSamplingOptions) {
  const {
    projectId,
    year,
    workpaperId,
    accountCode,
    defaultConditions,
    existingSamples,
    onFilled,
    readonly,
    itemId,
    persistedConfig,
    onConfigChange,
  } = options

  // ─── Config 初始化 ──────────────────────────────────────────────────────

  function buildDefaultConfig(): CutoffConfig {
    // 从 accountCode 解析科目列表（支持逗号分隔如 "1405,1403"）
    const codes = accountCode
      ? accountCode.split(',').map(c => c.trim()).filter(Boolean)
      : []

    return {
      // 截止日默认 = 项目审计期末（下方 periodEnd 到达后补上）；不再拼「年度-12-31」（R4.1）
      cutoffDate: defaultConditions?.cutoffDate || '',
      daysBefore: defaultConditions?.daysBefore ?? DEFAULT_CUTOFF_DAYS,
      daysAfter: defaultConditions?.daysAfter ?? DEFAULT_CUTOFF_DAYS,
      windowSide: defaultConditions?.windowSide ?? 'both',
      excludeClosing: defaultConditions?.excludeClosing ?? true,
      amountThreshold: defaultConditions?.amountThreshold ?? 0,
      accountCodes: defaultConditions?.accountCodes ?? codes,
      directionFilter: defaultConditions?.directionFilter ?? 'all',
      voucherTypeFilter: defaultConditions?.voucherTypeFilter ?? [],
      summaryKeyword: defaultConditions?.summaryKeyword ?? '',
      excludeExtracted: defaultConditions?.excludeExtracted ?? true,
    }
  }

  // ─── Reactive State ─────────────────────────────────────────────────────

  const config = ref<CutoffConfig>(buildDefaultConfig())
  // 程序写入（回填已存参数、补默认截止日）期间不报告。watch 用 sync，才能在计数还没减回去时看到
  let suppressReport = 0
  function runSilent(fn: () => void): void {
    suppressReport += 1
    try { fn() } finally { suppressReport -= 1 }
  }
  let reportTimer: ReturnType<typeof setTimeout> | null = null
  let lastReported = ''
  function scheduleReport(): void {
    if (!onConfigChange) return
    if (reportTimer) clearTimeout(reportTimer)
    reportTimer = setTimeout(() => {
      reportTimer = null
      if (readonly?.value || suppressReport > 0) return
      const snap = JSON.stringify(toPanelParams(config.value))
      if (snap === lastReported) return
      lastReported = snap
      onConfigChange({ ...config.value, voucherTypeFilter: [...config.value.voucherTypeFilter], accountCodes: [...config.value.accountCodes] })
    }, 500)
  }
  watch(config, () => {
    if (suppressReport > 0 || readonly?.value) return
    scheduleReport()
  }, { deep: true, flush: 'sync' })
  if (persistedConfig) {
    watch(persistedConfig, (patch) => {
      runSilent(() => {
        const merged = mergePanelParams(config.value, patch)
        if (merged) config.value = merged
      })
    }, { deep: true, immediate: true, flush: 'sync' })
  }
  // 项目审计期末常在挂载后才取到：取到时补上留空的默认截止日（用户已填的不动，不报告）
  const periodEnd = options.periodEnd ?? ref<string>('')
  if (!options.periodEnd) {
    void loadProjectPeriodEnd(projectId.value).then((d) => { periodEnd.value = d })
  }
  watch(periodEnd, (d) => {
    if (d && !config.value.cutoffDate) runSilent(() => { config.value.cutoffDate = d })
  }, { immediate: true })
  // 同步初始化（默认值、已存参数、审计期末）不算用户改动，避免一打开就写库
  lastReported = JSON.stringify(toPanelParams(config.value))
  const extractedVouchers = ref<ExtractedVoucher[]>([])
  const stats = ref<ExtractStats | null>(null)
  const loading = ref(false)
  const previewVisible = ref(false)
  const historyVisible = ref(false)
  const historyList = ref<ExtractionLogEntry[]>([])
  const fillMode = ref<FillMode>('append')
  const configErrors = ref<Record<string, string>>({})

  // ─── Validation ─────────────────────────────────────────────────────────

  function validateConfig(): boolean {
    const errors: Record<string, string> = {}

    if (!config.value.cutoffDate) {
      errors.cutoffDate = '截止基准日不能为空'
    }
    if (!config.value.accountCodes || config.value.accountCodes.length === 0) {
      errors.accountCodes = '科目范围不能为空'
    }

    configErrors.value = errors
    return Object.keys(errors).length === 0
  }

  // ─── Computed: dateRangeText ────────────────────────────────────────────

  const dateRangeText: ComputedRef<string> = computed(() => {
    if (!config.value.cutoffDate) return ''
    const { start, end } = queryRange()
    return `${start} 至 ${end}`
  })

  /** 实际查询区间：由取侧决定（pre 截止日前 N 天~当天，post 次日~后 M 天，both 两侧） */
  function queryRange(): { start: string; end: string } {
    return sideQueryRange(
      config.value.cutoffDate,
      config.value.daysBefore,
      config.value.daysAfter,
      config.value.windowSide,
    )
  }

  /** 结转凭证排除提示：「窗口内 X 笔，其中结转凭证 Y 笔已排除」（R4.2） */
  function noteClosingExcluded(statsData: any, shown: number): void {
    const excluded = Number(statsData?.closing_excluded ?? 0)
    if (excluded > 0) ElMessage.info(`窗口内 ${shown + excluded} 笔，其中结转凭证 ${excluded} 笔已排除`)
  }

  /** 后端返回项 → 预览行；两个按钮同一判定 cutoffStatusOf（R4.7），缺单据日期 =「待补单据日期」 */
  function toExtracted(item: any): ExtractedVoucher {
    const debitAmt = item.debit_amount ?? item.debitAmount ?? null
    const creditAmt = item.credit_amount ?? item.creditAmount ?? null
    const voucherDate = item.voucher_date ?? item.voucherDate ?? ''
    const documentDate = item.document_date ?? item.documentDate ?? item.business_date ?? item.businessDate
      ?? item.bill_date ?? null
    const status = cutoffStatusOf(voucherDate, documentDate, config.value.cutoffDate)
    return {
      voucherKey: item.voucher_key ?? null,
      lineFp: item.line_fp ?? null,
      voucherNo: item.voucher_no ?? item.voucherNo ?? '',
      voucherDate,
      summary: item.summary ?? null,
      debitAmount: debitAmt != null ? String(debitAmt) : null,
      creditAmount: creditAmt != null ? String(creditAmt) : null,
      accountCode: item.account_code ?? item.accountCode ?? '',
      accountName: item.account_name ?? item.accountName ?? null,
      counterpartAccount: item.counterpart_account ?? item.counterpartAccount ?? null,
      counterpartAccountName: item.counterpart_account_name ?? item.counterpartAccountName ?? null,
      voucherType: item.voucher_type ?? item.voucherType ?? null,
      cutoffStatus: status,
      remark: status === '可能跨期' ? '跨期疑点' : '',
      selected: true,  // 默认全部勾选
    }
  }

  // ─── Computed: 选中统计 ─────────────────────────────────────────────────

  const selectedVouchers: ComputedRef<ExtractedVoucher[]> = computed(() => {
    return extractedVouchers.value.filter(v => v.selected)
  })

  const selectedCount: ComputedRef<number> = computed(() => {
    return selectedVouchers.value.length
  })

  const cutoffErrorCount: ComputedRef<number> = computed(() => {
    return selectedVouchers.value.filter(v => v.cutoffStatus === '可能跨期').length
  })

  const selectedDebitTotal: ComputedRef<number> = computed(() => {
    return selectedVouchers.value.reduce((sum, v) => {
      return sum + (v.debitAmount ? parseFloat(v.debitAmount) || 0 : 0)
    }, 0)
  })

  const selectedCreditTotal: ComputedRef<number> = computed(() => {
    return selectedVouchers.value.reduce((sum, v) => {
      return sum + (v.creditAmount ? parseFloat(v.creditAmount) || 0 : 0)
    }, 0)
  })

  // ─── triggerExtraction ──────────────────────────────────────────────────

  async function triggerExtraction(): Promise<void> {
    if (!validateConfig()) return

    loading.value = true
    try {
      const res = await http.post(
        `/api/projects/${projectId.value}/sampling/cutoff-extract`,
        {
          cutoff_date: config.value.cutoffDate,
          days_before: config.value.daysBefore,
          days_after: config.value.daysAfter,
          window_side: config.value.windowSide,
          exclude_closing: config.value.excludeClosing,
          amount_threshold: config.value.amountThreshold,
          account_codes: config.value.accountCodes,
          direction_filter: config.value.directionFilter,
          voucher_type_filter: config.value.voucherTypeFilter,
          summary_keyword: config.value.summaryKeyword,
          exclude_extracted: config.value.excludeExtracted,
          workpaper_id: workpaperId.value,
          ...(itemId ? { item_id: itemId } : {}),
        },
      )

      // res.data 已被 http 拦截器解包（ResponseWrapperMiddleware 信封已去除）
      const data = res.data as any

      const items: any[] = data?.items ?? []
      const statsData = data?.stats ?? {}

      if (items.length === 0) {
        ElMessage.info('未找到符合条件的凭证')
        return
      }

      // 映射并按双日期判定 cutoffStatus（序时账没有单据日期 ⇒ 待补单据日期）
      extractedVouchers.value = items.map(toExtracted)

      // 填充统计
      stats.value = {
        totalCount: statsData.total_count ?? statsData.totalCount ?? items.length,
        debitTotal: String(statsData.debit_total ?? statsData.debitTotal ?? '0'),
        creditTotal: String(statsData.credit_total ?? statsData.creditTotal ?? '0'),
        byVoucherType: statsData.by_voucher_type ?? statsData.byVoucherType ?? {},
        truncated: statsData.truncated ?? false,
      }
      exclusionCaveats(statsData).forEach(msg => ElMessage.warning(msg))
      noteClosingExcluded(statsData, stats.value.totalCount)

      // 打开预览弹窗
      previewVisible.value = true
    } catch (err: any) {
      ElMessage.error(err?.message || '提取失败，请稍后重试')
    } finally {
      loading.value = false
    }
  }

  // ─── triggerCutoffFetch（一键取数：四表库凭证库联动，Req 25）───────────────
  //
  // 与 triggerExtraction（走 /cutoff-extract）不同，本函数复用抽凭引擎的
  // /sampling/voucher-extract 端点，以基准日 ±N 天窗口（filters.date_from/date_to）
  // 从四表库凭证库（tb_ledger）按科目/方向/金额检索，映射为 ExtractedVoucher，
  // 经纯函数 filterByCutoffWindow 兜底裁剪窗口、markCutoffCrossPeriod 标注跨期疑点，
  // 再打开预览由既有 confirmFill 回写。只读禁用（R25.6）。
  //
  // Requirements: 25.1, 25.2, 25.3, 25.4, 25.5, 25.6

  async function triggerCutoffFetch(): Promise<void> {
    // 只读禁用一键取数（R25.6）
    if (readonly?.value) {
      ElMessage.warning('只读状态下禁用一键取数')
      return
    }
    // 校验：基准日 + 科目范围（R25.1/R25.2）
    if (!validateConfig()) return
    if (year.value == null) {
      ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
      return
    }

    loading.value = true
    try {
      // 基准日窗口：取侧决定实际区间（R25.1/R25.3，ADR-8）
      const { start, end } = queryRange()

      // 检索条件：科目范围 + 借贷方向 + 金额（R25.2），日期窗口经 filters.date_from/date_to
      const filters: Record<string, any> = {
        account_codes: config.value.accountCodes,
        direction_filter: config.value.directionFilter,
        voucher_type_filter: config.value.voucherTypeFilter,
        summary_keyword: config.value.summaryKeyword,
        // 一键取数为"检索总体"，不排除已提取（保证窗口内凭证完整可见）
        exclude_extracted: false,
        date_from: start,
        date_to: end,
        exclude_closing: config.value.excludeClosing,
      }
      if (config.value.amountThreshold && config.value.amountThreshold > 0) {
        // 金额条件：GREATEST(借,贷) ≥ 阈值（元），下沉到序时账查询
        filters.amount_min = config.value.amountThreshold
      }

      // 复用抽凭端点，specific_item + 阈值0 = 返回窗口内全部符合条件凭证（检索模式，R25.3）
      const res = await http.post(
        `/api/projects/${projectId.value}/sampling/voucher-extract`,
        {
          sampling_method: 'specific_item',
          sampling_params: { materiality_threshold: 0 },
          filters,
          workpaper_id: workpaperId.value,
          year: year.value,
        },
      )

      const data = res.data as any
      const items: any[] = data?.items ?? []
      const statsData = data?.stats ?? {}

      if (items.length === 0) {
        ElMessage.info('未找到符合条件的凭证')
        return
      }

      // 映射为 ExtractedVoucher；与「开始提取」同一判定 cutoffStatusOf（R4.7）：
      // 有单据（业务发生）日期按双日期判，缺单据日期 =「待补单据日期」，不再按单日期降级判跨期
      const mapped: ExtractedVoucher[] = items.map(toExtracted)

      // 兜底裁剪到取侧区间（后端已按 date_from/date_to 过滤，此处保证客户端窗口不变量，R25.3）
      extractedVouchers.value = mapped.filter(v => v.voucherDate >= start && v.voucherDate <= end)

      if (extractedVouchers.value.length === 0) {
        ElMessage.info('未找到符合条件的凭证')
        return
      }

      // 填充统计（复用抽凭端点的总体统计口径）
      stats.value = {
        totalCount:
          statsData.population_count ?? statsData.totalCount ?? extractedVouchers.value.length,
        debitTotal: String(
          statsData.population_debit_total ?? statsData.debit_total ?? '0',
        ),
        creditTotal: String(
          statsData.population_credit_total ?? statsData.credit_total ?? '0',
        ),
        byVoucherType: {},
        truncated: data?.truncated ?? statsData.truncated ?? false,
      }
      noteClosingExcluded(statsData, stats.value.totalCount)

      // 打开预览弹窗，由既有 confirmFill 回写截止底稿（R25.4）
      previewVisible.value = true
    } catch (err: any) {
      ElMessage.error(err?.message || '一键取数失败，请稍后重试')
    } finally {
      loading.value = false
    }
  }

  // ─── confirmFill ────────────────────────────────────────────────────────

  async function confirmFill(): Promise<ExtractedVoucher[]> {
    // 只读禁用回写（R25.6）
    if (readonly?.value) {
      ElMessage.warning('只读状态下禁用回写')
      return []
    }
    const selected = selectedVouchers.value
    if (selected.length === 0) {
      ElMessage.warning('请至少勾选一条凭证')
      return []
    }

    const existing = existingSamples?.value ?? []
    const mode = fillMode.value

    // 应用填充策略
    const result = applyFillMode(existing, selected, mode)

    // 版本链快照由后端 cutoff-fill 统一创建（VersionTrailService），
    // 前端不再重复创建，避免一次填充产生两份快照。

    // 记录填充日志（含 before_data 快照 + filled_voucher_nos 供排除已提取）
    try {
      await http.post(
        `/api/projects/${projectId.value}/sampling/cutoff-fill`,
        {
          project_id: projectId.value,
          workpaper_id: workpaperId.value,
          extraction_type: 'cutoff',
          // 带上本页对应的截止表 item_id：后端按表与一键抽凭互相排除已抽（ADR-13 / R4.14）
          extraction_criteria: { ...config.value, ...(itemId ? { item_id: itemId } : {}) },
          total_matched: stats.value?.totalCount ?? selected.length,
          filled_count: selected.length,
          fill_mode: mode,
          before_data: existing,
          // 样本身份 → 后端并入 extraction_criteria，下次「排除已提取」按凭证键整张排除（需求 2.6）。
          // 凭证号只给旧后端兼容：只按号会连带同号别日、同日同号别凭证字的凭证。
          filled_voucher_keys: Array.from(
            new Set(selected.map(v => v.voucherKey).filter((x): x is string => !!x)),
          ),
          // 有一行缺指纹（后端补全失败）就整批不发，后端退回按凭证键
          filled_line_fps: selected.every(v => v.lineFp)
            ? Array.from(new Set(selected.map(v => v.lineFp as string)))
            : [],
          filled_voucher_nos: selected.map(v => v.voucherNo).filter(Boolean),
        },
      )
    } catch {
      ElMessage.error('记录填充日志失败')
      return []
    }

    // 通知父组件
    if (onFilled) {
      onFilled({ samples: result, fillMode: mode })
    }

    // 关闭预览
    previewVisible.value = false

    const cutoffCount = selected.filter(v => v.cutoffStatus === '可能跨期').length
    const pendingCount = selected.filter(v => v.cutoffStatus === '待补单据日期').length
    ElMessage.success(
      `成功填充${selected.length}笔凭证，其中跨期${cutoffCount}笔${pendingCount ? `、待补单据日期${pendingCount}笔` : ''}`,
    )

    return result
  }

  // ─── toggleSelectAll ────────────────────────────────────────────────────

  function toggleSelectAll(selected: boolean): void {
    extractedVouchers.value.forEach(v => { v.selected = selected })
  }

  // ─── loadHistory ────────────────────────────────────────────────────────

  async function loadHistory(): Promise<void> {
    try {
      const res = await http.get(
        `/api/projects/${projectId.value}/sampling/cutoff-history`,
        { params: { wp_id: workpaperId.value } },
      )

      const data = res.data as any
      const list: any[] = Array.isArray(data) ? data : (data?.items ?? [])

      historyList.value = list.map((item: any) => ({
        id: item.id,
        createdAt: item.created_at ?? item.createdAt ?? '',
        userId: item.user_id ?? item.userId ?? '',
        fillMode: item.fill_mode ?? item.fillMode ?? 'append',
        filledCount: item.filled_count ?? item.filledCount ?? 0,
        totalMatched: item.total_matched ?? item.totalMatched ?? 0,
        extractionCriteria: item.extraction_criteria ?? item.extractionCriteria ?? {},
        isUndone: item.is_undone ?? item.isUndone ?? false,
      }))

      historyVisible.value = true
    } catch {
      ElMessage.error('加载提取历史失败')
    }
  }

  // ─── undoLastExtraction ─────────────────────────────────────────────────

  async function undoLastExtraction(logId: string): Promise<void> {
    try {
      const res = await http.post(
        `/api/projects/${projectId.value}/sampling/cutoff-undo`,
        null,
        // 后端 cutoff-undo 强制要求 log_id + wp_id 两个 Query 参数，
        // 漏传 wp_id 会 422；wp_id 亦作归属安全校验。
        { params: { log_id: logId, wp_id: workpaperId.value } },
      )

      const data = res.data as any
      const beforeData: ExtractedVoucher[] = data?.before_data ?? data?.beforeData ?? []

      // 通知父组件恢复数据
      if (onFilled) {
        onFilled({ samples: beforeData, fillMode: 'replace' })
      }

      ElMessage.success('已撤销，底稿数据已恢复')

      // 刷新历史列表
      await loadHistory()
    } catch {
      ElMessage.error('撤销失败，请稍后重试')
    }
  }

  // ─── Return ─────────────────────────────────────────────────────────────

  return {
    // 状态
    config,
    extractedVouchers,
    stats,
    loading,
    previewVisible,
    historyVisible,
    historyList,
    fillMode,

    // 计算属性
    selectedVouchers,
    selectedCount,
    cutoffErrorCount,
    selectedDebitTotal,
    selectedCreditTotal,
    dateRangeText,

    // 操作
    triggerExtraction,
    triggerCutoffFetch,
    confirmFill,
    loadHistory,
    undoLastExtraction,
    toggleSelectAll,

    // 校验
    validateConfig,
    configErrors,
  }
}

export default useCutoffAutoSampling
