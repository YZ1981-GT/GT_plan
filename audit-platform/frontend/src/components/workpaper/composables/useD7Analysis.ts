/**
 * useD7Analysis — D7-4 分析表（4区块：借方/贷方发生额分析 + Top10债务人）
 *
 * Spec: .kiro/specs/d7-contract-liabilities/
 * Task: 9.1
 * Requirements: 9.1-9.10, 18.3, 23.2
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import {
  parseNum,
  calcSubtotal,
  calcChangeAmount,
  calcChangeRate,
  topNByField,
} from './useD7FormulaEngine'
import { eventBus } from '@/utils/eventBus'
import { PRESET_SEGMENTS } from '@/composables/useAgingConfig'
import { migrateD7FlatToNested } from '@/composables/useAgingMigration'
import type { ChecklistResponse } from './useD7FormData'
import type { DetailRow } from './useD7Detail'

/** 账龄段 key → 显示名（预置三年 / 五年两套段，自定义段回退显示 key） */
const AGING_SEGMENT_LABELS: Record<string, string> = Object.fromEntries(
  Object.values(PRESET_SEGMENTS).flat().map((s) => [s.key, s.label]),
)

// ─── Types ───────────────────────────────────────────────────────────────────

export interface AnalysisRow {
  rowId: string
  item: string            // 科目/对方科目
  amount: number          // 金额
  dataSource: string      // 数据来源
  /** 借方区 = 备注（模板 D 列）；贷方区 = 说明（模板 E 列） */
  remark: string
  /** 与对方科目核对（仅贷方区，模板「（三）贷方发生额分析」D 列） */
  counterCheck?: string
}

/** 存库的贷方分析行 → 前端行（载入与对拍守卫共用；缺省字段补空） */
export function normalizeD7CreditRow(r: any): AnalysisRow {
  return {
    rowId: r.rowId || generateRowId(),
    item: r.item || '',
    amount: parseNum(r.amount),
    dataSource: r.dataSource || '',
    remark: r.remark || '',
    counterCheck: r.counterCheck || '',
  }
}

export interface Top10Row {
  customerName: string
  endBalance: number
  priorBalance: number
  changeAmount: number
  changeRate: number | '' | 'N/A'
  aging: string
  postTransfer: number
}

export interface UseD7AnalysisOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  wpId: Ref<string>
  projectId: Ref<string>
  /** 项目审计年度（「从序时账导入」按它取序时账） */
  auditYear?: Ref<number | null | undefined>
}

/** D7-4「从序时账导入」调的 resolver 端点（后端 `routers/auto_data.py`） */
export function d7LedgerAnalysisUrl(projectId: string): string {
  return `/api/projects/${projectId}/auto-data/d7_ledger_analysis`
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

function safeParseArray(jsonStr: string | null | undefined): any[] {
  if (!jsonStr) return []
  try {
    const parsed = JSON.parse(jsonStr)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function generateRowId(): string {
  return `ana-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD7Analysis(options: UseD7AnalysisOptions) {
  const { allResponses, debouncedSave } = options

  // ─── (一) 借方发生额分析 ────────────────────────────────────────────

  const debitRows = ref<AnalysisRow[]>([])

  watch(
    () => allResponses.value.get('D7-4-debit-rows')?.remark,
    (jsonStr) => {
      debitRows.value = safeParseArray(jsonStr).map((r: any) => ({
        rowId: r.rowId || generateRowId(),
        item: r.item || '',
        amount: parseNum(r.amount),
        dataSource: r.dataSource || '',
        remark: r.remark || '',
      }))
    },
    { immediate: true },
  )

  const debitTotal: ComputedRef<number> = computed(() => {
    // From TB (trial_balance debit total for account 2205)
    return parseNum(allResponses.value.get('D7-4-debit-total')?.remark)
  })

  /**
   * @formula 试算表借方发生额 − Σ 借方分拆行金额
   * @name 借方发生额分拆核对
   * @category logic_check
   * @sheet D7-4
   * @id d7-4.debit-split-diff
   * @order 30
   * @source 借方发生额分拆合计与试算表核对，差额不为 0 提示（debitDiff）
   */
  const debitDiff: ComputedRef<number> = computed(() => {
    const rowsSum = calcSubtotal(debitRows.value.map(r => r.amount))
    return debitTotal.value - rowsSum
  })

  // ─── (三) 贷方发生额分析 ────────────────────────────────────────────

  const creditRows = ref<AnalysisRow[]>([])

  watch(
    () => allResponses.value.get('D7-4-credit-rows')?.remark,
    (jsonStr) => {
      creditRows.value = safeParseArray(jsonStr).map(normalizeD7CreditRow)
    },
    { immediate: true },
  )

  const creditTotal: ComputedRef<number> = computed(() => {
    return parseNum(allResponses.value.get('D7-4-credit-total')?.remark)
  })

  /**
   * @formula 试算表贷方发生额 − Σ 贷方分拆行金额
   * @name 贷方发生额分拆核对
   * @category logic_check
   * @sheet D7-4
   * @id d7-4.credit-split-diff
   * @order 40
   * @source 贷方发生额分拆合计与试算表核对，差额不为 0 提示（creditDiff）
   */
  const creditDiff: ComputedRef<number> = computed(() => {
    const rowsSum = calcSubtotal(creditRows.value.map(r => r.amount))
    return creditTotal.value - rowsSum
  })

  // ─── (四) Top10 债务人 ──────────────────────────────────────────────

  const top10Rows: ComputedRef<Top10Row[]> = computed(() => {
    const d7DetailJson = allResponses.value.get('D7-2-rows')?.remark
    const detailRows: DetailRow[] = safeParseArray(d7DetailJson) as DetailRow[]

    if (detailRows.length === 0) return []

    // Sort by endAudited desc, take top 10
    const sorted = topNByField(detailRows, 'endAudited', 10)

    return sorted.map(r => {
      const endBalance = parseNum(r.endAudited)
      const priorBalance = parseNum(r.priorAudited)
      // 账龄说明：现行明细行存嵌套 agingAudited（按段 key），历史数据是扁平 endAging1~4。
      // 原先只读扁平字段 ⇒ 现行数据的账龄说明恒为空；这里两种都经 migrateD7FlatToNested 归一后读
      const agingParts: string[] = []
      const audited = (migrateD7FlatToNested(r) as { agingAudited?: Record<string, number> }).agingAudited ?? {}
      for (const [key, amount] of Object.entries(audited)) {
        if (parseNum(amount) > 0) agingParts.push(AGING_SEGMENT_LABELS[key] ?? key)
      }

      return {
        customerName: r.companyName || r.contractName || '',
        endBalance,
        priorBalance,
        changeAmount: calcChangeAmount(priorBalance, endBalance),
        changeRate: calcChangeRate(priorBalance, endBalance),
        aging: agingParts.join('、') || '-',
        postTransfer: parseNum(r.postTransfer),
      }
    })
  })

  // Top10 集中度
  /**
   * @formula 前 10 名期末审定合计 ÷ 明细期末审定合计
   * @name 前 10 名集中度
   * @category 计算
   * @sheet D7-4
   * @id d7-4.top10-concentration
   * @order 50
   * @source 前 10 名债权人集中度（top10Concentration）
   */
  const top10Concentration: ComputedRef<number> = computed(() => {
    if (top10Rows.value.length === 0) return 0
    const top10Sum = calcSubtotal(top10Rows.value.map(r => r.endBalance))
    const d7DetailJson = allResponses.value.get('D7-2-rows')?.remark
    const detailRows: DetailRow[] = safeParseArray(d7DetailJson) as DetailRow[]
    const totalEndAudited = calcSubtotal(detailRows.map(r => parseNum(r.endAudited)))
    if (totalEndAudited === 0) return 0
    return top10Sum / totalEndAudited
  })

  /**
   * @formula 前 10 名集中度 > 50%
   * @name 高集中度提示
   * @category logic_check
   * @sheet D7-4
   * @id d7-4.high-concentration
   * @order 60
   * @source 集中度超过 50% 时提示（isHighConcentration）
   */
  const isHighConcentration: ComputedRef<boolean> = computed(() => {
    return top10Concentration.value > 0.5
  })

  // ─── publishSignificantChange ──────────────────────────────────────

  function publishSignificantChange(): void {
    // Check if any top10 row has change rate > 30%
    for (const row of top10Rows.value) {
      if (typeof row.changeRate === 'number' && Math.abs(row.changeRate) > 0.3) {
        try {
          eventBus.emit('analytical:significant-change', {
            wpCode: 'D7',
            changeRate: row.changeRate,
            item: row.customerName,
            timestamp: Date.now(),
          })
        } catch { /* non-blocking */ }
        break
      }
    }
  }

  // ─── Audit Notes ─────────────────────────────────────────────────────

  const auditNotes = ref<{ explanation: string; conclusion: string }>({
    explanation: '',
    conclusion: '',
  })

  watch(allResponses, (map) => {
    auditNotes.value.explanation = map.get('D7-4-note-explanation')?.remark || ''
    auditNotes.value.conclusion = map.get('D7-4-note-conclusion')?.remark || ''
  }, { immediate: true })

  watch(() => auditNotes.value.explanation, (v) => debouncedSave('D7-4-note-explanation', { remark: v }))
  watch(() => auditNotes.value.conclusion, (v) => debouncedSave('D7-4-note-conclusion', { remark: v }))

  // ─── Persist helpers for debit/credit rows ───────────────────────────

  function persistDebitRows(): void {
    debouncedSave('D7-4-debit-rows', { remark: JSON.stringify(debitRows.value) })
  }

  function persistCreditRows(): void {
    debouncedSave('D7-4-credit-rows', { remark: JSON.stringify(creditRows.value) })
  }

  function addDebitRow(): void {
    debitRows.value = [...debitRows.value, { rowId: generateRowId(), item: '', amount: 0, dataSource: '', remark: '' }]
    persistDebitRows()
  }

  function addCreditRow(): void {
    creditRows.value = [...creditRows.value, normalizeD7CreditRow({})]
    persistCreditRows()
  }

  function removeDebitRow(rowId: string): void {
    debitRows.value = debitRows.value.filter(r => r.rowId !== rowId)
    persistDebitRows()
  }

  function removeCreditRow(rowId: string): void {
    creditRows.value = creditRows.value.filter(r => r.rowId !== rowId)
    persistCreditRows()
  }

  function updateDebitCell(rowId: string, field: string, value: any): void {
    debitRows.value = debitRows.value.map(r => {
      if (r.rowId !== rowId) return r
      const updated = { ...r }
      if (field === 'amount') updated.amount = parseNum(value)
      else (updated as any)[field] = value
      return updated
    })
    persistDebitRows()
  }

  function updateCreditCell(rowId: string, field: string, value: any): void {
    creditRows.value = creditRows.value.map(r => {
      if (r.rowId !== rowId) return r
      const updated = { ...r }
      if (field === 'amount') updated.amount = parseNum(value)
      else (updated as any)[field] = value
      return updated
    })
    persistCreditRows()
  }

  // ─── 从序时账导入（调用后端 d7_ledger_analysis resolver） ──────────

  async function importFromLedger(): Promise<void> {
    try {
      const http = (await import('@/utils/http')).default
      // 🔴 原先年度取 `D7-4-audit-year`（没有任何写入方 ⇒ 恒提示未设年度）、调 `/api/auto-data/d7_ledger_analysis`
      //    （不存在的路由）；改取项目审计年度、调真路由 `/api/projects/{项目}/auto-data/{source}`
      const year = options.auditYear?.value ?? null
      if (year == null) {
        // 同一块里后面有 `const { ElMessage } = await import(...)`：这里直接用会落进暂时性死区（ReferenceError）
        ;(await import('element-plus')).ElMessage.warning('未设置审计年度，无法读取序时账分析')
        return
      }
      const res = await http.get(d7LedgerAnalysisUrl(options.projectId.value), { params: { year } })
      const data = res.data?.data || res.data || {}

      // Fill debit rows
      const debitByCounter: Array<{ counter_account: string; amount: number }> = data.debit_by_counter || []
      if (debitByCounter.length > 0) {
        debitRows.value = debitByCounter.map((r: any) => ({
          rowId: generateRowId(),
          item: r.counter_account || '未知',
          amount: r.amount || 0,
          dataSource: '序时账导入',
          remark: '',
        }))
        persistDebitRows()
      }

      // Fill credit rows
      const creditByCounter: Array<{ counter_account: string; amount: number }> = data.credit_by_counter || []
      if (creditByCounter.length > 0) {
        creditRows.value = creditByCounter.map((r: any) => normalizeD7CreditRow({
          item: r.counter_account || '未知',
          amount: r.amount || 0,
          dataSource: '序时账导入',
        }))
        persistCreditRows()
      }

      // 试算表借 / 贷合计（D7-4-debit-total / credit-total）由公式管理「刷新」按余额表 2205 叶子发生额写，这里不写
      // （序时账一级码合计与余额表口径不同，两个写入方会互相覆盖）

      const { ElMessage } = await import('element-plus')
      ElMessage.success(`已从序时账导入：借方${debitByCounter.length}项，贷方${creditByCounter.length}项`)
    } catch {
      const { ElMessage } = await import('element-plus')
      ElMessage.error('从序时账导入失败，请稍后重试')
    }
  }

  // ─── Return ──────────────────────────────────────────────────────────

  return {
    debitRows,
    debitTotal,
    debitDiff,
    creditRows,
    creditTotal,
    creditDiff,
    top10Rows,
    top10Concentration,
    isHighConcentration,
    auditNotes,
    publishSignificantChange,
    importFromLedger,
    addDebitRow,
    addCreditRow,
    removeDebitRow,
    removeCreditRow,
    updateDebitCell,
    updateCreditCell,
  }
}

export default useD7Analysis
