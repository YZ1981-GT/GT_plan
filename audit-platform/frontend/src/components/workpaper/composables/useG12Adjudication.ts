import { fetchTrialBalanceRows, tbSumUnder } from '@/services/trialBalanceRows'
import { useWorkpaperAuditYear } from './workpaperAuditYear'
/**
 * useG12Adjudication — G12-1 审定表
 */
import { ref, computed, watch, onMounted, type Ref, type ComputedRef } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  G12_ACCOUNT_CODE,
  G12_CHANGE_RATE_THRESHOLD,
  G12_AUDIT_NOTE_REASON_THRESHOLD,
  G12_ADJUDICATION_ITEMS,
} from './g12Constants'
import { parseNum, calcAdjustedAmount, calcChangeAmount, calcChangeRate, isChangeRateExceeding, calcSubtotal } from './useG12FormulaEngine'
import { useG12HedgeDetail } from './useG12HedgeDetail'
import { G12_AJE_ADJ_OVERLAY_ID } from './useG12Adjustment'
import type { ChecklistResponse } from './useF1FormData'
import { api } from '@/services/apiProxy'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'

const ITEM_PRIOR = 'G12-adj-prior'
const ITEM_TB = 'G12-adj-tb'
const ITEM_NOTE = 'G12-adj-note'
const ITEM_MAIN_REASON = 'G12-adj-main-reason'
const ITEM_CASE_DESC = 'G12-adj-case-desc'
const ITEM_CONCLUSION = 'G12-adj-conclusion'

interface PriorStore { [k: string]: { priorUnadjusted?: number; priorAdjustment?: number; reasonAnalysis?: string; indexRef?: string } }

export function useG12Adjudication(opts: {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, ChecklistResponse>>
  debouncedSave: (id: string, d: Partial<ChecklistResponse>) => void
  isReadonly: Ref<boolean> | ComputedRef<boolean>
}) {
  const _auditYearRef = useWorkpaperAuditYear()
  const priorStore = ref<PriorStore>({})
  const ajeOverlay = ref<Record<string, number>>({})
  const trialBalanceAmount = ref(0)
  const auditNote = ref('')
  const auditMainReason = ref('')
  const auditCaseDesc = ref('')
  const auditConclusion = ref('')
  const aiLoading = ref(false)
  const tbLoading = ref(false)
  const publishing = ref(false)
  const hedge = useG12HedgeDetail({ allResponses: opts.allResponses, debouncedSave: opts.debouncedSave, isReadonly: opts.isReadonly })
  /**
   * 打开页签从试算表取到、还没保存的试算平衡表数（loadTrialBalanceFromApi()）。登记在 stagedPrefill：
   * 标题栏提示「有带入数据未保存」，点「保存带入的数据」与「从 TB 取数」一样保存（spec page-4xx-and-open-without-write R4.4）。
   */
  const tbStaged = useStagedPrefill({
    wpId: () => opts.wpId.value,
    label: 'G12 审定表',
    flush: () => updateTrialBalance(trialBalanceAmount.value),
  })

  watch(() => opts.allResponses.value.get(ITEM_PRIOR)?.remark, (j) => {
    try { priorStore.value = j ? JSON.parse(j) : {} } catch { priorStore.value = {} }
  }, { immediate: true })
  watch(() => opts.allResponses.value.get(G12_AJE_ADJ_OVERLAY_ID)?.remark, (j) => {
    try { ajeOverlay.value = j ? JSON.parse(j) : {} } catch { ajeOverlay.value = {} }
  }, { immediate: true })
  // 已存值覆盖了内存里的取数结果 ⇒ 不再算暂存
  watch(() => opts.allResponses.value.get(ITEM_TB)?.remark, (v) => { trialBalanceAmount.value = parseNum(v); tbStaged.clear() }, { immediate: true })
  watch(() => opts.allResponses.value.get(ITEM_NOTE)?.conclusion, (v) => { auditNote.value = v ?? '' }, { immediate: true })
  watch(() => opts.allResponses.value.get(ITEM_MAIN_REASON)?.conclusion, (v) => { auditMainReason.value = v ?? '' }, { immediate: true })
  watch(() => opts.allResponses.value.get(ITEM_CASE_DESC)?.conclusion, (v) => { auditCaseDesc.value = v ?? '' }, { immediate: true })
  watch(() => opts.allResponses.value.get(ITEM_CONCLUSION)?.conclusion, (v) => { auditConclusion.value = v ?? '' }, { immediate: true })

  const agg = computed(() => hedge.aggregateForAdjudication())

  function buildRow(def: (typeof G12_ADJUDICATION_ITEMS)[number]) {
    const a = agg.value[def.rowKey] ?? { unadjusted: 0, adjustment: 0, audited: 0 }
    const overlayAdj = parseNum(ajeOverlay.value[def.rowKey])
    const currentAdjustment = a.adjustment + overlayAdj
    const currentUnadjusted = a.unadjusted
    const currentAudited = calcAdjustedAmount(currentUnadjusted, currentAdjustment)
    const prior = priorStore.value[def.rowKey] ?? {}
    const priorUnadjusted = parseNum(prior.priorUnadjusted)
    const priorAdjustment = parseNum(prior.priorAdjustment)
    const priorAudited = calcAdjustedAmount(priorUnadjusted, priorAdjustment)
    const changeRate = calcChangeRate(priorAudited, currentAudited)
    return {
      rowKey: def.rowKey,
      label: def.label,
      currentUnadjusted,
      currentAdjustment,
      currentAudited,
      priorUnadjusted,
      priorAdjustment,
      priorAudited,
      changeAmount: calcChangeAmount(currentAudited, priorAudited),
      changeRate,
      reasonAnalysis: prior.reasonAnalysis ?? '',
      indexRef: prior.indexRef ?? '',
      changeRateHighlight: isChangeRateExceeding(changeRate, G12_CHANGE_RATE_THRESHOLD),
      reasonRequired: isChangeRateExceeding(changeRate, G12_CHANGE_RATE_THRESHOLD),
    }
  }

  const dataRows = computed(() => G12_ADJUDICATION_ITEMS.map(buildRow))
  const totalRow = computed(() => {
    const rows = dataRows.value
    const currentAudited = calcSubtotal(rows.map((r) => r.currentAudited))
    const priorAudited = calcSubtotal(rows.map((r) => r.priorAudited))
    const changeRate = calcChangeRate(priorAudited, currentAudited)
    return {
      rowKey: 'total', label: '合计',
      currentUnadjusted: calcSubtotal(rows.map((r) => r.currentUnadjusted)),
      currentAdjustment: calcSubtotal(rows.map((r) => r.currentAdjustment)),
      currentAudited, priorUnadjusted: calcSubtotal(rows.map((r) => r.priorUnadjusted)),
      priorAdjustment: calcSubtotal(rows.map((r) => r.priorAdjustment)), priorAudited,
      changeAmount: calcChangeAmount(currentAudited, priorAudited), changeRate,
      reasonAnalysis: '', indexRef: '',
      changeRateHighlight: isChangeRateExceeding(changeRate, G12_CHANGE_RATE_THRESHOLD),
      reasonRequired: false,
    }
  })

  const auditNoteIntro = computed(() => {
    const rate = totalRow.value.changeRate
    const changeAmt = totalRow.value.changeAmount
    if (rate === null) {
      return `本期净敞口套期收益审定数 ${totalRow.value.currentAudited.toLocaleString('zh-CN', { minimumFractionDigits: 2 })} 元（无上期可比数据）。`
    }
    const dir = rate >= 0 ? '增加' : '减少'
    const pct = `${Math.abs(rate * 100).toFixed(2)}%`
    const amt = changeAmt.toLocaleString('zh-CN', { minimumFractionDigits: 2 })
    return `本期净敞口套期收益较上期${dir}${pct}（变动额 ${amt} 元）。`
  })

  const auditMainReasonRequired = computed(() =>
    isChangeRateExceeding(totalRow.value.changeRate, G12_AUDIT_NOTE_REASON_THRESHOLD),
  )

  const variance = computed(() => totalRow.value.currentAudited - trialBalanceAmount.value)
  const hasVarianceHighlight = computed(() => Math.abs(variance.value) > 0.01)

  function updatePriorField(rowKey: string, field: 'priorUnadjusted' | 'priorAdjustment' | 'reasonAnalysis' | 'indexRef', value: unknown) {
    if (opts.isReadonly.value) return
    const entry = { ...(priorStore.value[rowKey] ?? {}) }
    if (field === 'reasonAnalysis' || field === 'indexRef') entry[field] = String(value ?? '')
    else entry[field] = parseNum(value)
    priorStore.value = { ...priorStore.value, [rowKey]: entry }
    opts.debouncedSave(ITEM_PRIOR, { remark: JSON.stringify(priorStore.value) })
  }

  function updateTrialBalance(v: number) { if (!opts.isReadonly.value) { tbStaged.clear(); trialBalanceAmount.value = v; opts.debouncedSave(ITEM_TB, { remark: String(v) }) } }
  function updateAuditNote(v: string) { if (!opts.isReadonly.value) { auditNote.value = v; opts.debouncedSave(ITEM_NOTE, { conclusion: v }) } }
  function updateAuditMainReason(v: string) { if (!opts.isReadonly.value) { auditMainReason.value = v; opts.debouncedSave(ITEM_MAIN_REASON, { conclusion: v }) } }
  function updateAuditCaseDesc(v: string) { if (!opts.isReadonly.value) { auditCaseDesc.value = v; opts.debouncedSave(ITEM_CASE_DESC, { conclusion: v }) } }
  function updateAuditConclusion(v: string) { if (!opts.isReadonly.value) { auditConclusion.value = v; opts.debouncedSave(ITEM_CONCLUSION, { conclusion: v }) } }

  async function loadTrialBalanceFromApi(showMessage = false) {
    const _year = _auditYearRef.value
    if (_year == null) return
    if (!opts.projectId.value) return
    tbLoading.value = true
    try {
      const { rows: list } = await fetchTrialBalanceRows(opts.projectId.value, { year: _year, accountPrefix: G12_ACCOUNT_CODE })
      // 本期发生额 = 试算表未审数（单边口径，与报表同）；原先读端点没有的借 / 贷字段算差额，恒 0
      const amount = tbSumUnder(list, G12_ACCOUNT_CODE, 'unadjusted_amount')
      if (amount != null) {
        // 打开页签取数只更新显示；点「从 TB 取数」才保存（spec page-4xx-and-open-without-write R2）
        if (showMessage) updateTrialBalance(amount)
        else {
          trialBalanceAmount.value = amount
          if (amount !== parseNum(opts.allResponses.value.get(ITEM_TB)?.remark)) tbStaged.mark()
        }
        if (showMessage) ElMessage.success('已从试算平衡表取数（6103）')
      } else if (showMessage) {
        ElMessage.warning('试算平衡表中未找到 6103 科目')
      }
    } catch {
      if (showMessage) ElMessage.error('试算平衡表取数失败')
    } finally {
      tbLoading.value = false
    }
  }

  /**
   * 通知下游（附注/跨模块刷新），**不写 TB**。
   * spec: tb-writeback-explicit-publish-gate Task 12 / Req 1。
   */
  function publishAdjudicated() {
    const amount = totalRow.value.currentAudited
    opts.debouncedSave('G12-1-adjudicated-amount', { conclusion: String(amount) })
    try {
      window.dispatchEvent(new CustomEvent('substantive:adjudicated', {
        detail: { accountCode: G12_ACCOUNT_CODE, adjudicatedAmount: amount },
      }))
    } catch { /* silent */ }
  }

  /**
   * 显式发布审定数到试算表（科目 6103 净敞口套期收益，**损益类发生额口径 occurrence**）。
   * spec: tb-writeback-explicit-publish-gate Task 12 / Req 2,6。
   * 保留原发布前守卫（试算差异 / 未填原因）→ 中文二次确认 →
   * `POST /workpapers/{wpId}/audit-determination/publish-to-tb`（amount_kind=occurrence）。
   * 成功后 publishAdjudicated（附注刷新）；取消/守卫不过 → 无副作用。
   */
  async function publishToTb(): Promise<void> {
    if (opts.isReadonly.value || publishing.value) return
    if (hasVarianceHighlight.value) {
      ElMessage.warning('审定合计与试算平衡表存在差异，请先核对')
      return
    }
    const missingReason = dataRows.value.filter((r) => r.reasonRequired && !r.reasonAnalysis.trim())
    if (missingReason.length) {
      ElMessage.warning(`变动率超 ${G12_CHANGE_RATE_THRESHOLD * 100}% 的项目须填写原因分析：${missingReason.map((r) => r.label).join('、')}`)
      return
    }
    if (auditMainReasonRequired.value && !auditMainReason.value.trim()) {
      ElMessage.warning(`变动率超 ${G12_AUDIT_NOTE_REASON_THRESHOLD * 100}% 时须填写主要变动原因`)
      return
    }
    try {
      await ElMessageBox.confirm(
        '发布后将把净敞口套期收益本期审定发生额（科目 6103，发生额口径）写入试算表'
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
          sheet_name: '审定表G12-1',
          writeback_rows: [
            { account_code: G12_ACCOUNT_CODE, audited_amount: amount, amount_kind: 'occurrence' },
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

  async function generateAiAnalysis(): Promise<void> {
    if (opts.isReadonly.value || !opts.wpId.value) return
    aiLoading.value = true
    try {
      const res = await api.post(
        `/api/workpapers/${opts.wpId.value}/g12/ai/adjudication-analysis`,
        { existingContent: auditNote.value, relatedContext: { totalAudited: totalRow.value.currentAudited } },
        { _silent: true } as any,
      )
      const content = res?.data?.data?.content ?? res?.data?.content ?? res?.content ?? ''
      if (content) { auditNote.value = content; opts.debouncedSave(ITEM_NOTE, { conclusion: content }) }
    } catch {
      const draft = `经审计，本期净敞口套期收益审定数为 ${totalRow.value.currentAudited.toLocaleString('zh-CN')} 元。${auditNoteIntro.value} 详见 G12-2 明细表及 G12-4 公允价值测试。`
      auditNote.value = auditNote.value ? `${auditNote.value}\n${draft}` : draft
      opts.debouncedSave(ITEM_NOTE, { conclusion: auditNote.value })
    } finally { aiLoading.value = false }
  }

  onMounted(() => { void loadTrialBalanceFromApi() })

  return {
    dataRows, totalRow, trialBalanceAmount, variance, hasVarianceHighlight,
    auditNote, auditMainReason, auditCaseDesc, auditConclusion,
    auditNoteIntro, auditMainReasonRequired,
    aiLoading, tbLoading, hedge,
    updatePriorField, updateTrialBalance,
    updateAuditNote, updateAuditMainReason, updateAuditCaseDesc, updateAuditConclusion,
    publishAdjudicated, publishToTb, publishing, generateAiAnalysis, loadTrialBalanceFromApi,
  }
}
