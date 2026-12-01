import { describe, expect, it, vi, beforeEach } from 'vitest'
import { defineComponent } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const { mockGet } = vi.hoisted(() => ({ mockGet: vi.fn() }))
vi.mock('@/services/apiProxy', () => ({ api: { get: mockGet } }))

import ReportProvenanceTooltip from '../ReportProvenanceTooltip.vue'

const ElTooltipStub = defineComponent({
  name: 'ElTooltip',
  emits: ['before-show'],
  template: '<div class="tooltip-stub"><div class="content"><slot name="content" /></div><slot /></div>',
})

describe('ReportProvenanceTooltip', () => {
  beforeEach(() => {
    mockGet.mockReset()
  })

  function mountTooltip(extraProps: Record<string, unknown> = {}) {
    return mount(ReportProvenanceTooltip, {
      props: {
        projectId: 'p1', year: 2025, reportType: 'balance_sheet', rowCode: 'BS-001',
        formula: "TB('1001','期末余额')", ...extraProps,
      },
      slots: { default: '<span class="amount">12.30</span>' },
      global: { stubs: { ElTooltip: ElTooltipStub } },
    })
  }

  it('首次展开只请求一次并显示已应用来源、定义和输入摘要', async () => {
    mockGet.mockResolvedValue({
      value: '12.30',
      envelope: {
        value_state: 'auto',
        calculation_applied: true,
        last_calculation: {
          calculation_status: 'succeeded',
          computed_at: '2026-01-01T00:00:00Z',
          definition_ref: { kind: 'report_config', id: 'cfg-1' },
          definition_version: 3,
          definition_layer: 'project',
          input_count: 2,
          input_digest: 'abcdef1234567890',
        },
      },
      stale: false,
      legacy: false,
      inputs_redacted: false,
    })
    const wrapper = mountTooltip()
    wrapper.findComponent(ElTooltipStub).vm.$emit('before-show')
    await flushPromises()
    expect(mockGet).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.content').text()).toContain('自动计算并已采用')
    expect(wrapper.find('.content').text()).toContain('report_config · cfg-1')
    expect(wrapper.find('.content').text()).toContain('2 项')
    expect(wrapper.find('.content').text()).toContain("TB('1001','期末余额')")

    wrapper.findComponent(ElTooltipStub).vm.$emit('before-show')
    await flushPromises()
    expect(mockGet).toHaveBeenCalledTimes(1)
  })

  it('显示未采用计算、过期和输入脱敏状态', async () => {
    mockGet.mockResolvedValue({
      value: '10.00',
      envelope: {
        value_state: 'locked',
        calculation_applied: false,
        last_calculation: { calculation_status: 'succeeded', input_count: 1, input_digest: 'digest' },
      },
      stale: true,
      legacy: false,
      inputs_redacted: true,
    })
    const wrapper = mountTooltip({ rowCode: 'BS-002' })
    wrapper.findComponent(ElTooltipStub).vm.$emit('before-show')
    await flushPromises()
    const text = wrapper.find('.content').text()
    expect(text).toContain('已锁定')
    expect(text).toContain('部分跨项目输入因权限已脱敏')
    // R2：后端没给过期原因时退回不带类别的提示（旧文案「当前定义或计算版本已变化」已替换）
    expect(text).toContain('结果已过期')
  })
})

/**
 * spec formula-explainability-and-operability-closure R1 / R2。
 *
 * 后端早已在来源信封里存了 `error_code`、运行 `error_summary` 和逐项取数输入，改造前前端一条都
 * 不渲染 —— 用户看到的只有「失败」两个字；过期也只说「定义或计算版本已变化」，不区分哪一类变了。
 */
describe('ReportProvenanceTooltip 失败原因与取数明细', () => {
  beforeEach(() => {
    mockGet.mockReset()
  })

  function mountRow(rowCode: string) {
    const wrapper = mount(ReportProvenanceTooltip, {
      props: { projectId: 'p1', year: 2025, reportType: 'income_statement', rowCode },
      global: { stubs: { ElTooltip: ElTooltipStub } },
    })
    wrapper.findComponent(ElTooltipStub).vm.$emit('before-show')
    return wrapper
  }

  it('失败时显示单格错误码与运行级错误摘要，二者分行', async () => {
    mockGet.mockResolvedValue({
      value: null,
      envelope: {
        value_state: 'failed',
        calculation_applied: false,
        last_calculation: {
          calculation_status: 'failed',
          error_code: 'REPORT_ROW_SOURCE_MISSING',
          input_count: 0,
        },
      },
      run: { status: 'partial', error_summary: '3 行公式来源加载失败', failed_rows: 3 },
      stale: true,
      stale_reason: 'marked',
      stale_reason_label: '已标记待重算',
    })
    const wrapper = mountRow('IS-001')
    await flushPromises()
    expect(wrapper.get('[data-testid="provenance-error-code"]').text()).toContain('REPORT_ROW_SOURCE_MISSING')
    const runError = wrapper.get('[data-testid="provenance-run-error"]').text()
    expect(runError).toContain('3 行公式来源加载失败')
    expect(runError).toContain('本次 3 行失败')
    expect(wrapper.get('[data-testid="provenance-stale"]').text()).toBe('结果已过期：已标记待重算')
  })

  it('失败但后端没给错误码时显式说明未记录，不留空白', async () => {
    mockGet.mockResolvedValue({
      value: null,
      envelope: { value_state: 'failed', last_calculation: { calculation_status: 'failed' } },
      stale: false,
    })
    const wrapper = mountRow('IS-002')
    await flushPromises()
    expect(wrapper.get('[data-testid="provenance-error-code"]').text()).toContain('未记录错误码')
  })

  it('成功时不渲染失败原因行', async () => {
    mockGet.mockResolvedValue({
      value: '5.00',
      envelope: {
        value_state: 'auto',
        calculation_applied: true,
        last_calculation: { calculation_status: 'succeeded', input_count: 1, error_code: null },
      },
      stale: false,
    })
    const wrapper = mountRow('IS-003')
    await flushPromises()
    expect(wrapper.find('[data-testid="provenance-error-code"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="provenance-stale"]').exists()).toBe(false)
  })

  it('逐项展示取数明细，超过上限只报剩余条数', async () => {
    const inputs = Array.from({ length: 15 }, (_, i) => ({
      kind: 'TB', key: `100${i}|期末余额`, value: `${i}.00`, source_ref: `trial_balance:100${i}`,
    }))
    mockGet.mockResolvedValue({
      value: '105.00',
      envelope: {
        value_state: 'auto',
        calculation_applied: true,
        last_calculation: {
          calculation_status: 'succeeded', input_count: 15, inputs, inputs_truncated: false,
        },
      },
      stale: false,
    })
    const wrapper = mountRow('IS-004')
    await flushPromises()
    const panel = wrapper.get('[data-testid="provenance-inputs"]')
    expect(panel.findAll('.gt-report-provenance__input')).toHaveLength(12)
    expect(panel.text()).toContain('TB · 1000|期末余额')
    expect(panel.text()).toContain('另有 3 项未展示')
  })

  it('截断与脱敏可同时提示，且空值输入显示「空」而不是空白', async () => {
    mockGet.mockResolvedValue({
      value: '1.00',
      envelope: {
        value_state: 'auto',
        calculation_applied: true,
        last_calculation: {
          calculation_status: 'succeeded',
          input_count: 400,
          inputs_truncated: true,
          inputs: [{ kind: 'TB', key: '1001|期末余额', value: null }],
        },
      },
      stale: true,
      stale_reason: 'definition_hash',
      stale_reason_label: '公式定义已变化',
      inputs_redacted: true,
    })
    const wrapper = mountRow('IS-005')
    await flushPromises()
    const text = wrapper.find('.content').text()
    expect(wrapper.get('[data-testid="provenance-truncated"]').text()).toContain('展示已截断')
    expect(text).toContain('部分跨项目输入因权限已脱敏')
    expect(wrapper.get('[data-testid="provenance-inputs"]').text()).toContain('空')
    expect(wrapper.get('[data-testid="provenance-stale"]').text()).toBe('结果已过期：公式定义已变化')
    // 输入总数 400 > 展示 1 项 ⇒ 剩余 399
    expect(wrapper.get('[data-testid="provenance-inputs"]').text()).toContain('另有 399 项未展示')
  })

  it('没有 inputs 字段时不渲染明细面板（存量行只有摘要）', async () => {
    mockGet.mockResolvedValue({
      value: '1.00',
      envelope: {
        value_state: 'auto',
        last_calculation: { calculation_status: 'succeeded', input_count: 2, input_digest: 'deadbeef' },
      },
      stale: false,
    })
    const wrapper = mountRow('IS-006')
    await flushPromises()
    expect(wrapper.find('[data-testid="provenance-inputs"]').exists()).toBe(false)
    expect(wrapper.find('.content').text()).toContain('2 项')
  })
})


describe('ReportProvenanceTooltip 缓存代际', () => {
  beforeEach(() => {
    mockGet.mockReset()
  })

  it('同一报表行出现新的 attempt_id 后重新读取，不显示旧运行信封', async () => {
    mockGet
      .mockResolvedValueOnce({ value: '1.00', legacy: false, envelope: { value_state: 'auto', last_calculation: { input_count: 1 } } })
      .mockResolvedValueOnce({ value: '1.00', legacy: false, envelope: { value_state: 'auto', last_calculation: { input_count: 2 } } })
    const wrapper = mount(ReportProvenanceTooltip, {
      props: {
        projectId: 'p1', year: 2025, reportType: 'balance_sheet', rowCode: 'BS-003', attemptId: 'attempt-a',
      },
      global: { stubs: { ElTooltip: ElTooltipStub } },
    })
    wrapper.findComponent(ElTooltipStub).vm.$emit('before-show')
    await flushPromises()
    expect(wrapper.find('.content').text()).toContain('1 项')

    await wrapper.setProps({ attemptId: 'attempt-b' })
    wrapper.findComponent(ElTooltipStub).vm.$emit('before-show')
    await flushPromises()
    expect(mockGet).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.content').text()).toContain('2 项')
  })
})
