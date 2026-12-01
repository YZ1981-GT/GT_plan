/**
 * ConsolNoteMappingDialog —— 同名多行按出现序映射（spec note-pull-followup-closure R11）
 *
 * 来源表里同一行名出现多次时后端按出现序号逐个给建议（`source_occurrence`）：弹窗逐行显示「（同名第 N 行）」，
 * 确认时把序号原样带回（只出现一次的行名不带，兼容旧规则）。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const api = vi.hoisted(() => ({
  previewDetailRefresh: vi.fn(),
  confirmDetailMappings: vi.fn(),
  applyDetailRefresh: vi.fn(),
  getDetailTemplate: vi.fn(),
  getDetailTemplateBinding: vi.fn(),
  bindDetailTemplate: vi.fn(),
  listDetailTemplates: vi.fn(),
}))
vi.mock('@/services/consolidationApi', () => api)
const box = vi.hoisted(() => ({ confirm: vi.fn() }))
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }))
vi.mock('element-plus', () => ({ ElMessage: message, ElMessageBox: box }))

import ConsolNoteMappingDialog from '../ConsolNoteMappingDialog.vue'

const stubs: Record<string, any> = {
  'el-dialog': { template: '<div class="el-dialog"><slot /><slot name="footer" /></div>', props: ['modelValue'] },
  'el-table': {
    template: '<table class="el-table"><slot /></table>',
    props: ['data'],
    provide() {
      const self = this as any
      return { getTableData: () => self.data }
    },
  },
  'el-table-column': {
    inject: ['getTableData'],
    props: ['label', 'type'],
    template: '<td :data-label="label"><span v-for="(row, i) in getTableData()" :key="i" class="cell" :data-row="i"><slot :row="row" /></span></td>',
  },
  'el-button': { template: '<button class="el-button" @click="$emit(\'click\')"><slot /></button>', emits: ['click'] },
  'el-select': { template: '<div class="el-select"><slot /></div>', props: ['modelValue'] },
  'el-option': true,
  'el-tag': { template: '<span class="el-tag"><slot /></span>' },
  'el-alert': { template: '<div class="el-alert">{{ title }}<slot /></div>', props: ['title'] },
  'el-input': true,
  'el-progress': true,
  'el-tooltip': { template: '<span><slot /></span>' },
  'el-badge': true,
  ConsolNoteDetailTemplateEditor: true,
}

const HASH = 'a'.repeat(64)

function preview() {
  const target = (id: string, name: string) => ({ target_row_id: id, canonical_name: name })
  return {
    preview_token: 'tok', project_id: 'p', section_id: '五-1-2', year: 2025, template_version_id: 'tv-1',
    template_rows: [target('t0', '一年以内（1）'), target('t1', '一年以上（1）'), target('t2', '（2）')],
    groups: [{
      hash: HASH, section_id: '五-1-2', has_rule: false, rule_id: null, all_confirmed: false,
      source_rows: [{ label: '（1）', row_type: 'data', key: '（1）#0', occurrence: 0 },
        { label: '（2）', row_type: 'data', key: '（2）#0', occurrence: 0 },
        { label: '（1）', row_type: 'data', key: '（1）#1', occurrence: 1 }],
      entities: [{ node_key: 'A:subsidiary', project_id: 'pa', company_name: '甲公司' }],
    }],
    stale_entities: [],
    suggestions: [
      { source_structure_hash: HASH, source_label: '（1）', source_occurrence: 0, suggested_target: target('t0', '一年以内（1）'), confidence: 1,
        match_type: 'exact', candidates: [], auto_confirmable: true },
      { source_structure_hash: HASH, source_label: '（1）', source_occurrence: 1, suggested_target: target('t1', '一年以上（1）'), confidence: 1,
        match_type: 'exact', candidates: [], auto_confirmable: true },
      { source_structure_hash: HASH, source_label: '（2）', suggested_target: target('t2', '（2）'), confidence: 1, match_type: 'exact',
        candidates: [], auto_confirmable: true },
    ],
    entity_count: 1, group_count: 1, stale_count: 0, entity_sources: [],
  }
}

async function open() {
  const w = mount(ConsolNoteMappingDialog, {
    props: { visible: false, projectId: 'p', sectionId: '五-1-2', sectionTitle: '应收股利', year: 2025, templateType: 'soe' },
    global: { stubs, directives: { loading: {} } },
  })
  await w.setProps({ visible: true })
  await flushPromises()
  return w
}

describe('ConsolNoteMappingDialog 同名多行（R11）', () => {
  beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset()
    api.previewDetailRefresh.mockResolvedValue(preview())
    api.confirmDetailMappings.mockResolvedValue({})
  })

  it('同名行逐行显示出现序号，只出现一次的行名不显示', async () => {
    const w = await open()
    const names = w.findAll('td[data-label="来源名称"] .cell').map(c => c.text())
    expect(names).toEqual(['（1）（同名第 1 行）', '（1）（同名第 2 行）', '（2）'])
  })

  it('确认时把序号原样带回；没有序号的行不带该键', async () => {
    const w = await open()
    const confirm = w.findAll('button').find(b => b.text() === '确认映射')!
    await confirm.trigger('click')
    await flushPromises()
    expect(api.confirmDetailMappings).toHaveBeenCalledTimes(1)
    const body = api.confirmDetailMappings.mock.calls[0][1]
    const group = body.groups[0]
    expect(group.source_structure_hash).toBe(HASH)
    expect(group.mappings.map((m: any) => [m.source_label, m.target_row_id, m.source_occurrence])).toEqual([
      ['（1）', 't0', 0], ['（1）', 't1', 1], ['（2）', 't2', undefined]])
    expect('source_occurrence' in group.mappings[2]).toBe(false)
  })
})

function twoStructureGroupPreview() {
  const base = preview() as any
  const hashB = 'b'.repeat(64)
  base.groups = [
    { ...base.groups[0], hash: HASH, source_rows: [{ label: '其他', row_type: 'data', key: '其他#0' }],
      entities: [{ node_key: 'A:sub', project_id: 'pa', company_name: '甲公司' }] },
    { ...base.groups[0], hash: hashB, source_rows: [{ label: '其他', row_type: 'data', key: '其他#0' }],
      entities: [{ node_key: 'B:sub', project_id: 'pb', company_name: '乙公司' }] },
  ]
  base.suggestions = [
    { source_structure_hash: HASH, source_label: '其他', suggested_target: base.template_rows[0], confidence: 1,
      match_type: 'exact', candidates: [], auto_confirmable: true },
    { source_structure_hash: hashB, source_label: '其他', suggested_target: base.template_rows[1], confidence: 1,
      match_type: 'exact', candidates: [], auto_confirmable: true },
  ]
  base.auto_confirmable_count = 2
  base.needs_review_count = 0
  return base
}

describe('ConsolNoteMappingDialog 结构组隔离', () => {
  beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset()
    api.previewDetailRefresh.mockResolvedValue(twoStructureGroupPreview())
    api.confirmDetailMappings.mockResolvedValue({})
    message.warning.mockReset()
  })

  it('同标签在两个 canonical hash 中保留各自目标', async () => {
    const w = await open()
    await w.findAll('button').find(b => b.text() === '确认映射')!.trigger('click')
    await flushPromises()
    const groups = api.confirmDetailMappings.mock.calls[0][1].groups
    expect(groups.map((group: any) => [group.source_structure_hash, group.mappings[0].target_row_id]))
      .toEqual([[HASH, 't0'], ['b'.repeat(64), 't1']])
  })

  it('apply 回 incomplete_entities 时警告并保持弹窗打开', async () => {
    api.previewDetailRefresh.mockResolvedValue(preview())
    api.applyDetailRefresh.mockResolvedValue({
      status: 'applied', filled_count: 1, kept_manual_count: 0,
      incomplete_entities: [{ node_key: 'B:sub', reason: '单体附注未生成' }],
    })
    const w = await open()
    await w.findAll('button').find(b => b.text() === '确认并写入')!.trigger('click')
    await flushPromises()
    expect(message.warning).toHaveBeenCalledWith(expect.stringContaining('1 家企业未计入'))
    expect(w.emitted('update:visible')).toBeUndefined()
    expect(api.previewDetailRefresh).toHaveBeenCalledTimes(2)
  })
})

// ─── 同名行按分组（spec note-chain-followup-optimizations R3）────────────────────

function groupedPreview() {
  const base = preview()
  const target = (id: string, name: string) => ({ target_row_id: id, canonical_name: name })
  base.groups[0].source_rows = [
    { label: '机器设备', row_type: 'data', key: '机器设备#0', occurrence: 0, group: '一、账面原值合计', group_occurrence: 0 } as any,
    { label: '机器设备', row_type: 'data', key: '机器设备#1', occurrence: 1, group: '二、累计折旧合计', group_occurrence: 0 } as any,
  ]
  base.suggestions = [
    { source_structure_hash: HASH, source_label: '机器设备', source_group: '一、账面原值合计', source_group_label: '一、账面原值合计',
      source_group_occurrence: 0, suggested_target: target('t0', '机器设备'), confidence: 1, match_type: 'exact',
      candidates: [], auto_confirmable: true } as any,
    { source_structure_hash: HASH, source_label: '机器设备', source_group: '二、累计折旧合计', source_group_label: '二、累计折旧合计',
      source_group_occurrence: 0, suggested_target: target('t1', '机器设备'), confidence: 0.6, match_type: 'position',
      candidates: [], auto_confirmable: false } as any,
  ]
  return base
}

describe('ConsolNoteMappingDialog 同名行按分组（R3）', () => {
  beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset()
    api.previewDetailRefresh.mockResolvedValue(groupedPreview())
    api.confirmDetailMappings.mockResolvedValue({})
    box.confirm.mockReset()
    box.confirm.mockResolvedValue('confirm')
  })

  it('逐行显示所在分组；只能按位置配对的显示「按位置」', async () => {
    const w = await open()
    const names = w.findAll('td[data-label="来源名称"] .cell').map(c => c.text())
    expect(names).toEqual(['机器设备（「一、账面原值合计」下）', '机器设备（「二、累计折旧合计」下）'])
    expect(w.text()).toContain('按位置')
  })

  it('确认时带分组取行条件（不带 source_occurrence）', async () => {
    const w = await open()
    const confirm = w.findAll('button').find(b => b.text() === '确认映射')!
    await confirm.trigger('click')
    await flushPromises()
    const body = api.confirmDetailMappings.mock.calls[0][1]
    const mappings = body.groups[0].mappings
    expect(mappings.map((m: any) => [m.source_label, m.target_row_id, m.source_group, m.source_group_occurrence]))
      .toEqual([['机器设备', 't0', '一、账面原值合计', 0], ['机器设备', 't1', '二、累计折旧合计', 0]])
    expect(mappings.every((m: any) => !('source_occurrence' in m))).toBe(true)
  })
})

// ─── 待确认建议过目 + 模板没有的合计行建议忽略（spec note-table-structure-formula-pull-closure R6.5 / R6.7）──────

describe('ConsolNoteMappingDialog 确认前过目（R6.7）', () => {
  beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset()
    api.previewDetailRefresh.mockResolvedValue(groupedPreview())
    api.confirmDetailMappings.mockResolvedValue({})
    box.confirm.mockReset()
  })

  async function clickConfirm() {
    const w = await open()
    await w.findAll('button').find(b => b.text() === '确认映射')!.trigger('click')
    await flushPromises()
    return w
  }

  it('有按位置 / 模糊建议的行：先弹窗列出，确认后才写规则', async () => {
    box.confirm.mockResolvedValue('confirm')
    await clickConfirm()
    expect(box.confirm).toHaveBeenCalledTimes(1)
    const [message, title] = box.confirm.mock.calls[0]
    expect(title).toBe('1 行待确认')
    expect(String(message.children)).toContain('「机器设备」→「一年以上（1）」（按位置）')
    expect(api.confirmDetailMappings).toHaveBeenCalledTimes(1)
  })

  it('弹窗里选「返回检查」：不写规则', async () => {
    box.confirm.mockRejectedValue('cancel')
    await clickConfirm()
    expect(api.confirmDetailMappings).not.toHaveBeenCalled()
  })

  it('全部可自动确认：不弹窗', async () => {
    api.previewDetailRefresh.mockResolvedValue(preview())
    await clickConfirm()
    expect(box.confirm).not.toHaveBeenCalled()
    expect(api.confirmDetailMappings).toHaveBeenCalledTimes(1)
  })

  it('模板没有的合计 / 小计行：后端建议忽略 ⇒ 就绪、按忽略带原因提交', async () => {
    const p = preview()
    p.groups[0].source_rows.push({ label: '小 计', row_type: 'subtotal', key: '小 计#0', occurrence: 0 } as any)
    p.suggestions.push({ source_label: '小 计', suggested_target: null, confidence: 1, match_type: 'total_ignored',
      mapping_action: 'ignore', ignore_reason: '合并模板没有这一行合计 / 小计（合计按本表数据重算）', candidates: [],
      auto_confirmable: true } as any)
    api.previewDetailRefresh.mockResolvedValue(p)
    const w = await clickConfirm()
    expect(w.text()).toContain('模板无此合计')
    expect(box.confirm).not.toHaveBeenCalled()
    const body = api.confirmDetailMappings.mock.calls[0][1]
    expect(body.groups[0].mappings.at(-1)).toMatchObject({ source_label: '小 计', mapping_action: 'ignore',
      ignore_reason: '合并模板没有这一行合计 / 小计（合计按本表数据重算）' })
  })
})

// ─── 可自动确认比例（spec note-table-structure-formula-pull-closure R11）────────

describe('ConsolNoteMappingDialog 可自动确认比例（R11）', () => {
  beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset()
    api.confirmDetailMappings.mockResolvedValue({})
    box.confirm.mockReset()
    box.confirm.mockResolvedValue('confirm')
  })

  function ratioText(w: any): string {
    return w.find('[data-testid="mapping-auto-ratio"]').text().replace(/\s+/g, '')
  }

  it('全部可自动确认：显示 3/3（100%）', async () => {
    api.previewDetailRefresh.mockResolvedValue({ ...preview(), auto_confirmable_count: 3, needs_review_count: 0 })
    const w = await open()
    expect(ratioText(w)).toBe('可自动确认3/3（100%）')
    expect(w.find('[data-testid="mapping-ratio-mismatch"]').exists()).toBe(false)
  })

  it('部分需人工：按前端行状态算比例（1/2 = 50%）', async () => {
    api.previewDetailRefresh.mockResolvedValue({ ...groupedPreview(), auto_confirmable_count: 1, needs_review_count: 1 })
    const w = await open()
    expect(ratioText(w)).toBe('可自动确认1/2（50%）')
  })

  it('没有建议行时不显示比例标签（避免 0/0）', async () => {
    const empty = { ...preview(), suggestions: [], auto_confirmable_count: 0, needs_review_count: 0 }
    api.previewDetailRefresh.mockResolvedValue(empty)
    const w = await open()
    expect(w.find('[data-testid="mapping-auto-ratio"]').exists()).toBe(false)
  })

  it('后端不回该字段（旧后端）：仍显示比例，不报口径不一致', async () => {
    const p = preview() as any
    delete p.auto_confirmable_count
    api.previewDetailRefresh.mockResolvedValue(p)
    const w = await open()
    expect(ratioText(w)).toBe('可自动确认3/3（100%）')
    expect(w.find('[data-testid="mapping-ratio-mismatch"]').exists()).toBe(false)
  })

  it('🔴 前后端口径漂移：显式报出来，不显示两个打架的数字', async () => {
    // 后端说只有 1 行可自动确认，而建议里 3 行都标了 auto_confirmable ⇒ 判定已不一致
    api.previewDetailRefresh.mockResolvedValue({ ...preview(), auto_confirmable_count: 1, needs_review_count: 2 })
    const w = await open()
    const warn = w.find('[data-testid="mapping-ratio-mismatch"]')
    expect(warn.exists()).toBe(true)
    expect(warn.text()).toContain('前端 3 / 后端 1')
    // 表格与顶部标签一律以前端统计为准（不被后端数字带偏）
    expect(ratioText(w)).toBe('可自动确认3/3（100%）')
  })
})
