import { describe, expect, it } from 'vitest'
import { summarizePushStep } from '../useChainExecution'

// spec trim-refresh-sampling-defect-closure R2.2：统一刷新的推送步写进已裁剪页签的格如实列出
describe('summarizePushStep 写进已裁剪页签', () => {
  it('有被裁写入时列出格数与页签', () => {
    const text = summarizePushStep({
      written: 12, unchanged: 3, trimmed_write_count: 4,
      trimmed_writes: [{ sheet_code: 'K8-5' }, { sheet_code: 'K8-5' }, { sheet_code: 'E1-31' }],
    })
    expect(text).toBe('写入 12 项，未变化 3 项；4 格写进了已裁剪的页签（K8-5、E1-31 等）')
  })

  it('没有被裁写入时不加这句', () => {
    expect(summarizePushStep({ written: 1, unchanged: 0, trimmed_write_count: 0, trimmed_writes: [] }))
      .toBe('写入 1 项，未变化 0 项')
  })
})
