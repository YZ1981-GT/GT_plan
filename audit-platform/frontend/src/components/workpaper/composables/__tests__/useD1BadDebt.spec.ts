/**
 * D1-4 坏账准备明细表 ↔ D1-15 ECL 测算差异（真实 composable）
 *
 * spec: d1-formula-management-and-save-integrity-closure R1（2026-12-09）
 *
 * 原测试只验证一份本地复制的公式（与 composable 无关，恒绿）；页面又恒传 eclTestTotal = 0，
 * 只要本表有余额就提示差异。现口径：差异 = D1-15 ECL 应计提合计 − 本表小计期末审定，
 * D1-15 未测算（null）不提示。
 */
import { describe, it, expect, vi } from 'vitest'
import { ref } from 'vue'
import { useD1BadDebt } from '../useD1BadDebt'

function mount(eclTestTotal: number | null, closing: number) {
  const allResponses = ref(new Map<string, any>([
    ['D1-bd-portfolio-rows', {
      item_id: 'D1-bd-portfolio-rows',
      conclusion: null,
      remark: JSON.stringify([{ rowId: 'fixed-portfolio', label: '按组合计提', priorUnadjusted: closing }]),
    }],
  ]))
  return useD1BadDebt({
    allResponses,
    wpId: ref('wp'),
    projectId: ref('p'),
    saveImmediate: vi.fn().mockResolvedValue(undefined),
    isReadonly: ref(false),
    eclTestTotal: ref(eclTestTotal),
  } as any)
}

describe('D1-4 与 D1-15 ECL 测算差异', () => {
  it('D1-15 未测算 ⇒ 不比较、不提示', () => {
    const api = mount(null, 150)
    expect(api.eclDifference.value).toBeNull()
    expect(api.eclWarning.value).toBeNull()
  })

  it('差异 = ECL 应计提 − 本表期末审定（正值表示少提）', () => {
    const api = mount(200, 150)
    expect(api.subtotalRow.value.currentAudited).toBeCloseTo(150, 2)
    expect(api.eclDifference.value).toBeCloseTo(50, 2)
    expect(api.eclWarning.value).toContain('+50.00')
  })

  it('多提时为负', () => {
    const api = mount(100, 150)
    expect(api.eclDifference.value).toBeCloseTo(-50, 2)
    expect(api.eclWarning.value).toContain('-50.00')
  })

  it('半分以内视为一致', () => {
    const api = mount(150.004, 150)
    expect(api.eclWarning.value).toBeNull()
  })
})
