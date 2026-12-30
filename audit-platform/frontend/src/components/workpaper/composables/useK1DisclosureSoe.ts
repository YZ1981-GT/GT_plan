/**
 * useK1DisclosureSoe — 其他应收款附注披露（国有企业）
 *
 * 对齐 Excel「附注披露信息（国企）」+ note_template_soe §八、9：
 * 账龄 / 计提方法 / 单项明细 / 组合账龄 / ECL三阶段 / 转回核销 / 前五名 / 政府补助 / 转移
 *
 * 附注页离屏同步（spec note-pull-followup-closure R1）调同一套：`initialFillFromSources`（打开时的取数，不弹提示）
 * + `buildSyncPayloads`（同步载荷）；没有组件实例时不挂生命周期、不订阅审定事件。
 */
import { ref, computed, watch, onMounted, onBeforeUnmount, getCurrentInstance, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { useAgingConfig } from '@/composables/useAgingConfig'
import {
  K1_SOE_DISC_NOTE_KEY,
  K1_SOE_DISC_STORAGE_KEY,
  autoFillSoeFromK1Sources,
  calcAgingTieOut,
  calcIndividualSplitTieOut,
  calcMethodTieOut,
  calcBalanceStageTieOut,
  calcPortfolioSplitTieOut,
  calcTop5ProportionCheck,
  emptyK1SoePayload,
  parseK1SoePayload,
  recomputeMethodRows,
  recomputeOtherPortfolioRows,
  serializeK1SoePayload,
  summarizeContinuedInvolvement,
  type K1ContinuedInvolvementRow,
  type K1GovGrantRow,
  type K1IndividualDetailRow,
  type K1MethodDisclosureRow,
  type K1OtherPortfolioRow,
  type K1PortfolioAgingRow,
  type K1ReversalDisclosureRow,
  type K1SoeDisclosurePayloadV2,
  type K1Top5DisclosureRow,
  type K1TransferRow,
  type K1WriteoffDisclosureRow,
  calcSummaryTieOut,
  readAdjudicationTotals,
  readK1SummaryFigures,
} from './k1DisclosureModel'
import { buildK1SoeSyncPayloads, type K1SyncFromWorkpaperPayload } from './k1DisclosureSyncPayload'
import {
  K1_ACCOUNT_CODE,
  K1_NOTE_SECTION,
  isK1DisclosureApplicable,
  resolveK1NoteSectionTarget,
} from './k1NoteSectionMap'
import type { K1StageMovementRow } from './useK1BadDebt'
import { handleDisclosureSyncError } from './disclosureSyncError'
import { roundCents } from '@/utils/decimal'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'
import { k1DisclosureAmountSignature } from './useK1DisclosureListed'

function uid(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}

export function useK1DisclosureSoe(opts: {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, any>>
  isReadonly: Ref<boolean>
  onSave?: (itemId: string, value: unknown) => void
  /** Ref 或 getter（Tab 传 `() => props.applicableStandards`）；原只读 `.value`，传 getter 时恒为 undefined */
  applicableStandards?: Ref<readonly string[] | null | undefined> | (() => readonly string[] | null | undefined)
}) {
  const { wpId, projectId, allResponses, isReadonly, onSave } = opts
  const agingConfig = useAgingConfig(projectId, 'K1')
  const isSyncing = ref(false)
  const lastSyncHint = ref('')
  const noteText = ref('')

  const payload = ref<K1SoeDisclosurePayloadV2>(emptyK1SoePayload())
  /** 打开时从源底稿取的数只进了内存：标题栏提示，点「保存带入的数据」或切在线编辑前整份保存（R4.4） */
  const staged = useStagedPrefill({
    wpId: () => wpId.value,
    label: 'K1 附注（国企）',
    flush: () => persistPayload(),
  })

  const noteTarget = computed(() => resolveK1NoteSectionTarget('soe'))
  const isApplicable = computed(() => isK1DisclosureApplicable('soe', _standards()))
  const adjudication = computed(() => readAdjudicationTotals(allResponses.value))

  const agingRows = computed(() => payload.value.agingRows)
  const methodRows = computed(() => payload.value.methodRows)
  const individualDetailRows = computed(() => payload.value.individualDetailRows)
  const portfolioAgingRows = computed(() => payload.value.portfolioAgingRows)
  const otherPortfolioRows = computed(() => payload.value.otherPortfolioRows)
  const continuedInvolvementRows = computed(() => payload.value.continuedInvolvementRows)
  const continuedInvolvementTotals = computed(() =>
    summarizeContinuedInvolvement(payload.value.continuedInvolvementRows),
  )
  const stageMovements = computed(() => payload.value.stageMovements)
  const balanceStageMovements = computed(() => payload.value.balanceStageMovements)
  const top5Rows = computed(() => payload.value.top5Rows)
  const reversalRows = computed(() => payload.value.reversalRows)
  const writeoffDetailRows = computed(() => payload.value.writeoffDetailRows)
  const govGrantRows = computed(() => payload.value.govGrantRows)
  const transferRows = computed(() => payload.value.transferRows)

  /**
   * @formula 账龄披露合计 vs K1-1 应收原值审定
   * @name 账龄勾稽
   * @category logic_check
   * @sheet 附注国企
   * @id note.aging-tie-out-2
   * @order 10
   * @source （agingTieOut、calcAgingTieOut）
   */
  const agingTieOut = computed(() =>
    calcAgingTieOut(payload.value.agingRows, adjudication.value.receivableEnd),
  )
  /**
   * @formula 计提方法披露合计 vs K1-1 应收原值审定
   * @name 计提方法勾稽
   * @category logic_check
   * @sheet 附注国企
   * @id note.method-tie-out
   * @order 20
   * @source （methodTieOut、calcMethodTieOut）
   */
  const methodTieOut = computed(() =>
    calcMethodTieOut(payload.value.methodRows, adjudication.value.receivableEnd),
  )
  /**
   * @formula 余额三阶段合计 vs K1-1 应收原值审定
   * @name 余额三阶段勾稽
   * @category logic_check
   * @sheet 附注国企
   * @id note.balance-stage-tie-out
   * @order 30
   * @source （balanceStageTieOut、calcBalanceStageTieOut）
   */
  const balanceStageTieOut = computed(() =>
    calcBalanceStageTieOut(payload.value.balanceStageMovements, adjudication.value.receivableEnd),
  )
  /** F8-48：汇总表三明细行之和 = 合计行 */
  const summaryFigures = computed(() => readK1SummaryFigures(allResponses.value))
  const summaryTieOut = computed(() => calcSummaryTieOut(summaryFigures.value))

  const eclClosingTotal = computed(() => {
    const closing = payload.value.stageMovements.find((r) => r.key === 'closing')
    if (!closing) return 0
    return (closing.stage1 || 0) + (closing.stage2 || 0) + (closing.stage3 || 0)
  })

  /**
   * @formula 账龄坏账准备 vs ECL 三阶段期末合计
   * @name 减值勾稽
   * @category logic_check
   * @sheet 附注国企
   * @id note.provision-tie-out-2
   * @order 40
   * @source （provisionTieOut）
   */
  const provisionTieOut = computed(() => {
    const agingProv = payload.value.agingRows.find((r) => r.kind === 'provision')?.endAmount ?? 0
    const diff = roundCents(agingProv - eclClosingTotal.value)
    return { agingProvision: agingProv, eclClosing: eclClosingTotal.value, diff, matched: Math.abs(diff) < 0.01 }
  })

  /** T9：单项明细合计 = 方法表「单项计提」行 */
  const individualTieOut = computed(() =>
    calcIndividualSplitTieOut(payload.value.individualDetailRows, payload.value.methodRows),
  )
  /** T10：账龄组合坏账 + 其他组合坏账 = 方法表「组合计提」行坏账 */
  const portfolioSplitTieOut = computed(() =>
    calcPortfolioSplitTieOut(
      payload.value.portfolioAgingRows,
      payload.value.otherPortfolioRows,
      payload.value.methodRows,
    ),
  )
  /** T12：前五名占比合计 ≤ 100% */
  const top5Check = computed(() => calcTop5ProportionCheck(payload.value.top5Rows))

  function _standards(): readonly string[] | null | undefined {
    const s = opts.applicableStandards
    if (!s) return undefined
    return typeof s === 'function' ? s() : s.value
  }

  function persistPayload(): void {
    if (isReadonly.value) return
    staged.clear()
    onSave?.(K1_SOE_DISC_STORAGE_KEY, serializeK1SoePayload(payload.value))
  }

  function persistNote(): void {
    if (isReadonly.value) return
    onSave?.(K1_SOE_DISC_NOTE_KEY, noteText.value)
    try {
      window.dispatchEvent(
        new CustomEvent('disclosure:note-text-updated', {
          detail: {
            wpCode: 'K1',
            accountCode: K1_ACCOUNT_CODE,
            section: 'soe',
            projectId: projectId.value,
            sectionIds: [K1_NOTE_SECTION.soe],
            text: noteText.value,
          },
        }),
      )
    } catch { /* silent */ }
  }

  function loadPersisted(): void {
    const raw = allResponses.value.get(K1_SOE_DISC_STORAGE_KEY)?.remark
      ?? allResponses.value.get(K1_SOE_DISC_STORAGE_KEY)?.value
    payload.value = parseK1SoePayload(raw, agingConfig.segments.value, allResponses.value)
    const note = allResponses.value.get(K1_SOE_DISC_NOTE_KEY)?.remark
    if (note != null) noteText.value = String(note)
  }

  watch(
    () => allResponses.value.get(K1_SOE_DISC_STORAGE_KEY)?.remark,
    () => loadPersisted(),
    { immediate: true },
  )

  /**
   * 从源底稿取数（不弹提示）；只读且非强制时不取，返回是否取了。
   * persist=false：打开页签时只改内存，第一次编辑整份保存（spec page-4xx-and-open-without-write R2）
   */
  function fillFromSources(force = false, persist = true): boolean {
    if (isReadonly.value && !force) return false
    const before = persist ? '' : k1DisclosureAmountSignature(payload.value)
    payload.value = autoFillSoeFromK1Sources(
      { ...payload.value },
      allResponses.value,
      agingConfig.segments.value,
      { force },
    )
    lastSyncHint.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    if (persist) persistPayload()
    else if (k1DisclosureAmountSignature(payload.value) !== before) staged.mark()
    return true
  }

  function notifyRefreshed(force: boolean): void {
    ElMessage.success(force ? '已强制从源底稿覆盖取数' : '已从 K1-1/K1-2/K1-3/K1-7/K1-9 同步取数')
  }

  /**
   * @formula 从 K1-1/K1-2/K1-3/K1-7/K1-9 同步
   * @name 自动取数
   * @category 取数
   * @sheet 附注国企
   * @id note.refresh-from-sources-2
   * @order 60
   * @source （refreshFromSources、autoFillSoeFromK1Sources）
   */
  function refreshFromSources(force = false): void {
    if (fillFromSources(force)) notifyRefreshed(force)
  }

  /** 打开时的初始化（不弹提示）：本底稿还没有已存披露数据 ⇒ 强制从源底稿取数。返回是否取了（Tab 据此提示） */
  function initialFillFromSources(): boolean {
    if (allResponses.value.get(K1_SOE_DISC_STORAGE_KEY)?.remark) return false
    return fillFromSources(true, false)
  }

  function recalcAgingDerived(): void {
    const dataRows = payload.value.agingRows.filter((r) => r.kind === 'data')
    const subtotalEnd = dataRows.reduce((s, r) => s + r.endAmount, 0)
    const subtotalPrior = dataRows.reduce((s, r) => s + r.priorAmount, 0)
    const prov = payload.value.agingRows.find((r) => r.kind === 'provision')
    const provEnd = prov?.endAmount ?? 0
    const provPrior = prov?.priorAmount ?? 0
    payload.value.agingRows = payload.value.agingRows.map((r) => {
      if (r.kind === 'subtotal') return { ...r, endAmount: subtotalEnd, priorAmount: subtotalPrior }
      if (r.kind === 'total') {
        return { ...r, endAmount: subtotalEnd - provEnd, priorAmount: subtotalPrior - provPrior }
      }
      return r
    })
  }

  function updateAgingRow(rowId: string, field: 'endAmount' | 'priorAmount', value: number): void {
    if (isReadonly.value) return
    payload.value.agingRows = payload.value.agingRows.map((r) => {
      if (r.rowId !== rowId || !r.editable) return r
      return { ...r, [field]: value, autoFilled: false }
    })
    recalcAgingDerived()
    persistPayload()
  }

  function updateMethodRow(
    rowKey: K1MethodDisclosureRow['rowKey'],
    field: keyof Pick<K1MethodDisclosureRow, 'endBalance' | 'endProvision' | 'priorBalance' | 'priorProvision'>,
    value: number,
  ): void {
    if (isReadonly.value) return
    payload.value.methodRows = recomputeMethodRows(
      payload.value.methodRows.map((r) =>
        r.rowKey === rowKey && r.editable ? { ...r, [field]: value, autoFilled: false } : r,
      ),
    )
    persistPayload()
  }

  /**
   * @formula 单项减值准备 ÷ 单项余额
   * @name 单项减值率
   * @category 计算
   * @sheet 附注国企
   * @id note.update-individual-row
   * @order 50
   * @source （updateIndividualRow、eclRate）
   */
  function updateIndividualRow(
    rowId: string,
    field: keyof Pick<K1IndividualDetailRow, 'debtorName' | 'balance' | 'provision' | 'reason'>,
    value: string | number,
  ): void {
    if (isReadonly.value) return
    payload.value.individualDetailRows = payload.value.individualDetailRows.map((r) => {
      if (r.rowId !== rowId) return r
      const next = { ...r, [field]: value, autoFilled: false }
      next.eclRate = next.balance > 0 ? roundCents((next.provision / next.balance) * 100) : null
      return next
    })
    persistPayload()
  }

  function updatePortfolioRow(
    rowId: string,
    field: keyof Pick<K1PortfolioAgingRow, 'endBalance' | 'endProvision' | 'priorBalance' | 'priorProvision'>,
    value: number,
  ): void {
    if (isReadonly.value) return
    payload.value.portfolioAgingRows = payload.value.portfolioAgingRows.map((r) =>
      r.rowId === rowId && r.editable ? { ...r, [field]: value, autoFilled: false } : r,
    )
    persistPayload()
  }

  // ─── 其他组合（源模板 R56-R61 / 附注「采用余额百分比法或其他组合方法…」）────
  function addOtherPortfolioRow(label: string): void {
    if (isReadonly.value) return
    payload.value.otherPortfolioRows.push({
      rowId: uid('oport'),
      label,
      endBalance: 0,
      endRatePct: null,
      endProvision: 0,
      priorBalance: 0,
      priorRatePct: null,
      priorProvision: 0,
      editable: true,
    })
    persistPayload()
  }

  function updateOtherPortfolioRow(
    rowId: string,
    field: keyof Pick<K1OtherPortfolioRow,
      'label' | 'endBalance' | 'endRatePct' | 'endProvision' | 'priorBalance' | 'priorRatePct' | 'priorProvision'>,
    value: string | number | null,
  ): void {
    if (isReadonly.value) return
    payload.value.otherPortfolioRows = recomputeOtherPortfolioRows(
      payload.value.otherPortfolioRows.map((r) =>
        r.rowId === rowId ? { ...r, [field]: value } : r,
      ),
    )
    persistPayload()
  }

  function removeOtherPortfolioRow(rowId: string): void {
    if (isReadonly.value) return
    payload.value.otherPortfolioRows = payload.value.otherPortfolioRows.filter((r) => r.rowId !== rowId)
    persistPayload()
  }

  function updateTop5Row(
    rowId: string,
    field: keyof Pick<K1Top5DisclosureRow, 'unitName' | 'nature' | 'endBalance' | 'aging' | 'provision'>,
    value: string | number,
  ): void {
    if (isReadonly.value) return
    payload.value.top5Rows = payload.value.top5Rows.map((r) =>
      r.rowId === rowId ? { ...r, [field]: value, autoFilled: false } : r,
    )
    recalcTop5Proportions()
    persistPayload()
  }

  /** 占比分母：其他应收款项账面余额合计（账龄小计），无值时退回前五名合计 */
  function recalcTop5Proportions(): void {
    const subtotal = payload.value.agingRows.find((r) => r.kind === 'subtotal')?.endAmount ?? 0
    const fallback = payload.value.top5Rows.reduce((s, r) => s + (r.endBalance || 0), 0)
    const base = subtotal || fallback || 1
    payload.value.top5Rows = payload.value.top5Rows.map((r) => ({
      ...r,
      proportionPct: roundCents((r.endBalance / base) * 100),
    }))
  }

  function addTop5Row(): void {
    if (isReadonly.value) return
    payload.value.top5Rows.push({
      rowId: uid('top5'),
      unitName: '',
      nature: '',
      endBalance: 0,
      aging: '',
      proportionPct: 0,
      provision: 0,
    })
    persistPayload()
  }

  function removeTop5Row(rowId: string): void {
    if (isReadonly.value) return
    payload.value.top5Rows = payload.value.top5Rows.filter((r) => r.rowId !== rowId)
    recalcTop5Proportions()
    persistPayload()
  }

  function updateReversalRow(
    rowId: string,
    field: keyof Pick<K1ReversalDisclosureRow,
      'unitName' | 'reason' | 'method' | 'basis' | 'amount' | 'cumulativeProvision'>,
    value: string | number,
  ): void {
    if (isReadonly.value) return
    payload.value.reversalRows = payload.value.reversalRows.map((r) =>
      r.rowId === rowId ? { ...r, [field]: value } : r,
    )
    persistPayload()
  }

  function addReversalRow(): void {
    if (isReadonly.value) return
    payload.value.reversalRows.push({
      rowId: uid('rev'),
      unitName: '',
      reason: '',
      method: '',
      basis: '',
      amount: 0,
      cumulativeProvision: 0,
    })
    persistPayload()
  }

  function removeReversalRow(rowId: string): void {
    if (isReadonly.value) return
    payload.value.reversalRows = payload.value.reversalRows.filter((r) => r.rowId !== rowId)
    persistPayload()
  }

  function updateWriteoffRow(
    rowId: string,
    field: keyof Pick<K1WriteoffDisclosureRow, 'unitName' | 'nature' | 'amount' | 'reason' | 'procedure' | 'relatedParty'>,
    value: string | number,
  ): void {
    if (isReadonly.value) return
    payload.value.writeoffDetailRows = payload.value.writeoffDetailRows.map((r) =>
      r.rowId === rowId ? { ...r, [field]: value } : r,
    )
    payload.value.writeoffSummaryAmount = payload.value.writeoffDetailRows.reduce((s, r) => s + r.amount, 0)
    persistPayload()
  }

  function addWriteoffRow(): void {
    if (isReadonly.value) return
    payload.value.writeoffDetailRows.push({
      rowId: uid('wof'),
      unitName: '',
      nature: '',
      amount: 0,
      reason: '',
      procedure: '',
      relatedParty: '',
    })
    persistPayload()
  }

  function removeWriteoffRow(rowId: string): void {
    if (isReadonly.value) return
    payload.value.writeoffDetailRows = payload.value.writeoffDetailRows.filter((r) => r.rowId !== rowId)
    payload.value.writeoffSummaryAmount = payload.value.writeoffDetailRows.reduce((s, r) => s + r.amount, 0)
    persistPayload()
  }

  function updateGovGrantRow(
    rowId: string,
    field: keyof Pick<K1GovGrantRow, 'unitName' | 'projectName' | 'endBalance' | 'aging' | 'expectedCollection'>,
    value: string | number,
  ): void {
    if (isReadonly.value) return
    payload.value.govGrantRows = payload.value.govGrantRows.map((r) =>
      r.rowId === rowId ? { ...r, [field]: value } : r,
    )
    persistPayload()
  }

  function addGovGrantRow(): void {
    if (isReadonly.value) return
    payload.value.govGrantRows.push({
      rowId: uid('gov'),
      unitName: '',
      projectName: '',
      endBalance: 0,
      aging: '',
      expectedCollection: '',
    })
    persistPayload()
  }

  function removeGovGrantRow(rowId: string): void {
    if (isReadonly.value) return
    payload.value.govGrantRows = payload.value.govGrantRows.filter((r) => r.rowId !== rowId)
    persistPayload()
  }

  /** 国企源模板 R111 转移表列为「债务人名称 | 终止确认金额 | 利得或损失」，无「转移方式」列 */
  function updateTransferRow(
    rowId: string,
    field: keyof Pick<K1TransferRow, 'item' | 'derecognizedAmount' | 'gainLoss'>,
    value: string | number,
  ): void {
    if (isReadonly.value) return
    payload.value.transferRows = payload.value.transferRows.map((r) =>
      r.rowId === rowId ? { ...r, [field]: value } : r,
    )
    persistPayload()
  }

  function addTransferRow(): void {
    if (isReadonly.value) return
    payload.value.transferRows.push({
      rowId: uid('tr'),
      item: '',
      method: '',
      derecognizedAmount: 0,
      gainLoss: 0,
    })
    persistPayload()
  }

  function removeTransferRow(rowId: string): void {
    if (isReadonly.value) return
    payload.value.transferRows = payload.value.transferRows.filter((r) => r.rowId !== rowId)
    persistPayload()
  }

  // ─── 继续涉入（源模板 R117-R123：资产：/资产小计/负债：/负债小计）──────────
  function addContinuedInvolvementRow(side: 'asset' | 'liability'): void {
    if (isReadonly.value) return
    payload.value.continuedInvolvementRows.push({ rowId: uid('ci'), side, item: '', amount: 0 })
    persistPayload()
  }

  function updateContinuedInvolvementRow(
    rowId: string,
    field: keyof Pick<K1ContinuedInvolvementRow, 'item' | 'amount'>,
    value: string | number,
  ): void {
    if (isReadonly.value) return
    payload.value.continuedInvolvementRows = payload.value.continuedInvolvementRows.map((r) =>
      r.rowId === rowId ? { ...r, [field]: value } : r,
    )
    persistPayload()
  }

  function removeContinuedInvolvementRow(rowId: string): void {
    if (isReadonly.value) return
    payload.value.continuedInvolvementRows = payload.value.continuedInvolvementRows.filter(
      (r) => r.rowId !== rowId,
    )
    persistPayload()
  }

  function updateNoteSection(key: string, text: string): void {
    payload.value.notes = { ...payload.value.notes, [key]: text }
    persistPayload()
  }

  function noteSection(key: string): string {
    return payload.value.notes?.[key] ?? ''
  }

  function getSyncSnapshot(): K1SoeDisclosurePayloadV2 {
    return JSON.parse(serializeK1SoePayload(payload.value))
  }

  /** 同步载荷（快照 + 国企 builder；口径不适用回空）。Tab 的同步与附注页离屏同步共用 */
  function buildSyncPayloads(): K1SyncFromWorkpaperPayload[] {
    return buildK1SoeSyncPayloads(
      wpId.value,
      _standards(),
      getSyncSnapshot(),
      noteText.value,
      readK1SummaryFigures(allResponses.value),
    )
  }

  /**
   * @formula 披露表数据 sync-from-workpaper 至附注
   * @name 同步至附注模块
   * @category 取数
   * @sheet 附注国企
   * @id note.sync-to-notes-2
   * @order 70
   * @source （syncToNotes、buildK1SoeSyncPayloads）
   */
  async function syncToNotes(): Promise<void> {
    if (isSyncing.value || !projectId.value || isReadonly.value) return
    const payloads = buildSyncPayloads()
    if (!payloads.length) {
      ElMessage.warning('当前项目准则不适用国企附注同步')
      return
    }
    isSyncing.value = true
    try {
      let rows = 0
      for (const p of payloads) {
        const result: any = await api.post(
          `/api/projects/${projectId.value}/disclosure-notes/sync-from-workpaper`,
          p,
        )
        const data = result?.data ?? result
        rows += Number(data?.rows_synced ?? 0)
      }
      ElMessage.success(`已同步 ${rows} 行到附注模块「${noteTarget.value.sectionId} 其他应收款」`)
    } catch (err) {
      handleDisclosureSyncError(err)
    } finally {
      isSyncing.value = false
    }
  }

  function handleAdjudicated(e: Event): void {
    const d = (e as CustomEvent<{ accountCode?: string; wpCode?: string }>).detail
    if (d?.accountCode !== K1_ACCOUNT_CODE && d?.wpCode !== 'K1') return
    refreshFromSources(false)
  }

  // 离屏同步在 effectScope 里调用（没有组件实例）：不挂生命周期、不订阅审定事件
  if (getCurrentInstance()) {
    onMounted(() => {
      window.addEventListener('substantive:adjudicated', handleAdjudicated)
      if (initialFillFromSources()) notifyRefreshed(true)
    })

    onBeforeUnmount(() => {
      window.removeEventListener('substantive:adjudicated', handleAdjudicated)
    })
  }

  return {
    agingConfig,
    noteTarget,
    isApplicable,
    isSyncing,
    lastSyncHint,
    noteText,
    persistNote,
    adjudication,
    agingRows,
    methodRows,
    individualDetailRows,
    portfolioAgingRows,
    otherPortfolioRows,
    continuedInvolvementRows,
    continuedInvolvementTotals,
    stageMovements,
    balanceStageMovements,
    top5Rows,
    reversalRows,
    writeoffDetailRows,
    govGrantRows,
    transferRows,
    agingTieOut,
    methodTieOut,
    balanceStageTieOut,
    summaryFigures,
    summaryTieOut,
    provisionTieOut,
    individualTieOut,
    portfolioSplitTieOut,
    top5Check,
    refreshFromSources,
    initialFillFromSources,
    updateAgingRow,
    updateMethodRow,
    updateIndividualRow,
    updatePortfolioRow,
    addOtherPortfolioRow,
    updateOtherPortfolioRow,
    removeOtherPortfolioRow,
    updateTop5Row,
    addTop5Row,
    removeTop5Row,
    updateReversalRow,
    addReversalRow,
    removeReversalRow,
    updateWriteoffRow,
    addWriteoffRow,
    removeWriteoffRow,
    updateGovGrantRow,
    addGovGrantRow,
    removeGovGrantRow,
    updateTransferRow,
    addTransferRow,
    removeTransferRow,
    addContinuedInvolvementRow,
    updateContinuedInvolvementRow,
    removeContinuedInvolvementRow,
    updateNoteSection,
    noteSection,
    buildSyncPayloads,
    syncToNotes,
    payload,
  }
}

export type { K1StageMovementRow }
