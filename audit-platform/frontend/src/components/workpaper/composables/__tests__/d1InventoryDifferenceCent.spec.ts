/**
 * D1-10 监盘差异按分判断（spec consol-note-d1-refresh-integrity 任务 4 隔离样本实测）。
 *
 * 审定表期末未审由「期初 + 增加 − 减少」浮点算出（131,550,200.96 − 111,341,002.78 = 20,209,198.179999992），
 * 监盘金额录 20,209,198.18 时差额是 1e-9 量级：原先 `差额 !== 0` 判有差异、差异格显示 0.00 却标红。
 * 后端勾稽 `d1_extra_checks._inventory_check` 同口径（|差额| ≤ 0.005 为一致）。
 */
import { ref, type Ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'

import { useD1InventoryCount } from '../useD1InventoryCount'
import type { ChecklistResponse } from '../useD1FormData'

function setup(amount: number) {
  const map = new Map<string, ChecklistResponse>()
  map.set('D1-adj-rows', {
    item_id: 'D1-adj-rows',
    conclusion: null,
    remark: JSON.stringify([{ rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual',
      'current-unadj': 131550200.96 - 111341002.78 }]),
  } as ChecklistResponse)
  map.set('D1-inventory-rows', {
    item_id: 'D1-inventory-rows', conclusion: null, remark: JSON.stringify([{ id: 'inv-1', amount }]),
  } as ChecklistResponse)
  const allResponses = ref(map) as Ref<Map<string, ChecklistResponse>>
  return useD1InventoryCount({
    allResponses, wpId: ref('wp-1'), projectId: ref('proj-1'),
    saveImmediate: vi.fn(), saveDebouncedText: vi.fn(), isReadonly: ref(false),
  } as never)
}

describe('D1-10 监盘差异按分判断', () => {
  it('金额到分相同（浮点差额 1e-9）⇒ 无差异', () => {
    const api = setup(20209198.18)
    expect(api.differenceAmount.value).not.toBe(0)
    expect(Math.abs(api.differenceAmount.value)).toBeLessThan(1e-6)
    expect(api.hasDifference.value).toBe(false)
  })

  it('差 1 分 ⇒ 有差异', () => {
    expect(setup(20209198.19).hasDifference.value).toBe(true)
    expect(setup(20209198.17).hasDifference.value).toBe(true)
  })
})
