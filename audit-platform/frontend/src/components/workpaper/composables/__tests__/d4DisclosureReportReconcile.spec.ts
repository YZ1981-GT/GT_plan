/**
 * D4 附注「报表校对」：本表 (1) 收入合计取试算表，另一侧取明细按审定表派生行口径汇总的审定数。
 *
 * 原先两侧都取试算表同一个数，差异恒 0（2026-12-16 公式中心推广批 1 发现）。
 */
import { describe, it, expect } from 'vitest'
import { effectScope, ref } from 'vue'
import { useD4Disclosure } from '../useD4Disclosure'

const J = (v: unknown) => JSON.stringify(v)

function setup(remarks: Record<string, string>, variant: 'listed' | 'soe' = 'listed') {
  const map = new Map<string, any>(Object.entries(remarks).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }]))
  const scope = effectScope(true)
  const d4 = scope.run(() => useD4Disclosure({
    allResponses: ref(map), wpId: ref('wp-d4'), projectId: ref('p1'), variant,
    saveBatch: () => {}, isReadonly: ref(false), auditYear: ref<number | null>(2025),
  }))!
  return { d4, stop: () => scope.stop() }
}

/** 试算表缓存：主营 1000 + 其他 200 */
const tbCache = (variant: 'listed' | 'soe') => ({
  [`D4-disc-${variant}-tb-balances`]: J({ revenue_6001: 1000, revenue_6051: 200, _refreshTime: '2026-12-16T00:00:00Z' }),
})

describe('D4 附注报表校对', () => {
  it.each(['listed', 'soe'] as const)('%s：明细审定合计与试算表一致时差异为 0', (variant) => {
    const { d4, stop } = setup({
      ...tbCache(variant),
      'D4-2-rows': J([{ product: '甲产品', months: [500, 400, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], auditAdjustment: 100 }]),
      'D4-3-rows': J([{ item: '租赁', currentUnadjusted: 200, currentAdjustment: 0 }]),
    }, variant)
    try {
      expect(d4.reportReconcile.value).toEqual({ hasDetail: true, detailAudited: 1200, pageTotal: 1200, diff: 0 })
    } finally { stop() }
  })

  it('明细改过、试算表还是旧数时报出差异', () => {
    const { d4, stop } = setup({
      ...tbCache('listed'),
      'D4-2-rows': J([{ product: '甲产品', months: [500, 400, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], auditAdjustment: 150 }]),
      'D4-3-rows': J([{ item: '租赁', currentUnadjusted: 200, currentAdjustment: -20 }]),
    })
    try {
      const r = d4.reportReconcile.value
      expect(r.detailAudited).toBe(1230)
      expect(r.pageTotal).toBe(1200)
      expect(r.diff).toBe(30)
    } finally { stop() }
  })

  it('没有明细时标记不可校对', () => {
    const { d4, stop } = setup(tbCache('listed'))
    try {
      expect(d4.reportReconcile.value).toEqual({ hasDetail: false, detailAudited: 0, pageTotal: 1200, diff: -1200 })
    } finally { stop() }
  })
})
