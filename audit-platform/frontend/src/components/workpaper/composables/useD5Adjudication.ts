/**
 * useD5Adjudication — D5-1 审定表核心逻辑 composable
 *
 * Spec: .kiro/specs/d5-receivables-financing/ Task 6.1；d5-d6-d7-formula-hub-linkage §4
 *
 * 金额全部读审定表模型 `d5AdjudicationModel`（单一来源，后端 `formula_hub/d5_adjudication.py` 同口径移植）：
 * - 应收票据 / 应收账款：D5-2 有行时按类别 SUMIF（期初 C / D / E，期末 L / M / N，模板 审定表D5），没有行时手工
 * - 减：其他综合收益-公允价值变动：期末派生 = 小计期末审定 − D5-4 公允价值合计，其余手工
 * - 公允价值合计 = 小计 − OCI；试算平衡表数（手工优先，其次 render 四表口径）；差异
 * 🔴 原先期末未审取 D5-2「期末审定」再加 D5-3 调整合计（同一笔调整同时加到两行）+ 会话级 `adjustment:created` 累加
 *    （`eventBus.off('adjustment:created')` 不带回调 ⇒ 卸载时把别的订阅者一起摘掉）⇒ 调整算两遍以上。已审批调整
 *    现由公式管理带入 D5-2 明细行（formula_hub/d5_linkage_parts）。
 * 🔴 原 publishAdjudicated 把本表审定合计写进 `D5-1-tb-amount`（试算平衡表数）⇒ 差异恒为 0，已删这次写入。
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { calcChangeAmount } from './useD5FormulaEngine'
// 审定表变动率按模板 D5 K 列（期初为 0、期末为正 → 100%，原先记 N/A）
import { calcTemplateChangeRate } from './templateChangeRate'
import { eventBus } from '@/utils/eventBus'
import { resolveTbAmountWithSeed } from './dCycleTbSeed'
import type { DerivedCellState } from './shared/dynamicAdjudicationRows'
import type { ClassModelRow, Totals } from './shared/classAdjudicationModel'
import { D5_TB_CURRENT, d5CellItemId, readD5AdjudicationModel, type D5AdjudicationModel } from './d5AdjudicationModel'
import type { ChecklistResponse } from './useD5FormData'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface AdjudicationRow {
  rowKey: string
  label: string
  priorUnadjusted: number
  priorAje: number
  priorRje: number
  priorAudited: number      // = 未审 + AJE + RJE
  currentUnadjusted: number
  currentAje: number
  currentRje: number
  currentAudited: number    // = 未审 + AJE + RJE
  changeAmount: number      // = 期末审定 - 期初审定
  changeRate: number | '' | 'N/A'
  isFromCrossSheet: boolean
  isEditable: boolean
  /** 逐格覆盖态：仅派生格（期末未审）在 S2/S4 时有值 */
  cellOverrides?: Record<string, { state: DerivedCellState; stored: number; snap: number; derived: number }>
}

export interface UseD5AdjudicationOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  /** 兼容旧调用（金额改读审定表模型，不再用跨表聚合） */
  crossSheet?: unknown
  isReadonly: Ref<boolean>
  /** 试算平衡表数种子（render `project_context.tb_amount`）；**只读回退**，手工录入优先 */
  tbSeedAmount?: Ref<number>
}

// ─── Constants ───────────────────────────────────────────────────────────────

/** 固定行配置：审定表D5-1特殊OCI扣减结构 */
export const ADJUDICATION_ROWS = [
  { rowKey: 'notes-receivable', label: '应收票据', isComputed: false, isFromFV: false, isFromTB: false },
  { rowKey: 'accounts-receivable', label: '应收账款', isComputed: false, isFromFV: false, isFromTB: false },
  { rowKey: 'subtotal', label: '小计', isComputed: true, isFromFV: false, isFromTB: false },
  { rowKey: 'oci-change', label: '减：其他综合收益-公允价值变动', isComputed: false, isFromFV: true, isFromTB: false },
  { rowKey: 'fv-total', label: '应收款项融资公允价值合计', isComputed: true, isFromFV: false, isFromTB: false },
  { rowKey: 'trial-balance', label: '试算平衡表数', isComputed: false, isFromFV: false, isFromTB: true },
  { rowKey: 'difference', label: '差异数', isComputed: true, isFromFV: false, isFromTB: false },
] as const

/**
 * @formula (期末审定 − 期初审定) ÷ 期初审定
 * @name 变动率
 * @category 计算
 * @sheet D5-1
 * @id d5-1.change-rate
 * @order 60
 * @source 期初=0 按模板 K 列口径特殊处理；|变动率|>30% 高亮（calcTemplateChangeRate、isChangeRateExceeding）
 */
function fromTotals(rowKey: string, label: string, t: Totals, extra: Partial<AdjudicationRow> = {}): AdjudicationRow {
  return {
    rowKey, label,
    priorUnadjusted: t.prior.unadjusted, priorAje: t.prior.aje, priorRje: t.prior.rje, priorAudited: t.prior.audited,
    currentUnadjusted: t.current.unadjusted, currentAje: t.current.aje, currentRje: t.current.rje,
    currentAudited: t.current.audited,
    changeAmount: calcChangeAmount(t.prior.audited, t.current.audited),
    changeRate: calcTemplateChangeRate(t.prior.audited, t.current.audited),
    isFromCrossSheet: false, isEditable: false,
    ...extra,
  }
}

function fromModelRow(r: ClassModelRow): AdjudicationRow {
  return fromTotals(r.rowKey, r.label, r, {
    isFromCrossSheet: r.derivedCurrentUnadjusted !== null,
    // 期初未审：类别行有 D5-2 明细时取明细（录入无效，故只读）；OCI 行期初恒为手工
    isEditable: r.derivedCurrentUnadjusted === null || r.rowKey === 'oci-change',
    ...(r.override ? { cellOverrides: { currentUnadjusted: r.override } } : {}),
  })
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD5Adjudication(options: UseD5AdjudicationOptions) {
  const { allResponses, debouncedSave, isReadonly } = options

  const model: ComputedRef<D5AdjudicationModel> = computed(() => {
    const map = allResponses.value
    return readD5AdjudicationModel((id) => map.get(id)?.remark)
  })

  /** 试算平衡表数（手工优先，其次 render 下发的四表口径） */
  const trialBalanceAmount: ComputedRef<number> = computed(() =>
    resolveTbAmountWithSeed(allResponses.value.get(D5_TB_CURRENT)?.remark, options.tbSeedAmount?.value),
  )

  const rows: ComputedRef<AdjudicationRow[]> = computed(() => {
    const m = model.value
    const fv = fromTotals('fv-total', '应收款项融资公允价值合计', m.fairValueTotal)
    const tbPrior = m.trialBalance.prior ?? 0
    const tbCurrent = trialBalanceAmount.value
    const tb = fromTotals('trial-balance', '试算平衡表数', {
      prior: { unadjusted: tbPrior, aje: 0, rje: 0, audited: tbPrior },
      current: { unadjusted: tbCurrent, aje: 0, rje: 0, audited: tbCurrent },
    })
    const diffPrior = fv.priorAudited - tbPrior
    const diffCurrent = fv.currentAudited - tbCurrent
    const diff = fromTotals('difference', '差异数', {
      prior: { unadjusted: 0, aje: 0, rje: 0, audited: diffPrior },
      current: { unadjusted: 0, aje: 0, rje: 0, audited: diffCurrent },
    })
    return [...m.rows.map(fromModelRow), fromTotals('subtotal', '小计', m.subtotal), fromModelRow(m.oci), fv, tb, diff]
  })

  /**
   * trialBalanceDiff = 公允价值合计审定数 - 试算平衡表数
   *
   * @formula 公允价值合计审定数 − 试算平衡表数(1124)
   * @name 试算平衡表数核对
   * @category logic_check
   * @sheet D5-1
   * @id d5-1.trial-balance-diff
   * @order 70
   * @source 审定合计与试算表应收款项融资(1124)核对（trialBalanceDiff）
   */
  const trialBalanceDiff: ComputedRef<number> = computed(() =>
    model.value.fairValueTotal.current.audited - trialBalanceAmount.value)

  // ─── Audit Notes ─────────────────────────────────────────────────────

  const auditNotes = ref<{ explanation: string; conclusion: string }>({ explanation: '', conclusion: '' })

  watch(
    () => [allResponses.value.get('D5-1-note-explanation')?.remark, allResponses.value.get('D5-1-note-conclusion')?.remark],
    ([explanation, conclusion]) => {
      auditNotes.value = { explanation: explanation || '', conclusion: conclusion || '' }
    },
    { immediate: true },
  )
  watch(() => auditNotes.value.explanation, (val) => debouncedSave('D5-1-note-explanation', { remark: val }))
  watch(() => auditNotes.value.conclusion, (val) => debouncedSave('D5-1-note-conclusion', { remark: val }))

  // ─── 派生格逐格落库 + snap 维护（四态状态机）─────────────────────────────
  // 只写**未被覆盖**的格（S1/S3）；S2/S4 跳过 ⇒ 冻结 snap 在覆盖发生时的派生值，S4 才可达。

  function _derivedCells(): Array<{ rowKey: string; derived: number; state: DerivedCellState | null }> {
    const m = model.value
    return [...m.rows, m.oci].filter((r) => r.derivedCurrentUnadjusted !== null)
      .map((r) => ({ rowKey: r.rowKey, derived: r.derivedCurrentUnadjusted as number, state: r.override?.state ?? null }))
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
    for (const { rowKey, derived, state } of _derivedCells()) {
      if (state === 'S2' || state === 'S4') continue // 冻结 snap，不跟随上游
      const id = d5CellItemId(rowKey, 'currentUnadjusted')
      if (derived === 0 && readCellOrNull(id) === null && readCellOrNull(`${id}-snap`) === null) continue
      _writeCellIfChanged(`${id}-snap`, derived)
      _writeCellIfChanged(id, derived)
    }
  }

  watch(
    () => _derivedCells().map((c) => `${c.rowKey}=${c.derived}`).join('|'),
    () => { syncDerivedCellsIntoStore() },
    { immediate: true },
  )

  /** 恢复取数：把某派生格从覆盖态（S2/S4）退回 S1。只影响被点那一格，**当场**写对。 */
  function restoreDerivedValue(rowKey: string, field: string = 'currentUnadjusted'): void {
    if (isReadonly.value || field !== 'currentUnadjusted') return
    const cell = _derivedCells().find((c) => c.rowKey === rowKey)
    if (!cell) return
    const id = d5CellItemId(rowKey, field)
    _writeCellIfChanged(id, cell.derived)
    _writeCellIfChanged(`${id}-snap`, cell.derived)
  }

  // ─── updateCell ──────────────────────────────────────────────────────

  function updateCell(rowKey: string, field: string, value: number | string): void {
    if (isReadonly.value) return
    debouncedSave(d5CellItemId(rowKey, field), { remark: typeof value === 'number' ? String(value) : value })
  }

  // ─── publishAdjudicated ──────────────────────────────────────────────

  function publishAdjudicated(): void {
    const auditedAmount = model.value.fairValueTotal.current.audited
    eventBus.emit('substantive:adjudicated', {
      wpCode: 'D5', accountCode: '1124', auditedAmount, adjudicatedAmount: auditedAmount, timestamp: Date.now(),
    })
  }

  return {
    rows,
    trialBalanceAmount,
    trialBalanceDiff,
    auditNotes,
    updateCell,
    publishAdjudicated,
    restoreDerivedValue,
    // Internal (for testing)
    _syncDerivedCellsIntoStore: syncDerivedCellsIntoStore,
    _model: model,
  }
}

export default useD5Adjudication
