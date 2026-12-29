/**
 * useCycleCutoff — 循环截止性测试通用 composable（I2/I6 等双向截止底稿）
 *
 * 对齐致同 Excel：审计目标 → 样本选取 → 截止日前后分段 → 说明 → 结论
 * 跨期判定：单据日与记账日分处截止日两侧（isCutoffPeriodCrossing）
 */
import { ref, computed, watch, toValue, type MaybeRefOrGetter, type Ref, type ComputedRef } from 'vue'
import { ElMessage } from 'element-plus'
import http from '@/utils/http'
import { eventBus } from '@/utils/eventBus'
import {
  calcDateDiffDays,
  isCrossPeriod as isLagAnomalyFn,
  calcCrossPeriodAmount,
} from './useI2FormulaEngine'
// 跨期判定收敛：委托 cutoffCanonical 单一真源（cutoff-boundary 模式），等价 isCutoffPeriodCrossing（P8）
import { crossesByCutoffBoundary } from './cutoffCanonical'
import {
  parseResponseArray,
  resolveDefaultCutoffDate,
  writeSheetCompletionMarker,
} from './i2EnhancementHelpers'
import { buildCutoffCrossCheck, type CutoffCrossCheckSummary } from './cutoffCrossCheck'
import { amountMismatch, priorPeriodCutoffDate } from './cutoffRowHelpers'
import {
  useVoucherCheckFill, withRowMeta,
  type EngineFilledPayload, type FillOutcome, type PreparedItem, type UndoRequestPayload,
} from './shared/voucherCheckFill'
import { assetAmount, assetLegacyKey, sampleOf } from './assetVoucherFill'
import type { CutoffWindowSide } from './cutoffJudgment'
import { DEFAULT_WINDOW_SIDE, excludeClosingOf, loadProjectPeriodEnd, windowSideOf } from './cutoffParams'

export type CutoffDirection = 'forward' | 'backward'

/** 截止测试行 */
export interface CutoffRow {
  side: 'before' | 'after' | 'unsorted'
  recordDate: string
  voucherNo: string
  amount: number
  description: string
  documentNo: string
  documentDate: string
  documentAmount: number
  recordPeriod: string
  belongPeriod: string
  dateDiff: number
  isLagAnomaly: boolean
  isCrossPeriod: boolean
  crossPeriodAmount: number
  conclusion: string
}

/** 样本选取标准（存于 `*-sample-criteria`，一键抽凭读写同一份，后端 cycle 存法） */
export interface CutoffSampleCriteria {
  cutoffDate: string
  daysBefore: number
  daysAfter: number
  amountThreshold: number
  firstYearClient: boolean
  /** 排除结转损益凭证（R4.2），默认排除；对向表默认同步 */
  excludeClosing: boolean
  /** 窗口取侧（R4.13）：没保存过时账到单据取截止日前、单据到账取截止日后；不与对向表同步 */
  windowSide: CutoffWindowSide
  /** 面板筛选项（只在面板改过才有；标准栏不写这些） */
  directionFilter?: 'debit' | 'credit' | 'all'
  voucherTypeFilter?: string[]
  summaryKeyword?: string
  excludeExtracted?: boolean
}

export interface CycleCutoffDraftDefaults {
  reportItem: string
  accountCode: string
  accountName: string
  defaultIndexRef: string
}

export interface CycleCutoffConfig {
  accountCode: string
  forwardRowsKey: string
  backwardRowsKey: string
  forwardCriteriaKey: string
  backwardCriteriaKey: string
  sharedCriteriaKey?: string
  forwardSheetCode: string
  backwardSheetCode: string
  adjustmentSheetCode: string
  adjustmentRowsKey: string
  draftDefaults: CycleCutoffDraftDefaults
  defaultThresholdDays?: number
}

const DEFAULT_CRITERIA_BASE: Omit<CutoffSampleCriteria, 'windowSide'> = {
  cutoffDate: '',
  daysBefore: 5,
  daysAfter: 5,
  amountThreshold: 0,
  firstYearClient: false,
  excludeClosing: true,
}

export function useCycleCutoff(params: {
  config: CycleCutoffConfig
  allResponses: Ref<Map<string, any>>
  saveResponses: (sheetCode: string, data: Record<string, any>) => Promise<void>
  projectId: Ref<string>
  cutoffThresholdDays?: number
  year?: Ref<number | string | undefined> | number | string
  /** 是否 criteria 变更时自动同步对向底稿，默认 true */
  syncCriteriaPeer?: boolean
  /** 行/标准变更 debounce 自动保存(ms)，0=关闭，默认 400 */
  autoSaveMs?: number
  /**
   * 运行态科目码（本项目报表取数口径给出的码）。给了就替代 `config.accountCode`，用于自动提取样本、
   * 跨期调整草稿和 A13 推送；没给或为空时用配置里的标准码。
   */
  accountCodes?: MaybeRefOrGetter<readonly string[] | null | undefined>
  /** 本底稿 id：给了时自动提取按本表排除已抽，提取后经 cutoff-fill 留痕（带本表 item_id，ADR-13） */
  workpaperId?: MaybeRefOrGetter<string | null | undefined>
}): {
  forwardRows: Ref<CutoffRow[]>
  backwardRows: Ref<CutoffRow[]>
  forwardCriteria: Ref<CutoffSampleCriteria>
  backwardCriteria: Ref<CutoffSampleCriteria>
  forwardBeforeRows: ComputedRef<CutoffRow[]>
  forwardAfterRows: ComputedRef<CutoffRow[]>
  forwardUnsortedRows: ComputedRef<CutoffRow[]>
  backwardBeforeRows: ComputedRef<CutoffRow[]>
  backwardAfterRows: ComputedRef<CutoffRow[]>
  backwardUnsortedRows: ComputedRef<CutoffRow[]>
  forwardCrossPeriodCount: ComputedRef<number>
  backwardCrossPeriodCount: ComputedRef<number>
  forwardCrossPeriodAmount: ComputedRef<number>
  backwardCrossPeriodAmount: ComputedRef<number>
  amountMismatchCount: ComputedRef<number>
  lagAnomalyCount: ComputedRef<number>
  crossCheckSummary: ComputedRef<CutoffCrossCheckSummary>
  priorPeriodCutoffDate: ComputedRef<string>
  addForwardRow: (data?: Partial<CutoffRow>) => void
  addBackwardRow: (data?: Partial<CutoffRow>) => void
  removeForwardRow: (index: number) => void
  removeBackwardRow: (index: number) => void
  updateForwardRow: (index: number, field: string, value: any) => void
  updateBackwardRow: (index: number, field: string, value: any) => void
  updateForwardCriteria: (patch: Partial<CutoffSampleCriteria>) => void
  updateBackwardCriteria: (patch: Partial<CutoffSampleCriteria>) => void
  syncCriteriaToPeer: (source: CutoffDirection) => void
  loadFromAutoSampling: (direction: CutoffDirection) => Promise<void>
  importExtractedVouchers: (direction: CutoffDirection, items: any[], opts?: { fillDocumentDate?: boolean }) => void
  save: (direction?: CutoffDirection) => Promise<void>
  syncCutoffDateFromProject: () => string
  expandTestWindow: (direction: CutoffDirection, days?: number) => void
  draftAjeFromCrossPeriod: (direction: CutoffDirection) => Promise<number>
  persistCompletion: (direction: CutoffDirection) => Promise<void>
  needsExpandHint: ComputedRef<boolean>
  flushAutoSave: () => Promise<void>
  /** 抽凭引擎回填进本方向的表（共享回填函数：一个样本一行，按分录指纹去重；替换只动本方向的表） */
  onEngineFilled: (direction: CutoffDirection, payload: EngineFilledPayload) => Promise<FillOutcome>
  onUndoRequest: (payload: UndoRequestPayload) => Promise<boolean>
  isVoucherRowLocked: (row: CutoffRow) => boolean
  voucherFillReady: () => Promise<unknown>
} {
  const {
    config,
    allResponses,
    saveResponses,
    projectId,
    syncCriteriaPeer = true,
    autoSaveMs = 400,
  } = params
  const defaultDays = params.cutoffThresholdDays ?? config.defaultThresholdDays ?? 5

  /** 本次取样 / 草稿用的科目码：运行态口径码优先，退配置标准码 */
  function _accountCodes(): string[] {
    const runtime = [...new Set(
      (toValue(params.accountCodes) || []).map((code) => String(code ?? '').trim()).filter(Boolean),
    )]
    return runtime.length ? runtime : [config.accountCode].filter(Boolean)
  }

  function _resolveYear(): number | string | undefined {
    const y = params.year
    if (y && typeof y === 'object' && 'value' in y) return (y as Ref<any>).value
    return y as number | string | undefined
  }

  /** 没保存过参数时的取侧：与一键抽凭同一默认（账到单据 pre、单据到账 post，R4.13） */
  function _defaultSide(direction: CutoffDirection): CutoffWindowSide {
    const key = direction === 'forward' ? config.forwardRowsKey : config.backwardRowsKey
    return DEFAULT_WINDOW_SIDE[key] ?? (direction === 'forward' ? 'pre' : 'post')
  }

  const forwardRows = ref<CutoffRow[]>([])
  const backwardRows = ref<CutoffRow[]>([])
  const forwardCriteria = ref<CutoffSampleCriteria>({
    ...DEFAULT_CRITERIA_BASE,
    daysBefore: defaultDays,
    daysAfter: defaultDays,
    windowSide: _defaultSide('forward'),
  })
  const backwardCriteria = ref<CutoffSampleCriteria>({
    ...DEFAULT_CRITERIA_BASE,
    daysBefore: defaultDays,
    daysAfter: defaultDays,
    windowSide: _defaultSide('backward'),
  })

  let autoSaveTimer: ReturnType<typeof setTimeout> | null = null
  let pendingSaveDirections = new Set<CutoffDirection>()

  function _scheduleAutoSave(direction?: CutoffDirection): void {
    if (autoSaveMs <= 0) return
    if (direction) pendingSaveDirections.add(direction)
    else {
      pendingSaveDirections.add('forward')
      pendingSaveDirections.add('backward')
    }
    if (autoSaveTimer) clearTimeout(autoSaveTimer)
    autoSaveTimer = setTimeout(() => {
      void flushAutoSave()
    }, autoSaveMs)
  }

  async function flushAutoSave(): Promise<void> {
    if (autoSaveTimer) {
      clearTimeout(autoSaveTimer)
      autoSaveTimer = null
    }
    const dirs = [...pendingSaveDirections]
    pendingSaveDirections = new Set()
    for (const d of dirs) {
      await save(d)
    }
  }

  function _parseDate(dateStr: string): Date | null {
    if (!dateStr) return null
    const d = new Date(dateStr.includes('T') ? dateStr : `${dateStr}T00:00:00`)
    return Number.isNaN(d.getTime()) ? null : d
  }

  function _extractPeriod(dateStr: string): string {
    if (!dateStr || dateStr.length < 7) return ''
    return dateStr.substring(0, 7)
  }

  function _getJson(key: string): any {
    const item = allResponses.value.get(key)
    if (!item) return null
    const raw = (item as any).remark ?? (item as any).conclusion ?? item
    if (raw == null) return null
    if (typeof raw === 'object') return raw
    try { return JSON.parse(raw as string) } catch { return null }
  }

  function _resolveSide(
    direction: CutoffDirection,
    row: Pick<CutoffRow, 'recordDate' | 'documentDate'>,
    cutoffDate: string,
  ): CutoffRow['side'] {
    const anchor = direction === 'forward' ? row.recordDate : row.documentDate
    const a = _parseDate(anchor)
    const c = _parseDate(cutoffDate)
    if (!a || !c) return 'unsorted'
    return a.getTime() <= c.getTime() ? 'before' : 'after'
  }

  function _buildConclusion(
    direction: CutoffDirection,
    isCrossing: boolean,
    documentDate: Date | null,
    recordDate: Date | null,
    cutoffDate: Date | null,
  ): string {
    if (!isCrossing || !documentDate || !recordDate || !cutoffDate) return '正常'
    const c = cutoffDate.getTime()
    const docBefore = documentDate.getTime() <= c
    const recBefore = recordDate.getTime() <= c
    if (recBefore && !docBefore) return direction === 'forward' ? '跨期多记' : '跨期'
    if (!recBefore && docBefore) return direction === 'backward' ? '跨期漏记' : '跨期'
    return '跨期'
  }

  function _recalcFormulas(
    row: CutoffRow,
    direction: CutoffDirection,
    criteria: CutoffSampleCriteria,
  ): void {
    const rd = _parseDate(row.recordDate)
    const dd = _parseDate(row.documentDate)
    const cd = _parseDate(criteria.cutoffDate)
    const windowDays = Math.max(criteria.daysBefore, criteria.daysAfter, defaultDays)

    if (rd && dd) {
      row.dateDiff = calcDateDiffDays(rd, dd)
      row.isLagAnomaly = isLagAnomalyFn(rd, dd, windowDays)
    } else {
      row.dateDiff = 0
      row.isLagAnomaly = false
    }

    if (!row.recordPeriod && row.recordDate) row.recordPeriod = _extractPeriod(row.recordDate)
    if (!row.belongPeriod && row.documentDate) row.belongPeriod = _extractPeriod(row.documentDate)

    if (rd && dd && cd) {
      // cutoff-boundary：记账日与单据日分处截止日两侧即跨期（canonical 单一真源）
      row.isCrossPeriod = crossesByCutoffBoundary(row.recordDate, row.documentDate, criteria.cutoffDate)
      const basisAmount = direction === 'forward'
        ? (row.amount || row.documentAmount)
        : (row.documentAmount || row.amount)
      row.crossPeriodAmount = calcCrossPeriodAmount(row.isCrossPeriod, basisAmount)
      row.conclusion = _buildConclusion(direction, row.isCrossPeriod, dd, rd, cd)
    } else {
      // 缺少记账日/原始单据日无法按日期判定 → 退化为所属期间比较。
      // 但只有当记账期间与所属期间【两侧证据齐全】时才可下"正常/跨期"结论；
      // 任一侧缺失（如自动提取仅得记账侧、原始单据未取得）一律判"证据不完整"，
      // 不得假绿为"正常"（自动提取到记账凭证 ≠ 截止测试完成）。
      const bothPeriods = !!(row.recordPeriod && row.belongPeriod)
      if (bothPeriods) {
        const periodCross = row.recordPeriod !== row.belongPeriod
        row.isCrossPeriod = periodCross
        const basisAmount = direction === 'forward'
          ? (row.amount || row.documentAmount)
          : (row.documentAmount || row.amount)
        row.crossPeriodAmount = calcCrossPeriodAmount(periodCross, basisAmount)
        row.conclusion = periodCross ? '跨期' : '正常'
      } else {
        row.isCrossPeriod = false
        row.crossPeriodAmount = 0
        row.conclusion = '证据不完整'
      }
    }

    row.side = _resolveSide(direction, row, criteria.cutoffDate)
  }

  function _createEmptyRow(
    direction: CutoffDirection,
    criteria: CutoffSampleCriteria,
    data?: Partial<CutoffRow>,
  ): CutoffRow {
    const row: CutoffRow = {
      side: 'unsorted',
      recordDate: data?.recordDate ?? '',
      voucherNo: data?.voucherNo ?? '',
      amount: data?.amount ?? 0,
      description: data?.description ?? '',
      documentNo: data?.documentNo ?? '',
      documentDate: data?.documentDate ?? '',
      // 原始单据金额不得自动复制账面金额（会制造天然一致=审计假绿），仅显式传入时采用
      documentAmount: data?.documentAmount ?? 0,
      recordPeriod: data?.recordPeriod ?? '',
      belongPeriod: data?.belongPeriod ?? '',
      dateDiff: 0,
      isLagAnomaly: false,
      isCrossPeriod: false,
      crossPeriodAmount: 0,
      conclusion: '正常',
    }
    _recalcFormulas(row, direction, criteria)
    return row
  }

  function _deserializeRows(
    data: any[],
    direction: CutoffDirection,
    criteria: CutoffSampleCriteria,
  ): CutoffRow[] {
    return data.map((raw: any) => {
      const amount = Number(raw.amount) || 0
      const row: CutoffRow = {
        side: 'unsorted',
        recordDate: String(raw.recordDate ?? raw.bookingDate ?? ''),
        voucherNo: String(raw.voucherNo ?? ''),
        amount,
        description: String(raw.description ?? raw.expenseType ?? ''),
        documentNo: String(raw.documentNo ?? ''),
        documentDate: String(raw.documentDate ?? ''),
        // 反序列化同样不回退账面金额，缺原始单据金额则为 0（证据不完整）
        documentAmount: Number(raw.documentAmount ?? 0) || 0,
        recordPeriod: String(raw.recordPeriod ?? raw.period ?? raw.bookingPeriod ?? ''),
        belongPeriod: String(raw.belongPeriod ?? ''),
        dateDiff: 0,
        isLagAnomaly: false,
        isCrossPeriod: false,
        crossPeriodAmount: 0,
        conclusion: '正常',
      }
      _recalcFormulas(row, direction, criteria)
      return withRowMeta(row, raw)
    })
  }

  function _panelFilters(raw: Record<string, unknown>): Partial<CutoffSampleCriteria> {
    const out: Partial<CutoffSampleCriteria> = {}
    if (raw.directionFilter === 'debit' || raw.directionFilter === 'credit' || raw.directionFilter === 'all') {
      out.directionFilter = raw.directionFilter
    }
    if (Array.isArray(raw.voucherTypeFilter)) out.voucherTypeFilter = raw.voucherTypeFilter.map((v) => String(v))
    if (typeof raw.summaryKeyword === 'string' && raw.summaryKeyword) out.summaryKeyword = raw.summaryKeyword
    if (typeof raw.excludeExtracted === 'boolean') out.excludeExtracted = raw.excludeExtracted
    return out
  }

  /**
   * `own` = 本表 criteria 键；`shared` = 共享键（本表键读不到时回退，与后端同口径）。
   * 取侧只认本表键：共享键由两张表共用，取侧两张表默认相反，不从共享键读。
   */
  function _deserializeCriteria(own: any, shared: any, fallbackDays: number, side: CutoffWindowSide): CutoffSampleCriteria {
    const raw = own && typeof own === 'object' ? own : shared
    if (!raw || typeof raw !== 'object') {
      return { ...DEFAULT_CRITERIA_BASE, daysBefore: fallbackDays, daysAfter: fallbackDays, windowSide: side }
    }
    return {
      cutoffDate: String(raw.cutoffDate ?? ''),
      daysBefore: Math.max(1, Number(raw.daysBefore) || fallbackDays),
      daysAfter: Math.max(1, Number(raw.daysAfter) || fallbackDays),
      amountThreshold: Math.max(0, Number(raw.amountThreshold) || 0),
      firstYearClient: Boolean(raw.firstYearClient),
      excludeClosing: excludeClosingOf(raw.excludeClosing),
      windowSide: windowSideOf(own && typeof own === 'object' ? own.windowSide : undefined, side),
      ..._panelFilters(raw),
    }
  }

  /** 共享键只放两表共用的字段（不含取侧） */
  function _sharedShape(c: CutoffSampleCriteria): Omit<CutoffSampleCriteria, 'windowSide'> {
    const { windowSide: _side, ...rest } = c
    return rest
  }

  function _persistShape(row: CutoffRow) {
    return {
      recordDate: row.recordDate,
      voucherNo: row.voucherNo,
      amount: row.amount,
      description: row.description,
      documentNo: row.documentNo,
      documentDate: row.documentDate,
      documentAmount: row.documentAmount,
      recordPeriod: row.recordPeriod,
      belongPeriod: row.belongPeriod,
    }
  }

  function _persistSharedCriteria(): void {
    if (!config.sharedCriteriaKey) return
    const shared = {
      cutoffDate: forwardCriteria.value.cutoffDate || backwardCriteria.value.cutoffDate,
      daysBefore: forwardCriteria.value.daysBefore,
      daysAfter: forwardCriteria.value.daysAfter,
      amountThreshold: forwardCriteria.value.amountThreshold,
      firstYearClient: forwardCriteria.value.firstYearClient,
      excludeClosing: forwardCriteria.value.excludeClosing,
    }
    allResponses.value.set(config.sharedCriteriaKey, {
      item_id: config.sharedCriteriaKey,
      conclusion: null,
      remark: JSON.stringify(shared),
    })
  }

  function _loadFromResponses(): void {
    const sharedRaw = config.sharedCriteriaKey ? _getJson(config.sharedCriteriaKey) : null
    const fc = _deserializeCriteria(_getJson(config.forwardCriteriaKey), sharedRaw, defaultDays, _defaultSide('forward'))
    const bc = _deserializeCriteria(_getJson(config.backwardCriteriaKey), sharedRaw, defaultDays, _defaultSide('backward'))
    forwardCriteria.value = fc
    backwardCriteria.value = bc

    const forwardData = _getJson(config.forwardRowsKey)
    forwardRows.value = Array.isArray(forwardData) && forwardData.length > 0
      ? _deserializeRows(forwardData, 'forward', fc)
      : []

    const backwardData = _getJson(config.backwardRowsKey)
    backwardRows.value = Array.isArray(backwardData) && backwardData.length > 0
      ? _deserializeRows(backwardData, 'backward', bc)
      : []
    voucherFill.markLoaded()
  }

  /**
   * 共享回填函数的待写入项 → 截止测试行（spec voucher-identity-writeback-and-audit-phase 任务 12）：记账日期、
   * 凭证号、账面金额（样本自己那一栏，借方优先，红字带符号照记）、摘要；单据日期 / 金额留空，查原件后补填。
   * 原实现只取借方金额，贷方样本金额为 0
   */
  function _rowFromPrepared(item: PreparedItem, direction: CutoffDirection): CutoffRow {
    const s = sampleOf(item)
    const date = String(s.voucherDate ?? '')
    return _createEmptyRow(direction, direction === 'forward' ? forwardCriteria.value : backwardCriteria.value, {
      recordDate: date,
      voucherNo: String(s.voucherNo ?? ''),
      amount: assetAmount(item, 'debit'),
      recordPeriod: _extractPeriod(date),
      description: String(s.summary ?? ''),
    })
  }

  // 抽凭回填 / 撤销 / 年审阶段预审行只读：共享回填函数（两张表：账→单据、单据→账，各宿主只回填自己那张）
  const voucherFill = useVoucherCheckFill<CutoffRow>({
    projectId: () => projectId.value,
    tables: { forward: forwardRows, backward: backwardRows },
    policy: 'join',
    mapSampleToRow: (item, key) => _rowFromPrepared(item, key as CutoffDirection),
    persist: () => { _scheduleAutoSave() },
    hasUserContent: r => !!(r.documentNo || r.documentDate || r.documentAmount || r.belongPeriod),
    // 旧行（没有 `_gt`）身份：凭证号 + 记账日期 + 账面金额（原实现只取借方金额）
    legacy: r => assetLegacyKey(r.voucherNo, r.recordDate, r.amount),
  })

  watch(allResponses, () => _loadFromResponses(), { immediate: true })

  function _filterSide(rows: CutoffRow[], side: CutoffRow['side']) {
    return rows.filter((r) => r.side === side)
  }

  const forwardBeforeRows = computed(() => _filterSide(forwardRows.value, 'before'))
  const forwardAfterRows = computed(() => _filterSide(forwardRows.value, 'after'))
  const forwardUnsortedRows = computed(() => _filterSide(forwardRows.value, 'unsorted'))
  const backwardBeforeRows = computed(() => _filterSide(backwardRows.value, 'before'))
  const backwardAfterRows = computed(() => _filterSide(backwardRows.value, 'after'))
  const backwardUnsortedRows = computed(() => _filterSide(backwardRows.value, 'unsorted'))

  const forwardCrossPeriodCount = computed(() => forwardRows.value.filter((r) => r.isCrossPeriod).length)
  const backwardCrossPeriodCount = computed(() => backwardRows.value.filter((r) => r.isCrossPeriod).length)
  const forwardCrossPeriodAmount = computed(() =>
    forwardRows.value.reduce((s, r) => s + (r.crossPeriodAmount || 0), 0),
  )
  const backwardCrossPeriodAmount = computed(() =>
    backwardRows.value.reduce((s, r) => s + (r.crossPeriodAmount || 0), 0),
  )

  const amountMismatchCount = computed(() =>
    [...forwardRows.value, ...backwardRows.value].filter((r) => amountMismatch(r)).length,
  )
  const lagAnomalyCount = computed(() =>
    [...forwardRows.value, ...backwardRows.value].filter((r) => r.isLagAnomaly).length,
  )
  const crossCheckSummary = computed(() =>
    buildCutoffCrossCheck(forwardRows.value, backwardRows.value),
  )
  const priorPeriodCutoffDateVal = computed(() =>
    priorPeriodCutoffDate(forwardCriteria.value.cutoffDate || backwardCriteria.value.cutoffDate),
  )

  function addForwardRow(data?: Partial<CutoffRow>): void {
    forwardRows.value.push(_createEmptyRow('forward', forwardCriteria.value, data))
    _scheduleAutoSave('forward')
  }

  function addBackwardRow(data?: Partial<CutoffRow>): void {
    backwardRows.value.push(_createEmptyRow('backward', backwardCriteria.value, data))
    _scheduleAutoSave('backward')
  }

  function removeForwardRow(index: number): void {
    if (index < 0 || index >= forwardRows.value.length) return
    if (voucherFill.isRowLocked(forwardRows.value[index])) return
    forwardRows.value.splice(index, 1)
    _scheduleAutoSave('forward')
  }

  function removeBackwardRow(index: number): void {
    if (index < 0 || index >= backwardRows.value.length) return
    if (voucherFill.isRowLocked(backwardRows.value[index])) return
    backwardRows.value.splice(index, 1)
    _scheduleAutoSave('backward')
  }

  function _updateRow(
    row: CutoffRow,
    field: string,
    value: any,
    direction: CutoffDirection,
    criteria: CutoffSampleCriteria,
  ): void {
    if (voucherFill.isRowLocked(row)) return
    switch (field) {
      case 'recordDate':
        row.recordDate = String(value ?? '')
        if (!row.recordPeriod) row.recordPeriod = _extractPeriod(row.recordDate)
        break
      case 'voucherNo':
        row.voucherNo = String(value ?? '')
        _scheduleAutoSave(direction)
        return
      case 'amount':
        // 仅更新账面金额；原始单据金额需审计师独立录入，不自动同步（避免假绿）
        row.amount = Number(value) || 0
        break
      case 'description':
        row.description = String(value ?? '')
        _scheduleAutoSave(direction)
        return
      case 'documentNo':
        row.documentNo = String(value ?? '')
        _scheduleAutoSave(direction)
        return
      case 'documentDate':
        row.documentDate = String(value ?? '')
        if (!row.belongPeriod) row.belongPeriod = _extractPeriod(row.documentDate)
        break
      case 'documentAmount':
        row.documentAmount = Number(value) || 0
        break
      case 'recordPeriod':
        row.recordPeriod = String(value ?? '')
        break
      case 'belongPeriod':
        row.belongPeriod = String(value ?? '')
        break
      default:
        return
    }
    _recalcFormulas(row, direction, criteria)
    _scheduleAutoSave(direction)
  }

  function updateForwardRow(index: number, field: string, value: any): void {
    if (index < 0 || index >= forwardRows.value.length) return
    _updateRow(forwardRows.value[index], field, value, 'forward', forwardCriteria.value)
  }

  function updateBackwardRow(index: number, field: string, value: any): void {
    if (index < 0 || index >= backwardRows.value.length) return
    _updateRow(backwardRows.value[index], field, value, 'backward', backwardCriteria.value)
  }

  function _recalcAll(direction: CutoffDirection): void {
    if (direction === 'forward') {
      for (const row of forwardRows.value) _recalcFormulas(row, 'forward', forwardCriteria.value)
    } else {
      for (const row of backwardRows.value) _recalcFormulas(row, 'backward', backwardCriteria.value)
    }
  }

  function _applyCriteria(
    target: 'forward' | 'backward',
    patch: Partial<CutoffSampleCriteria>,
    skipPeerSync: boolean,
  ): void {
    const refObj = target === 'forward' ? forwardCriteria : backwardCriteria
    refObj.value = {
      ...refObj.value,
      ...patch,
      daysBefore: Math.max(1, Number(patch.daysBefore ?? refObj.value.daysBefore) || 1),
      daysAfter: Math.max(1, Number(patch.daysAfter ?? refObj.value.daysAfter) || 1),
      amountThreshold: Math.max(0, Number(patch.amountThreshold ?? refObj.value.amountThreshold) || 0),
    }
    _recalcAll(target)
    _persistSharedCriteria()
    _scheduleAutoSave(target)
    if (syncCriteriaPeer && !skipPeerSync) {
      syncCriteriaToPeer(target, true)
    }
  }

  function updateForwardCriteria(patch: Partial<CutoffSampleCriteria>): void {
    _applyCriteria('forward', patch, false)
  }

  function updateBackwardCriteria(patch: Partial<CutoffSampleCriteria>): void {
    _applyCriteria('backward', patch, false)
  }

  function syncCriteriaToPeer(source: CutoffDirection, silent = false): void {
    const src = source === 'forward' ? forwardCriteria.value : backwardCriteria.value
    const patch: Partial<CutoffSampleCriteria> = {
      cutoffDate: src.cutoffDate,
      daysBefore: src.daysBefore,
      daysAfter: src.daysAfter,
      amountThreshold: src.amountThreshold,
      firstYearClient: src.firstYearClient,
      // 结转排除随对向同步；取侧两表默认相反，不同步（R4.3 / R4.13）
      excludeClosing: src.excludeClosing,
    }
    if (source === 'forward') _applyCriteria('backward', patch, true)
    else _applyCriteria('forward', patch, true)
    _persistSharedCriteria()
    _scheduleAutoSave()
    if (!silent) ElMessage.success('样本选取标准已同步至对向截止底稿')
  }

  async function loadFromAutoSampling(direction: CutoffDirection): Promise<void> {
    if (!projectId.value) {
      ElMessage.warning('项目ID无效，无法自动提取样本')
      return
    }

    const criteria = direction === 'forward' ? forwardCriteria.value : backwardCriteria.value
    const daysBefore = criteria.daysBefore || defaultDays
    const daysAfter = criteria.daysAfter || defaultDays
    // year 从截止日推导，回退项目年度；截止方向（forward/backward）由客户端分段处理，
    // 后端只需返回窗口内凭证，故不再传 direction。
    const yr = Number(String(criteria.cutoffDate || '').slice(0, 4)) || Number(_resolveYear()) || null
    if (yr == null) {
      ElMessage.warning('未设置审计年度，无法自动提取样本')
      return
    }

    const itemId = direction === 'forward' ? config.forwardRowsKey : config.backwardRowsKey
    const wpId = String(toValue(params.workpaperId) ?? '') || ''
    try {
      // 真实端点：POST /sampling/cutoff-test（提取期末±N天序时账交易）。
      // 旧代码调 POST /ledger/cutoff-samples 为不存在端点，导致 I2/I6「自动提取」恒 404 失败。
      const res = await http.post(
        `/api/projects/${projectId.value}/sampling/cutoff-test`,
        {
          account_codes: _accountCodes(),
          year: yr,
          days_before: daysBefore,
          days_after: daysAfter,
          // 取侧决定实际查询区间（pre 截止日前 N 天~当天，post 次日~后 M 天，R4.13）
          window_side: criteria.windowSide,
          exclude_closing: criteria.excludeClosing,
          amount_threshold: criteria.amountThreshold || 0,
          // 传显式截止基准日，后端据此取窗口（期中/短期/非自然年度项目）；
          // 缺省时后端回退 year-12-31。
          cutoff_date: criteria.cutoffDate || undefined,
          // 给了底稿：按本表排除已抽（页面截止与一键抽凭互相排除，ADR-13）
          ...(wpId ? { workpaper_id: wpId, exclude_extracted: true, item_id: itemId } : {}),
        },
      )

      const payload = (res as any).data?.data ?? (res as any).data ?? {}
      const rawEntries: any[] = Array.isArray(payload)
        ? payload
        : Array.isArray(payload.entries)
          ? payload.entries
          : Array.isArray(payload.items)
            ? payload.items
            : []

      const windowText = String(payload?.window ?? '') || `截止日${_sideText(criteria.windowSide, daysBefore, daysAfter)}`
      if (rawEntries.length === 0) {
        ElMessage.info(`未找到窗口（${windowText}）内的序时账样本`)
        return
      }

      // 归一化金额（借优先取贷）供 importExtractedVouchers 读取
      const items = rawEntries.map((e: any) => ({
        ...e,
        amount: Number(e.amount ?? e.debit_amount ?? 0) || Number(e.credit_amount ?? 0) || 0,
      }))

      const before = direction === 'forward' ? forwardRows.value : backwardRows.value
      const beforeData = before.map(r => withRowMeta(_persistShape(r), r))
      importExtractedVouchers(direction, items, { fillDocumentDate: false })
      const dirLabel = direction === 'forward' ? '账→单据' : '单据→账'
      ElMessage.success(`${dirLabel}：已导入 ${items.length} 笔样本（${windowText}，请补录单据日期后判定跨期）`)
      if (wpId) await _logCutoffFill(wpId, itemId, criteria, items, rawEntries.length, beforeData)
    } catch (err: any) {
      ElMessage.error(err?.message || '自动提取样本失败，请降级手工输入')
    }
  }

  function _sideText(side: CutoffWindowSide, before: number, after: number): string {
    if (side === 'pre') return `前 ${before} 天`
    if (side === 'post') return `后 ${after} 天`
    return `前 ${before} 天、后 ${after} 天`
  }

  /**
   * 自动提取留痕（R4.14 / ADR-13）：经 cutoff-fill 记一条 cutoff 类日志（带本表 item_id 与样本身份），
   * 一键抽凭写本表时排除这些分录，凭证影像逐笔提示也算上它们。留痕失败不撤回已导入的行，只提示。
   */
  async function _logCutoffFill(
    wpId: string, itemId: string, criteria: CutoffSampleCriteria, items: any[], total: number, beforeData: any[],
  ): Promise<void> {
    const keys = [...new Set(items.map(e => e.voucher_key).filter((x: unknown): x is string => !!x))]
    const fps = items.every(e => e.line_fp) ? [...new Set(items.map(e => String(e.line_fp)))] : []
    try {
      await http.post(`/api/projects/${projectId.value}/sampling/cutoff-fill`, {
        project_id: projectId.value,
        workpaper_id: wpId,
        extraction_type: 'cutoff',
        extraction_criteria: { ...criteria, account_codes: _accountCodes(), item_id: itemId },
        total_matched: total,
        filled_count: items.length,
        fill_mode: 'append',
        before_data: beforeData,
        filled_voucher_keys: keys,
        filled_line_fps: fps,
        filled_voucher_nos: items.map(e => String(e.voucher_no ?? '')).filter(Boolean),
      })
    } catch {
      ElMessage.warning('样本已导入，但提取留痕失败：一键抽凭可能再次抽到这些分录')
    }
  }

  function importExtractedVouchers(
    direction: CutoffDirection,
    items: any[],
    opts?: { fillDocumentDate?: boolean },
  ): void {
    const fillDoc = opts?.fillDocumentDate ?? false
    const criteria = direction === 'forward' ? forwardCriteria.value : backwardCriteria.value
    const newRows: CutoffRow[] = items.map((item: any) => {
      const amount = Number(item.amount ?? item.debit_amount ?? item.debitAmount ?? 0)
      const explicitDocDate = item.document_date ?? item.documentDate ?? ''
      return _createEmptyRow(direction, criteria, {
        recordDate: item.voucher_date ?? item.voucherDate ?? item.record_date ?? item.bookingDate ?? '',
        amount,
        recordPeriod: item.record_period ?? item.recordPeriod ?? _extractPeriod(item.voucher_date ?? ''),
        documentDate: fillDoc ? explicitDocDate : '',
        documentNo: item.document_no ?? item.documentNo ?? item.source_no ?? '',
        documentAmount: fillDoc ? (Number(item.document_amount ?? item.documentAmount ?? amount) || 0) : 0,
        belongPeriod: item.belong_period ?? item.belongPeriod ?? '',
        voucherNo: item.voucher_no ?? item.voucherNo ?? '',
        description: item.summary ?? item.description ?? '',
      })
    })

    if (direction === 'forward') {
      forwardRows.value = [...forwardRows.value, ...newRows]
    } else {
      backwardRows.value = [...backwardRows.value, ...newRows]
    }
    _scheduleAutoSave(direction)
  }

  async function save(direction?: CutoffDirection): Promise<void> {
    const saveForward = !direction || direction === 'forward'
    const saveBackward = !direction || direction === 'backward'

    if (saveForward) {
      await saveResponses(config.forwardSheetCode, {
        [config.forwardRowsKey]: voucherFill.guardPersist(forwardRows.value, 'forward').map(r => withRowMeta(_persistShape(r), r)),
        [config.forwardCriteriaKey]: { ...forwardCriteria.value },
        ...(config.sharedCriteriaKey ? { [config.sharedCriteriaKey]: _sharedShape(forwardCriteria.value) } : {}),
      })
    }
    if (saveBackward) {
      await saveResponses(config.backwardSheetCode, {
        [config.backwardRowsKey]: voucherFill.guardPersist(backwardRows.value, 'backward').map(r => withRowMeta(_persistShape(r), r)),
        [config.backwardCriteriaKey]: { ...backwardCriteria.value },
        ...(config.sharedCriteriaKey ? { [config.sharedCriteriaKey]: _sharedShape(backwardCriteria.value) } : {}),
      })
    }
  }

  /** 项目审计期末（截止日默认值，R4.1：不再拼「年度-12-31」） */
  const projectPeriodEnd = ref('')
  void loadProjectPeriodEnd(projectId.value).then((d) => {
    projectPeriodEnd.value = d
    if (d && !forwardCriteria.value.cutoffDate && !backwardCriteria.value.cutoffDate) syncCutoffDateFromProject()
  })

  function syncCutoffDateFromProject(): string {
    // 页面已存的资产负债表日键优先，其次项目审计期末
    const date = resolveDefaultCutoffDate({ allResponses: allResponses.value }) || projectPeriodEnd.value
    if (!forwardCriteria.value.cutoffDate && !backwardCriteria.value.cutoffDate) {
      if (date) {
        updateForwardCriteria({ cutoffDate: date })
        updateBackwardCriteria({ cutoffDate: date })
      }
    } else if (forwardCriteria.value.cutoffDate && !backwardCriteria.value.cutoffDate) {
      updateBackwardCriteria({ cutoffDate: forwardCriteria.value.cutoffDate })
    } else if (backwardCriteria.value.cutoffDate && !forwardCriteria.value.cutoffDate) {
      updateForwardCriteria({ cutoffDate: backwardCriteria.value.cutoffDate })
    }
    return forwardCriteria.value.cutoffDate || backwardCriteria.value.cutoffDate || date
  }

  function expandTestWindow(direction: CutoffDirection, days = 30): void {
    const patch = {
      daysBefore: Math.max(days, defaultDays),
      daysAfter: Math.max(days, defaultDays),
    }
    if (direction === 'forward') updateForwardCriteria(patch)
    else updateBackwardCriteria(patch)
    ElMessage.success(`已将${direction === 'forward' ? '账→单据' : '单据→账'}测试窗口扩大至前后各 ${patch.daysBefore} 天`)
  }

  const needsExpandHint = computed(() =>
    forwardCrossPeriodCount.value > 0 || backwardCrossPeriodCount.value > 0,
  )

  async function _appendDraftRow(draft: {
    description: string
    debitAmount?: number
    creditAmount?: number
    indexRef?: string
    remark?: string
  }): Promise<void> {
    const existing = parseResponseArray(allResponses.value.get(config.adjustmentRowsKey))
    const rowId = `${config.adjustmentSheetCode.toLowerCase()}-draft-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`
    const debit = Number(draft.debitAmount) || 0
    const credit = Number(draft.creditAmount) || 0
    const next = [
      ...existing,
      {
        rowId,
        seq: existing.length + 1,
        description: draft.description,
        category: '账项调整',
        entryType: 'AJE',
        reportItem: config.draftDefaults.reportItem,
        accountCode: _accountCodes()[0] || config.draftDefaults.accountCode,
        accountName: config.draftDefaults.accountName,
        noteItem: '',
        debitAmount: debit,
        creditAmount: credit,
        indexRef: draft.indexRef ?? config.draftDefaults.defaultIndexRef,
        remark: draft.remark ?? '来源:截止跨期一键生成，请复核借贷方向与对方科目',
      },
    ]
    const payload = JSON.stringify(next)
    allResponses.value.set(config.adjustmentRowsKey, { item_id: config.adjustmentRowsKey, conclusion: null, remark: payload })
    await saveResponses(config.adjustmentSheetCode, { [config.adjustmentRowsKey]: payload })
  }

  async function draftAjeFromCrossPeriod(direction: CutoffDirection): Promise<number> {
    const rows = direction === 'forward' ? forwardRows.value : backwardRows.value
    const crossing = rows.filter((r) => r.isCrossPeriod)
    if (!crossing.length) {
      ElMessage.info('当前无跨期样本，无需生成调整')
      return 0
    }

    const groups = new Map<string, CutoffRow[]>()
    for (const row of crossing) {
      const key = row.conclusion || '跨期'
      if (!groups.has(key)) groups.set(key, [])
      groups.get(key)!.push(row)
    }

    let added = 0
    const sheetLabel = direction === 'forward' ? config.forwardSheetCode : config.backwardSheetCode
    for (const [conclusion, group] of groups) {
      const amount = group.reduce((s, r) => s + (r.crossPeriodAmount || 0), 0)
      const isUnderstatement = /漏记|少计/.test(conclusion)
      await _appendDraftRow({
        description: `${sheetLabel} ${conclusion} ${group.length}笔，合计 ${amount}`,
        debitAmount: isUnderstatement ? amount : 0,
        creditAmount: isUnderstatement ? 0 : amount,
        indexRef: sheetLabel,
        remark: `结论类型:${conclusion}；来源:截止跨期分组生成；请复核对方科目(应付/库存/在建等)`,
      })
      added += 1
    }

    // 跨期既落 AJE 草稿，也推送 A13 错报汇总（对齐 K9-6/7；crossWpEventBridge 白名单事件）。
    // wpCode 从科目所属循环推导（adjustmentSheetCode 如 'I2-3' → 'I2'）。
    const cycleWp = String(config.adjustmentSheetCode || sheetLabel).split('-')[0] || sheetLabel
    try {
      eventBus.emit('a13:push-misstatement' as any, {
        wpCode: cycleWp,
        accountCode: _accountCodes()[0] || config.accountCode,
        projectId: projectId.value,
        source: sheetLabel,
        items: crossing.map((r) => ({
          voucherNo: r.voucherNo || '',
          amount: Number(r.crossPeriodAmount || r.amount || 0),
          description: `截止跨期（记账${r.recordDate || '-'}/单据${r.documentDate || '-'}）${r.description || '截止性异常'}`.trim(),
          indexRef: sheetLabel,
        })),
        timestamp: Date.now(),
      })
    } catch {
      // 推送失败不阻塞 AJE 草稿生成
    }

    ElMessage.success(`已向 ${config.adjustmentSheetCode} 生成 ${added} 条分组调整草稿（共 ${crossing.length} 笔跨期），并推送 A13 错报汇总`)
    return added
  }

  async function persistCompletion(direction: CutoffDirection): Promise<void> {
    const rows = direction === 'forward' ? forwardRows.value : backwardRows.value
    const count = direction === 'forward' ? forwardCrossPeriodCount.value : backwardCrossPeriodCount.value
    const total = rows.length
    // 证据不完整行数：缺记账侧/原始单据侧独立证据的样本，未闭环不得判完成
    const incompleteCount = rows.filter((r) => r.conclusion === '证据不完整').length
    const hasConclusion = Boolean(allResponses.value.get(`${direction === 'forward' ? config.forwardSheetCode : config.backwardSheetCode}-audit-conclusion`)?.remark)
    const progress = total > 0
      ? Math.min(100, (hasConclusion ? 90 : 50) + Math.min(10, total))
      : 5
    const sheetCode = direction === 'forward' ? config.forwardSheetCode : config.backwardSheetCode
    await writeSheetCompletionMarker({
      allResponses: allResponses.value,
      saveResponse: saveResponses,
      sheetCode,
      // 证据不完整时压低进度，避免"看似接近完成"误导
      progress: total > 0 ? (incompleteCount > 0 ? Math.min(progress, 70) : progress) : 5,
      // 完成门禁：有样本 + 无跨期未决 + 无证据不完整 + 已填审计结论
      ok: total > 0 && count === 0 && incompleteCount === 0 && hasConclusion,
      detail: {
        sampleCount: total,
        crossPeriodCount: count,
        amountMismatchCount: amountMismatchCount.value,
        incompleteEvidenceCount: incompleteCount,
      },
    })
  }

  watch(allResponses, () => {
    if (!forwardCriteria.value.cutoffDate && !backwardCriteria.value.cutoffDate) {
      syncCutoffDateFromProject()
    }
  }, { immediate: true })

  return {
    forwardRows,
    backwardRows,
    forwardCriteria,
    backwardCriteria,
    forwardBeforeRows,
    forwardAfterRows,
    forwardUnsortedRows,
    backwardBeforeRows,
    backwardAfterRows,
    backwardUnsortedRows,
    forwardCrossPeriodCount,
    backwardCrossPeriodCount,
    forwardCrossPeriodAmount,
    backwardCrossPeriodAmount,
    amountMismatchCount,
    lagAnomalyCount,
    crossCheckSummary,
    priorPeriodCutoffDate: priorPeriodCutoffDateVal,
    addForwardRow,
    addBackwardRow,
    removeForwardRow,
    removeBackwardRow,
    updateForwardRow,
    updateBackwardRow,
    updateForwardCriteria,
    updateBackwardCriteria,
    syncCriteriaToPeer,
    loadFromAutoSampling,
    importExtractedVouchers,
    save,
    syncCutoffDateFromProject,
    expandTestWindow,
    draftAjeFromCrossPeriod,
    persistCompletion,
    needsExpandHint,
    flushAutoSave,
    onEngineFilled: (direction, payload) => voucherFill.onEngineFilled(payload, { tables: [direction] }),
    onUndoRequest: payload => voucherFill.onUndoRequest(payload),
    isVoucherRowLocked: voucherFill.isRowLocked,
    voucherFillReady: voucherFill.ready,
  }
}

export default useCycleCutoff
