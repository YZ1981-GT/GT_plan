// Feature: procedure-delegation-visibility-isolation — Task 12（组件 C16 Frontend）
//
// 验证「底稿粗裁与委派」页两层委派呈现不串线（Req 12.x / design 组件 C16）：
//  - 底稿层主编（Workpaper_Lead = WorkingPaper.assigned_to）在粗裁表单独一列，读自己的真源
//    （getProcedures 返回的 assigned_to → onAssigneeChange 走 assignProcedures 主编真源）。
//  - 程序行执行人 / 操作复核人（Row_Assignee / Operation_Reviewer = ProcedureRowTask）在
//    「程序委派向导」里单独设置，走 preview/apply 行层真源，与主编列互不串线。
//  - 高阶复核（业务合伙人 / QC / EQCR）不得显示为程序行 reviewer（角色术语说明明确声明）。
//  - 两层状态相互独立：改一层不影响另一层的内存状态。
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ROLE_TERMS } from '@/components/workpaper/composables/procedureConsoleOverlay'

const mocks = vi.hoisted(() => ({
  apiPost: vi.fn(),
  apiGet: vi.fn(),
  handleApiError: vi.fn(),
  getProcedures: vi.fn(),
  updateProcedureTrim: vi.fn(),
  canonicalTrimPreview: vi.fn(),
  canonicalTrimApply: vi.fn(),
  initProcedures: vi.fn(),
  addCustomProcedure: vi.fn(),
  applyProcedureScheme: vi.fn(),
  listProjects: vi.fn(),
  assignProcedures: vi.fn(),
  previewProcedureDelegation: vi.fn(),
  applyProcedureDelegation: vi.fn(),
  listAssignments: vi.fn(),
  messageSuccess: vi.fn(),
  messageWarning: vi.fn(),
  routerPush: vi.fn(),
}))

vi.mock('@/services/commonApi', () => ({
  getProcedures: mocks.getProcedures,
  updateProcedureTrim: mocks.updateProcedureTrim,
  canonicalTrimPreview: mocks.canonicalTrimPreview,
  canonicalTrimApply: mocks.canonicalTrimApply,
  initProcedures: mocks.initProcedures,
  addCustomProcedure: mocks.addCustomProcedure,
  applyProcedureScheme: mocks.applyProcedureScheme,
  listProjects: mocks.listProjects,
  assignProcedures: mocks.assignProcedures,
  previewProcedureDelegation: mocks.previewProcedureDelegation,
  applyProcedureDelegation: mocks.applyProcedureDelegation,
}))
vi.mock('@/services/apiProxy', () => ({ api: { post: mocks.apiPost, get: mocks.apiGet } }))
vi.mock('@/services/staffApi', () => ({ listAssignments: mocks.listAssignments }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: mocks.handleApiError }))
vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
vi.mock('@/composables/usePermissionMatrix', () => ({
  usePermissionMatrix: () => ({ currentRole: { value: 'manager' } }),
}))
vi.mock('@/composables/useAuditContext', () => ({
  useAuditContext: () => ({ year: { value: 2025 } }),
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { projectId: 'project-1' }, query: {} }),
  useRouter: () => ({ push: mocks.routerPush }),
  onBeforeRouteLeave: vi.fn(),
}))
vi.mock('element-plus', () => ({
  ElMessage: Object.assign(
    (..._a: any[]) => {},
    { success: mocks.messageSuccess, warning: mocks.messageWarning, error: vi.fn(), info: vi.fn() },
  ),
  ElMessageBox: { confirm: vi.fn().mockResolvedValue(true), prompt: vi.fn().mockResolvedValue({ value: 'x' }) },
}))

import ProcedureTrimming from '../ProcedureTrimming.vue'

// el-table / el-table-column 渲染 header + 每行 default，便于断言列头文案。
import { defineComponent, h, provide, inject, computed, type ComputedRef } from 'vue'
const rowsKey = Symbol('rows')
const ElTableStub = defineComponent({
  props: { data: { type: Array, default: () => [] } },
  setup(props, { slots }) {
    provide(rowsKey, computed(() => props.data as any[]))
    return () => h('table', { class: 'el-table-stub' }, slots.default?.())
  },
})
const ElTableColumnStub = defineComponent({
  props: { label: { type: String, default: '' } },
  setup(props, { slots }) {
    const rows = inject<ComputedRef<any[]>>(rowsKey, computed(() => []))
    return () => h('div', { class: 'el-col-stub' }, [
      h('div', { class: 'el-col-header' }, slots.header ? slots.header() : props.label),
      ...(slots.default ? rows.value.map((row, i) => h('div', { class: 'el-cell', key: i }, slots.default!({ row }))) : []),
    ])
  },
})

const passthrough = (cls: string) => ({ template: `<div class="${cls}"><slot /></div>` })
const stubs: Record<string, any> = {
  'el-table': ElTableStub,
  'el-table-column': ElTableColumnStub,
  'el-tabs': passthrough('el-tabs'),
  'el-tab-pane': passthrough('el-tab-pane'),
  'el-alert': { template: '<div class="el-alert"><slot name="title" /><slot /></div>' },
  'el-tag': { template: '<span class="el-tag"><slot /></span>' },
  'el-button': { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>' },
  'el-switch': { template: '<span class="el-switch" />' },
  'el-input': { template: '<input class="el-input" />' },
  'el-select': { template: '<div class="el-select"><slot /></div>' },
  'el-option': { template: '<div class="el-option" />' },
  'el-tooltip': { template: '<span class="el-tooltip"><slot name="content" /><slot /></span>' },
  'el-divider': { template: '<span />' },
  'el-progress': { template: '<span class="el-progress" />' },
  'el-dialog': { template: '<div class="el-dialog"><slot /><slot name="footer" /></div>' },
  'el-form': { template: '<form><slot /></form>' },
  'el-form-item': { template: '<div class="el-form-item">{{ label }}<slot /></div>', props: ['label'] },
  'el-upload': { template: '<div><slot /></div>' },
  'el-descriptions': { template: '<div><slot /></div>' },
  'el-descriptions-item': { template: '<div><slot /></div>' },
  'el-radio-group': { template: '<div><slot /></div>' },
  'el-radio': { template: '<label><slot /></label>' },
  'el-checkbox': { template: '<label><slot /></label>' },
  'el-checkbox-group': { template: '<div><slot /></div>' },
}

const PROC = {
  id: 'proc-1', procedure_code: 'D-01', procedure_name: '核对应收明细账',
  status: 'execute', assigned_to: 's-lead', wp_id: 'wp-1', wp_code: 'D2-1', is_custom: false,
}
const TEAM = [
  { staff_id: 's-lead', role: 'auditor' },
  { staff_id: 's-partner', role: 'partner' },
]

async function mountView() {
  mocks.getProcedures.mockResolvedValue([PROC])
  mocks.initProcedures.mockResolvedValue([PROC])
  mocks.apiPost.mockResolvedValue({ count: 1, procedures: [PROC] })
  mocks.apiGet.mockResolvedValue({ cycles: [] })
  mocks.listAssignments.mockResolvedValue(TEAM)
  mocks.listProjects.mockResolvedValue([{ id: 'project-1', project_name: '示例项目' }])
  const wrapper = mount(ProcedureTrimming, { global: { stubs } })
  await flushPromises()
  return wrapper
}

beforeEach(() => vi.clearAllMocks())

describe('ProcedureTrimming — 两层委派呈现不串线（Task 12）', () => {
  it('角色术语说明区分底稿层主编与程序行执行/操作复核，且高阶复核不显示为程序行 reviewer', async () => {
    const wrapper = await mountView()
    const text = wrapper.text()
    // 底稿层主编（粗裁）
    expect(text).toContain(ROLE_TERMS.workpaperLead) // 底稿主编
    // 程序行执行/操作复核（细裁）
    expect(text).toContain(ROLE_TERMS.procedureAssignee) // 程序执行人
    expect(text).toContain(ROLE_TERMS.operationReviewer) // 操作复核人
    // 高阶复核（业务合伙人/QC/EQCR）明确声明不在此显示为程序行复核人
    expect(text).toContain(ROLE_TERMS.highOrderReviewer)
    expect(text).toMatch(/不在此显示为程序行复核人/)
  })

  it('粗裁表有独立「底稿主编」列（Workpaper_Lead 真源），不出现「操作复核人」列', async () => {
    const wrapper = await mountView()
    const headers = wrapper.findAll('.el-col-header').map(h => h.text())
    // 底稿主编列存在（读自 getProcedures 的 assigned_to 主编真源）
    expect(headers.some(h => h.includes(ROLE_TERMS.workpaperLead))).toBe(true)
    // 粗裁表不把程序行执行/操作复核作为列（那是行层，走委派向导）
    expect(headers.some(h => h.includes(ROLE_TERMS.operationReviewer))).toBe(false)
    expect(headers.some(h => h.includes(ROLE_TERMS.procedureAssignee))).toBe(false)
  })

  it('程序委派向导（行层）单独设置执行人/操作复核人，走 ProcedureRowTask 真源', async () => {
    const wrapper = await mountView()
    // 打开委派向导
    const btn = wrapper.findAll('button.el-button').find(b => b.text().includes('程序委派向导'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')
    await flushPromises()
    const text = wrapper.text()
    // 向导表单含程序执行人 + 操作复核人（行层字段），与粗裁主编列分离
    expect(text).toContain(ROLE_TERMS.procedureAssignee)
    expect(text).toContain(ROLE_TERMS.operationReviewer)
  })

  it('两层状态互不串线：主编委派走 assignProcedures，行层委派走 preview/apply（不同真源）', async () => {
    mocks.assignProcedures.mockResolvedValue({})
    mocks.previewProcedureDelegation.mockResolvedValue({ status: 'ready', preview_id: 'pv-1', preview: { target_count: 1 } })
    const wrapper = await mountView()
    const vm = wrapper.vm as any

    // 主编层：更改底稿主编 → 只调用 assignProcedures（WorkingPaper.assigned_to 主编真源）
    const proc = vm.procedures[0]
    proc.assigned_to = 's-partner'
    await vm.onAssigneeChange(proc)
    await flushPromises()
    expect(mocks.assignProcedures).toHaveBeenCalledTimes(1)
    const [, payload] = mocks.assignProcedures.mock.calls[0]
    expect(payload[0]).toMatchObject({ procedure_id: 'proc-1', staff_id: 's-partner' })
    // 行层委派 API 未被主编操作触发（不串线）
    expect(mocks.previewProcedureDelegation).not.toHaveBeenCalled()
    expect(mocks.applyProcedureDelegation).not.toHaveBeenCalled()

    // 行层：委派向导 preview → 走 ProcedureRowTask 真源，且不回写主编列
    vm.delegateWizard.visible = true
    vm.delegateWizard.assigneeId = 's-lead'
    await vm.runDelegatePreview()
    await flushPromises()
    expect(mocks.previewProcedureDelegation).toHaveBeenCalledTimes(1)
    const [, body] = mocks.previewProcedureDelegation.mock.calls[0]
    expect(body.selector).toMatchObject({ kind: 'cycle' })
    expect(body.assignee_staff_id).toBe('s-lead')
    // 主编层未被行层操作改动（procedures[].assigned_to 仍是上一步设置的值）
    expect(vm.procedures[0].assigned_to).toBe('s-partner')
    // 行层 preview 未再触发主编委派
    expect(mocks.assignProcedures).toHaveBeenCalledTimes(1)
  })
})


describe('ProcedureTrimming — 循环加载只接纳最新响应', () => {
  it('E 慢、F 快时，E 的旧响应不能覆盖 F 的表体', async () => {
    const wrapper = await mountView()
    const vm = wrapper.vm as any
    mocks.apiPost.mockReset()
    let resolveE!: (value: any) => void
    let resolveF!: (value: any) => void
    mocks.apiPost
      .mockImplementationOnce(() => new Promise((resolve) => { resolveE = resolve }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveF = resolve }))

    vm.activeCycle = 'E'
    const e = vm.loadProcedures()
    vm.activeCycle = 'F'
    const f = vm.loadProcedures()
    resolveF({ procedures: [{ ...PROC, id: 'f', procedure_code: 'F1', wp_code: 'F1' }] })
    await f
    resolveE({ procedures: [{ ...PROC, id: 'e', procedure_code: 'E1', wp_code: 'E1' }] })
    await e
    expect(vm.activeCycle).toBe('F')
    expect(vm.procedures.map((p: any) => p.procedure_code)).toEqual(['F1'])
    expect(vm.procedureLoadError).toBe('')
    wrapper.unmount()
  })

  it('当前循环加载失败时清空上一循环数据并禁止保存', async () => {
    const wrapper = await mountView()
    const vm = wrapper.vm as any
    vm.procedures = [{ ...PROC, id: 'previous', procedure_code: 'F1', wp_code: 'F1' }]
    mocks.apiPost.mockRejectedValueOnce(new Error('init failed'))
    mocks.getProcedures.mockRejectedValueOnce(new Error('get failed'))
    vm.activeCycle = 'G'
    await vm.loadProcedures()
    expect(vm.procedures).toEqual([])
    expect(vm.procedureLoadError).toContain('G 循环程序列表加载失败')

    mocks.canonicalTrimPreview.mockClear()
    await vm.saveTrim(true)
    expect(mocks.canonicalTrimPreview).not.toHaveBeenCalled()
    expect(mocks.messageWarning).toHaveBeenCalledWith('程序列表尚未成功加载，不能保存粗裁')
    wrapper.unmount()
  })
})

describe('ProcedureTrimming — C 类一键裁剪入口（spec c-class-one-click-trim R2.1）', () => {
  const CctStub = defineComponent({
    name: 'CClassTrimDialog',
    props: { modelValue: Boolean, projectId: String },
    emits: ['update:modelValue', 'applied'],
    template: '<div class="cct-stub" :data-open="String(modelValue)" :data-project="projectId" />',
  })

  async function mountWithDialogStub() {
    mocks.getProcedures.mockResolvedValue([PROC])
    mocks.initProcedures.mockResolvedValue([PROC])
    mocks.apiPost.mockResolvedValue({ count: 1, procedures: [PROC] })
    mocks.apiGet.mockResolvedValue({ cycles: [] })
    mocks.listAssignments.mockResolvedValue(TEAM)
    mocks.listProjects.mockResolvedValue([{ id: 'project-1', project_name: '示例项目' }])
    const wrapper = mount(ProcedureTrimming, { global: { stubs: { ...stubs, CClassTrimDialog: CctStub } } })
    await flushPromises()
    return wrapper
  }

  it('点入口才挂载弹窗；执行成功后重载本循环', async () => {
    const wrapper = await mountWithDialogStub()
    expect(wrapper.find('.cct-stub').exists()).toBe(false)
    await wrapper.get('[data-testid="open-c-class-trim"]').trigger('click')
    const dialog = wrapper.get('.cct-stub')
    expect(dialog.attributes('data-open')).toBe('true')
    expect(dialog.attributes('data-project')).toBe('project-1')
    const loadsBefore = mocks.apiPost.mock.calls.length + mocks.getProcedures.mock.calls.length
    wrapper.findComponent(CctStub).vm.$emit('applied', { active_count: 1 })
    await flushPromises()
    expect(mocks.apiPost.mock.calls.length + mocks.getProcedures.mock.calls.length).toBeGreaterThan(loadsBefore)
  })

  it('当前循环有未保存修改时先拦下', async () => {
    const wrapper = await mountWithDialogStub()
    const vm = wrapper.vm as any
    vm.procedures[0]._applicable = false
    await wrapper.get('[data-testid="open-c-class-trim"]').trigger('click')
    expect(mocks.messageWarning).toHaveBeenCalledWith('当前循环有未保存的粗裁修改，请先保存粗裁再执行 C 类一键裁剪')
    expect(wrapper.find('.cct-stub').exists()).toBe(false)
  })
})

describe('ProcedureTrimming — 已保存为裁剪的行只在有生效的 C 类裁剪时默认隐藏（R4.5）', () => {
  const TRIMMED = { ...PROC, id: 'proc-2', procedure_code: 'D-02', wp_code: 'D2-5', status: 'not_applicable' }

  async function mountWithStatus(active: boolean | 'error') {
    mocks.getProcedures.mockResolvedValue([PROC, TRIMMED])
    mocks.initProcedures.mockResolvedValue([PROC, TRIMMED])
    mocks.apiPost.mockResolvedValue({ count: 2, procedures: [PROC, TRIMMED] })
    mocks.apiGet.mockImplementation((url: string) => {
      if (!String(url).endsWith('/c-class-trim/status')) return Promise.resolve({ cycles: [] })
      return active === 'error' ? Promise.reject(new Error('503')) : Promise.resolve({ active })
    })
    mocks.listAssignments.mockResolvedValue(TEAM)
    mocks.listProjects.mockResolvedValue([{ id: 'project-1', project_name: '示例项目' }])
    const wrapper = mount(ProcedureTrimming, { global: { stubs } })
    await flushPromises()
    return wrapper.vm as any
  }
  const shown = (vm: any) => vm.displayedProcedures.map((p: any) => p.id)

  it('有生效的 C 类裁剪：默认隐藏，打开开关显示', async () => {
    const vm = await mountWithStatus(true)
    expect(mocks.apiGet).toHaveBeenCalledWith('/api/projects/project-1/c-class-trim/status', expect.anything())
    expect(shown(vm)).toEqual(['proc-1'])
    vm.showSavedTrimmed = true
    await flushPromises()
    expect(shown(vm)).toEqual(['proc-1', 'proc-2'])
  })

  it('没有生效的 C 类裁剪、或状态读不到：照常显示', async () => {
    expect(shown(await mountWithStatus(false))).toEqual(['proc-1', 'proc-2'])
    expect(shown(await mountWithStatus('error'))).toEqual(['proc-1', 'proc-2'])
  })
})
