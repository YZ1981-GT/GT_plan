/**
 * useAttributeSamplingMode.suggestionText — 快捷表模式读 SampleSizeResult.note
 *
 * 缺陷（2026-12-26 类型债清零时发现）：快捷表分支读 `shortcutSuggestion.value.hint`，
 * 而 `suggestSampleSize` 的返回类型 SampleSizeResult 只有 `note` ⇒ 快捷表模式下
 * 建议文本恒为 undefined。
 */
import { describe, expect, it } from 'vitest'
import { ref } from 'vue'

import { useAttributeSamplingMode } from '../useAttributeSamplingMode'
import { suggestSampleSize } from '../useSampleSizeEngine'

function setup(frequency: string, occurrences: number | null) {
  return useAttributeSamplingMode({
    frequency: ref(frequency),
    occurrences: ref(occurrences),
    actualSampleSize: ref(0),
    deviationCount: ref(0),
  })
}

describe('useAttributeSamplingMode 快捷表建议文本', () => {
  it('百分比频率：建议文本等于快捷表的计算说明', () => {
    const api = setup('每半月', 100)
    expect(api.mode.value).toBe('shortcut_table')
    expect(api.suggestionText.value).toBe(suggestSampleSize('每半月', 100).note)
    expect(api.suggestionText.value).toContain('按10%~20%计算')
  })

  it('执行次数为 0：建议文本给出无效输入原因', () => {
    const api = setup('每月', 0)
    expect(api.suggestionText.value).toContain('无法确定样本规模')
  })

  it('未知频率：建议文本提示手动确定', () => {
    const api = setup('不存在的频率', 12)
    expect(api.suggestionText.value).toContain('请手动确定样本量')
  })

  it('执行次数未填：固定频率仍按表给区间（与原先传 undefined 一致）', () => {
    const api = setup('每月', null)
    expect(api.shortcutSuggestion.value).toEqual({ min: 2, max: 5 })
  })
})
