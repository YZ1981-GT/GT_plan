/**
 * useD1BadDebt — D1-4 坏账准备明细表 composable
 *
 * Spec: .kiro/specs/d1-adjudication-table/
 * Task: 6.1
 *
 * 职责：
 * - 管理坏账准备按单项/按组合分类的动态行数据
 * - 预设固定父行（按单项计提 + 按组合计提），各自可展开子行
 * - 子行增删（addSubRow / removeSubRow）
 * - 自动计算公式字段（priorAudited / currentUnadjusted / currentAudited）
 * - 小计行 computed（SUM 全部行）
 * - ECL差异警告 computed（与ECL测试结果对比）
 * - 序列化/反序列化（JSON ↔ checklist_responses remark）
 * - Debounce 2s 自动保存
 *
 * Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 8.4, 8.5
 */
import { newUuid } from '@/utils/uuid'
import { registerPendingFlusher } from '../sync/pendingWrites'
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import type { ChecklistItem, ChecklistResponse } from './useD1FormData'
import {
  parseNum,
  calcAuditedAmount,
  calcSubtotal,
  calcBadDebtEndBalance,
} from './useD1FormulaEngine'
import { calcSourceEclProfitLoss, publishGCycleSourceEcl } from './gCycleSourceEcl'
import {
  D1_BD_INDIVIDUAL_KEY,
  D1_BD_NOTETYPE_KEY,
  D1_BD_PORTFOLIO_KEY,
  deriveD1NoteTypeRows,
  readD1Categories,
  readD1CategoriesWithBalance,
  resolveD1BadDebtRowCategory,
  type D1BadDebtRowCategory,
} from './d1AdjudicationModel'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 宿主写入口（`useD1Persistence().save`）返回是否已落库；本页只等待、不取值。 */
export type SaveFn = (items: ChecklistItem[]) => Promise<unknown>

export interface BadDebtRow {
  rowId: string
  category: 'individual' | 'portfolio'  // 按单项 | 按组合
  label: string
  isSubRow: boolean      // 是否为展开子行
  /** 票据种类（显式选择；空 ⇒ 按行名 / D1-2 推断，见 `resolveD1BadDebtRowCategory`）。决定本行进哪一行「按票据种类小计」。 */
  noteType?: string
  priorUnadjusted: number
  priorAje: number
  priorRje: number
  priorAudited: number   // = prior + aje + rje (自动计算)
  currentProvision: number
  currentRecovery: number
  currentReversal: number
  currentWriteOff: number
  currentOther: number
  currentUnadjusted: number  // 自动计算
  currentAje: number
  currentRje: number
  currentAudited: number     // 自动计算
}

/**
 * D1-4「按票据种类小计」行（源模板 R23「银行承兑汇票小计」/ R24「商业承兑汇票小计」）。
 *
 * 🔴 这是**独立于「按单项/按组合」的第二个维度**：D1-4 主体按**计提方法**拆，本块按
 * **票据种类**拆，源模板专门留这两行去喂 D1-1 审定表坏账区块
 * （`D1-1!B12='坏账准备明细表D1-4'!B23`、`F12=!K23`；商承同理指向 B24/K24）。
 * 改造前前端完全没有这个块 → 审定表坏账区块**无取数来源**，只能恒 0。
 *
 * 模板里 R23/R24 是录入格（明细行没有票据种类列，只能再录一遍）。平台给明细行记票据种类，
 * 本块 = 同种类明细行逐列求和（`deriveD1NoteTypeRows`），只读；找不到种类的行单独报出。
 * 四表库 1231 只有总额，不按原值比例分摊坏账（没有审计依据）。
 */
export interface BadDebtNoteTypeRow {
  /** `fixed-bank` / `fixed-commercial` / `nt-*`（与 `d1AdjudicationModel.d1CategorySlug` 同构）。 */
  rowId: string
  noteType: string
  isFixed: boolean
  priorUnadjusted: number
  priorAje: number
  priorRje: number
  priorAudited: number
  currentUnadjusted: number
  currentAje: number
  currentRje: number
  currentAudited: number
}

export interface UseD1BadDebtOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: SaveFn
  isReadonly: Ref<boolean>
  /** D1-15 ECL 应计提合计（`D1-ecl-total-should-provision`）；null = D1-15 未测算，不提示差异 */
  eclTestTotal: Ref<number | null>
}

// ─── Constants ───────────────────────────────────────────────────────────────

const INDIVIDUAL_STORAGE_KEY = D1_BD_INDIVIDUAL_KEY
const PORTFOLIO_STORAGE_KEY = D1_BD_PORTFOLIO_KEY
/** 与 `d1AdjudicationModel.D1_BD_NOTETYPE_KEY` 同一常量（单一真源在模型侧）。 */
const NOTETYPE_STORAGE_KEY = D1_BD_NOTETYPE_KEY
const PROCEDURES_KEY = 'D1-bd-procedures'
const NOTE_KEY = 'D1-bd-note'
const CONCLUSION_KEY = 'D1-bd-conclusion'

const DEFAULT_INDIVIDUAL_ROW: BadDebtRow = {
  rowId: 'fixed-individual',
  category: 'individual',
  label: '按单项计提',
  isSubRow: false,
  priorUnadjusted: 0,
  priorAje: 0,
  priorRje: 0,
  priorAudited: 0,
  currentProvision: 0,
  currentRecovery: 0,
  currentReversal: 0,
  currentWriteOff: 0,
  currentOther: 0,
  currentUnadjusted: 0,
  currentAje: 0,
  currentRje: 0,
  currentAudited: 0,
}

const DEFAULT_PORTFOLIO_ROW: BadDebtRow = {
  rowId: 'fixed-portfolio',
  category: 'portfolio',
  label: '按组合计提',
  isSubRow: false,
  priorUnadjusted: 0,
  priorAje: 0,
  priorRje: 0,
  priorAudited: 0,
  currentProvision: 0,
  currentRecovery: 0,
  currentReversal: 0,
  currentWriteOff: 0,
  currentOther: 0,
  currentUnadjusted: 0,
  currentAje: 0,
  currentRje: 0,
  currentAudited: 0,
}

/** 重算按票据种类小计行的派生列（源模板 E23=B23+C23+D23 / N23=K23+L23+M23）。 */
function recalcNoteTypeRow(row: BadDebtNoteTypeRow): BadDebtNoteTypeRow {
  return {
    ...row,
    priorAudited: calcAuditedAmount(row.priorUnadjusted, row.priorAje, row.priorRje),
    currentAudited: calcAuditedAmount(row.currentUnadjusted, row.currentAje, row.currentRje),
  }
}

/**
 * 重算行内公式字段（与模板 D1-4 同口径：E = B + C + D、K = B + SUM(F:G) − SUM(H:J)、N = K + L + M）。
 * 期末未审从**期初未审**滚动（模板 B 列），期初调整只进期初审定。
 */
export function recalcRow(row: BadDebtRow): BadDebtRow {
  const priorAudited = calcAuditedAmount(row.priorUnadjusted, row.priorAje, row.priorRje)
  const currentUnadjusted = calcBadDebtEndBalance(
    row.priorUnadjusted,
    row.currentProvision,
    row.currentRecovery,
    row.currentReversal,
    row.currentWriteOff,
    row.currentOther,
  )
  const currentAudited = calcAuditedAmount(currentUnadjusted, row.currentAje, row.currentRje)
  return {
    ...row,
    priorAudited,
    currentUnadjusted,
    currentAudited,
  }
}

/** 生成动态子行 ID */
function generateRowId(): string {
  return `sub-${newUuid()}`
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD1BadDebt(options: UseD1BadDebtOptions) {
  const { allResponses, saveImmediate, isReadonly, eclTestTotal } = options

  // ─── State ───────────────────────────────────────────────────────────────

  const individualRows = ref<BadDebtRow[]>([recalcRow({ ...DEFAULT_INDIVIDUAL_ROW })])
  const portfolioRows = ref<BadDebtRow[]>([recalcRow({ ...DEFAULT_PORTFOLIO_ROW })])
  const auditProcedures = ref('')
  const auditNote = ref('')
  const auditConclusion = ref('')

  // ─── Deserialization (Load from allResponses) ────────────────────────────

  function loadRows(storageKey: string, defaultRow: BadDebtRow, category: 'individual' | 'portfolio'): BadDebtRow[] {
    const response = allResponses.value.get(storageKey)
    const raw = response?.remark
    if (!raw) {
      return [recalcRow({ ...defaultRow })]
    }
    try {
      const parsed = JSON.parse(raw)
      if (!Array.isArray(parsed) || parsed.length === 0) {
        return [recalcRow({ ...defaultRow })]
      }
      const loadedRows: BadDebtRow[] = parsed.map((r: any) => recalcRow({
        rowId: r.rowId || generateRowId(),
        category,
        label: r.label || '',
        isSubRow: Boolean(r.isSubRow),
        noteType: String(r.noteType ?? '').trim(),
        priorUnadjusted: parseNum(r.priorUnadjusted),
        priorAje: parseNum(r.priorAje),
        priorRje: parseNum(r.priorRje),
        priorAudited: 0, // will be recalculated
        currentProvision: parseNum(r.currentProvision),
        currentRecovery: parseNum(r.currentRecovery),
        currentReversal: parseNum(r.currentReversal),
        currentWriteOff: parseNum(r.currentWriteOff),
        currentOther: parseNum(r.currentOther),
        currentUnadjusted: 0, // will be recalculated
        currentAje: parseNum(r.currentAje),
        currentRje: parseNum(r.currentRje),
        currentAudited: 0, // will be recalculated
      }))

      // Ensure fixed parent row exists
      const fixedId = category === 'individual' ? 'fixed-individual' : 'fixed-portfolio'
      const hasFixed = loadedRows.some(r => r.rowId === fixedId)
      if (!hasFixed) {
        loadedRows.unshift(recalcRow({ ...defaultRow }))
      }

      return loadedRows
    } catch {
      return [recalcRow({ ...defaultRow })]
    }
  }

  function loadFromResponses(): void {
    individualRows.value = loadRows(INDIVIDUAL_STORAGE_KEY, DEFAULT_INDIVIDUAL_ROW, 'individual')
    portfolioRows.value = loadRows(PORTFOLIO_STORAGE_KEY, DEFAULT_PORTFOLIO_ROW, 'portfolio')
  }

  function loadMetaFromResponses(): void {
    auditProcedures.value = allResponses.value.get(PROCEDURES_KEY)?.remark || ''
    auditNote.value = allResponses.value.get(NOTE_KEY)?.remark || ''
    auditConclusion.value = allResponses.value.get(CONCLUSION_KEY)?.remark || ''
  }

  // Initial load
  loadFromResponses()
  loadMetaFromResponses()

  // Watch allResponses for external changes
  watch(
    () => [
      allResponses.value.get(INDIVIDUAL_STORAGE_KEY)?.remark,
      allResponses.value.get(PORTFOLIO_STORAGE_KEY)?.remark,
    ],
    ([newIndividual, newPortfolio], [oldIndividual, oldPortfolio]) => {
      if (newIndividual !== oldIndividual && newIndividual !== serializeRows(individualRows.value)) {
        individualRows.value = loadRows(INDIVIDUAL_STORAGE_KEY, DEFAULT_INDIVIDUAL_ROW, 'individual')
      }
      if (newPortfolio !== oldPortfolio && newPortfolio !== serializeRows(portfolioRows.value)) {
        portfolioRows.value = loadRows(PORTFOLIO_STORAGE_KEY, DEFAULT_PORTFOLIO_ROW, 'portfolio')
      }
    },
  )

  watch(
    () => [
      allResponses.value.get(PROCEDURES_KEY)?.remark,
      allResponses.value.get(NOTE_KEY)?.remark,
      allResponses.value.get(CONCLUSION_KEY)?.remark,
    ],
    () => {
      loadMetaFromResponses()
    },
  )

  // ─── Serialization ───────────────────────────────────────────────────────

  /** 只序列化录入列（派生列 `*Audited` 读时推导，不落库 —— 与平台派生列铁律一致）。 */
  function serializeNoteTypeRows(rows: BadDebtNoteTypeRow[]): string {
    return JSON.stringify(
      rows.map((r) => ({
        rowId: r.rowId,
        noteType: r.noteType,
        isFixed: r.isFixed,
        priorUnadjusted: r.priorUnadjusted,
        priorAje: r.priorAje,
        priorRje: r.priorRje,
        currentUnadjusted: r.currentUnadjusted,
        currentAje: r.currentAje,
        currentRje: r.currentRje,
      })),
    )
  }

  function serializeRows(rows: BadDebtRow[]): string {
    const data = rows.map(r => ({
      rowId: r.rowId,
      category: r.category,
      label: r.label,
      isSubRow: r.isSubRow,
      ...(r.noteType ? { noteType: r.noteType } : {}),
      priorUnadjusted: r.priorUnadjusted,
      priorAje: r.priorAje,
      priorRje: r.priorRje,
      currentProvision: r.currentProvision,
      currentRecovery: r.currentRecovery,
      currentReversal: r.currentReversal,
      currentWriteOff: r.currentWriteOff,
      currentOther: r.currentOther,
      currentAje: r.currentAje,
      currentRje: r.currentRje,
    }))
    return JSON.stringify(data)
  }

  // ─── Debounce Save ───────────────────────────────────────────────────────

  let saveTimer: ReturnType<typeof setTimeout> | null = null
  let metaSaveTimer: ReturnType<typeof setTimeout> | null = null

  function scheduleSave(): void {
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      persistToResponses()
    }, 2000)
  }

  function scheduleMetaSave(): void {
    if (metaSaveTimer) clearTimeout(metaSaveTimer)
    metaSaveTimer = setTimeout(() => {
      metaSaveTimer = null
      persistMeta()
    }, 2000)
  }

  function persistToResponses(): void {
    const individualSerialized = serializeRows(individualRows.value)
    const portfolioSerialized = serializeRows(portfolioRows.value)

    const items: ChecklistItem[] = [
      { item_id: INDIVIDUAL_STORAGE_KEY, conclusion: null, remark: individualSerialized },
      { item_id: PORTFOLIO_STORAGE_KEY, conclusion: null, remark: portfolioSerialized },
      {
        item_id: NOTETYPE_STORAGE_KEY,
        conclusion: null,
        remark: serializeNoteTypeRows(noteTypeRows.value),
      },
    ]

    for (const item of items) allResponses.value.set(item.item_id, item)
    saveImmediate(items)
  }

  function persistMeta(): void {
    const items: ChecklistItem[] = [
      { item_id: PROCEDURES_KEY, conclusion: null, remark: auditProcedures.value || null },
      { item_id: NOTE_KEY, conclusion: null, remark: auditNote.value || null },
      { item_id: CONCLUSION_KEY, conclusion: null, remark: auditConclusion.value || null },
    ]
    for (const item of items) {
      allResponses.value.set(item.item_id, item)
    }
    saveImmediate(items)
  }

  function saveAuditProcedures(text: string): void {
    if (isReadonly.value) return
    auditProcedures.value = text
    scheduleMetaSave()
  }

  function saveAuditNote(text: string): void {
    if (isReadonly.value) return
    auditNote.value = text
    scheduleMetaSave()
  }

  function saveAuditConclusion(text: string): void {
    if (isReadonly.value) return
    auditConclusion.value = text
    scheduleMetaSave()
  }

  // ─── Subtotal Row (computed) ─────────────────────────────────────────────

  const subtotalRow: ComputedRef<BadDebtRow> = computed(() => {
    const allRows = [...individualRows.value, ...portfolioRows.value]
    return {
      rowId: 'subtotal',
      category: 'individual' as const,
      label: '小计',
      isSubRow: false,
      priorUnadjusted: calcSubtotal(allRows.map(r => r.priorUnadjusted)),
      priorAje: calcSubtotal(allRows.map(r => r.priorAje)),
      priorRje: calcSubtotal(allRows.map(r => r.priorRje)),
      priorAudited: calcSubtotal(allRows.map(r => r.priorAudited)),
      currentProvision: calcSubtotal(allRows.map(r => r.currentProvision)),
      currentRecovery: calcSubtotal(allRows.map(r => r.currentRecovery)),
      currentReversal: calcSubtotal(allRows.map(r => r.currentReversal)),
      currentWriteOff: calcSubtotal(allRows.map(r => r.currentWriteOff)),
      currentOther: calcSubtotal(allRows.map(r => r.currentOther)),
      currentUnadjusted: calcSubtotal(allRows.map(r => r.currentUnadjusted)),
      currentAje: calcSubtotal(allRows.map(r => r.currentAje)),
      currentRje: calcSubtotal(allRows.map(r => r.currentRje)),
      currentAudited: calcSubtotal(allRows.map(r => r.currentAudited)),
    }
  })

  // ─── ECL Difference & Warning ────────────────────────────────────────────

  /**
   * 与 D1-15 ECL 测算差异 = D1-15 ECL 应计提合计 − 本表小计期末审定数（正值表示少提）。
   *
   * 与 D1-15 表头 ⑤=③−④、宿主 `eclVsBadDebtDiff` 同向。D1-15 未测算（null）⇒ 不比较：
   * 原先页面恒传 0，只要本表有余额就提示「与ECL测试差异」（2026-12-09 修）。
   *
   * @formula D1-15 ECL 应计提合计 − 本表小计期末审定数；D1-15 未测算时不提示
   * @name 与 D1-15 ECL 测算差异
   * @category logic_check
   * @sheet D1-4
   * @id d1-4.ecl-difference
   * @order 70
   * @source 差异为正表示少提（eclDifference，eclWarning）
   */
  const eclDifference: ComputedRef<number | null> = computed(() => {
    if (eclTestTotal.value === null) return null
    return eclTestTotal.value - subtotalRow.value.currentAudited
  })

  const eclWarning: ComputedRef<string | null> = computed(() => {
    const diff = eclDifference.value
    if (diff === null || Math.abs(diff) <= 0.005) return null
    const sign = diff > 0 ? '+' : '-'
    return `与ECL测试差异（ECL 应计提 − 本表期末审定）: ${sign}${Math.abs(diff).toFixed(2)}元`
  })

  // ─── Sub-Row CRUD ────────────────────────────────────────────────────────

  /** 在指定分类的固定父行后面新增一个子行 */
  function addSubRow(category: 'individual' | 'portfolio'): void {
    if (isReadonly.value) return

    const newRow: BadDebtRow = recalcRow({
      rowId: generateRowId(),
      category,
      label: '',
      isSubRow: true,
      priorUnadjusted: 0,
      priorAje: 0,
      priorRje: 0,
      priorAudited: 0,
      currentProvision: 0,
      currentRecovery: 0,
      currentReversal: 0,
      currentWriteOff: 0,
      currentOther: 0,
      currentUnadjusted: 0,
      currentAje: 0,
      currentRje: 0,
      currentAudited: 0,
    })

    if (category === 'individual') {
      individualRows.value = [...individualRows.value, newRow]
    } else {
      portfolioRows.value = [...portfolioRows.value, newRow]
    }
    scheduleSave()
  }

  /** 删除子行（仅允许删除 isSubRow=true 的行） */
  function removeSubRow(rowId: string): void {
    if (isReadonly.value) return

    // Search in individual rows
    const indTarget = individualRows.value.find(r => r.rowId === rowId)
    if (indTarget && indTarget.isSubRow) {
      individualRows.value = individualRows.value.filter(r => r.rowId !== rowId)
      scheduleSave()
      return
    }

    // Search in portfolio rows
    const portTarget = portfolioRows.value.find(r => r.rowId === rowId)
    if (portTarget && portTarget.isSubRow) {
      portfolioRows.value = portfolioRows.value.filter(r => r.rowId !== rowId)
      scheduleSave()
    }
  }

  // ─── Update Cell ─────────────────────────────────────────────────────────

  /** 编辑单元格 → 公式重算 → debounce 保存 */
  function updateCell(rowId: string, field: string, value: number | string): void {
    if (isReadonly.value) return

    // Try individual rows first
    let idx = individualRows.value.findIndex(r => r.rowId === rowId)
    if (idx !== -1) {
      const row = { ...individualRows.value[idx] }
      applyFieldUpdate(row, field, value)
      const recalculated = recalcRow(row)
      const newRows = [...individualRows.value]
      newRows[idx] = recalculated
      individualRows.value = newRows
      scheduleSave()
      return
    }

    // Try portfolio rows
    idx = portfolioRows.value.findIndex(r => r.rowId === rowId)
    if (idx !== -1) {
      const row = { ...portfolioRows.value[idx] }
      applyFieldUpdate(row, field, value)
      const recalculated = recalcRow(row)
      const newRows = [...portfolioRows.value]
      newRows[idx] = recalculated
      portfolioRows.value = newRows
      scheduleSave()
    }
  }

  function applyFieldUpdate(row: BadDebtRow, field: string, value: number | string): void {
    const numericFields: Array<keyof BadDebtRow> = [
      'priorUnadjusted', 'priorAje', 'priorRje',
      'currentProvision', 'currentRecovery', 'currentReversal',
      'currentWriteOff', 'currentOther',
      'currentAje', 'currentRje',
    ]
    if (field === 'label') {
      row.label = String(value)
    } else if (field === 'noteType') {
      row.noteType = String(value ?? '').trim()
    } else if (numericFields.includes(field as keyof BadDebtRow)) {
      ;(row as any)[field] = parseNum(value)
    }
  }

  // ─── 按票据种类小计块（源模板 R23/R24，喂 D1-1 审定表坏账区块）────────────
  //
  // 小计 = 同种类明细行逐列求和（模板 R23/R24 是录入格，平台改为推导，不再重复录入）。
  // 源模板只有 R23/R24 两行、上下零余量：其余种类（财务公司承兑汇票等）在 HTML 侧照常出行、
  // 喂 D1-1，OO 静态区只投影两行固定行（同步层 `SPEC_D104_NOTETYPE`）。

  /** 用当前编辑中的明细行（而不是库里的旧值）推导：D1-2 票据种类仍取 allResponses。 */
  function currentResponses(): Map<string, ChecklistResponse> {
    const map = new Map(allResponses.value)
    map.set(INDIVIDUAL_STORAGE_KEY, { item_id: INDIVIDUAL_STORAGE_KEY, conclusion: null, remark: serializeRows(individualRows.value) } as ChecklistResponse)
    map.set(PORTFOLIO_STORAGE_KEY, { item_id: PORTFOLIO_STORAGE_KEY, conclusion: null, remark: serializeRows(portfolioRows.value) } as ChecklistResponse)
    return map
  }

  const noteTypeDerivation = computed(() => deriveD1NoteTypeRows(currentResponses()))

  const noteTypeRows: ComputedRef<BadDebtNoteTypeRow[]> = computed(() =>
    noteTypeDerivation.value.rows.map((r) => recalcNoteTypeRow({ ...r, priorAudited: 0, currentAudited: 0 })),
  )

  /** 明细行可选的票据种类（= D1-2 的票据种类，固定两种恒在）。 */
  const noteTypeOptions = computed(() => readD1Categories(allResponses.value).map((c) => c.label))

  /** 某明细行当前归入的票据种类及来源（界面显示「自动：…」用）。 */
  function rowNoteType(row: BadDebtRow): D1BadDebtRowCategory {
    const map = allResponses.value
    return resolveD1BadDebtRowCategory(row, readD1Categories(map), readD1CategoriesWithBalance(map))
  }

  const noteTypeSubtotal: ComputedRef<BadDebtNoteTypeRow> = computed(() => {
    const rows = noteTypeRows.value
    const s = (k: keyof BadDebtNoteTypeRow) => calcSubtotal(rows.map((r) => Number(r[k]) || 0))
    return recalcNoteTypeRow({
      rowId: 'notetype-subtotal',
      noteType: '合计',
      isFixed: true,
      priorUnadjusted: s('priorUnadjusted'),
      priorAje: s('priorAje'),
      priorRje: s('priorRje'),
      priorAudited: 0,
      currentUnadjusted: s('currentUnadjusted'),
      currentAje: s('currentAje'),
      currentRje: s('currentRje'),
      currentAudited: 0,
    })
  })

  /**
   * 勾稽：按票据种类合计 应等于 D1-4 主体合计（源模板 R22 = R23 + R24）。
   *
   * 小计由明细行求和，差额只可能来自「找不到票据种类」的明细行 —— 报出这些行，请在明细行选择票据种类。
   *
   * @formula 按票据种类合计期初 / 期末未审 − 本表小计期初 / 期末未审，差额 ≤ 0.01 为一致
   * @name 按票据种类合计 ↔ 本表合计
   * @category logic_check
   * @sheet D1-4
   * @id d1-4.note-type-check
   * @order 60
   * @template R22 = R23 + R24
   * @source 模板 R22 = R23 + R24（noteTypeCheck）
   */
  const noteTypeCheck = computed(() => {
    const nt = noteTypeSubtotal.value
    const total = subtotalRow.value
    const priorDiff = nt.priorUnadjusted - total.priorUnadjusted
    const currentDiff = nt.currentUnadjusted - total.currentUnadjusted
    const ok = Math.abs(priorDiff) <= 0.01 && Math.abs(currentDiff) <= 0.01
    const { count, labels } = noteTypeDerivation.value.unclassified
    return {
      ok,
      priorDiff,
      currentDiff,
      /** D1-4 还没有金额时不报差异 */
      pending: !noteTypeDerivation.value.hasDetail,
      unclassifiedLabels: labels,
      message: ok
        ? '按票据种类小计与本表合计一致'
        : `${count} 行明细没有票据种类（${labels.join('、')}），未计入小计（期初差 ${priorDiff.toFixed(2)}，`
          + `期末差 ${currentDiff.toFixed(2)}）—— 请在上表「票据种类」列选择`,
    }
  })

  // ─── Cleanup ─────────────────────────────────────────────────────────────

  /** 向 G14 广播本期坏账净计提（计入损益） */
  watch(
    () => calcSourceEclProfitLoss(subtotalRow.value.currentProvision, subtotalRow.value.currentReversal),
    (amount) => { publishGCycleSourceEcl('D1', amount) },
    { immediate: true },
  )

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingSave(): void {
    if (!saveTimer) return
    clearTimeout(saveTimer)
    saveTimer = null
    persistToResponses()
  }
  registerPendingFlusher(flushPendingSave)

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingMetaSave(): void {
    if (!metaSaveTimer) return
    clearTimeout(metaSaveTimer)
    metaSaveTimer = null
    persistMeta()
  }
  registerPendingFlusher(flushPendingMetaSave)

  onBeforeUnmount(() => {
    if (saveTimer) {
      clearTimeout(saveTimer)
      persistToResponses()
    }
    if (metaSaveTimer) {
      clearTimeout(metaSaveTimer)
      persistMeta()
    }
  })

  // ─── Return ──────────────────────────────────────────────────────────────

  return {
    individualRows,
    portfolioRows,
    subtotalRow,
    eclDifference,
    eclWarning,
    auditProcedures,
    auditNote,
    auditConclusion,
    addSubRow,
    removeSubRow,
    updateCell,
    saveAuditProcedures,
    saveAuditNote,
    saveAuditConclusion,
    // 按票据种类小计块（= 明细行按票据种类求和，只读；源模板 R23/R24 → D1-1 审定表坏账区块取数源）
    noteTypeRows,
    noteTypeSubtotal,
    noteTypeCheck,
    noteTypeOptions,
    rowNoteType,
  }
}
