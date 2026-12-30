/**
 * useH10Adjudication — H10-1 审定表（损益类/AJE+RJE）
 */
import { fetchTrialBalanceRows, tbProfitLossUnder } from '@/services/trialBalanceRows'
import { ref, computed, watch, onMounted, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import {
  H10_ACCOUNT_CODE,
  H10_ADJUDICATION_ITEMS,
  H10_CHANGE_RATE_THRESHOLD,
} from './h10Constants'
import {
  parseH10AdjStore,
  patchH10AdjRow,
  type H10AdjustmentWriteback,
} from './h10AdjStorage'
import {
  parseNum,
  calcAuditedAmount,
  calcChangeAmount,
  calcChangeRate,
  isChangeRateExceeding,
  calcSubtotal,
} from './useH10FormulaEngine'
import { useH10Detail } from './useH10Detail'
import { applyH10DetailToAdjStore } from './h10FillFromDetail'
import type { ChecklistResponse } from './useF1FormData'
import { api } from '@/services/apiProxy'
import { eventBus } from '@/utils/eventBus'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'

export interface H10AdjudicationRow {
  rowKey: string
  label: string
  currentUnadjusted: number
  currentAje: number
  currentRje: number
  currentAudited: number
  priorUnadjusted: number
  priorAje: number
  priorRje: number
  priorAudited: number
  changeAmount: number
  changeRate: number | null
  reasonAnalysis: string
  indexRef: string
  changeRateHighlight: boolean
  reasonRequired: boolean
}

const ITEM_ID_ROWS = 'H10-adj-rows'
const ITEM_ID_TB = 'H10-adj-tb'
const ITEM_ID_NOTE = 'H10-adj-note'
const ITEM_ID_CONCLUSION = 'H10-adj-conclusion'

type RowStore = ReturnType<typeof parseH10AdjStore>

export function useH10Adjudication(opts: {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, ChecklistResponse>>
  debouncedSave: (id: string, d: Partial<ChecklistResponse>) => void
  isReadonly: Ref<boolean> | ComputedRef<boolean>
}) {
  const rowStore = ref<RowStore>(parseH10AdjStore(undefined))
  const trialBalanceAmount = ref(0)
  /** spec: tb-writeback-explicit-publish-gate Task 10 —— 显式发布到 TB 的进行中标志 */
  const publishing = ref(false)
  const auditNote = ref('')
  const auditConclusion = ref('')
  const aiLoading = ref(false)
  const collapsedGroups = ref<Record<string, boolean>>({})
  /**
   * 打开页签从试算表取到、还没保存的试算平衡表数（loadTrialBalanceFromApi(false)）。登记在 stagedPrefill：
   * 标题栏提示「有带入数据未保存」，点「保存带入的数据」与「刷新TB」一样保存（spec page-4xx-and-open-without-write R4.4）。
   */
  const tbStaged = useStagedPrefill({
    wpId: () => opts.wpId.value,
    label: 'H10 审定表',
    flush: () => updateTrialBalance(trialBalanceAmount.value),
  })

  const detail = useH10Detail({
    allResponses: opts.allResponses,
    debouncedSave: opts.debouncedSave,
    isReadonly: opts.isReadonly,
  })

  watch(() => opts.allResponses.value.get(ITEM_ID_ROWS)?.remark, (j) => {
    rowStore.value = parseH10AdjStore(j)
  }, { immediate: true })
  watch(() => opts.allResponses.value.get(ITEM_ID_TB)?.remark, (v) => {
    trialBalanceAmount.value = parseNum(v)
    // 已存值覆盖了内存里的取数结果
    tbStaged.clear()
  }, { immediate: true })
  watch(() => opts.allResponses.value.get(ITEM_ID_NOTE)?.conclusion, (v) => {
    auditNote.value = v ?? ''
  }, { immediate: true })
  watch(() => opts.allResponses.value.get(ITEM_ID_CONCLUSION)?.conclusion, (v) => {
    auditConclusion.value = v ?? ''
  }, { immediate: true })

  function buildRow(def: (typeof H10_ADJUDICATION_ITEMS)[number]): H10AdjudicationRow {
    const raw = rowStore.value[def.rowKey] ?? {}
    const currentUnadjusted = parseNum(raw.currentUnadjusted)
    const currentAje = parseNum(raw.currentAje)
    const currentRje = parseNum(raw.currentRje)
    const priorUnadjusted = parseNum(raw.priorUnadjusted)
    const priorAje = parseNum(raw.priorAje)
    const priorRje = parseNum(raw.priorRje)
    const currentAudited = calcAuditedAmount(currentUnadjusted, currentAje, currentRje)
    const priorAudited = calcAuditedAmount(priorUnadjusted, priorAje, priorRje)
    const changeRate = calcChangeRate(priorAudited, currentAudited)
    const reasonRequired = isChangeRateExceeding(changeRate, H10_CHANGE_RATE_THRESHOLD)
    return {
      rowKey: def.rowKey,
      label: def.label,
      currentUnadjusted,
      currentAje,
      currentRje,
      currentAudited,
      priorUnadjusted,
      priorAje,
      priorRje,
      priorAudited,
      changeAmount: calcChangeAmount(currentAudited, priorAudited),
      changeRate,
      reasonAnalysis: raw.reasonAnalysis ?? '',
      indexRef: raw.indexRef ?? '',
      changeRateHighlight: reasonRequired,
      reasonRequired,
    }
  }

  const dataRows = computed(() => H10_ADJUDICATION_ITEMS.map(buildRow))

  const totalRow = computed(() => {
    const rows = dataRows.value
    const currentAudited = calcSubtotal(rows.map((r) => r.currentAudited))
    const priorAudited = calcSubtotal(rows.map((r) => r.priorAudited))
    const changeRate = calcChangeRate(priorAudited, currentAudited)
    return {
      rowKey: 'total',
      label: '合  计',
      currentUnadjusted: calcSubtotal(rows.map((r) => r.currentUnadjusted)),
      currentAje: calcSubtotal(rows.map((r) => r.currentAje)),
      currentRje: calcSubtotal(rows.map((r) => r.currentRje)),
      currentAudited,
      priorUnadjusted: calcSubtotal(rows.map((r) => r.priorUnadjusted)),
      priorAje: calcSubtotal(rows.map((r) => r.priorAje)),
      priorRje: calcSubtotal(rows.map((r) => r.priorRje)),
      priorAudited,
      changeAmount: calcChangeAmount(currentAudited, priorAudited),
      changeRate,
      reasonAnalysis: '',
      indexRef: '',
      changeRateHighlight: isChangeRateExceeding(changeRate, H10_CHANGE_RATE_THRESHOLD),
      reasonRequired: false,
    }
  })

  const groupedRows = computed(() => [{
    groupName: '资产处置损益审定项目',
    collapsed: collapsedGroups.value['资产处置损益审定项目'] ?? false,
    rows: dataRows.value,
    subtotal: {
      currentAudited: totalRow.value.currentAudited,
      priorAudited: totalRow.value.priorAudited,
    },
  }])

  /**
   * @formula 审定合计 − 试算平衡表数(6115)，差异>0.01高亮
   * @name 与试算平衡表核对
   * @category logic_check
   * @sheet H10-1
   * @id h10-1.variance
   * @order 80
   * @source 审定合计与试算平衡表核对（variance/hasVarianceHighlight）
   *
   * @formula TB('6115','审定数')
   * @name 试算表6115审定发生额(TB核对)
   * @category 取数
   * @sheet H10-1
   * @id h10-1.tb-check
   * @order 130
   * @source 审定合计与试算平衡表审定发生额的差异，绝对值超过 0.01 高亮（variance、hasVarianceHighlight）
   */
  const variance = computed(() => totalRow.value.currentAudited - trialBalanceAmount.value)
  const hasVarianceHighlight = computed(() => Math.abs(variance.value) > 0.01)

  const detailMismatch = computed(() =>
    Math.abs(detail.statsSummary.value.totalGainLoss - totalRow.value.currentAudited) > 0.01,
  )

  const hasDetailData = computed(() => detail.rows.value.length > 0)

  /**
   * @formula H10-1审定合计 − H10-2明细处置损益合计，差异>0.01告警
   * @name 与H10-2明细勾稽
   * @category logic_check
   * @sheet H10-1
   * @id h10-1.detail-cross-validation
   * @order 90
   * @source 审定表↔明细表勾稽（detailCrossValidation / adjudicationVsDetail）
   */
  const detailCrossValidation = computed((): string | null => {
    if (!hasDetailData.value || !detailMismatch.value) return null
    const dTotal = detail.statsSummary.value.totalGainLoss
    const adjTotal = totalRow.value.currentAudited
    return `H10-1 审定合计 ${adjTotal.toFixed(2)} 与 H10-2 明细合计 ${dTotal.toFixed(2)} 不一致`
  })

  function persistRows(): void {
    opts.debouncedSave(ITEM_ID_ROWS, { remark: JSON.stringify(rowStore.value) })
  }

  function updateField(
    rowKey: string,
    field:
      | 'currentUnadjusted' | 'currentAje' | 'currentRje'
      | 'priorUnadjusted' | 'priorAje' | 'priorRje'
      | 'reasonAnalysis' | 'indexRef',
    value: unknown,
  ): void {
    if (opts.isReadonly.value || rowKey === 'total') return
    const entry = { ...(rowStore.value[rowKey] ?? {}) }
    if (field === 'reasonAnalysis' || field === 'indexRef') entry[field] = String(value ?? '')
    else entry[field] = parseNum(value)
    rowStore.value = { ...rowStore.value, [rowKey]: entry }
    persistRows()
    publishAdjudicatedDebounced()
  }

  function updateTrialBalance(value: number): void {
    if (opts.isReadonly.value) return
    tbStaged.clear()
    trialBalanceAmount.value = value
    opts.debouncedSave(ITEM_ID_TB, { remark: String(value) })
  }

  function updateAuditNote(value: string): void {
    if (opts.isReadonly.value) return
    auditNote.value = value
    opts.debouncedSave(ITEM_ID_NOTE, { conclusion: value })
  }

  function updateAuditConclusion(value: string): void {
    if (opts.isReadonly.value) return
    auditConclusion.value = value
    opts.debouncedSave(ITEM_ID_CONCLUSION, { conclusion: value })
  }

  // spec: tb-writeback-explicit-publish-gate Task 10 / Req 1 —— 数据变化 debounce 只 emit 事件，
  // 绝不写 TB（原 debounce 走 publishAdjudicated 会自动写 TB，违反 Req 1，已改为只 emit）。
  let publishTimer: ReturnType<typeof setTimeout> | null = null
  function publishAdjudicatedDebounced(): void {
    if (publishTimer) clearTimeout(publishTimer)
    publishTimer = setTimeout(() => {
      publishTimer = null
      emitAdjudicated()
    }, 1500)
  }

  /**
   * @formula 调整分录金额回写H10-1对应处置分项(默认fixed_asset_disposal)的账项调整(AJE)/重分类调整(RJE)
   * @name 调整分录回写审定表
   * @category 计算
   * @sheet H10-1
   * @id h10-3.apply-adjustment-writeback
   * @order 20
   * @source 接收 H10-3 调整分录联动事件回写本表对应处置分项（applyAdjustmentWriteback、H10_ADJ_WRITEBACK_ROW_KEY）
   */
  function applyAdjustmentWriteback(wb: H10AdjustmentWriteback): void {
    if (opts.isReadonly.value) return
    rowStore.value = patchH10AdjRow(rowStore.value, wb.rowKey, {
      currentAje: wb.currentAje,
      currentRje: wb.currentRje,
    })
    persistRows()
    publishAdjudicatedDebounced()
  }

  /**
   * H10-2 明细按来源汇总 → 未审；试运行取披露明细净额
   *
   * @formula 按来源底稿(H1固定资产/H2在建工程/H5油气/H6清理/H7生物资产/H8使用权/I1无形资产/债务重组DR/非货币交换NM)汇总H10-2处置损益 → 对应审定分项未审数（保留AJE/RJE）；试运行行取附注试运行明细净额
   * @name 从H10-2明细带入未审数
   * @category 取数
   * @sheet H10-1
   * @id h10-1.fill-from-detail
   * @order 60
   * @source 审定表未审数从明细带入（fillFromDetail / applyH10DetailToAdjStore / aggregateH10DetailByAdjRowKey）
   */
  function fillFromDetail(): { filled: number } {
    if (opts.isReadonly.value) return { filled: 0 }
    const detailRows = detail.rows.value
    let trialRows: Array<{ currentIncome: number; currentCost: number; priorIncome: number; priorCost: number }> = []
    const trialRaw = opts.allResponses.value.get('H10-disclosure-listed-trial')?.remark
    if (trialRaw) {
      try {
        const parsed = JSON.parse(trialRaw)
        if (Array.isArray(parsed)) trialRows = parsed
      } catch { /* ignore */ }
    }
    const result = applyH10DetailToAdjStore(rowStore.value, detailRows, trialRows)
    rowStore.value = result.nextStore
    persistRows()
    publishAdjudicatedDebounced()
    const n = result.filledKeys.length
    if (n > 0) {
      ElMessage.success(`已从 H10-2 带入 ${n} 个审定分项${result.trialCurrent || result.trialPrior ? '（含试运行）' : ''}`)
    } else {
      ElMessage.warning('H10-2 明细暂无可汇总金额（请先填来源底稿与处置损益）')
    }
    return { filled: n }
  }

  function toggleGroup(groupName: string): void {
    collapsedGroups.value = {
      ...collapsedGroups.value,
      [groupName]: !collapsedGroups.value[groupName],
    }
  }

  async function validateWithBackend(): Promise<boolean> {
    return validateFormulasRemote()
  }

  async function saveAdjudicationToBackend(): Promise<void> {
    if (opts.isReadonly.value) return
    try {
      await api.post(`/api/workpapers/${opts.wpId.value}/h10/save-adjudication`, {
        row_store: rowStore.value,
        adjudicated_amount: totalRow.value.currentAudited,
        audit_note: auditNote.value,
        audit_conclusion: auditConclusion.value,
      }, { _silent: true } as any)
    } catch { /* fallback to debounced save */ }
  }

  async function generateAiAnalysis(): Promise<void> {
    if (opts.isReadonly.value) return
    aiLoading.value = true
    try {
      const res = await api.post(`/api/workpapers/${opts.wpId.value}/h10/ai/adjudication-analysis`, {
        existingContent: auditNote.value,
        rows: dataRows.value.map((r) => ({
          label: r.label,
          currentAudited: r.currentAudited,
          priorAudited: r.priorAudited,
          changeRate: r.changeRate,
        })),
      }, { _silent: true } as any)
      const text = res?.data?.content ?? res?.content ?? ''
      if (text) updateAuditNote(text)
    } catch { /* AI optional */ }
    finally { aiLoading.value = false }
  }

  async function validateFormulasRemote(): Promise<boolean> {
    try {
      const res = await api.post(`/api/workpapers/${opts.wpId.value}/h10/validate-formulas`, {
        adjudication_rows: dataRows.value,
        detail_rows: detail.rows.value,
      }, { _silent: true } as any)
      const payload = res?.data ?? res
      return payload?.ok !== false
    } catch {
      return true
    }
  }

  /**
   * 发布 substantive:adjudicated 事件，不写 TB（Req 1：数据变化/mount 绝不写 TB）。
   * persist=false 只发事件不存审定合计：打开页签时用（spec page-4xx-and-open-without-write R2）。
   */
  function emitAdjudicated(persist = true): void {
    const amount = totalRow.value.currentAudited
    if (persist) opts.debouncedSave('H10-1-adjudicated-amount', { conclusion: String(amount) })
    const payload = {
      accountCode: H10_ACCOUNT_CODE,
      adjudicatedAmount: amount,
      auditedAmount: amount,
      wpCode: 'H10',
      projectId: opts.projectId.value,
      timestamp: Date.now(),
    }
    // 只走 eventBus，crossWpEventBridge 自动桥接到 window（消除双投）
    try {
      eventBus.emit('substantive:adjudicated', payload as any)
    } catch { /* silent */ }
  }

  /**
   * spec: tb-writeback-explicit-publish-gate Task 10 / Req 1,2,6,8。
   * 显式发布审定数到试算表：中文二次确认 → POST /workpapers/{wpId}/audit-determination/publish-to-tb
   * （单科目 6115 资产处置损益，**occurrence 发生额口径**——损益类审定的是本期发生额），成功后 emit substantive:adjudicated。
   * 取消/readonly 早退，不写 TB、不 emit。此前 publishAdjudicated 在 mount/1.5s debounce 自动经 writebackFn
   * 直调旧端点 PUT trial-balance/writeback（自动写、无确认，违反 Req 1）。
   *
   * @formula 审定合计回写6115审定数并发布 substantive:adjudicated 跨底稿事件
   * @name 审定合计回写试算平衡表
   * @category 取数
   * @sheet H10-1
   * @id h10-1.publish-to-tb
   * @order 120
   * @source 审定合计经中文二次确认走显式发布门回写试算表资产处置损益科目发生额，并发布审定事件供附注刷新（publishToTb）
   */
  async function publishToTb(): Promise<void> {
    if (publishing.value || opts.isReadonly.value) return
    const amount = totalRow.value.currentAudited
    opts.debouncedSave('H10-1-adjudicated-amount', { conclusion: String(amount) })
    try {
      await ElMessageBox.confirm(
        '将把资产处置损益(6115)本期审定发生额写入试算表，并触发报表及错报评价重算。是否继续？',
        '发布到试算表',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return
    }
    publishing.value = true
    try {
      await api.post(`/api/workpapers/${opts.wpId.value}/audit-determination/publish-to-tb`, {
        sheet_name: '审定表H10-1',
        writeback_rows: [{ account_code: H10_ACCOUNT_CODE, audited_amount: amount, amount_kind: 'occurrence' }],
      })
      ElMessage.success('已发布到试算表 6115')
      emitAdjudicated()
    } catch {
      ElMessage.warning('审定数发布失败，请稍后重试或手动确认试算表数据')
    } finally {
      publishing.value = false
    }
  }

  /**
   * @formula 按科目6115查询试算平衡表：贷方发生额 − 借方发生额
   * @name 试算平衡表取数
   * @category 取数
   * @sheet H10-1
   * @id h10-1.load-trial-balance-from-api
   * @order 70
   * @source 6115 资产处置收益试算平衡表数（loadTrialBalanceFromApi）
   */
  async function loadTrialBalanceFromApi(persist = true): Promise<void> {
    if (!opts.projectId.value) return
    try {
      const { rows } = await fetchTrialBalanceRows(opts.projectId.value, { accountPrefix: H10_ACCOUNT_CODE })
      // 损益类本期贷 − 借按试算表单边口径拆，科目及其明细之和
      // （端点没有 credit_amount / debit_amount，原先恒 0；原先也只取第一行）
      const pl = tbProfitLossUnder(rows, H10_ACCOUNT_CODE)
      if (!pl.found) return
      // 打开页签取数只更新显示；「刷新TB」才保存（spec page-4xx-and-open-without-write R2）
      if (persist) updateTrialBalance(pl.credit - pl.debit)
      else {
        trialBalanceAmount.value = pl.credit - pl.debit
        if (trialBalanceAmount.value !== parseNum(opts.allResponses.value.get(ITEM_ID_TB)?.remark)) tbStaged.mark()
      }
    } catch { /* optional */ }
  }

  function onAdjustmentWriteback(e: Event): void {
    const detail = (e as CustomEvent).detail as H10AdjustmentWriteback | undefined
    if (detail?.rowKey) applyAdjustmentWriteback(detail)
  }

  onMounted(() => {
    void loadTrialBalanceFromApi(false)
    // spec: tb-writeback-explicit-publish-gate Task 10 / Req 1 —— mount 只 emit 同步下游，绝不写 TB；
    // spec page-4xx-and-open-without-write R2 —— 也不存审定合计。
    emitAdjudicated(false)
    window.addEventListener('h10:adjustment-writeback', onAdjustmentWriteback)
  })
  onBeforeUnmount(() => {
    window.removeEventListener('h10:adjustment-writeback', onAdjustmentWriteback)
    if (publishTimer) clearTimeout(publishTimer)
  })

  return {
    dataRows,
    totalRow,
    groupedRows,
    trialBalanceAmount,
    variance,
    hasVarianceHighlight,
    auditNote,
    auditConclusion,
    aiLoading,
    detailCrossValidation,
    hasDetailData,
    detailMismatch,
    updateField,
    updateTrialBalance,
    updateAuditNote,
    updateAuditConclusion,
    toggleGroup,
    publishToTb,
    publishing,
    emitAdjudicated,
    applyAdjustmentWriteback,
    fillFromDetail,
    validateFormulasRemote,
    validateWithBackend,
    saveAdjudicationToBackend,
    generateAiAnalysis,
    loadTrialBalanceFromApi,
  }
}
