/**
 * useL2Adjustment — L2-3 调整分录核心逻辑 composable
 *
 * Spec: .kiro/specs/l2-interest-payable/
 * Task: 3.4
 * Requirements: 5.3
 *
 * 职责：
 * - 管理 AJE/RJE 调整分录条目
 * - 借贷平衡校验：总借方 = 总贷方
 * - EventBus publish 'adjustment:created' 通知 L2-1 审定表
 * - 与 L2-1 审定表双向同步
 * - 分录类型切换（AJE / RJE）
 *
 * 科目：2231 应付利息（贷方/负债类）
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { ElMessage } from 'element-plus'
import { calcSubtotal } from './useL2FormulaEngine'
import { eventBus } from '@/utils/eventBus'
import type { ChecklistResponse } from './useL2FormData'
import { L2_GROSS_FALLBACK_STANDARD } from './l2AccountScope'
import { roundCents } from '@/utils/decimal'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 调整分录条目 */
export interface AdjustmentEntry {
  /** 分录唯一ID */
  entryId: string
  /** 分录类型 */
  entryType: 'AJE' | 'RJE'
  /** 序号 */
  seqNo: number
  /** 科目编码 */
  accountCode: string
  /** 科目名称 */
  accountName: string
  /** 借方金额 */
  debitAmount: number
  /** 贷方金额 */
  creditAmount: number
  /** 调整事项说明（源模板 A 列） */
  description: string
  /** 类别（报表调整/账项调整/其他，源模板 B 列） */
  category: string
  /** 报表项目（源模板 C 列） */
  reportItem: string
  /** 附注项目（源模板 E 列） */
  noteItem: string
  /** 索引（源模板 I 列） */
  indexRef: string
  /** 创建时间 */
  createdAt: string
}

/** 类别选项（对齐源模板 B 列） */
export const ADJ_CATEGORY_OPTIONS = ['报表调整', '账项调整', '其他'] as const

/** 借贷平衡结果 */
export interface BalanceCheckResult {
  /** 总借方 */
  totalDebit: number
  /** 总贷方 */
  totalCredit: number
  /** 差额（借-贷） */
  diff: number
  /** 是否平衡 */
  isBalanced: boolean
}

export interface UseL2AdjustmentOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveField: (itemId: string, value: { conclusion?: string; remark?: string }) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
}

// ─── Constants ───────────────────────────────────────────────────────────────

const ITEM_ID_ENTRIES = 'L2-L2-3-entries'

/** 平衡校验阈值（0.01元内视为平衡） */
const BALANCE_THRESHOLD = 0.01

// ─── Helpers ─────────────────────────────────────────────────────────────────

function generateEntryId(): string {
  return `entry-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}

function parseNum(v: any): number {
  if (v == null) return 0
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

function safeParseEntries(jsonStr: string | null | undefined): AdjustmentEntry[] {
  if (!jsonStr) return []
  try {
    const parsed = JSON.parse(jsonStr)
    return Array.isArray(parsed) ? parsed.map(normalizeEntry) : []
  } catch {
    return []
  }
}

function normalizeEntry(raw: any): AdjustmentEntry {
  return {
    entryId: raw.entryId || generateEntryId(),
    entryType: raw.entryType === 'RJE' ? 'RJE' : 'AJE',
    seqNo: parseNum(raw.seqNo),
    accountCode: raw.accountCode || '',
    accountName: raw.accountName || '',
    debitAmount: parseNum(raw.debitAmount),
    creditAmount: parseNum(raw.creditAmount),
    description: raw.description || '',
    category: raw.category || (raw.entryType === 'RJE' ? '报表调整' : '账项调整'),
    reportItem: raw.reportItem || '',
    noteItem: raw.noteItem || '',
    indexRef: raw.indexRef || '',
    createdAt: raw.createdAt || new Date().toISOString(),
  }
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useL2Adjustment(options: UseL2AdjustmentOptions) {
  const { allResponses, wpId, projectId, saveField, debouncedSave } = options

  // ─── Reactive entries ──────────────────────────────────────────────────

  const entries = ref<AdjustmentEntry[]>([])
  const activeEntryType = ref<'AJE' | 'RJE'>('AJE')

  // Load from allResponses
  watch(
    () => allResponses.value.get(ITEM_ID_ENTRIES)?.remark,
    (jsonStr) => {
      entries.value = safeParseEntries(jsonStr)
    },
    { immediate: true },
  )

  // ─── Persist ───────────────────────────────────────────────────────────

  function persistEntries(): void {
    debouncedSave(ITEM_ID_ENTRIES, { remark: JSON.stringify(entries.value) })
  }

  // ─── Filtered by type ──────────────────────────────────────────────────

  /** AJE分录列表 */
  const ajeEntries: ComputedRef<AdjustmentEntry[]> = computed(() => {
    return entries.value.filter(e => e.entryType === 'AJE')
  })

  /** RJE分录列表 */
  const rjeEntries: ComputedRef<AdjustmentEntry[]> = computed(() => {
    return entries.value.filter(e => e.entryType === 'RJE')
  })

  /** 当前类型的分录列表 */
  const currentEntries: ComputedRef<AdjustmentEntry[]> = computed(() => {
    return activeEntryType.value === 'AJE' ? ajeEntries.value : rjeEntries.value
  })

  // ─── Balance check ─────────────────────────────────────────────────────

  /** AJE 借贷平衡检查 */
  const ajeBalanceCheck: ComputedRef<BalanceCheckResult> = computed(() => {
    const totalDebit = calcSubtotal(ajeEntries.value.map(e => e.debitAmount))
    const totalCredit = calcSubtotal(ajeEntries.value.map(e => e.creditAmount))
    const diff = roundCents(totalDebit - totalCredit)
    return {
      totalDebit,
      totalCredit,
      diff,
      isBalanced: Math.abs(diff) <= BALANCE_THRESHOLD,
    }
  })

  /** RJE 借贷平衡检查 */
  const rjeBalanceCheck: ComputedRef<BalanceCheckResult> = computed(() => {
    const totalDebit = calcSubtotal(rjeEntries.value.map(e => e.debitAmount))
    const totalCredit = calcSubtotal(rjeEntries.value.map(e => e.creditAmount))
    const diff = roundCents(totalDebit - totalCredit)
    return {
      totalDebit,
      totalCredit,
      diff,
      isBalanced: Math.abs(diff) <= BALANCE_THRESHOLD,
    }
  })

  /**
   * 当前类型的借贷平衡
   *
   * @formula Σ 借方金额 = Σ 贷方金额
   * @name 借贷平衡校验
   * @category logic_check
   * @sheet L2-3
   * @id l2-3.current-balance-check
   * @order 10
   * @source AJE/RJE 借贷平衡（|差额| ≤ 0.01）（currentBalanceCheck）
   */
  const currentBalanceCheck: ComputedRef<BalanceCheckResult> = computed(() => {
    return activeEntryType.value === 'AJE' ? ajeBalanceCheck.value : rjeBalanceCheck.value
  })

  // ─── L2-1 应付利息调整合计（供审定表消费） ─────────────────────────────

  /**
   * AJE净调整额（贷方-借方，正=调增应付利息，负=调减）
   *
   * @formula 科目 2231 贷方 − 借方
   * @name 2231 净调整额
   * @category 计算
   * @sheet L2-3
   * @id l2-3.aje-net-amount
   * @order 20
   * @source 净调增/调减应付利息（ajeNetAmount/rjeNetAmount）
   */
  const ajeNetAmount: ComputedRef<number> = computed(() => {
    const totalCredit = calcSubtotal(
      ajeEntries.value
        .filter(e => e.accountCode === L2_GROSS_FALLBACK_STANDARD)
        .map(e => e.creditAmount),
    )
    const totalDebit = calcSubtotal(
      ajeEntries.value
        .filter(e => e.accountCode === L2_GROSS_FALLBACK_STANDARD)
        .map(e => e.debitAmount),
    )
    return totalCredit - totalDebit
  })

  /** RJE净调整额 */
  const rjeNetAmount: ComputedRef<number> = computed(() => {
    const totalCredit = calcSubtotal(
      rjeEntries.value
        .filter(e => e.accountCode === L2_GROSS_FALLBACK_STANDARD)
        .map(e => e.creditAmount),
    )
    const totalDebit = calcSubtotal(
      rjeEntries.value
        .filter(e => e.accountCode === L2_GROSS_FALLBACK_STANDARD)
        .map(e => e.debitAmount),
    )
    return totalCredit - totalDebit
  })

  // ─── addEntry ──────────────────────────────────────────────────────────

  /**
   * 新增调整分录
   */
  function addEntry(entryType?: 'AJE' | 'RJE'): void {
    const type = entryType || activeEntryType.value
    const sameTypeEntries = entries.value.filter(e => e.entryType === type)
    const newEntry: AdjustmentEntry = {
      entryId: generateEntryId(),
      entryType: type,
      seqNo: sameTypeEntries.length + 1,
      accountCode: L2_GROSS_FALLBACK_STANDARD,
      accountName: '应付利息',
      debitAmount: 0,
      creditAmount: 0,
      description: '',
      category: type === 'RJE' ? '报表调整' : '账项调整',
      reportItem: '',
      noteItem: '',
      indexRef: '',
      createdAt: new Date().toISOString(),
    }

    entries.value = [...entries.value, newEntry]
    persistEntries()

    // Publish EventBus event for L2-1 to pick up
    publishAdjustmentCreated(newEntry)
  }

  // ─── removeEntry ───────────────────────────────────────────────────────

  function removeEntry(entryId: string): void {
    entries.value = entries.value.filter(e => e.entryId !== entryId)
    // Resequence
    let ajeSeq = 1
    let rjeSeq = 1
    entries.value = entries.value.map(e => {
      if (e.entryType === 'AJE') {
        return { ...e, seqNo: ajeSeq++ }
      }
      return { ...e, seqNo: rjeSeq++ }
    })
    persistEntries()
  }

  // ─── updateEntry ───────────────────────────────────────────────────────

  function updateEntry(entryId: string, field: string, value: any): void {
    const idx = entries.value.findIndex(e => e.entryId === entryId)
    if (idx === -1) return

    const entry = { ...entries.value[idx] }

    if (field === 'debitAmount' || field === 'creditAmount') {
      ;(entry as any)[field] = parseNum(value)
    } else {
      ;(entry as any)[field] = value
    }

    const newEntries = [...entries.value]
    newEntries[idx] = entry
    entries.value = newEntries
    persistEntries()
  }

  // ─── publishAdjustmentCreated ──────────────────────────────────────────

  /**
   * 发布 adjustment:created EventBus 事件
   * L2-1 审定表监听此事件以累加 AJE/RJE
   */
  function publishAdjustmentCreated(_entry: AdjustmentEntry): void {
    // 使用 mitt eventBus 发布（payload 为 void 类型，符合 Events 定义）
    eventBus.emit('adjustment:created')
  }

  // ─── 审计说明 / 结论 ────────────────────────────────────────────────────

  const auditNote = computed(() => allResponses.value.get('L2-L2-3-note')?.remark ?? '')
  const auditConclusion = computed(() => allResponses.value.get('L2-L2-3-conclusion')?.remark ?? '')

  function updateNote(field: 'note' | 'conclusion', value: string): void {
    debouncedSave(`L2-L2-3-${field}`, { remark: value })
  }

  // ─── submitAdjustment（提交/同步） ─────────────────────────────────────

  /**
   * 提交调整分录（校验平衡性后保存并通知审定表 + 推送 A13 错报）
   *
   * @formula 借贷平衡 → EventBus 'adjustment:created' + 'a13:push-misstatement'
   * @name 发布调整 + 推送 A13
   * @category 取数
   * @sheet L2-3
   * @id l2-3.submit-adjustment
   * @order 30
   * @source 通知 L2-1 审定表 + AJE 视为错报候选推送 A13（submitAdjustment）
   */
  async function submitAdjustment(): Promise<boolean> {
    const check = currentBalanceCheck.value
    if (!check.isBalanced) {
      ElMessage.warning(`借贷不平衡，差额${check.diff}元，请调整后再提交`)
      return false
    }

    // 持久化
    await saveField(ITEM_ID_ENTRIES, { remark: JSON.stringify(entries.value) })

    // 推送 A13 错报（AJE 视为错报候选）
    const ajeItems = ajeEntries.value.filter(e => e.debitAmount > 0 || e.creditAmount > 0)
    if (ajeItems.length > 0) {
      eventBus.emit('a13:push-misstatement', {
        wpCode: 'L2',
        source: 'L2-3',
        items: ajeItems.map(e => ({
          description: e.description || e.accountName,
          accountName: e.accountName,
          debit: e.debitAmount,
          credit: e.creditAmount,
          indexRef: e.indexRef,
        })),
        timestamp: Date.now(),
      } as any)
    }

    ElMessage.success('调整分录已保存')
    return true
  }

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    // 数据
    entries,
    ajeEntries,
    rjeEntries,
    currentEntries,
    activeEntryType,
    // 平衡检查
    ajeBalanceCheck,
    rjeBalanceCheck,
    currentBalanceCheck,
    // 审定表联动
    ajeNetAmount,
    rjeNetAmount,
    // 审计说明/结论
    auditNote,
    auditConclusion,
    updateNote,
    // 操作
    addEntry,
    removeEntry,
    updateEntry,
    submitAdjustment,
    publishAdjustmentCreated,
    // 常量
    ADJ_CATEGORY_OPTIONS,
  }
}

export default useL2Adjustment
