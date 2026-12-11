import { describe, expect, it } from 'vitest'
import { estimatePrompt, parseEstimateResponse } from '../d3EstimateNatureAging'

describe('d3EstimateNatureAging', () => {
  it('解析信封里的统计并给出成功提示', () => {
    const o = parseEstimateResponse({ data: { code: 200, data: {
      status: 'estimated', nature_filled: { 其他: 650, 预收销售固定资产款: 4 },
      aging_estimated: { ledger_fifo: 500, opening_only: 154 }, prior_assumed: 300, no_ledger_count: 81,
    } } })
    expect(o).toMatchObject({ status: 'estimated', natureFilled: 654, agingEstimated: 654, priorAssumed: 300, noLedger: 81 })
    const p = estimatePrompt(o)
    expect(p.level).toBe('success')
    expect(p.text).toContain('款项性质 654 行')
    expect(p.text).toContain('81 行序时账里没有该单位')
  })

  it('未改动 / 冲突 / 未知状态各有提示', () => {
    expect(estimatePrompt(parseEstimateResponse({ data: { status: 'unchanged', reason: '都已填写' } })))
      .toEqual({ level: 'info', text: '都已填写' })
    expect(estimatePrompt(parseEstimateResponse({ status: 'conflict', reason: '刚被修改' })).level).toBe('warning')
    expect(parseEstimateResponse({ data: { status: 'weird' } }).status).toBe('error')
  })
})
