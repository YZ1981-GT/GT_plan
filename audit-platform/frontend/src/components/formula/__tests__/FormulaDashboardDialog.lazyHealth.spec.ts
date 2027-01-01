/**
 * 公式看板弹窗：项目公式运行健康面板只在折叠区第一次展开后挂载（spec formula-management-p0-followup-closure R6）。
 * 面板会完整跑一遍一致性门禁；折叠着也挂载 ⇒ 打开弹窗就在后台多跑一次。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick } from 'vue'
import FormulaDashboardDialog from '@/components/formula/FormulaDashboardDialog.vue'

const HealthStub = defineComponent({ name: 'FormulaHealthPanel', setup: () => () => h('div', { class: 'health-stub' }) })
const DialogStub = defineComponent({
  name: 'ElDialog',
  props: { modelValue: Boolean },
  setup: (props, { slots }) => () => (props.modelValue ? h('div', slots.default?.()) : null),
})

function render(visible = true) {
  return mount(FormulaDashboardDialog, {
    props: {
      modelValue: visible, rows: [], loading: false, coverageText: '', projectId: 'synthetic-project', year: 2025,
      categoryLabel: (c: string) => c, categoryTagType: () => 'info', fmt: (v: number) => String(v),
    },
    global: {
      stubs: {
        ElDialog: DialogStub, FormulaHealthPanel: HealthStub, PushCoverageCard: true, ElInput: true, ElSelect: true,
        ElOption: true, ElAlert: true, ElTable: true, ElTableColumn: true, ElTag: true, ElButton: true, ElEmpty: true,
      },
    },
  })
}

async function toggle(wrapper: ReturnType<typeof render>, open: boolean) {
  const details = wrapper.get('[data-testid="fm-health-details"]')
  ;(details.element as HTMLDetailsElement).open = open
  await details.trigger('toggle')
  await nextTick()
}

describe('FormulaDashboardDialog 健康度面板按需挂载', () => {
  it('折叠时不挂载，展开后挂载且再折叠不卸载', async () => {
    const wrapper = render()
    expect(wrapper.find('.health-stub').exists()).toBe(false)
    await toggle(wrapper, true)
    expect(wrapper.find('.health-stub').exists()).toBe(true)
    await toggle(wrapper, false)
    expect(wrapper.find('.health-stub').exists()).toBe(true)
  })

  it('关闭弹窗后复位：再打开仍要展开才挂载', async () => {
    const wrapper = render()
    await toggle(wrapper, true)
    await wrapper.setProps({ modelValue: false })
    await wrapper.setProps({ modelValue: true })
    await nextTick()
    expect(wrapper.find('.health-stub').exists()).toBe(false)
  })
})
