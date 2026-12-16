/**
 * useF1Adjudication — F1-1 审定表核心逻辑 composable
 *
 * Spec: .kiro/specs/f1-prepayment/
 * Task: 6.1
 *
 * 职责：
 * - 双区块：按性质分类（货款/工程款/设备款/服务费/其他）+ 按账龄分类（项目 aging 配置驱动）
 * - sections computed（从allResponses加载 + crossSheet聚合填入）
 * - trialBalanceAmount（从TB auto_data取数）+ trialBalanceDiff computed
 * - crossValidationDiff + crossValidationWarning computed
 * - auditNotes 双向绑定（agingReason/changeAnalysis/conclusion）
 * - updateCell（编辑 → 公式重算 → debouncedSave）
 * - publishAdjudicated（EventBus发布，payload含1123/auditedAmount）
 * - onAdjustmentCreated监听（AJE/RJE累加）
 *
 * Requirements: 1.1-1.8, 2.1-2.8, 3.1-3.7, 18.1
 */
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAgingConfig, PRESET_SEGMENTS, type AgingSegment } from '@/composables/useAgingConfig'
import { eventBus } from '@/utils/eventBus'
import {
  AGING_ROWS_3YEAR,
  resolveAdjudicationAgingRows,
  type AgingRowDef,
} from './agingPresets'
import {
  parseNum,
  calcAuditedAmount,
  calcChangeAmount,
  calcSubtotal,
} from './useF1FormulaEngine'
import { calcTemplateChangeRate } from './templateChangeRate'
import { natureAgingDiffWarning } from './natureAgingDiff'
import type { ChecklistResponse } from './useF1FormData'
import type { useF1CrossSheet } from './useF1CrossSheet'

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
  /** 未审数来自四表库预填（无手工值且 F1-2 未编制时） */
  isFromFourTable: boolean
  isEditable: boolean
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

export interface UseF1AdjudicationOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  crossSheet: ReturnType<typeof useF1CrossSheet>
  isReadonly: Ref<boolean>
  /** 后端 render 提供的 1123 试算数（审定/未审），无持久化时作只读回退 seed */
  tbAmountSeed?: Ref<number>
  /**
   * 四表库「按性质分类」未审数预填（render `adjudication_prefill.nature`）。
   * 优先级：**手工 > F1-2 明细聚合 > 四表库预填**（明细更细且已审定）。
   */
  naturePrefill?: Ref<F1NaturePrefill> | ComputedRef<F1NaturePrefill>
  /**
   * F1 账龄口径（由主入口注入的单一真源，含表级枚举覆盖）。
   * 未注入时回退项目级 useAgingConfig（兼容旧调用）。
   */
  agingSegments?: Ref<AgingSegment[]> | ComputedRef<AgingSegment[]>
}

/**
 * 四表库按性质预填形态（后端 `build_nature_prefill` 输出，key = NATURE_ROWS.rowKey）。
 * 只含**实际出现**的性质桶 → 「只覆盖出现的类别、不清零未出现的类别」。
 */
export type F1NaturePrefill = Record<string, { opening?: number; closing?: number }>

// ─── Constants ───────────────────────────────────────────────────────────────

/** 区块一：按性质分类（对齐 Excel F1-1 / F4 往来款性质枚举） */
export const NATURE_ROWS = [
  { rowKey: 'goods', label: '货款' },
  { rowKey: 'construction', label: '工程款' },
  { rowKey: 'equipment', label: '设备款' },
  { rowKey: 'service', label: '服务费' },
  { rowKey: 'other', label: '其他' },
] as const

/** 明细表款项性质下拉（与 NATURE_ROWS.label 一致） */
export const F1_PAYMENT_NATURE_OPTIONS = NATURE_ROWS.map(r => r.label)

/** 区块二默认账龄行（THREE_YEAR；运行时由 useAgingConfig 覆盖） */
export const AGING_ROWS: AgingRowDef[] = AGING_ROWS_3YEAR

/** 性质标签→rowKey映射 */
const NATURE_LABEL_TO_KEY: Record<string, string> = Object.fromEntries(
  NATURE_ROWS.map(r => [r.label, r.rowKey]),
)

// ─── Helpers ─────────────────────────────────────────────────────────────────

function makeItemId(section: string, rowKey: string, field: string): string {
  return `F1-adj-${section}-${rowKey}-${field}`
}

function getResponseNum(allResponses: Map<string, ChecklistResponse>, itemId: string): number {
  return parseNum(allResponses.get(itemId)?.remark)
}

function getResponseStr(allResponses: Map<string, ChecklistResponse>, itemId: string): string {
  return allResponses.get(itemId)?.remark || ''
}

/** 是否存在手工录入（键存在且非空串；`0` 视为有效手工值） */
function hasManualEntry(
  allResponses: Map<string, ChecklistResponse>,
  itemId: string,
): boolean {
  const raw = allResponses.get(itemId)?.remark
  return raw !== undefined && raw !== null && String(raw).trim() !== ''
}

/**
 * @formula 期初=0 且期末=0 → 0；期初=0 且期末>0 → 1；期初=0 且期末<0 → N/A；其他 → (期末审定 − 期初审定) ÷ 期初审定
 * @name 变动率
 * @category 计算
 * @sheet F1-1
 * @id f1-1.change-rate
 * @order 30
 * @source 模板 F1-1 K 列口径；|变动率|>30% 高亮（calcTemplateChangeRate、isChangeRateExceeding）
 */
function buildRow(
  section: string,
  rowKey: string,
  label: string,
  allResponses: Map<string, ChecklistResponse>,
  crossSheetCurrent: number,
  crossSheetPrior: number,
  hasDetail: boolean,
  /** 四表库预填（仅当无手工值且 F1-2 未编制时生效；undefined = 该桶四表无数） */
  tbPrior?: number,
  tbCurrent?: number,
): AdjudicationRow {
  // 🔴 persist-first：手工录入优先，明细聚合仅作未录入时的自动带入（seed）。
  //   旧逻辑 `cross !== 0 ? cross : manual` 有两个坑：
  //   ① 明细有数时手工修正被静默忽略（无法按分类调整）；
  //   ② 明细真为 0（全部核销）时回退到手工旧值 → 显示幽灵数。
  //   四表库预填排在**最后**（明细 > 四表）：F1-2 明细按往来单位 + 性质更细且已审定。
  const priorItemId = makeItemId(section, rowKey, 'priorUnadjusted')
  const manualPrior = getResponseNum(allResponses, priorItemId)
  const priorUnadjusted = hasManualEntry(allResponses, priorItemId)
    ? manualPrior
    : (hasDetail ? crossSheetPrior : (tbPrior ?? manualPrior))
  const priorAje = getResponseNum(allResponses, makeItemId(section, rowKey, 'priorAje'))
  const priorRje = getResponseNum(allResponses, makeItemId(section, rowKey, 'priorRje'))

  // Current: crossSheet fills currentUnadjusted (from F1-2), or manual edit.
  // 审定 AJE/RJE 为 F1-1 逐行手填；与 F1-3 调整分录的一致性由 adjustmentReconcile 校验。
  const currentItemId = makeItemId(section, rowKey, 'currentUnadjusted')
  const manualCurrent = getResponseNum(allResponses, currentItemId)
  const currentUnadjusted = hasManualEntry(allResponses, currentItemId)
    ? manualCurrent
    : (hasDetail ? crossSheetCurrent : (tbCurrent ?? manualCurrent))
  const currentAje = getResponseNum(allResponses, makeItemId(section, rowKey, 'currentAje'))
  const currentRje = getResponseNum(allResponses, makeItemId(section, rowKey, 'currentRje'))

  const priorAudited = calcAuditedAmount(priorUnadjusted, priorAje, priorRje)
  const currentAudited = calcAuditedAmount(currentUnadjusted, currentAje, currentRje)
  const changeAmount = calcChangeAmount(currentAudited, priorAudited)
  // 模板 F1-1 K 列 IF(AND(E=0,J=0),0,IF(AND(E=0,J>0),1,J/E))：期初为 0 时不变 → 0、增加 → 100%
  // （原先分别记空与 N/A，spec oo-writeback-template-parity-closure R2）
  const changeRate = calcTemplateChangeRate(priorAudited, currentAudited, 0)
  const reasonAnalysis = getResponseStr(allResponses, makeItemId(section, rowKey, 'reasonAnalysis'))

  const isFromCrossSheet =
    hasDetail
    && !hasManualEntry(allResponses, currentItemId)
    && (crossSheetCurrent !== 0 || crossSheetPrior !== 0)

  const isFromFourTable =
    !hasDetail
    && !hasManualEntry(allResponses, currentItemId)
    && (tbCurrent !== undefined || tbPrior !== undefined)

  return {
    rowKey,
    label,
    priorUnadjusted,
    priorAje,
    priorRje,
    priorAudited,
    currentUnadjusted,
    currentAje,
    currentRje,
    currentAudited,
    changeAmount,
    changeRate,
    reasonAnalysis,
    isFromCrossSheet,
    isFromFourTable,
    isEditable: true,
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
  const changeAmount = calcChangeAmount(currentAudited, priorAudited)
  const changeRate = calcTemplateChangeRate(priorAudited, currentAudited, 0)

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
    changeAmount,
    changeRate,
    reasonAnalysis: '',
    isFromCrossSheet: false,
    isFromFourTable: false,
    isEditable: false,
  }
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useF1Adjudication(options: UseF1AdjudicationOptions) {
  const {
    allResponses, wpId, projectId, saveImmediate, debouncedSave, crossSheet, isReadonly,
    tbAmountSeed, naturePrefill, agingSegments,
  } = options

  let _debounceTimer: ReturnType<typeof setTimeout> | null = null

  // 🔴 账龄口径必须与 F1-2 明细表一致（含表级枚举覆盖）：优先用注入的单一真源，
  // 未注入才回退项目级配置（否则表级切 5 年段时审定表读不到 y3to4/y4to5/over5，
  // 3 年以上金额在审定表与附注凭空消失、性质≠账龄假告警）。
  const { segments: projectAgingSegments } = useAgingConfig(projectId, 'F1')
  const segments: ComputedRef<AgingSegment[]> = computed(() => {
    const injected = agingSegments?.value
    if (injected?.length) return injected
    return projectAgingSegments.value
  })

  const agingRowDefs: ComputedRef<AgingRowDef[]> = computed(() => {
    const segs = segments.value.length ? segments.value : PRESET_SEGMENTS.THREE_YEAR
    return resolveAdjudicationAgingRows(segs)
  })

  // ─── Sections computed ───────────────────────────────────────────────

  const sections: ComputedRef<AdjudicationSection[]> = computed(() => {
    const responses = allResponses.value
    const natureAgg = crossSheet.natureAggregation.value
    const agingAgg = crossSheet.agingAggregation.value
    // F1-2 明细是否已编制：决定「明细聚合」还是「手工值」作为未录入时的来源
    const hasDetail = (crossSheet.detailRowCount?.value ?? 0) > 0

    // === 区块一：按性质分类 ===
    // 四表库预填只覆盖**出现的**性质桶（后端 build_nature_prefill 只输出有叶子的桶）
    const tbNature = naturePrefill?.value ?? {}
    const natureRows: AdjudicationRow[] = NATURE_ROWS.map(({ rowKey, label }) => {
      const aggData = natureAgg[label] || { current: 0, prior: 0 }
      const tb = tbNature[rowKey]
      return buildRow(
        'nature', rowKey, label, responses, aggData.current, aggData.prior, hasDetail,
        tb ? parseNum(tb.opening) : undefined,
        tb ? parseNum(tb.closing) : undefined,
      )
    })

    const natureSubtotal = buildSubtotalRow(natureRows, '合计')

    // === 区块二：按账龄分类（动态段） ===
    const agingRows: AdjudicationRow[] = agingRowDefs.value.map(({ rowKey, label }) => {
      const crossCurrent = parseNum(agingAgg[rowKey])
      const crossPrior = parseNum(agingAgg[`prior_${rowKey}`])
      return buildRow('aging', rowKey, label, responses, crossCurrent, crossPrior, hasDetail)
    })

    const agingSubtotal = buildSubtotalRow(agingRows, '合计')

    return [
      {
        sectionKey: 'by-nature' as const,
        sectionLabel: '一、按性质分类',
        rows: natureRows,
        subtotalRow: natureSubtotal,
      },
      {
        sectionKey: 'by-aging' as const,
        sectionLabel: '二、按账龄分类',
        rows: agingRows,
        subtotalRow: agingSubtotal,
      },
    ]
  })

  // ─── Trial Balance Amount ────────────────────────────────────────────

  const trialBalanceAmount: Ref<number> = ref(0)

  // Load from allResponses（持久化优先）；无持久化时回退后端 render 提供的 1123 试算数
  watch(
    [
      () => allResponses.value.get('F1-adj-trial-balance-amount')?.remark,
      () => tbAmountSeed?.value ?? 0,
    ],
    ([val, seed]) => {
      const persisted = allResponses.value.get('F1-adj-trial-balance-amount')?.remark
      trialBalanceAmount.value = (persisted !== undefined && persisted !== null && persisted !== '')
        ? parseNum(val)
        : parseNum(seed)
    },
    { immediate: true },
  )

  /**
   * trialBalanceDiff = 账龄合计 currentAudited - trialBalanceAmount
   *
   * @formula 账龄分类审定合计 − 试算平衡表数（1123）
   * @name 审定合计 ↔ 试算平衡表数
   * @category logic_check
   * @sheet F1-1
   * @id f1-1.trial-balance-diff
   * @order 90
   * @source 审定合计与 TB 核对，差异须查明（trialBalanceDiff）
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

  /**
   * crossValidationWarning: 差额达到 1 分才提示（浮点累加尾差不算不一致）
   *
   * @formula 按性质分类合计 − 按账龄分类合计
   * @name 性质合计 ↔ 账龄合计核对
   * @category logic_check
   * @sheet F1-1
   * @id f1-1.cross-validation
   * @order 80
   * @source 两口径审定合计应相等，差异≠0 提示（crossValidationWarning）
   */
  const crossValidationWarning: ComputedRef<string | null> = computed(
    () => natureAgingDiffWarning(crossValidationDiff.value))

  // ─── F1-3 调整分录 ↔ F1-1 审定 AJE/RJE 勾稽 ──────────────────────────

  /**
   * adjustmentReconcile：把 F1-1 审定表的账项/重分类调整合计（逐行手填）与
   * F1-3 调整分录汇总（crossSheet.adjustmentTotals，按 debitAmount 归集）核对。
   * 二者不一致时给出告警，提示审计师在 F1-1 落实 F1-3 的调整或说明差异。
   *
   * @formula F1-1 审定 AJE/RJE 合计 ↔ F1-3 调整分录汇总
   * @name F1-1 审定调整 ↔ F1-3 调整分录
   * @category logic_check
   * @sheet F1-1
   * @id f1-1.adjustment-reconcile
   * @order 100
   * @source 审定表调整与调整分录一致性核对（adjustmentReconcile）
   */
  const adjustmentReconcile: ComputedRef<{
    f1Aje: number
    f1Rje: number
    f3Aje: number
    f3Rje: number
    ajeDiff: number
    rjeDiff: number
    warning: string | null
  }> = computed(() => {
    const agingSub = sections.value[1]?.subtotalRow
    const f1Aje = agingSub?.currentAje ?? 0
    const f1Rje = agingSub?.currentRje ?? 0
    const { ajeTotal, rjeTotal } = crossSheet.adjustmentTotals.value
    const ajeDiff = f1Aje - ajeTotal
    const rjeDiff = f1Rje - rjeTotal
    const hasF3 = ajeTotal !== 0 || rjeTotal !== 0
    const ajeMismatch = Math.abs(ajeDiff) > 0.01
    const rjeMismatch = Math.abs(rjeDiff) > 0.01
    let warning: string | null = null
    if (hasF3 && (ajeMismatch || rjeMismatch)) {
      const parts: string[] = []
      if (ajeMismatch) parts.push(`账项调整 F1-1 审定 ${f1Aje} vs F1-3 汇总 ${ajeTotal}`)
      if (rjeMismatch) parts.push(`重分类调整 F1-1 审定 ${f1Rje} vs F1-3 汇总 ${rjeTotal}`)
      warning = `F1-1 审定调整与 F1-3 调整分录不一致：${parts.join('；')}。请在 F1-1 落实 F1-3 调整或说明差异。`
    }
    return { f1Aje, f1Rje, f3Aje: ajeTotal, f3Rje: rjeTotal, ajeDiff, rjeDiff, warning }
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
      allResponses.value.get('F1-adj-note-aging-reason')?.remark,
      allResponses.value.get('F1-adj-note-change-analysis')?.remark,
      allResponses.value.get('F1-adj-note-conclusion')?.remark,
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
      debouncedSave('F1-adj-note-aging-reason', { remark: val })
    },
  )

  watch(
    () => auditNotes.value.changeAnalysis,
    (val) => {
      debouncedSave('F1-adj-note-change-analysis', { remark: val })
    },
  )

  watch(
    () => auditNotes.value.conclusion,
    (val) => {
      debouncedSave('F1-adj-note-conclusion', { remark: val })
    },
  )

  // ─── updateCell ──────────────────────────────────────────────────────

  function updateCell(rowKey: string, field: string, value: number | string): void {
    if (isReadonly.value) return

    const isNature = NATURE_ROWS.some(r => r.rowKey === rowKey)
    const section = isNature ? 'nature' : 'aging'
    const itemId = makeItemId(section, rowKey, field)

    const strValue = typeof value === 'number' ? String(value) : value
    debouncedSave(itemId, { remark: strValue })
  }

  // ─── 从四表库带入未审数（显式按钮） ─────────────────────────────────────

  /** 四表库是否有可带入的性质预填（按钮禁用态 / 提示文案用） */
  const hasNaturePrefill: ComputedRef<boolean> = computed(
    () => Object.keys(naturePrefill?.value ?? {}).length > 0,
  )

  /**
   * 把四表库「按性质分类」预填**持久化**为未审数（显式动作 = 把性质口径钉到四表库）。
   *
   * - 预填中**出现**的性质桶：写入期初/期末；
   * - 预填中**未出现**的性质桶：
   *   * 有手工值 → **逐字不动**（手工优先，绝不覆盖审计师的录入）；
   *   * 无手工值 → 显式写 0。
   *
   *     🔴 为什么必须写 0：未录入的桶显示的是 **F1-2 明细聚合**值，而明细里由
   *     `/f1/import-aux-balance` 自动归集的行款项性质是占位「其他」—— 若只写四表命中的
   *     桶，「其他」会继续显示明细的**全额**，合计立刻翻倍（浏览器实测：
   *     带入后合计 2,603,836.86 = 真值 1,301,918.43 的 2 倍，且性质合计 ≠ 账龄合计）。
   *     写 0 不销毁任何手工数据，只把「同一笔钱的另一种口径」清掉。
   * - 幂等：连续调用两次结果相同。
   *
   * @returns `{applied, cleared}`；两者皆 0 表示四表库无数据 / 只读。
   */
  function pullNatureFromTB(): { applied: number; cleared: number } {
    if (isReadonly.value) return { applied: 0, cleared: 0 }
    const src = naturePrefill?.value ?? {}
    if (!Object.keys(src).length) return { applied: 0, cleared: 0 }

    const responses = allResponses.value
    let applied = 0
    let cleared = 0
    for (const { rowKey } of NATURE_ROWS) {
      const priorId = makeItemId('nature', rowKey, 'priorUnadjusted')
      const currentId = makeItemId('nature', rowKey, 'currentUnadjusted')
      const bucket = src[rowKey]
      if (bucket) {
        debouncedSave(priorId, { remark: String(parseNum(bucket.opening)) })
        debouncedSave(currentId, { remark: String(parseNum(bucket.closing)) })
        applied += 1
        continue
      }
      if (hasManualEntry(responses, priorId) || hasManualEntry(responses, currentId)) continue
      debouncedSave(priorId, { remark: '0' })
      debouncedSave(currentId, { remark: '0' })
      cleared += 1
    }
    return { applied, cleared }
  }

  // ─── publishAdjudicated ──────────────────────────────────────────────

  function publishAdjudicated(): void {
    const agingSubtotal = sections.value[1]?.subtotalRow
    const auditedAmount = agingSubtotal?.currentAudited ?? 0

    const payload = {
      wpCode: 'F1',
      accountCode: '1123',
      auditedAmount,
      // 兼容读 adjudicatedAmount 的历史消费者（G/D 循环 window 侧口径）
      adjudicatedAmount: auditedAmount,
      timestamp: Date.now(),
    }

    // 统一走 eventBus（crossWpEventBridge 双向桥接，window 侧历史监听者不受影响）
    // 🔴 不再 dispatch f1:writeback-trial-balance 绕过门：TB 回写收敛为显式确认动作
    // （publishToTb → publish-to-tb 端点）。spec: tb-writeback-explicit-publish-gate Task 3。
    try {
      eventBus.emit('substantive:adjudicated', payload as any)
    } catch { /* silent */ }
  }

  // ─── Publish to Trial Balance（显式发布门，复刻 D2/D4-1 范式） ──────────────

  const publishing = ref(false)

  /**
   * 确认发布审定数到试算表（科目 1123 预付账款）。
   *
   * spec: tb-writeback-explicit-publish-gate Task 3 / Req 1,2,8。
   * 此前 F1 靠 publishAdjudicated 自动 dispatch `f1:writeback-trial-balance`
   * → GtF1 监听 → 旧端点 `PUT /projects/{pid}/trial-balance/writeback` 直写 audited_amount，
   * **绕过**显式确认门（无二次确认/无幂等/无 publish_confirmed）。
   * 现改为：二次确认（中文）→ `POST /workpapers/{wpId}/audit-determination/publish-to-tb`
   * （携带审定表 sheet 名 + writeback_rows 预算行），后端校验发布权限、发
   * publish_confirmed + token → 回写 handler 幂等回写 trial_balance。
   * 普通保存/数据变化对 TB 仍是 no-op（publishAdjudicated 只 emit substantive:adjudicated）。
   */
  async function publishToTb(): Promise<void> {
    if (isReadonly.value || publishing.value) return

    // 二次确认（中文，危险操作提示）
    try {
      await ElMessageBox.confirm(
        '发布后将把预付账款审定数（科目 1123）写入试算表（trial_balance），'
        + '并触发报表/错报评价等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return // 用户取消 → 无任何副作用（不写 TB、不 emit）
    }

    if (!wpId.value) {
      ElMessage.error('缺少底稿标识，无法发布')
      return
    }

    // 审定数取账龄合计行 currentAudited（前端已算最终值 → 走 writeback_rows 预算行）
    const auditedAmount = sections.value[1]?.subtotalRow?.currentAudited ?? 0

    publishing.value = true
    try {
      const { api } = await import('@/services/apiProxy')
      const resp: any = await api.post(
        `/api/workpapers/${wpId.value}/audit-determination/publish-to-tb`,
        {
          sheet_name: '审定表F1-1',
          writeback_rows: [
            { account_code: '1123', audited_amount: auditedAmount, amount_kind: 'balance' },
          ],
        },
      )
      ElMessage.success(resp?.message || '已发布到试算表')

      // 发布成功 → 通知下游附注/检查表刷新（TB 回写已由后端确认门完成）
      publishAdjudicated()
    } catch (err: any) {
      ElMessage.error(err?.response?.data?.detail || err?.message || '发布失败，请重试')
    } finally {
      publishing.value = false
    }
  }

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
    agingRowDefs,
    // 试算平衡表数 + 差异
    trialBalanceAmount,
    trialBalanceDiff,
    // 交叉验证
    crossValidationDiff,
    crossValidationWarning,
    // F1-3 调整分录勾稽
    adjustmentReconcile,
    // 审计说明
    auditNotes,
    // 四表库带入
    hasNaturePrefill,
    pullNatureFromTB,
    // 操作
    updateCell,
    publishAdjudicated,
    publishToTb,
    publishing,
    // Internal (for testing)
    _NATURE_LABEL_TO_KEY: NATURE_LABEL_TO_KEY,
  }
}

export default useF1Adjudication
