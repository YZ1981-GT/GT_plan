import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { postSamplingWindow } from '../postSamplingWindow'

describe('postSamplingWindow', () => {
  it('资产负债表日次日起 90 天，平年落到 3 月 31 日', () => {
    expect(postSamplingWindow('2025-12-31')).toEqual({
      dateFrom: '2026-01-01',
      dateTo: '2026-03-31',
    })
  })

  it('跨闰年 2 月时少一天，与日期加法一致', () => {
    expect(postSamplingWindow('2023-12-31')).toEqual({
      dateFrom: '2024-01-01',
      dateTo: '2024-03-30',
    })
  })

  it('非法日期不给窗口', () => {
    expect(postSamplingWindow('')).toBeNull()
    expect(postSamplingWindow('2025-02-31')).toBeNull()
  })
})

describe('期后抽凭不再传次年', () => {
  const root = resolve(__dirname, '..', '..')

  it('G3 / G6 用审计年度和日期窗口', () => {
    const g3 = readFileSync(resolve(root, 'g3-dividend-receivable/G3TabCalcCheck.vue'), 'utf8')
    const g6 = readFileSync(resolve(root, 'g6-other-bond-investment-ecl/voucher/G6TabVoucherCheck.vue'), 'utf8')
    expect(g3).not.toContain('subsequentSamplingYear')
    expect(g3).toContain('postSamplingWindow')
    expect(g3).toContain(':year="auditYearNumber"')
    expect(g6).not.toContain("activePeriod.value === 'post' ? y + 1")
    expect(g6).toContain('postSamplingWindow')
    expect(g6).toContain(':initial-config-patch="postSamplingPatch"')
  })
})
