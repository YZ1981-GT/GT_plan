import { fetchTrialBalanceRows, tbSumUnder } from '@/services/trialBalanceRows'
import { useWorkpaperAuditYear } from './workpaperAuditYear'
/**
 * useG11Adjudication — G11-1 审定表（损益类/本期-上期）
 */
import { ref, computed, watch, onMounted, type Ref, type ComputedRef } from 'vue'
import {
  G11_ACCOUNT_CODE,
  G11_ADJUDICATION_ITEMS,
  G11_CHANGE_RATE_THRESHOLD,
} from './g11Constants'
import {
  parseG11AdjStore,
  patchG11AdjRow,
} from './g11AdjStorage'
import {
  parseNum,
  calcAdjustedAmount,
  calcChangeAmount,
  calcChangeRate,
  isChangeRateExceeding,
  calcSubtotal,
} from './useG11FormulaEngine'
import { useG11DetailAnalysis } from './useG11DetailAnalysis'
import type { ChecklistResponse } from './useF1FormData'
import { api } from '@/services/apiProxy'
import { ElMessage, ElMessageBox } from 'element-plus'
import { G11_ITEM_IDS } from './g11StorageContract'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'

export interface G11AdjudicationRow {
  rowKey: string
  label: string
  group?: string
  currentUnadjusted: number
  currentAdjustment: number
  currentAudited: number
  priorUnadjusted: number
  priorAdjustment: number
  priorAudited: number
  changeAmount: number
  changeRate: number | null
  reasonAnalysis: string
  indexRef: string
  changeRateHighlight: boolean
  reasonRequired: boolean
}

const ITEM_ID_ROWS = G11_ITEM_IDS.G11_ADJ_ROWS
const ITEM_ID_TB = 'G11-adj-tb'
const ITEM_ID_NOTE = 'G11-adj-note'
const ITEM_ID_CONCLUSION = 'G11-adj-conclusion'

interface RowStore {
  [rowKey: string]: {
    currentUnadjusted?: number
    currentAdjustment?: number
    priorUnadjusted?: number
    priorAdjustment?: number
    reasonAnalysis?: string
    indexRef?: string
  }
}

function parseStore(json: string | null | undefined): RowStore {
  return parseG11AdjStore(json) as RowStore
}

export function useG11Adjudication(opts: {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, ChecklistResponse>>
  debouncedSave: (id: string, d: Partial<ChecklistResponse>) => void
  isReadonly: Ref<boolean> | ComputedRef<boolean>
}) {
  const _auditYearRef = useWorkpaperAuditYear()
  const rowStore = ref<RowStore>(parseG11AdjStore(undefined) as RowStore)
  const trialBalanceAmount = ref(0)
  const auditNote = ref('')
  const auditConclusion = ref('')
  const aiLoading = ref(false)
  const publishing = ref(false)
  const collapsedGroups = ref<Record<string, boolean>>({})
  /**
   * 打开页签从试算表取到、还没保存的试算平衡表数（loadTrialBalanceFromApi(false)）。登记在 stagedPrefill：
   * 标题栏提示「有带入数据未保存」，点「保存带入的数据」与「刷新TB」一样保存（spec page-4xx-and-open-without-write R4.4）。
   */
  const tbStaged = useStagedPrefill({
    wpId: () => opts.wpId.value,
    label: 'G11 审定表',
    flush: () => updateTrialBalance(trialBalanceAmount.value),
  })

  const detail = useG11DetailAnalysis({
    allResponses: opts.allResponses,
    debouncedSave: opts.debouncedSave,
    isReadonly: opts.isReadonly,
  })

  watch(() => opts.allResponses.value.get(ITEM_ID_ROWS)?.remark, (j) => {
    rowStore.value = parseStore(j)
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

  function buildRow(def: (typeof G11_ADJUDICATION_ITEMS)[number]): G11AdjudicationRow {
    const raw = rowStore.value[def.rowKey] ?? {}
    const currentUnadjusted = parseNum(raw.currentUnadjusted)
    const currentAdjustment = parseNum(raw.currentAdjustment)
    const priorUnadjusted = parseNum(raw.priorUnadjusted)
    const priorAdjustment = parseNum(raw.priorAdjustment)
    const currentAudited = calcAdjustedAmount(currentUnadjusted, currentAdjustment)
    const priorAudited = calcAdjustedAmount(priorUnadjusted, priorAdjustment)
    const changeRate = calcChangeRate(priorAudited, currentAudited)
    const reasonRequired = isChangeRateExceeding(changeRate, G11_CHANGE_RATE_THRESHOLD)
    return {
      rowKey: def.rowKey,
      label: def.label,
      group: def.group,
      currentUnadjusted,
      currentAdjustment,
      currentAudited,
      priorUnadjusted,
      priorAdjustment,
      priorAudited,
      changeAmount: calcChangeAmount(currentAudited, priorAudited),
      changeRate,
      reasonAnalysis: raw.reasonAnalysis ?? '',
      indexRef: raw.indexRef ?? '',
      changeRateHighlight: reasonRequired,
      reasonRequired,
    }
  }

  const dataRows = computed(() => G11_ADJUDICATION_ITEMS.map(buildRow))

  const totalRow = computed(() => {
    const rows = dataRows.value
    const currentAudited = calcSubtotal(rows.map((r) => r.currentAudited))
    const priorAudited = calcSubtotal(rows.map((r) => r.priorAudited))
    const changeRate = calcChangeRate(priorAudited, currentAudited)
    return {
      rowKey: 'total',
      label: '合  计',
      currentUnadjusted: calcSubtotal(rows.map((r) => r.currentUnadjusted)),
      currentAdjustment: calcSubtotal(rows.map((r) => r.currentAdjustment)),
      currentAudited,
      priorUnadjusted: calcSubtotal(rows.map((r) => r.priorUnadjusted)),
      priorAdjustment: calcSubtotal(rows.map((r) => r.priorAdjustment)),
      priorAudited,
      changeAmount: calcChangeAmount(currentAudited, priorAudited),
      changeRate,
      reasonAnalysis: '',
      indexRef: '',
      changeRateHighlight: isChangeRateExceeding(changeRate, G11_CHANGE_RATE_THRESHOLD),
      reasonRequired: false,
    }
  })

  const groupedRows = computed(() => {
    const groups = new Map<string, G11AdjudicationRow[]>()
    for (const row of dataRows.value) {
      const g = row.group ?? '其他'
      if (!groups.has(g)) groups.set(g, [])
      groups.get(g)!.push(row)
    }
    return [...groups.entries()].map(([groupName, rows]) => ({
      groupName,
      collapsed: collapsedGroups.value[groupName] ?? false,
      rows,
      subtotal: {
        currentAudited: calcSubtotal(rows.map((r) => r.currentAudited)),
        priorAudited: calcSubtotal(rows.map((r) => r.priorAudited)),
      },
    }))
  })

  const variance = computed(() => totalRow.value.currentAudited - trialBalanceAmount.value)
  const hasVarianceHighlight = computed(() => Math.abs(variance.value) > 0.01)

  const detailMismatch = computed(() =>
    Math.abs(detail.totalRow.value.currentAudited - totalRow.value.currentAudited) > 0.01,
  )

  const hasDetailData = computed(() => detail.rows.value.length > 0)

  const detailCrossValidation = computed((): string | null => {
    if (!hasDetailData.value || !detailMismatch.value) return null
    const dTotal = detail.totalRow.value.currentAudited
    const adjTotal = totalRow.value.currentAudited
    return `G11-1 审定合计 ${adjTotal.toFixed(2)} 与 G11-2 明细合计 ${dTotal.toFixed(2)} 不一致`
  })

  function persistRows(): void {
    opts.debouncedSave(ITEM_ID_ROWS, { remark: JSON.stringify(rowStore.value) })
  }

  function updateField(
    rowKey: string,
    field: 'currentUnadjusted' | 'currentAdjustment' | 'priorUnadjusted' | 'priorAdjustment' | 'reasonAnalysis' | 'indexRef',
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

  function toggleGroup(groupName: string): void {
    collapsedGroups.value = {
      ...collapsedGroups.value,
      [groupName]: !collapsedGroups.value[groupName],
    }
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

  let publishTimer: ReturnType<typeof setTimeout> | null = null
  function publishAdjudicatedDebounced(): void {
    if (publishTimer) clearTimeout(publishTimer)
    publishTimer = setTimeout(() => {
      publishTimer = null
      publishAdjudicated()
    }, 1500)
  }

  function applyNetAdjustment(net: number): void {
    if (opts.isReadonly.value) return
    rowStore.value = patchG11AdjRow(rowStore.value, 'other', { currentAdjustment: net })
    persistRows()
    publishAdjudicatedDebounced()
  }

  async function validateWithBackend(): Promise<boolean> {
    try {
      const res = await api.post(`/api/workpapers/${opts.wpId.value}/g11/validate-formulas`, {
        adjudication_rows: dataRows.value,
        detail_rows: detail.rows.value,
      }, { _silent: true } as any)
      const payload = res?.data ?? res
      return payload?.ok !== false
    } catch {
      return true
    }
  }

  async function saveAdjudicationToBackend(): Promise<void> {
    if (opts.isReadonly.value) return
    try {
      await api.post(`/api/workpapers/${opts.wpId.value}/g11/save-adjudication`, {
        row_store: rowStore.value,
        adjudicated_amount: totalRow.value.currentAudited,
        audit_note: auditNote.value,
        audit_conclusion: auditConclusion.value,
      }, { _silent: true } as any)
    } catch { /* fallback to debounced save */ }
  }

  /**
   * 通知下游（附注/跨模块刷新），**不写 TB**。
   * spec: tb-writeback-explicit-publish-gate Task 12 / Req 1。
   * 原额外 dispatch `g11:writeback-trial-balance`（→ 宿主 → useG11FormData.writebackTB →
   * 旧端点 PUT trial-balance/writeback，绕过显式确认门）已移除，TB 回写改由 publishToTb 承载。
   */
  function publishAdjudicated(persist = true): void {
    const amount = totalRow.value.currentAudited
    // persist=false：打开页签只发事件、不存审定合计（spec page-4xx-and-open-without-write R2）
    if (persist) opts.debouncedSave('G11-1-adjudicated-amount', { conclusion: String(amount) })
    try {
      window.dispatchEvent(new CustomEvent('substantive:adjudicated', {
        detail: { accountCode: G11_ACCOUNT_CODE, adjudicatedAmount: amount },
      }))
    } catch { /* silent */ }
  }

  /**
   * 显式发布审定数到试算表（科目 6111 投资收益，**损益类发生额口径 occurrence**）。
   * spec: tb-writeback-explicit-publish-gate Task 12 / Req 2,6。
   * 二次确认（中文）→ `POST /workpapers/{wpId}/audit-determination/publish-to-tb`
   * （sheet_name 审定表G11-1 + writeback_rows amount_kind=occurrence，前端已算本期审定发生额）。
   * 成功后 publishAdjudicated 通知附注刷新；取消 → 无副作用。
   */
  async function publishToTb(): Promise<void> {
    if (opts.isReadonly.value || publishing.value) return
    try {
      await ElMessageBox.confirm(
        '发布后将把投资收益本期审定发生额（科目 6111，发生额口径）写入试算表'
        + '（trial_balance），并触发报表/错报评价等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return // 用户取消 → 无副作用
    }
    if (!opts.wpId.value) {
      ElMessage.error('缺少底稿标识，无法发布')
      return
    }
    const amount = totalRow.value.currentAudited
    publishing.value = true
    try {
      const resp: any = await api.post(
        `/api/workpapers/${opts.wpId.value}/audit-determination/publish-to-tb`,
        {
          sheet_name: '审定表G11-1',
          writeback_rows: [
            { account_code: G11_ACCOUNT_CODE, audited_amount: amount, amount_kind: 'occurrence' },
          ],
        },
      )
      ElMessage.success(resp?.message || '已发布到试算表')
      publishAdjudicated()
    } catch (err: any) {
      ElMessage.error(err?.response?.data?.detail || err?.message || '发布失败，请重试')
    } finally {
      publishing.value = false
    }
  }

  async function loadTrialBalanceFromApi(persist = true): Promise<void> {
    const _year = _auditYearRef.value
    if (_year == null) return
    if (!opts.projectId.value) return
    try {
      const { rows: list } = await fetchTrialBalanceRows(opts.projectId.value, { year: _year, accountPrefix: G11_ACCOUNT_CODE })
      // 本期发生额 = 试算表未审数（单边口径，与报表同）；原先读端点没有的借 / 贷字段算差额，恒 0
      const amount = tbSumUnder(list, G11_ACCOUNT_CODE, 'unadjusted_amount')
      if (amount == null) return
      // 打开页签取数只更新显示（spec page-4xx-and-open-without-write R2）
      if (persist) updateTrialBalance(amount)
      else {
        trialBalanceAmount.value = amount
        if (amount !== parseNum(opts.allResponses.value.get(ITEM_ID_TB)?.remark)) tbStaged.mark()
      }
    } catch { /* optional */ }
  }

  async function generateAiAnalysis(): Promise<void> {
    if (opts.isReadonly.value) return
    aiLoading.value = true
    try {
      const res = await api.post(`/api/workpapers/${opts.wpId.value}/g11/ai/adjudication-analysis`, {
        rows: dataRows.value.map((r) => ({
          label: r.label,
          currentAudited: r.currentAudited,
          priorAudited: r.priorAudited,
          changeRate: r.changeRate,
        })),
      }, { _silent: true } as any)
      const text = res?.data?.data?.content ?? res?.data?.content ?? res?.content ?? ''
      if (text) updateAuditNote(text)
    } catch { /* AI optional */ }
    finally { aiLoading.value = false }
  }

  onMounted(() => {
    void loadTrialBalanceFromApi(false)
    publishAdjudicated(false)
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
    publishAdjudicated,
    publishToTb,
    publishing,
    applyNetAdjustment,
    validateWithBackend,
    saveAdjudicationToBackend,
    generateAiAnalysis,
    loadTrialBalanceFromApi,
  }
}
