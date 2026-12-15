/**
 * GtAProgramConsole.spec.ts — A 程序表中控台组件测试
 *
 * 验证：
 * 1. 程序列表渲染 + 进度条统计
 * 2. 类别筛选
 * 3. 状态切换 emit
 * 4. 裁剪理由弹窗 + emit program-trim
 * 5. 批量裁剪
 * 6. 5 项认定 checkmark 渲染
 * 7. 关联底稿 GtIndexChip 渲染
 *
 * Validates: Requirements 1.1（D2A 痛点 7 项）+ 3.2（A 程序表详细需求）
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ElMessage } from 'element-plus'
import { computed, nextTick } from 'vue'
import { setActivePinia, createPinia } from 'pinia'
import GtAProgramConsole from '../GtAProgramConsole.vue'
import { TRIM_HIDDEN_BY_DEFAULT } from '@/composables/trimmedSheets'

// 组件经 useAProgramData → useProjectStore 依赖 Pinia，挂载前安装测试 Pinia
beforeEach(() => {
  setActivePinia(createPinia())
})

// Mock vue-router useRoute（组件用 route.params.projectId 派生 projectId）
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { projectId: 'proj-001' }, query: {} }),
}))

// Mock apiProxy（组件 onMounted 调 api.get 加载完成状态）
vi.mock('@/services/apiProxy', () => ({
  api: {
    get: vi.fn().mockResolvedValue([]),
    post: vi.fn().mockResolvedValue({}),
  },
}))

// 按行裁剪 / 行归属（spec procedure-trim-generation-delegation-chain 需求 6 / 7）：裁剪先落到程序行任务
const rowApi = vi.hoisted(() => ({ setApplicability: vi.fn(), getAccess: vi.fn() }))
vi.mock('@/services/commonApi', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  setProgramRowApplicability: rowApi.setApplicability,
  getProgramRowAccess: rowApi.getAccess,
}))
beforeEach(() => {
  rowApi.setApplicability.mockReset().mockResolvedValue({ changed: true })
  rowApi.getAccess.mockReset().mockResolvedValue({
    full_power: true, can_trim: true, own_program_nos: [], assignees: {}, template_code: 'D2A',
  })
})

// Mock useWpOnboardingGuide（避免引导逻辑依赖）
vi.mock('@/composables/useWpOnboardingGuide', () => ({
  useWpOnboardingGuide: () => ({
    showGuide: { value: false },
    guideSteps: { value: [] },
    triggerGuide: vi.fn(),
  }),
}))

// Mock GtAuditFlowGraph（子组件依赖 API，测试中 stub 掉）
vi.mock('@/components/workpaper/GtAuditFlowGraph.vue', () => ({
  default: { name: 'GtAuditFlowGraph', template: '<div class="gt-audit-flow-graph-mock" />' },
}))

// Mock GtIndexChip
vi.mock('@/components/workpaper/GtIndexChip.vue', () => ({
  default: {
    name: 'GtIndexChip',
    template: '<span class="gt-index-chip-mock" @click="$emit(\'click\', { ns: \'wp\', target: value, layer: 3 })">{{ value }}</span>',
    props: ['value', 'validate'],
    emits: ['click'],
  },
}))

// Mock parseIndexRef
vi.mock('@/utils/parseIndexRef', () => ({
  parseIndexRef: (val: string) => ({ ns: 'wp', target: val, layer: 3 }),
}))

const globalStubs = {
  'el-progress': {
    template: '<div class="el-progress"><slot /></div>',
    props: ['percentage', 'strokeWidth', 'textInside', 'format'],
  },
  'el-tag': {
    template: '<span class="el-tag" :class="type"><slot /></span>',
    props: ['type', 'size', 'effect'],
  },
  'el-radio-group': {
    template: '<div class="el-radio-group"><slot /></div>',
    props: ['modelValue', 'size'],
    emits: ['update:modelValue'],
  },
  'el-radio-button': {
    template: '<label class="el-radio-button" @click="$parent.$emit(\'update:modelValue\', label)"><slot /></label>',
    props: ['label'],
  },
  'el-button': {
    template: '<button class="el-button" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
    props: ['type', 'size', 'disabled'],
    emits: ['click'],
  },
  'el-table': {
    template: '<div class="el-table"></div>',
    props: ['data', 'border', 'rowKey', 'expandRowKeys'],
    emits: ['expand-change', 'selection-change'],
  },
  'el-table-column': {
    template: '<div class="el-table-column"></div>',
    props: ['type', 'label', 'prop', 'width', 'minWidth', 'align', 'showOverflowTooltip', 'selectable'],
  },
  'el-dropdown': {
    template: '<div class="el-dropdown"><slot /><slot name="dropdown" /></div>',
    props: ['trigger'],
    emits: ['command'],
  },
  'el-dropdown-menu': { template: '<div class="el-dropdown-menu"><slot /></div>' },
  'el-dropdown-item': {
    template: '<div class="el-dropdown-item" @click="$parent.$emit(\'command\', command)"><slot /></div>',
    props: ['command', 'divided'],
  },
  'el-dialog': {
    template: '<div class="el-dialog" v-if="modelValue"><slot /><slot name="footer" /></div>',
    props: ['modelValue', 'title', 'width', 'closeOnClickModal'],
    emits: ['update:model-value'],
  },
  'el-form': { template: '<div class="el-form"><slot /></div>', props: ['model', 'labelWidth'] },
  'el-form-item': { template: '<div class="el-form-item"><slot /></div>', props: ['label', 'required'] },
  'el-input': {
    template: '<textarea class="el-input" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)"></textarea>',
    props: ['modelValue', 'type', 'rows', 'placeholder', 'maxlength', 'showWordLimit'],
    emits: ['update:modelValue'],
  },
  'el-timeline': { template: '<div class="el-timeline"><slot /></div>' },
  'el-timeline-item': { template: '<div class="el-timeline-item"><slot /></div>', props: ['timestamp', 'type', 'placement'] },
  'el-icon': { template: '<i class="el-icon"><slot /></i>' },
  'el-checkbox': { template: '<input type="checkbox" class="el-checkbox" />', props: ['modelValue'], emits: ['update:modelValue'] },
  'ArrowDown': { template: '<span class="arrow-down" />' },
  'GtIndexChip': {
    template: '<span class="gt-index-chip-mock">{{ value }}</span>',
    props: ['value', 'validate'],
    emits: ['click'],
  },
}

function createMockHtmlData() {
  return {
    programs: [
      {
        id: 'p1',
        program_no: 1,
        program_desc: '获取应收账款明细表，核对与总账一致',
        program_category: '常规★',
        assertions: { existence: true, completeness: true, rights: false, accuracy: true, presentation: false },
        linked_workpapers: 'D2-1/D2-2',
        status: 'completed',
        trim_reason: '',
        history: [{ timestamp: '2026-01-10', user: '张三', action: '已完成' }],
      },
      {
        id: 'p2',
        program_no: 2,
        program_desc: '对应收账款实施函证程序',
        program_category: '常规★',
        assertions: { existence: true, completeness: false, rights: true, accuracy: false, presentation: false },
        linked_workpapers: 'D2-3',
        status: 'in_progress',
        trim_reason: '',
        history: [],
      },
      {
        id: 'p3',
        program_no: 3,
        program_desc: 'IPO 特殊程序：检查关联方应收账款',
        program_category: 'IPO 加项',
        assertions: { existence: true, completeness: true, rights: true, accuracy: true, presentation: true },
        linked_workpapers: '',
        status: 'not_applicable',
        trim_reason: '非 IPO 项目不适用',
        history: [{ timestamp: '2026-01-08', user: '李四', action: '裁剪', reason: '非 IPO 项目不适用' }],
      },
      {
        id: 'p4',
        program_no: 4,
        program_desc: '检查期后回款情况',
        program_category: '常规★',
        assertions: { existence: true, completeness: false, rights: false, accuracy: true, presentation: false },
        linked_workpapers: 'D2-4',
        status: 'pending',
        trim_reason: '',
        history: [],
      },
    ],
    trim_decisions: [
      { programId: 'p3', reason: '非 IPO 项目不适用' },
    ],
    signatures: [],
  }
}

describe('GtAProgramConsole — 进度条统计', () => {
  it('正确计算各状态数量', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    expect(vm.completedCount).toBe(1)
    expect(vm.trimmedCount).toBe(1)
    expect(vm.inProgressCount).toBe(1)
    expect(vm.pendingCount).toBe(1)
  })

  it('进度百分比 = 完成 / (总数 − 裁剪)（不适用不计入分子分母）', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    // 1 completed / (4 total − 1 trimmed) = 33%（spec procedure-trim-generation-delegation-chain 需求 6.5；
    // 原先 (完成 + 裁剪) / 总数 = 50%）
    expect(vm.progressPercentage).toBe(33)
    expect(vm.progressFormat(33)).toBe('1/3 (33%)')
  })

  it('空数据时进度为 0', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: { programs: [], trim_decisions: [] },
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    expect(vm.progressPercentage).toBe(0)
  })
})

describe('GtAProgramConsole — 类别筛选', () => {
  it('默认显示全部程序', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    expect(vm.filteredPrograms.length).toBe(4)
  })

  it('项目有生效的 C 类一键裁剪时默认隐藏不适用行，开关可显示（spec c-class-one-click-trim R4.4）', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs, provide: { [TRIM_HIDDEN_BY_DEFAULT as symbol]: computed(() => true) } },
    })

    const vm = wrapper.vm as any
    expect(vm.filteredPrograms.map((p: any) => p.id)).toEqual(['p1', 'p2', 'p4'])
    expect(vm.trimmedCount).toBe(1)
    vm.showTrimmedRows = true
    await nextTick()
    expect(vm.filteredPrograms.length).toBe(4)
    vm.activeCategory = 'IPO 加项'
    vm.showTrimmedRows = false
    await nextTick()
    expect(vm.filteredPrograms.length).toBe(0) // 这一类只有一条不适用的行
  })

  it('筛选特定类别后只显示该类别', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    vm.activeCategory = 'IPO 加项'
    await nextTick()

    expect(vm.filteredPrograms.length).toBe(1)
    expect(vm.filteredPrograms[0].program_category).toBe('IPO 加项')
  })

  it('提取可用类别列表', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    expect(vm.availableCategories).toContain('常规★')
    expect(vm.availableCategories).toContain('IPO 加项')
  })
})

describe('GtAProgramConsole — 状态切换', () => {
  it('切换到非裁剪状态直接 emit program-status-change', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    const row = vm.programs[3] // pending row
    vm.handleStatusChange(row, 'in_progress')
    await nextTick()

    const emitted = wrapper.emitted('program-status-change')
    expect(emitted).toBeDefined()
    expect(emitted![0][0]).toEqual({ programId: 'p4', status: 'in_progress' })
    expect(vm.programs[3].status).toBe('in_progress')
  })

  it('切换到裁剪状态打开理由弹窗', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    const row = vm.programs[3]
    vm.handleStatusChange(row, 'not_applicable')
    await nextTick()

    expect(vm.trimDialogVisible).toBe(true)
    expect(vm.trimForm.programId).toBe('p4')
  })
})

describe('GtAProgramConsole — 裁剪确认', () => {
  it('确认裁剪后 emit program-trim + 更新状态', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    // Simulate opening trim dialog for p4
    vm.trimForm = { programId: 'p4', programDesc: '检查期后回款情况', reason: '本期无期后回款' }
    vm.trimDialogVisible = true
    await nextTick()

    await vm.confirmTrim()
    await nextTick()

    expect(rowApi.setApplicability).toHaveBeenCalledWith('proj-001', 'wp-001', 'trim', expect.objectContaining({
      sheet_name: '应收账款实质性程序表D2A', program_no: '4', reason: '本期无期后回款',
    }))
    const emitted = wrapper.emitted('program-trim')
    expect(emitted).toBeDefined()
    expect(emitted![0][0]).toEqual({ programId: 'p4', reason: '本期无期后回款' })
    expect(vm.programs[3].status).toBe('not_applicable')
    expect(vm.programs[3].trim_reason).toBe('本期无期后回款')
    expect(vm.trimDialogVisible).toBe(false)
  })

  it('空理由不允许确认', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    vm.trimForm = { programId: 'p4', programDesc: '检查期后回款情况', reason: '   ' }
    vm.confirmTrim()
    await nextTick()

    // Should not emit since reason is whitespace-only
    expect(wrapper.emitted('program-trim')).toBeUndefined()
    expect(rowApi.setApplicability).not.toHaveBeenCalled()
  })
})

describe('GtAProgramConsole — 批量裁剪', () => {
  it('批量裁剪更新所有选中程序状态', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    vm.selectedIds = ['p2', 'p4']
    vm.batchTrimForm.reason = '本项目不涉及该业务'
    await vm.confirmBatchTrim()
    await nextTick()
    expect(rowApi.setApplicability.mock.calls.map((c: any[]) => c[3].program_no)).toEqual(['2', '4'])

    const emitted = wrapper.emitted('program-trim')
    expect(emitted).toBeDefined()
    expect(emitted!.length).toBe(2)
    expect(vm.programs[1].status).toBe('not_applicable')
    expect(vm.programs[3].status).toBe('not_applicable')
    expect(vm.programs[1].trim_reason).toBe('本项目不涉及该业务')
    expect(vm.selectedIds.length).toBe(0)
  })
})

describe('GtAProgramConsole — 恢复执行 / 行级权限（spec procedure-chain-hardening-and-java-contracts R4 / R7）', () => {
  const mk = () => mount(GtAProgramConsole, {
    props: { wpId: 'wp-001', sheetName: '应收账款实质性程序表D2A', schema: {}, htmlData: createMockHtmlData() },
    global: { stubs: globalStubs },
  })

  it('不适用行不经下拉改状态（原先改成执行中 = 先恢复再标执行中 ⇒ 无人执行却执行中）', async () => {
    const vm = mk().vm as any
    await vm.handleStatusChange(vm.programs[2], 'in_progress')
    expect(vm.programs[2].status).toBe('not_applicable')
    expect(rowApi.setApplicability).not.toHaveBeenCalled()
  })

  it('恢复执行：先落任务，成功后待执行、提示原执行人、重读行归属', async () => {
    const success = vi.spyOn(ElMessage, 'success').mockImplementation((() => undefined) as any)
    rowApi.setApplicability.mockResolvedValueOnce({ changed: true, requires_reassign: true, previous_assignees: ['张三'] })
    const wrapper = mk()
    await flushPromises()
    const vm = wrapper.vm as any
    const loads = rowApi.getAccess.mock.calls.length
    await vm.restoreProgramRow(vm.programs[2])
    expect(rowApi.setApplicability).toHaveBeenCalledWith('proj-001', 'wp-001', 'restore', expect.objectContaining({ program_no: '3' }))
    expect([vm.programs[2].status, vm.programs[2].trim_reason]).toEqual(['pending', ''])
    expect(wrapper.emitted('program-status-change')![0][0]).toEqual({ programId: 'p3', status: 'pending' })
    expect(success).toHaveBeenCalledWith('已恢复执行，原执行人已清除（原执行人：张三），请重新委派')
    expect(rowApi.getAccess.mock.calls.length).toBe(loads + 1)
    success.mockRestore()
  })

  it('恢复没生效 ⇒ 页面保持不适用', async () => {
    rowApi.setApplicability.mockRejectedValueOnce({ response: { status: 403 } })
    const vm = mk().vm as any
    await vm.restoreProgramRow(vm.programs[2])
    expect(vm.programs[2].status).toBe('not_applicable')
  })

  it('裁剪成功后重读行归属（执行人已取消）', async () => {
    const wrapper = mk()
    await flushPromises()
    const vm = wrapper.vm as any
    const loads = rowApi.getAccess.mock.calls.length
    vm.trimForm = { programId: 'p4', programDesc: '检查期后回款情况', reason: '不适用' }
    await vm.confirmTrim()
    expect(rowApi.getAccess.mock.calls.length).toBe(loads + 1)
  })

  it('行级权限读不到 ⇒ 整表只读（原先按全权放开）', async () => {
    rowApi.getAccess.mockReset().mockRejectedValue({ response: { status: 500, data: { detail: '服务暂不可用' } } })
    const wrapper = mk()
    await flushPromises()
    const vm = wrapper.vm as any
    expect([vm.rowAccessState, vm.rowAccessError]).toEqual(['error', '服务暂不可用'])
    expect([vm.canEditRow(vm.programs[3]), vm.canTrim, vm.rowFullPower]).toEqual([false, false, false])
    const alert = wrapper.find('.gt-a-program-console__access-error')
    expect(alert.exists()).toBe(true)
    expect(alert.text()).toContain('无法读取本表的行级权限（服务暂不可用）')
    const calls = rowApi.getAccess.mock.calls.length
    await alert.find('button').trigger('click') // 重试
    expect(rowApi.getAccess.mock.calls.length).toBe(calls + 1)
  })
})

describe('GtAProgramConsole — 辅助方法', () => {
  it('statusLabel 正确映射', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: { programs: [], trim_decisions: [] },
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    expect(vm.statusLabel('completed')).toBe('已完成')
    expect(vm.statusLabel('in_progress')).toBe('执行中')
    expect(vm.statusLabel('not_applicable')).toBe('已裁剪')
    expect(vm.statusLabel('pending')).toBe('待执行')
    expect(vm.statusLabel('')).toBe('待执行')
  })

  it('parseLinkedWorkpapers 正确分割', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: { programs: [], trim_decisions: [] },
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    expect(vm.parseLinkedWorkpapers('D2-1/D2-2/D2-3')).toEqual(['D2-1', 'D2-2', 'D2-3'])
    expect(vm.parseLinkedWorkpapers('D2-1,D2-2')).toEqual(['D2-1', 'D2-2'])
    expect(vm.parseLinkedWorkpapers('')).toEqual([])
  })

  it('isRowSelectable 排除已裁剪和已完成', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    expect(vm.isRowSelectable({ status: 'pending' })).toBe(true)
    expect(vm.isRowSelectable({ status: 'in_progress' })).toBe(true)
    expect(vm.isRowSelectable({ status: 'completed' })).toBe(false)
    expect(vm.isRowSelectable({ status: 'not_applicable' })).toBe(false)
  })
})

describe('GtAProgramConsole — readonly 模式', () => {
  it('readonly 模式下不显示批量裁剪按钮', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
        readonly: true,
      },
      global: { stubs: globalStubs },
    })

    // No batch trim button in readonly mode
    const buttons = wrapper.findAll('.el-button')
    const batchBtn = buttons.find(b => b.text().includes('批量裁剪'))
    expect(batchBtn).toBeUndefined()
  })
})

describe('GtAProgramConsole — 新增程序', () => {
  it('确认新增后追加程序行 + emit program-add', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    const beforeCount = vm.programs.length
    vm.openAddDialog()
    await nextTick()
    expect(vm.addDialogVisible).toBe(true)

    vm.addForm = { desc: '新增专项核查程序', category: '备选', linkedWorkpapers: 'D2-9' }
    vm.confirmAdd()
    await nextTick()

    expect(vm.programs.length).toBe(beforeCount + 1)
    const last = vm.programs[vm.programs.length - 1]
    expect(last.program_desc).toBe('新增专项核查程序')
    expect(last.program_category).toBe('备选')
    expect(last.linked_workpapers).toBe('D2-9')
    expect(last.status).toBe('pending')
    // 序号递增（取当前最大 +1）
    expect(last.program_no).toBe(5)
    expect(vm.addDialogVisible).toBe(false)

    const emitted = wrapper.emitted('program-add')
    expect(emitted).toBeDefined()
    expect(emitted![0][0]).toMatchObject({ description: '新增专项核查程序' })
  })

  it('空描述不允许新增', async () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
      },
      global: { stubs: globalStubs },
    })

    const vm = wrapper.vm as any
    const beforeCount = vm.programs.length
    vm.addForm = { desc: '   ', category: '常规★', linkedWorkpapers: '' }
    vm.confirmAdd()
    await nextTick()

    expect(vm.programs.length).toBe(beforeCount)
    expect(wrapper.emitted('program-add')).toBeUndefined()
  })

  it('readonly 模式下不显示新增程序按钮', () => {
    const wrapper = mount(GtAProgramConsole, {
      props: {
        wpId: 'wp-001',
        sheetName: '应收账款实质性程序表D2A',
        schema: {},
        htmlData: createMockHtmlData(),
        readonly: true,
      },
      global: { stubs: globalStubs },
    })

    const buttons = wrapper.findAll('.el-button')
    const addBtn = buttons.find(b => b.text().includes('新增程序'))
    expect(addBtn).toBeUndefined()
  })
})
