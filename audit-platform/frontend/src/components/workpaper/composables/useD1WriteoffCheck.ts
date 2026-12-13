/**
 * useD1WriteoffCheck — D1-16 坏账准备转回/核销检查表 composable
 *
 * Spec: .kiro/specs/d1-writeoff-check/
 * Task: 1.1, 1.2
 *
 * 职责：
 * - 管理 Section 1 转回检查表（8列）动态行 CRUD + SUM 合计
 * - 管理 Section 2 核销检查表（5列）动态行 CRUD + SUM 合计
 * - 跨Spec校验：D1-4转回/核销变动合计对比 + D1-4本期计提合计预警
 * - 预警判断：转回超原计提(E>F)、核销超计提、必填字段缺失
 * - 审计说明/结论（Section 3/4）双向绑定 + debounce 保存
 * - 汇总写出：D1-writeoff-reversal-total / D1-writeoff-writeoff-total
 * - 持久化复用 checklist_responses 表 + useD1FormData 基础设施
 *
 * 跨 Spec 数据契约：
 *   读入 D1-bd-individual-rows / D1-bd-portfolio-rows（D1-4 明细行，经 readD1BadDebtChangeTotals
 *     取本期计提 / 转回 / 核销合计）
 *   写出 D1-writeoff-reversal-total（本表转回合计）
 *   写出 D1-writeoff-writeoff-total（本表核销合计）
 *
 * Requirements: 1.1-1.5, 2.1-2.6, 3.1-3.4, 4.1-4.5, 5.1-5.6, 6.1-6.4,
 *              9.5-9.7, 10.1-10.5, 11.2-11.4, 12.1-12.3
 */
import { newUuid } from '@/utils/uuid'
import { registerPendingFlusher } from '../sync/pendingWrites'
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import type { ChecklistItem, ChecklistResponse } from './useD1FormData'
import {
  D1_BD_PORTFOLIO_KEY,
  patchD1PortfolioChangeColumns,
  readD1BadDebtChangeTotals,
} from './d1AdjudicationModel'

// ═══════════════════════════════════════════════════════════════════════════
// 类型定义
// ═══════════════════════════════════════════════════════════════════════════

/** D1-16 Section 1 转回明细行（8列） */
export interface ReversalRow {
  id: string                    // uuid
  unitName: string              // A: 单位名称
  reason: string                // B: 转回原因
  recoveryMethod: string        // C: 收回方式（现金收回/银行转账/票据兑现/以物抵债/债务重组/其他）
  originalBasis: string         // D: 原确定坏账准备的依据
  reversalAmount: number        // E: 收回或转回金额
  priorProvisionAmount: number  // F: 收回或转回前累计已计提坏账准备金额
  reasonabilityAnalysis: string // G: 合理性分析
  indexRef: string              // H: 索引号
}

/** D1-16 Section 2 核销明细行（8列） */
export interface WriteoffRow {
  id: string                    // uuid
  unitName: string              // A: 单位名称
  noteNature: string            // B: 应收票据的性质（D1-2 的实际票据种类 / 其他）
  writeoffAmount: number        // C: 核销金额
  writeoffReason: string        // D: 核销原因
  writeoffProcedure: string     // E: 履行的核销程序
  isRelatedPartyGenerated: string // F: 是否由关联交易产生（是/否）
  reasonabilityAnalysis: string // G: 合理性分析
  indexRef: string              // H: 索引号
}

/** 收回方式枚举 */
export type RecoveryMethod = '现金收回' | '银行转账' | '票据兑现' | '以物抵债' | '债务重组' | '其他'

/** 应收票据性质：D1-2 的实际票据种类（财务公司承兑汇票等随 D1-2 出现）或「其他」 */
export type NoteNature = string

// ═══════════════════════════════════════════════════════════════════════════
// 常量
// ═══════════════════════════════════════════════════════════════════════════

/** 收回方式选项 */
export const RECOVERY_METHODS: RecoveryMethod[] = [
  '现金收回', '银行转账', '票据兑现', '以物抵债', '债务重组', '其他',
]

/** 应收票据性质缺省选项（没有 D1-2 时）；页面用 D1-2 实际票据种类 + 「其他」 */
export const NOTE_NATURES: NoteNature[] = [
  '银行承兑汇票', '商业承兑汇票', '其他',
]

export const YN_OPTIONS = ['是', '否'] as const

// ═══════════════════════════════════════════════════════════════════════════
// 纯函数
// ═══════════════════════════════════════════════════════════════════════════

/**
 * 解析数值（安全）: null / undefined / 空串 / NaN → 0
 *
 * 用于从 allResponses remark 字符串或 input 控件值安全解析为数字。
 * 非有限数（Infinity / NaN）均降级为 0。
 */
export function parseNum(val: unknown): number {
  if (val == null || val === '') return 0
  const n = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(n) ? n : 0
}

/**
 * SUM 数组求和
 *
 * 对传入的 number[] 累加求和。空数组返回 0。
 * 覆盖 reversalTotalE / reversalTotalF / writeoffTotalC 计算。
 */
export function sumArray(values: number[]): number {
  return values.reduce((acc, v) => acc + v, 0)
}

/**
 * 转回金额超原计提判定: E > F 且 E > 0
 *
 * 当转回金额大于已计提坏账准备时触发橙色预警。
 * E=0 或 E<=F 时不预警（无转回或在合理范围）。
 *
 * Requirements: 3.1
 *
 * @formula 转回金额 > 0 ∧ 转回金额 > 原计提金额（逐行）
 * @name 转回超原计提
 * @category logic_check
 * @sheet D1-16
 * @id d1-16.reversal-exceeds-provision
 * @order 40
 * @source （isReversalExceedsProvision）
 */
export function isReversalExceedsProvision(reversalAmount: number, priorProvision: number): boolean {
  return reversalAmount > 0 && reversalAmount > priorProvision
}

/**
 * 核销超计提判定: writeoffTotal > provisionTotal 且 provisionTotal > 0
 *
 * 当本表核销合计超过 D1-4 本期计提合计（单项 + 组合，模板 D1-4 F22 = F12 + F17）时触发橙色预警。
 * provisionTotal 为 null（D1-4 未填）或 ≤0 时不预警（缺乏对比基准，页面另显示「未判定」原因）。
 *
 * Requirements: 6.1, 6.2
 *
 * @formula 本表核销合计 > D1-4 本期计提合计（单项 + 组合）；D1-4 未填或本期计提合计 ≤ 0 时未判定
 * @name 核销超本期计提
 * @category logic_check
 * @sheet D1-16
 * @id d1-16.writeoff-exceeds-provision
 * @order 50
 * @source （isWriteoffExceedsProvision，d14ProvisionTotal，readD1BadDebtChangeTotals）
 */
export function isWriteoffExceedsProvision(writeoffTotal: number, provisionTotal: number | null): boolean {
  if (provisionTotal == null || provisionTotal <= 0) return false
  return writeoffTotal > provisionTotal
}

/** 核销 vs 本期计提的判定结果；「未判定」必须带中文原因，页面照原因显示，不静默当成「未超」。 */
export type WriteoffProvisionJudgement =
  | { status: 'exceeds' }
  | { status: 'ok' }
  | { status: 'undetermined'; reason: string }

/**
 * 核销超计提的三态判定：缺对比基准时返回「未判定 + 原因」，而不是像布尔判定那样静默 false。
 *
 * 致同 2025 修订版 D1-16 模板本身没有这项比较（只有 E15/F15/C21 三个本表合计）；
 * 对比基准按用户 2026-12-13 拍板取 D1-4 本期计提合计（发生额口径，D1 修复方案 F2 选项 a）。
 */
export function judgeWriteoffAgainstProvision(
  writeoffTotal: number,
  provisionTotal: number | null,
): WriteoffProvisionJudgement {
  if (provisionTotal == null) {
    return {
      status: 'undetermined',
      reason: '核销是否超过本期计提：未判定（D1-4 坏账准备明细表未填）',
    }
  }
  if (provisionTotal <= 0) {
    return {
      status: 'undetermined',
      reason: `核销是否超过本期计提：未判定（D1-4 本期计提合计${provisionTotal === 0 ? '为 0' : '小于 0'}）`,
    }
  }
  return { status: isWriteoffExceedsProvision(writeoffTotal, provisionTotal) ? 'exceeds' : 'ok' }
}

/**
 * 缺失必填字段检查（转回行）: amount > 0 时 reason 和 reasonabilityAnalysis 必填
 *
 * 返回缺失的字段名数组。空数组表示无缺失。
 * amount ≤ 0 时无必填要求（空行/占位行不强制填写）。
 *
 * Requirements: 3.2, 3.3
 */
export function getMissingReversalFields(row: ReversalRow): string[] {
  const missing: string[] = []
  if (row.reversalAmount > 0) {
    if (!row.reason.trim()) missing.push('reason')
    if (!row.reasonabilityAnalysis.trim()) missing.push('reasonabilityAnalysis')
  }
  return missing
}

/**
 * 缺失必填字段检查（核销行）: amount > 0 时 writeoffReason 和 writeoffProcedure 必填
 *
 * 返回缺失的字段名数组。空数组表示无缺失。
 * amount ≤ 0 时无必填要求（空行/占位行不强制填写）。
 *
 * Requirements: 6.1, 6.2
 */
function isBlank(value: string | null | undefined): boolean {
  return !value || !String(value).trim()
}

export function getMissingWriteoffFields(row: WriteoffRow): string[] {
  const missing: string[] = []
  if (row.writeoffAmount > 0) {
    if (isBlank(row.writeoffReason)) missing.push('writeoffReason')
    if (isBlank(row.writeoffProcedure)) missing.push('writeoffProcedure')
    if (isBlank(row.reasonabilityAnalysis)) missing.push('reasonabilityAnalysis')
  }
  return missing
}

// ═══════════════════════════════════════════════════════════════════════════
// Types — Composable Options
// ═══════════════════════════════════════════════════════════════════════════

/** 宿主写入口（`useD1Persistence().save`）返回是否已落库；本页只等待、不取值。 */
export type SaveFn = (items: ChecklistItem[]) => Promise<unknown>
export type DebounceSaveFn = (item: ChecklistItem) => void

export interface UseD1WriteoffCheckOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: SaveFn
  saveDebouncedText: DebounceSaveFn
  isReadonly: Ref<boolean>
  /**
   * entry 级「OnlyOffice 会话进行中 / 同步在途」信号（需求 5.7 · P17 第三写入方定序）。
   *
   * 🔴 **必填，刻意不给默认值**：本表的「同步到D1-4」是 `D1-bd-portfolio-rows` 的
   * **第三个写入方**（另两个是 D1-4 自己的 HTML 保存与 OO 回写）。OO 会话开着时直写 store
   * 会与已 materialize 的产物分叉 —— 下次 extract 反读到非预期值 ⇒ roundtrip 门红，
   * 或本次直写被 OO 合并结果静默覆盖。
   *
   * 设成可选并给 `false` 默认值就等于「宿主忘接线 ⇒ 静默无保护」，
   * 与本 spec 一直在批的「缺键静默跳过」同型 ⇒ 必填，让 TS 在编译期逼出接线。
   *
   * 权威源 = 宿主 `GtD1NotesReceivable.vue` 的
   * `syncBridge.mode === 'oo' || WP_BRIDGE_IN_FLIGHT_STATES.includes(syncBridge.state)`
   * （与工具栏 `syncBusy` 同一口径，不另造判断）。
   */
  ooSessionActive: Ref<boolean>
}

/** 跨 sheet 回写的结果。拒绝时必须带**可见的中文原因**（P17）。 */
export type CrossSheetWriteResult =
  | { ok: true }
  | { ok: false; reason: string }

// ═══════════════════════════════════════════════════════════════════════════
// Constants — Item Keys
// ═══════════════════════════════════════════════════════════════════════════

const REVERSAL_ROWS_KEY = 'D1-writeoff-reversal-rows'
const WRITEOFF_ROWS_KEY = 'D1-writeoff-writeoff-rows'
const AUDIT_OBJECTIVE_KEY = 'D1-writeoff-audit-objective'
const AUDIT_PROCEDURES_KEY = 'D1-writeoff-audit-procedures'
const AUDIT_NOTE_KEY = 'D1-writeoff-audit-note'
const AUDIT_CONCLUSION_KEY = 'D1-writeoff-audit-conclusion'
const REVERSAL_TOTAL_KEY = 'D1-writeoff-reversal-total'
const WRITEOFF_TOTAL_KEY = 'D1-writeoff-writeoff-total'

/** select 类字段（立即保存） */
const REVERSAL_SELECT_FIELDS: Array<keyof ReversalRow> = ['recoveryMethod']
const WRITEOFF_SELECT_FIELDS: Array<keyof WriteoffRow> = ['noteNature', 'isRelatedPartyGenerated']

// ═══════════════════════════════════════════════════════════════════════════
// Helpers
// ═══════════════════════════════════════════════════════════════════════════

function generateRowId(): string {
  return newUuid()
}

function emptyReversalRow(): ReversalRow {
  return {
    id: generateRowId(),
    unitName: '',
    reason: '',
    recoveryMethod: '',
    originalBasis: '',
    reversalAmount: 0,
    priorProvisionAmount: 0,
    reasonabilityAnalysis: '',
    indexRef: '',
  }
}

function emptyWriteoffRow(): WriteoffRow {
  return {
    id: generateRowId(),
    unitName: '',
    noteNature: '',
    writeoffAmount: 0,
    writeoffReason: '',
    writeoffProcedure: '',
    isRelatedPartyGenerated: '',
    reasonabilityAnalysis: '',
    indexRef: '',
  }
}

/** ReversalRow 数值字段 */
const REVERSAL_NUMERIC_FIELDS: Array<keyof ReversalRow> = ['reversalAmount', 'priorProvisionAmount']

/** WriteoffRow 数值字段 */
const WRITEOFF_NUMERIC_FIELDS: Array<keyof WriteoffRow> = ['writeoffAmount']

function deserializeReversalRow(raw: any): ReversalRow {
  const row = emptyReversalRow()
  if (raw && typeof raw.id === 'string' && raw.id) row.id = raw.id
  if (raw) {
    if (typeof raw.unitName === 'string') row.unitName = raw.unitName
    if (typeof raw.reason === 'string') row.reason = raw.reason
    if (typeof raw.recoveryMethod === 'string') row.recoveryMethod = raw.recoveryMethod
    if (typeof raw.originalBasis === 'string') row.originalBasis = raw.originalBasis
    if (typeof raw.reasonabilityAnalysis === 'string') row.reasonabilityAnalysis = raw.reasonabilityAnalysis
    if (typeof raw.indexRef === 'string') row.indexRef = raw.indexRef
    if (raw.reversalAmount !== undefined) row.reversalAmount = parseNum(raw.reversalAmount)
    if (raw.priorProvisionAmount !== undefined) row.priorProvisionAmount = parseNum(raw.priorProvisionAmount)
  }
  return row
}

function deserializeWriteoffRow(raw: any): WriteoffRow {
  const row = emptyWriteoffRow()
  if (raw && typeof raw.id === 'string' && raw.id) row.id = raw.id
  if (raw) {
    if (typeof raw.unitName === 'string') row.unitName = raw.unitName
    if (typeof raw.noteNature === 'string') row.noteNature = raw.noteNature
    if (typeof raw.writeoffReason === 'string') row.writeoffReason = raw.writeoffReason
    if (typeof raw.writeoffProcedure === 'string') row.writeoffProcedure = raw.writeoffProcedure
    if (typeof raw.isRelatedPartyGenerated === 'string') row.isRelatedPartyGenerated = raw.isRelatedPartyGenerated
    if (typeof raw.reasonabilityAnalysis === 'string') row.reasonabilityAnalysis = raw.reasonabilityAnalysis
    if (typeof raw.indexRef === 'string') row.indexRef = raw.indexRef
    if (raw.writeoffAmount !== undefined) row.writeoffAmount = parseNum(raw.writeoffAmount)
  }
  return row
}

// ═══════════════════════════════════════════════════════════════════════════
// Composable
// ═══════════════════════════════════════════════════════════════════════════

export function useD1WriteoffCheck(options: UseD1WriteoffCheckOptions) {
  const { allResponses, saveImmediate, saveDebouncedText, isReadonly, ooSessionActive } = options

  // ─── State ─────────────────────────────────────────────────────────────

  const reversalRows = ref<ReversalRow[]>([])
  const writeoffRows = ref<WriteoffRow[]>([])
  const auditObjective = ref<string>('')
  const auditProcedures = ref<string>('')
  const auditNote = ref<string>('')
  const auditConclusion = ref<string>('')
  const isLoading = ref<boolean>(false)

  // ─── Deserialization (Load from allResponses) ──────────────────────────

  function loadReversalRows(): ReversalRow[] {
    const raw = allResponses.value.get(REVERSAL_ROWS_KEY)?.remark
    if (!raw) return []
    try {
      const parsed = JSON.parse(raw)
      if (!Array.isArray(parsed)) return []
      return parsed.map((r: any) => deserializeReversalRow(r))
    } catch {
      console.warn('[useD1WriteoffCheck] Failed to parse reversal rows JSON')
      return []
    }
  }

  function loadWriteoffRows(): WriteoffRow[] {
    const raw = allResponses.value.get(WRITEOFF_ROWS_KEY)?.remark
    if (!raw) return []
    try {
      const parsed = JSON.parse(raw)
      if (!Array.isArray(parsed)) return []
      return parsed.map((r: any) => deserializeWriteoffRow(r))
    } catch {
      console.warn('[useD1WriteoffCheck] Failed to parse writeoff rows JSON')
      return []
    }
  }

  function loadFromResponses(): void {
    reversalRows.value = loadReversalRows()
    writeoffRows.value = loadWriteoffRows()
    auditObjective.value = allResponses.value.get(AUDIT_OBJECTIVE_KEY)?.remark ?? ''
    auditProcedures.value = allResponses.value.get(AUDIT_PROCEDURES_KEY)?.remark ?? ''
    auditNote.value = allResponses.value.get(AUDIT_NOTE_KEY)?.remark ?? ''
    auditConclusion.value = allResponses.value.get(AUDIT_CONCLUSION_KEY)?.remark ?? ''
  }

  // Initial load
  loadFromResponses()

  // Watch allResponses for external changes (other tabs / OO sync)
  watch(
    () => [
      allResponses.value.get(REVERSAL_ROWS_KEY)?.remark,
      allResponses.value.get(WRITEOFF_ROWS_KEY)?.remark,
      allResponses.value.get(AUDIT_OBJECTIVE_KEY)?.remark,
      allResponses.value.get(AUDIT_PROCEDURES_KEY)?.remark,
      allResponses.value.get(AUDIT_NOTE_KEY)?.remark,
      allResponses.value.get(AUDIT_CONCLUSION_KEY)?.remark,
    ],
    ([newReversalRaw, newWriteoffRaw, newObjective, newProcedures, newNote, newConclusion]) => {
      if (newReversalRaw !== undefined && newReversalRaw !== serializeReversalRows()) {
        reversalRows.value = loadReversalRows()
      }
      if (newWriteoffRaw !== undefined && newWriteoffRaw !== serializeWriteoffRows()) {
        writeoffRows.value = loadWriteoffRows()
      }
      if (newObjective !== undefined && newObjective !== auditObjective.value) {
        auditObjective.value = newObjective ?? ''
      }
      if (newProcedures !== undefined && newProcedures !== auditProcedures.value) {
        auditProcedures.value = newProcedures ?? ''
      }
      if (newNote !== undefined && newNote !== auditNote.value) {
        auditNote.value = newNote ?? ''
      }
      if (newConclusion !== undefined && newConclusion !== auditConclusion.value) {
        auditConclusion.value = newConclusion ?? ''
      }
    },
  )

  // ─── Serialization ─────────────────────────────────────────────────────

  function serializeReversalRows(): string {
    return JSON.stringify(reversalRows.value)
  }

  function serializeWriteoffRows(): string {
    return JSON.stringify(writeoffRows.value)
  }

  // ─── Save Helpers ──────────────────────────────────────────────────────

  let reversalSaveTimer: ReturnType<typeof setTimeout> | null = null
  let writeoffSaveTimer: ReturnType<typeof setTimeout> | null = null
  let totalsSaveTimer: ReturnType<typeof setTimeout> | null = null

  function scheduleReversalSave(): void {
    if (reversalSaveTimer) clearTimeout(reversalSaveTimer)
    reversalSaveTimer = setTimeout(() => {
      reversalSaveTimer = null
      persistReversalRows()
    }, 2000)
  }

  function scheduleWriteoffSave(): void {
    if (writeoffSaveTimer) clearTimeout(writeoffSaveTimer)
    writeoffSaveTimer = setTimeout(() => {
      writeoffSaveTimer = null
      persistWriteoffRows()
    }, 2000)
  }

  function scheduleTotalsSave(): void {
    if (totalsSaveTimer) clearTimeout(totalsSaveTimer)
    totalsSaveTimer = setTimeout(() => {
      totalsSaveTimer = null
      persistTotals()
    }, 2000)
  }

  /** 持久化转回行数据 */
  function persistReversalRows(): void {
    const item: ChecklistItem = {
      item_id: REVERSAL_ROWS_KEY,
      conclusion: null,
      remark: serializeReversalRows(),
    }
    allResponses.value.set(REVERSAL_ROWS_KEY, item)
    saveImmediate([item])
  }

  /** 持久化核销行数据 */
  function persistWriteoffRows(): void {
    const item: ChecklistItem = {
      item_id: WRITEOFF_ROWS_KEY,
      conclusion: null,
      remark: serializeWriteoffRows(),
    }
    allResponses.value.set(WRITEOFF_ROWS_KEY, item)
    saveImmediate([item])
  }

  /** 持久化汇总写出 */
  function persistTotals(): void {
    const reversalTotalItem: ChecklistItem = {
      item_id: REVERSAL_TOTAL_KEY,
      conclusion: null,
      remark: String(reversalTotalE.value),
    }
    const writeoffTotalItem: ChecklistItem = {
      item_id: WRITEOFF_TOTAL_KEY,
      conclusion: null,
      remark: String(writeoffTotalC.value),
    }
    allResponses.value.set(REVERSAL_TOTAL_KEY, reversalTotalItem)
    allResponses.value.set(WRITEOFF_TOTAL_KEY, writeoffTotalItem)
    saveImmediate([reversalTotalItem, writeoffTotalItem])
  }

  // ─── Section 1: 转回检查 CRUD ─────────────────────────────────────────

  function addReversalRow(): void {
    if (isReadonly.value) return
    reversalRows.value = [...reversalRows.value, emptyReversalRow()]
    scheduleReversalSave()
  }

  function removeReversalRow(id: string): void {
    if (isReadonly.value) return
    const idx = reversalRows.value.findIndex((r) => r.id === id)
    if (idx === -1) return
    reversalRows.value = reversalRows.value.filter((r) => r.id !== id)
    scheduleReversalSave()
  }

  function updateReversalRow(id: string, field: keyof ReversalRow, value: string | number): void {
    if (isReadonly.value) return
    const idx = reversalRows.value.findIndex((r) => r.id === id)
    if (idx === -1) return

    const row = { ...reversalRows.value[idx] }
    if (REVERSAL_NUMERIC_FIELDS.includes(field as any)) {
      ;(row as any)[field] = parseNum(value)
    } else {
      ;(row as any)[field] = String(value ?? '')
    }

    const newRows = [...reversalRows.value]
    newRows[idx] = row
    reversalRows.value = newRows

    // select 类字段立即保存
    if (REVERSAL_SELECT_FIELDS.includes(field as any)) {
      persistReversalRows()
    } else {
      scheduleReversalSave()
    }
  }

  // ─── Section 2: 核销检查 CRUD ─────────────────────────────────────────

  function addWriteoffRow(): void {
    if (isReadonly.value) return
    writeoffRows.value = [...writeoffRows.value, emptyWriteoffRow()]
    scheduleWriteoffSave()
  }

  function removeWriteoffRow(id: string): void {
    if (isReadonly.value) return
    const idx = writeoffRows.value.findIndex((r) => r.id === id)
    if (idx === -1) return
    writeoffRows.value = writeoffRows.value.filter((r) => r.id !== id)
    scheduleWriteoffSave()
  }

  function updateWriteoffRow(id: string, field: keyof WriteoffRow, value: string | number): void {
    if (isReadonly.value) return
    const idx = writeoffRows.value.findIndex((r) => r.id === id)
    if (idx === -1) return

    const row = { ...writeoffRows.value[idx] }
    if (WRITEOFF_NUMERIC_FIELDS.includes(field as any)) {
      ;(row as any)[field] = parseNum(value)
    } else {
      ;(row as any)[field] = String(value ?? '')
    }

    const newRows = [...writeoffRows.value]
    newRows[idx] = row
    writeoffRows.value = newRows

    // select 类字段立即保存
    if (WRITEOFF_SELECT_FIELDS.includes(field as any)) {
      persistWriteoffRows()
    } else {
      scheduleWriteoffSave()
    }
  }

  // ─── Computed: SUM 合计 ────────────────────────────────────────────────

  /**
   * E列合计: SUM(reversalAmount)
   *
   * @formula Σ 转回金额；Σ 原计提金额；Σ 核销金额
   * @name 转回合计 / 原计提合计 / 核销合计
   * @category 计算
   * @sheet D1-16
   * @id d1-16.totals
   * @order 10
   * @source （reversalTotalE，reversalTotalF，writeoffTotalC）
   */
  const reversalTotalE: ComputedRef<number> = computed(() => {
    return sumArray(reversalRows.value.map((r) => r.reversalAmount))
  })

  /** F列合计: SUM(priorProvisionAmount) */
  const reversalTotalF: ComputedRef<number> = computed(() => {
    return sumArray(reversalRows.value.map((r) => r.priorProvisionAmount))
  })

  /** C列合计: SUM(writeoffAmount) */
  const writeoffTotalC: ComputedRef<number> = computed(() => {
    return sumArray(writeoffRows.value.map((r) => r.writeoffAmount))
  })

  // ─── 跨Spec校验 ─────────────────────────────────────────────────────────

  /**
   * D1-4 坏账准备转回 / 核销变动合计（null = D1-4 尚无行数据）。
   *
   * 🔴 改造前读的是 `D1-adj-bad-debt-reversal` / `-writeoff` —— 那两个键**正是本表
   * 「同步到 D1-4」时写的**，D1-4（`useD1BadDebt`）从不读也从不写 → 跨表核对退化为
   * **自比自**（点过同步后差异恒 0），审计师看到的一致是假的。现直接读 D1-4 真实行。
   */
  const d14ChangeTotals = computed(() => readD1BadDebtChangeTotals(allResponses.value))

  const d14ReversalTotal: ComputedRef<number | null> = computed(() =>
    d14ChangeTotals.value.present ? d14ChangeTotals.value.reversal : null,
  )

  const d14WriteoffTotal: ComputedRef<number | null> = computed(() =>
    d14ChangeTotals.value.present ? d14ChangeTotals.value.writeOff : null,
  )

  /** D1-4 本期计提合计（单项 + 组合；null = D1-4 尚无行数据），核销超计提判定的对比基准。 */
  const d14ProvisionTotal: ComputedRef<number | null> = computed(() =>
    d14ChangeTotals.value.present ? d14ChangeTotals.value.provision : null,
  )

  /**
   * 本表转回合计 - D1-4转回变动合计（null=D1-4未加载）
   *
   * @formula 本表转回合计 − D1-4 本期转回与收回合计
   * @name 转回差异
   * @category logic_check
   * @sheet D1-16
   * @id d1-16.reversal-diff
   * @order 20
   * @source （reversalDiff，readD1BadDebtChangeTotals）
   */
  const reversalDiff: ComputedRef<number | null> = computed(() => {
    return d14ReversalTotal.value === null ? null : reversalTotalE.value - d14ReversalTotal.value
  })

  /**
   * 本表核销合计 - D1-4核销变动合计（null=D1-4未加载）
   *
   * @formula 本表核销合计 − D1-4 本期核销合计
   * @name 核销差异
   * @category logic_check
   * @sheet D1-16
   * @id d1-16.writeoff-diff
   * @order 30
   * @source （writeoffDiff）
   */
  const writeoffDiff: ComputedRef<number | null> = computed(() => {
    return d14WriteoffTotal.value === null ? null : writeoffTotalC.value - d14WriteoffTotal.value
  })

  /** 转回金额超原计提判定（method: per row） */
  function reversalExceedsProvision(row: ReversalRow): boolean {
    return isReversalExceedsProvision(row.reversalAmount, row.priorProvisionAmount)
  }

  /** 核销超计提判定（computed: 本表核销合计 vs D1-4 本期计提合计） */
  const writeoffExceedsProvision: ComputedRef<boolean> = computed(() => {
    return isWriteoffExceedsProvision(writeoffTotalC.value, d14ProvisionTotal.value)
  })

  /** 核销超计提三态判定（页面据此显示「超计提」预警或「未判定」原因） */
  const writeoffProvisionJudgement: ComputedRef<WriteoffProvisionJudgement> = computed(() =>
    judgeWriteoffAgainstProvision(writeoffTotalC.value, d14ProvisionTotal.value),
  )

  /** 缺失必填字段检查（转回行）: method */
  function missingReversalFields(row: ReversalRow): string[] {
    return getMissingReversalFields(row)
  }

  /** 缺失必填字段检查（核销行）: method */
  function missingWriteoffFields(row: WriteoffRow): string[] {
    return getMissingWriteoffFields(row)
  }

  // ─── Watch: 汇总写出 debounce ─────────────────────────────────────────

  watch(
    [reversalTotalE, writeoffTotalC],
    () => {
      scheduleTotalsSave()
    },
  )

  // ─── Section 3/4: 审计说明/结论 ───────────────────────────────────────

  function saveAuditObjective(text: string): void {
    if (isReadonly.value) return
    auditObjective.value = text
    const item: ChecklistItem = {
      item_id: AUDIT_OBJECTIVE_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(AUDIT_OBJECTIVE_KEY, item)
    saveDebouncedText(item)
  }

  function saveAuditProcedures(text: string): void {
    if (isReadonly.value) return
    auditProcedures.value = text
    const item: ChecklistItem = {
      item_id: AUDIT_PROCEDURES_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(AUDIT_PROCEDURES_KEY, item)
    saveDebouncedText(item)
  }

  function saveAuditNote(text: string): void {
    if (isReadonly.value) return
    auditNote.value = text
    const item: ChecklistItem = {
      item_id: AUDIT_NOTE_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(AUDIT_NOTE_KEY, item)
    saveDebouncedText(item)
  }

  function saveAuditConclusion(text: string): void {
    if (isReadonly.value) return
    auditConclusion.value = text
    const item: ChecklistItem = {
      item_id: AUDIT_CONCLUSION_KEY,
      conclusion: null,
      remark: text || null,
    }
    allResponses.value.set(AUDIT_CONCLUSION_KEY, item)
    saveDebouncedText(item)
  }

  // ─── P1: 同步到D1-4 ─────────────────────────────────────────────────────

  /**
   * 把本表合计**真正**回写进 D1-4 坏账准备明细表的变动列。
   *
   * 🔴 改造前写的是 `D1-adj-bad-debt-reversal` / `-writeoff` —— D1-4 从不读这两个键，
   * 故「同步到 D1-4」按钮对 D1-4 毫无影响（只是把值写给了本表自己的核对读取路径，
   * 造成「同步后差异归零」的假成功）。现按平台落点回写
   * `D1-bd-portfolio-rows` 的「按组合计提」父行，D1-4 的期末未审随之重算，
   * 并沿 D1-4 → D1-1 → 披露 → 附注 逐级联动。
   */
  function writeBackToD14(
    patch: { currentReversal?: number; currentWriteOff?: number },
  ): CrossSheetWriteResult {
    // 🔴 **P17 第三写入方定序**（需求 5.7）：OO 会话进行中 / 同步在途时**拒绝**直写。
    //    裁决取任务给的两条里的「禁用 + 中文原因」，**不**同时留两条直写路径。
    //    顺序要害：这一条必须在 `isReadonly` **之前**判 —— OO 模式下 `isReadonly` 未必为真，
    //    放在后面会被 readonly 分支短路掉，等于没加。
    if (ooSessionActive.value) {
      return {
        ok: false,
        reason:
          '当前底稿正在「在线编辑」（OnlyOffice）会话中或同步尚未完成，'
          + '暂不能把本表合计同步到 D1-4：直接改写会与已生成的 Excel 产物分叉，'
          + '导致下次回读取到非预期数值。请先切回「结构化视图」（会保存并回写在线编辑的改动），'
          + '再执行同步。',
      }
    }
    // 🔴 原实现在 readonly 时**静默 return**，而宿主无条件弹「已同步到D1-4」
    //    ⇒ 只读状态下点按钮会收到一条假成功。既存缺陷，与 P17 要的「可见原因」同源，一并修。
    if (isReadonly.value) {
      return { ok: false, reason: '当前为只读状态，无法同步到 D1-4。' }
    }
    const item: ChecklistItem = {
      item_id: D1_BD_PORTFOLIO_KEY,
      conclusion: null,
      remark: patchD1PortfolioChangeColumns(allResponses.value, patch),
    }
    allResponses.value.set(D1_BD_PORTFOLIO_KEY, item)
    saveImmediate([item])
    return { ok: true }
  }

  /** 将本表转回合计同步写入 D1-4 坏账准备明细表转回变动列 */
  function syncReversalToD14(): CrossSheetWriteResult {
    return writeBackToD14({ currentReversal: reversalTotalE.value })
  }

  /** 将本表核销合计同步写入 D1-4 坏账准备明细表核销变动列 */
  function syncWriteoffToD14(): CrossSheetWriteResult {
    return writeBackToD14({ currentWriteOff: writeoffTotalC.value })
  }

  // ─── Cleanup ───────────────────────────────────────────────────────────

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingReversalSave(): void {
    if (!reversalSaveTimer) return
    clearTimeout(reversalSaveTimer)
    reversalSaveTimer = null
    persistReversalRows()
  }
  registerPendingFlusher(flushPendingReversalSave)

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingWriteoffSave(): void {
    if (!writeoffSaveTimer) return
    clearTimeout(writeoffSaveTimer)
    writeoffSaveTimer = null
    persistWriteoffRows()
  }
  registerPendingFlusher(flushPendingWriteoffSave)

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingTotalsSave(): void {
    if (!totalsSaveTimer) return
    clearTimeout(totalsSaveTimer)
    totalsSaveTimer = null
    persistTotals()
  }
  registerPendingFlusher(flushPendingTotalsSave)

  onBeforeUnmount(() => {
    if (reversalSaveTimer) {
      clearTimeout(reversalSaveTimer)
      persistReversalRows()
    }
    if (writeoffSaveTimer) {
      clearTimeout(writeoffSaveTimer)
      persistWriteoffRows()
    }
    if (totalsSaveTimer) {
      clearTimeout(totalsSaveTimer)
      persistTotals()
    }
  })

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    // Section 1: 转回检查
    reversalRows,
    addReversalRow,
    removeReversalRow,
    updateReversalRow,
    reversalTotalE,
    reversalTotalF,

    // Section 2: 核销检查
    writeoffRows,
    addWriteoffRow,
    removeWriteoffRow,
    updateWriteoffRow,
    writeoffTotalC,

    // 跨Spec校验
    d14ReversalTotal,
    d14WriteoffTotal,
    d14ProvisionTotal,
    reversalDiff,
    writeoffDiff,

    // 预警判断
    reversalExceedsProvision,
    writeoffExceedsProvision,
    writeoffProvisionJudgement,
    missingReversalFields,
    missingWriteoffFields,

    // P1: 同步到D1-4
    syncReversalToD14,
    syncWriteoffToD14,

    // Section 3/4: 审计说明/结论
    auditObjective,
    saveAuditObjective,
    auditProcedures,
    saveAuditProcedures,
    auditNote,
    auditConclusion,
    saveAuditNote,
    saveAuditConclusion,

    // 加载状态
    isLoading,
  }
}
