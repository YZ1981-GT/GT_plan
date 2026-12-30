/**
 * 打开底稿不写库：控制测试子页挂载时不回填汇总表「是否识别出偏差」，样本结果变化时才回填
 * （spec page-4xx-and-open-without-write R2.1）。
 *
 * 和平药房巡检：C2~C15 及其 -2 页签打开即 PUT 汇总行（含默认控制点「控制点1」）。
 */
import { describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { shallowMount } from '@vue/test-utils'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn().mockResolvedValue([]), post: vi.fn(), put: vi.fn() } }))

import CControlTestSubPage from '../CControlTestSubPage.vue'

function page(results: Array<'有效' | '偏差' | '不适用' | null>) {
  return {
    attribute: '', frequency: '', relatedRisk: '', testMethod: '', sampleSize: null,
    testProcedure: '', populationDef: '', populationSource: '', samplingProcess: '', deviationDef: '',
    samples: results.map((result) => ({ description: '', result })),
  } as any
}

function mountPage(results: Array<'有效' | '偏差' | '不适用' | null>) {
  const updateSummaryDeviation = vi.fn()
  const noop = vi.fn()
  const wrapper = shallowMount(CControlTestSubPage, {
    props: {
      wpId: 'wp1', projectId: 'p1', wpCode: 'C10', pageIndex: 0, page: page(results), controlName: '控制点1', readonly: false,
      updateCtrlPageText: noop, updateCtrlPageEnum: noop, updateCtrlPageSampleSize: noop, addSample: noop,
      removeSample: noop, updateSampleDescription: noop, updateSampleResult: noop, updateSummaryDeviation,
    },
    global: { stubs: { 'el-table': { template: '<div />' }, 'el-table-column': { template: '<div />' } } },
  })
  return { wrapper, updateSummaryDeviation }
}

describe('CControlTestSubPage 偏差回填', () => {
  it('挂载（有偏差样本）不回填', async () => {
    const { updateSummaryDeviation, wrapper } = mountPage(['偏差', '有效'])
    await nextTick()
    expect(updateSummaryDeviation).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('样本结果变化后回填', async () => {
    const { updateSummaryDeviation, wrapper } = mountPage(['有效'])
    await wrapper.setProps({ page: page(['偏差']) })
    await nextTick()
    expect(updateSummaryDeviation).toHaveBeenCalledWith(0, '是')
    wrapper.unmount()
  })
})
