/**
 * spec consol-five-feature-closure R5.4：合并附注右键「查看各企业单体附注」。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { mount } from '@vue/test-utils'

const { push, message } = vi.hoisted(() => ({ push: vi.fn(), message: { info: vi.fn() } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('element-plus', () => ({ ElMessage: message }))

import ConsolStandaloneNotePicker from '../ConsolStandaloneNotePicker.vue'

const STUBS = {
  'el-dialog': defineComponent({ props: ['modelValue'], setup(p, { slots }) { return () => (p.modelValue ? h('div', slots.default?.()) : null) } }),
  'el-table': defineComponent({
    props: ['data'],
    provide() { return { rows: () => (this as any).data || [] } },
    setup(_, { slots }) { return () => h('div', slots.default?.()) },
  }),
  'el-table-column': defineComponent({
    inject: ['rows'],
    setup(_, { slots }) { return function (this: any) { return h('div', this.rows().map((r: any) => h('div', slots.default?.({ row: r })))) } },
  }),
  'el-button': defineComponent({
    emits: ['click'],
    setup(_, { slots, emit, attrs }) { return () => h('button', { 'data-testid': (attrs as any)['data-testid'], onClick: () => emit('click') }, slots.default?.()) },
  }),
}

const node = (key: string, kind: string, project_id: string | null = null, children: any[] = []) =>
  ({ node_key: key, kind, project_id, display_name: key, company_name: key, company_code: key, children }) as any
const ROOT = node('G:consol', 'aggregate', 'p-g', [node('G:consol_elim', 'elim'), node('G:parent', 'data', 'p-gp'), node('B:sub', 'data', null)])
const NOTE_TREE = [{ children: [
  { section_id: '五-1-2', standalone: { note_section: '八、1', section_title: '货币资金' } },
  { section_id: '五-9-9', standalone: null },
] }]

const mountPicker = () => mount(ConsolStandaloneNotePicker, { props: { root: ROOT, noteTree: NOTE_TREE, year: 2025 }, global: { stubs: STUBS } })

describe('ConsolStandaloneNotePicker', () => {
  beforeEach(() => { push.mockReset(); message.info.mockReset() })

  it('列出子树内数据企业（不含差额户）；建了单户项目的可跳到同一章节并带年度，没建的不能跳', async () => {
    const w = mountPicker()
    ;(w.vm as any).open('五-1-2')
    await nextTick()
    expect((w.vm as any).state.title).toBe('各企业单体附注 — 货币资金')
    expect((w.vm as any).state.companies.map((c: any) => c.nodeKey)).toEqual(['G:parent', 'B:sub'])
    expect(w.find('[data-testid="consol-standalone-note-B:sub"]').exists()).toBe(false)
    expect(w.text()).toContain('未建单户项目')
    await w.find('[data-testid="consol-standalone-note-G:parent"]').trigger('click')
    expect(push).toHaveBeenCalledWith({ path: '/projects/p-gp/disclosure-notes', query: { section: '八、1', year: '2025' } })
    expect((w.vm as any).state.visible).toBe(false)
  })

  it('合并特有章节 / 未选章节只提示，不打开', () => {
    const w = mountPicker()
    ;(w.vm as any).open('五-9-9')
    expect(message.info).toHaveBeenCalledWith('该章节是合并特有章节，单体附注没有对应章节')
    ;(w.vm as any).open('')
    expect(message.info).toHaveBeenCalledWith('请先在左侧选择附注章节')
    expect((w.vm as any).state.visible).toBe(false)
  })
})
