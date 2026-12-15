import { describe, expect, it, vi } from 'vitest'
import type { WorkbenchData } from '@/services/consolNoteWorkbenchApi'
import { handleWorkbenchKey, type KeyboardContext, type Pane } from '../useWorkbenchKeyboard'
import { sourceNodes, targetNodes, visibleNodes } from '../workbenchTree'
import { sourceTableId, targetTableId } from '../workbenchModel'

const data = {
  consol_parent: '货币资金', template_type: 'soe', node_key: null, table_mappings: [], row_mappings: [], draft: null,
  stats: {} as any,
  targets: [{ consol_section_id: '五-1-1', title: '货币资金', seq: 1, standalone_note_section: '八、1',
    standalone_section_title: '货币资金', standalone_table_name: '货币资金', headers: [], template_version_id: 'v1',
    template_rows: [{ target_row_id: 't1', canonical_name: '库存现金', row_type: 'data', aliases: [], group: '',
      group_label: '', group_occurrence: 0 }] }],
  entities: [
    { node_key: 'A:s', project_id: 'p', company_name: '甲', template_variant: 'soe', status: 'found', reason: null,
      sections: [{ note_section: '八、1', section_title: '货币资金', tables: [{ table_key: 'k', ordinal: 0, name: '货币资金',
        index: 0, headers: [], rows: [
          { label: '其中：', row_type: 'data', group: 'g', group_label: '按单项', group_occurrence: 0, occurrence: 0, amount: null },
          { label: '现金', row_type: 'data', group: 'g', group_label: '按单项', group_occurrence: 0, occurrence: 0, amount: 1 },
        ] }] }] },
    { node_key: 'B:s', project_id: 'q', company_name: '乙', template_variant: 'soe', status: 'missing', reason: '未生成',
      sections: [] },
  ],
} as unknown as WorkbenchData

describe('workbenchTree', () => {
  it('左栏：科目 → 表 → 分组标题 → 行；不可用企业不出节点；有表头时插表头行', () => {
    const nodes = sourceNodes(data)
    // 不可用企业（乙）整棵不出现；科目节点只一个
    expect(nodes.map((n) => n.kind)).toEqual(['subject', 'table', 'group', 'row', 'row'])
    expect(nodes[0]).toMatchObject({ kind: 'subject', label: '货币资金', sub: '八、1 · 1 家企业', selectable: false })
    expect(nodes[2].selectable).toBe(false)
    const shown = visibleNodes(nodes, new Set([nodes[0].key]))
    expect(shown.map((n) => n.kind)).toEqual(['subject', 'table'])
  })

  it('左栏：同科目跨企业同表头合并展示，行带企业标识；表头不同才分表', () => {
    const two = {
      ...data,
      entities: [
        { ...data.entities[0], sections: [{ note_section: '八、1', section_title: '货币资金', tables: [{ ...data.entities[0].sections[0].tables[0],
          headers: ['项目', '期末'], rows: [{ label: '现金', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 1 }] }] }] },
        { ...data.entities[0], node_key: 'B:s', company_name: '乙', sections: [{ note_section: '八、1', section_title: '货币资金',
          tables: [{ table_key: 'k2', ordinal: 0, name: '货币资金', index: 0, headers: ['项目', '期末'], rows: [
            { label: '银行存款', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 2 }] }] }] },
        { ...data.entities[0], node_key: 'C:s', company_name: '丙', sections: [{ note_section: '八、1', section_title: '货币资金',
          tables: [{ table_key: 'k3', ordinal: 0, name: '货币资金（明细版）', index: 0, headers: ['项目', '期末', '备注'], rows: [] }] }] },
      ],
    } as unknown as WorkbenchData
    const nodes = sourceNodes(two)
    const subjects = nodes.filter((n) => n.kind === 'subject')
    expect(subjects).toHaveLength(1)
    expect(subjects[0].sub).toContain('3 家企业')
    const tables = nodes.filter((n) => n.kind === 'table')
    // 甲乙表头相同 ⇒ 各自表节点挂在同一科目下（表 key 仍按企业区分，表对应仍按企业落库），行带企业标识
    expect(tables).toHaveLength(3)
    expect(tables[0].label).toContain('甲')
    const rows = nodes.filter((n) => n.kind === 'row')
    expect(rows.map((r) => r.entityLabel)).toEqual(['甲', '乙'])
    // 丙表头不同（三列）⇒ 其表下插了自己的表头行
    const headers = nodes.filter((n) => n.kind === 'header')
    expect(headers).toHaveLength(3)
    expect(headers[2].label).toContain('备注')
  })

  it('左栏：货币资金 vs 受限制的货币资金明细——列结构相同但表名不同 ⇒ 两张表不合并（用户 2026-12-14 反馈）', () => {
    const mk = (entityKey: string, name: string, company: string) => ({
      node_key: entityKey, project_id: 'p', company_name: company, template_variant: 'soe', status: 'found', reason: null,
      sections: [{ note_section: '八、1', section_title: '货币资金', tables: [], items: [
        { _kind: 'table', table_key: name, ordinal: 0, name, index: 0, headers: ['项目', '期末余额', '期初余额'],
          rows: [{ label: '库存现金', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 1 }] },
        { _kind: 'heading', title: '受限制的货币资金明细', level: 1 },
        { _kind: 'table', table_key: '受限制的货币资金明细', ordinal: 0, name: '受限制的货币资金明细', index: 1,
          headers: ['项目', '期末余额', '期初余额'],
          rows: [{ label: '保证金', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 2 }] },
      ] }],
    })
    const nodes = sourceNodes({ ...data, entities: [mk('A:s', '货币资金', '甲'), mk('B:s', '货币资金', '乙')] } as unknown as WorkbenchData)
    // 同一企业的「货币资金」与「受限制的货币资金明细」列结构完全相同，但表名不同 ⇒ 各自成表，不并桶
    const tables = nodes.filter((n) => n.kind === 'table')
    expect(tables).toHaveLength(4)
    expect(tables.filter((t) => (t.tableName || '').includes('受限'))).toHaveLength(2)
    expect(tables.filter((t) => (t.tableName || '') === '货币资金')).toHaveLength(2)
    // 同名同列结构的跨企业表才归并：两张「货币资金」表各挂企业标识（multi 合并展示）
    const money = tables.filter((t) => (t.tableName || '') === '货币资金')
    expect(money.map((t) => t.label)).toEqual(['甲 · 货币资金', '乙 · 货币资金'])
    // 标题节点一个（受限制的货币资金明细），挂在科目下；两张受限表都挂它下面
    const headings = nodes.filter((n) => n.kind === 'heading')
    expect(headings).toHaveLength(1)
    expect(headings[0].label).toBe('受限制的货币资金明细')
    const restricted = tables.filter((t) => (t.tableName || '').includes('受限'))
    for (const t of restricted) expect(t.ancestors).toContain(headings[0].key)
  })

  it('左栏：items 带标题行 ⇒ 科目 → 标题行 → 表 → 行；折叠标题隐藏其下的表', () => {
    const withItems = {
      ...data,
      entities: [
        { ...data.entities[0], sections: [{ note_section: '八、5', section_title: '应收账款', tables: [], items: [
          { _kind: 'heading', title: '（1）按账龄披露应收账款', level: 1 },
          { _kind: 'table', table_key: 'k1', ordinal: 0, name: '（1）按账龄披露应收账款', index: 0,
            headers: ['账龄', '期末'], rows: [{ label: '1年以内', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 1 }] },
          { _kind: 'heading', title: '（4）本期实际核销的应收账款', level: 1 },
          { _kind: 'table', table_key: 'k2', ordinal: 0, name: '（4）本期实际核销的应收账款', index: 1,
            headers: [], rows: [{ label: '某医院', row_type: 'data', group: '', group_label: '', group_occurrence: 0, occurrence: 0, amount: 2 }] },
        ] }] },
      ],
    } as unknown as WorkbenchData
    const nodes = sourceNodes(withItems)
    // 标题行与表按来源流交错输出（用户 2026-12-14 反馈：标题→表→下一标题→表，不是标题全在前）
    expect(nodes.map((n) => n.kind)).toEqual(['subject', 'heading', 'table', 'header', 'row', 'heading', 'table', 'row'])
    const headings = nodes.filter((n) => n.kind === 'heading')
    expect(headings.map((h) => h.label)).toEqual(['（1）按账龄披露应收账款', '（4）本期实际核销的应收账款'])
    expect(headings[0].selectable).toBe(false)
    expect(headings[0].ancestors).toEqual([nodes[0].key])
    // 表挂在对应标题下（层级 +1，祖先含标题 key）
    const tables = nodes.filter((n) => n.kind === 'table')
    expect(tables[0].ancestors).toEqual([nodes[0].key, headings[0].key])
    expect(tables[0].level).toBe(2)
    expect(tables[1].ancestors).toEqual([nodes[0].key, headings[1].key])
    // 折叠第一个标题 ⇒ 它下面的表 / 行不可见，第二个标题下的仍可见
    const shown = visibleNodes(nodes, new Set([nodes[0].key, headings[1].key, tables[1].key]))
    expect(shown.map((n) => n.kind)).toEqual(['subject', 'heading', 'heading', 'table', 'row'])
    // 连线 anchor：表 key 口径不变（sourceTableId），行 key 不变
    expect(tables[0].key).toBe(sourceTableId('A:s', 'k1', 0))
  })

  it('同名子标题留在各自父路径；无标题表使用科目；右树按合并科目分组', () => {
    const entity = data.entities[0]
    const first = { ...entity.sections[0].tables[0], table_key: '同名', name: '同名', _kind: 'table' as const }
    const second = { ...first, ordinal: 1, index: 1 }
    const unnamed = { ...first, table_key: '#2', name: '', index: 2, heading_path: [] }
    const heading = (title: string, level: number) => ({ _kind: 'heading' as const, title, level })
    const section = { ...entity.sections[0], tables: [first, second, unnamed], items: [
      heading('主表', 1), heading('分类', 2), first, heading('续表', 1), heading('分类', 2), second, unnamed,
    ] }
    const left = sourceNodes({ ...data, entities: [{ ...entity, sections: [section] }] })
    const branches = left.filter((n) => n.label === '分类')
    expect(new Set(branches.map((n) => n.key)).size).toBe(2)
    const tables = left.filter((n) => n.kind === 'table')
    expect(tables.map((n) => n.ancestors.at(-1))).toEqual([branches[0].key, branches[1].key, left[0].key])
    const right = targetNodes({ ...data, targets: [{ ...data.targets[0], consol_parent: '集团科目',
      consol_parent_key: '五-1', heading_path: ['附表', '分类'] }] })
    expect(right[0].label).toBe('集团科目')
    expect(right[3].ancestors).toEqual(right.slice(0, 3).map((n) => n.key))
  })

  it('跨章节相同引用的表保留两个唯一节点但不允许拖拽', () => {
    const entity = data.entities[0]
    const chapter = entity.sections[0]
    const result = sourceNodes({ ...data, entities: [{ ...entity, sections: [chapter, { ...chapter, note_section: '八、2' }] }] })
    const tables = result.filter((n) => n.kind === 'table')
    expect(tables).toHaveLength(2)
    expect(new Set(result.map((n) => n.key)).size).toBe(result.length)
    expect(tables.every((n) => !n.selectable && n.reason?.includes('跨章节'))).toBe(true)
  })

  it('右栏：章节标题 → 合并表 → 表头行 → 模板行；未绑定模板的表带提示', () => {
    const t = targetNodes({ ...data, targets: [{ ...data.targets[0], template_version_id: null }] } as WorkbenchData)
    expect(t[0]).toMatchObject({ kind: 'subject', label: '货币资金', sub: '八、1', selectable: false })
    expect(t[1]).toMatchObject({ key: targetTableId('五-1-1'), kind: 'table', templateBound: false,
      reason: '未绑定明细模板' })
    expect(t[2]).toMatchObject({ kind: 'row', targetRow: 't1', sid: '五-1-1' })
    const withHeaders = targetNodes({ ...data, targets: [{ ...data.targets[0], headers: ['项目', '期末余额'] }] } as WorkbenchData)
    expect(withHeaders.map((n) => n.kind)).toEqual(['subject', 'table', 'header', 'row'])
    expect(withHeaders[2].label).toContain('期末余额')
  })
})

function ctx(over: Partial<KeyboardContext> = {}): KeyboardContext {
  const nodes = { source: sourceNodes(data), target: targetNodes(data) }
  const c: KeyboardContext = {
    active: 'source',
    cursor: { source: null, target: null },
    visible: { source: nodes.source, target: nodes.target },
    expanded: { source: new Set(), target: new Set() },
    setActive: vi.fn((p: Pane) => { c.active = p }),
    setCursor: vi.fn((p: Pane, k: string | null) => { c.cursor = { ...c.cursor, [p]: k } }),
    toggle: vi.fn(), select: vi.fn(), linkToCursor: vi.fn(), clearSelection: vi.fn(), ignoreSelection: vi.fn(),
    locate: vi.fn(), undo: vi.fn(),
    ...over,
  }
  return c
}
const key = (k: string, extra: Partial<KeyboardEventInit> = {}) => new KeyboardEvent('keydown', { key: k, ...extra })

describe('handleWorkbenchKey', () => {
  it('↓ 跳过分组标题；Tab 切栏；Ctrl+Z 撤销', () => {
    const c = ctx()
    for (let i = 0; i < 3; i += 1) handleWorkbenchKey(key('ArrowDown'), c)   // 科目 → 表 → 「其中：」（分组标题跳过，表头行为空跳过）
    expect(c.cursor.source).toContain('其中：')
    handleWorkbenchKey(key('ArrowDown'), c)
    expect(c.cursor.source).toContain('现金')
    handleWorkbenchKey(key('Tab'), c)
    expect(c.active).toBe('target')
    handleWorkbenchKey(key('z', { ctrlKey: true }), c)
    expect(c.undo).toHaveBeenCalledOnce()
  })

  it('空格选中左栏项并定位；右栏 Enter 对应；Delete / I', () => {
    const tk = sourceTableId('A:s', 'k', 0)
    const c = ctx({ cursor: { source: tk, target: targetTableId('五-1-1') } })
    handleWorkbenchKey(key(' '), c)
    expect(c.select).toHaveBeenCalledWith(tk)
    expect(c.locate).toHaveBeenCalledWith('source', tk)
    c.active = 'target'
    handleWorkbenchKey(key('Enter'), c)
    expect(c.linkToCursor).toHaveBeenCalledOnce()
    handleWorkbenchKey(key('Delete'), c)
    handleWorkbenchKey(key('i'), c)
    expect(c.clearSelection).toHaveBeenCalledOnce()
    expect(c.ignoreSelection).toHaveBeenCalledOnce()
  })

  it('空格在标题上只定位；已聚焦的按钮保留原生 Enter', () => {
    const c = ctx({ cursor: { source: sourceNodes(data)[0].key, target: null } })
    expect(handleWorkbenchKey(key(' '), c)).toBe(true)
    expect(c.locate).toHaveBeenCalledWith('source', c.cursor.source)
    expect(c.select).not.toHaveBeenCalled()
    const ev = key('Enter')
    Object.defineProperty(ev, 'target', { value: document.createElement('button') })
    expect(handleWorkbenchKey(ev, c)).toBe(false)
  })

  it('输入框里不拦截', () => {
    const c = ctx()
    const input = document.createElement('input')
    const ev = key('ArrowDown')
    Object.defineProperty(ev, 'target', { value: input })
    expect(handleWorkbenchKey(ev, c)).toBe(false)
    expect(c.setCursor).not.toHaveBeenCalled()
  })
})
