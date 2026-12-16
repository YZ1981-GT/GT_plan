/**
 * useD4PriceWriteback — D4 价格分析异常回标接收端（方案 C 的"回写"侧）
 *
 * spec: .kiro/specs/d4-price-analysis-writeback-linkage/ Req 4 / Property 3
 *
 * D4-10/D4-11 识别的价格异常客户/产品经 eventBus `d4:price-abnormal` 发出，本 composable 是**真实接收端**：
 * - D4-11 产品价格异常 → 按品种 `product` 写回 D4-2 主营明细（D4-2-rows）对应行的 `priceAbnormal`；
 * - D4-10 客户价格异常 → 按客户名 `name` 写回 D4-9 重要客户结构本期客户行（D4-9-data.current.rows）的 `priceAbnormal`。
 *
 * 🔴 D4-10 原先也按「D4-2 行的 product === 客户名」回标 D4-2：那是 D4-9 客户名还派生自 D4-2 产品名时的设计。
 *    D4-9 客户改按 6001 客户辅助余额写入后，客户名对不上产品名，D4-10 的标记基本落不到行上
 *    （2026-12-16 公式中心推广批 1 发现）。现改回标 D4-9，并顺手清掉 D4-2 行上残留的 D4-10 标记。
 *
 * 幂等（Property 3）：payload.items 为该来源**当前全部**异常项，接收端按 wpCode
 * 覆盖该来源标记集（非追加）；items 为空 = 清除该来源全部标记。目标行缺失静默跳过。
 */
import { onScopeDispose, type Ref } from 'vue'
import { eventBus } from '@/utils/eventBus'
import type { ChecklistResponse } from './useD4FormData'

const D4_2_ROWS_KEY = 'D4-2-rows'
const D4_9_DATA_KEY = 'D4-9-data'

/** 行上的价格异常标记：D4-2 行 { 'D4-11': 差异率 }，D4-9 客户行 { 'D4-10': 差异率 } */
export type PriceAbnormalMark = Record<string, number>

interface D4PriceAbnormalPayload {
  wpCode: 'D4-10' | 'D4-11'
  targetKey: 'customer' | 'product'
  items: Array<{ name: string; diffPct: number }>
  timestamp?: number
}

export interface UseD4PriceWritebackOptions {
  allResponses: Ref<Map<string, ChecklistResponse>>
  /** 保存回调（宿主 flushSave / d4:save-items）；不传则仅更新内存 Map */
  onPersist?: (item: ChecklistResponse) => void
}

/**
 * 纯函数：把某来源(wpCode)的异常项集合写回行数组，返回是否有变化（供守卫直接测）。
 * `nameField` = 行上与异常项名称比对的字段：D4-2 主营明细是 `product`，D4-9 客户行是 `name`。
 */
export function applyPriceAbnormal(
  rows: Array<Record<string, any>>,
  wpCode: string,
  items: Array<{ name: string; diffPct: number }>,
  nameField: 'product' | 'name' = 'product',
): boolean {
  const byName = new Map(items.map(i => [String(i.name || '').trim(), i.diffPct]))
  let changed = false
  for (const row of rows) {
    const name = String(row[nameField] ?? '').trim()
    const mark: PriceAbnormalMark = (row.priceAbnormal && typeof row.priceAbnormal === 'object')
      ? { ...row.priceAbnormal }
      : {}
    const had = wpCode in mark
    if (name && byName.has(name)) {
      const pct = byName.get(name)!
      if (mark[wpCode] !== pct) { mark[wpCode] = pct; changed = true }
    } else if (had) {
      // 该行不再异常（本来源）→ 清除本来源标记（幂等：空集清除）
      delete mark[wpCode]
      changed = true
    }
    if (Object.keys(mark).length > 0) row.priceAbnormal = mark
    else if ('priceAbnormal' in row) { delete row.priceAbnormal; }
  }
  return changed
}

function parseRemark(resp: ChecklistResponse | undefined): unknown {
  if (!resp?.remark) return undefined
  try {
    return JSON.parse(resp.remark)
  } catch {
    return undefined
  }
}

export function useD4PriceWriteback(options: UseD4PriceWritebackOptions) {
  const { allResponses, onPersist } = options

  function write(itemId: string, resp: ChecklistResponse, value: unknown): void {
    const next: ChecklistResponse = { item_id: itemId, conclusion: resp.conclusion ?? null, remark: JSON.stringify(value) }
    allResponses.value.set(itemId, next)
    onPersist?.(next)
  }

  /** D4-2 主营明细：按品种回标；D4-2 未编制 → 无目标行，静默跳过（Req 4.4） */
  function markD42(wpCode: string, items: D4PriceAbnormalPayload['items']): void {
    const resp = allResponses.value.get(D4_2_ROWS_KEY)
    const rows = parseRemark(resp)
    if (!resp || !Array.isArray(rows)) return
    if (applyPriceAbnormal(rows, wpCode, items, 'product')) write(D4_2_ROWS_KEY, resp, rows)
  }

  /** D4-9 重要客户结构本期客户行：按客户名回标；D4-9 还没有本期客户行 → 静默跳过 */
  function markD49Customers(items: D4PriceAbnormalPayload['items']): void {
    const resp = allResponses.value.get(D4_9_DATA_KEY)
    const data = parseRemark(resp) as { current?: { rows?: unknown } } | undefined
    const rows = data && typeof data === 'object' && !Array.isArray(data) ? data.current?.rows : undefined
    if (!resp || !Array.isArray(rows)) return
    if (applyPriceAbnormal(rows, 'D4-10', items, 'name')) write(D4_9_DATA_KEY, resp, data)
  }

  function handler(payload: D4PriceAbnormalPayload | undefined): void {
    if (!payload || (payload.wpCode !== 'D4-10' && payload.wpCode !== 'D4-11')) return
    const items = Array.isArray(payload.items) ? payload.items : []
    if (payload.wpCode === 'D4-11') {
      markD42('D4-11', items)
      return
    }
    markD42('D4-10', []) // 旧版本写在 D4-2 行上的 D4-10 标记一并清掉
    markD49Customers(items)
  }

  eventBus.on('d4:price-abnormal', handler as any)
  // onScopeDispose：组件卸载与 effectScope 停止都会触发（onBeforeUnmount 在 effectScope 里不触发，处理器会一直挂着）
  onScopeDispose(() => {
    eventBus.off('d4:price-abnormal', handler as any)
  })

  return { handler }
}

export default useD4PriceWriteback
