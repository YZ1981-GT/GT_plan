/**
 * 「汇总设置」弹层与档位徽标测试（spec consol-note-agg-rules-three-tiers 任务 4 / R7.1、R7.2）。
 * 覆盖：范围三选 + 勾选企业 → apply 的 agg_option 形状（picked 且 node_keys 含勾选项）；
 * 按单位 / 按类型 = 归并列预选建议列 + merge_column_auto 标注；自定义列下拉；
 * 无可归并列时「只能平汇」明示；固定表归并禁用；目标表节点 aggKind 透传（徽标数据源）。
 * 复盘①（任务 7）：启发式单一来源 = 后端 suggest_merge_columns 载荷值 ⇒ 组件不再自带 TS 正则，
 * 「接线断言」组证明禁用态 / 自动识别完全由 suggestedColumns prop 驱动（后端改规则前端自动跟随）。
 * el-dialog teleport 到 body ⇒ 断言与元素查询一律走 document.body（同外壳 spec 口径）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import WorkbenchAggSettings from '../WorkbenchAggSettings.vue'
import type { WbAggOption } from '@/services/consolNoteWorkbenchApi'

const ENTITIES = [
  { node_key: 'A:subsidiary', label: '甲公司' },
  { node_key: 'B:subsidiary', label: '乙公司' },
]

type Suggested = { unit?: { header: string; index: number } | null
  type?: { header: string; index: number } | null } | null

function mountAgg(props: {
  headers?: string[]
  aggKind?: 'fixed' | 'floating' | 'mixed'
  aggKindDegraded?: boolean
  suggestedColumns?: Suggested
  initial?: WbAggOption
  entities?: typeof ENTITIES
} = {}) {
  return mount(WorkbenchAggSettings, {
    props: {
      consolSectionId: '五-1-1', title: '货币资金',
      headers: props.headers ?? ['项目名称', '单位名称', '期末余额'],
      aggKind: props.aggKind ?? 'mixed',
      aggKindDegraded: props.aggKindDegraded,
      suggestedColumns: props.suggestedColumns,
      initial: props.initial,
      entities: props.entities ?? ENTITIES,
    },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
}

type W = ReturnType<typeof mountAgg>

/** el-dialog teleport 到 body：一律走 document.body 查询。 */
function bodyOf(w: W): HTMLElement {
  return document.body
}
function query(w: W, testId: string): HTMLElement {
  const el = bodyOf(w).querySelector(`[data-testid="${testId}"]`)
  if (!el) throw new Error(`未找到 [data-testid="${testId}"]；body 文本=${(document.body.textContent || '').slice(0, 200)}`)
  return el as HTMLElement
}
function bodyText(w: W): string {
  return document.body.textContent || ''
}

/** 点「应用」按钮并返回 emit('apply') 的载荷。 */
async function applyOf(w: W): Promise<WbAggOption> {
  const btn = [...bodyOf(w).querySelectorAll('button')]
    .find((b) => (b.textContent || '').includes('应用'))
  if (!btn) throw new Error('未找到「应用」按钮')
  btn.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
  await nextTick()
  const applied = w.emitted('apply')
  expect(applied, '未 emit apply').toBeTruthy()
  return applied![applied!.length - 1][0] as WbAggOption
}

/** 点单选组里的某一项（按 label 文本；原生 click 会触发内层 radio 的 change）。 */
async function pickIn(w: W, testId: string, label: string) {
  const radio = [...query(w, testId).querySelectorAll('label')]
    .find((l) => (l.textContent || '').includes(label)) as HTMLLabelElement | undefined
  if (!radio) throw new Error(`未找到选项「${label}」；现有=${[...query(w, testId).querySelectorAll('label')].map((l) => l.textContent).join('|')}`)
  radio.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
  await nextTick()
}

const wrappers: W[] = []
async function m(props: Parameters<typeof mountAgg>[0] = {}): Promise<W> {
  const w = mountAgg(props)
  wrappers.push(w)
  // el-dialog 内容渲染是异步的（teleport 到 body 后才有 DOM）
  await nextTick()
  await nextTick()
  return w
}
afterEach(() => {
  while (wrappers.length) wrappers.pop()!.unmount()
  document.body.innerHTML = ''
})

describe('WorkbenchAggSettings 挂载渲染', () => {
  it('渲染范围三选与归并四选，默认全级次 + 不平汇（不展开勾选树）', async () => {
    const w = await m()
    const scopeText = query(w, 'agg-scope-kind').textContent || ''
    expect(scopeText).toContain('直接下属')
    expect(scopeText).toContain('全级次')
    expect(scopeText).toContain('选择节点')
    const modeText = query(w, 'agg-floating-mode').textContent || ''
    expect(modeText).toContain('不平汇')
    expect(modeText).toContain('按单位')
    expect(modeText).toContain('按类型')
    expect(modeText).toContain('自定义列')
    expect(bodyOf(w).querySelector('[data-testid="agg-entity-tree"]')).toBeFalsy()
  })

  it('固定表：档位提示 + 归并单选禁用（只有平汇项）', async () => {
    const w = await m({ aggKind: 'fixed' })
    expect(bodyText(w)).toContain('该表档位：固定')
    expect(query(w, 'agg-floating-mode').textContent || '').toContain('不平汇')
    expect(bodyText(w)).toContain('归并方式不适用')
    const radios = [...query(w, 'agg-floating-mode').querySelectorAll('input')]
    expect(radios.length).toBe(1)
    expect(radios.every((r) => r.disabled)).toBe(true)
  })

  it('混合表显示档位「混合」提示', async () => {
    const w = await m({ aggKind: 'mixed' })
    expect(bodyText(w)).toContain('该表档位：混合')
  })

  it('档位降级（复盘④）：aggKindDegraded=true 时补中文告警，设置仍可操作', async () => {
    const w = await m({ aggKind: 'fixed', aggKindDegraded: true })
    expect(query(w, 'agg-degraded-alert').textContent || '')
      .toContain('该表来源行未与章节对上，档位判定可能不准，汇总设置仍可用')
    // 告警不阻断设置：范围单选可用、应用照常 emit
    const opt = await applyOf(w)
    expect(opt.scope).toEqual({ kind: 'all' })
  })

  it('档位未降级：不出现降级告警', async () => {
    const w = await m({ aggKind: 'mixed', aggKindDegraded: false })
    expect(bodyOf(w).querySelector('[data-testid="agg-degraded-alert"]')).toBeFalsy()
  })

  it('表无可归并列：明示「只能平汇」，自定义列禁用（按单位/按类型项不存在）', async () => {
    const w = await m({
      headers: ['项目名称', '金额'],
      suggestedColumns: { unit: null, type: null },
    })
    expect(query(w, 'agg-no-merge-column').textContent || '').toContain('该表无可归并列，只能平汇')
    const items = [...query(w, 'agg-floating-mode').querySelectorAll('.el-radio')].map((l) => ({
      text: (l.textContent || '').trim(), cls: l.className || '',
    }))
    // 无启发式候选时「按单位」「按类型」radio 直接隐藏（disabled 分支不渲染选项本身），
    // 「自定义列」保留但禁用（仍可回显已存自定义列设置）
    const custom = items.find((i) => i.text.startsWith('自定义列'))
    expect(custom, `未找到「自定义列」；现有=${items.map((i) => i.text).join('|')}`).toBeTruthy()
    expect(custom!.cls.includes('is-disabled')).toBe(true)
    const flatten = items.find((i) => i.text.startsWith('不平汇'))
    expect(flatten!.cls).not.toContain('is-disabled')
  })
})

describe('WorkbenchAggSettings 交互与 emit 形状', () => {
  it('默认应用：scope=all + floating_mode=flatten', async () => {
    const w = await m()
    const opt = await applyOf(w)
    expect(opt.scope).toEqual({ kind: 'all' })
    expect(opt.floating_mode).toBe('flatten')
    expect(opt.merge_column).toBeUndefined()
  })

  it('范围切「选择节点」展开勾选树，勾选企业后 apply 带 kind=picked 与 node_keys', async () => {
    const w = await m()
    await pickIn(w, 'agg-scope-kind', '选择节点')
    const treeEl = query(w, 'agg-entity-tree')
    expect(treeEl).toBeTruthy()
    // 通过树组件实例勾选（jsdom 下点复选框 DOM 路径不稳）
    const treeComp = w.findComponent({ name: 'ElTree' })
    ;(treeComp.vm as any).setCheckedKeys(['B:subsidiary'])
    await nextTick()
    expect(query(w, 'agg-picked-count').textContent || '').toContain('乙公司')
    const opt = await applyOf(w)
    expect(opt.scope).toEqual({ kind: 'picked', node_keys: ['B:subsidiary'] })
  })

  it('按单位：归并列预选启发式「单位名称」列，merge_column_auto=true', async () => {
    const w = await m({ suggestedColumns: { unit: { header: '单位名称', index: 1 }, type: null } })
    await pickIn(w, 'agg-floating-mode', '按单位')
    expect(query(w, 'agg-merge-auto-note').textContent || '').toContain('自动识别')
    const opt = await applyOf(w)
    expect(opt.floating_mode).toBe('by_column')
    expect(opt.merge_column).toEqual({ header: '单位名称', index: 1 })
    expect(opt.merge_column_auto).toBe(true)
  })

  it('按类型：headers 含「性质」列时预选该列', async () => {
    const w = await m({
      headers: ['项目名称', '款项性质', '金额'],
      suggestedColumns: { unit: null, type: { header: '款项性质', index: 1 } },
    })
    await pickIn(w, 'agg-floating-mode', '按类型')
    const opt = await applyOf(w)
    expect(opt.floating_mode).toBe('by_column')
    expect(opt.merge_column).toEqual({ header: '款项性质', index: 1 })
    expect(opt.merge_column_auto).toBe(true)
  })

  it('自定义列：下拉选非候选列 ⇒ merge_column 带该列、auto=false、无「自动识别」标注', async () => {
    const w = await m({ suggestedColumns: { unit: { header: '单位名称', index: 1 }, type: null } })
    await pickIn(w, 'agg-floating-mode', '自定义列')
    await nextTick()
    const select = w.findComponent({ name: 'ElSelect' })
    select.vm.$emit('update:modelValue', 2)  // 第 3 列「期末余额」，非启发式候选
    await nextTick()
    expect(bodyOf(w).querySelector('[data-testid="agg-merge-auto"]')).toBeFalsy()
    const opt = await applyOf(w)
    expect(opt.floating_mode).toBe('by_column')
    expect(opt.merge_column).toEqual({ header: '期末余额', index: 2 })
    expect(opt.merge_column_auto).toBe(false)
  })

  it('自定义列：选中启发式候选列 ⇒ 标「自动识别」且 auto=true', async () => {
    const w = await m({ suggestedColumns: { unit: { header: '单位名称', index: 1 }, type: null } })
    await pickIn(w, 'agg-floating-mode', '自定义列')
    await nextTick()
    const select = w.findComponent({ name: 'ElSelect' })
    select.vm.$emit('update:modelValue', 1)  // 「单位名称」= 启发式候选
    await nextTick()
    expect(query(w, 'agg-merge-auto').textContent || '').toContain('自动识别')
    const opt = await applyOf(w)
    expect(opt.merge_column).toEqual({ header: '单位名称', index: 1 })
    expect(opt.merge_column_auto).toBe(true)
  })

  it('initial 回显：picked 范围 + 按单位归并 ⇒ 勾选树展开、初值已勾、apply 原样带回', async () => {
    const w = await m({
      suggestedColumns: { unit: { header: '单位名称', index: 1 }, type: null },
      initial: {
        scope: { kind: 'picked', node_keys: ['A:subsidiary'] },
        floating_mode: 'by_column',
        merge_column: { header: '单位名称', index: 1 },
        merge_column_auto: true,
      },
    })
    expect(query(w, 'agg-entity-tree')).toBeTruthy()
    expect(query(w, 'agg-picked-count').textContent || '').toContain('甲公司')
    // merge_column 落在启发式单位列 ⇒ 档位回到「按单位」
    const opt = await applyOf(w)
    expect(opt.scope).toEqual({ kind: 'picked', node_keys: ['A:subsidiary'] })
    expect(opt.merge_column).toEqual({ header: '单位名称', index: 1 })
    expect(opt.merge_column_auto).toBe(true)
  })

  it('取消 initial 已勾节点后应用 ⇒ 该节点不复活（勾选树是唯一真源）', async () => {
    const w = await m({
      initial: {
        scope: { kind: 'picked', node_keys: ['A:subsidiary', 'B:subsidiary'] },
        floating_mode: 'flatten',
      },
    })
    await pickIn(w, 'agg-scope-kind', '选择节点')
    const treeComp = w.findComponent({ name: 'ElTree' })
    // 用户取消甲公司，只留乙公司
    ;(treeComp.vm as any).setCheckedKeys(['B:subsidiary'])
    await nextTick()
    const opt = await applyOf(w)
    expect(opt.scope).toEqual({ kind: 'picked', node_keys: ['B:subsidiary'] })
  })

  it('固定表应用时归并强制 flatten（范围仍可设）', async () => {
    const w = await m({ aggKind: 'fixed' })
    await pickIn(w, 'agg-scope-kind', '直接下属')
    const opt = await applyOf(w)
    expect(opt.scope).toEqual({ kind: 'direct' })
    expect(opt.floating_mode).toBe('flatten')
    expect(opt.merge_column).toBeUndefined()
  })
})

describe('接线断言：归并列启发式单一来源 = 后端载荷（复盘①）', () => {
  const COMPONENT_PATH = resolve(__dirname, '..', 'WorkbenchAggSettings.vue')

  it('组件源码不含 TS 启发式实现（findIndex 单位/类型关键词），只有载荷 prop 消费', () => {
    const src = readFileSync(COMPONENT_PATH, 'utf-8').replace(/\/\/.*$/gm, '')
    expect(src).not.toContain('/类型|性质|种类/')
    expect(src).not.toMatch(/includes\('单位'\)/)
    expect(src).not.toMatch(/findIndex\(/)
    expect(src).toContain('suggestedColumns')
  })

  it('禁用态与「只能平汇」完全由 suggestedColumns 载荷驱动：headers 含关键词但载荷无候选 ⇒ 按单位/按类型禁用', async () => {
    // headers 里明明有「单位名称」「款项性质」，但后端载荷两档 None ⇒ 组件不再自作主张
    const w = await m({
      headers: ['项目名称', '单位名称', '款项性质', '期末余额'],
      suggestedColumns: { unit: null, type: null },
    })
    expect(query(w, 'agg-no-merge-column')).toBeTruthy()
    const radios = [...query(w, 'agg-floating-mode').querySelectorAll('.el-radio')]
    const byUnit = radios.find((r) => (r.textContent || '').includes('按单位'))
    const byType = radios.find((r) => (r.textContent || '').includes('按类型'))
    expect(byUnit && byUnit.className.includes('is-disabled')).toBe(true)
    expect(byType && byType.className.includes('is-disabled')).toBe(true)
  })

  it('headers 无关键词但载荷给出候选 ⇒ 按单位/按类型可用（后端改规则前端自动跟随）', async () => {
    const w = await m({
      headers: ['项目', '备注A', '备注B'],
      suggestedColumns: { unit: { header: '备注A', index: 1 }, type: null },
    })
    expect(bodyOf(w).querySelector('[data-testid="agg-no-merge-column"]')).toBeFalsy()
    await pickIn(w, 'agg-floating-mode', '按单位')
    const opt = await applyOf(w)
    expect(opt.merge_column).toEqual({ header: '备注A', index: 1 })
    expect(opt.merge_column_auto).toBe(true)
  })

  it('缺省 suggestedColumns（老载荷无该键）⇒ 按无候选降级，不炸', async () => {
    const w = await m({ suggestedColumns: undefined })
    expect(query(w, 'agg-no-merge-column')).toBeTruthy()
    const opt = await applyOf(w)
    expect(opt.floating_mode).toBe('flatten')
  })
})

describe('目标表节点档位徽标数据（workbenchTree.aggKind 透传）', () => {
  // 徽标文本映射在 shell targetBadges（ConsolNoteMappingWorkbench.spec 外壳接线用例覆盖）；
  // 这里对 targetNodes 的 aggKind 透传做纯函数级验证
  it('targetNodes 把载荷 agg_kind 透传到表节点，无值不透传', async () => {
    const { targetNodes } = await import('../workbenchTree')
    const nodes = targetNodes({
      consol_parent: '货币资金', template_type: 'soe', node_key: null,
      targets: [
        { consol_section_id: 's1', title: '表A', seq: 1, standalone_note_section: '八、1',
          standalone_section_title: '货币资金', standalone_table_name: '货币资金', headers: [],
          template_version_id: 'v1', template_rows: [], agg_kind: 'fixed' },
        { consol_section_id: 's2', title: '表B', seq: 2, standalone_note_section: '八、1',
          standalone_section_title: '货币资金', standalone_table_name: '货币资金', headers: [],
          template_version_id: 'v1', template_rows: [], agg_kind: 'floating' },
        { consol_section_id: 's3', title: '表C', seq: 3, standalone_note_section: '八、1',
          standalone_section_title: '货币资金', standalone_table_name: '货币资金', headers: [],
          template_version_id: 'v1', template_rows: [], agg_kind: 'mixed' },
        { consol_section_id: 's4', title: '表D', seq: 4, standalone_note_section: '八、1',
          standalone_section_title: '货币资金', standalone_table_name: '货币资金', headers: [],
          template_version_id: 'v1', template_rows: [] },
      ],
      entities: [], table_mappings: [], row_mappings: [], draft: null,
      stats: {} as any,
    } as any)
    const bySid = new Map(nodes.filter((n) => n.kind === 'table').map((n) => [n.sid, n]))
    expect(bySid.get('s1')!.aggKind).toBe('fixed')
    expect(bySid.get('s2')!.aggKind).toBe('floating')
    expect(bySid.get('s3')!.aggKind).toBe('mixed')
    expect(bySid.get('s4')!.aggKind).toBeUndefined()
  })
})