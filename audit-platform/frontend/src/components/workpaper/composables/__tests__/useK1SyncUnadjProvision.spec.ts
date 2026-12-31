/**
 * 「从 K1-2 同步未审数」：K1-2 一户坏账准备都没填时不拿 0 覆盖 K1-1 的坏账准备（spec trim-review-residual-fixes R2.3）。
 *
 * K1-2 明细从辅助余额导入时每户坏账准备都是占位 0（辅助余额没有坏账维度）；原先同步把 0 写进 K1-1 坏账准备与
 * 账龄 / 性质坏账分布，抹掉按试算表 1231-03 列示的数。
 */
import { describe, it, expect } from 'vitest'
import { ref } from 'vue'
import { useK1Adjudication } from '../useK1Adjudication'

function setup(provisions: number[]) {
  const map = ref(new Map<string, any>())
  map.value.set('K1-1-baddebt-r1-unadj', { item_id: 'K1-1-baddebt-r1-unadj', remark: '256991.24' })
  map.value.set('K1-2-detail-rows', {
    remark: JSON.stringify(provisions.map((p, i) => ({
      endBalance: 1000 * (i + 1), badDebtProvision: p, stage: 1, nature: '往来款',
      agingAudited: { within1y: 1000 * (i + 1) },
    }))),
  })
  const saved: string[] = []
  const api = useK1Adjudication({
    wpId: ref('wp1'), projectId: ref('p1'), allResponses: map, onSave: (id) => saved.push(id),
  })
  return { map, saved, api }
}

describe('useK1Adjudication.syncUnadjFromK12 坏账准备', () => {
  it('K1-2 没填坏账准备：原值照常同步，坏账准备与坏账分布不写、提示原因', () => {
    const { map, saved, api } = setup([0, 0, 0])
    const res = api.syncUnadjFromK12()
    expect(res.applied).toBe(true)
    expect(res.message).toContain('K1-2 没填坏账准备')
    expect(map.value.get('K1-1-baddebt-r1-unadj')?.remark).toBe('256991.24')
    expect(map.value.get('K1-1-receivable-r1-unadj')?.remark).toBe('6000')
    // 组合名称（`K1-1-baddebt-r{i}-label`）照常补；不写的是坏账准备三组未审数
    expect(saved.some((id) => /^K1-1-(baddebt|aging-prov|nature-prov)-.+-unadj$/.test(id))).toBe(false)
    expect(saved).toContain('K1-1-receivable-r1-unadj')
  })

  it('K1-2 填了任何一户坏账准备：按明细汇总覆盖', () => {
    const { map, saved, api } = setup([0, 30, 0])
    const res = api.syncUnadjFromK12()
    expect(res.message).not.toContain('K1-2 没填坏账准备')
    expect(map.value.get('K1-1-baddebt-r1-unadj')?.remark).toBe('30')
    expect(saved).toContain('K1-1-baddebt-r1-unadj')
  })
})
