import { fetchTrialBalanceRows, tbSumUnder } from '@/services/trialBalanceRows'
import { useWorkpaperAuditYear } from './workpaperAuditYear'
/**
 * useG5Adjudication ??G5-1 ???????? Excel ????
 *
 * ???????????/??/??/????/?????
 *       ??????????
 *       ??????= ????????????????
 *       ?????? / ????
 * ??????= ?? + ???? + ??????|???|>30% ??????
 */
import { ref, computed, watch, onMounted, onUnmounted, isRef, type Ref } from 'vue'
import {
  parseNum,
  calcAdjustedAmount,
  calcNetValue,
  calcChangeRate,
} from '@/composables/useG5FormulaEngine'
import {
  G5_ACCOUNT_CODE,
  G5_CHANGE_RATE_THRESHOLD,
  G5_ADJUDICATION_ITEMS,
  G5_ADJ_WRITEBACK_ROW_KEY,
  leafKeysForSection,
  parseG5AdjStore,
  applyG5AdjustmentWriteback,
  type G5AdjRowDef,
  type G5AdjRowStore,
  type G5AdjRowKind,
} from './g5AdjudicationItems'
import { readCanonicalRaw } from './g5StorageContract'
import { api } from '@/services/apiProxy'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { ChecklistResponse } from './useF1FormData'

export { G5_ACCOUNT_CODE, G5_CHANGE_RATE_THRESHOLD, G5_ADJ_WRITEBACK_ROW_KEY }

const STORAGE_KEY = 'G5-1-rows'

export interface G5AdjudicationRow {
  rowKey: string
  id: string
  item: string
  label: string
  kind: G5AdjRowKind
  section?: string
  methodKey?: string
  indent: number
  editable: boolean
  isDerived: boolean
  openingUnadjusted: number
  openingAJE: number
  openingRJE: number
  openingAdjusted: number
  closingUnadjusted: number
  closingAJE: number
  closingRJE: number
  closingAdjusted: number
  changeAmount: number
  changeRate: number | null
  reasonAnalysis: string
  reasonRequired: boolean
}

function emptyAmounts() {
  return {
    openingUnadjusted: 0,
    openingAJE: 0,
    openingRJE: 0,
    closingUnadjusted: 0,
    closingAJE: 0,
    closingRJE: 0,
    reasonAnalysis: '',
  }
}

/**
 * @formula 期末审定 − 期初审定；变动率 = 变动额 ÷ 期初审定（期初=0 不计算）
 * @name 变动额 / 变动率
 * @category 计算
 * @sheet G5-1
 * @id g5-1.change-amount
 * @order 20
 * @source 审定行派生列（withDerived）
 */
function withDerived(
  def: G5AdjRowDef,
  amounts: ReturnType<typeof emptyAmounts> & {
    openingAdjusted?: number
    closingAdjusted?: number
  },
): G5AdjudicationRow {
  const openingAdjusted =
    amounts.openingAdjusted
    ?? calcAdjustedAmount(amounts.openingUnadjusted, amounts.openingAJE, amounts.openingRJE)
  const closingAdjusted =
    amounts.closingAdjusted
    ?? calcAdjustedAmount(amounts.closingUnadjusted, amounts.closingAJE, amounts.closingRJE)
  const changeAmount = closingAdjusted - openingAdjusted
  const changeRate = calcChangeRate(openingAdjusted, closingAdjusted)
  const reasonRequired =
    changeRate !== null && Math.abs(changeRate) > G5_CHANGE_RATE_THRESHOLD
  const editable = !!def.editable
  return {
    rowKey: def.rowKey,
    id: def.rowKey,
    item: def.label,
    label: def.label,
    kind: def.kind,
    section: def.section,
    methodKey: def.methodKey,
    indent: def.indent ?? 0,
    editable,
    isDerived: !editable,
    openingUnadjusted: amounts.openingUnadjusted,
    openingAJE: amounts.openingAJE,
    openingRJE: amounts.openingRJE,
    openingAdjusted,
    closingUnadjusted: amounts.closingUnadjusted,
    closingAJE: amounts.closingAJE,
    closingRJE: amounts.closingRJE,
    closingAdjusted,
    changeAmount,
    changeRate,
    reasonAnalysis: amounts.reasonAnalysis || '',
    reasonRequired,
  }
}

function sumFields(
  map: Map<string, G5AdjudicationRow>,
  keys: string[],
  field:
    | 'openingUnadjusted'
    | 'openingAJE'
    | 'openingRJE'
    | 'openingAdjusted'
    | 'closingUnadjusted'
    | 'closingAJE'
    | 'closingRJE'
    | 'closingAdjusted',
): number {
  return keys.reduce((s, k) => s + parseNum(map.get(k)?.[field]), 0)
}

/** ???? UI?? store ??????*/
export function buildG5AdjudicationRows(
  store: G5AdjRowStore,
  tbClosing = 0,
): G5AdjudicationRow[] {
  const byKey = new Map<string, G5AdjudicationRow>()

  for (const def of G5_ADJUDICATION_ITEMS) {
    if (def.kind === 'section_header' || def.kind === 'group_header') {
      byKey.set(def.rowKey, withDerived(def, emptyAmounts()))
      continue
    }

    if (def.kind === 'leaf' || def.kind === 'deduction' || def.kind === 'tb_amount') {
      const saved = store[def.rowKey] || {}
      byKey.set(
        def.rowKey,
        withDerived(def, {
          openingUnadjusted: parseNum(saved.openingUnadjusted),
          openingAJE: parseNum(saved.openingAJE),
          openingRJE: parseNum(saved.openingRJE),
          closingUnadjusted: parseNum(saved.closingUnadjusted),
          closingAJE: parseNum(saved.closingAJE),
          closingRJE: parseNum(saved.closingRJE),
          reasonAnalysis: String(saved.reasonAnalysis ?? ''),
        }),
      )
      continue
    }

    // placeholder??????
    byKey.set(def.rowKey, withDerived(def, emptyAmounts()))
  }

  // ?? = ?? + ????
  for (const section of ['gross', 'provision'] as const) {
    const keys = leafKeysForSection(section)
    const sub = byKey.get(`${section}__subtotal`)
    if (sub) {
      byKey.set(
        `${section}__subtotal`,
        withDerived(
          G5_ADJUDICATION_ITEMS.find((d) => d.rowKey === `${section}__subtotal`)!,
          {
            ...emptyAmounts(),
            openingUnadjusted: sumFields(byKey, keys, 'openingUnadjusted'),
            openingAJE: sumFields(byKey, keys, 'openingAJE'),
            openingRJE: sumFields(byKey, keys, 'openingRJE'),
            closingUnadjusted: sumFields(byKey, keys, 'closingUnadjusted'),
            closingAJE: sumFields(byKey, keys, 'closingAJE'),
            closingRJE: sumFields(byKey, keys, 'closingRJE'),
          },
        ),
      )
    }

    // ?????= ?? ?????
    const subtotal = byKey.get(`${section}__subtotal`)
    const oneYear = byKey.get(`${section}-one-year`)
    const reportableDef = G5_ADJUDICATION_ITEMS.find((d) => d.rowKey === `${section}-reportable`)!
    byKey.set(
      `${section}-reportable`,
      withDerived(reportableDef, {
        ...emptyAmounts(),
        openingAdjusted: parseNum(subtotal?.openingAdjusted) - parseNum(oneYear?.openingAdjusted),
        closingAdjusted: parseNum(subtotal?.closingAdjusted) - parseNum(oneYear?.closingAdjusted),
        openingUnadjusted: parseNum(subtotal?.openingAdjusted) - parseNum(oneYear?.openingAdjusted),
        closingUnadjusted: parseNum(subtotal?.closingAdjusted) - parseNum(oneYear?.closingAdjusted),
      }),
    )
  }

  // ??????= ????????????????
  const grossR = byKey.get('gross-reportable')
  const provR = byKey.get('provision-reportable')
  const netDef = G5_ADJUDICATION_ITEMS.find((d) => d.rowKey === 'net__row')!
  byKey.set(
    'net__row',
    withDerived(netDef, {
      ...emptyAmounts(),
      openingAdjusted: calcNetValue(grossR?.openingAdjusted, provR?.openingAdjusted),
      closingAdjusted: calcNetValue(grossR?.closingAdjusted, provR?.closingAdjusted),
      openingUnadjusted: calcNetValue(grossR?.openingAdjusted, provR?.openingAdjusted),
      closingUnadjusted: calcNetValue(grossR?.closingAdjusted, provR?.closingAdjusted),
    }),
  )

  // ???? store ???????tbClosing
  const tbDef = G5_ADJUDICATION_ITEMS.find((d) => d.rowKey === 'tb-amount')!
  const tbSaved = store['tb-amount'] || {}
  const tbClosingAmt = tbSaved.closingUnadjusted != null
    ? parseNum(tbSaved.closingUnadjusted)
    : tbClosing
  byKey.set(
    'tb-amount',
    withDerived(tbDef, {
      ...emptyAmounts(),
      openingUnadjusted: parseNum(tbSaved.openingUnadjusted),
      closingUnadjusted: tbClosingAmt,
      // ????????????????????
      openingAdjusted: parseNum(tbSaved.openingUnadjusted),
      closingAdjusted: tbClosingAmt,
    }),
  )

  const net = byKey.get('net__row')
  const tb = byKey.get('tb-amount')
  const diffDef = G5_ADJUDICATION_ITEMS.find((d) => d.rowKey === 'tb-diff')!
  byKey.set(
    'tb-diff',
    withDerived(diffDef, {
      ...emptyAmounts(),
      openingAdjusted: parseNum(net?.openingAdjusted) - parseNum(tb?.openingAdjusted),
      closingAdjusted: parseNum(net?.closingAdjusted) - parseNum(tb?.closingAdjusted),
      openingUnadjusted: parseNum(net?.openingAdjusted) - parseNum(tb?.openingAdjusted),
      closingUnadjusted: parseNum(net?.closingAdjusted) - parseNum(tb?.closingAdjusted),
    }),
  )

  return G5_ADJUDICATION_ITEMS.map((d) => byKey.get(d.rowKey)!).filter(Boolean)
}

export function useG5Adjudication(opts: {
  wpId: any
  projectId: any
  htmlData: any
  isReadonly: any
  allResponses?: Ref<Map<string, ChecklistResponse>>
  debouncedSave?: (itemId: string, data: Partial<ChecklistResponse>) => void
}) {
  const _auditYearRef = useWorkpaperAuditYear()
  const store = ref<G5AdjRowStore>({})
  const tbValues = ref<{ opening: number; closing: number }>({ opening: 0, closing: 0 })
  let suppressPersist = false

  // spec: tb-writeback-explicit-publish-gate Task 12（bugfix）：原 `!!opts.isReadonly?.value || !!opts.isReadonly`
  // 在 opts.isReadonly 为 Ref 时，`!!opts.isReadonly`（ref 对象恒真）使 isReadonly 恒为 true，
  // 导致「发布到试算表」按钮永久禁用、publishToTb 早退（发布门对 G5 形同虚设）。改用 isRef 正确解包
  // Ref / 兼容裸布尔。
  const isReadonly = computed(() =>
    isRef(opts.isReadonly) ? !!opts.isReadonly.value : !!opts.isReadonly,
  )
  const publishing = ref(false)

  const rows = computed(() => buildG5AdjudicationRows(store.value, tbValues.value.closing))

  const variance = computed(() => {
    const diff = rows.value.find((r) => r.rowKey === 'tb-diff')
    return diff?.closingAdjusted ?? 0
  })

  const adjudicatedAmount = computed(() => {
    const net = rows.value.find((r) => r.rowKey === 'net__row')
    return net?.closingAdjusted ?? 0
  })

  function serialize(): string {
    // ?? keyed store????G2-1????IE keyed_by round-trip
    return JSON.stringify(store.value)
  }

  function persist(): void {
    if (suppressPersist || isReadonly.value || !opts.debouncedSave) return
    const json = serialize()
    opts.debouncedSave(STORAGE_KEY, { remark: json, conclusion: json })
  }

  function hydrateFromStore(): void {
    const raw = readCanonicalRaw(opts.allResponses?.value.get(STORAGE_KEY))
    suppressPersist = true
    store.value = parseG5AdjStore(raw)
    // ??????????? tbValues
    if (store.value['tb-amount']?.closingUnadjusted == null && tbValues.value.closing) {
      store.value = {
        ...store.value,
        'tb-amount': {
          ...(store.value['tb-amount'] || {}),
          closingUnadjusted: tbValues.value.closing,
          openingUnadjusted: tbValues.value.opening,
        },
      }
    }
    suppressPersist = false
  }

  function hydrateTb(): void {
    const hd = opts.htmlData?.value ?? opts.htmlData
    const tb = hd?.tb_values ?? hd?.tbValues ?? hd?.trial_balance ?? null
    if (!tb) return
    tbValues.value = {
      opening: parseNum(tb.opening ?? tb.opening_balance ?? tb.begin),
      closing: parseNum(tb.closing ?? tb.closing_balance ?? tb.end ?? tb.balance),
    }
  }

  function updateField(
    rowKey: string,
    field:
      | 'openingUnadjusted'
      | 'openingAJE'
      | 'openingRJE'
      | 'closingUnadjusted'
      | 'closingAJE'
      | 'closingRJE'
      | 'reasonAnalysis',
    value: number | string,
  ): void {
    if (isReadonly.value) return
    const prev = store.value[rowKey] || {}
    if (field === 'reasonAnalysis') {
      store.value = { ...store.value, [rowKey]: { ...prev, reasonAnalysis: String(value ?? '') } }
    } else {
      store.value = { ...store.value, [rowKey]: { ...prev, [field]: parseNum(value) } }
    }
    persist()
  }

  function applyAdjustmentWriteback(
    netAje: number,
    netRje: number,
    rowKey = G5_ADJ_WRITEBACK_ROW_KEY,
  ): void {
    suppressPersist = true
    store.value = applyG5AdjustmentWriteback(store.value, parseNum(netAje), parseNum(netRje), rowKey)
    suppressPersist = false
    persist()
  }

  function handleAdjustmentConfirmed(e: Event): void {
    const d = (e as CustomEvent).detail || {}
    if (d.writebacks && typeof d.writebacks === 'object') {
      const wb = d.writebacks as Record<string, { aje?: number; rje?: number }>
      const keys: Array<{ bucket: string; rowKey: string }> = [
        { bucket: 'gross', rowKey: G5_ADJ_WRITEBACK_ROW_KEY },
        { bucket: 'provision', rowKey: 'provision-collective-business' },
        { bucket: 'oneYear', rowKey: 'gross-one-year' },
      ]
      for (const { bucket, rowKey } of keys) {
        const nets = wb[bucket]
        if (!nets) continue
        applyAdjustmentWriteback(parseNum(nets.aje), parseNum(nets.rje), rowKey)
      }
      return
    }
    // 兼容旧事件：仅原值桶
    if (d.accountCode && d.accountCode !== G5_ACCOUNT_CODE) return
    applyAdjustmentWriteback(
      parseNum(d.netAje),
      parseNum(d.netRje),
      d.rowId === 'gross-total' ? G5_ADJ_WRITEBACK_ROW_KEY : (d.rowId || G5_ADJ_WRITEBACK_ROW_KEY),
    )
  }

  /** ??G5-2 / G5-3 checklist ???????*/
  function applyFromDetailTotals(optsIn: {
    individualGross?: number
    businessGross?: number
    customerGross?: number
    individualProvision?: number
    businessProvision?: number
    customerProvision?: number
    oneYearGross?: number
    oneYearProvision?: number
  }): void {
    const patch = (key: string, closingUnadjusted: number | undefined) => {
      if (closingUnadjusted == null) return
      const prev = store.value[key] || {}
      store.value[key] = { ...prev, closingUnadjusted: parseNum(closingUnadjusted) }
    }
    suppressPersist = true
    patch('gross-individual', optsIn.individualGross)
    patch('gross-collective-business', optsIn.businessGross)
    patch('gross-collective-customer', optsIn.customerGross)
    patch('provision-individual', optsIn.individualProvision)
    patch('provision-collective-business', optsIn.businessProvision)
    patch('provision-collective-customer', optsIn.customerProvision)
    patch('gross-one-year', optsIn.oneYearGross)
    patch('provision-one-year', optsIn.oneYearProvision)
    store.value = { ...store.value }
    suppressPersist = false
    persist()
  }

  /**
   * 通知下游（附注/跨模块刷新），**不写 TB**。
   * spec: tb-writeback-explicit-publish-gate Task 12 / Req 1。
   * 原额外 dispatch `g5:writeback-trial-balance`（→ 宿主 handleG5Writeback →
   * useG5FormData.writebackTrialBalance → 旧端点 PUT trial-balance/writeback，绕过显式确认门，
   * 且在 watch(adjudicatedAmount) 数据变化时自动触发，违反 Req 1）已移除，TB 回写改由 publishToTb 承载。
   */
  function publishAdjudicated(): void {
    const amount = adjudicatedAmount.value
    try {
      window.dispatchEvent(new CustomEvent('substantive:adjudicated', {
        detail: {
          wpCode: 'G5',
          accountCode: G5_ACCOUNT_CODE,
          adjudicatedAmount: amount,
          auditedAmount: amount,
        },
      }))
    } catch { /* silent */ }
  }

  /**
   * 显式发布审定净值到试算表（科目 1531 长期应收款，余额口径）。
   * spec: tb-writeback-explicit-publish-gate Task 12 / Req 2。
   * 二次确认（中文）→ `POST /workpapers/{wpId}/audit-determination/publish-to-tb`
   * （sheet_name 审定表G5-1 + writeback_rows balance）。成功后 publishAdjudicated（附注刷新）；
   * 取消 → 无副作用。
   */
  async function publishToTb(): Promise<void> {
    if (isReadonly.value || publishing.value) return
    try {
      await ElMessageBox.confirm(
        '发布后将把长期应收款审定净值（科目 1531）写入试算表（trial_balance），'
        + '并触发报表/错报评价等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return // 用户取消 → 无副作用
    }
    const wpIdVal = typeof opts.wpId === 'object' ? opts.wpId?.value : opts.wpId
    if (!wpIdVal) {
      ElMessage.error('缺少底稿标识，无法发布')
      return
    }
    const amount = adjudicatedAmount.value
    publishing.value = true
    try {
      const resp: any = await api.post(
        `/api/workpapers/${wpIdVal}/audit-determination/publish-to-tb`,
        {
          sheet_name: '审定表G5-1',
          writeback_rows: [
            { account_code: G5_ACCOUNT_CODE, audited_amount: amount, amount_kind: 'balance' },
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

  /**
   * ???? 1531
   *
   * @formula 期末审定合计 − 试算平衡表数(1531)
   * @name 试算平衡表数核对
   * @category logic_check
   * @sheet G5-1
   * @id g5-1.tb-check
   * @order 30
   * @source 审定合计与 TB 长期应收款核对
   */
  async function fetchTrialBalance(projectId?: string): Promise<number | null> {
    const _year = _auditYearRef.value
    if (_year == null) return null
    const pid = projectId || (typeof opts.projectId === 'object' ? opts.projectId?.value : opts.projectId)
    if (!pid) return null
    try {
      const { rows: list } = await fetchTrialBalanceRows(pid, { year: _year, accountPrefix: G5_ACCOUNT_CODE })
      // 审定优先、其次未审（科目及其明细科目之和）；端点没有 ending_balance / 借贷字段
      const amount = tbSumUnder(list, G5_ACCOUNT_CODE, 'audited_amount') ?? tbSumUnder(list, G5_ACCOUNT_CODE, 'unadjusted_amount')
      if (amount == null) return null
      tbValues.value = { ...tbValues.value, closing: amount }
      updateField('tb-amount', 'closingUnadjusted', amount)
      return amount
    } catch {
      return null
    }
  }

  /** 从四表库带入未审数（render 下发的 adjudication_prefill） */
  function pullFromTB(prefill: Array<{ bucket_key: string; label: string; opening: number; closing: number }> | null | undefined): { count: number } {
    if (isReadonly.value) return { count: 0 }
    if (!prefill || !prefill.length) return { count: 0 }

    // bucket_key → 审定行 rowKey 映射
    const BUCKET_TO_ROW: Record<string, { gross: string; provision?: string }> = {
      'finance_lease': { gross: 'gross-collective-business' },
      'installment_goods': { gross: 'gross-collective-business' },
      'installment_service': { gross: 'gross-collective-business' },
      'deposit': { gross: 'gross-collective-customer' },
      'loan': { gross: 'gross-collective-customer' },
      'guarantee': { gross: 'gross-collective-customer' },
      'other': { gross: 'gross-collective-customer' },
      'one_year_due': { gross: 'gross-one-year' },
    }

    // 聚合同一 rowKey 的多桶（如多个桶都归 collective-business）
    const aggregated: Record<string, { opening: number; closing: number }> = {}
    for (const item of prefill) {
      const mapping = BUCKET_TO_ROW[item.bucket_key]
      if (!mapping) continue
      const key = mapping.gross
      if (!aggregated[key]) aggregated[key] = { opening: 0, closing: 0 }
      aggregated[key].opening += item.opening
      aggregated[key].closing += item.closing
    }

    // 写入 store（仅覆盖有数据的行，不清零无数据的行）
    suppressPersist = true
    let count = 0
    for (const [rowKey, vals] of Object.entries(aggregated)) {
      if (vals.opening === 0 && vals.closing === 0) continue
      const prev = store.value[rowKey] || {}
      // 仅 seed 未审数列，不覆盖已有手工值（手工优先）
      if (prev.closingUnadjusted != null && prev.closingUnadjusted !== 0) continue
      store.value[rowKey] = {
        ...prev,
        openingUnadjusted: vals.opening,
        closingUnadjusted: vals.closing,
      }
      count++
    }

    // TB 核对行也更新
    const totalOpening = prefill.reduce((s, p) => s + p.opening, 0)
    const totalClosing = prefill.reduce((s, p) => s + p.closing, 0)
    if (totalClosing || totalOpening) {
      tbValues.value = { opening: totalOpening, closing: totalClosing }
      const tbPrev = store.value['tb-amount'] || {}
      if (!tbPrev.closingUnadjusted) {
        store.value['tb-amount'] = {
          ...tbPrev,
          openingUnadjusted: totalOpening,
          closingUnadjusted: totalClosing,
        }
      }
    }

    store.value = { ...store.value }
    suppressPersist = false
    persist()
    return { count }
  }

  const needsReason = (row: G5AdjudicationRow) => row.reasonRequired

  watch(adjudicatedAmount, () => { publishAdjudicated() })

  watch(
    () => readCanonicalRaw(opts.allResponses?.value.get(STORAGE_KEY)),
    () => hydrateFromStore(),
  )

  onMounted(() => {
    hydrateTb()
    hydrateFromStore()
    window.addEventListener('g5:adjustment-confirmed', handleAdjustmentConfirmed)
  })

  onUnmounted(() => {
    window.removeEventListener('g5:adjustment-confirmed', handleAdjustmentConfirmed)
  })

  return {
    rows,
    store,
    tbValues,
    variance,
    adjudicatedAmount,
    updateField,
    needsReason,
    applyAdjustmentWriteback,
    applyFromDetailTotals,
    pullFromTB,
    hydrateFromStore,
    publishAdjudicated,
    publishToTb,
    publishing,
    fetchTrialBalance,
    STORAGE_KEY,
    /** @deprecated 保留供 UI 层 */
    allRows: rows,
    onCellChange: (_row: G5AdjudicationRow) => { persist() },
    recalcDerived: () => { /* computed 已 */ },
    groups: computed(() => []),
  }
}
