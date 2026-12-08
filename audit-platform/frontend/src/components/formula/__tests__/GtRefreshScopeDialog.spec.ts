/**
 * GtRefreshScopeDialog —— 全局一键刷新入口（spec formula-hub-data-chain-closure R1.2 / R1.6）。
 *
 * 入口只对本项目编辑级成员显示（不再限合伙人）；弹窗内容 = 公式管理「数据链路」页签同一个 FormulaHubPanel，
 * 不再自带第二套勾选 / 提交逻辑。另保留 formulaRuntimeContract 解析契约（「应用公式运行时」步骤仍产此响应）。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const { roleHolder, mockWarning } = vi.hoisted(() => ({
  roleHolder: { canEditInProject: true },
  mockWarning: vi.fn(),
}))

vi.mock('@/stores/roleContext', () => ({ useRoleContextStore: () => roleHolder }))
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>()
  return { ...actual, ElMessage: { ...actual.ElMessage, warning: mockWarning } }
})
vi.mock('../panels/FormulaHubPanel.vue', () => ({
  default: defineComponent({
    name: 'FormulaHubPanel',
    props: ['projectId', 'year', 'canEdit'],
    emits: ['refreshed'],
    setup(props, { emit }) {
      return () => h('button', { 'data-testid': 'hub-stub', onClick: () => emit('refreshed') },
        `${props.projectId}|${props.year}|${props.canEdit}`)
    },
  }),
}))

import ElementPlus from 'element-plus'
import GtRefreshScopeDialog from '../GtRefreshScopeDialog.vue'
import { parseDraftRefreshResponse, isSuccess, isPartialSuccess } from '../formulaRuntimeContract'

function mountDialog(props: Record<string, unknown> = {}) {
  return mount(GtRefreshScopeDialog, {
    props: { projectId: 'proj-abc', year: 2025, ...props },
    global: {
      plugins: [ElementPlus],
      stubs: { 'el-dialog': { template: '<div v-if="modelValue"><slot /><slot name="footer" /></div>', props: ['modelValue'] } },
    },
    attachTo: document.body,
  })
}

describe('GtRefreshScopeDialog 入口', () => {
  beforeEach(() => {
    roleHolder.canEditInProject = true
    mockWarning.mockReset()
  })

  it('本项目编辑级成员可见（不限合伙人）', () => {
    expect(mountDialog().find('[data-testid="global-refresh-entry"]').exists()).toBe(true)
  })

  it('非编辑级成员看不到入口', () => {
    roleHolder.canEditInProject = false
    expect(mountDialog().find('[data-testid="global-refresh-entry"]').exists()).toBe(false)
  })

  it('项目没有审计年度时提示、不打开', async () => {
    const w = mountDialog({ year: null })
    await w.find('[data-testid="global-refresh-entry"]').trigger('click')
    await flushPromises()
    expect(mockWarning).toHaveBeenCalledTimes(1)
    expect((w.vm as any).visible).toBe(false)
  })

  it('弹窗内容是统一刷新面板，刷新结束向宿主发 refresh-complete', async () => {
    const w = mountDialog()
    await w.find('[data-testid="global-refresh-entry"]').trigger('click')
    await flushPromises()
    const stub = w.findComponent({ name: 'FormulaHubPanel' })
    expect(stub.exists()).toBe(true)
    expect(stub.props()).toMatchObject({ projectId: 'proj-abc', year: 2025, canEdit: true })
    stub.vm.$emit('refreshed')
    await flushPromises()
    expect(w.emitted('refresh-complete')?.length).toBe(1)
    w.unmount()
  })

  it('源码不再直接提交 /draft-refresh（统一刷新只有一套）', () => {
    const src = readFileSync(resolve(__dirname, '../GtRefreshScopeDialog.vue'), 'utf-8')
    expect(src).not.toContain('draftRefresh.run')
    expect(src).not.toContain('/draft-refresh')
    expect(src).toContain('FormulaHubPanel')
  })
})

describe('formulaRuntimeContract（应用公式运行时步骤的响应契约）', () => {
  it('解析字段并补默认值', () => {
    const r = parseDraftRefreshResponse({ status: 'partial_success', run_id: 'r1', applied_count: 2, failed_count: 1 })
    expect(r.applied_count).toBe(2)
    expect(isPartialSuccess(r)).toBe(true)
    expect(isSuccess(parseDraftRefreshResponse({ status: 'success', run_id: 'r2' }))).toBe(true)
  })

  it('拒绝非法输入', () => {
    expect(() => parseDraftRefreshResponse({ status: 'bogus', run_id: 'x' })).toThrow('invalid status')
    expect(() => parseDraftRefreshResponse(null)).toThrow('must be a non-null object')
  })
})
