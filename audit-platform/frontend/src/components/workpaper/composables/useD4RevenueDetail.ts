/**
 * useD4RevenueDetail — D4-2 主营业务收入明细22列宽表 composable
 *
 * Spec: .kiro/specs/d4-operating-revenue/
 * Task: 6.2
 *
 * 职责：
 * - RevenueDetailRow 22列完整定义
 * - rows reactive + 行内公式（N=SUM months; P=N+O; S=Q+R; T/U变动率）
 * - subtotalRow computed（SUM all rows）
 * - verificationRow computed（合计 - TB数 6001）
 * - searchQuery + filteredRows（大小写不敏感product过滤）
 * - addRow / removeRow / updateCell
 * - importFromLedger stub
 *
 * Requirements: 3.1-3.10
 */
import { ref, computed, watch, onMounted, onBeforeUnmount, inject, type Ref, type ComputedRef } from 'vue'
import { registerPendingFlusher } from '@/components/workpaper/sync/pendingWrites'
import {
  parseNum,
  calcMonthlyTotal,
  calcAuditedWithAdj,
  calcChangeRate,
  calcSubtotal,
} from './useD4FormulaEngine'
import type { ChecklistResponse } from './useD4FormData'
import type { UseD4BaseOptions } from './useD4Adjudication'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface RevenueDetailRow {
  rowId: string
  product: string           // A: 项目
  months: number[]          // B~M: 1月~12月 (12 values)
  periodTotal: number       // N: =SUM(months) (auto)
  auditAdjustment: number   // O: 本期审计调整
  audited: number           // P: =N+O (auto)
  priorUnadjusted: number   // Q: 上期未审数
  priorAdjustment: number   // R: 上期审计调整
  priorAudited: number      // S: =Q+R (auto)
  unadjustedChangeRate: number | '' | 'N/A'  // T: =(N-Q)/Q (auto)
  auditedChangeRate: number | '' | 'N/A'     // U: =(P-S)/S (auto)
  remark: string            // V: 备注
  /** 价格异常回标：{ 'D4-10': diffPct, 'D4-11': diffPct }；可选，向后兼容 */
  priceAbnormal?: Record<string, number>
}

/** Stored row (without computed fields) */
export interface StoredRevenueRow {
  rowId: string
  product: string
  months: number[]
  auditAdjustment: number
  priorUnadjusted: number
  priorAdjustment: number
  remark: string
  priceAbnormal?: Record<string, number>
}

// ─── Constants ───────────────────────────────────────────────────────────────

const STORAGE_KEY = 'D4-2-rows'
const EMPTY_MONTHS = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]

// ─── Helpers ─────────────────────────────────────────────────────────────────

function generateRowId(): string {
  return `d4r-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`
}

function safeParseRows(jsonStr: string | null | undefined): StoredRevenueRow[] {
  if (!jsonStr) return []
  try {
    const parsed = JSON.parse(jsonStr)
    if (!Array.isArray(parsed)) return []
    return parsed.map((raw: any) => {
      const row: StoredRevenueRow = {
        rowId: raw.rowId || generateRowId(),
        product: raw.product || '',
        months: Array.isArray(raw.months) ? raw.months.map(parseNum) : [...EMPTY_MONTHS],
        auditAdjustment: parseNum(raw.auditAdjustment),
        priorUnadjusted: parseNum(raw.priorUnadjusted),
        priorAdjustment: parseNum(raw.priorAdjustment),
        remark: raw.remark || '',
      }
      // 保留价格异常回标（useD4PriceWriteback 写入）；不得在 parse/persist 时剥掉
      if (raw.priceAbnormal && typeof raw.priceAbnormal === 'object' && !Array.isArray(raw.priceAbnormal)) {
        const mark: Record<string, number> = {}
        for (const [k, v] of Object.entries(raw.priceAbnormal)) {
          const n = Number(v)
          if (Number.isFinite(n)) mark[k] = n
        }
        if (Object.keys(mark).length > 0) row.priceAbnormal = mark
      }
      return row
    })
  } catch {
    return []
  }
}

/**
 * Compute full RevenueDetailRow from stored data (apply formulas)
 */
export function computeRow(stored: StoredRevenueRow): RevenueDetailRow {
  const months = stored.months.length === 12 ? stored.months : [...EMPTY_MONTHS]
  const periodTotal = calcMonthlyTotal(months)
  const audited = calcAuditedWithAdj(periodTotal, stored.auditAdjustment)
  const priorAudited = calcAuditedWithAdj(stored.priorUnadjusted, stored.priorAdjustment)
  const unadjustedChangeRate = calcChangeRate(periodTotal, stored.priorUnadjusted)
  const auditedChangeRate = calcChangeRate(audited, priorAudited)

  const out: RevenueDetailRow = {
    rowId: stored.rowId,
    product: stored.product,
    months,
    periodTotal,
    auditAdjustment: stored.auditAdjustment,
    audited,
    priorUnadjusted: stored.priorUnadjusted,
    priorAdjustment: stored.priorAdjustment,
    priorAudited,
    unadjustedChangeRate,
    auditedChangeRate,
    remark: stored.remark,
  }
  if (stored.priceAbnormal && Object.keys(stored.priceAbnormal).length > 0) {
    out.priceAbnormal = { ...stored.priceAbnormal }
  }
  return out
}

/**
 * 序时账按产品 × 月的发生额并进明细行（纯函数）：同名产品只有一行 ⇒ 只换 12 个月金额（审计调整、上期、备注等不动）；
 * 没有该产品 ⇒ 追加一行；同名多行 ⇒ 不知道该改哪行，不动并点名。与后端 `d4_detail_seed` 跟随序时账同一合并规则。
 */
export function mergeLedgerMonths(
  rows: readonly StoredRevenueRow[],
  ledgerRows: ReadonlyArray<{ product?: string; months?: unknown }>,
  newId: () => string,
): { rows: StoredRevenueRow[]; added: string[]; updated: string[]; duplicates: string[] } {
  const out = rows.map((r) => ({ ...r }))
  const byName = new Map<string, number[]>()
  out.forEach((r, i) => {
    const name = String(r.product ?? '').trim()
    if (name) byName.set(name, [...(byName.get(name) ?? []), i])
  })
  const added: string[] = []
  const updated: string[] = []
  const duplicates: string[] = []
  for (const lr of ledgerRows) {
    const name = String(lr.product ?? '').trim() || '未命名'
    const months = Array.isArray(lr.months) && lr.months.length === 12 ? lr.months.map(parseNum) : [...EMPTY_MONTHS]
    const hits = byName.get(name) ?? []
    if (hits.length > 1) {
      duplicates.push(name)
      continue
    }
    if (hits.length === 1) {
      out[hits[0]].months = months
      updated.push(name)
      continue
    }
    out.push({ rowId: newId(), product: name, months, auditAdjustment: 0, priorUnadjusted: 0, priorAdjustment: 0,
      remark: '序时账导入' })
    byName.set(name, [out.length - 1])
    added.push(name)
  }
  return { rows: out, added, updated, duplicates }
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useD4RevenueDetail(options: UseD4BaseOptions) {
  const { allResponses, isReadonly, projectId } = options
  const readonly = isReadonly ?? ref(false)

  // 审计年度由主入口 provide('d4AuditYear') 提供；缺失时保持空态，不猜日历年。
  const injectedAuditYear = inject<Ref<number | null> | null>('d4AuditYear', null)
  function resolveAuditYear(): number | null {
    const y = injectedAuditYear?.value
    return y && y > 0 ? y : null
  }

  let debounceTimer: ReturnType<typeof setTimeout> | null = null

  // ─── Reactive State ──────────────────────────────────────────────────

  const storedData = ref<StoredRevenueRow[]>([])
  const searchQuery = ref('')

  // ─── Load from allResponses ──────────────────────────────────────────

  function loadRows(): void {
    const resp = allResponses.value.get(STORAGE_KEY)
    storedData.value = safeParseRows(resp?.remark)
  }

  // Always re-parse when remark changes so OO→HTML mirror (new/updated rowIds) lands in DOM.
  // D5 useD5Detail does the same; the old "only if empty" guard hid post-forcesave markers.
  watch(
    () => allResponses.value.get(STORAGE_KEY)?.remark,
    () => {
      loadRows()
    },
    { immediate: true },
  )

  // ─── Computed: Full Rows (with formulas) ─────────────────────────────

  const rows: ComputedRef<RevenueDetailRow[]> = computed(() => {
    return storedData.value.map(computeRow)
  })

  // ─── Search / Filter ─────────────────────────────────────────────────

  const filteredRows: ComputedRef<RevenueDetailRow[]> = computed(() => {
    const query = searchQuery.value.trim().toLowerCase()
    if (!query) return rows.value
    return rows.value.filter(r => r.product.toLowerCase().includes(query))
  })

  // ─── Subtotal Row ────────────────────────────────────────────────────

  /**
   * @formula Σ 各产品行（1~12 月、本期审计调整、上期未审、上期审计调整逐列合计）
   * @name 明细合计
   * @category 计算
   * @sheet D4-2
   * @id d4-2.subtotal
   * @order 50
   * @source 明细表合计行逐列汇总，合计行的未审合计、审定、变动率按同一公式现算（subtotalRow、computeRow）
   */
  const subtotalRow: ComputedRef<RevenueDetailRow> = computed(() => {
    const allRows = rows.value
    if (allRows.length === 0) {
      return computeRow({
        rowId: 'subtotal', product: '合计', months: [...EMPTY_MONTHS],
        auditAdjustment: 0, priorUnadjusted: 0, priorAdjustment: 0, remark: '',
      })
    }

    const months: number[] = []
    for (let m = 0; m < 12; m++) {
      months.push(calcSubtotal(allRows.map(r => r.months[m] ?? 0)))
    }
    const auditAdjustment = calcSubtotal(allRows.map(r => r.auditAdjustment))
    const priorUnadjusted = calcSubtotal(allRows.map(r => r.priorUnadjusted))
    const priorAdjustment = calcSubtotal(allRows.map(r => r.priorAdjustment))

    const stored: StoredRevenueRow = {
      rowId: 'subtotal',
      product: '合计',
      months,
      auditAdjustment,
      priorUnadjusted,
      priorAdjustment,
      remark: '',
    }
    return computeRow(stored)
  })

  // ─── Verification Row ────────────────────────────────────────────────

  /**
   * @formula D4-2 合计本期审定 − 试算平衡表数(6001)
   * @name 明细合计与试算平衡表核对
   * @category logic_check
   * @sheet D4-2
   * @id d4-2.tb-check
   * @order 60
   * @source 明细合计本期审定与试算表主营业务收入核对，差额超过 0.005 提示（verificationRow）
   */
  const verificationRow: ComputedRef<{ diff: number }> = computed(() => {
    const tb6001 = parseNum(allResponses.value.get('D4-1-adj-tb-6001')?.remark)
    return { diff: subtotalRow.value.audited - tb6001 }
  })

  // ─── Row Operations ──────────────────────────────────────────────────

  function addRow(): void {
    if (readonly.value) return
    storedData.value.push({
      rowId: generateRowId(),
      product: '',
      months: [...EMPTY_MONTHS],
      auditAdjustment: 0,
      priorUnadjusted: 0,
      priorAdjustment: 0,
      remark: '',
    })
    persistRows()
  }

  function removeRow(rowId: string): void {
    if (readonly.value) return
    const idx = storedData.value.findIndex(r => r.rowId === rowId)
    if (idx === -1) return
    storedData.value.splice(idx, 1)
    persistRows()
  }

  function updateCell(rowId: string, field: string, value: any): void {
    if (readonly.value) return
    const row = storedData.value.find(r => r.rowId === rowId)
    if (!row) return

    if (field === 'product' || field === 'remark') {
      ;(row as any)[field] = String(value ?? '')
    } else if (field === 'auditAdjustment' || field === 'priorUnadjusted' || field === 'priorAdjustment') {
      ;(row as any)[field] = parseNum(value)
    } else if (field.startsWith('month-')) {
      const monthIdx = parseInt(field.replace('month-', ''), 10)
      if (monthIdx >= 0 && monthIdx < 12) {
        row.months[monthIdx] = parseNum(value)
      }
    }

    debounceSave()
  }

  // ─── Import From Ledger（从序时账按产品×月导入6001发生额） ──────────────

  /**
   * @formula 按产品(account_name)×月聚合 6001 贷方净额(贷−借)
   * @name 从序时账取数
   * @category 取数
   * @sheet D4-2
   * @id d4-2.import-from-ledger
   * @order 40
   * @source 按产品从序时账 6001 取各月贷方发生额：同名产品只换 1~12 月金额，没有的产品新增一行；统一刷新时后端按同一规则跟随序时账（importFromLedger、mergeLedgerMonths、d4_ledger_monthly_by_product、d4_detail_seed）
   */
  async function importFromLedger(): Promise<void> {
    if (readonly.value) return
    if (!projectId?.value) return
    const [{ default: http }, { ElMessage, ElMessageBox }] = await Promise.all([
      import('@/utils/http'),
      import('element-plus'),
    ])
    const year = resolveAuditYear()
    let ledgerRows: Array<{ product: string; months: number[] }> = []
    try {
      const res = await http.get(
        `/api/projects/${projectId.value}/auto-data/d4_ledger_monthly_by_product`,
        { params: { year }, _silent: true } as any,
      )
      const data = res.data?.data ?? res.data
      ledgerRows = Array.isArray(data?.rows) ? data.rows : []
    } catch {
      ElMessage.error('从序时账取数失败，请稍后重试')
      return
    }

    if (ledgerRows.length === 0) {
      ElMessage.warning(`序时账中未找到 ${year} 年度科目6001的发生额`)
      return
    }

    try {
      await ElMessageBox.confirm(
        `将按序时账更新 ${ledgerRows.length} 个产品的 ${year} 年度月度收入：已有同名产品行只换 1~12 月金额（审计调整、上期、备注不动），没有的产品新增一行。是否继续？`,
        '从序时账导入',
        { type: 'info', confirmButtonText: '导入', cancelButtonText: '取消' },
      )
    } catch {
      return // 用户取消
    }

    // 🔴 原先每次都追加新行 ⇒ 导两次收入翻倍。改为按产品名合并（与公式管理「刷新」跟随序时账同一规则）
    const merged = mergeLedgerMonths(storedData.value, ledgerRows, generateRowId)
    storedData.value = merged.rows
    persistRows()
    const parts = [`新增 ${merged.added.length} 个产品`, `更新 ${merged.updated.length} 个产品`]
    if (merged.duplicates.length) parts.push(`${merged.duplicates.join('、')} 有多行同名，未更新`)
    ElMessage.success(`序时账导入完成：${parts.join('，')}`)
  }

  // ─── Persist / Save ──────────────────────────────────────────────────

  function persistRows(): void {
    const json = JSON.stringify(storedData.value)
    allResponses.value.set(STORAGE_KEY, {
      item_id: STORAGE_KEY,
      conclusion: null,
      remark: json,
    })
    debounceSave()
  }

  function debounceSave(): void {
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => {
      debounceTimer = null
      flushSave()
    }, 2000)
  }

  function flushSave(): void {
    const item = allResponses.value.get(STORAGE_KEY)
    if (!item) return
    try {
      window.dispatchEvent(new CustomEvent('d4:save-items', { detail: { items: [item] } }))
    } catch { /* silent */ }
  }

  /** 宿主 flushPendingSave 发来 d4:flush-pending 时，立即冲掉 debounce 确保数据落库。 */
  function flushPendingSave(): void {
    if (!debounceTimer) return
    clearTimeout(debounceTimer)
    debounceTimer = null
    flushSave()
  }

  registerPendingFlusher(flushPendingSave)

  function onHostFlushPending(): void {
    flushPendingSave()
  }

  // ─── Lifecycle ───────────────────────────────────────────────────────

  onMounted(() => {
    window.addEventListener('d4:flush-pending', onHostFlushPending)
  })

  // 切到 OO 时本 composable 会卸载；若这里 flush 旧 HTML 行，会与 OO→HTML apply
  // 竞态并盖掉镜像结果。未落库的编辑改由宿主 flushPendingSave / 显式 persist 负责。
  // 但监听器必须移除，防止泄漏。
  onBeforeUnmount(() => {
    window.removeEventListener('d4:flush-pending', onHostFlushPending)
    if (debounceTimer) {
      clearTimeout(debounceTimer)
      debounceTimer = null
    }
  })

  // ─── Return ──────────────────────────────────────────────────────────

  return {
    rows,
    filteredRows,
    subtotalRow,
    verificationRow,
    searchQuery,
    addRow,
    removeRow,
    updateCell,
    importFromLedger,
  }
}

export default useD4RevenueDetail
