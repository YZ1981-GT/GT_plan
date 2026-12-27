/**
 * useD3Adjudication — D3-1 审定表核心逻辑 composable
 *
 * Spec: .kiro/specs/d3-prepaid-accounts/
 * Task: 6.1
 *
 * 职责：
 * - 双区块固定行（按性质分类 NATURE_ROWS + 按账龄分类 AGING_ROWS）
 * - sections computed（从allResponses加载 + crossSheet聚合填入）
 * - trialBalanceAmount（从TB auto_data取数）+ trialBalanceDiff computed
 * - crossValidationDiff + crossValidationWarning computed
 * - auditNotes 双向绑定（agingReason/changeAnalysis/conclusion）
 * - updateCell（编辑 → 公式重算 → debouncedSave）
 * - publishAdjudicated（EventBus发布，payload含2203/auditedAmount）
 * - 金额口径：d3AdjudicationModel（单一来源；调整由公式管理带入 D3-2）
 *
 * Requirements: 1.1-1.8, 2.1-2.8, 3.1-3.7, 18.1
 */
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import {
  calcAuditedAmount,
  calcChangeAmount,
  calcAdjudicationChangeRate,
  calcSubtotal,
  parseNum,
} from './useD3FormulaEngine'
import { resolveTbAmountWithSeed } from './dCycleTbSeed'
import { D3_NATURE_CATEGORIES } from './d3NatureCategories'
import { natureAgingDiffWarning } from './natureAgingDiff'
import type { ChecklistResponse } from './useD3FormData'
import type { useD3CrossSheet } from './useD3CrossSheet'
import { type DerivedCellState } from './shared/dynamicAdjudicationRows'
import {
  D3_TB_ANCHOR_PRIOR,
  d3CellItemId,
  readD3AdjudicationModel,
  type D3AdjudicationModel,
  type D3ModelRow,
} from './d3AdjudicationModel'
import { roundCents } from '@/utils/decimal'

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
  reasonAnalysis: string
  isFromCrossSheet: boolean
  isEditable: boolean
  /**
   * 逐格覆盖态（spec d3-sync-coverage-via-row-table-engine Task 14）：仅派生格
   * `currentUnadjusted`（来源 D3-2 跨 sheet 聚合）在 S2/S4 时有值；S1/S3 不产生条目。
   */
  cellOverrides?: Record<
    string,
    { state: DerivedCellState; stored: number; snap: number; derived: number }
  >
}

export interface AdjudicationSection {
  sectionKey: 'by-nature' | 'by-aging'
  sectionLabel: string
  rows: AdjudicationRow[]
  subtotalRow: AdjudicationRow
}

export interface AdjustmentPayload {
  wpCode: string
  entryType: 'AJE' | 'RJE'
  amount: number
  accountCode?: string
}

export interface UseD3AdjudicationOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  crossSheet: ReturnType<typeof useD3CrossSheet>
  isReadonly: Ref<boolean>
  /**
   * 试算平衡表预收款项（2203）数 —— render `project_context.tb_amount`
   * （`seed_tb_amount_scalars` 按 BS-046 报表行解析后的叶子口径）。
   *
   * 只在审计师未手工录入时回退使用（手工优先）。改造前该字段零消费方 =
   * dead output ⇒ TB 核对行恒 0、差异显示为整额假差异。
   *
   * spec: d-cycle-four-table-extraction-and-disclosure-completion Task 16
   */
  tbSeedAmount?: Ref<number>
}

// ─── Constants ───────────────────────────────────────────────────────────────

/**
 * 区块一：按性质分类固定行。
 *
 * 🔴 派生自 `d3NatureCategories.D3_NATURE_CATEGORIES`（枚举单一真源，同时驱动 D3-2 C 列下拉）。
 * 禁在此处重写字面量 —— 标签必须与 D3-2 C 列取值逐字相同，否则源模板
 * `B8=SUMIF(D3-2!$C$12:$C$22, A8, ...)` 对应的聚合恒为 0。
 * spec: d-cycle-four-table-extraction-and-disclosure-completion Task 26
 */
export const NATURE_ROWS: readonly { readonly rowKey: string; readonly label: string }[] =
  D3_NATURE_CATEGORIES.map(({ rowKey, label }) => Object.freeze({ rowKey, label }))

/** 区块二：按账龄分类固定行 */
export const AGING_ROWS = [
  { rowKey: 'within-1-year', label: '1年以内' },
  { rowKey: '1-to-2-years', label: '1至2年' },
  { rowKey: '2-to-3-years', label: '2至3年' },
  { rowKey: 'over-3-years', label: '3年以上' },
] as const

// ─── Helpers ─────────────────────────────────────────────────────────────────

const makeItemId = (section: string, rowKey: string, field: string): string =>
  d3CellItemId(section as 'nature' | 'aging', rowKey, field)

/** 派生快照键（四态状态机的 `snap`）—— 与 D1/D4/D5/D6/D7 同款 `{itemId}-snap`。 */
function snapItemId(section: string, rowKey: string, field: string): string {
  return `${makeItemId(section, rowKey, field)}-snap`
}

function getResponseStr(allResponses: Map<string, ChecklistResponse>, itemId: string): string {
  return allResponses.get(itemId)?.remark || ''
}

/** 模型行 → 页面行（变动额 / 变动率、跨表标记、覆盖态） */
function toPageRow(r: D3ModelRow, allResponses: Map<string, ChecklistResponse>): AdjudicationRow {
  return {
    rowKey: r.rowKey,
    label: r.label,
    priorUnadjusted: r.prior.unadjusted,
    priorAje: r.prior.aje,
    priorRje: r.prior.rje,
    priorAudited: r.prior.audited,
    currentUnadjusted: r.current.unadjusted,
    currentAje: r.current.aje,
    currentRje: r.current.rje,
    currentAudited: r.current.audited,
    changeAmount: calcChangeAmount(r.current.audited, r.prior.audited),
    changeRate: calcAdjudicationChangeRate(r.prior.audited, r.current.audited),
    reasonAnalysis: getResponseStr(allResponses, makeItemId(r.section, r.rowKey, 'reasonAnalysis')),
    isFromCrossSheet: r.derivedCurrentUnadjusted !== 0 || r.prior.audited !== 0,
    isEditable: true,
    ...(r.override ? { cellOverrides: { currentUnadjusted: r.override } } : {}),
  }
}

function buildSubtotalRow(rows: AdjudicationRow[], label: string): AdjudicationRow {
  const priorUnadjusted = calcSubtotal(rows.map(r => r.priorUnadjusted))
  const priorAje = calcSubtotal(rows.map(r => r.priorAje))
  const priorRje = calcSubtotal(rows.map(r => r.priorRje))
  const currentUnadjusted = calcSubtotal(rows.map(r => r.currentUnadjusted))
  const currentAje = calcSubtotal(rows.map(r => r.currentAje))
  const currentRje = calcSubtotal(rows.map(r => r.currentRje))
  const priorAudited = calcAuditedAmount(priorUnadjusted, priorAje, priorRje)
  const currentAudited = calcAuditedAmount(currentUnadjusted, currentAje, currentRje)
  return {
    rowKey: 'subtotal',
    label,
    priorUnadjusted,
    priorAje,
    priorRje,
    priorAudited,
    currentUnadjusted,
    currentAje,
    currentRje,
    currentAudited,
    changeAmount: calcChangeAmount(currentAudited, priorAudited),
    changeRate: calcAdjudicationChangeRate(priorAudited, currentAudited),
    reasonAnalysis: '',
    isFromCrossSheet: false,
    isEditable: false,
  }
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD3Adjudication(options: UseD3AdjudicationOptions) {
  const { allResponses, wpId, projectId, saveImmediate, debouncedSave, crossSheet, isReadonly } = options

  let _debounceTimer: ReturnType<typeof setTimeout> | null = null

  // ─── 审定表模型（单一来源 d3AdjudicationModel，后端同口径移植） ─────────

  const model: ComputedRef<D3AdjudicationModel> = computed(() => {
    const responses = allResponses.value
    return readD3AdjudicationModel((id) => responses.get(id)?.remark, crossSheet.agingSegments.value)
  })

  // ─── Sections computed ───────────────────────────────────────────────

  const sections: ComputedRef<AdjudicationSection[]> = computed(() => {
    const responses = allResponses.value
    const m = model.value
    const natureRows = m.nature.rows.map((r) => toPageRow(r, responses))
    const agingRows = m.aging.rows.map((r) => toPageRow(r, responses))
    return [
      {
        sectionKey: 'by-nature' as const,
        sectionLabel: '一、按性质分类',
        rows: natureRows,
        subtotalRow: buildSubtotalRow(natureRows, '合计'),
      },
      {
        sectionKey: 'by-aging' as const,
        sectionLabel: '二、按账龄分类',
        rows: agingRows,
        subtotalRow: buildSubtotalRow(agingRows, '合计'),
      },
    ]
  })

  // ─── 派生格逐格落库 + snap 维护（四态状态机，Task 14）─────────────────────
  //
  // 🔴 S4 可达性取决于 snap 怎么维护（d4CellOverrideRender 教训）：watch 派生源变化 →
  //    幂等把派生值写进 stored + snap，仅对未覆盖格（S1/S3）；覆盖格（S2/S4）不写，
  //    冻结 snap 在覆盖发生时的派生值。

  /** 全部派生格（期末未审）：取模型的派生值。 */
  function _derivedCells(): Array<{ section: string; rowKey: string; derived: number; state: DerivedCellState | null }> {
    const m = model.value
    return [...m.nature.rows, ...m.aging.rows].map((r) => ({
      section: r.section, rowKey: r.rowKey, derived: r.derivedCurrentUnadjusted, state: r.override?.state ?? null,
    }))
  }

  /** 幂等写一格（值未变则不写，避免无谓 save）。 */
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
    const field = 'currentUnadjusted'
    for (const { section, rowKey, derived, state } of _derivedCells()) {
      if (state === 'S2' || state === 'S4') continue // 冻结 snap，不跟随上游
      // 从未写过且派生为 0：不落 0（打开底稿不该批量写零；snap===null 降级仍能识别后续手工值）
      if (derived === 0 && readCellOrNull(makeItemId(section, rowKey, field)) === null
        && readCellOrNull(snapItemId(section, rowKey, field)) === null) continue
      _writeCellIfChanged(snapItemId(section, rowKey, field), derived)
      _writeCellIfChanged(makeItemId(section, rowKey, field), derived)
    }
  }

  watch(
    () => _derivedCells().map((c) => `${c.section}:${c.rowKey}=${c.derived}`).join('|'),
    () => { syncDerivedCellsIntoStore() },
    { immediate: true },
  )

  /**
   * 恢复取数：把某派生格从覆盖态（S2/S4）退回 S1。只影响被点那一格：stored ← derived、
   * snap ← derived（当前派生值），**当场**写对，不靠下一 tick 自愈。
   */
  function restoreDerivedValue(section: 'nature' | 'aging', rowKey: string, field: string = 'currentUnadjusted'): void {
    if (isReadonly.value) return
    const cell = _derivedCells().find((c) => c.section === section && c.rowKey === rowKey)
    if (!cell) return
    _writeCellIfChanged(makeItemId(section, rowKey, field), cell.derived)
    _writeCellIfChanged(snapItemId(section, rowKey, field), cell.derived)
  }

  // ─── Trial Balance Amount ────────────────────────────────────────────

  /**
   * 试算平衡表数（手工优先，其次 render 下发的四表口径）。
   *
   * 🔴 改造前是 `ref` + watch 只读 checklist，render 的
   * `project_context.tb_amount` 零消费方 = dead output。
   * 现按平台既有范式（D1 / D7 的 `tbSeedAmount`）加只读回退。
   */
  const trialBalanceAmount: ComputedRef<number> = computed(() =>
    resolveTbAmountWithSeed(
      allResponses.value.get('D3-adj-trial-balance-amount')?.remark,
      options.tbSeedAmount?.value,
    ),
  )

  /**
   * 期初试算平衡表数（2203 年初余额，公式推送写入锚点 `D3-adj-trial-balance-amount-prior`）。
   * 源模板 `审定表D3-1` 差异数 `E23 = E21 − E22` 期初也核对；没写入时为 null（不显示假差异）。
   */
  const trialBalanceAmountPrior: ComputedRef<number | null> = computed(() => {
    const raw = allResponses.value.get(D3_TB_ANCHOR_PRIOR)?.remark
    return raw === null || raw === undefined || String(raw).trim() === '' ? null : parseNum(raw)
  })

  /** 期初差异 = 账龄合计 priorAudited − 期初试算平衡表数；未取数为 null */
  /**
   * @formula 账龄合计期初审定 − 期初试算平衡表数(2203)
   * @name 试算平衡表差异（期初）
   * @category 计算
   * @sheet D3-1
   * @id d3-1.tb-diff-prior
   * @order 100
   * @source 期初差异；试算表锚点未写入时为空值，不显示假差异（trialBalanceDiffPrior）
   */
  const trialBalanceDiffPrior: ComputedRef<number | null> = computed(() => {
    const tb = trialBalanceAmountPrior.value
    const agingSubtotal = sections.value[1]?.subtotalRow
    if (tb === null || !agingSubtotal) return null
    return roundCents(agingSubtotal.priorAudited - tb)
  })

  /** trialBalanceDiff = 账龄合计 currentAudited - trialBalanceAmount */
  /**
   * @formula 账龄合计期末审定 − 试算平衡表数(2203)
   * @name 试算平衡表差异（期末）
   * @category 计算
   * @sheet D3-1
   * @id d3-1.tb-diff
   * @order 90
   * @source 页面「试算平衡表差异」行；后端推送核对按「按性质合计」口径，与本行口径不同（trialBalanceDiff）
   */
  const trialBalanceDiff: ComputedRef<number> = computed(() => {
    const agingSubtotal = sections.value[1]?.subtotalRow
    if (!agingSubtotal) return 0
    return agingSubtotal.currentAudited - trialBalanceAmount.value
  })

  // ─── Cross Validation ────────────────────────────────────────────────

  /** crossValidationDiff = 性质合计 currentAudited - 账龄合计 currentAudited */
  const crossValidationDiff: ComputedRef<number> = computed(() => {
    const natureSubtotal = sections.value[0]?.subtotalRow
    const agingSubtotal = sections.value[1]?.subtotalRow
    if (!natureSubtotal || !agingSubtotal) return 0
    return natureSubtotal.currentAudited - agingSubtotal.currentAudited
  })

  /** crossValidationWarning: 差额达到 1 分才提示（浮点累加尾差 -7.45e-9 不算不一致） */
  /**
   * @formula |按性质合计 − 按账龄合计| ≥ 0.01 → 提示核对
   * @name 性质≠账龄差额勾稽
   * @category logic_check
   * @sheet D3-1
   * @id d3-1.nature-aging-diff
   * @order 80
   * @source 两区块差额提示：差额四舍五入到分不为 0 即提示（natureAgingDiffWarning）
   * @symbol natureAgingDiffWarning
   * @owner natureAgingDiff
   */
  const crossValidationWarning: ComputedRef<string | null> = computed(
    () => natureAgingDiffWarning(crossValidationDiff.value))

  // ─── 合同负债(2205)分类适当性勾稽（CAS14） ──────────────────────────────

  /**
   * contractLiabilityWarning: CAS14 下 2203 预收账款仅应保留非收入范围预收
   * （预收销售固定资产款/土地使用权款/合同不成立时已收取的对价）。
   * 「其他」类金额 > 0 时提示评估是否属于合同负债范围，应重分类至 2205。
   * 基于按性质分类聚合的「其他」类当期审定额判断，不臆造披露内容。
   */
  /**
   * @formula 其他类款项性质金额>0 → 提示区分合同负债
   * @name CAS14 合同负债提示
   * @category logic_check
   * @sheet D3-1
   * @id d3-1.contract-liability-hint
   * @order 70
   * @source 款项性质分类勾稽提示（contractLiabilityWarning）
   */
  const contractLiabilityWarning: ComputedRef<string | null> = computed(() => {
    const other = crossSheet.natureAggregation.value['其他']
    const amt = other?.current ?? 0
    if (amt <= 0) return null
    const fmt = amt.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
    return `「其他」类预收账款期末审定 ${fmt} 元：CAS14 下 2203 仅应保留非收入范围预收（固定资产/土地使用权/合同不成立对价），请评估「其他」是否属于收入范围的合同负债，如是应重分类至「合同负债(2205)」并在附注区分列示。`
  })

  // ─── Audit Notes ─────────────────────────────────────────────────────

  const auditNotes = ref<{ agingReason: string; changeAnalysis: string; conclusion: string }>({
    agingReason: '',
    changeAnalysis: '',
    conclusion: '',
  })

  // Load from allResponses
  watch(
    () => [
      allResponses.value.get('D3-adj-note-aging-reason')?.remark,
      allResponses.value.get('D3-adj-note-change-analysis')?.remark,
      allResponses.value.get('D3-adj-note-conclusion')?.remark,
    ],
    ([aging, change, concl]) => {
      auditNotes.value = {
        agingReason: aging || '',
        changeAnalysis: change || '',
        conclusion: concl || '',
      }
    },
    { immediate: true },
  )

  // Watch for changes and debounce save
  watch(
    () => auditNotes.value.agingReason,
    (val) => {
      debouncedSave('D3-adj-note-aging-reason', { remark: val })
    },
  )

  watch(
    () => auditNotes.value.changeAnalysis,
    (val) => {
      debouncedSave('D3-adj-note-change-analysis', { remark: val })
    },
  )

  watch(
    () => auditNotes.value.conclusion,
    (val) => {
      debouncedSave('D3-adj-note-conclusion', { remark: val })
    },
  )

  // ─── updateCell ──────────────────────────────────────────────────────

  function updateCell(rowKey: string, field: string, value: number | string): void {
    if (isReadonly.value) return

    // Determine section from rowKey
    const isNature = NATURE_ROWS.some(r => r.rowKey === rowKey)
    const section = isNature ? 'nature' : 'aging'
    const itemId = makeItemId(section, rowKey, field)

    // Update allResponses and trigger save
    const strValue = typeof value === 'number' ? String(value) : value
    debouncedSave(itemId, { remark: strValue })
  }

  // ─── publishAdjudicated ──────────────────────────────────────────────

  function publishAdjudicated(): void {
    const agingSubtotal = sections.value[1]?.subtotalRow
    const auditedAmount = agingSubtotal?.currentAudited ?? 0

    const payload = {
      wpCode: 'D3',
      accountCode: '2203',
      auditedAmount,
    }

    try {
      window.dispatchEvent(new CustomEvent('substantive:adjudicated', { detail: payload }))
    } catch { /* silent */ }
  }

  // 🔴 原先在这里监听 `adjustment:created` 把每条调整金额会话级累加到**每个**账龄行（借方当增加、刷新就丢）。
  //    已审批调整现在由公式管理带入 D3-2 客户行（formula_hub/d3_adjustment_bringin），审定表从明细 SUMIF 现算。

  onBeforeUnmount(() => {
    if (_debounceTimer) {
      clearTimeout(_debounceTimer)
      _debounceTimer = null
    }
  })

  // ─── Return ──────────────────────────────────────────────────────────

  return {
    // 双区块
    sections,
    // 试算平衡表数 + 差异
    trialBalanceAmount,
    trialBalanceDiff,
    trialBalanceAmountPrior,
    trialBalanceDiffPrior,
    // 交叉验证
    crossValidationDiff,
    crossValidationWarning,
    // CAS14 合同负债分类适当性
    contractLiabilityWarning,
    // 审计说明
    auditNotes,
    // 操作
    updateCell,
    publishAdjudicated,
    // 派生格逐格覆盖：恢复取数（只影响被点一格）
    restoreDerivedValue,
    // Internal (for testing)
    _syncDerivedCellsIntoStore: syncDerivedCellsIntoStore,
    _model: model,
  }
}

export default useD3Adjudication
