/**
 * useD1Adjudication — D1-1 审定表核心逻辑 composable
 *
 * Spec: .kiro/specs/d1-adjudication-table/
 * Task: 3.1
 *
 * 职责：
 * - 审定表三区块行数据（原值/坏账/净值）的 computed 计算
 * - 跨Sheet取数：从同一 allResponses Map 读取 D1-cat-rows / D1-bd-*-rows
 * - 试算平衡表差异行
 * - 审计说明/结论持久化 + AI生成
 * - EventBus publish/subscribe（substantive:adjudicated / adjustment:created）
 * - 单元格编辑 + debounce 保存
 *
 * Requirements: 1.1~1.8, 2.1~2.5, 3.1~3.4, 8.1, 8.5, 8.6
 */
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import { registerPendingFlusher } from '../sync/pendingWrites'
import { eventBus } from '@/utils/eventBus'
import type { ChecklistItem, ChecklistResponse } from './useD1FormData'
import { parseNum, calcChangeRate, calcSubtotal } from './useD1FormulaEngine'
import type { TemplateChangeRate } from './templateChangeRate'
import {
  D1_ADJ_CENTRAL_APPLIED_KEY,
  D1_ADJ_CONCLUSION_KEY,
  D1_ADJ_NOTE_KEY,
  D1_ADJ_ROWS_KEY,
  D1_ADJ_TB_AMOUNT_KEY,
  D1_ADJ_TB_AMOUNT_PRIOR_KEY,
  D1_ADJ_UNADJ_FIELDS,
  D1_ADJ_VALUE_FIELD_MAP,
  d1AdjAnchorByRowKey,
  diffD1ReplacedManual,
  readD1AdjReplacedManual,
  type D1ReplacedManualChange,
  readD1BadDebtByNoteType,
  readD1CategoryAmounts,
  restoreD1AdjDerivedValue,
  serializeD1AdjRows,
  syncD1DerivedIntoRows,
  type D1AdjRowCellStates,
  d1AdjRowKey,
  isD1AdjAnchor,
  readD1AdjudicationTotals,
  readD1CentralAppliedGroupIds,
  recordD1ManualCentralApplied,
  readD1AnchorReason,
  readD1BadDebtTotal,
  readD1CategoryTotal,
  type D1AdjSection,
  type D1PeriodAmounts,
} from './d1AdjudicationModel'
import { readD1SkeletonManualConflicts, type D1SkeletonManualConflict } from './d1SkeletonConflicts'
import { roundCents } from '@/utils/decimal'

// ─── Types ───────────────────────────────────────────────────────────────────

/** 宿主写入口（`useD1Persistence().save`）返回是否已落库；本页只等待、不取值。 */
export type SaveFn = (items: ChecklistItem[]) => Promise<unknown>

export interface AdjudicationDetailRow {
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
  change: number
  changeRate: TemplateChangeRate
  reasonAnalysis: string
  isFromCrossSheet: boolean
  isEditable: boolean
  /**
   * 逐格四态（Task 33）：`{field: 'S1'|'S2'|'S3'|'S4'}`。
   *
   * UI 据此显示「已人工覆盖」标记（S2/S4）与「恢复取数」入口（S4 还要能看到双值）。
   * 无上游派生值的行是 `{}` —— 纯手工，无「覆盖」概念。
   */
  cellStates: D1AdjRowCellStates
  /**
   * D-3：跟随明细、只读的格（per-cell 字段后缀，`prior-unadj` / `current-unadj`）—— 该种类有明细时
   * 未审数取 D1-2 / D1-4，不接受人工覆盖；调整两列仍可编辑。没有明细的种类为空数组。
   */
  followFields?: string[]
  /** 被跟随明细替换掉的人工未审数 `{字段: 旧值}`（页面悬浮提示用）。 */
  replacedManual?: Record<string, number>
}

export interface AdjudicationSection {
  sectionKey: 'gross' | 'bad-debt' | 'net-value'
  sectionLabel: string
  rows: AdjudicationDetailRow[]
  subtotalRow: AdjudicationDetailRow
}

export interface TrialBalanceDiffRow {
  tbAmount: number
  auditedAmount: number
  diff: number
  /**
   * 是否核对一致（按分容差判定）。
   *
   * 🔴 不能在模板里写 `diff === 0`：金额经多层浮点求和会带 1e-9 级噪声
   * （实测 净值 19,046,910.15 与 TB 数完全相等时 `diff` 仍为 -3.7e-9），
   * 界面显示 `0.00` 却打红「✗ 存在差异」。金额精度到分，故容差取 0.005。
   */
  matched: boolean
}

/** 金额核对容差（元）—— 金额精度到分，半分以内视为一致。 */
export const D1_ADJ_AMOUNT_TOLERANCE = 0.005

/** 审定表小计 ↔ 上游明细底稿合计的勾稽提示行（非阻断，仅展示差异）。 */
export interface CrossCheckRow {
  key: string
  label: string
  detailAmount: number
  adjudicatedAmount: number
  diff: number
}

export interface UseD1AdjudicationOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  wpId: Ref<string>
  projectId: Ref<string>
  saveImmediate: SaveFn
  loadSubWorkpaperData: (subWpCode: string) => Promise<Record<string, string | number>>
  isReadonly: Ref<boolean>
  openReviewDialog?: (params: { sectionId: string; sectionLabel: string; relatedData?: Record<string, unknown> }) => void
  /** 试算平衡表应收票据(1121)数：由 render 提供，用于 TB 差异行预填（手工录入优先） */
  tbSeedAmount?: Ref<number>
  /** 期初试算平衡表数（trial_balance.opening_balance 净额）：模板 E19 */
  tbSeedOpeningAmount?: Ref<number>
}

// ─── Constants ───────────────────────────────────────────────────────────────

/**
 * 三区块行集**不再是固定常量**：改由 `readD1Categories`（D1-2 实际票据种类）派生。
 *
 * 🔴 原因（实证）：源模板 D1-2 固定行就有三个（银行承兑汇票 / **财务公司承兑汇票** /
 * 商业承兑汇票），四表库 seed 还会按客户科目表产出「信用证」等动态行（项目 0ec33ac9
 * 的 1121.03 信用证 期初 55,021,577.23）。写死「银行/商业」两行会让这些金额在审定表
 * **无落点** → 原值小计 ≠ D1-2 合计 → 净值与试算平衡表出现假差异、附注主表跟着少数。
 */
const SECTION_META: Record<D1AdjSection, { label: string; editable: boolean }> = {
  gross: { label: '一、应收票据原值', editable: true },
  bd: { label: '二、坏账准备', editable: true },
  net: { label: '三、应收票据净值', editable: false },
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD1Adjudication(options: UseD1AdjudicationOptions) {
  const {
    allResponses, wpId, projectId, saveImmediate, isReadonly, openReviewDialog,
    tbSeedAmount, tbSeedOpeningAmount,
  } = options

  // ─── Helpers ─────────────────────────────────────────────────────────────

  function getVal(itemId: string): ChecklistResponse {
    return allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
  }

  function setLocal(itemId: string, conclusion: string | null, remark: string | null): ChecklistItem {
    const item: ChecklistItem = { item_id: itemId, conclusion, remark }
    allResponses.value.set(itemId, item)
    return item
  }

  // ─── Cross-Sheet Data (pure computed from allResponses) ──────────────────



  /**
   * 跨表取数**唯一入口** = `readD1AdjudicationTotals`（共享纯函数）。
   *
   * 🔴 改造前这里有两个致命缺陷：
   *  1. 原值行读 `catRow.currentUnadjusted`，而 `useD1DetailCategory.serializeRows()`
   *     **有意不持久化派生列** → 恒 `undefined` → 0，即「D1-2 填了数、审定表期末仍是 0」。
   *  2. 坏账区块只把 `isFromCrossSheet` 标记翻成 true、**从不写值** → 界面显示「已取数」
   *     但金额恒 0 → 净值 = 原值、附注主表坏账列全 0、F4-3a/F4-6 勾稽必不成立。
   *
   * 现在两侧都由共享模型按源模板口径现算（原值 ← D1-2；坏账 ← D1-4 按票据种类小计）。
   */
  const totals = computed(() => readD1AdjudicationTotals(allResponses.value))

  /**
   * 跨表取数状态：`loaded` = 至少一行由上游明细带入；否则 `loading`（需手工补录）。
   *
   * 改造前是恒 `'loaded'` 的 ref（无论有没有取到数），审计师无法据此判断是否需手工补录。
   * 🔴 必须声明在 `totals` **之后**（computed 若被 setup 期的 immediate watch 提前求值，
   * 引用尚未初始化的 const 会 TDZ ReferenceError —— 平台已有同类踩坑记录）。
   */
  const crossSheetStatus = computed<'loaded' | 'loading' | 'error'>(() =>
    Object.values(totals.value.grossFromCrossSheet).some(Boolean) ||
    Object.values(totals.value.provisionFromCrossSheet).some(Boolean)
      ? 'loaded'
      : 'loading',
  )

  // ─── Row Builder ─────────────────────────────────────────────────────────

  /**
   * 由共享模型算出的金额组装成表格行（派生列现算，不落库）。
   *
   * @formula 期末审定数 − 期初审定数
   * @name 变动额
   * @category 计算
   * @sheet D1-1
   * @id d1-1.change-amount
   * @order 60
   * @source 本期较期初变动额
   */
  function buildRow(
    section: D1AdjSection,
    slug: string,
    label: string,
    amounts: D1PeriodAmounts,
    isFromCrossSheet: boolean,
    cellStates?: D1AdjRowCellStates,
    followsDetail = false,
  ): AdjudicationDetailRow {
    const rowKey = d1AdjRowKey(section, slug)
    const change = amounts.currentAudited - amounts.priorAudited
    return {
      rowKey,
      label,
      priorUnadjusted: amounts.priorUnadjusted,
      priorAje: amounts.priorAje,
      priorRje: amounts.priorRje,
      priorAudited: amounts.priorAudited,
      currentUnadjusted: amounts.currentUnadjusted,
      currentAje: amounts.currentAje,
      currentRje: amounts.currentRje,
      currentAudited: amounts.currentAudited,
      change,
      changeRate: calcChangeRate(amounts.priorAudited, amounts.currentAudited),
      reasonAnalysis: readD1AnchorReason(allResponses.value, section, slug),
      isFromCrossSheet,
      /**
       * 🔴 Task 33：**不再因 cross-sheet 命中而强制只读**。
       *
       * 修前是 `SECTION_META[section].editable && !isFromCrossSheet` —— D1-2 一有行，
       * 该行就变只读，配合「cross-sheet 无条件覆盖显示值」等于审计师的手工值既看不见
       * 也改不了（静默丢数据）。现在覆盖由逐格四态表达（`cellStates`）：
       * 改了哪一格就那一格进 S2/S4 并显示覆盖值，其余格继续跟随上游。
       *
       * 净值区仍恒只读（`SECTION_META.net.editable === false`）—— 它是公式（原值 − 坏账）。
       */
      isEditable: SECTION_META[section].editable,
      /** 逐格四态（无上游派生值的行为空对象 —— 纯手工无"覆盖"概念）。 */
      cellStates: cellStates ?? {},
      followFields: followsDetail ? [...D1_ADJ_UNADJ_FIELDS] : [],
      replacedManual: section === 'net' ? {} : readD1AdjReplacedManual(allResponses.value, rowKey),
    }
  }

  function buildSubtotalRow(sectionKey: string, label: string, detailRows: AdjudicationDetailRow[]): AdjudicationDetailRow {
    const sum = (field: keyof AdjudicationDetailRow) =>
      calcSubtotal(detailRows.map(r => r[field] as number))

    const priorAudited = sum('priorAudited')
    const currentAudited = sum('currentAudited')
    const change = currentAudited - priorAudited
    const changeRate = calcChangeRate(priorAudited, currentAudited)

    return {
      rowKey: `${sectionKey}-subtotal`,
      cellStates: {},
      label,
      priorUnadjusted: sum('priorUnadjusted'),
      priorAje: sum('priorAje'),
      priorRje: sum('priorRje'),
      priorAudited,
      currentUnadjusted: sum('currentUnadjusted'),
      currentAje: sum('currentAje'),
      currentRje: sum('currentRje'),
      currentAudited,
      change,
      changeRate,
      reasonAnalysis: '',
      isFromCrossSheet: false,
      isEditable: false,
    }
  }

  // ─── Adjudication Sections (computed) ────────────────────────────────────

  const adjudicationSections: ComputedRef<AdjudicationSection[]> = computed(() => {
    const t = totals.value

    const grossDetailRows = t.categories.map((c) =>
      buildRow(
        'gross',
        c.slug,
        c.label,
        t.gross[c.slug],
        t.grossFromCrossSheet[c.slug],
        t.grossCellStates[c.slug],
        t.grossFollowsDetail[c.slug],
      ),
    )
    const bdDetailRows = t.categories.map((c) =>
      buildRow(
        'bd',
        c.slug,
        c.label,
        t.provision[c.slug],
        t.provisionFromCrossSheet[c.slug],
        t.provisionCellStates[c.slug],
        t.provisionFollowsDetail[c.slug],
      ),
    )
    // 净值恒 = 原值 − 坏账（源模板 B16=B8-B12），不可手工
    const netDetailRows = t.categories.map((c) =>
      buildRow('net', c.slug, c.label, t.net[c.slug], true),
    )

    return [
      {
        sectionKey: 'gross',
        sectionLabel: SECTION_META.gross.label,
        rows: grossDetailRows,
        subtotalRow: buildSubtotalRow('gross', '小计', grossDetailRows),
      },
      {
        sectionKey: 'bad-debt',
        sectionLabel: SECTION_META.bd.label,
        rows: bdDetailRows,
        subtotalRow: buildSubtotalRow('bad-debt', '小计', bdDetailRows),
      },
      {
        sectionKey: 'net-value',
        sectionLabel: SECTION_META.net.label,
        rows: netDetailRows,
        subtotalRow: buildSubtotalRow('net-value', '小计', netDetailRows),
      },
    ] as AdjudicationSection[]
  })

  // ─── 与上游明细的勾稽提示行（非阻断）──────────────────────────────────────
  //
  // 源模板 D1-1 的原值/坏账小计本应逐分对上 D1-2 / D1-4 的合计；出现差异通常意味着
  // ① D1-2 有类别未在审定表建行（改造后已由动态行消除）② D1-4 按票据种类小计未填齐
  // （四表库 1231 只有总额、无票据种类拆分，故该块只能手工，宁缺勿造）。

  /**
   * @formula 审定表原值小计期末未审 − D1-2 合计期末未审
   * @name 原值小计 ↔ D1-2 合计
   * @category logic_check
   * @sheet D1-1
   * @id d1-1.gross-vs-d1-2
   * @order 80
   * @symbol crossCheckRows
   * @source 上游勾稽提示（crossCheckRows，readD1CategoryTotal）
   *
   * @formula 审定表坏账小计期末未审 − D1-4 合计期末未审
   * @name 坏账小计 ↔ D1-4 合计
   * @category logic_check
   * @sheet D1-1
   * @id d1-1.bad-debt-vs-d1-4
   * @order 90
   * @symbol crossCheckRows
   * @source 上游勾稽提示（crossCheckRows，readD1BadDebtTotal）
   */
  /** D1-2 只有金额全 0 的行、审定表该种类未审数非零（不跟随明细、人工值保留）⇒ 页面提示不一致（勾稽 d1.gross_vs_d1_2 同判） */
  const skeletonManualConflicts = computed<D1SkeletonManualConflict[]>(() =>
    readD1SkeletonManualConflicts(allResponses.value, totals.value),
  )

  const crossCheckRows = computed<CrossCheckRow[]>(() => {
    const t = totals.value
    const cat = readD1CategoryTotal(allResponses.value)
    const bd = readD1BadDebtTotal(allResponses.value)
    return [
      {
        key: 'gross-vs-d1-2',
        label: '原值小计 ↔ D1-2 明细合计（期末未审）',
        detailAmount: cat.currentUnadjusted,
        adjudicatedAmount: t.grossTotal.currentUnadjusted,
        diff: t.grossTotal.currentUnadjusted - cat.currentUnadjusted,
      },
      {
        key: 'provision-vs-d1-4',
        label: '坏账小计 ↔ D1-4 明细合计（期末未审）',
        detailAmount: bd.currentUnadjusted,
        adjudicatedAmount: t.provisionTotal.currentUnadjusted,
        diff: t.provisionTotal.currentUnadjusted - bd.currentUnadjusted,
      },
    ]
  })

  // ─── Trial Balance Diff ──────────────────────────────────────────────────

  function buildTbDiff(manualKey: string, seed: number, auditedAmount: number): TrialBalanceDiffRow {
    // 手工录入优先；未录入时回退 render 预填的 TB(1121) 净额
    const manual = getVal(manualKey).remark
    const tbAmount = (manual !== null && manual !== '') ? parseNum(manual) : seed
    // 差异按分取整，消除浮点噪声（与显示口径一致）
    const rawDiff = auditedAmount - tbAmount
    return {
      tbAmount,
      auditedAmount,
      diff: roundCents(rawDiff),
      matched: Math.abs(rawDiff) <= D1_ADJ_AMOUNT_TOLERANCE,
    }
  }

  const netSubtotal = computed(
    () => adjudicationSections.value.find(s => s.sectionKey === 'net-value')?.subtotalRow,
  )

  /**
   * 期末：源模板 D1-1 I20 = I18 − I19。
   *
   * @formula 净值小计期末审定数 − 试算平衡表数（期末）；试算平衡表数 = TB('1121','期末余额') −
   *   TB('1231-01','期末余额')（净额）
   * @name 试算平衡表数核对（期末）
   * @category logic_check
   * @sheet D1-1
   * @id d1-1.tb-check-current
   * @order 100
   * @template I20 = I18 − I19
   * @source 模板 I20 = I18 − I19；试算平衡表数由公式推送写入（trialBalanceDiff）
   */
  const trialBalanceDiff: ComputedRef<TrialBalanceDiffRow> = computed(() =>
    buildTbDiff(D1_ADJ_TB_AMOUNT_KEY, tbSeedAmount?.value ?? 0, netSubtotal.value?.currentAudited ?? 0),
  )

  /**
   * 期初：源模板 D1-1 E20 = E18 − E19（期初 TB 取 trial_balance.opening_balance 净额）。
   *
   * @formula 净值小计期初审定数 − 试算平衡表数（期初）；试算平衡表数 = TB('1121','年初余额') −
   *   TB('1231-01','年初余额')（净额）
   * @name 试算平衡表数核对（期初）
   * @category logic_check
   * @sheet D1-1
   * @id d1-1.tb-check-prior
   * @order 110
   * @template E20 = E18 − E19
   * @source 模板 E20 = E18 − E19；试算平衡表数由公式推送写入（trialBalanceDiffPrior）
   */
  const trialBalanceDiffPrior: ComputedRef<TrialBalanceDiffRow> = computed(() =>
    buildTbDiff(
      D1_ADJ_TB_AMOUNT_PRIOR_KEY,
      tbSeedOpeningAmount?.value ?? 0,
      netSubtotal.value?.priorAudited ?? 0,
    ),
  )

  // ─── Audit Note & Conclusion ─────────────────────────────────────────────

  const auditNote = ref<string>(getVal(D1_ADJ_NOTE_KEY).remark || '')
  const auditConclusion = ref<string>(getVal(D1_ADJ_CONCLUSION_KEY).remark || '')

  // Sync from allResponses on load
  watch(() => getVal(D1_ADJ_NOTE_KEY).remark, (v) => { if (v !== null) auditNote.value = v || '' }, { immediate: true })
  watch(() => getVal(D1_ADJ_CONCLUSION_KEY).remark, (v) => { if (v !== null) auditConclusion.value = v || '' }, { immediate: true })

  function saveAuditNote(text: string): void {
    auditNote.value = text
    const item = setLocal(D1_ADJ_NOTE_KEY, null, text)
    saveImmediate([item])
  }

  function saveAuditConclusion(text: string): void {
    auditConclusion.value = text
    const item = setLocal(D1_ADJ_CONCLUSION_KEY, null, text)
    saveImmediate([item])
  }

  // ─── Auto Change Description ─────────────────────────────────────────────

  const autoChangeDescription: ComputedRef<string> = computed(() => {
    const netSection = adjudicationSections.value.find(s => s.sectionKey === 'net-value')
    if (!netSection) return ''
    const rate = netSection.subtotalRow.changeRate
    if (rate === '' || rate === 0) return '公司应收票据期末净值较期初净值无变动。'
    if (rate === 'N/A') return '公司应收票据期初净值为 0，期末净值为负数，变动率无法计算。'
    const direction = rate > 0 ? '增加' : '减少'
    const pct = (Math.abs(rate) * 100).toFixed(2)
    return `公司应收票据期末净值较期初净值${direction}：${pct}%`
  })

  // ─── AI Generate ─────────────────────────────────────────────────────────

  /**
   * 调用平台 AI 生成端点。
   *
   * 🔴 请求体必须是 `{section_id, related_data, existing_content}`（后端
   * `review_dialog.AiGenerateRequest`），响应字段是 `generated_text`。
   * 历史实现发的是 `{section, context}` 且读 `.text` → 必然 422 且取不到文本，
   * 审定表两个 AI 按钮长期空转。平台正解见 `useReviewDialog.ts`。
   * `section_id` 含 `note` 时后端产出「审计说明」，否则产出「审计结论」。
   */
  async function aiGenerate(sectionId: string): Promise<string> {
    const { api } = await import('@/services/apiProxy')
    const res = await api.post(`/api/workpapers/${wpId.value}/review-dialog/ai-generate`, {
      section_id: sectionId,
      related_data: { context: buildAiContext() },
      existing_content: '',
    })
    const payload = (res as any)?.data ?? res
    return payload?.generated_text || payload?.data?.generated_text || ''
  }

  async function aiGenerateNote(): Promise<string> {
    return aiGenerate('d1-adjudication-audit-note')
  }

  async function aiGenerateConclusion(): Promise<string> {
    return aiGenerate('d1-adjudication-audit-conclusion')
  }

  function buildAiContext(): string {
    const sections = adjudicationSections.value
    const lines: string[] = ['D1-1 审定表数据摘要：']
    for (const sec of sections) {
      lines.push(`${sec.sectionLabel}：`)
      lines.push(`  小计 期初审定=${sec.subtotalRow.priorAudited} 期末审定=${sec.subtotalRow.currentAudited} 变动=${sec.subtotalRow.change}`)
    }
    const diff = trialBalanceDiff.value
    lines.push(`试算平衡表差异：期初 ${trialBalanceDiffPrior.value.diff} 期末 ${diff.diff}`)
    return lines.join('\n')
  }

  // ─── Update Cell + Debounce Save ─────────────────────────────────────────

  let saveTimer: ReturnType<typeof setTimeout> | null = null

  /** 收集当前全部 `D1-adj-*` 响应并整批保存（按 item_id 去重，防同批重复被后端整批拒绝）。 */
  function flushAdjItems(): void {
    const byId = new Map<string, ChecklistItem>()
    for (const [, resp] of allResponses.value) {
      if (isD1AdjAnchor(resp.item_id)) byId.set(resp.item_id, resp)
    }
    saveImmediate([...byId.values()])
  }

  /**
   * 写侧**单写**（Task 32）：改动落进行数组 `D1-adj-rows` 这一个 item。
   *
   * 🔴 改造前这里写的是 per-cell 锚点 `D1-adj-{section}-{slug}-{field}`（纯文本 remark）。
   *    per-cell 形态装不下四态状态机的第三个量 `snap`（`derivedSnapshot` 只能挂在行对象上）
   *    ⇒ 不切到行数组，Task 33 的逐格覆盖状态机就没有载体。
   *
   * 🔴 旧 per-cell 键**只读不写**：读侧 `readD1AdjRowAmounts` 仍回落它们（既有项目金额不归零），
   *    写侧不再更新它们。首次编辑某行时 `serializeD1AdjRows` 会把该行原本只在 per-cell 里的
   *    旧值一并固化进行对象 ⇒ 迁移在编辑时自然完成，不需要批量迁移脚本。
   *
   * 🔴 `flushAdjItems()` **不用改**：它按 `isD1AdjAnchor` 前缀收集，而
   *    `D1-adj-rows` 天然满足 `startsWith('D1-adj-')`（判据钉住这条）。
   */
  function updateCell(rowKey: string, field: string, value: number | string): void {
    if (isReadonly.value) return

    // 🔴 非金额字段（`reason` 原因分析，文本）仍写 per-cell 锚点。
    //    `serializeRows` 只序列化 `spec.valueFields`（数字）与结构键，文本字段会被**丢弃**
    //    ⇒ 若把 reason 也塞进行数组路径，它会静默丢失。
    //    实测证据：模板列「原因分析」调的正是本函数（`updateCell(row.rowKey, 'reason', v)`），
    //    Task 32 切写侧时漏了这个分支 —— 判据 `reason 仍落 per-cell 且不丢` 钉住它。
    //    读侧 `readD1AnchorReason` 也读 per-cell，两侧口径一致。
    if (!(field in D1_ADJ_VALUE_FIELD_MAP)) {
      setLocal(d1AdjAnchorByRowKey(rowKey, field), null, String(value ?? ''))
      if (saveTimer) clearTimeout(saveTimer)
      saveTimer = setTimeout(() => {
        saveTimer = null
        flushAdjItems()
      }, 2000)
      return
    }

    setLocal(
      D1_ADJ_ROWS_KEY,
      null,
      serializeD1AdjRows(allResponses.value, totals.value.categories, {
        rowId: rowKey,
        field,
        value: parseNum(value),
      }),
    )

    // Debounce 2s
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      flushAdjItems()
    }, 2000)
  }

  // ─── 四态同步器（Task 33）────────────────────────────────────────────────

  /**
   * cross-sheet 的**原始派生值**（未经四态合并）—— 同步器的输入与 watch 的触发源。
   *
   * 🔴 watch 这个 computed 而不是 `allResponses`：同步器自己会写 store，watch allResponses
   * 会自激。虽然 `syncD1DerivedIntoRows` 幂等（无变化返 `null`）能兜住死循环，
   * 但只在上游明细真变时触发更干净（与 D4 的 `watch([crossSheetMainRows, …])` 同构）。
   */
  const derivedBySection = computed(() => ({
    gross: readD1CategoryAmounts(allResponses.value),
    bd: readD1BadDebtByNoteType(allResponses.value),
  }))

  /**
   * 把 cross-sheet 派生值物化进行对象（`stored` + `derivedSnapshot`）。
   *
   * 🔴 **只有跑过它，四态才完整**：`snap` 为 `null` 时 `resolveD1AdjCell` 只能按
   * 「stored 是否非零」降级成 S1/S2，认不出 S3/S4 的「上游已变」维度。
   *
   * 🔴 只写未被覆盖的格（S1/S3）；S2/S4 的 stored 保持不动、只推 snap。
   * 写进 snap 的是 **derived** 而不是显示值 —— 后者在 S2 下等于 stored，写完
   * `snap == stored` 会让下一次判定认为「未覆盖」⇒ **覆盖标记自我擦除**（D4 的事故）。
   */
  function syncDerivedIntoStore(): void {
    if (isReadonly.value) return
    const raw = syncD1DerivedIntoRows(
      allResponses.value,
      totals.value.categories,
      derivedBySection.value,
    )
    if (raw === null) return // 幂等：无变化不写库
    const replaced = diffD1ReplacedManual(allResponses.value, raw)
    setLocal(D1_ADJ_ROWS_KEY, null, raw)
    // D-3：页面打开时由这里完成的替换（后端关联看到的已是明细值，公式中心不会再提示）⇒ 交页面弹一次提示
    if (replaced.length) replacedManualNotice.value = replaced
  }

  /** 最近一次同步改为跟随明细的人工未审数（页面据此弹一次中文提示；同一批不重复弹由页面按内容去重）。 */
  const replacedManualNotice = ref<D1ReplacedManualChange[]>([])

  watch(derivedBySection, () => { syncDerivedIntoStore() }, { immediate: true, deep: true })

  /**
   * 恢复取数：把某格从覆盖态退回 S1（纯派生）。`stored ← derived`、`snap ← derived`。
   *
   * 🔴 **当场写对**，不靠下一次同步自愈 —— 否则此刻若发生 flushSave / 切 OO，
   * 库里留的还是覆盖值（D4 判据 P15 的原文要求）。
   */
  function restoreDerivedValue(rowKey: string, field: string): void {
    if (isReadonly.value) return
    const section: D1AdjSection = rowKey.startsWith('bd-') ? 'bd' : 'gross'
    const slug = rowKey.slice(section.length + 1)
    const derived = derivedBySection.value[section]?.[slug]
    if (!derived) return
    const camel = D1_ADJ_VALUE_FIELD_MAP[field as keyof typeof D1_ADJ_VALUE_FIELD_MAP]
    if (!camel) return
    setLocal(
      D1_ADJ_ROWS_KEY,
      null,
      restoreD1AdjDerivedValue(
        allResponses.value,
        totals.value.categories,
        rowKey,
        field,
        parseNum(derived[camel]),
      ),
    )
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      flushAdjItems()
    }, 2000)
  }

  // ─── 集中调整带入台账（后端自动带入 + 手工带入共用，防重复带入）────────────

  /** 台账里已带入的分录组（「带入调整」弹窗据此不再列出） */
  function centralAppliedGroupIds(): string[] {
    return readD1CentralAppliedGroupIds(allResponses.value)
  }

  /** 手工带入后记台账（与审定表改动同一批保存） */
  function recordCentralApplied(groupIds: string[], allocations: Array<{ rowKey: string; aje: number; rje: number }>): void {
    if (isReadonly.value || !groupIds.length) return
    setLocal(D1_ADJ_CENTRAL_APPLIED_KEY, null, recordD1ManualCentralApplied(allResponses.value, groupIds, allocations))
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => {
      saveTimer = null
      flushAdjItems()
    }, 2000)
  }

  // ─── Cross-Sheet Refresh (legacy compat, now no-op since data is computed) ─

  async function refreshCrossSheetData(): Promise<void> {
    // Cross-sheet data is now derived from allResponses computed chain.
    // This function remains for API compatibility but is a no-op.
    // （原先在此写 crossSheetStatus.value = 'loaded'：它是只读 computed，写入无效只会触发 Vue 警告，已删）
  }

  // ─── EventBus ────────────────────────────────────────────────────────────

  let previousNetAudited: number | null = null
  const eventListeners: Array<{ event: string; handler: (e: Event) => void }> = []

  /** 发布 substantive:adjudicated */
  function publishAdjudicated(): void {
    const netSection = adjudicationSections.value.find(s => s.sectionKey === 'net-value')
    if (!netSection) return
    const auditedAmount = netSection.subtotalRow.currentAudited
    const priorAmount = netSection.subtotalRow.priorAudited
    const rate = netSection.subtotalRow.changeRate

    const payload = {
      wpCode: 'D1',
      accountCode: '1121',
      auditedAmount,
      adjudicatedAmount: auditedAmount,
      priorAmount,
      changeRate: typeof rate === 'number' ? rate : null,
    }
    try {
      // 经 eventBus.emit 发布（crossWpEventBridge 双向转发到 window），
      // 使 eventBus.on 与 window.addEventListener 两侧消费者均可收到。
      eventBus.emit('substantive:adjudicated' as any, payload as any)
    } catch {
      console.warn('[D1Adjudication] EventBus publish substantive:adjudicated failed')
    }
  }

  // Watch net audited changes → auto publish
  watch(
    () => adjudicationSections.value.find(s => s.sectionKey === 'net-value')?.subtotalRow.currentAudited,
    (current) => {
      if (current === undefined) return
      if (previousNetAudited !== null && previousNetAudited !== current) {
        publishAdjudicated()
      }
      previousNetAudited = current
    }
  )

  // 🔴 不再监听 `adjustment:created` 直接改审定表 AJE / RJE（spec formula-hub-data-chain-closure，2026-12-07）：
  //    D1 调整分录页「发布」时就发这个事件（分录还没审批），原处理把每笔都按正数累加进「银行承兑汇票」行
  //    （事件里没有借贷科目，按科目映射恒落到兜底行；贷方没有取负；重复发布重复累加），且与后端
  //    已审批调整带入（`formula_hub/d1_adjustment_bringin`，按 D1-2 票据种类分配、台账防重复）叠加成双份。
  //    审定表的调整只走：已审批分录由后端带入（无歧义部分）+ 审计员在审定表手工分配（带入调整弹窗）。


  // ─── Cleanup ─────────────────────────────────────────────────────────────

  /** 切在线编辑前强制落盘：有挂起的防抖就清掉并立即保存（与 D4 flushPendingSave 同角色；
   *  spec d1-formula-management-and-save-integrity-closure R3）。 */
  function flushPendingSave(): void {
    if (!saveTimer) return
    clearTimeout(saveTimer)
    saveTimer = null
    flushAdjItems()
  }
  registerPendingFlusher(flushPendingSave)

  onBeforeUnmount(() => {
    // 原先只清计时器不保存：改了调整 / 原因后 2 秒内切到别的表 ⇒ 这次修改丢掉。现在立即落库
    // （宿主重载换数据时卸载，宿主会丢弃这次保存 —— 那正是要放弃的旧数据）。
    flushPendingSave()
    for (const { event, handler } of eventListeners) {
      window.removeEventListener(event, handler)
    }
    eventListeners.length = 0
  })

  // ─── Return ──────────────────────────────────────────────────────────────

  return {
    adjudicationSections,
    crossSheetStatus,
    crossCheckRows,
    trialBalanceDiff,
    trialBalanceDiffPrior,
    auditNote,
    auditConclusion,
    autoChangeDescription,
    refreshCrossSheetData,
    updateCell,
    // Task 33：四态同步器与恢复取数（UI 的「恢复取数」入口调后者）。
    syncDerivedIntoStore,
    restoreDerivedValue,
    // D-3 收尾：本次同步替换掉的人工未审数（页面弹一次提示）、D1-2 只有全 0 行而审定表有人工未审数的种类
    replacedManualNotice,
    skeletonManualConflicts,
    centralAppliedGroupIds,
    recordCentralApplied,
    saveAuditNote,
    saveAuditConclusion,
    aiGenerateNote,
    aiGenerateConclusion,
    publishAdjudicated,
  }
}
