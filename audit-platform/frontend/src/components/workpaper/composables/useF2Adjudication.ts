/**
 * useF2Adjudication — F2-1 审定表三大块（原值/跌价/净值）
 *
 * Spec: .kiro/specs/f2-inventory-main/ Task 4.1
 * 比照 useD4Adjudication / useF3Adjudication
 */
import { ref, computed, watch, onBeforeUnmount, type Ref, type ComputedRef } from 'vue'
import { registerPendingFlusher } from '@/components/workpaper/sync/pendingWrites'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  parseNum,
  calcSubtotal,
  calcNetValue,
  calcAuditedEnd,
} from './useF2InvMaiFormulaEngine'
import type { ChecklistResponse } from './useF2FormData'
import { F2_ROW_KEY_ACCOUNT } from './useF2CrossSheet'
import { eventBus } from '@/utils/eventBus'

export const F2_CATEGORIES = [
  { rowKey: 'raw-materials', label: '原材料' },
  { rowKey: 'material-in-transit', label: '材料采购在途' },
  { rowKey: 'revolving-materials', label: '周转材料' },
  { rowKey: 'semi-finished', label: '自制半成品' },
  { rowKey: 'outsourced-processing', label: '委托加工物资' },
  { rowKey: 'finished-goods', label: '库存商品' },
  { rowKey: 'goods-in-transit', label: '发出商品' },
  { rowKey: 'dev-products', label: '开发产品' },
  { rowKey: 'dev-costs', label: '开发成本' },
  { rowKey: 'contract-performance', label: '合同履约成本' },
  { rowKey: 'consumable-bio', label: '消耗性生物资产' },
  { rowKey: 'price-difference', label: '商品进销差价' },
  { rowKey: 'impairment-provision', label: '存货跌价准备' },
] as const

export type F2BlockKey = 'gross' | 'impairment'

export interface F2AdjudicationRow {
  rowKey: string
  label: string
  opening: number
  increase: number
  decrease: number
  endUnadjusted: number
  adjustment: number
  endAudited: number
  isFromCrossSheet?: boolean
}

function itemId(block: F2BlockKey, rowKey: string, field: string): string {
  return `F2-1-${block}-${rowKey}-${field}`
}

function loadField(map: Map<string, ChecklistResponse>, id: string): number {
  const v = map.get(id)?.conclusion
  return parseNum(v)
}

/**
 * @formula 期初余额 + 本期增加 − 本期减少
 * @name 期末未审数（原值）
 * @category 计算
 * @sheet F2-1
 * @id f2-1.end-unadjusted
 * @order 10
 * @source 原值块各类别期末未审数链式计算（buildBlockRows）
 *
 * @formula 期末未审数 + 账项调整
 * @name 期末审定数（跌价准备）
 * @category 计算
 * @sheet F2-1
 * @id f2-1.impairment-audited
 * @order 30
 * @source 跌价准备块审定数 = 期末未审 + 账项调整，与原值块同一链路（buildBlockRows）
 */
function buildBlockRows(
  block: F2BlockKey,
  map: Map<string, ChecklistResponse>,
  crossSheet?: ReturnType<typeof import('./useF2CrossSheet').useF2CrossSheet>,
): F2AdjudicationRow[] {
  return F2_CATEGORIES.map((cat) => {
    let opening = loadField(map, itemId(block, cat.rowKey, 'opening'))
    let increase = loadField(map, itemId(block, cat.rowKey, 'increase'))
    let decrease = loadField(map, itemId(block, cat.rowKey, 'decrease'))
    const adjustmentManual = loadField(map, itemId(block, cat.rowKey, 'adjustment'))
    let adjustment = adjustmentManual

    if (block === 'gross' && crossSheet?.hasAdjustmentData.value) {
      const fromAdj = crossSheet.grossAdjustmentByRowKey.value[cat.rowKey]
      if (fromAdj !== undefined) adjustment = fromAdj
    }
    if (block === 'impairment' && crossSheet?.hasAdjustmentData.value) {
      const fromAdj = crossSheet.impairmentAdjustmentByRowKey.value[cat.rowKey]
      if (fromAdj !== undefined) adjustment = fromAdj
    }
    let isFromCrossSheet = false

    if (block === 'gross' && crossSheet?.hasDetailData.value) {
      const summary = crossSheet.summaryForRowKey(cat.rowKey)
      if (summary && (summary.closingAmt !== 0 || summary.openingAmt !== 0)) {
        opening = summary.openingAmt
        increase = summary.increaseAmt
        decrease = summary.decreaseAmt
        isFromCrossSheet = true
      }
    }

    const endUnadjusted = opening + increase - decrease
    const endAudited = calcAuditedEnd(opening, increase, decrease, adjustment)
    return {
      rowKey: cat.rowKey,
      label: cat.label,
      opening,
      increase,
      decrease,
      endUnadjusted,
      adjustment,
      endAudited,
      isFromCrossSheet,
    }
  })
}

function subtotalRow(rows: F2AdjudicationRow[], label: string): F2AdjudicationRow {
  return {
    rowKey: 'subtotal',
    label,
    opening: calcSubtotal(rows.map((r) => r.opening)),
    increase: calcSubtotal(rows.map((r) => r.increase)),
    decrease: calcSubtotal(rows.map((r) => r.decrease)),
    endUnadjusted: calcSubtotal(rows.map((r) => r.endUnadjusted)),
    adjustment: calcSubtotal(rows.map((r) => r.adjustment)),
    endAudited: calcSubtotal(rows.map((r) => r.endAudited)),
  }
}

/**
 * 存货净额 = 余额合计(审定) − 跌价准备(1471 审定)
 * 纯函数，便于单测 (Property P6)
 *
 * @formula 余额合计（审定） − 存货跌价准备（1471 审定）
 * @name 存货净额
 * @category 计算
 * @sheet F2-1
 * @id f2-1.net-inventory
 * @order 50
 * @source 存货净额 = 原值合计审定 − 跌价准备审定（calcNetInventory）
 */
export function calcNetInventory(totalBalance: number, impairmentProvision: number): number {
  return totalBalance - impairmentProvision
}

export interface TbValuesEntry {
  opening?: number
  closing?: number
  /** 灰度开时后端返回：本期增加 */
  increase?: number
  /** 灰度开时后端返回：本期减少 */
  decrease?: number
  /** 灰度开时后端返回：取数公式溯源 */
  formulas?: Record<string, string>
  /** 灰度开时后端返回：源科目编码 */
  source_codes?: string[]
}

export interface UseF2AdjudicationOptions {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, ChecklistResponse>>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  isReadonly: Ref<boolean>
  crossSheet?: ReturnType<typeof import('./useF2CrossSheet').useF2CrossSheet>
  /** 后端 render 输出的 tb_values（各 rowKey 期初/期末未审） */
  tbValues?: Ref<Record<string, TbValuesEntry> | null | undefined>
  /** 后端 render 输出的存货净额 TB 核对标量（BS-010 trial_balance），无持久化时只读回退 seed */
  tbAmountSeed?: Ref<number | null | undefined>
}

/**
 * @formula 原值期末未审合计 ↔ 明细期末合计
 * @name 明细交叉验证提示
 * @category logic_check
 * @sheet F2-1
 * @id f2-1.detail-cross-validation
 * @order 95
 * @source 审定表原值合计与明细汇总交叉验证，不一致时给出提示（detailCrossValidation、grossCrossValidation）
 */
export function useF2Adjudication(opts: UseF2AdjudicationOptions) {
  let metaDebounceTimer: ReturnType<typeof setTimeout> | null = null
  let seeded = false

  const auditNote = ref('')
  const conclusion = ref('')

  // ─── 预填 seed 逻辑（Req 1 — 消费后端 tb_values） ─────────────────────
  // 若 allResponses 中无 F2-adjudication-data 且 tbValues 存在 → seed 各行 beginUnadj/endUnadj
  function seedFromTbValues(): void {
    if (seeded) return
    const map = opts.allResponses.value
    // 检查是否已有持久化数据 → 不覆盖（Req 1.3 幂等）
    if (map.has('F2-adjudication-data')) return
    // 检查是否有任何 F2-1 区块数据已写入（用户曾编辑过）
    for (const [key] of map) {
      if (key.startsWith('F2-1-gross-') || key.startsWith('F2-1-impairment-')) return
    }
    const tbVals = opts.tbValues?.value
    if (!tbVals || Object.keys(tbVals).length === 0) return
    seeded = true
    // 将 tb_values 各 rowKey 的 opening/increase/decrease 填入对应行
    for (const cat of F2_CATEGORIES) {
      const entry = tbVals[cat.rowKey]
      if (!entry) continue

      // 判断是否为新结构（灰度开时后端返回含 increase/decrease）
      const hasNewFields = 'increase' in entry || 'decrease' in entry

      // 判断 block：impairment-provision 归 impairment block，其余归 gross
      const block: F2BlockKey = cat.rowKey === 'impairment-provision' ? 'impairment' : 'gross'

      if (hasNewFields) {
        // ─── 灰度开：直填 opening/increase/decrease（不粗猜） ───
        const opening = (entry as any).opening ?? 0
        const increase = (entry as any).increase ?? 0
        const decrease = (entry as any).decrease ?? 0

        if (opening !== 0) {
          const id = itemId(block, cat.rowKey, 'opening')
          if (!map.has(id)) {
            map.set(id, { item_id: id, conclusion: String(opening), remark: null })
          }
        }
        if (increase !== 0) {
          const id = itemId(block, cat.rowKey, 'increase')
          if (!map.has(id)) {
            map.set(id, { item_id: id, conclusion: String(increase), remark: null })
          }
        }
        if (decrease !== 0) {
          const id = itemId(block, cat.rowKey, 'decrease')
          if (!map.has(id)) {
            map.set(id, { item_id: id, conclusion: String(decrease), remark: null })
          }
        }
      } else {
        // ─── 灰度关/旧结构：保持旧 closing−opening 粗猜逻辑（零回归） ───
        const opening = entry.opening ?? 0
        const closing = entry.closing ?? 0
        if (opening !== 0) {
          const id = itemId(block, cat.rowKey, 'opening')
          if (!map.has(id)) {
            map.set(id, { item_id: id, conclusion: String(opening), remark: null })
          }
        }
        if (closing !== opening) {
          const incId = itemId(block, cat.rowKey, 'increase')
          if (!map.has(incId)) {
            const inc = closing - opening
            if (inc > 0) {
              map.set(incId, { item_id: incId, conclusion: String(inc), remark: null })
            } else if (inc < 0) {
              const decId = itemId(block, cat.rowKey, 'decrease')
              if (!map.has(decId)) {
                map.set(decId, { item_id: decId, conclusion: String(Math.abs(inc)), remark: null })
              }
            }
          }
        }
      }
    }
  }
  // 立即尝试 seed（加载后第一次调用）
  seedFromTbValues()
  // watch tbValues 变化再尝试（lazy load 场景）
  if (opts.tbValues) {
    watch(opts.tbValues, () => seedFromTbValues(), { immediate: true })
  }

  const grossRows = computed(() => buildBlockRows('gross', opts.allResponses.value, opts.crossSheet))
  const impairmentRows = computed(() => buildBlockRows('impairment', opts.allResponses.value))

  const grossSubtotal = computed(() => subtotalRow(grossRows.value, '原值合计'))
  const impairmentSubtotal = computed(() => subtotalRow(impairmentRows.value, '跌价合计'))

  const netRows = computed<F2AdjudicationRow[]>(() =>
    F2_CATEGORIES.map((cat, i) => {
      const g = grossRows.value[i]
      const imp = impairmentRows.value[i]
      const endAudited = calcNetValue(g.endAudited, imp.endAudited)
      return {
        rowKey: cat.rowKey,
        label: cat.label,
        opening: calcNetValue(g.opening, imp.opening),
        increase: calcNetValue(g.increase, imp.increase),
        decrease: calcNetValue(g.decrease, imp.decrease),
        endUnadjusted: calcNetValue(g.endUnadjusted, imp.endUnadjusted),
        adjustment: calcNetValue(g.adjustment, imp.adjustment),
        endAudited,
      }
    }),
  )

  const netSubtotal = computed(() => subtotalRow(netRows.value, '净值合计'))

  // ─── 存货净额行（Req 5 — 净额 = 余额合计 − 跌价准备1471）─────────────
  const inventoryNetRow = computed(() => {
    const totalBalance = grossSubtotal.value.endAudited
    const impairmentProvision = impairmentRows.value.find(
      (r) => r.rowKey === 'impairment-provision',
    )?.endAudited ?? impairmentSubtotal.value.endAudited
    return {
      label: '存货净额',
      totalBalance,
      impairmentProvision,
      netAmount: calcNetInventory(totalBalance, impairmentProvision),
    }
  })

  const trialBalanceAmount = computed(() => {
    // 手工优先：有持久化 F2-1-tb-total 用之；否则回退后端 render 的存货净额（BS-010）
    const persisted = opts.allResponses.value.get('F2-1-tb-total')?.remark
    if (persisted !== undefined && persisted !== null && String(persisted).trim() !== '') {
      return parseNum(persisted)
    }
    return parseNum(opts.tbAmountSeed?.value ?? 0)
  })

  /**
   * @formula 净值合计（审定） − 试算平衡表数
   * @name 审定合计 ↔ 试算平衡表数
   * @category logic_check
   * @sheet F2-1
   * @id f2-1.trial-balance-diff
   * @order 90
   * @source 净值审定合计与 TB 核对，差异须查明（trialBalanceDiff）
   */
  const trialBalanceDiff = computed(
    () => netSubtotal.value.endAudited - trialBalanceAmount.value,
  )

  const detailCrossValidation: ComputedRef<string | null> = computed(() => {
    if (!opts.crossSheet) return null
    return opts.crossSheet.grossCrossValidation(grossSubtotal.value.endUnadjusted)
  })

  watch(
    () => opts.allResponses.value.get('F2-1-adj-note')?.remark,
    (v) => { auditNote.value = v || '' },
    { immediate: true },
  )
  watch(
    () => opts.allResponses.value.get('F2-1-adj-conclusion')?.remark,
    (v) => { conclusion.value = v || '' },
    { immediate: true },
  )

  function flushPendingMetaSave(): void {
    if (!metaDebounceTimer) return
    clearTimeout(metaDebounceTimer)
    metaDebounceTimer = null
    flushMetaSave()
  }

  registerPendingFlusher(flushPendingMetaSave)

  function flushMetaSave(): void {
    const items = [
      opts.allResponses.value.get('F2-1-adj-note'),
      opts.allResponses.value.get('F2-1-adj-conclusion'),
      opts.allResponses.value.get('F2-1-tb-total'),
    ].filter(Boolean) as ChecklistResponse[]
    if (items.length) {
      window.dispatchEvent(new CustomEvent('f2:save-items', { detail: { items } }))
    }
  }

  function debounceMetaSave(): void {
    if (metaDebounceTimer) clearTimeout(metaDebounceTimer)
    metaDebounceTimer = setTimeout(() => {
      metaDebounceTimer = null
      flushMetaSave()
    }, 2000)
  }

  function updateTrialBalanceAmount(value: number): void {
    if (opts.isReadonly.value) return
    opts.allResponses.value.set('F2-1-tb-total', {
      item_id: 'F2-1-tb-total',
      conclusion: null,
      remark: String(value),
    })
    debounceMetaSave()
  }

  function updateCell(block: F2BlockKey, rowKey: string, field: string, value: number) {
    if (opts.isReadonly.value) return
    opts.debouncedSave(itemId(block, rowKey, field), { conclusion: String(value) })
  }

  function publishAdjudicated(): void {
    const { accountCodes, auditedAmounts } = aggregateAuditedByAccount()

    const payload = {
      wpCode: 'F2',
      accountCodes,
      auditedAmounts,
      netTotal: netSubtotal.value.endAudited,
    }

    // 🔴 不再 dispatch f2:writeback-trial-balance 绕过门：TB 回写走显式确认（publishToTb）。
    // spec: tb-writeback-explicit-publish-gate Task 3。
    try {
      eventBus.emit('substantive:adjudicated', payload)
    } catch { /* silent */ }
  }

  /**
   * 按科目归集净值审定数（多科目：F2_ROW_KEY_ACCOUNT 各类别 → 各自净值 endAudited）。
   * publishAdjudicated（发 substantive:adjudicated）与 publishToTb（发 publish-to-tb）共用。
   */
  function aggregateAuditedByAccount(): {
    accountCodes: string[]
    auditedAmounts: Record<string, number>
  } {
    const netByCategory = netRows.value.map((r) => ({
      rowKey: r.rowKey,
      accountCode: F2_ROW_KEY_ACCOUNT[r.rowKey] || '',
      endAudited: r.endAudited,
    }))
    const accountCodes = [...new Set(netByCategory.map((r) => r.accountCode).filter(Boolean))]
    const auditedAmounts: Record<string, number> = {}
    for (const row of netByCategory) {
      if (row.accountCode) {
        auditedAmounts[row.accountCode] = (auditedAmounts[row.accountCode] || 0) + row.endAudited
      }
    }
    return { accountCodes, auditedAmounts }
  }

  // ─── Publish to Trial Balance（显式发布门，复刻 D2/D4-1 范式，多科目） ──────

  const publishing = ref(false)

  /**
   * 确认发布审定数到试算表（存货多科目：F2_ROW_KEY_ACCOUNT 各类别 1401~1412/1471）。
   *
   * spec: tb-writeback-explicit-publish-gate Task 3 / Req 1,2,5,8。
   * 此前 F2 靠 publishAdjudicated 自动 per-account dispatch `f2:writeback-trial-balance`
   * → GtF2 监听 → 旧端点 `PUT /projects/{pid}/trial-balance/writeback` 直写，绕过确认门。
   * 现改为：二次确认（中文）→ `POST /workpapers/{wpId}/audit-determination/publish-to-tb`
   * （writeback_rows 一次原子发布全部相关存货科目）。
   */
  async function publishToTb(): Promise<void> {
    if (opts.isReadonly.value || publishing.value) return

    try {
      await ElMessageBox.confirm(
        '发布后将把存货各类别审定净值写入试算表（trial_balance），'
        + '并触发报表/错报评价等下游重算。确认发布？',
        '发布到试算表确认',
        { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return // 用户取消 → 无任何副作用
    }

    if (!opts.wpId.value) {
      ElMessage.error('缺少底稿标识，无法发布')
      return
    }

    const { auditedAmounts } = aggregateAuditedByAccount()
    const writeback_rows = Object.entries(auditedAmounts).map(([account_code, audited_amount]) => ({
      account_code,
      audited_amount,
      amount_kind: 'balance' as const,
    }))
    if (writeback_rows.length === 0) {
      ElMessage.warning('无可发布的存货科目审定数')
      return
    }

    publishing.value = true
    try {
      const { api } = await import('@/services/apiProxy')
      const resp: any = await api.post(
        `/api/workpapers/${opts.wpId.value}/audit-determination/publish-to-tb`,
        { sheet_name: '存货审定表F2-1', writeback_rows },
      )
      ElMessage.success(resp?.message || '已发布到试算表')
      publishAdjudicated()
    } catch (err: any) {
      ElMessage.error(err?.response?.data?.detail || err?.message || '发布失败，请重试')
    } finally {
      publishing.value = false
    }
  }

  watch(auditNote, (val) => {
    opts.allResponses.value.set('F2-1-adj-note', {
      item_id: 'F2-1-adj-note',
      conclusion: null,
      remark: val,
    })
    debounceMetaSave()
    try {
      eventBus.emit('disclosure:note-text-updated', {
        wpCode: 'F2',
        wpId: opts.wpId.value,
        projectId: opts.projectId.value,
        section: 'adj-note',
        text: val,
        timestamp: Date.now(),
      })
    } catch { /* silent */ }
  })

  watch(conclusion, (val) => {
    opts.allResponses.value.set('F2-1-adj-conclusion', {
      item_id: 'F2-1-adj-conclusion',
      conclusion: null,
      remark: val,
    })
    debounceMetaSave()
  })

  onBeforeUnmount(() => {
    if (metaDebounceTimer) {
      clearTimeout(metaDebounceTimer)
      flushMetaSave()
    }
    window.removeEventListener('impairment:calculated', onImpairmentCalculated)
  })

  const impairmentRefreshKey = ref(0)
  function onImpairmentCalculated(e: Event): void {
    const d = (e as CustomEvent).detail
    if (d?.wpCode === 'F2') impairmentRefreshKey.value += 1
  }
  window.addEventListener('impairment:calculated', onImpairmentCalculated)

  return {
    grossRows,
    impairmentRows,
    netRows,
    grossSubtotal,
    impairmentSubtotal,
    netSubtotal,
    inventoryNetRow,
    trialBalanceAmount,
    trialBalanceDiff,
    detailCrossValidation,
    impairmentRefreshKey,
    auditNote,
    conclusion,
    updateCell,
    updateTrialBalanceAmount,
    publishAdjudicated,
    publishToTb,
    publishing,
  }
}

export default useF2Adjudication
