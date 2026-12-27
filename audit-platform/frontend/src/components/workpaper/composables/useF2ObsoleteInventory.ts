/**
 * useF2ObsoleteInventory — F2-48 长库龄/呆滞/超过保质期存货明细表
 */
import { ref, computed, watch, onBeforeUnmount, type Ref } from 'vue'
import { registerPendingFlusher } from '@/components/workpaper/sync/pendingWrites'
import { readValRowJson, type ChecklistResponse } from './useF2ValuationFormData'
import {
  defaultObsoleteSheet,
  enrichObsoleteItems,
  calcObsoleteTotals,
  migrateObsoleteSheet,
  emptyObsoleteItem,
  type ObsoleteInventorySheet,
  type ObsoleteInventoryItem,
  type ImpairmentAging,
} from './useF2ObsoleteInventoryFormulas'

/**
 * @deprecated 兼容旧引用。bookCost = 旧行模型的账面成本（新模型存单价，updateRow 按数量折算）
 */
export type ObsoleteInventoryRow = ObsoleteInventoryItem & { rowId?: string; bookCost?: number }
export const DISPOSAL_OPTIONS = ['正常销售', '促销', '报废', '退货', '转跌价'] as const

const ROWS_KEY = 'F2-48-rows'
const NOTE_KEY = 'F2-48-note'

export function useF2ObsoleteInventory(options: {
  allResponses: Ref<Map<string, ChecklistResponse>>
  isReadonly?: Ref<boolean>
}) {
  const { allResponses, isReadonly } = options
  const readonly = isReadonly ?? ref(false)
  let debounceTimer: ReturnType<typeof setTimeout> | null = null

  const sheet = ref<ObsoleteInventorySheet>(defaultObsoleteSheet())
  const auditNote = ref('')

  function load(): void {
    const raw = readValRowJson(allResponses.value.get(ROWS_KEY))
    // 自回声守卫：persist() 写回后 watcher 会再次触发 load，
    // 若内容与内存一致则跳过，避免 migrate 的空行裁剪吃掉刚新增的空行。
    if (raw && raw === JSON.stringify(sheet.value)) return
    if (raw) {
      try {
        const parsed = JSON.parse(raw)
        const migrated = migrateObsoleteSheet(parsed)
        if (migrated) {
          const beforeCount = Array.isArray(parsed?.products)
            ? parsed.products.length
            : (Array.isArray(parsed) ? parsed.length : 0)
          sheet.value = migrated
          // 裁掉历史预留空行后写回，避免刷新又还原
          if (!readonly.value && beforeCount > migrated.products.length) {
            allResponses.value.set(ROWS_KEY, {
              item_id: ROWS_KEY,
              conclusion: null,
              remark: JSON.stringify(migrated),
            })
            if (debounceTimer) clearTimeout(debounceTimer)
            debounceTimer = setTimeout(() => {
              debounceTimer = null
              flushSave()
            }, 2000)
          }
        }
      } catch { /* ignore */ }
    }
    auditNote.value = allResponses.value.get(NOTE_KEY)?.remark || ''
  }

  watch(() => allResponses.value.get(ROWS_KEY)?.remark, load, { immediate: true })
  watch(() => allResponses.value.get(NOTE_KEY)?.remark, (v) => { auditNote.value = v || '' }, { immediate: true })

  const enrichedProducts = computed(() => enrichObsoleteItems(sheet.value.products))
  const enrichedRows = enrichedProducts

  const columnTotals = computed(() => calcObsoleteTotals(enrichedProducts.value))

  const summary = computed(() => ({
    longAgeCount: enrichedProducts.value.filter((r) => r.isLongAge).length,
    obsoleteCount: enrichedProducts.value.filter((r) =>
      r.impairmentSigns.includes('呆滞') || r.impairmentSigns.includes('冷背'),
    ).length,
    expiredCount: enrichedProducts.value.filter((r) =>
      r.impairmentSigns.includes('超保质期') || r.impairmentSigns.includes('过时'),
    ).length,
    impairmentTotal: columnTotals.value.provisionAmount,
    agingMismatchCount: enrichedProducts.value.filter((r) => r.agingMismatch).length,
  }))

  function flushSave(): void {
    const items = [
      allResponses.value.get(ROWS_KEY),
      allResponses.value.get(NOTE_KEY),
    ].filter(Boolean)
    if (items.length) window.dispatchEvent(new CustomEvent('f2-val:save-items', { detail: { items } }))
  }

  function flushPendingSave(): void {
    if (!debounceTimer) return
    clearTimeout(debounceTimer)
    debounceTimer = null
    flushSave()
  }

  registerPendingFlusher(flushPendingSave)

  function persist(): void {
    if (readonly.value) return
    allResponses.value.set(ROWS_KEY, {
      item_id: ROWS_KEY,
      conclusion: null,
      remark: JSON.stringify(sheet.value),
    })
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => {
      debounceTimer = null
      flushSave()
    }, 2000)
  }

  function updateProduct(id: string, patch: Partial<ObsoleteInventoryItem>): void {
    if (readonly.value) return
    sheet.value = {
      ...sheet.value,
      products: sheet.value.products.map((p) => (p.id === id ? { ...p, ...patch } : p)),
    }
    persist()
  }

  function updateRow(rowId: string, patch: Partial<ObsoleteInventoryRow>): void {
    const mapped: Partial<ObsoleteInventoryItem> = { ...patch }
    if (patch.rowId) mapped.id = patch.rowId
    if (patch.bookCost != null && patch.qty != null && patch.qty > 0) {
      mapped.unitPrice = patch.bookCost / patch.qty
    }
    updateProduct(rowId, mapped)
  }

  function updateAging(id: string, patch: Partial<ImpairmentAging>): void {
    const row = sheet.value.products.find((p) => p.id === id)
    if (!row || readonly.value) return
    updateProduct(id, { aging: { ...row.aging, ...patch } })
  }

  function addProduct(): void {
    if (readonly.value) return
    sheet.value = {
      ...sheet.value,
      products: [...sheet.value.products, emptyObsoleteItem()],
    }
    persist()
  }

  function addRow(): void {
    addProduct()
  }

  function removeProduct(id: string): void {
    if (readonly.value || sheet.value.products.length <= 1) return
    sheet.value = {
      ...sheet.value,
      products: sheet.value.products.filter((p) => p.id !== id),
    }
    persist()
  }

  function removeRow(rowId: string): void {
    removeProduct(rowId)
  }

  /**
   * Task 10: 从明细表(F2-3~F2-7)库龄自动提取呆滞候选。
   * 跨 F2-2~7 读 `-rows`，`isLongTermRow` 过滤(超3年)，按名称汇总标"候选"，
   * 不覆盖已录行。
   */
  function importCandidatesFromDetail(): void {
    if (readonly.value) return
    const map = allResponses.value
    const sheetCodes = ['F2-3', 'F2-4', 'F2-5', 'F2-6', 'F2-7']
    const candidates: Array<{ name: string; amount: number; qty: number; source: string }> = []
    for (const code of sheetCodes) {
      const raw = readValRowJson(map.get(`${code}-rows`))
      if (!raw) continue
      try {
        const rows = JSON.parse(raw) as any[]
        if (!Array.isArray(rows)) continue
        for (const r of rows) {
          // isLongTermRow：agingGt3 > 0 或 aging.over3/over5 > 0
          const gt3 = Number(r.agingGt3 ?? r.aging?.over3 ?? r.aging?.over5 ?? 0)
          if (gt3 <= 0) continue
          const name = String(r.itemName || '').trim()
          if (!name) continue
          candidates.push({
            name,
            amount: Number(r.closingAmt) || 0,
            qty: Number(r.closingQty) || 0,
            source: code,
          })
        }
      } catch { /* ignore */ }
    }
    if (candidates.length === 0) return
    // 按名称汇总
    const byName: Record<string, { amount: number; qty: number; sources: string[] }> = {}
    for (const c of candidates) {
      const key = c.name.toLowerCase()
      if (!byName[key]) byName[key] = { amount: 0, qty: 0, sources: [] }
      byName[key].amount += c.amount
      byName[key].qty += c.qty
      if (!byName[key].sources.includes(c.source)) byName[key].sources.push(c.source)
    }
    // 已有行名称集
    const existingNames = new Set(
      sheet.value.products.map((p) => (p.itemName || '').toLowerCase().trim()).filter(Boolean),
    )
    // 过滤已录
    const newEntries = Object.entries(byName).filter(([key]) => !existingNames.has(key))
    if (newEntries.length === 0) return
    const newProducts: ObsoleteInventoryItem[] = newEntries.map(([, val], i) => {
      const base = emptyObsoleteItem()
      // 取原始名称（从 candidates 里找）
      const original = candidates.find((c) => c.name.toLowerCase() === Object.keys(byName)[i + (Object.keys(byName).length - newEntries.length)])
      return {
        ...base,
        itemName: candidates.find((c) => c.name.toLowerCase() === newEntries[i][0])?.name || newEntries[i][0],
        bookCost: val.amount,
        qty: val.qty,
        unitPrice: val.qty > 0 ? val.amount / val.qty : 0,
        impairmentSigns: '库龄超期',
        remark: `来源: ${val.sources.join('/')}（从明细带入候选）`,
      }
    })
    sheet.value = {
      ...sheet.value,
      products: [...sheet.value.products, ...newProducts],
    }
    persist()
  }

  watch(auditNote, (val) => {
    if (readonly.value) return
    allResponses.value.set(NOTE_KEY, { item_id: NOTE_KEY, conclusion: null, remark: val })
    persist()
  })

  onBeforeUnmount(() => {
    if (debounceTimer) {
      clearTimeout(debounceTimer)
      flushSave()
    }
  })

  return {
    sheet,
    enrichedProducts,
    enrichedRows,
    columnTotals,
    summary,
    auditNote,
    updateProduct,
    updateRow,
    updateAging,
    addProduct,
    addRow,
    removeProduct,
    removeRow,
    importCandidatesFromDetail,
  }
}

export default useF2ObsoleteInventory
