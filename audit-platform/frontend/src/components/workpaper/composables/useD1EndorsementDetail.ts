/**
 * useD1EndorsementDetail — D1-8 贴现背书明细 composable
 *
 * Spec: .kiro/specs/d1-endorsement-discount/
 * Task: 5.1
 *
 * 职责：
 * - 管理"已贴现尚未到期票据检查表"(discountRows) 与"已背书尚未到期票据检查表"(endorseRows)
 *   两张 16 列检查表的动态行数据（两表 F / K / L / M 列不同：贴现表 已计利息 / 贴现银行 / 贴现金额 / 贴现息，
 *   背书表 前手 / 背书转让单位 / 背书转让日期 / 说明，与模板 D1-8 一致）
 * - 合计行 computed（discountTotal / endorseTotal，SUM 各数值列，rowType='summary'）
 * - 动态行 CRUD（addDiscountRow / removeDiscountRow / addEndorseRow / removeEndorseRow）
 * - 编辑单元格（updateCell，数值字段 parseNum、其余 String）
 * - 从备查簿 D1-7 按状态筛选导入（importFromMemo）——
 *   discount 表取票据状态「贴现」、endorse 表取「背书」（模板 K 列值，旧值归一后同样命中），
 *   映射 MemoRow → EndorsementRow，替换目标表全部行（导入后可编辑，见 Req 17.5）
 * - 审计说明 / 审计结论（auditNote / auditConclusion）双向绑定 + 保存
 * - 序列化/反序列化（JSON ↔ checklist_responses remark），debounce 2s 自动保存
 * - respect isReadonly（只读时所有写操作 no-op）
 *
 * Requirements: 7.1-7.5, 8.1-8.5, 9.1-9.4, 13.3, 13.5, 13.6, 13.8, 17.1-17.5
 */
import { newUuid } from '@/utils/uuid'
import { registerPendingFlusher } from '../sync/pendingWrites'
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import type { ChecklistItem, ChecklistResponse } from './useD1FormData'
import { parseNum, calcSubtotal, normalizeMemoStatus } from './useD1FormulaEngine'
import type { MemoRow } from './useD1MemoReconciliation'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 宿主写入口（`useD1Persistence().save`）返回是否已落库；本页只等待、不取值。 */
export type SaveFn = (items: ChecklistItem[]) => Promise<unknown>

export interface EndorsementRow {
  rowId: string
  rowType: 'dynamic' | 'summary'
  noteType: string        // 票据种类
  receivedDate: string    // 收到日期
  issuer: string          // 出票人
  noteNumber: string      // 票据号
  billAmount: number      // 汇票金额
  accruedInterest: number // 已计利息
  issueDate: string       // 出票日
  maturityDate: string    // 到期日
  acceptorBank: string    // 承兑银行
  creditRating: string    // 信用等级
  discountBank: string    // 贴现银行
  discountAmount: number  // 贴现金额
  discountInterest: number // 贴现息
  isDerecognized: string  // 是否终止确认
  isCorrect: string       // 会计处理是否正确
  indexRef: string        // 索引号
  // ── 背书表专有（模板 D1-8（二）F / K / L / M；贴现表不用）──
  // spec oo-writeback-template-parity-closure R3 批 B2b：原背书表沿用贴现表 16 列，没有这 4 列
  endorser: string        // 前手
  endorsedTo: string      // 背书转让单位
  endorsedDate: string    // 背书转让日期
  description: string     // 说明
}

export interface UseD1EndorsementDetailOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: SaveFn
  isReadonly: Ref<boolean>
}

// ─── Constants ───────────────────────────────────────────────────────────────

const DISCOUNT_ROWS_KEY = 'D1-endorse-discount-rows'
const TRANSFER_ROWS_KEY = 'D1-endorse-transfer-rows'
const NOTE_KEY = 'D1-endorse-note'
const CONCLUSION_KEY = 'D1-endorse-conclusion'

/** EndorsementRow 全部数值字段（用于 SUM / parseNum / 空行工厂） */
const NUMERIC_FIELDS: Array<keyof EndorsementRow> = [
  'billAmount',
  'accruedInterest',
  'discountAmount',
  'discountInterest',
]

/** EndorsementRow 全部字符串字段（rowId / rowType 单独处理） */
const STRING_FIELDS: Array<keyof EndorsementRow> = [
  'noteType',
  'receivedDate',
  'issuer',
  'noteNumber',
  'issueDate',
  'maturityDate',
  'acceptorBank',
  'creditRating',
  'discountBank',
  'isDerecognized',
  'isCorrect',
  'indexRef',
  'endorser',
  'endorsedTo',
  'endorsedDate',
  'description',
]

// ─── Helpers ─────────────────────────────────────────────────────────────────

/** 生成动态行 ID */
function generateRowId(): string {
  return `dynamic-${newUuid()}`
}

/** 空 EndorsementRow 工厂：所有数值字段 0、字符串字段 ''、全新 rowId、rowType='dynamic' */
export function emptyEndorsementRow(): EndorsementRow {
  return {
    rowId: generateRowId(),
    rowType: 'dynamic',
    noteType: '',
    receivedDate: '',
    issuer: '',
    noteNumber: '',
    billAmount: 0,
    accruedInterest: 0,
    issueDate: '',
    maturityDate: '',
    acceptorBank: '',
    creditRating: '',
    discountBank: '',
    discountAmount: 0,
    discountInterest: 0,
    isDerecognized: '',
    isCorrect: '',
    indexRef: '',
    endorser: '',
    endorsedTo: '',
    endorsedDate: '',
    description: '',
  }
}

/** 反序列化单行：安全转换所有字段类型 */
function deserializeRow(raw: any): EndorsementRow {
  const row = emptyEndorsementRow()
  if (raw && typeof raw.rowId === 'string' && raw.rowId) row.rowId = raw.rowId
  for (const f of STRING_FIELDS) {
    if (raw && typeof raw[f] === 'string') (row as any)[f] = raw[f]
  }
  for (const f of NUMERIC_FIELDS) {
    if (raw && raw[f] !== undefined) (row as any)[f] = parseNum(raw[f])
  }
  return row
}

/** 序列化单行：保留全部字段（数值+字符串） */
function serializeRow(row: EndorsementRow): any {
  const data: any = {
    rowId: row.rowId,
    rowType: row.rowType,
  }
  for (const f of STRING_FIELDS) data[f] = (row as any)[f]
  for (const f of NUMERIC_FIELDS) data[f] = (row as any)[f]
  return data
}

/** 构建合计行（SUM 所有数值列，rowType='summary'，noteType 列填 '合计'） */
function buildTotalRow(rows: EndorsementRow[]): EndorsementRow {
  const total = emptyEndorsementRow()
  total.rowId = 'summary-total'
  total.rowType = 'summary'
  total.noteType = '合计'
  for (const f of NUMERIC_FIELDS) {
    ;(total as any)[f] = calcSubtotal(rows.map((r) => (r as any)[f] as number))
  }
  return total
}

/** 日期文本 → 当天 0 点时间戳（只取前 10 位 YYYY-MM-DD / YYYY/MM/DD）；空或无法识别返回 null。 */
export function d1DateValue(v: unknown): number | null {
  const m = String(v ?? '').trim().match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})/)
  if (!m) return null
  return Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
}

/** 将 MemoRow 映射为 EndorsementRow（从备查簿导入） */
function mapMemoRow(memo: MemoRow, table: 'discount' | 'endorse'): EndorsementRow {
  const row = emptyEndorsementRow()
  row.noteType = memo.noteType ?? ''
  row.receivedDate = memo.receivedDate ?? ''
  row.issuer = memo.issuer ?? ''
  row.noteNumber = memo.noteNumber ?? ''
  row.billAmount = parseNum(memo.amount)
  row.issueDate = memo.issueDate ?? ''
  row.maturityDate = memo.maturityDate ?? ''
  row.acceptorBank = memo.acceptor ?? ''
  row.creditRating = memo.creditRating ?? ''
  if (table === 'discount') {
    row.discountBank = memo.discountBank ?? ''
    row.discountInterest = parseNum(memo.discountInterest)
    // 贴现金额取备查簿本期贴现额，无则回退汇票金额
    row.discountAmount = parseNum(memo.currentDiscounted) || parseNum(memo.amount)
  } else {
    // 背书表按模板（二）F / K / L：前手 / 背书转让单位（备查簿被背书人）/ 背书转让日期（备查簿流转日）
    row.endorser = memo.endorser ?? ''
    row.endorsedTo = memo.endorsee ?? ''
    row.endorsedDate = memo.transferDate ?? ''
  }
  row.isDerecognized = memo.isDerecognized ?? ''
  // 导入后由用户填写的字段
  row.accruedInterest = 0
  row.isCorrect = ''
  row.indexRef = ''
  return row
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD1EndorsementDetail(options: UseD1EndorsementDetailOptions) {
  const { allResponses, saveImmediate, isReadonly } = options

  // ─── State ───────────────────────────────────────────────────────────────

  const discountRows = ref<EndorsementRow[]>([])
  const endorseRows = ref<EndorsementRow[]>([])
  const auditNote = ref<string>('')
  const auditConclusion = ref<string>('')

  // ─── Deserialization (Load from allResponses) ────────────────────────────

  function loadRows(key: string): EndorsementRow[] {
    const raw = allResponses.value.get(key)?.remark
    if (!raw) return []
    try {
      const parsed = JSON.parse(raw)
      if (!Array.isArray(parsed)) return []
      return parsed.map((r: any) => deserializeRow(r))
    } catch {
      return []
    }
  }

  function loadFromResponses(): void {
    discountRows.value = loadRows(DISCOUNT_ROWS_KEY)
    endorseRows.value = loadRows(TRANSFER_ROWS_KEY)
    auditNote.value = allResponses.value.get(NOTE_KEY)?.remark ?? ''
    auditConclusion.value = allResponses.value.get(CONCLUSION_KEY)?.remark ?? ''
  }

  // Initial load
  loadFromResponses()

  // Watch allResponses for external changes (other tabs / OO sync)
  watch(
    () => [
      allResponses.value.get(DISCOUNT_ROWS_KEY)?.remark,
      allResponses.value.get(TRANSFER_ROWS_KEY)?.remark,
      allResponses.value.get(NOTE_KEY)?.remark,
      allResponses.value.get(CONCLUSION_KEY)?.remark,
    ],
    ([newDiscount, newTransfer, newNote, newConclusion]) => {
      if (newDiscount !== undefined && newDiscount !== serializeRows(discountRows.value)) {
        discountRows.value = loadRows(DISCOUNT_ROWS_KEY)
      }
      if (newTransfer !== undefined && newTransfer !== serializeRows(endorseRows.value)) {
        endorseRows.value = loadRows(TRANSFER_ROWS_KEY)
      }
      if (newNote !== undefined && newNote !== auditNote.value) {
        auditNote.value = newNote ?? ''
      }
      if (newConclusion !== undefined && newConclusion !== auditConclusion.value) {
        auditConclusion.value = newConclusion ?? ''
      }
    },
  )

  // ─── Serialization ───────────────────────────────────────────────────────

  function serializeRows(rows: EndorsementRow[]): string {
    return JSON.stringify(rows.map(serializeRow))
  }

  // ─── Debounce Save ───────────────────────────────────────────────────────

  let saveTimer: ReturnType<typeof setTimeout> | null = null

  function scheduleSave(): void {
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      persistToResponses()
    }, 2000)
  }

  function persistToResponses(): void {
    const items: ChecklistItem[] = [
      { item_id: DISCOUNT_ROWS_KEY, conclusion: null, remark: serializeRows(discountRows.value) },
      { item_id: TRANSFER_ROWS_KEY, conclusion: null, remark: serializeRows(endorseRows.value) },
      { item_id: NOTE_KEY, conclusion: null, remark: auditNote.value || null },
      { item_id: CONCLUSION_KEY, conclusion: null, remark: auditConclusion.value || null },
    ]
    for (const item of items) {
      allResponses.value.set(item.item_id, item)
    }
    saveImmediate(items)
  }

  // ─── Totals (computed) ───────────────────────────────────────────────────

  /**
   * @formula Σ 各数值列
   * @name 贴现区合计 / 背书区合计
   * @category 计算
   * @sheet D1-8
   * @id d1-8.section-totals
   * @order 10
   * @source （discountTotal，endorseTotal）
   */
  const discountTotal: ComputedRef<EndorsementRow> = computed(() =>
    buildTotalRow(discountRows.value),
  )

  const endorseTotal: ComputedRef<EndorsementRow> = computed(() =>
    buildTotalRow(endorseRows.value),
  )

  // ─── Row CRUD ────────────────────────────────────────────────────────────

  function addDiscountRow(): void {
    if (isReadonly.value) return
    discountRows.value = [...discountRows.value, emptyEndorsementRow()]
    scheduleSave()
  }

  function removeDiscountRow(rowId: string): void {
    if (isReadonly.value) return
    if (discountRows.value.some((r) => r.rowId === rowId)) {
      discountRows.value = discountRows.value.filter((r) => r.rowId !== rowId)
      scheduleSave()
    }
  }

  function addEndorseRow(): void {
    if (isReadonly.value) return
    endorseRows.value = [...endorseRows.value, emptyEndorsementRow()]
    scheduleSave()
  }

  function removeEndorseRow(rowId: string): void {
    if (isReadonly.value) return
    if (endorseRows.value.some((r) => r.rowId === rowId)) {
      endorseRows.value = endorseRows.value.filter((r) => r.rowId !== rowId)
      scheduleSave()
    }
  }

  /** 编辑单元格 → 数值字段 parseNum、其余 String → debounce 保存 */
  function updateCell(
    table: 'discount' | 'endorse',
    rowId: string,
    field: string,
    value: string | number,
  ): void {
    if (isReadonly.value) return

    const list = table === 'discount' ? discountRows : endorseRows
    const idx = list.value.findIndex((r) => r.rowId === rowId)
    if (idx === -1) return

    const row = { ...list.value[idx] }
    if (NUMERIC_FIELDS.includes(field as keyof EndorsementRow)) {
      ;(row as any)[field] = parseNum(value)
    } else if (STRING_FIELDS.includes(field as keyof EndorsementRow)) {
      ;(row as any)[field] = String(value)
    } else {
      return
    }
    const newRows = [...list.value]
    newRows[idx] = row
    list.value = newRows
    scheduleSave()
  }

  // ─── 从备查簿 D1-7 导入 ───────────────────────────────────────────────────

  /**
   * 从备查簿按状态筛选导入并替换目标表全部行（Req 17.1/17.2/17.5）：
   * - table='discount' 保留票据状态「贴现」
   * - table='endorse'  保留票据状态「背书」
   * 状态取权威模板 D1-7 K 列下拉值；存量旧值（已贴现 / 已背书）经 normalizeMemoStatus 归一后同样命中。
   * 导入后为可编辑动态行（rowType='dynamic'，新 rowId）。
   */
  function importFromMemo(
    table: 'discount' | 'endorse',
    memoRows: MemoRow[],
    cutoffDate = '',
  ): { imported: number; skippedMatured: number } {
    if (isReadonly.value) return { imported: 0, skippedMatured: 0 }
    const targetStatus = table === 'discount' ? '贴现' : '背书'
    const matched = (memoRows ?? []).filter((m) => normalizeMemoStatus(m.status) === targetStatus)
    // 本表只列「资产负债表日尚未到期」的票据（模板 D1-7 W 列 IF(I<$B$10,0,…)）：
    // 到期日已填且早于截止日的跳过；到期日没填的仍带入，由审计员补录后判断。
    const cutoff = d1DateValue(cutoffDate)
    const kept = cutoff === null
      ? matched
      : matched.filter((m) => {
        const due = d1DateValue(m.maturityDate)
        return due === null || due >= cutoff
      })
    const mapped = kept.map((m) => mapMemoRow(m, table))

    if (table === 'discount') {
      discountRows.value = mapped
    } else {
      endorseRows.value = mapped
    }
    scheduleSave()
    return { imported: mapped.length, skippedMatured: matched.length - kept.length }
  }

  // ─── 审计说明 / 审计结论 ───────────────────────────────────────────────────

  function saveAuditNote(text: string): void {
    if (isReadonly.value) return
    auditNote.value = text
    scheduleSave()
  }

  function saveAuditConclusion(text: string): void {
    if (isReadonly.value) return
    auditConclusion.value = text
    scheduleSave()
  }

  // ─── Cleanup ─────────────────────────────────────────────────────────────

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingSave(): void {
    if (!saveTimer) return
    clearTimeout(saveTimer)
    saveTimer = null
    persistToResponses()
  }
  registerPendingFlusher(flushPendingSave)

  onBeforeUnmount(() => {
    if (saveTimer) {
      clearTimeout(saveTimer)
      persistToResponses()
    }
  })

  // ─── Return ──────────────────────────────────────────────────────────────

  return {
    discountRows,
    endorseRows,
    discountTotal,
    endorseTotal,
    auditNote,
    auditConclusion,
    addDiscountRow,
    removeDiscountRow,
    addEndorseRow,
    removeEndorseRow,
    updateCell,
    importFromMemo,
    saveAuditNote,
    saveAuditConclusion,
  }
}

export default useD1EndorsementDetail
