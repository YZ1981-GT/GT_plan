/** 客户已入账调整横幅：有数显示提示；底稿不可见（404）静默；其他失败显示重试。 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const get = vi.fn()
vi.mock('@/services/apiProxy', () => ({ api: { get: (...args: unknown[]) => get(...args) } }))

import ClientBookedAdjustmentsBanner from '../ClientBookedAdjustmentsBanner.vue'

const stubs = { 'el-alert': { template: '<div class="alert"><slot name="title" /><slot /></div>' },
  'el-tag': { template: '<span><slot /></span>' }, 'el-button': { template: '<button><slot /></button>' } }

async function render() {
  const w = mount(ClientBookedAdjustmentsBanner, { props: { wpId: 'wp-1' }, global: { stubs } })
  await flushPromises()
  return w
}

describe('ClientBookedAdjustmentsBanner', () => {
  beforeEach(() => { get.mockReset() })

  it('有客户已入账调整时列出编号', async () => {
    get.mockResolvedValue({ items: [{ entry_group_id: 'g1', adjustment_no: 'AJE-001', account_codes: ['1122'] }] })
    expect((await render()).text()).toContain('AJE-001')
  })

  it('底稿不可见（404）不显示读取失败', async () => {
    get.mockRejectedValue({ response: { status: 404 } })
    expect((await render()).text()).not.toContain('读取客户已入账调整提示失败')
  })

  it('其他失败显示读取失败与重试', async () => {
    get.mockRejectedValue({ response: { status: 500 } })
    expect((await render()).text()).toContain('读取客户已入账调整提示失败')
  })
})
