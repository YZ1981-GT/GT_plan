/**
 * 底稿页签的已裁剪过滤与底稿目录置灰（spec c-class-one-click-trim R4.1 / R4.2）。
 */
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, ref, type Component, type Ref } from 'vue'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import type { SheetRenderConfigWire } from '@/types/renderConfig'
import GtBArchitectureTree from '@/components/workpaper/GtBArchitectureTree.vue'
import GtCycleDirectoryCard from '@/components/workpaper/GtCycleDirectoryCard.vue'
import E1TabDirectory from '@/components/workpaper/e1/E1TabDirectory.vue'
import {
  injectTrimHiddenByDefault, injectTrimmedSheetCodes, isTrimmedTab, sheetCodeOf, showTrimmedToggle, trimmedTabTitle,
  useTrimmedSheetFilter,
} from '../trimmedSheets'

// 异步组件按模块对象解析：要带 __esModule，Vue 才取 default
vi.mock('@/components/workpaper/e1/E1PreparationHandbookDialog.vue', () => ({
  __esModule: true, default: { name: 'E1PreparationHandbookDialog', render: () => null },
}))
vi.mock('@/services/cycleHandbookRegistry', () => ({ getCycleHandbookLoader: () => null }))

const sheet = (name: string, over: Partial<SheetRenderConfigWire> = {}): SheetRenderConfigWire => ({
  sheet_name: name, componentType: 'd-form-table', schema: null, html_data: null, cross_refs: [], ...over,
})

/** `hidden` = render-config 顶层 c_class_trim_active（项目有生效的 C 类一键裁剪） */
function harness(initial: SheetRenderConfigWire[], initialSheet?: Ref<string | null>, hidden = ref(true)) {
  const sheets = ref(initial)
  let api!: ReturnType<typeof useTrimmedSheetFilter>
  let injected!: ReturnType<typeof injectTrimmedSheetCodes>
  let injectedHidden!: ReturnType<typeof injectTrimHiddenByDefault>
  const Child = defineComponent({
    setup() {
      injected = injectTrimmedSheetCodes()
      injectedHidden = injectTrimHiddenByDefault()
      return () => h('i')
    },
  })
  mount(defineComponent({
    setup() {
      api = useTrimmedSheetFilter(sheets, initialSheet ? () => initialSheet.value : undefined, () => hidden.value)
      return () => h(Child)
    },
  }))
  return { sheets, api, hidden, injected: () => injected, injectedHidden: () => injectedHidden }
}

const names = (list: SheetRenderConfigWire[]) => list.map((s) => s.sheet_name)

describe('页签标签', () => {
  it('已裁页签悬停说明带理由；合成页签（无裁剪字段）照常', () => {
    expect(isTrimmedTab({ sheet_name: '周转率分析D2-5', trimmed: true, trim_reason: 'C 类简化' })).toBe(true)
    expect(trimmedTabTitle({ sheet_name: '周转率分析D2-5', trimmed: true, trim_reason: 'C 类简化' }))
      .toBe('周转率分析D2-5（已裁剪：C 类简化）')
    expect(trimmedTabTitle({ sheet_name: '周转率分析D2-5', trimmed: true })).toBe('周转率分析D2-5（已裁剪：）')
    expect(isTrimmedTab({ sheet_name: '完整Excel' })).toBe(false)
    expect(trimmedTabTitle({ sheet_name: '完整Excel' })).toBe('完整Excel')
  })
})

describe('sheetCodeOf', () => {
  it('取名称里最后一个底稿编码（与后端清单键同口径）', () => {
    expect(sheetCodeOf('审定表D2-1')).toBe('D2-1')
    expect(sheetCodeOf('货币资金实质性程序表E26A')).toBe('E26A')
    expect(sheetCodeOf('折旧测算表（含减值）H1-12')).toBe('H1-12')
    expect(sheetCodeOf('D2-6 检查表 D2-7')).toBe('D2-7')
    expect(sheetCodeOf('说明')).toBe('')
    expect(sheetCodeOf(null)).toBe('')
  })
})

describe('useTrimmedSheetFilter', () => {
  const list = () => [
    sheet('底稿目录', { componentType: 'b-index' }),
    sheet('审定表D2-1'),
    sheet('周转率分析D2-5', { trimmed: true, trim_reason: 'C 类简化', sheet_code: 'D2-5' }),
    sheet('检查表D2-7', { trimmed: true, trim_reason: '随程序行 D2-6至D2-13 裁剪：无业务' }),
    sheet('说明页', { componentType: 'skip' }),
  ]

  it('有生效的 C 类裁剪：默认隐藏已裁剪与 skip 页签；打开开关显示已裁剪；计数与编码集合（注入给目录）', async () => {
    const { api, injected, injectedHidden } = harness(list())
    expect(names(api.visibleSheets.value)).toEqual(['底稿目录', '审定表D2-1'])
    expect(api.trimmedCount.value).toBe(2)
    expect([...api.trimmedCodes.value].sort()).toEqual(['D2-5', 'D2-7'])
    expect(injected().value).toBe(api.trimmedCodes.value)
    expect(injectedHidden().value).toBe(true)
    api.showTrimmed.value = true
    await nextTick()
    expect(names(api.visibleSheets.value)).toEqual(['底稿目录', '审定表D2-1', '周转率分析D2-5', '检查表D2-7'])
  })

  it('没有生效的 C 类裁剪：已裁页签照常显示（与执行前一致），开关可隐藏；用户动过之后不再跟随项目', async () => {
    const { api, hidden, injectedHidden } = harness(list(), undefined, ref(false))
    expect(names(api.visibleSheets.value)).toEqual(['底稿目录', '审定表D2-1', '周转率分析D2-5', '检查表D2-7'])
    expect(api.trimmedCount.value).toBe(2) // 开关照常出现
    expect(injectedHidden().value).toBe(false)
    hidden.value = true // 项目执行了 C 类裁剪、重新读取 render-config：用户没动过开关 ⇒ 跟随
    await nextTick()
    expect(api.showTrimmed.value).toBe(false)
    api.showTrimmed.value = true
    hidden.value = false
    hidden.value = true
    await nextTick()
    expect(api.showTrimmed.value).toBe(true)
  })

  it('开关默认值：跟随传入的「默认隐藏」，写入后以写入为准', () => {
    const hidden = ref(false)
    const toggle = showTrimmedToggle(hidden)
    expect(toggle.value).toBe(true)
    hidden.value = true
    expect(toggle.value).toBe(false)
    toggle.value = true
    hidden.value = false
    expect(toggle.value).toBe(true)
    expect(showTrimmedToggle(() => true).value).toBe(false)
  })

  it('全部可见页签都被裁时照常显示，不出现空白；没有已裁页签时与原口径一致', () => {
    const all = harness([sheet('周转率分析D2-5', { trimmed: true }), sheet('检查表D2-7', { trimmed: true })])
    expect(names(all.api.visibleSheets.value)).toEqual(['周转率分析D2-5', '检查表D2-7'])
    const none = harness([sheet('说明页', { componentType: 'skip' })])
    expect(names(none.api.visibleSheets.value)).toEqual(['说明页'])
    expect(none.api.trimmedCount.value).toBe(0)
  })

  it('跳到被隐藏的已裁页签时自动打开开关；跳到可见页签不动开关', () => {
    const { api } = harness(list())
    expect(api.sheetsFor('审定表D2-1')).toBe(api.visibleSheets.value)
    expect(api.showTrimmed.value).toBe(false)
    expect(names(api.sheetsFor('周转率分析D2-5'))).toContain('周转率分析D2-5')
    expect(api.showTrimmed.value).toBe(true)
  })

  it('深链 initialSheet 指向已裁页签：页签数据到达后自动显示', async () => {
    const initial = ref<string | null>('检查表D2-7')
    const { sheets, api } = harness([], initial)
    expect(api.showTrimmed.value).toBe(false)
    sheets.value = list()
    await nextTick()
    expect(api.showTrimmed.value).toBe(true)
  })

  it('不在底稿渲染器里：编码集合为空集，「默认隐藏」为否（程序表照常显示不适用行）', () => {
    let codes!: ReturnType<typeof injectTrimmedSheetCodes>
    let hidden!: ReturnType<typeof injectTrimHiddenByDefault>
    mount(defineComponent({
      setup() {
        codes = injectTrimmedSheetCodes()
        hidden = injectTrimHiddenByDefault()
        return () => h('i')
      },
    }))
    expect(codes.value.size).toBe(0)
    expect(hidden.value).toBe(false)
  })
})

describe('底稿目录（GtBArchitectureTree）置灰已裁剪的表', () => {
  it('卡片按页签名 / 索引号编码命中已裁集合：加 is-trimmed 并标「已裁剪」', () => {
    const htmlData = { navigation_rows: [
      { content: '审定表D2-1', index_ref: 'D2-1', component_type: 'd-form-table' },
      { content: '周转率分析D2-5', index_ref: 'D2-5', component_type: 'd-form-table' },
      { content: '检查表', index_ref: 'D2-7', component_type: 'd-form-table', status: 'pending' },
    ] }
    const Host = defineComponent({
      setup() {
        useTrimmedSheetFilter(ref([sheet('周转率分析D2-5', { trimmed: true }), sheet('检查表D2-7', { trimmed: true })]))
        return () => h(GtBArchitectureTree, { htmlData })
      },
    })
    const w = mount(Host, { global: { plugins: [ElementPlus] } })
    const cards = w.findAll('.gt-b-arch__card')
    const byName = (n: string) => cards.find((c) => c.text().includes(n))!
    expect(byName('审定表D2-1').classes()).not.toContain('is-trimmed')
    expect(byName('周转率分析D2-5').classes()).toContain('is-trimmed')
    expect(byName('周转率分析D2-5').text()).toContain('已裁剪')
    expect(byName('检查表').classes()).toContain('is-trimmed')  // 页签名无编码时按索引号
    expect(byName('检查表').text()).toContain('已裁剪')
    expect(byName('审定表D2-1').text()).not.toContain('已裁剪')
  })
})

describe('底稿目录卡：已裁剪的表不计进度、不列结论标签', () => {
  function mountUnder(component: Component, props: Record<string, unknown>, trimmed: string[]) {
    const Host = defineComponent({
      setup() {
        useTrimmedSheetFilter(ref(trimmed.map((code) => sheet(`表${code}`, { trimmed: true }))))
        return () => h(component, props)
      },
    })
    return mount(Host, { global: { plugins: [ElementPlus], stubs: { GtReviewTrigger: true } } })
  }

  it('通用目录卡（D~N）：派生子表时跳过已裁编码', () => {
    const rows = ['D2-1', 'D2-2', 'D2-5', 'D2-7', 'D2-13'].map((code) => ({ content: `表${code}`, index_ref: code }))
    const w = mountUnder(GtCycleDirectoryCard, { wpCode: 'D2', availableSheets: rows }, ['D2-5', 'D2-13'])
    const tags = w.findAll('.concl-tag').map((t) => t.text())
    expect(tags).toEqual(['D2-1 未填', 'D2-2 未填', 'D2-7 未填'])
    expect(w.text()).toContain('编制进度 0/3')
    expect(w.text()).toContain('已填 0/3')
  })

  it('E1 目录卡：写死的表清单按已裁编码过滤', () => {
    const w = mountUnder(E1TabDirectory, {}, ['E1-11', 'E1-14', 'E1-15'])
    const tags = w.findAll('.concl-tag').map((t) => t.text().split(' ')[0])
    expect(tags).not.toContain('E1-11')
    expect(tags).not.toContain('E1-14')
    expect(tags).toContain('E1-1')
    expect(w.text()).toContain(`编制进度 0/${tags.length}`)
    expect(tags).toHaveLength(16)
  })
})
