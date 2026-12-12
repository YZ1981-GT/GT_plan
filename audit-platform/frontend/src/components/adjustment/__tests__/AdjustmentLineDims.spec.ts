/**
 * 调整分录行的明细维度（spec adjustment-detail-dimensions）：按科目取登记的维度；
 * 逐项选值 / 清空回传去空白后的维度（全空回 null）；换科目时晚到的旧科目结果不覆盖新科目。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus, { ElSelect } from 'element-plus'

const api = vi.hoisted(() => ({ getAdjustmentDetailDims: vi.fn() }))
vi.mock('@/services/auditPlatformApi', () => api)

import AdjustmentLineDims from '../AdjustmentLineDims.vue'

const SPEC_1122 = {
  account_code: '1122', wp_code: 'D2', label: '应收账款', warnings: [],
  dims: [{ key: 'counterparty', label: '客户', options: ['甲医院', '乙医院'] }, { key: 'aging', label: '账龄段', options: ['1年以内'] }],
}
const mounted: VueWrapper[] = []

function mountDims(props: Record<string, unknown>) {
  const w = mount(AdjustmentLineDims, {
    props: { projectId: 'p1', year: 2025, accountCode: '1122', modelValue: null, ...props },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
  mounted.push(w)
  return w
}

beforeEach(() => {
  api.getAdjustmentDetailDims.mockReset()
})
afterEach(() => {
  while (mounted.length) mounted.pop()!.unmount()
  document.body.innerHTML = ''
})

describe('AdjustmentLineDims', () => {
  it('没选科目不请求；科目没登记维度显示「—」', async () => {
    mountDims({ accountCode: '' })
    await flushPromises()
    expect(api.getAdjustmentDetailDims).not.toHaveBeenCalled()
    expect(document.body.textContent).toContain('先选科目')

    api.getAdjustmentDetailDims.mockResolvedValue({ ...SPEC_1122, dims: [] })
    mountDims({ accountCode: '6602' })
    await flushPromises()
    expect(document.body.textContent).toContain('—')
  })

  it('逐项设值：去空白、合并已有值；清空最后一项回传 null', async () => {
    api.getAdjustmentDetailDims.mockResolvedValue(SPEC_1122)
    const w = mountDims({ modelValue: { aging: '1年以内' } })
    await flushPromises()
    expect(document.querySelector('[data-testid="adj-line-dims-btn"]')?.textContent?.trim()).toBe('1年以内')
    ;(document.querySelector('[data-testid="adj-line-dims-btn"]') as HTMLButtonElement).click()
    await flushPromises()
    expect(document.querySelector('[data-testid="adj-line-dims-pop"]')?.textContent).toContain('推到 D2 底稿的对应行')
    const selects = w.findAllComponents(ElSelect)
    expect(selects).toHaveLength(2)
    selects[0].vm.$emit('update:modelValue', ' 丙医院 ')
    expect(w.emitted('update:modelValue')![0]).toEqual([{ aging: '1年以内', counterparty: '丙医院' }])
    selects[1].vm.$emit('update:modelValue', '')
    expect(w.emitted('update:modelValue')![1]).toEqual([null])
  })

  it('换科目：晚到的旧科目结果不覆盖新科目', async () => {
    let releaseOld!: (v: unknown) => void
    api.getAdjustmentDetailDims
      .mockImplementationOnce(() => new Promise((r) => { releaseOld = r }))
      .mockResolvedValueOnce({ ...SPEC_1122, account_code: '6602', wp_code: null, dims: [] })
    const w = mountDims({ accountCode: '1122' })
    await w.setProps({ accountCode: '6602' })
    await flushPromises()
    releaseOld(SPEC_1122)
    await flushPromises()
    expect(document.querySelector('[data-testid="adj-line-dims-btn"]')).toBeNull()
    expect(document.body.textContent).toContain('—')
  })
})
