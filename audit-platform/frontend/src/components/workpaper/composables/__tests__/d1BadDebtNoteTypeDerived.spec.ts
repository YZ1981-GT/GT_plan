/**
 * D1-4「按票据种类小计」= 明细行按票据种类求和（spec formula-hub-data-chain-closure，2026-12-07）。
 *
 * 模板 R23/R24 是录入格：明细行按计提方法拆（单项 / 组合），没有票据种类列，审计员只能再录一遍。
 * 平台给明细行记「票据种类」，小计改为派生、只读。本文件用真 `useD1BadDebt` 钉住：
 * - 明细行选票据种类 ⇒ 小计跟着变；保存时明细行带 `noteType`、小计条目写派生值；
 * - 没选种类时按行名 / D1-2 唯一有余额的种类推断；推断不出 ⇒ 不计入、勾稽点名该行。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

import {
  D1_BD_NOTETYPE_KEY,
  D1_BD_PORTFOLIO_KEY,
  D1_CAT_ROWS_KEY,
} from '../d1AdjudicationModel'
import { useD1BadDebt } from '../useD1BadDebt'

type Entry = { item_id: string; conclusion: null; remark: string }

function mount(seed: Record<string, unknown>) {
  const map = new Map<string, Entry>()
  for (const [k, v] of Object.entries(seed)) {
    map.set(k, { item_id: k, conclusion: null, remark: JSON.stringify(v) })
  }
  const allResponses = ref(map)
  const saveImmediate = vi.fn().mockResolvedValue(undefined)
  const api = useD1BadDebt({
    allResponses,
    wpId: ref('wp'),
    projectId: ref('proj'),
    saveImmediate,
    isReadonly: ref(false),
    eclTestTotal: ref(0),
  } as any)
  return { api, saveImmediate }
}

const TWO_CATEGORIES = [
  { rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 100 },
  { rowId: 'fixed-commercial', category: '商业承兑汇票', priorUnadjusted: 50 },
]

const PORTFOLIO = [
  { rowId: 'p1', category: 'portfolio', label: '账龄组合', isSubRow: true, priorUnadjusted: 6, currentProvision: 4 },
]

function subtotal(api: ReturnType<typeof mount>['api'], rowId: string) {
  return api.noteTypeRows.value.find((r) => r.rowId === rowId)
}

describe('D1-4 按票据种类小计由明细行派生', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it('两类都有余额且行名不含种类 ⇒ 未归类：不计入小计，勾稽点名该行', () => {
    const { api } = mount({ [D1_CAT_ROWS_KEY]: TWO_CATEGORIES, [D1_BD_PORTFOLIO_KEY]: PORTFOLIO })
    expect(subtotal(api, 'fixed-bank')?.currentUnadjusted).toBe(0)
    expect(subtotal(api, 'fixed-commercial')?.currentUnadjusted).toBe(0)
    expect(api.noteTypeCheck.value.ok).toBe(false)
    expect(api.noteTypeCheck.value.unclassifiedLabels).toEqual(['账龄组合'])
  })

  it('明细行选票据种类 ⇒ 小计 = 该种类明细行求和，勾稽通过，保存带 noteType 与派生小计', () => {
    const { api, saveImmediate } = mount({ [D1_CAT_ROWS_KEY]: TWO_CATEGORIES, [D1_BD_PORTFOLIO_KEY]: PORTFOLIO })
    api.updateCell('p1', 'noteType', '商业承兑汇票')
    expect(subtotal(api, 'fixed-commercial')?.priorUnadjusted).toBe(6)
    expect(subtotal(api, 'fixed-commercial')?.currentUnadjusted).toBe(10)
    expect(api.noteTypeCheck.value.ok).toBe(true)
    expect(api.rowNoteType(api.portfolioRows.value.find((r) => r.rowId === 'p1')!).source).toBe('explicit')

    vi.advanceTimersByTime(2100)
    const items = saveImmediate.mock.calls.at(-1)![0] as Entry[]
    const byKey = new Map(items.map((i) => [i.item_id, JSON.parse(i.remark)]))
    expect(byKey.get(D1_BD_PORTFOLIO_KEY).find((r: any) => r.rowId === 'p1').noteType).toBe('商业承兑汇票')
    const stored = byKey.get(D1_BD_NOTETYPE_KEY)
    expect(stored.find((r: any) => r.rowId === 'fixed-commercial').currentUnadjusted).toBe(10)
  })

  it('D1-2 只有一类有余额 ⇒ 未选种类的行归入该类（行名不含种类也行）', () => {
    const { api } = mount({
      [D1_CAT_ROWS_KEY]: [{ rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 100 }],
      [D1_BD_PORTFOLIO_KEY]: PORTFOLIO,
    })
    expect(subtotal(api, 'fixed-bank')?.currentUnadjusted).toBe(10)
    expect(api.noteTypeCheck.value.ok).toBe(true)
  })

  it('票据种类候选 = D1-2 的种类（固定两类恒在）', () => {
    const { api } = mount({ [D1_CAT_ROWS_KEY]: [...TWO_CATEGORIES,
      { rowId: 'dynamic-tb-1', category: '财务公司承兑汇票', priorUnadjusted: 1 }] })
    expect(api.noteTypeOptions.value).toEqual(['银行承兑汇票', '商业承兑汇票', '财务公司承兑汇票'])
  })
})
