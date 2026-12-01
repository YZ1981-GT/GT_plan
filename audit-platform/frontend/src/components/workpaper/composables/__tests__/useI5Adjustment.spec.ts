/**
 * useI5Adjustment — I5-3 调整分录汇总单测
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'
import {
  useI5Adjustment,
  categoryFromLegacy,
  entryTypeFromCategory,
  buildI5ExpenseReclassDraft,
  buildI5CurrentPortionReclassDraft,
} from '../useI5Adjustment'
import { applyAjeFromI53 } from '../i5AdjudicationModel'

vi.mock('@/utils/eventBus', () => ({
  eventBus: { emit: vi.fn(), on: vi.fn(), off: vi.fn() },
}))

vi.mock('@/services/apiProxy', () => ({
  api: { get: vi.fn(), post: vi.fn() },
}))

vi.mock('@/services/apiPaths/accounting', () => ({
  adjustments: {
    list: (pid: string) => `/api/projects/${pid}/adjustments`,
    create: (pid: string) => `/api/projects/${pid}/adjustments`,
  },
}))

function makeMap(extra?: Record<string, unknown>) {
  const m = new Map<string, { item_id: string; conclusion: null; remark: string | null }>()
  if (extra) {
    for (const [k, v] of Object.entries(extra)) {
      m.set(k, {
        item_id: k,
        conclusion: null,
        remark: typeof v === 'string' ? v : JSON.stringify(v),
      })
    }
  }
  return ref(m)
}

describe('categoryFromLegacy / entryTypeFromCategory', () => {
  it('maps Excel categories', () => {
    expect(categoryFromLegacy({ category: '账项调整' })).toBe('账项调整')
    expect(categoryFromLegacy({ category: '报表调整' })).toBe('报表调整')
    expect(categoryFromLegacy({ entryType: 'RJE' })).toBe('报表调整')
  })

  it('derives entryType from category', () => {
    expect(entryTypeFromCategory('账项调整')).toBe('AJE')
    expect(entryTypeFromCategory('其他')).toBe('AJE')
    expect(entryTypeFromCategory('报表调整')).toBe('RJE')
  })
})

describe('buildI5ExpenseReclassDraft / buildI5CurrentPortionReclassDraft', () => {
  it('费用化重分类借贷成对平衡，贷方取报表取数口径科目', () => {
    const lines = buildI5ExpenseReclassDraft({
      projectName: '预付工程款',
      amount: 50000,
      primaryAccountCode: '1922',
    })
    expect(lines).toHaveLength(2)
    expect(lines[0].accountCode).toBe('6602')
    expect(lines[0].debitAmount).toBe(50000)
    expect(lines[1].accountCode).toBe('1922')
    expect(lines[1].creditAmount).toBe(50000)
  })

  it('一年内到期 RJE 借贷成对平衡，贷方取报表取数口径科目', () => {
    const lines = buildI5CurrentPortionReclassDraft({
      projectName: '预付土地出让金',
      amount: 80000,
      primaryAccountCode: '1922',
    })
    expect(lines).toHaveLength(2)
    expect(lines[0].entryType).toBe('RJE')
    expect(lines[0].accountCode).toBe('1461')
    expect(lines[1].accountCode).toBe('1922')
    expect(lines[0].debitAmount).toBe(80000)
    expect(lines[1].creditAmount).toBe(80000)
  })

  it('金额为 0 或项目没有映射科目时不生成', () => {
    expect(buildI5ExpenseReclassDraft({ projectName: 'X', amount: 0, primaryAccountCode: '1922' })).toEqual([])
    expect(buildI5CurrentPortionReclassDraft({ projectName: 'X', amount: 0, primaryAccountCode: '1922' })).toEqual([])
    expect(buildI5ExpenseReclassDraft({ projectName: 'X', amount: 100 })).toEqual([])
    expect(buildI5CurrentPortionReclassDraft({ projectName: 'X', amount: 100 })).toEqual([])
  })
})

describe('useI5Adjustment', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('加载并规范化旧版 debit/credit 字段', () => {
    const allResponses = makeMap({
      'I5-3-rows': [
        {
          rowId: 'r1',
          summary: '费用化-工程款',
          entryType: 'AJE',
          debit: 10000,
          credit: 0,
          accountCode: '6602',
        },
      ],
    })
    const state = useI5Adjustment({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: allResponses as any,
      isReadonly: ref(false),
      onSave: vi.fn(),
    })
    state.load()
    expect(state.rows.value).toHaveLength(1)
    expect(state.rows.value[0].debitAmount).toBe(10000)
    expect(state.rows.value[0].category).toBe('账项调整')
  })

  it('saveAndSync 触发保存与调整事件', () => {
    const dispatchSpy = vi.spyOn(window, 'dispatchEvent')
    const onSave = vi.fn()
    const allResponses = makeMap({
      'I5-3-rows': [
        {
          rowId: 'a',
          description: '测试',
          category: '账项调整',
          entryType: 'AJE',
          projectName: '预付工程款',
          debitAmount: 100,
          creditAmount: 0,
          accountCode: '6602',
        },
        {
          rowId: 'b',
          description: '测试',
          category: '账项调整',
          entryType: 'AJE',
          projectName: '预付工程款',
          debitAmount: 0,
          creditAmount: 100,
          accountCode: '1911',
        },
      ],
    })
    const state = useI5Adjustment({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: allResponses as any,
      isReadonly: ref(false),
      onSave,
    })
    state.load()
    state.saveAndSync()
    expect(onSave).toHaveBeenCalled()
    expect(dispatchSpy).toHaveBeenCalled()
    const evt = dispatchSpy.mock.calls.find((c) => (c[0] as CustomEvent).type === 'i5:adjustments-changed')
    expect(evt).toBeTruthy()
    dispatchSpy.mockRestore()
  })

  it('新增行、科目选项与净额都使用报表取数口径科目', () => {
    const state = useI5Adjustment({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: makeMap() as any,
      primaryAccountCodes: ref(['1922']),
      isReadonly: ref(false),
      onSave: vi.fn(),
    })
    state.addRow({ description: '调整', creditAmount: 30 })
    expect(state.rows.value[0].accountCode).toBe('1922')
    expect(state.accountOptions.value[0]).toEqual({ code: '1922', name: '其他非流动资产' })
    expect(state.accountOptions.value.some((option) => option.code === '1911')).toBe(false)
    expect(state.onaAjeNet.value).toBe(-30)
  })

  it('没有报表取数口径科目时不推送缺科目的分录', async () => {
    const { api } = await import('@/services/apiProxy')
    const state = useI5Adjustment({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: makeMap({
        'I5-3-rows': [
          { rowId: 'a', description: '缺科目', category: '账项调整', accountCode: '', debitAmount: 10, creditAmount: 0 },
          { rowId: 'b', description: '缺科目', category: '账项调整', accountCode: '1002', debitAmount: 0, creditAmount: 10 },
        ],
      }) as any,
      auditYear: ref(2025),
      isReadonly: ref(false),
      onSave: vi.fn(),
    })
    state.load()
    await expect(state.pushToAdjustmentModule()).resolves.toBe(0)
    expect(api.post).not.toHaveBeenCalled()
    expect(state.lastSyncMsg.value).toContain('缺少科目')
  })

  it('旧版本地行的默认码 1911 读回时换成报表口径码；模块同步来的行照原样', () => {
    const state = useI5Adjustment({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: makeMap({
        'I5-3-rows': [
          { rowId: 'local', description: '费用化', category: '账项调整', accountCode: '1911', debitAmount: 0, creditAmount: 20 },
          { rowId: 'mod', description: '模块分录', category: '账项调整', accountCode: '1911', debitAmount: 0, creditAmount: 5, sourceGroupId: 'g-1' },
          { rowId: 'exp', description: '费用化', category: '账项调整', accountCode: '6602', debitAmount: 20, creditAmount: 0 },
        ],
      }) as any,
      primaryAccountCodes: ref(['1922']),
      isReadonly: ref(false),
      onSave: vi.fn(),
    })
    state.load()
    expect(state.rows.value.map((r) => r.accountCode)).toEqual(['1922', '1911', '6602'])
  })

  it('取不到报表口径科目时旧版默认码 1911 读回为空，推送调整分录模块时拦下', async () => {
    const { api } = await import('@/services/apiProxy')
    const state = useI5Adjustment({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: makeMap({
        'I5-3-rows': [
          { rowId: 'a', description: '旧行', category: '账项调整', accountCode: '1911', debitAmount: 0, creditAmount: 10 },
          { rowId: 'b', description: '旧行', category: '账项调整', accountCode: '1002', debitAmount: 10, creditAmount: 0 },
        ],
      }) as any,
      auditYear: ref(2025),
      isReadonly: ref(false),
      onSave: vi.fn(),
    })
    state.load()
    expect(state.rows.value[0].accountCode).toBe('')
    await expect(state.pushToAdjustmentModule()).resolves.toBe(0)
    expect(api.post).not.toHaveBeenCalled()
  })

  it('其他非流动资产净额与 I5-1 同步 AJE/RJE 同一口径（口径码、模块行旧码、科目名；1461 借方不计）', () => {
    const state = useI5Adjustment({
      wpId: ref('wp1'),
      projectId: ref('p1'),
      allResponses: makeMap({
        'I5-3-rows': [
          { rowId: 'a', description: '费用化', category: '账项调整', accountCode: '1922', debitAmount: 0, creditAmount: 100 },
          { rowId: 'b', description: '费用化', category: '账项调整', accountCode: '6602', debitAmount: 100, creditAmount: 0 },
          { rowId: 'c', description: '模块分录', category: '账项调整', accountCode: '1911', debitAmount: 0, creditAmount: 7, sourceGroupId: 'g-1' },
          { rowId: 'd', description: '按名', category: '账项调整', accountCode: '1901', accountName: '其他非流动资产', debitAmount: 0, creditAmount: 3 },
          { rowId: 'e', description: '一年内到期', category: '报表调整', accountCode: '1461', accountName: '一年内到期的非流动资产', reportItem: '一年内到期的非流动资产', noteItem: '其他非流动资产', debitAmount: 40, creditAmount: 0 },
          { rowId: 'f', description: '一年内到期', category: '报表调整', accountCode: '1922', debitAmount: 0, creditAmount: 40 },
        ],
      }) as any,
      primaryAccountCodes: ref(['1922']),
      isReadonly: ref(false),
      onSave: vi.fn(),
    })
    state.load()
    expect(state.onaAjeNet.value).toBe(-110)
    expect(state.onaRjeNet.value).toBe(-40)
    const synced = applyAjeFromI53([], state.rows.value, ['1922'])
    expect(synced.totalAje).toBe(state.onaAjeNet.value)
    expect(synced.totalRje).toBe(state.onaRjeNet.value)
  })
})
