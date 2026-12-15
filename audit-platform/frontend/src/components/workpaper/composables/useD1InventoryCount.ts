/**
 * useD1InventoryCount — D1-10 应收票据监盘表 composable
 *
 * Spec: .kiro/specs/d1-inspection-check/
 * Task: 3.1
 *
 * 职责：
 * - 管理 15 列监盘日结存票据宽表动态行 CRUD
 * - 合计行 computed（H21 = SUM rows.amount）
 * - 核对区 computed（监盘合计 vs 账面余额 → 差异）
 *   - 账面余额通过纯 computed 从同一 allResponses Map 跨 Spec 取 D1-adj-* 数据
 * - 差异检测 computed（hasDifference）
 * - 审计说明/结论（auditNote / auditConclusion）
 * - 动态行 CRUD（addRow / removeRow / updateRow）
 * - 序列化/反序列化（JSON ↔ checklist_responses remark），debounce 2s 自动保存
 * - select 类字段立即保存
 * - exportTemplate / exportData / importData 导入导出接口（stub 调后端 API）
 * - respect isReadonly（只读时所有写操作 no-op）
 *
 * 跨 Spec 数据契约：
 *   从 allResponses 读取 `D1-adj-notes-receivable-current-audited`（审定表期末余额）
 *   若 key 不存在 → bookBalanceLoaded = false, bookBalance = 0
 *
 * Requirements: 1.1-1.6, 2.1-2.5, 3.1-3.5, 15.1, 15.5, 15.7
 */
import { newUuid } from '@/utils/uuid'
import { registerPendingFlusher } from '../sync/pendingWrites'
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import type { ChecklistItem, ChecklistResponse } from './useD1FormData'
import { sumColumn, type InventoryCountRow } from './d1InspectionFormulas'
import { readD1AdjudicationTotals } from './d1AdjudicationModel'
import { useD1ImportExport, type ImportResult } from './useD1ImportExport'
import http from '@/utils/http'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 宿主写入口（`useD1Persistence().save`）返回是否已落库；本页只等待、不取值。 */
export type SaveFn = (items: ChecklistItem[]) => Promise<unknown>
export type DebounceSaveFn = (item: ChecklistItem) => void

/** 核对区聚合 */
export interface InventoryReconArea {
  sumAmount: number           // A25: 监盘日票据结存合计 (=SUM H列)
  bookBalance: number         // D25: 账面应收票据余额 (跨sheet)
  differenceAmount: number    // F25: 差异金额 (=A25-D25)
  explanation: string         // I25: 监盘差异说明
  conclusion: string          // L25: 审计结论
  indexRef: string            // N25: 索引号
}

export interface UseD1InventoryCountOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: SaveFn
  saveDebouncedText: DebounceSaveFn
  isReadonly: Ref<boolean>
}

// ─── Constants ───────────────────────────────────────────────────────────────

const ROWS_KEY = 'D1-inventory-rows'
const RECON_EXPLANATION_KEY = 'D1-inventory-recon-explanation'
const RECON_CONCLUSION_KEY = 'D1-inventory-recon-conclusion'
const RECON_INDEX_KEY = 'D1-inventory-recon-indexRef'
const NOTE_KEY = 'D1-inventory-note'
const CONCLUSION_KEY = 'D1-inventory-conclusion'

/**
 * 🔴 已删除常量 `CROSS_SPEC_BOOK_BALANCE_KEY = 'D1-adj-notes-receivable-current-audited'`。
 *
 * 该锚点**全平台无写入方**：审定表实际锚点形如 `D1-adj-gross-bank-current-unadj`，
 * 且审定数是 computed 列（`useD1Adjudication` 有意不持久化）→ 本表账面余额一直恒 0、
 * `bookBalanceLoaded` 恒 false（界面显示「审定表数据未加载」）。
 * 现改由共享模型 `d1AdjudicationModel.readD1AdjudicationTotals` 现算。
 *
 * 口径：监盘核对的是**票据实物面值**，故取「一、应收票据原值」期末审定合计
 * （非净值 —— 坏账准备不体现在票据实物上）。
 */

/** InventoryCountRow 数值字段 */
const NUMERIC_FIELDS: Array<keyof InventoryCountRow> = ['amount']

/** InventoryCountRow 字符串字段 */
const STRING_FIELDS: Array<keyof InventoryCountRow> = [
  'noteType',
  'noteNo',
  'issueDate',
  'drawer',
  'acceptor',
  'maturityDate',
  'predecessor',
  'receiveDate',
  'endorseDate',
  'endorsee',
  // 🔴 2026-09-28 补（Excel K 付款人名称）。本表同时是**持久化白名单** ——
  //    不列进来 `serializeRow` 不落库，同步层 `json_pointer` 就指空、
  //    materialize 会把 Excel K 列写空。
  'payer',
  'noteStatus',
  'hasDifference',
  'differenceReason',
  'indexRef',
]

/** select类字段（立即保存） */
const SELECT_FIELDS: Array<keyof InventoryCountRow> = [
  'noteType',
  'noteStatus',
  'hasDifference',
]

// ─── Helpers ─────────────────────────────────────────────────────────────────

function generateRowId(): string {
  return newUuid()
}

function parseNum(val: any): number {
  const n = Number(val)
  return Number.isFinite(n) ? n : 0
}

/** 空行工厂 */
export function emptyInventoryCountRow(): InventoryCountRow {
  return {
    id: generateRowId(),
    noteType: '',
    noteNo: '',
    issueDate: '',
    drawer: '',
    acceptor: '',
    amount: 0,
    maturityDate: '',
    predecessor: '',
    receiveDate: '',
    endorseDate: '',
    endorsee: '',
    payer: '',              // 🔴 2026-09-28 补（Excel K 付款人名称）
    noteStatus: '',
    hasDifference: '',
    differenceReason: '',
    indexRef: '',
  }
}

/** 反序列化单行 */
function deserializeRow(raw: any): InventoryCountRow {
  const row = emptyInventoryCountRow()
  if (raw && typeof raw.id === 'string' && raw.id) row.id = raw.id
  for (const f of STRING_FIELDS) {
    if (raw && typeof raw[f] === 'string') (row as any)[f] = raw[f]
  }
  for (const f of NUMERIC_FIELDS) {
    if (raw && raw[f] !== undefined) (row as any)[f] = parseNum(raw[f])
  }
  return row
}

/** 序列化单行 */
function serializeRow(row: InventoryCountRow): any {
  const data: any = { id: row.id }
  for (const f of STRING_FIELDS) data[f] = (row as any)[f]
  for (const f of NUMERIC_FIELDS) data[f] = (row as any)[f]
  return data
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD1InventoryCount(options: UseD1InventoryCountOptions) {
  const { allResponses, wpId, projectId: _projectId, saveImmediate, saveDebouncedText, isReadonly } = options
  // _projectId reserved for future cross-workpaper API calls (e.g. loadSubWorkpaperData)

  // ─── State ───────────────────────────────────────────────────────────────

  const rows = ref<InventoryCountRow[]>([])
  const auditNote = ref<string>('')
  const auditConclusion = ref<string>('')

  // ─── Deserialization (Load from allResponses) ────────────────────────────

  function loadRows(): InventoryCountRow[] {
    const raw = allResponses.value.get(ROWS_KEY)?.remark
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
    rows.value = loadRows()
    auditNote.value = allResponses.value.get(NOTE_KEY)?.remark ?? ''
    auditConclusion.value = allResponses.value.get(CONCLUSION_KEY)?.remark ?? ''
  }

  // Initial load
  loadFromResponses()

  // Watch allResponses for external changes (other tabs / OO sync)
  watch(
    () => [
      allResponses.value.get(ROWS_KEY)?.remark,
      allResponses.value.get(NOTE_KEY)?.remark,
      allResponses.value.get(CONCLUSION_KEY)?.remark,
    ],
    ([newRows, newNote, newConclusion]) => {
      if (newRows !== undefined && newRows !== serializeRows()) {
        rows.value = loadRows()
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

  function serializeRows(): string {
    return JSON.stringify(rows.value.map(serializeRow))
  }

  // ─── Save Helpers ────────────────────────────────────────────────────────

  let saveTimer: ReturnType<typeof setTimeout> | null = null

  function scheduleSave(): void {
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      persistRows()
    }, 2000)
  }

  /** 持久化行数据到 allResponses + API */
  function persistRows(): void {
    const item: ChecklistItem = {
      item_id: ROWS_KEY,
      conclusion: null,
      remark: serializeRows(),
    }
    allResponses.value.set(ROWS_KEY, item)
    saveImmediate([item])
  }

  /** 立即持久化行（select字段触发） */
  function persistRowsImmediate(): void {
    const item: ChecklistItem = {
      item_id: ROWS_KEY,
      conclusion: null,
      remark: serializeRows(),
    }
    allResponses.value.set(ROWS_KEY, item)
    saveImmediate([item])
  }

  // ─── Dynamic Row CRUD ────────────────────────────────────────────────────

  /** 添加空行 */
  function addRow(): void {
    if (isReadonly.value) return
    const newRow = emptyInventoryCountRow()
    rows.value = [...rows.value, newRow]
    scheduleSave()
  }

  /** 按 id 删除行 */
  function removeRow(id: string): void {
    if (isReadonly.value) return
    const idx = rows.value.findIndex((r) => r.id === id)
    if (idx === -1) return
    rows.value = rows.value.filter((r) => r.id !== id)
    scheduleSave()
  }

  /** 更新指定行的某个字段 */
  function updateRow(id: string, field: keyof InventoryCountRow, value: any): void {
    if (isReadonly.value) return
    const idx = rows.value.findIndex((r) => r.id === id)
    if (idx === -1) return

    const row = { ...rows.value[idx] }
    if (NUMERIC_FIELDS.includes(field)) {
      ;(row as any)[field] = parseNum(value)
    } else if (STRING_FIELDS.includes(field) || field === 'id') {
      ;(row as any)[field] = String(value ?? '')
    } else {
      return
    }

    const newRows = [...rows.value]
    newRows[idx] = row
    rows.value = newRows

    // select类字段立即保存，金额/文本字段debounce 2s
    if (SELECT_FIELDS.includes(field)) {
      persistRowsImmediate()
    } else {
      scheduleSave()
    }
  }

  // ─── Computed: 合计行 H21 ────────────────────────────────────────────────

  /**
   * @formula Σ 金额
   * @name 监盘金额合计
   * @category 计算
   * @sheet D1-10
   * @id d1-10.count-total
   * @order 10
   * @template H21
   * @source 模板 H21（sumAmount）
   */
  const sumAmount: ComputedRef<number> = computed(() => {
    return sumColumn(rows.value, 'amount')
  })

  // ─── Computed: 跨Spec账面余额 ────────────────────────────────────────────

  const adjTotals = computed(() => readD1AdjudicationTotals(allResponses.value))

  /**
   * @formula D1-1 原值期末审定合计
   * @name 账面余额
   * @category 取数
   * @sheet D1-10
   * @id d1-10.book-balance
   * @order 20
   * @source （bookBalance）
   */
  const bookBalance: ComputedRef<number> = computed(
    () => adjTotals.value.grossTotal.currentAudited,
  )

  // 已勾选「本期确认无业务」也算已加载（按 0 显示，不再提示「审定表数据未加载」）
  const bookBalanceLoaded: ComputedRef<boolean> = computed(() => adjTotals.value.loaded)

  // ─── Computed: 差异 ──────────────────────────────────────────────────────

  /**
   * @formula 监盘金额合计 − 账面余额；≠ 0 提示
   * @name 监盘差异
   * @category logic_check
   * @sheet D1-10
   * @id d1-10.count-difference
   * @order 30
   * @source （differenceAmount，hasDifference）
   */
  const differenceAmount: ComputedRef<number> = computed(() => {
    return sumAmount.value - bookBalance.value
  })

  // 按分判断：审定表期末未审由「期初 + 增加 − 减少」浮点算出，金额到分相同时差额仍可能是 1e-9 量级（后端同口径）
  const hasDifference: ComputedRef<boolean> = computed(() => {
    return Math.abs(differenceAmount.value) > 0.005
  })

  // ─── Computed: 核对区聚合 ────────────────────────────────────────────────

  const reconArea: ComputedRef<InventoryReconArea> = computed(() => {
    return {
      sumAmount: sumAmount.value,
      bookBalance: bookBalance.value,
      differenceAmount: differenceAmount.value,
      explanation: allResponses.value.get(RECON_EXPLANATION_KEY)?.remark ?? '',
      conclusion: allResponses.value.get(RECON_CONCLUSION_KEY)?.conclusion ?? '',
      indexRef: allResponses.value.get(RECON_INDEX_KEY)?.remark ?? '',
    }
  })

  // ─── 核对区字段保存 ──────────────────────────────────────────────────────

  /** 更新核对区差异说明（debounce 2s） */
  function updateReconExplanation(text: string): void {
    if (isReadonly.value) return
    const item: ChecklistItem = {
      item_id: RECON_EXPLANATION_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(RECON_EXPLANATION_KEY, item)
    saveDebouncedText(item)
  }

  /** 更新核对区审计结论（立即保存，select类） */
  function updateReconConclusion(value: string): void {
    if (isReadonly.value) return
    const item: ChecklistItem = {
      item_id: RECON_CONCLUSION_KEY,
      conclusion: value || null,
      remark: null,
    }
    allResponses.value.set(RECON_CONCLUSION_KEY, item)
    saveImmediate([item])
  }

  /** 更新核对区索引号（debounce 2s） */
  function updateReconIndexRef(text: string): void {
    if (isReadonly.value) return
    const item: ChecklistItem = {
      item_id: RECON_INDEX_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(RECON_INDEX_KEY, item)
    saveDebouncedText(item)
  }

  // ─── 审计说明/结论 ───────────────────────────────────────────────────────

  function saveAuditNote(text: string): void {
    if (isReadonly.value) return
    auditNote.value = text
    const item: ChecklistItem = {
      item_id: NOTE_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(NOTE_KEY, item)
    saveDebouncedText(item)
  }

  function saveAuditConclusion(text: string): void {
    if (isReadonly.value) return
    auditConclusion.value = text
    const item: ChecklistItem = {
      item_id: CONCLUSION_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(CONCLUSION_KEY, item)
    saveDebouncedText(item)
  }

  // ─── 导入导出接口（委托 useD1ImportExport 共享模块） ──────────────────────

  const {
    exportTemplate: _exportTemplate,
    exportData: _exportData,
  } = useD1ImportExport({ wpId, sheetCode: 'D1-10', sheetLabel: '监盘表' })

  const exportTemplate = _exportTemplate
  const exportData = _exportData

  /** 导入 xlsx 数据（包装共享模块，额外处理行回写） */
  async function importData(file: File): Promise<ImportResult> {
    // 先通过共享模块发送请求获取结果
    const formData = new FormData()
    formData.append('file', file)
    try {
      const res = await http.post(
        `/api/workpapers/${wpId.value}/d1/import-data`,
        formData,
        {
          params: { sheet: 'D1-10' },
          headers: { 'Content-Type': 'multipart/form-data' },
        },
      )
      const data = res.data?.data ?? res.data
      if (data?.rows && Array.isArray(data.rows)) {
        rows.value = data.rows.map((r: any) => deserializeRow(r))
        persistRowsImmediate()
      }
      return {
        success: true,
        rowCount: data?.row_count ?? rows.value.length,
        fieldCount: data?.field_count ?? 0,
      }
    } catch (err: any) {
      const msg = err?.response?.data?.message || err?.message || '导入失败'
      return {
        success: false,
        rowCount: 0,
        fieldCount: 0,
        errors: [msg],
      }
    }
  }

  // ─── Cleanup ─────────────────────────────────────────────────────────────

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingSave(): void {
    if (!saveTimer) return
    clearTimeout(saveTimer)
    saveTimer = null
    persistRows()
  }
  registerPendingFlusher(flushPendingSave)

  onBeforeUnmount(() => {
    if (saveTimer) {
      clearTimeout(saveTimer)
      persistRows()
    }
  })

  // ─── Return ──────────────────────────────────────────────────────────────

  return {
    // 动态行
    rows,
    addRow,
    removeRow,
    updateRow,

    // 合计行
    sumAmount,

    // 核对区
    reconArea,
    bookBalance,
    bookBalanceLoaded,
    differenceAmount,
    hasDifference,

    // 核对区字段操作
    updateReconExplanation,
    updateReconConclusion,
    updateReconIndexRef,

    // 审计说明/结论
    auditNote,
    auditConclusion,
    saveAuditNote,
    saveAuditConclusion,

    // 导入导出
    exportTemplate,
    exportData,
    importData,
  }
}

export default useD1InventoryCount
