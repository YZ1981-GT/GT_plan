/**
 * 截止面板参数保存（spec cutoff-panel-params-persistence）
 * F2 主窗翻转 / 反算，以及保存后重新挂载能读回。
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { ref } from 'vue'
import { f2SamplingDays, reverseF2Window } from '../composables/f2CutoffWindow'
import {
  readStoredPanelParams,
  toPanelParams,
  useCutoffAutoSampling,
  type CutoffConfig,
} from '../composables/useCutoffAutoSampling'

vi.mock('@/utils/http', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

describe('F2 主窗', () => {
  const meta = { sampleDaysBefore: '10', sampleDaysAfter: '8', sampleWindowMode: 'primary' }

  it('账→单侧重截止日前，对照窗不超过 2 天', () => {
    expect(f2SamplingDays(meta, 'voucher_to_source')).toEqual({ daysBefore: 10, daysAfter: 2 })
  })

  it('单→账侧重截止日后，对照窗不超过 2 天', () => {
    expect(f2SamplingDays(meta, 'source_to_voucher')).toEqual({ daysBefore: 2, daysAfter: 8 })
  })

  it('对称窗口前后取较大天数', () => {
    expect(f2SamplingDays({ ...meta, sampleWindowMode: 'symmetric' }, 'voucher_to_source'))
      .toEqual({ daysBefore: 10, daysAfter: 10 })
  })

  it('对照窗改到大于 2 天才写回并切到对称', () => {
    const stay = reverseF2Window({ daysBefore: 7, daysAfter: 2 }, meta, 'voucher_to_source')
    expect(stay.switchedToSymmetric).toBe(false)
    expect(stay.sampleDaysBefore).toBe('7')
    expect(stay.sampleDaysAfter).toBeUndefined()

    const flip = reverseF2Window({ daysBefore: 7, daysAfter: 4 }, meta, 'voucher_to_source')
    expect(flip).toMatchObject({
      sampleDaysBefore: '7',
      sampleDaysAfter: '4',
      sampleWindowMode: 'symmetric',
      switchedToSymmetric: true,
    })
  })

  it('单→账对照窗是截止日前', () => {
    const stay = reverseF2Window({ daysBefore: 1, daysAfter: 6 }, meta, 'source_to_voucher')
    expect(stay.switchedToSymmetric).toBe(false)
    expect(stay.sampleDaysAfter).toBe('6')
    expect(stay.sampleDaysBefore).toBeUndefined()
  })
})

describe('面板参数保存后重挂', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it('D2 / E1 用的 JSON 读回后，新实例看到上次改的天数和筛选项，不报告', () => {
    const onConfigChange = vi.fn()
    const first = useCutoffAutoSampling({
      projectId: ref('p'),
      year: ref(2025),
      workpaperId: ref('w'),
      accountCode: '1122',
      cutoffDirection: 'window',
      periodEnd: ref('2025-12-31'),
      onConfigChange,
    })
    first.config.value.daysBefore = 6
    first.config.value.summaryKeyword = '货款'
    vi.advanceTimersByTime(500)
    const stored = JSON.stringify(toPanelParams(first.config.value))
    expect(stored).not.toContain('1122')

    const again = useCutoffAutoSampling({
      projectId: ref('p'),
      year: ref(2025),
      workpaperId: ref('w'),
      accountCode: '1002',
      cutoffDirection: 'window',
      periodEnd: ref('2025-12-31'),
      persistedConfig: ref(readStoredPanelParams(stored)),
      onConfigChange,
    })
    expect(again.config.value.daysBefore).toBe(6)
    expect(again.config.value.summaryKeyword).toBe('货款')
    expect(again.config.value.accountCodes).toEqual(['1002'])
    vi.advanceTimersByTime(500)
    expect(onConfigChange).toHaveBeenCalledTimes(1)
  })

  it('读不到保存值时返回 null', () => {
    expect(readStoredPanelParams(null)).toBeNull()
    expect(readStoredPanelParams('not-json')).toBeNull()
    const parsed = readStoredPanelParams({ remark: JSON.stringify({ daysAfter: 3, windowSide: 'pre' }) })
    expect(parsed).toMatchObject({ daysAfter: 3, windowSide: 'pre' })
    const _typed: Partial<CutoffConfig> | null = parsed
    expect(_typed?.windowSide).toBe('pre')
  })
})
