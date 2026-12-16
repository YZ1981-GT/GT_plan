/**
 * d4PriceWritebackLinkage 守卫 —— D4-10/11 价格异常回标（方案 C 回写侧，非死代码）
 *
 * Spec: .kiro/specs/d4-price-analysis-writeback-linkage/ Property 3 / Requirements 4.1-4.5, 6.2
 *
 * 断言接线**行为**：emit d4:price-abnormal → 接收端真消费：
 * - D4-11（产品）→ 按 product 写回 D4-2-rows 行标记；
 * - D4-10（客户）→ 按客户名写回 D4-9-data 本期客户行标记（2026-12-16 起；原先按产品名回标 D4-2，客户名对不上）。
 * 幂等（同集重复不变、空集清除）；目标行缺失静默跳过。变异：删接收端 eventBus.on → 必红。
 */
import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import * as fc from 'fast-check'
import { ref, effectScope, type Ref } from 'vue'
import { eventBus } from '@/utils/eventBus'
import { applyPriceAbnormal, useD4PriceWriteback } from '../useD4PriceWriteback'
import type { ChecklistResponse } from '../useD4FormData'

// ─── 纯函数 applyPriceAbnormal（Property 3 幂等） ────────────────────────

describe('applyPriceAbnormal — 幂等回标（Property 3）', () => {
  const mkRows = () => [
    { rowId: 'r1', product: '产品A', months: [] },
    { rowId: 'r2', product: '产品B', months: [] },
    { rowId: 'r3', product: '产品C', months: [] },
  ]

  it('异常集写回对应行的 priceAbnormal[wpCode]', () => {
    const rows = mkRows()
    const changed = applyPriceAbnormal(rows, 'D4-11', [{ name: '产品A', diffPct: 0.35 }])
    expect(changed).toBe(true)
    expect((rows[0] as any).priceAbnormal).toEqual({ 'D4-11': 0.35 })
    expect((rows[1] as any).priceAbnormal).toBeUndefined()
  })

  it('幂等：同一异常集重复写入第二次无变化', () => {
    const rows = mkRows()
    applyPriceAbnormal(rows, 'D4-11', [{ name: '产品A', diffPct: 0.35 }])
    const changed2 = applyPriceAbnormal(rows, 'D4-11', [{ name: '产品A', diffPct: 0.35 }])
    expect(changed2).toBe(false)
    expect((rows[0] as any).priceAbnormal).toEqual({ 'D4-11': 0.35 })
  })

  it('空集清除该来源标记（Req 4.5）', () => {
    const rows = mkRows()
    applyPriceAbnormal(rows, 'D4-11', [{ name: '产品A', diffPct: 0.35 }])
    const changed = applyPriceAbnormal(rows, 'D4-11', [])
    expect(changed).toBe(true)
    expect((rows[0] as any).priceAbnormal).toBeUndefined()
  })

  it('清一个来源不影响同行另一来源的标记', () => {
    const rows = mkRows()
    ;(rows[0] as any).priceAbnormal = { 'D4-10': 0.3, 'D4-11': 0.15 }
    applyPriceAbnormal(rows, 'D4-10', [])
    expect((rows[0] as any).priceAbnormal).toEqual({ 'D4-11': 0.15 })
  })

  it('按 name 字段匹配客户行（D4-9 本期客户）', () => {
    const customers = [{ rowId: 'c1', name: '客户甲' }, { rowId: 'c2', name: '客户乙' }, { rowId: 'c3', name: '' }]
    const changed = applyPriceAbnormal(customers, 'D4-10', [{ name: '客户乙', diffPct: 0.25 }, { name: '', diffPct: 0.9 }], 'name')
    expect(changed).toBe(true)
    expect((customers[1] as any).priceAbnormal).toEqual({ 'D4-10': 0.25 })
    expect((customers[0] as any).priceAbnormal).toBeUndefined()
    expect((customers[2] as any).priceAbnormal).toBeUndefined() // 空名行不被空名异常项命中
  })

  it('目标行缺失（异常项 name 无对应产品）静默跳过（Req 4.4）', () => {
    const rows = mkRows()
    const changed = applyPriceAbnormal(rows, 'D4-11', [{ name: '不存在的产品', diffPct: 0.5 }])
    expect(changed).toBe(false)
    expect(rows.every(r => !(r as any).priceAbnormal)).toBe(true)
  })

  it('PBT: 标记集恰等于异常项名集（幂等收敛）', () => {
    fc.assert(
      fc.property(
        fc.uniqueArray(fc.constantFrom('产品A', '产品B', '产品C'), { minLength: 0, maxLength: 3 }),
        (names) => {
          const rows = mkRows()
          const items = names.map(name => ({ name, diffPct: 0.3 }))
          applyPriceAbnormal(rows, 'D4-11', items)
          const marked = rows.filter(r => (r as any).priceAbnormal?.['D4-11'] != null).map(r => r.product)
          expect(new Set(marked)).toEqual(new Set(names))
          // 重复一次幂等
          const changed2 = applyPriceAbnormal(rows, 'D4-11', items)
          expect(changed2).toBe(false)
        },
      ),
      { numRuns: 20 },
    )
  })
})

// ─── 接收端接线（emit → 真消费写回 allResponses） ────────────────────────

describe('useD4PriceWriteback — eventBus 接收端真接线（防死代码回归，Req 6.2）', () => {
  let responses: Ref<Map<string, ChecklistResponse>>
  let scope: ReturnType<typeof effectScope>
  let persisted: ChecklistResponse[]

  const d49 = () => JSON.parse(responses.value.get('D4-9-data')!.remark!)
  const d42 = () => JSON.parse(responses.value.get('D4-2-rows')!.remark!)

  beforeEach(() => {
    responses = ref(new Map<string, ChecklistResponse>())
    responses.value.set('D4-2-rows', {
      item_id: 'D4-2-rows', conclusion: null,
      remark: JSON.stringify([{ rowId: 'r1', product: '产品A', months: [] }, { rowId: 'r2', product: '产品B', months: [] }]),
    })
    responses.value.set('D4-9-data', {
      item_id: 'D4-9-data', conclusion: null,
      remark: JSON.stringify({
        current: { rows: [{ rowId: 'c1', name: '客户甲', amount: 100 }, { rowId: 'c2', name: '客户乙', amount: 50 }], totalAmount: 150 },
        prior: { rows: [{ rowId: 'p1', name: '客户甲', amount: 80 }], totalAmount: 80 },
      }),
    })
    persisted = []
    scope = effectScope()
    scope.run(() => useD4PriceWriteback({ allResponses: responses, onPersist: (i) => persisted.push(i) }))
  })

  afterEach(() => { scope.stop() })

  it('D4-10 客户异常 → 写回 D4-9 本期客户行，D4-2 与上期区不动', () => {
    eventBus.emit('d4:price-abnormal', { wpCode: 'D4-10', targetKey: 'customer', items: [{ name: '客户乙', diffPct: 0.4 }], timestamp: Date.now() })
    const data = d49()
    expect(data.current.rows[1].priceAbnormal).toEqual({ 'D4-10': 0.4 })
    expect(data.current.rows[0].priceAbnormal).toBeUndefined()
    expect(data.current.totalAmount).toBe(150)
    expect(data.prior.rows[0].priceAbnormal).toBeUndefined()
    expect(d42().every((r: any) => !r.priceAbnormal)).toBe(true)
    expect(persisted.map(p => p.item_id)).toEqual(['D4-9-data'])
  })

  it('D4-11 产品异常 → 写回 D4-2 产品行', () => {
    eventBus.emit('d4:price-abnormal', { wpCode: 'D4-11', targetKey: 'product', items: [{ name: '产品B', diffPct: 0.12 }], timestamp: Date.now() })
    expect(d42()[1].priceAbnormal).toEqual({ 'D4-11': 0.12 })
    expect(persisted.map(p => p.item_id)).toEqual(['D4-2-rows'])
  })

  it('D4-10 发出时清掉旧版本写在 D4-2 行上的 D4-10 标记，D4-11 标记保留', () => {
    responses.value.set('D4-2-rows', {
      item_id: 'D4-2-rows', conclusion: null,
      remark: JSON.stringify([{ rowId: 'r1', product: '客户甲', months: [], priceAbnormal: { 'D4-10': 0.4, 'D4-11': 0.15 } }]),
    })
    eventBus.emit('d4:price-abnormal', { wpCode: 'D4-10', targetKey: 'customer', items: [{ name: '客户甲', diffPct: 0.4 }], timestamp: Date.now() })
    expect(d42()[0].priceAbnormal).toEqual({ 'D4-11': 0.15 })
    expect(d49().current.rows[0].priceAbnormal).toEqual({ 'D4-10': 0.4 })
    expect(persisted.map(p => p.item_id).sort()).toEqual(['D4-2-rows', 'D4-9-data'])
  })

  it('D4-9 / D4-2 未编制 → 静默跳过不报错', () => {
    responses.value.delete('D4-9-data')
    responses.value.delete('D4-2-rows')
    expect(() => {
      eventBus.emit('d4:price-abnormal', { wpCode: 'D4-10', targetKey: 'customer', items: [{ name: 'X', diffPct: 0.9 }], timestamp: Date.now() })
      eventBus.emit('d4:price-abnormal', { wpCode: 'D4-11', targetKey: 'product', items: [{ name: 'X', diffPct: 0.9 }], timestamp: Date.now() })
    }).not.toThrow()
    expect(persisted).toHaveLength(0)
  })

  it('无变化不触发 onPersist（幂等：连发两次同集只落一次）', () => {
    const payload = { wpCode: 'D4-10' as const, targetKey: 'customer' as const, items: [{ name: '客户甲', diffPct: 0.4 }], timestamp: Date.now() }
    eventBus.emit('d4:price-abnormal', payload)
    eventBus.emit('d4:price-abnormal', { ...payload, timestamp: Date.now() + 1 })
    expect(persisted).toHaveLength(1)
  })
})
