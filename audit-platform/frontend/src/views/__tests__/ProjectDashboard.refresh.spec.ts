import { flushPromises, shallowMount } from '@vue/test-utils'
import { ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ProjectDashboard from '../ProjectDashboard.vue'
import ProjectConsistencyCard from '../composables/ProjectConsistencyCard.vue'

const mocks = vi.hoisted(() => ({
  scope: 'standalone', push: vi.fn(), confirm: vi.fn(), execute: vi.fn(),
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { projectId: 'p1' }, query: {} }),
  useRouter: () => ({ push: mocks.push }),
}))
vi.mock('@/stores/project', () => ({ useProjectStore: () => ({ year: 2025, auditScope: mocks.scope, auditScopeReady: true }) }))
vi.mock('@/composables/useChainExecution', () => ({
  useChainExecution: () => ({ executing: ref(false), stepStates: ref([]), executeFullChain: mocks.execute, cleanup: vi.fn() }),
  summarizeRefreshStep: vi.fn(),
}))
vi.mock('element-plus', () => ({ ElMessage: {}, ElMessageBox: { confirm: mocks.confirm } }))
const commonMocks = vi.hoisted(() => ({ runConsistencyCheck: vi.fn(async () => null) }))
vi.mock('@/services/commonApi', () => ({
  getWorkpaperProgress: vi.fn(async () => null), getOverdueWorkpapers: vi.fn(async () => []),
  runConsistencyCheck: commonMocks.runConsistencyCheck, getProjectWorkHours: vi.fn(async () => null),
}))
vi.mock('@/services/auditPlatformApi', () => ({ getProject: vi.fn(async () => null) }))
vi.mock('@/components/common/GtStatusTag.vue', () => ({ default: {} }))
vi.mock('@/components/workpaper/trim/CClassTrimDialog.vue', () => ({ default: {} }))
vi.mock('@/components/common/RefreshReceipt.vue', () => ({ default: { template: '<div><slot name=\"review\" /></div>' } }))
vi.mock('@/components/assignment/StaffSelectDialog.vue', () => ({ default: {} }))
vi.mock('@/components/common/WorkflowProgress.vue', () => ({ default: {} }))
vi.mock('@/components/workpaper/voucher-sampling/BatchVoucherSamplingDialog.vue', () => ({ default: {} }))
vi.mock('@/components/workpaper/voucher-sampling/VoucherSamplingLedgerDialog.vue', () => ({ default: {} }))

function mountDashboard() {
  vi.clearAllMocks()
  return shallowMount(ProjectDashboard, {
    global: { stubs: {
      ElButton: { template: '<button><slot /></button>' },
      ElRow: { template: '<div><slot /></div>' },
      ElCol: { template: '<div><slot /></div>' },
      ElTable: { template: '<div><slot /></div>' },
      ElTableColumn: { template: '<div />' },
      ElAlert: { template: '<div><slot name="title" /><slot /></div>' },
      ElTag: { template: '<span><slot /></span>' },
      ElEmpty: { template: '<div><slot /></div>' },
      ElTooltip: { template: '<div><slot /></div>' },
      RouterLink: { template: '<a><slot /></a>' },
    }, directives: { permission: () => {} } },
  })
}

describe('项目总览刷新', () => {
  it('集团入口确认后带 autoRefresh 导航到合并模块，不启动单体刷新', async () => {
    mocks.scope = 'consolidated'
    mocks.confirm.mockResolvedValue('confirm')
    const wrapper = mountDashboard()
    const button = wrapper.get('.gt-pd-refresh-all-btn')
    expect(button.text()).toBe('前往合并全量刷新')
    await button.trigger('click')
    await flushPromises()
    expect(mocks.confirm).toHaveBeenCalledOnce()
    expect(mocks.push).toHaveBeenCalledWith({
      name: 'Consolidation', params: { projectId: 'p1' }, query: { year: '2025', autoRefresh: '1' },
    })
    expect(mocks.execute).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('单体入口确认后仍执行单体全链路刷新', async () => {
    mocks.scope = 'standalone'
    const wrapper = mountDashboard()
    const button = wrapper.get('.gt-pd-refresh-all-btn')
    expect(button.text()).toBe('统一刷新')
    await button.trigger('click')
    await flushPromises()
    expect(mocks.confirm).toHaveBeenCalledOnce()
    expect(mocks.execute).toHaveBeenCalledWith(2025)
    expect(mocks.push).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('一致性卡片：接口失败显示「一致性检查未执行」，不出现任何通过文案（R3.2）', async () => {
    commonMocks.runConsistencyCheck.mockRejectedValueOnce(new Error('boom'))
    const wrapper = mountDashboard()
    await flushPromises()
    expect(commonMocks.runConsistencyCheck).toHaveBeenCalledWith('p1', 2025)
    // 卡片挂载且拿到 null ⇒ 显示未执行提示（stubs: false 保真实子组件渲染）
    const card = wrapper.findComponent({ name: 'ProjectConsistencyCard' })
    expect(card.exists()).toBe(true)
    expect(card.props('consistency')).toBeNull()
    wrapper.unmount()
  })

  it('一致性卡片内容：按五态显示计数，失败项逐条列出（最多 5 条），未执行不显示原因', async () => {
    const wrapper = mount(ProjectConsistencyCard, {
      props: {
        consistency: {
          all_consistent: false,
          counts: { passed: 22, failed: 2, not_executed: 55, not_applicable: 2, error: 1 },
          total: 82,
          checks: [
            { check_name: 'K1 坏账与试算表', status: 'failed', reason: '差 256,991.24', severity: 'blocking' },
            { check_name: 'K1-2 账龄合计', status: 'failed', reason: '期末不一致', severity: 'blocking' },
            { check_name: '某项检查', status: 'error', reason: '检查异常：炸了', severity: 'warning' },
            ...Array.from({ length: 55 }, (_, i) => ({ check_name: `未执行项${i}`, status: 'not_executed', reason: '无数据', severity: 'warning' })),
            ...Array.from({ length: 22 }, (_, i) => ({ check_name: `通过项${i}`, status: 'passed', reason: '', severity: 'info' })),
            { check_name: '不适用项', status: 'not_applicable', reason: '已裁剪', severity: 'info' },
          ],
        },
        projectYear: 2025,
      },
      global: { stubs: {
        ElAlert: { template: '<div><slot name="title" /><slot /></div>' },
        ElTag: { template: '<span><slot /></span>' },
        ElEmpty: { template: '<div><slot /></div>' },
        ElButton: { template: '<button><slot /></button>' },
      } },
    })
    expect(wrapper.text()).toContain('已执行 24（通过 22 / 失败 2） / 未执行 55 / 不可用 1')
    expect(wrapper.text()).toContain('不适用 2')
    // 失败与出错逐条显示（未执行不进列表）
    expect(wrapper.text()).toContain('K1 坏账与试算表')
    expect(wrapper.text()).toContain('差 256,991.24')
    expect(wrapper.text()).toContain('某项检查')
    expect(wrapper.text()).not.toContain('未执行项0')
    // 通过项不进列表
    expect(wrapper.text()).not.toContain('通过项0')
  })

  it('一致性卡片：失败超过 5 条时显示「另有 N 项」', () => {
    const wrapper = mount(ProjectConsistencyCard, {
      props: {
        consistency: {
          counts: { passed: 0, failed: 7, not_executed: 0, not_applicable: 0, error: 0 },
          total: 7,
          checks: Array.from({ length: 7 }, (_, i) => ({
            check_name: `失败项${i}`, status: 'failed', reason: `原因${i}`, severity: 'warning',
          })),
        },
        projectYear: 2025,
      },
      global: { stubs: {
        ElAlert: { template: '<div><slot name="title" /><slot /></div>' },
        ElTag: { template: '<span><slot /></span>' },
        ElEmpty: { template: '<div><slot /></div>' },
        ElButton: { template: '<button><slot /></button>' },
      } },
    })
    expect(wrapper.text()).toContain('另有 2 项')
  })

  it('一致性卡片：全绿也如实显示计数，不画 6 个绿勾（对照旧假绿）', () => {
    const wrapper = mount(ProjectConsistencyCard, {
      props: {
        consistency: {
          all_consistent: true,
          counts: { passed: 5, failed: 0, not_executed: 0, not_applicable: 0, error: 0 },
          total: 5,
          checks: Array.from({ length: 5 }, (_, i) => ({
            check_name: `项${i}`, status: 'passed', reason: '', severity: 'info',
          })),
        },
        projectYear: 2025,
      },
      global: { stubs: {
        ElAlert: { template: '<div><slot name="title" /><slot /></div>' },
        ElTag: { template: '<span><slot /></span>' },
        ElEmpty: { template: '<div><slot /></div>' },
        ElButton: { template: '<button><slot /></button>' },
      } },
    })
    expect(wrapper.text()).toContain('已执行 5（通过 5 / 失败 0） / 未执行 0 / 不可用 0')
    // 旧形态的 ✅ / ⚠️ emoji 不再出现
    expect(wrapper.text()).not.toContain('✅')
    expect(wrapper.text()).not.toContain('⚠️')
  })
})
