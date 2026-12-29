/**
 * 截止前端统一（spec voucher-sampling-subject-rules 任务 8；R4.1 / R4.3 / R4.7 / R4.13）
 *
 * - cutoffStatusOf：与后端 cutoff_status_of 同语义（两侧都有按分处截止日两侧判；缺日期 = 待补单据日期）
 * - sideQueryRange：取侧 → 实际查询区间（与后端 side_window 同口径）
 * - 截止参数读写往返：window（L8-5 / D4-17/18）、k8（含旧 sampleDays 兼容、保存保留前后天数）
 * - L8 截止端点返回 → 页面条目字段映射
 */
import { describe, it, expect, vi } from 'vitest'
import { ref } from 'vue'
import fc from 'fast-check'
import { cutoffStatusOf, sideQueryRange, PENDING_DOCUMENT_DATE } from '../cutoffJudgment'
import {
  DEFAULT_WINDOW_SIDE, directionFilterOf, mergeK8Criteria, mergeWindowParams, readK8Criteria, readWindowParams,
} from '../cutoffParams'
import { collectIndexedCutoffRows, ledgerEntriesFromCutoffApi, sectionSide, useL8CutoffTest } from '../useL8CutoffTest'

const END = '2025-12-31'

function shift(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

describe('cutoffStatusOf（R4.7）', () => {
  it('两侧日期分处截止日两侧 ⇒ 可能跨期；同侧 ⇒ 正常', () => {
    expect(cutoffStatusOf('2025-12-30', '2026-01-02', END)).toBe('可能跨期')
    expect(cutoffStatusOf('2026-01-02', '2025-12-30', END)).toBe('可能跨期')
    expect(cutoffStatusOf('2025-12-31', '2025-12-20', END)).toBe('正常') // 截止日当天算期内
    expect(cutoffStatusOf('2026-01-03', '2026-01-02', END)).toBe('正常')
  })

  it('缺单据日期（或日期非法）⇒ 待补单据日期，不判正常也不判跨期', () => {
    expect(cutoffStatusOf('2026-01-02', null, END)).toBe(PENDING_DOCUMENT_DATE)
    expect(cutoffStatusOf('2026-01-02', '', END)).toBe(PENDING_DOCUMENT_DATE)
    expect(cutoffStatusOf('2026-01-02', '2025-02-30', END)).toBe(PENDING_DOCUMENT_DATE)
    expect(cutoffStatusOf('', '2025-12-30', END)).toBe(PENDING_DOCUMENT_DATE)
    expect(cutoffStatusOf('2026-01-02', '2025-12-30', '')).toBe(PENDING_DOCUMENT_DATE)
  })

  it('带时间的日期串只看日期部分', () => {
    expect(cutoffStatusOf('2026-01-01T08:00:00', '2025-12-31T23:59:59', END)).toBe('可能跨期')
  })

  /** **Validates: Requirements 4.7** */
  it('性质：两侧都有时恒为 (凭证≤截止) ≠ (单据≤截止) 的判定', () => {
    fc.assert(fc.property(fc.integer({ min: -40, max: 40 }), fc.integer({ min: -40, max: 40 }), (v, d) => {
      const status = cutoffStatusOf(shift(END, v), shift(END, d), END)
      expect(status).toBe((v <= 0) !== (d <= 0) ? '可能跨期' : '正常')
    }), { numRuns: 5 })
  })
})

describe('sideQueryRange（R4.13 / ADR-8）', () => {
  it('pre = 截止日前 N 天到当天；post = 次日到后 M 天；both = 两侧', () => {
    expect(sideQueryRange(END, 5, 3, 'pre')).toEqual({ start: '2025-12-26', end: END })
    expect(sideQueryRange(END, 5, 3, 'post')).toEqual({ start: '2026-01-01', end: '2026-01-03' })
    expect(sideQueryRange(END, 5, 3, 'both')).toEqual({ start: '2025-12-26', end: '2026-01-03' })
  })

  it('跨月 / 闰年', () => {
    expect(sideQueryRange('2024-02-28', 1, 2, 'post')).toEqual({ start: '2024-02-29', end: '2024-03-01' })
  })
})

describe('截止表默认取侧（R4.13，与后端 BatchTarget.cutoff_side 同表）', () => {
  it('账到单据 pre、单据到账 post、L8-5 期前 / 期后固定', () => {
    for (const id of ['I2-13-rows', 'I6-5-rows', 'K8-6-rows', 'D4-17-rows']) expect(DEFAULT_WINDOW_SIDE[id]).toBe('pre')
    for (const id of ['I2-14-rows', 'I6-6-rows', 'K8-7-rows', 'D4-18-rows']) expect(DEFAULT_WINDOW_SIDE[id]).toBe('post')
    expect(sectionSide('pre-period')).toBe('pre')
    expect(sectionSide('post-period')).toBe('post')
  })
})

describe('directionFilterOf', () => {
  it('只认 debit / credit / all，别的字面量不当方向', () => {
    expect(directionFilterOf('debit')).toBe('debit')
    expect(directionFilterOf('credit')).toBe('credit')
    expect(directionFilterOf('all')).toBe('all')
    expect(directionFilterOf('both')).toBeUndefined()
    expect(directionFilterOf('')).toBeUndefined()
    expect(directionFilterOf(null)).toBeUndefined()
  })
})

describe('window 存法读写往返（L8-5 / D4-17 / D4-18）', () => {
  it('没保存过 ⇒ 前后各 5 天、该表默认取侧、排除结转凭证', () => {
    expect(readWindowParams(null, 'post')).toEqual({
      daysBefore: 5, daysAfter: 5, windowSide: 'post', excludeClosing: true, amountMin: 0,
    })
  })

  it('读写往返：写回只改窗口字段，其他字段原样保留；超范围天数按 1~60 限定', () => {
    const stored = JSON.stringify({ daysBefore: 7, daysAfter: 2, windowSide: 'both', excludeClosing: false, amountMin: 100, note: '保留' })
    const params = readWindowParams({ remark: stored }, 'pre')
    expect(params).toEqual({ daysBefore: 7, daysAfter: 2, windowSide: 'both', excludeClosing: false, amountMin: 100 })
    const merged = mergeWindowParams(stored, { ...params, daysBefore: 90, windowSide: 'pre' })
    expect(merged).toMatchObject({ daysBefore: 60, daysAfter: 2, windowSide: 'pre', excludeClosing: false, note: '保留' })
    expect(readWindowParams(JSON.stringify(merged), 'post').windowSide).toBe('pre')
  })
})

describe('k8 存法读写往返（K8-6 / K8-7）', () => {
  it('旧版只有 sampleDays ⇒ 前后都取它', () => {
    const c = readK8Criteria(JSON.stringify({ sampleDays: 7, sampleCount: 3, firstEngagement: true }), 'pre')
    expect(c).toEqual({ daysBefore: 7, daysAfter: 7, windowSide: 'pre', excludeClosing: true, sampleCount: 3, firstEngagement: true })
  })

  it('保存保留前后天数（不再只写 sampleDays 冲掉 daysBefore / daysAfter）', () => {
    const stored = JSON.stringify({ sampleDays: 5, daysBefore: 3, daysAfter: 8, excludeClosing: false, amountMin: 50 })
    const c = readK8Criteria({ remark: stored }, 'post')
    expect([c.daysBefore, c.daysAfter, c.excludeClosing]).toEqual([3, 8, false])
    const merged = mergeK8Criteria(stored, { ...c, sampleCount: 4 })
    expect(merged).toMatchObject({ daysBefore: 3, daysAfter: 8, excludeClosing: false, amountMin: 50, sampleCount: 4 })
    // 前后不等：旧 sampleDays 保留原值（与后端 merge_cutoff_criteria 一致）
    expect(merged.sampleDays).toBe(5)
    const back = readK8Criteria(JSON.stringify(merged), 'post')
    expect([back.daysBefore, back.daysAfter, back.sampleCount]).toEqual([3, 8, 4])
  })

  it('前后相同时同步旧 sampleDays', () => {
    const merged = mergeK8Criteria(null, readK8Criteria(null, 'pre'))
    expect(merged).toMatchObject({ daysBefore: 5, daysAfter: 5, sampleDays: 5, windowSide: 'pre', excludeClosing: true })
  })
})

describe('L8 截止端点返回 → 页面条目（任务 7 发现：原读 data.data 与 date / amount，拿不到任何结果）', () => {
  it('读 entries，字段 voucher_date / debit_amount / credit_amount / booking_period 映射正确', () => {
    const entries = ledgerEntriesFromCutoffApi({
      entries: [
        { voucher_no: '3', voucher_date: '2025-12-29', summary: '利息', debit_amount: 120.5, credit_amount: 0,
          account_code: '560301', booking_period: '2025-12', attribution_period: '' },
        { voucher_no: '4', voucher_date: '2026-01-02', summary: '利息收入冲减', debit_amount: 0, credit_amount: 30,
          account_code: '560301', booking_period: '2026-01', attribution_period: '' },
      ],
      total_count: 2,
    })
    expect(entries).toEqual([
      { voucherNo: '3', date: '2025-12-29', summary: '利息', amount: 120.5, attributionPeriod: '', bookingPeriod: '2025-12', counterAccount: '560301' },
      { voucherNo: '4', date: '2026-01-02', summary: '利息收入冲减', amount: 30, attributionPeriod: '', bookingPeriod: '2026-01', counterAccount: '560301' },
    ])
  })

  it('没有 entries ⇒ 空列表；缺入账期间时按凭证日期补', () => {
    expect(ledgerEntriesFromCutoffApi({ data: [] })).toEqual([])
    expect(ledgerEntriesFromCutoffApi(null)).toEqual([])
    expect(ledgerEntriesFromCutoffApi({ entries: [{ voucher_no: '1', voucher_date: '2025-12-30', debit_amount: 1 }] })[0].bookingPeriod)
      .toBe('2025-12')
  })
})

describe('L8-5 抽凭行的 `_gt`（含选取原因 why）读入、改格子保存后仍在（R6.2 / R6.3）', () => {
  it('一键抽凭写的行读回带 `_gt`，改应归属期间后保存的 JSON 原样带回', () => {
    const gt = { vk: '["2025","001","2025-12-29","记","3"]', lfp: 'fp-l8', b: 'b-1', src: ['engine'], why: 'cutoff' }
    const responses = new Map([
      ['L8-5-pre-period-row-0', { remark: JSON.stringify({ voucherDate: '2025-12-29', voucherNo: '3', voucherAmount: 120.5, _gt: gt }) }],
    ])
    const pre = ref(collectIndexedCutoffRows(responses, 'L8-5-pre-period-row-'))
    expect(pre.value[0]._gt).toMatchObject({ why: 'cutoff' })
    const debouncedSave = vi.fn()
    const api = useL8CutoffTest({ debouncedSave, allResponses: ref(new Map()) } as never, pre, ref([]))
    api.updateRow('pre-period', 0, 'attributionPeriod', '2025-12')
    const saved = JSON.parse(debouncedSave.mock.calls.at(-1)![1].remark)
    expect(debouncedSave.mock.calls.at(-1)![0]).toBe('L8-5-pre-period-row-0')
    expect(saved.attributionPeriod).toBe('2025-12')
    expect(saved._gt).toEqual(gt)
  })
})
