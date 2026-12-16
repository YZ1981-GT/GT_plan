/**
 * useD7Adjudication — D7-1 审定表（双区块：按性质+按账龄，含扣减行）
 *
 * 金额全部读审定表模型 `d7AdjudicationModel`（单一来源，后端 `formula_hub/d7_adjudication.py` 同口径移植；
 * spec d5-d6-d7-formula-hub-linkage §3）：
 *   一、按性质分类（固定 4 行）：D7-2 有行时 未审 / 调整 / 重分类 = D7-2 同性质 SUMIF（期末未审取「期末未审余额」）；
 *       没有行时取审定表手工格；减：计入其他非流动负债手工；合同负债合计 = 小计 − 扣减
 *   二、按账龄分类（项目账龄配置段）：期末审定 = Σ 审定账龄，调整手工拆分；合计 / 试算平衡表数 / 差异数
 *   🔴 原先未审取 D7-2「审定」、调整取 D7-3 汇总表（借方当 AJE、贷方当 RJE）⇒ 调整算两遍。已审批调整现由公式管理
 *      带入 D7-2 单位行（formula_hub/d7_adjustment_bringin）。
 *
 * Spec: .kiro/specs/d7-contract-liabilities-enhancement/ Task 6；d5-d6-d7-formula-hub-linkage §3
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { calcChangeAmount } from './useD7FormulaEngine'
// 审定表变动率按模板 D7-1 K 列（期初为 0、期末为正 → 100%，原先记 N/A）；分析表 D7 仍用 calcChangeRate
import { calcTemplateChangeRate } from './templateChangeRate'
import { eventBus } from '@/utils/eventBus'
import type { DerivedCellState } from './shared/dynamicAdjudicationRows'
import type { ClassModelRow, Totals } from './shared/classAdjudicationModel'
import {
  D7_DEDUCTION_KEY, D7_NATURE_ROWS, D7_TB_CURRENT, D7_TB_PRIOR, d7CellItemId, readD7AdjudicationModel,
  type D7AdjudicationModel,
} from './d7AdjudicationModel'
import type { ChecklistResponse } from './useD7FormData'
import type useD7CrossSheet from './useD7CrossSheet'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface AdjudicationRow {
  rowKey: string
  label: string
  priorUnadjusted: number
  priorAje: number
  priorRje: number
  priorAudited: number
  currentUnadjusted: number
  currentAje: number
  currentRje: number
  currentAudited: number
  changeAmount: number
  changeRate: number | '' | 'N/A'
  reasonAnalysis: string
  isFromCrossSheet: boolean
  isEditable: boolean
  isDeductionRow: boolean
  rowType: 'detail' | 'subtotal' | 'deduction' | 'total' | 'tb' | 'diff'
  /** 逐格覆盖态：仅派生格（期末未审）在 S2/S4 时有条目 */
  cellOverrides?: Record<string, { state: DerivedCellState; stored: number; snap: number; derived: number }>
}

export interface UseD7AdjudicationOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  crossSheet: ReturnType<typeof useD7CrossSheet>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  wpId: Ref<string>
  projectId: Ref<string>
  /** TB 预填种子（科目2205期末审定数，来自后端 project_context.tb_amount）；仅在用户未手工保存试算平衡表数时回退使用 */
  tbSeedAmount?: Ref<number>
  isReadonly?: Ref<boolean>
}

export type D7Block = 'nature' | 'aging'

// ─── Helpers ─────────────────────────────────────────────────────────────────

/**
 * @formula 期初=0 且 审定=0 → 空；期初=0 且 审定>0 → 1；期初=0 且 审定<0 → 'N/A'；其他 → 变动额 ÷ 期初审定
 * @name 变动率
 * @category 计算
 * @sheet D7-1
 * @id d7-1.change-rate
 * @order 50
 * @source 模板 D7-1 K 列口径；|变动率|>30% 高亮（calcTemplateChangeRate、isChangeRateExceeding）
 */
function fromTotals(rowKey: string, label: string, t: Totals, extra: Partial<AdjudicationRow>): AdjudicationRow {
  return {
    rowKey, label,
    priorUnadjusted: t.prior.unadjusted, priorAje: t.prior.aje, priorRje: t.prior.rje, priorAudited: t.prior.audited,
    currentUnadjusted: t.current.unadjusted, currentAje: t.current.aje, currentRje: t.current.rje,
    currentAudited: t.current.audited,
    changeAmount: calcChangeAmount(t.prior.audited, t.current.audited),
    changeRate: calcTemplateChangeRate(t.prior.audited, t.current.audited),
    reasonAnalysis: '', isFromCrossSheet: false, isEditable: false, isDeductionRow: false, rowType: 'subtotal',
    ...extra,
  }
}

function fromModelRow(r: ClassModelRow, map: Map<string, ChecklistResponse>, rowType: AdjudicationRow['rowType'],
  isDeductionRow = false): AdjudicationRow {
  return fromTotals(r.rowKey, r.label, r, {
    reasonAnalysis: map.get(d7CellItemId(r.section as D7Block, r.rowKey, 'reasonAnalysis'))?.remark || '',
    isFromCrossSheet: r.derivedCurrentUnadjusted !== null,
    isEditable: true,
    isDeductionRow,
    rowType,
    ...(r.override ? { cellOverrides: { currentUnadjusted: r.override } } : {}),
  })
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD7Adjudication(options: UseD7AdjudicationOptions) {
  const { allResponses, crossSheet, debouncedSave, tbSeedAmount } = options
  const isReadonly = options.isReadonly ?? ref(false)

  const model: ComputedRef<D7AdjudicationModel> = computed(() => {
    const map = allResponses.value
    return readD7AdjudicationModel((id) => map.get(id)?.remark, crossSheet.agingSegments.value)
  })

  // ─── Trial Balance ─────────────────────────────────────────────────────

  const trialBalanceAmount = computed<number>(() => model.value.trialBalance.current ?? tbSeedAmount?.value ?? 0)

  // ─── Nature Rows ───────────────────────────────────────────────────────

  const natureRows: ComputedRef<AdjudicationRow[]> = computed(() => {
    const map = allResponses.value
    const m = model.value
    return [
      ...m.nature.rows.map((r) => fromModelRow(r, map, 'detail')),
      fromTotals('nature-subtotal', '小计', m.nature.subtotal, {}),
      fromModelRow(m.nature.deduction, map, 'deduction', true),
      fromTotals('contract-liability-total', '合同负债合计', m.nature.total, { rowType: 'total' }),
    ]
  })

  // ─── Aging Rows ────────────────────────────────────────────────────────

  const agingRows: ComputedRef<AdjudicationRow[]> = computed(() => {
    const map = allResponses.value
    const m = model.value
    const total = fromTotals('aging-total', '合计', m.aging.total, {})
    const tbPrior = m.trialBalance.prior ?? 0
    const tbCurrent = trialBalanceAmount.value
    const zero = { priorUnadjusted: 0, priorAje: 0, priorRje: 0, currentUnadjusted: 0, currentAje: 0, currentRje: 0,
      changeAmount: 0, changeRate: '' as const, reasonAnalysis: '', isFromCrossSheet: false, isEditable: false,
      isDeductionRow: false }
    return [
      ...m.aging.rows.map((r) => fromModelRow(r, map, 'detail')),
      total,
      { rowKey: 'trial-balance', label: '试算平衡表数', ...zero, priorAudited: tbPrior, currentAudited: tbCurrent, rowType: 'tb' },
      { rowKey: 'difference', label: '差异数', ...zero, priorAudited: total.priorAudited - tbPrior,
        currentAudited: total.currentAudited - tbCurrent, rowType: 'diff' },
    ]
  })

  /**
   * @formula 按账龄合计 − 试算平衡表数(2205)
   * @name 试算平衡表数核对
   * @category logic_check
   * @sheet D7-1
   * @id d7-1.trial-balance-diff
   * @order 90
   * @source 审定合计与 TB 合同负债(2205)核对（trialBalanceDiff）
   */
  const trialBalanceDiff: ComputedRef<number> = computed(() => model.value.aging.total.current.audited - trialBalanceAmount.value)

  // ─── Cross Validation（按性质小计 vs 按账龄合计，期末审定）────────────────

  const crossValidationWarning: ComputedRef<string | null> = computed(() => {
    const diff = model.value.nature.subtotal.current.audited - model.value.aging.total.current.audited
    if (Math.abs(diff) <= 0.01) return null
    return `按性质分类合计与按账龄分类合计不一致，差额：${diff.toFixed(2)}元`
  })

  // ─── Audit Notes ───────────────────────────────────────────────────────

  const auditNotes = ref<{ explanation: string; conclusion: string; agingExplanation: string }>({
    explanation: '', conclusion: '', agingExplanation: '',
  })

  watch(allResponses, (map) => {
    auditNotes.value.explanation = map.get('D7-1-note-explanation')?.remark || ''
    auditNotes.value.conclusion = map.get('D7-1-note-conclusion')?.remark || ''
    auditNotes.value.agingExplanation = map.get('D7-1-note-aging-explanation')?.remark || ''
  }, { immediate: true })

  watch(() => auditNotes.value.explanation, (v) => debouncedSave('D7-1-note-explanation', { remark: v }))
  watch(() => auditNotes.value.conclusion, (v) => debouncedSave('D7-1-note-conclusion', { remark: v }))
  watch(() => auditNotes.value.agingExplanation, (v) => debouncedSave('D7-1-note-aging-explanation', { remark: v }))

  // ─── 派生格逐格落库 + snap 维护（四态状态机）─────────────────────────────
  // 只写**未被覆盖**的格（S1/S3）；S2/S4 跳过 ⇒ 冻结 snap 在覆盖发生时的派生值，S4 才可达。

  function _derivedCells(): Array<{ block: D7Block; rowKey: string; derived: number; state: DerivedCellState | null }> {
    const m = model.value
    return [...m.nature.rows, ...m.aging.rows]
      .filter((r) => r.derivedCurrentUnadjusted !== null)
      .map((r) => ({ block: r.section as D7Block, rowKey: r.rowKey, derived: r.derivedCurrentUnadjusted as number,
        state: r.override?.state ?? null }))
  }

  function _writeCellIfChanged(itemId: string, value: number): void {
    const next = String(value)
    if (allResponses.value.get(itemId)?.remark === next) return
    debouncedSave(itemId, { remark: next })
  }

  function readCellOrNull(itemId: string): number | null {
    const raw = allResponses.value.get(itemId)?.remark
    if (raw == null || raw === '') return null
    const n = Number(raw)
    return Number.isFinite(n) ? n : null
  }

  function syncDerivedCellsIntoStore(): void {
    if (isReadonly.value) return
    for (const { block, rowKey, derived, state } of _derivedCells()) {
      if (state === 'S2' || state === 'S4') continue // 冻结 snap，不跟随上游
      const id = d7CellItemId(block, rowKey, 'currentUnadjusted')
      // 从未写过且派生为 0：不落 0（打开底稿不该批量写零）
      if (derived === 0 && readCellOrNull(id) === null && readCellOrNull(`${id}-snap`) === null) continue
      _writeCellIfChanged(`${id}-snap`, derived)
      _writeCellIfChanged(id, derived)
    }
  }

  watch(
    () => _derivedCells().map((c) => `${c.block}/${c.rowKey}=${c.derived}`).join('|'),
    () => { syncDerivedCellsIntoStore() },
    { immediate: true },
  )

  /** 恢复取数：把某派生格从覆盖态（S2/S4）退回 S1。只影响被点那一格，**当场**写对。 */
  function restoreDerivedValue(block: D7Block, rowKey: string, field: string = 'currentUnadjusted'): void {
    // 只有期末未审是派生格（期初直接取 D7-2 明细，不再走四态）
    if (isReadonly.value || field !== 'currentUnadjusted') return
    const cell = _derivedCells().find((c) => c.block === block && c.rowKey === rowKey)
    if (!cell) return
    const id = d7CellItemId(block, rowKey, field)
    _writeCellIfChanged(id, cell.derived)
    _writeCellIfChanged(`${id}-snap`, cell.derived)
  }

  // ─── updateCell ────────────────────────────────────────────────────────

  function updateCell(rowKey: string, field: string, value: number | string): void {
    if (isReadonly.value) return
    const isNature = D7_NATURE_ROWS.some(([k]) => k === rowKey) || rowKey === D7_DEDUCTION_KEY
    const remark = typeof value === 'number' ? String(value) : value
    debouncedSave(d7CellItemId(isNature ? 'nature' : 'aging', rowKey, field), { remark })
  }

  // ─── publishAdjudicated ────────────────────────────────────────────────

  function publishAdjudicated(): void {
    const audited = model.value.nature.total.current.audited
    try {
      eventBus.emit('substantive:adjudicated', {
        wpCode: 'D7', accountCode: '2205', auditedAmount: audited, adjudicatedAmount: audited, timestamp: Date.now(),
      })
    } catch { /* EventBus failure non-blocking */ }
  }

  return {
    natureRows,
    agingRows,
    trialBalanceAmount,
    trialBalanceDiff,
    crossValidationWarning,
    auditNotes,
    updateCell,
    publishAdjudicated,
    restoreDerivedValue,
    // Internal (for testing)
    _syncDerivedCellsIntoStore: syncDerivedCellsIntoStore,
    _model: model,
    /** 试算平衡表数的两个锚点（期末推送 / 期初手工） */
    _tbItems: { current: D7_TB_CURRENT, prior: D7_TB_PRIOR },
  }
}

export default useD7Adjudication
