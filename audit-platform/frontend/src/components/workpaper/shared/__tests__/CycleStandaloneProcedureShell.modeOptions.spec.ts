/**
 * 循环程序表壳的模式开关：el-segmented 必须拿到选项数组。
 *
 * `useCycleHtmlOoDualMode` 返回普通对象，模板不会自动解包其中的 ref。原来写
 * `:options="dualMode.modeOptions"`，传给 el-segmented 的是 ComputedRef 对象本身，
 * 开关一露出（entry 登记为双向同步后）选项就渲染不出来。
 */
import { describe, it, expect, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { computed, defineComponent, ref } from 'vue'

const MODE_OPTIONS = [
  { label: '结构化', value: 'html' },
  { label: '在线编辑', value: 'onlyoffice', disabled: false },
]

vi.mock('../../composables/useCycleHtmlOoDualMode', () => ({
  useCycleHtmlOoDualMode: () => ({
    currentMode: ref('html'),
    isOoAvailable: ref(true),
    checking: ref(false),
    modeOptions: computed(() => MODE_OPTIONS),
    onModeChange: vi.fn(),
  }),
}))

vi.mock('../../sync/useEntrySyncReadiness', () => ({
  useEntrySyncReadiness: () => ({ presentation: ref({ showModeSwitch: true }) }),
}))

import CycleStandaloneProcedureShell from '../CycleStandaloneProcedureShell.vue'

const SegmentedStub = defineComponent({
  name: 'ElSegmented',
  props: { options: { type: null, default: undefined }, modelValue: { type: null, default: undefined } },
  template: '<div class="segmented-stub" />',
})

describe('CycleStandaloneProcedureShell 模式开关选项', () => {
  it('el-segmented 收到的 options 是数组（已解包 ComputedRef）', () => {
    const wrapper = mount(CycleStandaloneProcedureShell, {
      props: { wpId: 'wp-1', projectId: 'p-1', sheetName: '实质性程序表D4A', sheetCode: 'D4A' },
      global: {
        stubs: {
          'el-segmented': SegmentedStub,
          ElSegmented: SegmentedStub,
          'el-tag': true,
          CycleTabProcedure: true,
          GtEntrySyncCapabilityNotice: true,
          GtOnlyOfficeSheet: true,
        },
      },
    })
    const seg = wrapper.findComponent(SegmentedStub)
    expect(seg.exists()).toBe(true)
    const options = seg.props('options')
    expect(Array.isArray(options)).toBe(true)
    expect(options).toEqual(MODE_OPTIONS)
  })
})
