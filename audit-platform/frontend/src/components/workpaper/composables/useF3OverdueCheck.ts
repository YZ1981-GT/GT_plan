/**
 * useF3OverdueCheck — F3-5 逾期未付票据检查表
 *
 * 对齐源表15项业务字段，并额外计算期限、逾期天数、未支付金额和风险提示。
 */
import { ref, computed, watch, onBeforeUnmount, type ComputedRef } from 'vue'
import { registerPendingFlusher } from '@/components/workpaper/sync/pendingWrites'
import { calcOverdueDays, calcTermDays, calcSubtotal, parseNum } from './useF3FormulaEngine'
import {
  F3_ROW_ID_PREFIX,
  resolveF3RowId,
  type F3RowIdentityMintStats,
} from './f3RowIdentity'
import type { UseF3BaseOptions } from './useF3Adjudication'
import { injectF3Adjustments, type F3InjectAdjustmentRow } from './f3AdjustmentInject'

export const F3_OVERDUE_NOTE_TYPES = ['银行承兑汇票', '商业承兑汇票', '供应链票据', '其他'] as const
export const F3_YES_NO_OPTIONS = ['是', '否', '不适用'] as const

export interface F3OverdueNoteRow {
  rowId: string
  seq: number
  attSlot: number
  noteType: string
  ticketNo: string
  drawer: string
  acceptor: string
  payee: string
  issueDate: string
  dueDate: string
  termDays: number
  overdueDays: number
  interestRate: number
  faceValue: number
  postPaymentAmount: number
  unpaidAmount: number
  loanConditions: string
  isAdjusted: string
  collateralName: string
  collateralAmount: number
  riskFlags: string[]
}

export interface F3OverdueOcrFields {
  noteType?: string
  noteNo?: string
  drawer?: string
  acceptor?: string
  payee?: string
  issueDate?: string
  dueDate?: string
  interestRate?: number | string
  faceValue?: number | string
  postPaymentAmount?: number | string
  loanConditions?: string
  isAdjusted?: string
  collateralName?: string
  collateralAmount?: number | string
}

const STORAGE_KEY = 'F3-5-rows'

function generateRowId(): string {
  return `f3o-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`
}

function nextAttSlot(rows: F3OverdueNoteRow[]): number {
  return Math.max(0, ...rows.map((r) => Number(r.attSlot) || 0)) + 1
}

export function emptyOverdueRow(seq: number, attSlot = seq): F3OverdueNoteRow {
  return {
    rowId: generateRowId(), seq, attSlot, noteType: '', ticketNo: '', drawer: '', acceptor: '',
    payee: '', issueDate: '', dueDate: '', termDays: 0, overdueDays: 0, interestRate: 0,
    faceValue: 0, postPaymentAmount: 0, unpaidAmount: 0, loanConditions: '', isAdjusted: '',
    collateralName: '', collateralAmount: 0, riskFlags: [],
  }
}

export function isBlankOverdueRow(row: F3OverdueNoteRow): boolean {
  return !row.noteType && !row.ticketNo && !row.drawer && !row.acceptor && !row.payee
    && !row.issueDate && !row.dueDate && !row.interestRate && !row.faceValue
    && !row.postPaymentAmount && !row.loanConditions && !row.isAdjusted
    && !row.collateralName && !row.collateralAmount
}

/**
 * @formula MAX(0, 票面金额 − 期后支付金额)
 * @name 未支付金额
 * @category 计算
 * @sheet F3-5
 * @id f3-5.unpaid-amount
 * @order 30
 * @source 期后尚未付清金额
 *
 * @formula 逾期>90天 / 30天 / 期后未付清 / 存在抵押担保
 * @name 逾期风险信号
 * @category logic_check
 * @sheet F3-5
 * @id f3-5.risk-flags
 * @order 40
 * @source 逾期风险提示（computeOverdueRow、riskFlags）
 */
export function computeOverdueRow(stored: F3OverdueNoteRow, asOf = new Date()): F3OverdueNoteRow {
  const termDays = calcTermDays(stored.issueDate, stored.dueDate)
  const overdueDays = calcOverdueDays(stored.dueDate, asOf)
  const unpaidAmount = Math.max(0, stored.faceValue - stored.postPaymentAmount)
  const riskFlags: string[] = []
  if (overdueDays > 90) riskFlags.push('逾期超过90天')
  else if (overdueDays > 30) riskFlags.push('逾期超过30天')
  else if (overdueDays > 0) riskFlags.push('已逾期未付')
  if (stored.faceValue > 0 && unpaidAmount > 0) riskFlags.push('期后尚未付清')
  if (overdueDays > 0 && stored.isAdjusted !== '是') riskFlags.push('调整处理待确认')
  if (stored.collateralAmount > 0 || stored.collateralName) riskFlags.push('存在抵押担保')
  if (!isBlankOverdueRow(stored) && (!stored.drawer || !stored.acceptor || !stored.payee)) {
    riskFlags.push('关系人信息不完整')
  }
  return { ...stored, termDays, overdueDays, unpaidAmount, riskFlags }
}

function migrateRow(raw: any, i: number, stats?: F3RowIdentityMintStats): F3OverdueNoteRow {
  const base = emptyOverdueRow(i + 1, Number(raw.attSlot) || i + 1)
  const legacyNote = [raw.overdueReason, raw.collectionStatus, raw.auditAdvice, raw.remark]
    .filter(Boolean).join('；')
  return computeOverdueRow({
    ...base,
    // 🔴 缺 rowId 时铸新并记数（委托 f3RowIdentity 单源）；`loadRows` 据此立即回写。
    rowId: resolveF3RowId(raw, F3_ROW_ID_PREFIX.overdue, stats),
    seq: raw.seq ?? i + 1,
    noteType: String(raw.noteType || ''),
    ticketNo: String(raw.ticketNo ?? raw.noteNo ?? ''),
    drawer: String(raw.drawer || ''),
    acceptor: String(raw.acceptor || ''),
    payee: String(raw.payee || ''),
    issueDate: String(raw.issueDate || ''),
    dueDate: String(raw.dueDate || ''),
    interestRate: parseNum(raw.interestRate ?? raw.rate),
    faceValue: parseNum(raw.faceValue ?? raw.amount),
    postPaymentAmount: parseNum(raw.postPaymentAmount ?? raw.subsequentPayment),
    loanConditions: String(raw.loanConditions || legacyNote),
    isAdjusted: String(raw.isAdjusted ?? raw.transferredToAp ?? raw.convertedToAP ?? ''),
    collateralName: String(raw.collateralName ?? ''),
    collateralAmount: parseNum(raw.collateralAmount),
  })
}

export function safeParseOverdueRows(
  jsonStr: string | null | undefined,
  stats?: F3RowIdentityMintStats,
): F3OverdueNoteRow[] {
  if (!jsonStr) return []
  try {
    const parsed = JSON.parse(jsonStr)
    if (!Array.isArray(parsed)) return []
    const rows = parsed.map((raw, i) => migrateRow(raw, i, stats))
    const pruned = rows.filter((r) => !isBlankOverdueRow(r))
    const kept = pruned.length ? pruned : rows.slice(0, 1)
    return kept.map((r, i) => ({ ...r, seq: i + 1 }))
  } catch {
    return []
  }
}

export function useF3OverdueCheck(options: UseF3BaseOptions) {
  const { allResponses, isReadonly } = options
  const readonly = isReadonly ?? ref(false)
  let debounceTimer: ReturnType<typeof setTimeout> | null = null

  const storedData = ref<F3OverdueNoteRow[]>([])
  const auditConclusion = ref('')

  function loadRows(): void {
    // 🔴 铸了新行身份就立即回写（spec f3-sync-coverage-and-first-canary Task 13 同款处置）：
    // 不回写则下次载入再铸新 rowId，行身份每次都变，破坏 OO↔HTML roundtrip。
    const stats: F3RowIdentityMintStats = { minted: 0 }
    storedData.value = safeParseOverdueRows(allResponses.value.get(STORAGE_KEY)?.remark, stats)
    if (storedData.value.length === 0) {
      storedData.value = [computeOverdueRow(emptyOverdueRow(1))]
      return
    }
    if (stats.minted > 0 && !readonly.value) persistRows()
  }

  watch(() => allResponses.value.get(STORAGE_KEY)?.remark, (raw) => {
    if (raw && raw === JSON.stringify(storedData.value)) return
    if (storedData.value.length === 0) loadRows()
  }, { immediate: true })

  watch(() => allResponses.value.get('F3-5-conclusion')?.remark, (v) => {
    auditConclusion.value = v || ''
  }, { immediate: true })

  const rows: ComputedRef<F3OverdueNoteRow[]> = computed(() => storedData.value)
  const filledCount = computed(() => rows.value.filter((r) => !isBlankOverdueRow(r)).length)

  /**
   * @formula Σ 票面金额 / 期后支付金额 / 未支付金额 / 抵押金额
   * @name 合计
   * @category 计算
   * @sheet F3-5
   * @id f3-5.summary
   * @order 60
   * @source 表内合计行与汇总栏（summary、calcSubtotal）
   *
   * @formula 逾期 > 90 天或风险提示 ≥ 3 项的笔数
   * @name 高风险笔数
   * @category logic_check
   * @sheet F3-5
   * @id f3-5.high-risk-count
   * @order 70
   * @source 工具栏「高风险 N 笔」标记（summary）
   */
  const summary = computed(() => ({
    count: filledCount.value,
    totalAmount: calcSubtotal(rows.value.map((r) => r.faceValue)),
    postPaymentAmount: calcSubtotal(rows.value.map((r) => r.postPaymentAmount)),
    unpaidAmount: calcSubtotal(rows.value.map((r) => r.unpaidAmount)),
    collateralAmount: calcSubtotal(rows.value.map((r) => r.collateralAmount)),
    highRisk: rows.value.filter((r) => r.overdueDays > 90 || r.riskFlags.length >= 3).length,
    adjusted: rows.value.filter((r) => r.isAdjusted === '是').length,
  }))

  function addRow(): void {
    if (readonly.value) return
    storedData.value.push(computeOverdueRow(emptyOverdueRow(storedData.value.length + 1, nextAttSlot(storedData.value))))
    persistRows()
  }

  function removeRow(rowId: string): void {
    if (readonly.value || storedData.value.length <= 1) return
    const idx = storedData.value.findIndex((r) => r.rowId === rowId)
    if (idx === -1) return
    storedData.value.splice(idx, 1)
    storedData.value.forEach((r, i) => { r.seq = i + 1 })
    persistRows()
  }

  function updateCell(rowId: string, field: string, value: unknown): void {
    if (readonly.value) return
    const row = storedData.value.find((r) => r.rowId === rowId)
    if (!row) return
    const numericFields = ['interestRate', 'faceValue', 'postPaymentAmount', 'collateralAmount']
    ;(row as any)[field] = numericFields.includes(field)
      ? parseNum(value as string | number | null | undefined)
      : String(value ?? '')
    const idx = storedData.value.indexOf(row)
    storedData.value[idx] = computeOverdueRow(row)
    persistRows()
  }

  function mergeOcrFields(rowId: string, fields: F3OverdueOcrFields, overwrite = false): void {
    if (readonly.value) return
    const row = storedData.value.find((r) => r.rowId === rowId)
    if (!row) return
    const mapping: Array<[keyof F3OverdueNoteRow, unknown]> = [
      ['noteType', fields.noteType], ['ticketNo', fields.noteNo], ['drawer', fields.drawer],
      ['acceptor', fields.acceptor], ['payee', fields.payee], ['issueDate', fields.issueDate],
      ['dueDate', fields.dueDate], ['interestRate', fields.interestRate],
      ['faceValue', fields.faceValue], ['postPaymentAmount', fields.postPaymentAmount],
      ['loanConditions', fields.loanConditions], ['isAdjusted', fields.isAdjusted],
      ['collateralName', fields.collateralName], ['collateralAmount', fields.collateralAmount],
    ]
    const numeric = new Set<keyof F3OverdueNoteRow>(['interestRate', 'faceValue', 'postPaymentAmount', 'collateralAmount'])
    for (const [field, value] of mapping) {
      if (value == null || value === '') continue
      const current = row[field]
      if (!overwrite && current !== '' && current !== 0) continue
      ;(row as any)[field] = numeric.has(field)
        ? parseNum(value as string | number | null | undefined)
        : String(value)
    }
    const idx = storedData.value.indexOf(row)
    storedData.value[idx] = computeOverdueRow(row)
    persistRows()
  }

  function persistRows(): void {
    allResponses.value.set(STORAGE_KEY, { item_id: STORAGE_KEY, conclusion: null, remark: JSON.stringify(storedData.value) })
    debounceSave()
  }

  function debounceSave(): void {
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => { debounceTimer = null; flushSave() }, 2000)
  }

  function flushSave(): void {
    const items = [allResponses.value.get(STORAGE_KEY), allResponses.value.get('F3-5-conclusion')].filter(Boolean)
    if (items.length) window.dispatchEvent(new CustomEvent('f3:save-items', { detail: { items } }))
  }

  watch(auditConclusion, (val) => {
    allResponses.value.set('F3-5-conclusion', { item_id: 'F3-5-conclusion', conclusion: null, remark: val })
    debounceSave()
  })

  function rowClassName({ row }: { row: F3OverdueNoteRow }): string {
    if (row.overdueDays > 90 || row.riskFlags.length >= 3) return 'risk-high'
    if (row.overdueDays > 30 || row.riskFlags.length > 0) return 'risk-medium'
    return ''
  }

  /**
   * P0-2：逾期票据重分类。
   * 源审定表提示：逾期银行承兑汇票转入短期借款(2001)，逾期商业承兑汇票转入应付账款(2202)。
   * 对每笔逾期且未调整的票据生成一对 RJE（借 2201 应付票据 / 贷 目标科目），
   * 幂等写入 F3-3-rows，并发信号供 L1/F4 联动感知。
   */
  const pendingReclassRows = computed<F3OverdueNoteRow[]>(() =>
    rows.value.filter((r) => r.overdueDays > 0 && r.isAdjusted !== '是'
      && (r.unpaidAmount > 0 ? r.unpaidAmount : r.faceValue) > 0),
  )

  function reclassTarget(noteType: string): { code: string; name: string } {
    return noteType.includes('银行')
      ? { code: '2001', name: '短期借款' }
      : { code: '2202', name: '应付账款' }
  }

  const reclassPreview = computed(() =>
    pendingReclassRows.value.map((r) => {
      const amount = r.unpaidAmount > 0 ? r.unpaidAmount : r.faceValue
      const target = reclassTarget(r.noteType || '')
      return {
        ticketNo: r.ticketNo,
        noteType: r.noteType,
        amount,
        targetCode: target.code,
        targetName: target.name,
        overdueDays: r.overdueDays,
      }
    }),
  )

  /**
   * @formula 逾期银行承兑 → 短期借款(2001)；逾期商业承兑 → 应付账款(2202)
   * @name 逾期重分类建议
   * @category logic_check
   * @sheet F3-5
   * @id f3-5.reclass-suggestion
   * @order 50
   * @source 逾期票据重分类 RJE 建议（pushReclassToAdjustment）
   */
  function pushReclassToAdjustment(): { count: number; total: number } {
    if (readonly.value) return { count: 0, total: 0 }
    const targets = pendingReclassRows.value
    const injectRows: F3InjectAdjustmentRow[] = []
    let total = 0
    for (const r of targets) {
      const amount = r.unpaidAmount > 0 ? r.unpaidAmount : r.faceValue
      const target = reclassTarget(r.noteType || '')
      const summary = `逾期${r.noteType || '票据'}${r.ticketNo ? `(${r.ticketNo})` : ''}重分类至${target.name}`
      const remark = `到期日${r.dueDate || '-'}，逾期${r.overdueDays}天`
      injectRows.push({
        entryType: 'RJE', summary, accountCode: '2201', accountName: '应付票据',
        debitAmount: amount, creditAmount: 0, remark,
      })
      injectRows.push({
        entryType: 'RJE', summary, accountCode: target.code, accountName: target.name,
        debitAmount: 0, creditAmount: amount, remark,
      })
      total += amount
    }
    injectF3Adjustments(allResponses.value, injectRows, 'overdue-reclass')
    try {
      window.dispatchEvent(new CustomEvent('f3:overdue-reclassified', {
        detail: { count: targets.length, total },
      }))
    } catch { /* silent */ }
    return { count: targets.length, total }
  }

  function flushPendingSave(): void {
    if (!debounceTimer) return
    clearTimeout(debounceTimer)
    debounceTimer = null
    flushSave()
  }

  registerPendingFlusher(flushPendingSave)

  onBeforeUnmount(() => {
    if (debounceTimer) { clearTimeout(debounceTimer); debounceTimer = null; flushSave() }
  })

  return {
    rows, summary, filledCount, auditConclusion, addRow, removeRow, updateCell,
    mergeOcrFields, rowClassName,
    pendingReclassRows, reclassPreview, pushReclassToAdjustment,
  }
}

export default useF3OverdueCheck
