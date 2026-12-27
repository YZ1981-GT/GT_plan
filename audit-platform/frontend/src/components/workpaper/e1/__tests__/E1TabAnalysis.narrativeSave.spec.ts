/**
 * E1-6 审计说明 / 结论手工编辑保存（frontend-type-debt-zero 查出的真缺陷）。
 *
 * 原实现模板里写 `saveText(KEY, auditNote, v)`：模板会把顶层 ref 自动解包成字符串，
 * 函数里 `target.value = v` 对字符串赋值抛 TypeError ⇒ 手工改的审计说明 / 结论从不保存。
 * 同型写法还在 E1-3 银行明细（saveNarrative）、E1 利息测算（saveText）、F2-2 汇总（runAi）出现过，一并钉住。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

vi.mock('@/components/workpaper/GtIndexChip.vue', () => ({
  default: defineComponent({ name: 'GtIndexChip', render: () => h('span') }),
}))

import E1TabAnalysis from '../E1TabAnalysis.vue'

let wrapper: VueWrapper | null = null
afterEach(() => { wrapper?.unmount(); wrapper = null; document.body.innerHTML = '' })

describe('E1-6 审计结论手工编辑', () => {
  it('改动写进 allResponses 并调用 saveImmediate', async () => {
    const saveImmediate = vi.fn().mockResolvedValue(undefined)
    const allResponses = new Map()
    wrapper = mount(E1TabAnalysis, {
      attachTo: document.body,
      props: {
        wpId: 'wp-1', projectId: 'p-1', allResponses,
        saveImmediate, debouncedSave: vi.fn().mockResolvedValue(undefined),
        isReadonly: false,
      },
      global: { plugins: [ElementPlus, createPinia()] },
    })
    await flushPromises()
    const textarea = wrapper.find('[data-e1-anchor="conclusion"] textarea')
    expect(textarea.exists()).toBe(true)
    await textarea.setValue('未见重大异常')
    await textarea.trigger('change')
    await nextTick()
    expect(saveImmediate).toHaveBeenCalledWith([
      { item_id: 'E1-analysis-audit-conclusion', conclusion: null, remark: '未见重大异常' },
    ])
    expect(allResponses.get('E1-analysis-audit-conclusion')?.remark).toBe('未见重大异常')
  })
})

describe('模板不再把 ref 当参数传给写回函数', () => {
  const WP = resolve(__dirname, '../..')
  const cases: Array<[string, RegExp]> = [
    ['e1/E1TabAnalysis.vue', /saveText\(\w+_KEY, (auditNote|auditConclusion),/],
    ['e1/E1TabInterestAnalysis.vue', /saveText\(\w+_KEY, (auditNote|auditConclusion),/],
    ['e1/E1TabBankDetail.vue', /saveNarrative\(\w+_KEY, (auditNote|auditConclusion|target),/],
    ['f2/core/F2TabDetailSummary.vue', /runAi\('[\w-]+', (auditObjective|auditProcess|changeReasonHint|auditNote|auditConclusion),/],
  ]
  it.each(cases)('%s', (rel, bad) => {
    expect(readFileSync(resolve(WP, rel), 'utf-8')).not.toMatch(bad)
  })
})
