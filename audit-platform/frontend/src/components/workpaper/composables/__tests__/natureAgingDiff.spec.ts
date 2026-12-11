import { describe, expect, it } from 'vitest'
import { natureAgingDiffWarning } from '../natureAgingDiff'

describe('natureAgingDiffWarning（D3-1 / F1-1 性质合计 vs 账龄合计）', () => {
  it('浮点累加尾差不提示（安徽【测试】实测 -7.450580596923828e-9）', () => {
    expect(natureAgingDiffWarning(-7.450580596923828e-9)).toBeNull()
    expect(natureAgingDiffWarning(0.004)).toBeNull()
    expect(natureAgingDiffWarning(Number.NaN)).toBeNull()
  })
  it('一分以上提示且保留两位', () => {
    expect(natureAgingDiffWarning(0.01)).toBe('性质分类合计≠账龄分类合计，差额：+0.01元')
    expect(natureAgingDiffWarning(-745544.6500000001)).toBe('性质分类合计≠账龄分类合计，差额：-745,544.65元')
  })
})
