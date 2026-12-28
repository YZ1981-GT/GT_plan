import { describe, expect, it } from 'vitest'
import { formatImpactPreview } from '../formulaImpact'

describe('formatImpactPreview', () => {
  it('展示直接引用数量、前五项与未纳入域', () => {
    const text = formatImpactPreview({
      downstream_total: 2,
      downstream: [{ label: '报表 BS-003' }, { label: '附注 五、1' }],
      unavailable_domains: [{ label: '附注' }],
    })
    expect(text).toBe('影响范围：识别到直接引用 2 项（报表 BS-003、附注 五、1）；未纳入：附注')
  })

  it('超过五项提示等', () => {
    const text = formatImpactPreview({
      downstream_total: 7,
      downstream: [{ label: 'A' }, { label: 'B' }, { label: 'C' }, { label: 'D' }, { label: 'E' }, { label: 'F' }],
    })
    expect(text).toBe('影响范围：识别到直接引用 7 项（A、B、C、D、E等）')
  })

  it('零引用与查询不完整', () => {
    expect(formatImpactPreview({ downstream_total: 0, downstream: [] })).toBe('影响范围：未识别到下游引用')
    expect(formatImpactPreview({})).toBe('影响范围：依赖查询未返回完整结果，请人工核对')
  })
})
