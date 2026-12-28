import { flushPromises, shallowMount } from '@vue/test-utils'
import { ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import ProjectDashboard from '../ProjectDashboard.vue'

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
vi.mock('@/services/commonApi', () => ({
  getWorkpaperProgress: vi.fn(async () => null), getOverdueWorkpapers: vi.fn(async () => []),
  runConsistencyCheck: vi.fn(async () => null), getProjectWorkHours: vi.fn(async () => null),
}))
vi.mock('@/components/assignment/StaffSelectDialog.vue', () => ({ default: {} }))
vi.mock('@/components/common/WorkflowProgress.vue', () => ({ default: {} }))
vi.mock('@/components/workpaper/voucher-sampling/BatchVoucherSamplingDialog.vue', () => ({ default: {} }))
vi.mock('@/components/workpaper/voucher-sampling/VoucherSamplingLedgerDialog.vue', () => ({ default: {} }))

function mountDashboard() {
  vi.clearAllMocks()
  return shallowMount(ProjectDashboard, {
    global: { stubs: { ElButton: { template: '<button><slot /></button>' }, ElRow: { template: '<div />' } },
      directives: { permission: () => {} } },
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
    expect(button.text()).toBe('一键刷新全部')
    await button.trigger('click')
    await flushPromises()
    expect(mocks.confirm).toHaveBeenCalledOnce()
    expect(mocks.execute).toHaveBeenCalledWith(2025)
    expect(mocks.push).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
