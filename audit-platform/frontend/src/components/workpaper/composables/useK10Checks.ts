/**
 * useK10Checks — K10-5应收政府补助 + K10-6综合检查表共用逻辑
 *
 * Spec: .kiro/specs/k10-other-income/
 * Task: 3.4
 * Requirements: 5.1-5.4
 *
 * 职责：
 * - K10-5应收政府补助检查：批文依据/收款权利确凿性/预期可收回/确认时点
 * - K10-6综合检查表：逐项"合规/不合规/不适用"判断（含分类正确性：
 *   与日常活动相关计其他收益 vs 与日常活动无关计营业外收入）
 * - 检查覆盖率计算（K10-6: 检查金额合计/明细合计）
 * - 不合规项红色高亮 + 摘要统计
 *
 * Item IDs:
 * - "K10-5-check-rows": 应收政府补助检查行（JSON-packed）
 * - "K10-6-check-rows": 综合检查行（JSON-packed）
 * - "K10-6-coverage-rate": 检查覆盖率
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { useVoucherCheckFill, withRowMeta, type EngineFilledPayload, type FillSample, type PreparedItem } from './shared/voucherCheckFill'
import { assetAmount, assetLegacyKey, sampleOf } from './assetVoucherFill'
import { parseNum, calcSubtotal } from './useK10FormulaEngine'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 检查状态 */
export type CheckStatus = '合规' | '不合规' | '不适用'

/** K10-5 应收政府补助检查行 */
export interface K10ReceivableCheckRow {
  rowKey: string
  /** 补助项目 */
  projectName: string
  /** 批文依据 */
  documentBasis: string
  /** 收款权利确凿性 */
  receivableRight: CheckStatus
  /** 预期可收回性 */
  expectedRecoverable: CheckStatus
  /** 确认时点合理性 */
  recognitionTiming: CheckStatus
  /** 金额（期末应收补助） */
  amount: number
  /** 期后实际收款金额（核对银行回单/收款凭证，佐证收款权利确凿性） */
  postCollectionAmount: number
  /** 备注 */
  remark: string
  /** 可编辑标记 */
  isEditable: boolean
}

/** K10-6 综合检查行 */
export interface K10IncomeCheckRow {
  rowKey: string
  /** 检查项目名称 */
  checkItem: string
  /** 检查金额 */
  checkAmount: number
  /** 分类判断（其他收益/营业外收入） */
  classification: string
  /** 分类正确性 */
  classificationCorrect: CheckStatus
  /** 确认条件满足 */
  conditionMet: CheckStatus
  /** 总体结论 */
  overallStatus: CheckStatus
  /** 备注 */
  remark: string
  /** 可编辑标记 */
  isEditable: boolean
}

/** 检查统计摘要 */
export interface CheckSummary {
  total: number
  compliant: number
  nonCompliant: number
  notApplicable: number
  /** 不合规项目列表（用于红色摘要提示） */
  nonCompliantItems: string[]
}

export interface UseK10ChecksParams {
  allResponses: Ref<Map<string, any>>
  projectId: Ref<string>
  wpId: Ref<string>
  /** 区分使用场景：'K10-5' 或 'K10-6' */
  sheetKey: 'K10-5' | 'K10-6'
  isReadonly?: Ref<boolean>
  onSave?: (itemId: string, value: any) => void
}

// ─── 纯函数：总体结论派生 ─────────────────────────────────────────────────────

/**
 * 由分类正确性 + 确认条件派生总体结论：
 * - 任一"不合规" → 不合规
 * - 两项均"不适用" → 不适用
 * - 否则 → 合规
 *
 * @formula 分类正确性 + 确认条件满足 派生(任一不合规→不合规)
 * @name 总体结论
 * @category logic_check
 * @sheet K10-6
 * @id k10-6.derive-overall-status
 * @order 10
 * @source 综合检查结论（deriveOverallStatus）
 */
export function deriveOverallStatus(classificationCorrect: CheckStatus, conditionMet: CheckStatus): CheckStatus {
  if (classificationCorrect === '不合规' || conditionMet === '不合规') return '不合规'
  if (classificationCorrect === '不适用' && conditionMet === '不适用') return '不适用'
  return '合规'
}

/**
 * K10-5 应收补助综合结论：由 收款权利/预期可收回/确认时点 三项派生
 * - 任一"不合规" → 不合规
 * - 三项均"不适用" → 不适用
 * - 否则 → 合规
 *
 * @formula 收款权利 + 预期可收回 + 确认时点 三项派生(任一不合规→不合规)
 * @name 综合结论
 * @category logic_check
 * @sheet K10-5
 * @id k10-5.derive-receivable-status
 * @order 10
 * @source 应收补助综合判断（deriveReceivableStatus）
 */
export function deriveReceivableStatus(
  receivableRight: CheckStatus, expectedRecoverable: CheckStatus, recognitionTiming: CheckStatus,
): CheckStatus {
  const statuses = [receivableRight, expectedRecoverable, recognitionTiming]
  if (statuses.includes('不合规')) return '不合规'
  if (statuses.every(s => s === '不适用')) return '不适用'
  return '合规'
}

/** 期后收款状态（核对实际收款佐证应收补助可收回性） */
export type CollectionStatus = '已收回' | '部分收回' | '未收回'
/**
 * @formula 已收回(期后≥应收) / 部分收回 / 未收回
 * @name 期后收款状态
 * @category logic_check
 * @sheet K10-5
 * @id k10-5.derive-collection-status
 * @order 20
 * @source 核对期后实际收款佐证可收回性（deriveCollectionStatus）
 */
export function deriveCollectionStatus(amount: number, postCollectionAmount: number): CollectionStatus {
  if (amount > 0 && postCollectionAmount >= amount) return '已收回'
  if (postCollectionAmount > 0) return '部分收回'
  return '未收回'
}

/** K10-6 行上已改过两项判断（替换与撤销抽凭时据此先确认；缺省「不适用」与回填写的备注不算） */
export function hasK10IncomeCheckContent(r: K10IncomeCheckRow): boolean {
  return r.classificationCorrect !== '不适用' || r.conditionMet !== '不适用'
}

/** K10-6 旧行（没有 `_gt`）身份：备注里的「抽凭：凭证号」+ 检查金额（原实现取绝对值；表里没有凭证日期） */
function k10IncomeLegacy(r: K10IncomeCheckRow): string | null {
  const m = /^抽凭：(\S+)/.exec(String(r.remark ?? ''))
  return m ? assetLegacyKey(m[1], '', r.checkAmount) : null
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useK10Checks(params: UseK10ChecksParams) {
  const { allResponses, projectId, wpId, sheetKey, isReadonly, onSave } = params

  const ROWS_KEY = `${sheetKey}-check-rows`

  // ─── State ─────────────────────────────────────────────────────────────────

  const receivableRows = ref<K10ReceivableCheckRow[]>([])
  const incomeCheckRows = ref<K10IncomeCheckRow[]>([])
  const isChanged = ref(false)

  // K10-6 抽凭回填 / 撤销 / 年审阶段预审行只读：共享回填函数（一笔样本一条检查行，按分录指纹去重）
  const voucherFill = useVoucherCheckFill<K10IncomeCheckRow>({
    projectId,
    tables: incomeCheckRows,
    mapSampleToRow: (item) => _incomeRowFromPrepared(item),
    persist: () => { isChanged.value = true; _persist() },
    hasUserContent: hasK10IncomeCheckContent,
    policy: 'join',
    legacy: k10IncomeLegacy,
    readonly: isReadonly,
  })

  // ─── Load ──────────────────────────────────────────────────────────────────

  function initFromResponses(): void {
    const raw = _getJson(ROWS_KEY)
    if (sheetKey === 'K10-5') {
      receivableRows.value = Array.isArray(raw) ? raw.map(_normalizeReceivableRow) : []
    } else {
      incomeCheckRows.value = Array.isArray(raw) ? raw.map(_normalizeIncomeCheckRow) : []
      // 记下预审行的读入版本（年审阶段保存时据此写回）
      voucherFill.markLoaded()
    }
  }

  function _getJson(itemId: string): any {
    const item = allResponses.value.get(itemId)
    if (!item) return null
    const raw = item.remark ?? item.conclusion
    if (!raw) return null
    try { return JSON.parse(raw) } catch { return raw }
  }

  function _normalizeReceivableRow(raw: any): K10ReceivableCheckRow {
    return {
      rowKey: raw.rowKey ?? `row-${Math.random().toString(36).slice(2, 10)}`,
      projectName: raw.projectName ?? '',
      documentBasis: raw.documentBasis ?? '',
      receivableRight: _toCheckStatus(raw.receivableRight),
      expectedRecoverable: _toCheckStatus(raw.expectedRecoverable),
      recognitionTiming: _toCheckStatus(raw.recognitionTiming),
      amount: parseNum(raw.amount),
      postCollectionAmount: parseNum(raw.postCollectionAmount),
      remark: raw.remark ?? '',
      isEditable: raw.isEditable ?? true,
    }
  }

  function _normalizeIncomeCheckRow(raw: any): K10IncomeCheckRow {
    return withRowMeta({
      rowKey: raw.rowKey ?? `row-${Math.random().toString(36).slice(2, 10)}`,
      checkItem: raw.checkItem ?? '',
      checkAmount: parseNum(raw.checkAmount),
      classification: raw.classification ?? '',
      classificationCorrect: _toCheckStatus(raw.classificationCorrect),
      conditionMet: _toCheckStatus(raw.conditionMet),
      overallStatus: _toCheckStatus(raw.overallStatus),
      remark: raw.remark ?? '',
      isEditable: raw.isEditable ?? true,
    }, raw)
  }

  function _toCheckStatus(val: any): CheckStatus {
    if (val === '合规' || val === '不合规' || val === '不适用') return val
    return '不适用'
  }

  // ─── K10-5: 应收补助检查统计 ──────────────────────────────────────────────

  /**
   * @formula 任一检查项不合规的补助项汇总
   * @name 不合规摘要
   * @category logic_check
   * @sheet K10-5
   * @id k10-5.receivable-summary
   * @order 30
   * @source （receivableSummary）
   */
  const receivableSummary: ComputedRef<CheckSummary> = computed(() => {
    const items = receivableRows.value
    const total = items.length
    const nonCompliantItems: string[] = []
    let compliant = 0
    let nonCompliant = 0
    let notApplicable = 0

    for (const row of items) {
      // 综合判断：任意一项不合规则整行不合规
      const statuses = [row.receivableRight, row.expectedRecoverable, row.recognitionTiming]
      if (statuses.includes('不合规')) {
        nonCompliant++
        nonCompliantItems.push(row.projectName)
      } else if (statuses.every(s => s === '不适用')) {
        notApplicable++
      } else {
        compliant++
      }
    }
    return { total, compliant, nonCompliant, notApplicable, nonCompliantItems }
  })

  // ─── K10-6: 综合检查统计 + 覆盖率 ────────────────────────────────────────

  /**
   * @formula 总体结论不合规的检查项汇总
   * @name 不合规摘要
   * @category logic_check
   * @sheet K10-6
   * @id k10-6.income-check-summary
   * @order 50
   * @source （incomeCheckSummary）
   */
  const incomeCheckSummary: ComputedRef<CheckSummary> = computed(() => {
    const items = incomeCheckRows.value
    const total = items.length
    const nonCompliantItems: string[] = []
    let compliant = 0
    let nonCompliant = 0
    let notApplicable = 0

    for (const row of items) {
      if (row.overallStatus === '不合规') {
        nonCompliant++
        nonCompliantItems.push(row.checkItem)
      } else if (row.overallStatus === '不适用') {
        notApplicable++
      } else {
        compliant++
      }
    }
    return { total, compliant, nonCompliant, notApplicable, nonCompliantItems }
  })

  /**
   * K10-6 检查覆盖率 = 检查金额合计 / 明细合计
   *
   * @formula 检查金额合计 ÷ K10-2 明细合计(K10-2-subtotal)
   * @name 检查覆盖率
   * @category 计算
   * @sheet K10-6
   * @id k10-6.coverage-rate
   * @order 20
   * @source 覆盖率（coverageRate）
   */
  const coverageRate: ComputedRef<number | null> = computed(() => {
    if (sheetKey !== 'K10-6') return null
    const checkTotal = calcSubtotal(incomeCheckRows.value.map(r => r.checkAmount))
    // 明细合计从 K10-2-subtotal 获取
    const detailTotalRaw = allResponses.value.get('K10-2-subtotal')
    const detailTotal = parseNum(detailTotalRaw?.remark ?? detailTotalRaw?.conclusion ?? 0)
    if (detailTotal === 0) return null
    return checkTotal / detailTotal
  })

  // ─── Cell Update ───────────────────────────────────────────────────────────

  function updateReceivableCell(rowKey: string, field: string, value: any): void {
    if (isReadonly?.value) return
    const row = receivableRows.value.find(r => r.rowKey === rowKey)
    if (!row || !row.isEditable) return
    ;(row as any)[field] = value
    isChanged.value = true
    _persist()
  }

  function updateIncomeCheckCell(rowKey: string, field: string, value: any): void {
    if (isReadonly?.value) return
    const row = incomeCheckRows.value.find(r => r.rowKey === rowKey)
    if (!row || !row.isEditable || voucherFill.isRowLocked(row)) return
    ;(row as any)[field] = value
    isChanged.value = true
    _persist()
  }

  // ─── 动态行操作 ────────────────────────────────────────────────────────────

  function addReceivableRow(projectName: string): void {
    if (isReadonly?.value) return
    receivableRows.value.push({
      rowKey: `row-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      projectName,
      documentBasis: '',
      receivableRight: '不适用',
      expectedRecoverable: '不适用',
      recognitionTiming: '不适用',
      amount: 0,
      postCollectionAmount: 0,
      remark: '',
      isEditable: true,
    })
    isChanged.value = true
    _persist()
  }

  function addIncomeCheckRow(checkItem: string): void {
    if (isReadonly?.value) return
    incomeCheckRows.value.push(_blankIncomeRow(checkItem))
    isChanged.value = true
    _persist()
  }

  function _blankIncomeRow(checkItem: string, partial: Partial<K10IncomeCheckRow> = {}): K10IncomeCheckRow {
    return {
      rowKey: `row-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      checkItem,
      checkAmount: parseNum(partial.checkAmount),
      classification: partial.classification ?? '',
      classificationCorrect: _toCheckStatus(partial.classificationCorrect),
      conditionMet: _toCheckStatus(partial.conditionMet),
      overallStatus: _toCheckStatus(partial.overallStatus),
      remark: partial.remark ?? '',
      isEditable: true,
    }
  }

  /**
   * 共享回填函数的待写入项 → K10-6 检查行：检查项目取摘要，检查金额取样本自己那一栏（其他收益在贷方，红字带符号照记；
   * 原实现取绝对值），备注记「抽凭：凭证号」（挂凭导入记「挂凭：」）
   */
  function _incomeRowFromPrepared(item: PreparedItem): K10IncomeCheckRow {
    const s = sampleOf(item)
    const no = String(s.voucherNo ?? '')
    const summary = String(s.summary ?? '').trim()
    return _blankIncomeRow(summary || (no ? `凭证 ${no}` : '抽样凭证'), {
      checkAmount: assetAmount(item, 'credit'),
      classification: '其他收益',
      remark: no ? `${item.meta.src.includes('attach') ? '挂凭' : '抽凭'}：${no}` : '',
    })
  }

  /** 带金额/分类的检查行（供抽凭生成检查行使用） */
  function addIncomeCheckRowFull(partial: Partial<K10IncomeCheckRow> & { checkItem: string }): void {
    if (isReadonly?.value) return
    incomeCheckRows.value.push(_blankIncomeRow(partial.checkItem, partial))
    isChanged.value = true
    _persist()
  }

  /**
   * 从 K10-2 明细带入检查项（checkItem=补助项目，checkAmount=审定数，默认分类其他收益）。
   * 仅新增未存在的检查项（按 checkItem 去重），返回新增行数。
   *
   * @formula checkItem=补助项目、checkAmount=审定数，去重
   * @name 从K10-2带入检查项
   * @category 取数
   * @sheet K10-6
   * @id k10-6.import-income-checks-from-detail
   * @order 30
   * @source （importIncomeChecksFromDetail）
   */
  function importIncomeChecksFromDetail(): number {
    if (isReadonly?.value) return 0
    const raw = _getJson('K10-2-detail-rows')
    if (!Array.isArray(raw) || raw.length === 0) return 0
    const existing = new Set(incomeCheckRows.value.map(r => r.checkItem.trim()).filter(Boolean))
    let added = 0
    for (const d of raw) {
      const name = String(d?.projectName ?? '').trim()
      if (!name || existing.has(name)) continue
      const audited = parseNum(d?.audited) || (parseNum(d?.unadjusted) + parseNum(d?.aje) + parseNum(d?.rje))
      incomeCheckRows.value.push(_blankIncomeRow(name, { checkAmount: audited, classification: '其他收益' }))
      existing.add(name)
      added++
    }
    if (added > 0) { isChanged.value = true; _persist() }
    return added
  }

  /**
   * 分类为"营业外收入"的检查行（应重分类至 6301/K12）
   *
   * @formula 分类=营业外收入 → 应重分类至 6301/K12
   * @name 错分至营业外收入提示
   * @category logic_check
   * @sheet K10-6
   * @id k10-6.misclassified-rows
   * @order 40
   * @source （misclassifiedRows）
   */
  const misclassifiedRows: ComputedRef<K10IncomeCheckRow[]> = computed(() =>
    incomeCheckRows.value.filter(r => r.classification === '营业外收入'),
  )

  function removeRow(rowKey: string): void {
    if (isReadonly?.value) return
    if (sheetKey === 'K10-5') {
      const idx = receivableRows.value.findIndex(r => r.rowKey === rowKey)
      if (idx >= 0) receivableRows.value.splice(idx, 1)
    } else {
      const idx = incomeCheckRows.value.findIndex(r => r.rowKey === rowKey)
      // 年审阶段的预审行不删
      if (idx >= 0 && !voucherFill.isRowLocked(incomeCheckRows.value[idx])) incomeCheckRows.value.splice(idx, 1)
    }
    isChanged.value = true
    _persist()
  }

  // ─── Persist ───────────────────────────────────────────────────────────────

  function _persist(): void {
    if (!onSave) return
    if (sheetKey === 'K10-5') {
      onSave(ROWS_KEY, receivableRows.value)
    } else {
      onSave(ROWS_KEY, voucherFill.guardPersist(incomeCheckRows.value))
      // 存覆盖率供其他组件使用
      onSave(`${sheetKey}-coverage-rate`, coverageRate.value)
    }
  }

  // ─── Watch init ────────────────────────────────────────────────────────────

  watch(allResponses, () => initFromResponses(), { immediate: true })

  // ─── Return ────────────────────────────────────────────────────────────────

  return {
    // K10-5
    receivableRows,
    receivableSummary,
    // K10-6
    incomeCheckRows,
    // K10-6 抽凭回填 / 撤销 / 年审阶段预审行只读（共享回填函数）
    onEngineFilled: (payload: EngineFilledPayload) => voucherFill.onEngineFilled(payload),
    onAttachImported: (samples: FillSample[]) => voucherFill.onAttachImported(samples),
    onUndoRequest: voucherFill.onUndoRequest,
    voucherRowClass: voucherFill.rowClass,
    isVoucherRowLocked: voucherFill.isRowLocked,
    voucherFillReady: voucherFill.ready,
    incomeCheckSummary,
    coverageRate,
    misclassifiedRows,
    // common
    isChanged,
    updateReceivableCell,
    updateIncomeCheckCell,
    addReceivableRow,
    addIncomeCheckRow,
    addIncomeCheckRowFull,
    importIncomeChecksFromDetail,
    removeRow,
    initFromResponses,
  }
}

export default useK10Checks
