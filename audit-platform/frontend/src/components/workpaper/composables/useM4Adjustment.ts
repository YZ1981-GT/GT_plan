/**
 * useM4Adjustment — M4-3 调整分录汇总 composable
 *
 * Spec: .kiro/specs/m4-capital-reserve/
 * Task: 3.4
 * Requirements: 5.3
 *
 * 职责：
 * - AJE/RJE 调整分录行管理
 * - 借贷平衡校验（∑借方 === ∑贷方）
 * - EventBus publish 'adjustment:created'
 * - 双向同步M4-1审定表（M4-1订阅该事件刷新AJE/RJE列）
 *
 * 科目：4002 资本公积（**贷方/权益类！**）
 * 调增资本公积→贷方增加（贷记4002），调减资本公积→借方减少（借记4002）
 * 注意方向与M3库存股（借方备抵，调增→借方）相反！
 */
import { computed, ref, type ComputedRef } from 'vue'
import { eventBus } from '@/utils/eventBus'
import { calcSubtotal } from './useM4FormulaEngine'
import type { useM4FormData } from './useM4FormData'
import { M_CYCLE_ACCOUNT } from './mCycleAccountScope'
import { roundCents } from '@/utils/decimal'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 调整分录类型 */
export type M4AdjustmentType = 'AJE' | 'RJE'

/** 调整分录类别 */
export type M4AdjustmentCategory = '报表调整' | '账项调整' | '重分类' | '其他' | ''

/** 调整分录行 */
export interface M4AdjustmentEntry {
  /** 序号 */
  index: number
  /** 调整事项说明 */
  description: string
  /** 类别 */
  category: M4AdjustmentCategory
  /** 报表项目 */
  reportItem: string
  /** 科目名称 */
  accountName: string
  /** 附注项目 */
  noteItem: string
  /** AJE or RJE */
  type: M4AdjustmentType
  /** 借方调整金额 */
  debitAmount: number
  /** 贷方调整金额 */
  creditAmount: number
  /** 索引号 */
  refIndex: string
  /** 备注 */
  remark: string
}

/** 借贷平衡状态 */
export interface M4BalanceStatus {
  /** 借方合计 */
  totalDebit: number
  /** 贷方合计 */
  totalCredit: number
  /** 差额 */
  diff: number
  /** 是否平衡（差额绝对值≤0.01） */
  isBalanced: boolean
}

// ─── Constants ───────────────────────────────────────────────────────────────

const BALANCE_THRESHOLD = 0.01

// ─── Composable ──────────────────────────────────────────────────────────────

/**
 * M4-3 调整分录业务逻辑（借贷平衡+EventBus+双向同步M4-1）
 *
 * @param formData 由调用方传入的 useM4FormData 实例
 *
 * @formula Σ 借方金额 = Σ 贷方金额
 * @name 借贷平衡校验
 * @category logic_check
 * @sheet M4-3
 * @id m4-3.use-m4-adjustment
 * @order 10
 * @source 调整分录借贷平衡
 *
 * @formula 账项调整→AJE / 重分类调整→RJE 汇总回写 M4-1
 * @name AJE/RJE 回写审定表
 * @category 取数
 * @sheet M4-3
 * @id m4-3.use-m4-adjustment-2
 * @order 20
 * @source 监听调整分录创建事件，按账项调整与重分类调整汇总回写审定表（onAdjustmentCreated）
 */
export function useM4Adjustment(formData: ReturnType<typeof useM4FormData>) {
  const { debouncedSave, saveBatch } = formData

  // ─── 1. State ─────────────────────────────────────────────────────────

  const entries = ref<M4AdjustmentEntry[]>([])
  const activeType = ref<M4AdjustmentType>('AJE')

  // ─── 2. 计算属性 ──────────────────────────────────────────────────────

  /** 当前类型的分录 */
  const filteredEntries: ComputedRef<M4AdjustmentEntry[]> = computed(() => {
    return entries.value.filter(e => e.type === activeType.value)
  })

  /** AJE分录 */
  const ajeEntries: ComputedRef<M4AdjustmentEntry[]> = computed(() => {
    return entries.value.filter(e => e.type === 'AJE')
  })

  /** RJE分录 */
  const rjeEntries: ComputedRef<M4AdjustmentEntry[]> = computed(() => {
    return entries.value.filter(e => e.type === 'RJE')
  })

  /** AJE 借贷平衡状态 */
  const ajeBalance: ComputedRef<M4BalanceStatus> = computed(() => {
    return _calcBalance(ajeEntries.value)
  })

  /** RJE 借贷平衡状态 */
  const rjeBalance: ComputedRef<M4BalanceStatus> = computed(() => {
    return _calcBalance(rjeEntries.value)
  })

  /** 当前类型的借贷平衡 */
  const currentBalance: ComputedRef<M4BalanceStatus> = computed(() => {
    return activeType.value === 'AJE' ? ajeBalance.value : rjeBalance.value
  })

  /**
   * AJE 对科目4002资本公积的净影响
   * 资本公积是贷方权益类：贷方增加=调增资本公积，借方减少=调减资本公积
   * 净影响 = 贷方 - 借方（正=净增，负=净减）
   * ⚠️ 与M3库存股（借方备抵：借方-贷方）方向相反！
   */
  const ajeNet4002: ComputedRef<number> = computed(() => {
    const entries4002 = ajeEntries.value.filter(e => e.accountName.includes('资本公积'))
    const debit = calcSubtotal(entries4002.map(e => e.debitAmount))
    const credit = calcSubtotal(entries4002.map(e => e.creditAmount))
    return credit - debit // 权益类贷方：贷方净增=调增
  })

  /** RJE 对科目4002的净影响 */
  const rjeNet4002: ComputedRef<number> = computed(() => {
    const entries4002 = rjeEntries.value.filter(e => e.accountName.includes('资本公积'))
    const debit = calcSubtotal(entries4002.map(e => e.debitAmount))
    const credit = calcSubtotal(entries4002.map(e => e.creditAmount))
    return credit - debit // 权益类贷方：贷方净增=调增
  })

  function _calcBalance(items: M4AdjustmentEntry[]): M4BalanceStatus {
    const totalDebit = roundCents(calcSubtotal(items.map(e => e.debitAmount)))
    const totalCredit = roundCents(calcSubtotal(items.map(e => e.creditAmount)))
    const diff = roundCents(totalDebit - totalCredit)
    return {
      totalDebit,
      totalCredit,
      diff,
      isBalanced: Math.abs(diff) <= BALANCE_THRESHOLD,
    }
  }

  // ─── 3. 行操作 ────────────────────────────────────────────────────────

  /** 新增调整分录行 */
  function addEntry(type?: M4AdjustmentType): void {
    const t = type || activeType.value
    const newEntry: M4AdjustmentEntry = {
      index: entries.value.length + 1,
      description: '',
      category: '',
      reportItem: '',
      accountName: '',
      noteItem: '',
      type: t,
      debitAmount: 0,
      creditAmount: 0,
      refIndex: '',
      remark: '',
    }
    entries.value.push(newEntry)
    _triggerSave(entries.value.length - 1)
  }

  /** 删除分录行 */
  function removeEntry(index: number): void {
    if (index < 0 || index >= entries.value.length) return
    entries.value.splice(index, 1)
    // 重新编号
    entries.value.forEach((e, i) => { e.index = i + 1 })
    _triggerSaveAll()
  }

  /** 更新分录行字段 */
  function updateEntry(
    index: number,
    field: keyof M4AdjustmentEntry,
    value: string | number,
  ): void {
    if (index < 0 || index >= entries.value.length) return
    const entry = entries.value[index] as any
    entry[field] = value
    _triggerSave(index)
  }

  /** 切换 AJE/RJE Tab */
  function switchType(type: M4AdjustmentType): void {
    activeType.value = type
  }

  // ─── 4. EventBus 发布 + 双向同步M4-1 ─────────────────────────────────

  /**
   * 保存并发布 'adjustment:created' 事件
   * - 借贷平衡校验通过才允许发布
   * - 通知 A13 审计调整汇总
   * - 双向同步 M4-1 审定表（M4-1 订阅该事件刷新 AJE/RJE 列）
   */
  async function saveAndPublish(): Promise<void> {
    const balance = currentBalance.value
    if (!balance.isBalanced) {
      return // 不平衡时不允许发布
    }

    // 批量保存
    const items = entries.value.map((entry, i) => {
      const n = i + 1
      return [
        { itemId: `M4-3-entry-${n}-type`, data: { remark: entry.type } },
        { itemId: `M4-3-entry-${n}-desc`, data: { remark: entry.description || null } },
        { itemId: `M4-3-entry-${n}-category`, data: { remark: entry.category || null } },
        { itemId: `M4-3-entry-${n}-report`, data: { remark: entry.reportItem || null } },
        { itemId: `M4-3-entry-${n}-account`, data: { remark: entry.accountName || null } },
        { itemId: `M4-3-entry-${n}-note`, data: { remark: entry.noteItem || null } },
        { itemId: `M4-3-entry-${n}-debit`, data: { remark: entry.debitAmount ? String(entry.debitAmount) : null } },
        { itemId: `M4-3-entry-${n}-credit`, data: { remark: entry.creditAmount ? String(entry.creditAmount) : null } },
        { itemId: `M4-3-entry-${n}-ref`, data: { remark: entry.refIndex || null } },
        { itemId: `M4-3-entry-${n}-remark`, data: { remark: entry.remark || null } },
      ]
    }).flat()

    await saveBatch(items)

    // EventBus publish（双向同步M4-1 + 通知A13）
    eventBus.emit('adjustment:created', {
      wpCode: 'M4',
      accountCode: M_CYCLE_ACCOUNT.M4.code,
      ajeNet: ajeNet4002.value,
      rjeNet: rjeNet4002.value,
      timestamp: Date.now(),
    } as any)
  }

  // ─── 5. 保存触发 ──────────────────────────────────────────────────────

  function _triggerSave(rowIndex: number): void {
    const entry = entries.value[rowIndex]
    if (!entry) return
    const n = rowIndex + 1
    debouncedSave(`M4-3-entry-${n}-data`, {
      remark: JSON.stringify({
        index: entry.index,
        type: entry.type,
        description: entry.description,
        category: entry.category,
        reportItem: entry.reportItem,
        accountName: entry.accountName,
        noteItem: entry.noteItem,
        debitAmount: entry.debitAmount,
        creditAmount: entry.creditAmount,
        refIndex: entry.refIndex,
        remark: entry.remark,
      }),
    })
  }

  function _triggerSaveAll(): void {
    for (let i = 0; i < entries.value.length; i++) {
      _triggerSave(i)
    }
  }

  // ─── Return ────────────────────────────────────────────────────────────

  return {
    // State
    entries,
    activeType,

    // 计算
    filteredEntries,
    ajeEntries,
    rjeEntries,
    ajeBalance,
    rjeBalance,
    currentBalance,
    ajeNet4002,
    rjeNet4002,

    // 行操作
    addEntry,
    removeEntry,
    updateEntry,
    switchType,

    // 保存+发布
    saveAndPublish,
  }
}

export default useM4Adjustment
