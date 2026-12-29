/**
 * spec consol-five-feature-closure R5：合并报表 / 合并试算右键业务动作；单体试算 ?account_code= 深链定位。
 */
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { nextTick, ref } from 'vue'

const { drillEntries, message } = vi.hoisted(() => ({
  drillEntries: vi.fn(),
  message: { info: vi.fn(), warning: vi.fn() },
}))
vi.mock('@/services/consolidationApi', () => ({ drillConsolRowEntries: (...a: any[]) => drillEntries(...a) }))
vi.mock('element-plus', () => ({ ElMessage: message }))

import { findNoteSection, useConsolCellActions } from '../composables/useConsolCellActions'
import { routeAccountCode, useTrialRouteFocus } from '@/composables/useTrialRouteFocus'

const TREE = [
  { label: '五、合并财务报表项目注释', children: [
    { section_id: 's-cash', title: '货币资金' },
    { section_id: 's-ar', title: '应收账款' },
  ] },
]

describe('findNoteSection', () => {
  it('去掉序号、「其中：」与空白后按章节标题精确比对', () => {
    expect(findNoteSection(TREE, '货币资金')).toEqual({ section_id: 's-cash', title: '货币资金' })
    expect(findNoteSection(TREE, '  其中：应收 账款')).toEqual({ section_id: 's-ar', title: '应收账款' })
    expect(findNoteSection(TREE, '1、货币资金')).toEqual({ section_id: 's-cash', title: '货币资金' })
    expect(findNoteSection(TREE, '应收票据')).toBeNull()
    expect(findNoteSection(TREE, '')).toBeNull()
  })
})

function setup(row: any, measure: any = null) {
  const deps = {
    projectId: () => 'p-g', year: () => 2025, row: () => row, measure: () => measure,
    reportType: () => 'balance_sheet', nodeKey: () => 'G:consol', noteTree: ref<any[]>(TREE),
    openNoteSection: vi.fn(), openWorksheet: vi.fn(), openFormulaSource: vi.fn(),
    drillOpen: vi.fn(),
  }
  const actions = useConsolCellActions({ ...deps, drill: () => ({ open: deps.drillOpen }) })
  return { deps, actions }
}

describe('useConsolCellActions', () => {
  beforeEach(() => { drillEntries.mockReset(); message.info.mockReset() })
  const ROW = { row_code: 'BS-002', row_name: '货币资金', linear: true, consolidated: '70.00', elim_trade: '-30.00', individual: '100.00' }

  it('查看抵销分录：试算按所点列的度量；个别数列 / 报表页回到合并数口径', async () => {
    let { deps, actions } = setup(ROW, 'elim_trade')
    await actions.run('entries')
    expect(deps.drillOpen).toHaveBeenCalledWith(expect.objectContaining({ measure: 'elim_trade', cell: '-30.00', nodeKey: 'G:consol' }))
    ;({ deps, actions } = setup(ROW, 'individual'))
    await actions.run('entries')
    expect(deps.drillOpen).toHaveBeenCalledWith(expect.objectContaining({ measure: 'consolidated', cell: '70.00' }))
    ;({ deps, actions } = setup({ ...ROW, consolidated_with_drafts: '62.00' }, 'consolidated_with_drafts'))
    await actions.run('entries')
    expect(deps.drillOpen).toHaveBeenCalledWith(expect.objectContaining({ measure: 'consolidated_with_drafts', cell: '62.00', label: '含草稿分录' }))
    ;({ deps, actions } = setup(ROW, null))
    await actions.run('individual')
    expect(deps.drillOpen).toHaveBeenCalledWith(expect.objectContaining({ measure: 'individual', cell: '100.00', label: '各企业个别数' }))
  })

  it('跳转合并附注：同名章节打开；没有同名章节给中文提示', async () => {
    let { deps, actions } = setup(ROW)
    await actions.run('note')
    expect(deps.openNoteSection).toHaveBeenCalledWith({ section_id: 's-cash', title: '货币资金' })
    ;({ deps, actions } = setup({ ...ROW, row_name: '应收票据' }))
    await actions.run('note')
    expect(deps.openNoteSection).not.toHaveBeenCalled()
    expect(message.info).toHaveBeenCalledWith('合并附注目录中没有与「应收票据」同名的章节')
  })

  it('打开合并底稿页签：按分录来源 origin 找页签，多个来源提示其余页签；没有来源给原因', async () => {
    drillEntries.mockResolvedValue({ lines: [
      { origin: 'manual' }, { origin: 'ws_internal_cashflow' }, { origin: 'ws_internal_arap' }, { origin: 'ws_internal_cashflow' },
    ] })
    let { deps, actions } = setup(ROW, 'elim_trade')
    await actions.run('worksheet')
    expect(drillEntries).toHaveBeenCalledWith('p-g', expect.objectContaining({ rowCode: 'BS-002', measure: 'consolidated', nodeKey: 'G:consol', year: 2025 }))
    expect(deps.openWorksheet).toHaveBeenCalledWith('internal_cashflow')
    expect(message.info).toHaveBeenCalledWith('该行的抵销分录还来自：内部往来抵消')

    drillEntries.mockResolvedValue({ lines: [{ origin: 'manual' }] })
    ;({ deps, actions } = setup(ROW))
    await actions.run('worksheet')
    expect(deps.openWorksheet).not.toHaveBeenCalled()
    expect(message.info).toHaveBeenLastCalledWith('该行没有来自合并底稿页签的抵销分录（可能是手工录入或没有抵销）')
  })

  it('查看公式来源按行次打开；不在报表行上右键只提示不动作', async () => {
    let { deps, actions } = setup(ROW)
    await actions.run('formula')
    expect(deps.openFormulaSource).toHaveBeenCalledWith('BS-002', '货币资金')
    ;({ deps, actions } = setup({}))
    await actions.run('entries')
    expect(deps.drillOpen).not.toHaveBeenCalled()
    expect(message.info).toHaveBeenCalledWith('请在报表行上右键')
  })
})

describe('useTrialRouteFocus', () => {
  const route = (query: Record<string, any>, fullPath = '/p/trial') => ({ query, fullPath }) as any

  it('?account_code= 优先，?highlight_row= 同义', () => {
    expect(routeAccountCode(route({ account_code: '1122', highlight_row: '1001' }))).toBe('1122')
    expect(routeAccountCode(route({ highlight_row: ['1001'] }))).toBe('1001')
    expect(routeAccountCode(route({}))).toBe('')
  })

  it('行加载完后定位到该科目行，只定位一次；找不到给中文提示', async () => {
    const rows = ref<any[]>([])
    const loading = ref(true)
    const setCurrentRow = vi.fn()
    const tableRef = ref<any>({ setCurrentRow, $el: null })
    const notify = { warning: vi.fn() }
    useTrialRouteFocus(route({ account_code: '1122' }), { rows, tableRef, loading }, notify)
    rows.value = [{ standard_account_code: '1001' }, { standard_account_code: '1122' }]
    await nextTick(); await nextTick(); await nextTick()
    expect(setCurrentRow).not.toHaveBeenCalled() // 还在加载 ⇒ 不定位（行可能是上一次的）
    loading.value = false
    await nextTick(); await nextTick(); await nextTick()
    expect(setCurrentRow).toHaveBeenCalledWith(rows.value[1])
    rows.value = [...rows.value, { standard_account_code: '2202' }]
    await nextTick(); await nextTick()
    expect(setCurrentRow).toHaveBeenCalledTimes(1)

    const rows2 = ref<any[]>([{ standard_account_code: '1001' }])
    useTrialRouteFocus(route({ account_code: '9999' }, '/p/trial?x'), { rows: rows2, tableRef, loading: ref(false) }, notify)
    await nextTick()
    expect(notify.warning).toHaveBeenCalledWith('试算表中没有科目 9999')
  })
})
