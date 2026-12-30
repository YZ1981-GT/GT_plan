/**
 * 批量刷新弹窗按整张底稿裁剪判定排除已裁底稿（spec trim-refresh-sampling-defect-closure R8）。
 */
import { shallowMount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'

const { getWpIndex } = vi.hoisted(() => ({ getWpIndex: vi.fn() }))
vi.mock('@/services/workpaperApi', () => ({ getWpIndex }))
vi.mock('@/utils/http', () => ({ default: { post: vi.fn() } }))
vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn(), success: vi.fn(), warning: vi.fn() } }))

import BatchRefreshDialog from '../BatchRefreshDialog.vue'

const ITEMS = [
  { id: 'i1', wp_id: 'w-d2', wp_code: 'D2', wp_name: '应收账款', audit_cycle: 'D', trimmed: false },
  { id: 'i2', wp_id: 'w-d26', wp_code: 'D2-5', wp_name: '坏账测试', audit_cycle: 'D', trimmed: true, trim_reason: 'C 类' },
  { id: 'i3', wp_id: 'w-e1', wp_code: 'E1', wp_name: '货币资金', audit_cycle: 'E' },
  { id: 'i4', wp_id: null, wp_code: 'D3', wp_name: '未生成', audit_cycle: 'D' },
]

beforeEach(() => {
  getWpIndex.mockReset()
  getWpIndex.mockResolvedValue(ITEMS)
})

it('打开时带 trim_state 读索引，已整张裁剪的底稿不进刷新范围并单独提示', async () => {
  const w = shallowMount(BatchRefreshDialog, {
    props: { projectId: 'p1', currentWpCode: 'D2', currentSheets: [], readonly: false, visible: false },
    global: { stubs: { ElDialog: { template: '<div><slot name="header" /><slot /><slot name="footer" /></div>' } } },
  })
  await w.setProps({ visible: true })
  await new Promise((r) => setTimeout(r, 0))
  await w.vm.$nextTick()
  expect(getWpIndex).toHaveBeenCalledWith('p1', { trim_state: true })
  const state = (w.vm as any).$.setupState
  expect(state.generatedItems.map((i: any) => i.wp_code)).toEqual(['D2', 'E1'])
  expect(state.selectedWpIds).toEqual(['w-d2'])
  expect(state.trimmedCount).toBe(1)
  expect(w.find('[data-testid="br-trimmed"]').text()).toContain('另有 1 张已整张裁剪')
  w.unmount()
})
