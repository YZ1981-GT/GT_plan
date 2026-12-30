/**
 * useH10Adjustment — H10-3 调整分录（AJE/RJE 回写 H10-1）
 */
import { computed, getCurrentInstance, inject, watch, type Ref, type ComputedRef } from 'vue'
import { ElMessageBox } from 'element-plus'
import { eventBus } from '@/utils/eventBus'
import { useStagedPrefill } from '@/components/workpaper/sync/stagedPrefill'
import { WorkpaperRuntimeContextKey } from './useWorkpaperScaffold'
import { H10_ACCOUNT_CODE } from './h10Constants'
import {
  aggregateH10AdjustmentAjeRje,
  aggregateH10AdjustmentByRow,
  applyH10AdjustmentWriteback,
  calcH10AdjustmentNet,
  parseH10AdjStore,
  patchH10AdjRow,
  type H10AdjRowStore,
} from './h10AdjStorage'
import { parseNum, isDebitCreditBalanced } from './useH10FormulaEngine'
import type { ChecklistResponse } from './useF1FormData'

export interface H10AdjustmentEntry {
  rowId: string
  seq: number
  entryType: 'AJE' | 'RJE'
  date: string
  summary: string
  accountCode: string
  accountName: string
  debitAmount: number
  creditAmount: number
  preparedBy: string
  remark: string
}

const ITEM_ID_ROWS = 'H10-adjustment-rows'
const ITEM_ID_ADJ_ROWS = 'H10-adj-rows'
export const H10_ADJ_OVERLAY_ID = 'H10-adj-overlay'

function genId(): string {
  return `h10a-${Date.now().toString(36)}`
}

function normalizeEntry(raw: any, idx: number): H10AdjustmentEntry {
  return {
    rowId: raw.rowId || raw.id || genId(),
    seq: raw.seq ?? idx + 1,
    entryType: raw.entryType === 'RJE' ? 'RJE' : 'AJE',
    date: raw.date ?? '',
    summary: raw.summary ?? '',
    accountCode: raw.accountCode ?? H10_ACCOUNT_CODE,
    accountName: raw.accountName ?? '资产处置损益',
    debitAmount: parseNum(raw.debitAmount),
    creditAmount: parseNum(raw.creditAmount),
    preparedBy: raw.preparedBy ?? '',
    remark: raw.remark ?? '',
  }
}

function parseRows(json: string | null | undefined): H10AdjustmentEntry[] {
  if (!json) return []
  try {
    const arr = JSON.parse(json)
    return Array.isArray(arr) ? arr.map(normalizeEntry) : []
  } catch {
    return []
  }
}

export function useH10Adjustment(opts: {
  allResponses: Ref<Map<string, ChecklistResponse>>
  debouncedSave: (id: string, d: Partial<ChecklistResponse>) => void
  isReadonly: Ref<boolean> | ComputedRef<boolean>
  applyAdjustmentToAdjudication?: (aje: number, rje: number) => void
}) {
  const rows = computed(() => parseRows(opts.allResponses.value.get(ITEM_ID_ROWS)?.remark))

  /**
   * 打开底稿那次只放进本地 Map、还没保存的聚合结果（overlay 与 H10-1 行调整）。登记在 stagedPrefill：
   * 标题栏提示「有带入数据未保存」，点「保存带入的数据」按正常回写保存并通知 H10-1（spec page-4xx-and-open-without-write R4.4）。
   * 本组合式函数不收 wpId ⇒ 取 Runtime Boundary（GtWpRenderer）提供的底稿 id。
   */
  const runtime = getCurrentInstance() ? inject(WorkpaperRuntimeContextKey, null) : null
  const staged = useStagedPrefill({
    wpId: () => runtime?.wpId.value,
    label: 'H10-3 调整分录',
    flush: () => { if (!opts.isReadonly.value) syncWriteback(rows.value) },
  })

  const balanceOk = computed(() =>
    isDebitCreditBalanced(rows.value.map((r) => r.debitAmount), rows.value.map((r) => r.creditAmount)),
  )

  const balanceDiff = computed(() => {
    const d = rows.value.reduce((s, r) => s + parseNum(r.debitAmount), 0)
    const c = rows.value.reduce((s, r) => s + parseNum(r.creditAmount), 0)
    return d - c
  })

  const adjustmentNet = computed(() => calcH10AdjustmentNet(rows.value))
  const writebackPreview = computed(() => aggregateH10AdjustmentAjeRje(rows.value))

  function persist(list: H10AdjustmentEntry[]): void {
    opts.debouncedSave(ITEM_ID_ROWS, { remark: JSON.stringify(list) })
    syncWriteback(list)
  }

  /** persist=false 只把聚合结果放进本地 Map（打开底稿时用），不保存、不发事件（spec page-4xx-and-open-without-write R2） */
  function putLocal(itemId: string, remark: string): void {
    const prev = opts.allResponses.value.get(itemId) ?? { item_id: itemId, conclusion: null, remark: null }
    opts.allResponses.value.set(itemId, { ...prev, item_id: itemId, remark } as ChecklistResponse)
  }

  function syncWriteback(list = rows.value, persist = true): void {
    const save = persist
      ? (itemId: string, remark: string) => opts.debouncedSave(itemId, { remark })
      : putLocal
    const wb = aggregateH10AdjustmentAjeRje(list)
    save(H10_ADJ_OVERLAY_ID, JSON.stringify(wb))

    // 按目标行分组回写（P1 智能推断：对方科目/摘要→分类行，不再全写 fixed_asset_disposal）
    const grouped = aggregateH10AdjustmentByRow(list.map(r => ({
      ...r,
      summary: r.summary,
      counterAccountCode: '', // TODO: 分录目前无对方科目字段，靠摘要推断
    })))
    let store: H10AdjRowStore = parseH10AdjStore(opts.allResponses.value.get(ITEM_ID_ADJ_ROWS)?.remark)
    // 先清零所有行的 AJE/RJE（避免旧分配残留）
    for (const key of Object.keys(store)) {
      if (store[key]?.currentAje || store[key]?.currentRje) {
        store = patchH10AdjRow(store, key, { currentAje: 0, currentRje: 0 })
      }
    }
    // 按推断目标行分别写入
    for (const g of grouped) {
      store = patchH10AdjRow(store, g.rowKey, { currentAje: g.currentAje, currentRje: g.currentRje })
    }
    save(ITEM_ID_ADJ_ROWS, JSON.stringify(store))
    if (!persist) {
      staged.mark()
      return
    }
    staged.clear()

    const totalAje = grouped.reduce((s, g) => s + g.currentAje, 0)
    const totalRje = grouped.reduce((s, g) => s + g.currentRje, 0)
    opts.applyAdjustmentToAdjudication?.(totalAje, totalRje)
    publishAdjustmentEvents(list)
    try {
      window.dispatchEvent(new CustomEvent('h10:adjustment-writeback', { detail: wb }))
    } catch { /* silent */ }
  }

  function publishAdjustmentEvents(list: H10AdjustmentEntry[]): void {
    const wb = aggregateH10AdjustmentAjeRje(list)
    const emitOne = (entryType: 'AJE' | 'RJE', amount: number) => {
      if (Math.abs(amount) <= 0.001) return
      const payload = {
        wpCode: 'H10',
        entryType,
        amount,
        accountCode: H10_ACCOUNT_CODE,
        accountName: '资产处置损益',
        description: `H10-3 ${entryType} 净额 ${amount}`,
      }
      // 只走 eventBus，crossWpEventBridge 自动桥接 window（消除双投）
      try {
        eventBus.emit('adjustment:created', payload as any)
      } catch { /* silent */ }
    }
    emitOne('AJE', wb.currentAje)
    emitOne('RJE', wb.currentRje)
  }

  function updateRow(rowId: string, patch: Partial<H10AdjustmentEntry>): void {
    if (opts.isReadonly.value) return
    const list = rows.value.map((r) => (r.rowId === rowId ? normalizeEntry({ ...r, ...patch }, r.seq - 1) : r))
    persist(list)
  }

  async function addRow(): Promise<void> {
    if (opts.isReadonly.value) return
    try {
      const { value } = await ElMessageBox.prompt('请输入摘要', '新增调整分录', { inputPlaceholder: '摘要' })
      const summary = (value ?? '').trim()
      if (!summary) return
      persist([
        ...rows.value,
        {
          rowId: genId(),
          seq: rows.value.length + 1,
          entryType: 'AJE',
          date: '',
          summary,
          accountCode: H10_ACCOUNT_CODE,
          accountName: '资产处置损益',
          debitAmount: 0,
          creditAmount: 0,
          preparedBy: '',
          remark: '',
        },
      ])
    } catch { /* cancelled */ }
  }

  function removeRow(rowId: string): void {
    if (opts.isReadonly.value) return
    persist(rows.value.filter((r) => r.rowId !== rowId).map((r, i) => ({ ...r, seq: i + 1 })))
  }

  /**
   * 🔴 H10-GAP-4：`H10-adjustment-rows` 从**外部**变化后重跑一次聚合。
   *
   * 为什么需要：本表金额经 `syncWriteback` 聚合成 AJE/RJE 净额写进 `H10-adj-overlay`
   * 并 patch `H10-adj-rows`（H10-1 审定表的 store）。原实现只在 HTML 侧 `persist()` 里
   * 触发 ⇒ 审计师在 OnlyOffice 里改完 G/H 金额、切回结构化视图后，H10-3 的行是新的，
   * 而 H10-1 审定数还是旧的（静默不一致）。
   *
   * 🔴 **按值守卫**而不是无条件重跑：先算出聚合结果，与 `H10-adj-overlay` 的现值比对，
   * 相等就直接 no-op。这样
   *   · HTML 侧编辑：`persist()` 已经写过 overlay ⇒ 值相等 ⇒ 不重复落库、不重复 emit
   *     `adjustment:created`（重复 emit 对「累加型」下游消费方是真风险）；
   *   · OO 侧带回新金额：值不同 ⇒ 恰好触发一次。
   */
  // 首次（打开底稿那次）只在内存里对齐，H10-3 / H10-1 第一次编辑时随整块保存（spec page-4xx-and-open-without-write R2）
  let firstRun = true
  watch(
    () => opts.allResponses.value.get(ITEM_ID_ROWS)?.remark,
    () => {
      const opening = firstRun
      firstRun = false
      if (opts.isReadonly.value) return
      const next = JSON.stringify(aggregateH10AdjustmentAjeRje(rows.value))
      if (opts.allResponses.value.get(H10_ADJ_OVERLAY_ID)?.remark === next) return
      syncWriteback(rows.value, !opening)
    },
    { immediate: true },
  )

  return {
    rows,
    balanceOk,
    isBalanced: balanceOk,
    balanceDiff,
    adjustmentNet,
    writebackPreview,
    updateRow,
    addRow,
    removeRow,
    syncWriteback,
    ITEM_ID_ROWS,
  }
}
