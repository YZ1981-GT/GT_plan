/**
 * useD6Adjudication — D6 合同资产审定表D6-1（三区块）
 *
 * Spec: .kiro/specs/d6-contract-assets/ Task 6.1；d5-d6-d7-formula-hub-linkage §5
 *
 * 金额全部读审定表模型 `d6AdjudicationModel`（单一来源，后端 `formula_hub/d6_adjudication.py` 同口径移植）：
 *   一、原值：按 D6-2 合同类型分行；二、坏账准备：按 D6-3 计提方式分行。有明细行的分类 期初 未审 / 调整 / 重分类、
 *   期末 调整 / 重分类 = 明细同分类之和，期末未审派生值走逐格四态；手工加的行取审定表手工格。
 *   各区「减：列示于其他非流动资产」手工；区合计 = 小计 − 扣减；三、净值 = 原值 − 坏账（行键对齐）。
 * 🔴 原先未审取明细「审定」再叠加审定表行上的调整（调整算两遍）；打开页面时把试算表叶子科目写进原值区手工格
 *    （adjudication_prefill）；会话级 `adjustment:created` 把调整累加到原值扣减行。已审批调整现由公式管理带入
 *    D6-2 / D6-3 明细行（formula_hub/d6_linkage_parts），三者均已删。
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import { eventBus } from '@/utils/eventBus'
import { resolveTbAmountWithSeed } from './dCycleTbSeed'
import { calcChangeAmount } from './useD6FormulaEngine'
// 审定表变动率按模板 D6-1 K 列（期初为 0、期末为正 → 100%，原先记 N/A）
import { calcTemplateChangeRate } from './templateChangeRate'
import type { DerivedCellState } from './shared/dynamicAdjudicationRows'
import type { ClassModelRow, Totals } from './shared/classAdjudicationModel'
import {
  D6_BLOCK1_KEYS, D6_BLOCK2_KEYS, D6_TB_CURRENT, d6CellItemId, readD6AdjudicationModel, type D6AdjudicationModel,
} from './d6AdjudicationModel'
import type { ChecklistResponse } from './useD6FormData'
import type useD6CrossSheet from './useD6CrossSheet'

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
  isDeduction: boolean
  rowType: 'dynamic' | 'subtotal' | 'deduction' | 'block_total' | 'tb' | 'diff'
  /**
   * 该行金额来自明细（D6-2 / D6-3 有该分类的行）：期初各列与期末调整 / 重分类只读，期末未审可录入（逐格四态覆盖），
   * 行不能删（删了明细里的分类也会让它重新出现）。
   */
  detailDriven?: boolean
  /** 逐格覆盖态：仅派生格（期末未审）在 S2/S4 时有条目；block3（净值）是纯公式区，不产生 */
  cellOverrides?: Record<string, { state: DerivedCellState; stored: number; snap: number; derived: number }>
}

export interface AdjudicationBlock {
  blockKey: 'block1' | 'block2' | 'block3'
  blockTitle: string
  rows: AdjudicationRow[]
  subtotalRow: AdjudicationRow
  deductionRow: AdjudicationRow
  blockTotalRow: AdjudicationRow
}

export interface UseD6AdjudicationOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  /** 只用于净值勾稽提示 `netValueValidation` */
  crossSheet: Pick<ReturnType<typeof useD6CrossSheet>, 'netValueValidation'>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  wpId: Ref<string>
  projectId: Ref<string>
  isReadonly?: Ref<boolean>
  /**
   * 试算平衡表数种子（render `project_context.tb_amount`，净额 = 1141 − 1142 − 1231-05，与推送锚点同口径）。
   * 仅在用户未手工保存 `D6-1-tb-amount` 时回退使用（手工优先）。
   */
  tbSeedAmount?: Ref<number | null | undefined>
}

export type D6AggBlockKey = 'block1' | 'block2'

// ─── Block Configuration ─────────────────────────────────────────────────────

const BLOCK_CONFIGS = [
  {
    blockKey: 'block1', blockTitle: '一、合同资产原值', subtotalLabel: '小计',
    deductionLabel: '减：列示于其他非流动资产的合同资产', totalLabel: '合同资产原值小计',
  },
  {
    blockKey: 'block2', blockTitle: '二、合同资产坏账准备', subtotalLabel: '小计',
    deductionLabel: '减：列示于其他非流动资产的合同资产坏账准备', totalLabel: '合同资产坏账准备小计',
  },
  {
    blockKey: 'block3', blockTitle: '三、合同资产净值', subtotalLabel: '小计',
    deductionLabel: '减：列示于其他非流动资产的合同资产净值', totalLabel: '合同资产净值合计',
  },
] as const

/** 生成简易唯一ID */
function generateRowId(): string {
  return `adj-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`
}

/**
 * @formula 期初=0 且 审定=0 → 空；期初=0 且 审定>0 → 1；期初=0 且 审定<0 → 'N/A'；其他 → 变动额 ÷ 期初审定
 * @name 变动率
 * @category 计算
 * @sheet D6-1
 * @id d6-1.change-rate
 * @order 45
 * @source 模板 K 列口径；|变动率|>30% 高亮（calcTemplateChangeRate、isChangeRateExceeding）
 */
function fromTotals(
  rowKey: string, label: string, t: Totals, rowType: AdjudicationRow['rowType'],
  extra: Partial<AdjudicationRow> = {},
): AdjudicationRow {
  return {
    rowKey, label,
    priorUnadjusted: t.prior.unadjusted, priorAje: t.prior.aje, priorRje: t.prior.rje, priorAudited: t.prior.audited,
    currentUnadjusted: t.current.unadjusted, currentAje: t.current.aje, currentRje: t.current.rje,
    currentAudited: t.current.audited,
    changeAmount: calcChangeAmount(t.prior.audited, t.current.audited),
    changeRate: calcTemplateChangeRate(t.prior.audited, t.current.audited),
    reasonAnalysis: '',
    isFromCrossSheet: false, isEditable: false, isDeduction: rowType === 'deduction',
    rowType,
    ...extra,
  }
}

function safeParseArray(str: string | null | undefined): string[] {
  if (!str) return []
  try {
    const parsed = JSON.parse(str)
    return Array.isArray(parsed) ? parsed.filter((k): k is string => typeof k === 'string') : []
  } catch { return [] }
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD6Adjudication(options: UseD6AdjudicationOptions) {
  const { allResponses, crossSheet, saveImmediate, debouncedSave } = options
  const readonly = () => !!options.isReadonly?.value

  const model: ComputedRef<D6AdjudicationModel> = computed(() => {
    const map = allResponses.value
    return readD6AdjudicationModel((id) => map.get(id)?.remark)
  })

  const remarkOf = (itemId: string) => allResponses.value.get(itemId)?.remark ?? ''

  // ─── Audit Notes ───────────────────────────────────────────────────────────

  const NOTE_KEYS = {
    explanation: 'D6-1-note-explanation',
    impairmentEval: 'D6-1-note-impairmentEval',
    longTermReason: 'D6-1-note-longTermReason',
    conclusion: 'D6-1-note-conclusion',
  } as const
  type NoteKey = keyof typeof NOTE_KEYS
  const auditNotes = ref<Record<NoteKey, string>>({ explanation: '', impairmentEval: '', longTermReason: '', conclusion: '' })

  watch(
    () => (Object.keys(NOTE_KEYS) as NoteKey[]).map((k) => remarkOf(NOTE_KEYS[k])),
    (vals) => {
      const keys = Object.keys(NOTE_KEYS) as NoteKey[]
      auditNotes.value = Object.fromEntries(keys.map((k, i) => [k, vals[i] ?? ''])) as Record<NoteKey, string>
    },
    { immediate: true },
  )
  watch(auditNotes, (notes) => {
    for (const k of Object.keys(NOTE_KEYS) as NoteKey[]) {
      if (notes[k] !== remarkOf(NOTE_KEYS[k])) debouncedSave(NOTE_KEYS[k], { remark: notes[k] })
    }
  }, { deep: true })

  // ─── Trial Balance ─────────────────────────────────────────────────────────

  /** 试算平衡表数（手工优先，其次 render 下发的四表口径） */
  const trialBalanceAmount: ComputedRef<number> = computed(() =>
    resolveTbAmountWithSeed(allResponses.value.get(D6_TB_CURRENT)?.remark, options.tbSeedAmount?.value),
  )

  // ─── Blocks ────────────────────────────────────────────────────────────────

  function _rowFromModel(blockKey: D6AggBlockKey, r: ClassModelRow): AdjudicationRow {
    const detailDriven = r.derivedCurrentUnadjusted !== null
    return fromTotals(r.rowKey, r.label, r, 'dynamic', {
      reasonAnalysis: remarkOf(d6CellItemId(blockKey, r.rowKey, 'reasonAnalysis')),
      isFromCrossSheet: detailDriven,
      isEditable: true,
      detailDriven,
      ...(r.override ? { cellOverrides: { currentUnadjusted: r.override } } : {}),
    })
  }

  function _block(blockKey: D6AggBlockKey, b: D6AdjudicationModel['gross']): AdjudicationBlock {
    const config = BLOCK_CONFIGS[blockKey === 'block1' ? 0 : 1]
    return {
      blockKey, blockTitle: config.blockTitle,
      rows: b.rows.map((r) => _rowFromModel(blockKey, r)),
      subtotalRow: fromTotals('subtotal', config.subtotalLabel, b.subtotal, 'subtotal'),
      deductionRow: fromTotals('deduction', config.deductionLabel, b.deduction, 'deduction', {
        reasonAnalysis: remarkOf(d6CellItemId(blockKey, 'deduction', 'reasonAnalysis')),
        isEditable: true,
      }),
      blockTotalRow: fromTotals('blockTotal', config.totalLabel, b.total, 'block_total'),
    }
  }

  const blocks: ComputedRef<AdjudicationBlock[]> = computed(() => {
    const m = model.value
    const config = BLOCK_CONFIGS[2]
    const block3: AdjudicationBlock = {
      blockKey: 'block3', blockTitle: config.blockTitle,
      rows: m.net.rows.map((r) => fromTotals(r.rowKey, r.label, r, 'dynamic', { isFromCrossSheet: true })),
      subtotalRow: fromTotals('subtotal', config.subtotalLabel, m.net.subtotal, 'subtotal', { isFromCrossSheet: true }),
      deductionRow: fromTotals('deduction', config.deductionLabel, m.net.deduction, 'deduction', { isFromCrossSheet: true }),
      blockTotalRow: fromTotals('blockTotal', config.totalLabel, m.net.total, 'block_total', { isFromCrossSheet: true }),
    }
    return [_block('block1', m.gross), _block('block2', m.provision), block3]
  })

  /**
   * 差异 = 净值合计期末审定 − 试算平衡表数
   *
   * @formula 净值合计期末审定 − 试算平衡表数
   * @name 试算平衡表数核对
   * @category logic_check
   * @sheet D6-1
   * @id d6-1.trial-balance-diff
   * @order 100
   * @source 审定表净值合计与试算表核对（trialBalanceDiff）
   */
  const trialBalanceDiff: ComputedRef<number> = computed(() =>
    model.value.net.total.current.audited - trialBalanceAmount.value)

  const netValueValidation: ComputedRef<{ isValid: boolean; diff: number }> = computed(
    () => crossSheet.netValueValidation.value)

  // ─── 派生格逐格落库 + snap 维护（四态状态机）─────────────────────────────
  // 只写**未被覆盖**的格（S1/S3）；S2/S4 跳过 ⇒ 冻结 snap 在覆盖发生时的派生值，S4 才可达。
  // 只有期末未审是派生格（期初直接取明细，同 D3 / D5 / D7）。

  function _derivedCells(): Array<{ blockKey: D6AggBlockKey; rowKey: string; derived: number; state: DerivedCellState | null }> {
    const m = model.value
    const out: Array<{ blockKey: D6AggBlockKey; rowKey: string; derived: number; state: DerivedCellState | null }> = []
    for (const [blockKey, rows] of [['block1', m.gross.rows], ['block2', m.provision.rows]] as const) {
      for (const r of rows) {
        if (r.derivedCurrentUnadjusted === null) continue
        out.push({ blockKey, rowKey: r.rowKey, derived: r.derivedCurrentUnadjusted, state: r.override?.state ?? null })
      }
    }
    return out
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
    if (readonly()) return
    for (const { blockKey, rowKey, derived, state } of _derivedCells()) {
      if (state === 'S2' || state === 'S4') continue // 冻结 snap，不跟随上游
      const id = d6CellItemId(blockKey, rowKey, 'currentUnadjusted')
      if (derived === 0 && readCellOrNull(id) === null && readCellOrNull(`${id}-snap`) === null) continue
      _writeCellIfChanged(`${id}-snap`, derived)
      _writeCellIfChanged(id, derived)
    }
  }

  watch(
    () => _derivedCells().map((c) => `${c.blockKey}/${c.rowKey}=${c.derived}`).join('|'),
    () => { syncDerivedCellsIntoStore() },
    { immediate: true },
  )

  /** 恢复取数：把某派生格从覆盖态（S2/S4）退回 S1。只影响被点那一格，**当场**写对。 */
  function restoreDerivedValue(blockKey: string, rowKey: string, field: string = 'currentUnadjusted'): void {
    if (readonly() || field !== 'currentUnadjusted') return
    const cell = _derivedCells().find((c) => c.blockKey === blockKey && c.rowKey === rowKey)
    if (!cell) return
    const id = d6CellItemId(cell.blockKey, rowKey, field)
    _writeCellIfChanged(id, cell.derived)
    _writeCellIfChanged(`${id}-snap`, cell.derived)
  }

  // ─── updateCell ────────────────────────────────────────────────────────────

  function updateCell(blockKey: string, rowKey: string, field: string, value: number | string): void {
    if (readonly() || blockKey === 'block3') return
    debouncedSave(d6CellItemId(blockKey as D6AggBlockKey, rowKey, field), {
      remark: typeof value === 'number' ? String(value) : value,
    })
  }

  // ─── 手工行（不来自明细）增删 ──────────────────────────────────────────────

  const keysItem = (blockKey: string) => (blockKey === 'block1' ? D6_BLOCK1_KEYS : D6_BLOCK2_KEYS)

  /** 当前该区的行键（已存键在前，明细新出现的分类在后）—— 与模型同序，持久化后顺序不变 */
  function _currentKeys(blockKey: D6AggBlockKey): string[] {
    const rows = blockKey === 'block1' ? model.value.gross.rows : model.value.provision.rows
    return rows.map((r) => r.rowKey)
  }

  function addDynamicRow(blockKey: string): void {
    if (readonly() || blockKey === 'block3') return
    const keys = [..._currentKeys(blockKey as D6AggBlockKey), generateRowId()]
    void saveImmediate(keysItem(blockKey), { remark: JSON.stringify(keys) })
  }

  function removeDynamicRow(blockKey: string, rowKey: string): void {
    if (readonly() || blockKey === 'block3') return
    const stored = safeParseArray(remarkOf(keysItem(blockKey)))
    const keys = (stored.length ? stored : _currentKeys(blockKey as D6AggBlockKey)).filter((k) => k !== rowKey)
    void saveImmediate(keysItem(blockKey), { remark: JSON.stringify(keys) })
    // 🔴 派生快照键与手工格一起清：只删 stored 不删 snap 会留下孤儿快照 —— 同名分类日后重现时
    //    `stored=null, snap=旧值, derived=新值` ⇒ 判 S4 ⇒ 被错标「已人工覆盖」。
    const fields = ['priorUnadjusted', 'priorAje', 'priorRje', 'currentUnadjusted', 'currentAje', 'currentRje',
      'reasonAnalysis', 'currentUnadjusted-snap']
    for (const field of fields) {
      const id = d6CellItemId(blockKey as D6AggBlockKey, rowKey, field)
      if (allResponses.value.get(id)?.remark) debouncedSave(id, { remark: '' })
    }
  }

  // ─── publishAdjudicated ────────────────────────────────────────────────────

  function publishAdjudicated(): void {
    const auditedAmount = model.value.net.total.current.audited
    try {
      // 合同资产科目 1141（report_config 报表行 BS-011 四准则一致）
      eventBus.emit('substantive:adjudicated' as any, { wpCode: 'D6', accountCode: '1141', auditedAmount })
    } catch { /* EventBus publish failure should not block */ }
  }

  return {
    blocks,
    trialBalanceAmount,
    trialBalanceDiff,
    netValueValidation,
    auditNotes,
    updateCell,
    addDynamicRow,
    removeDynamicRow,
    publishAdjudicated,
    // 逐格覆盖：恢复取数（把派生格从 S2/S4 退回 S1）
    restoreDerivedValue,
    // Internal (for testing)
    _syncDerivedCellsIntoStore: syncDerivedCellsIntoStore,
    _model: model,
  }
}

export default useD6Adjudication
