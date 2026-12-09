/**
 * P18 下游 computed 零回归 —— D1-4 三区被 OO 回写后，下游消费方仍读得到值。
 *
 * spec: d1-sync-row-table-engine-and-d1-coverage · Task 26 子目标 ①（需求 5.8）
 *
 * ═══ 为什么这条是必须的（回写侧与读侧的字段名契约）═══
 *
 * D1-4 回写产出的行对象，字段名由**后端** `phase5_d1_04_bad_debt` 的 `json_key` 决定；
 * 下游三个消费方各自按**固定字段名**从 `allResponses` 读。两侧字段名对不上 ⇒
 * `Number(undefined) || 0 === 0` ⇒ **静默归零**，且没有任何报错。
 *
 * 🔴 三区的字段名**不是同一套**，这是最容易踩的地方：
 *   individual / portfolio 区：A 列 json_key = `label`  → 下游 `parseD1_4Rows` 读 `r.label`
 *   notetype 区（第三区）    ：A 列 json_key = `noteType`→ 下游 `readD1BadDebtByNoteType` 读 `raw.noteType`
 * 用错了区的读法（比如拿 `label` 去读 notetype 区）就会得空 —— 本文件把这层配对钉死。
 *
 * ═══ 判据形态 ═══
 * 用「回写侧真实产出的行对象形态」喂给「下游真实的读函数」，断言值传得过去；
 * 再做**变异反证**：把回写侧的字段名改一个字母 ⇒ 下游必须归零（证明这条契约真的在起作用，
 * 不是恰好都读到了）。回写侧形态直接复用后端字段名常量，避免手抄漂移。
 */
import { describe, expect, it } from 'vitest'
import { effectScope, ref } from 'vue'

import {
  D1_BD_INDIVIDUAL_KEY,
  D1_BD_PORTFOLIO_KEY,
  D1_BD_NOTETYPE_KEY,
  readD1BadDebtByNoteType,
} from '../d1AdjudicationModel'
import { useD1EclCalc } from '../useD1EclCalc'
import { useD1BadDebt } from '../useD1BadDebt'
import { flushPendingWrites } from '../../sync/pendingWrites'
import type { ChecklistResponse } from '../useD1FormData'

type Row = Record<string, unknown>

function mapWith(entries: Record<string, Row[]>): Map<string, ChecklistResponse> {
  const m = new Map<string, ChecklistResponse>()
  for (const [key, rows] of Object.entries(entries)) {
    m.set(key, { item_id: key, conclusion: null, remark: JSON.stringify(rows) })
  }
  return m
}

/**
 * individual/portfolio 区行对象的真实落库形态（A 列键 = `label`）。
 *
 * 🔴 只有录入列：`useD1BadDebt.serializeRows` 不存派生列 `currentAudited`（期末审定读时现算）。
 *    原夹具直接造了 `currentAudited` ⇒ 这里的「取数」用例一直是绿的，而真实数据下 D1-15
 *    「从D1-4取数」恒填 0（spec d1-formula-management-and-save-integrity-closure，2026-12-09）。
 */
function labelRow(label: string, inputs: Partial<Record<string, number>>): Row {
  return { rowId: `GTROW-${label}`, label, isSubRow: true, ...inputs }
}

/** 回写侧 notetype 区行对象的真实形态（A 列键 = `noteType`，固定行）。 */
function noteTypeRow(noteType: string, priorUnadjusted: number): Row {
  return { rowId: `fixed-${noteType}`, noteType, isFixed: true, priorUnadjusted }
}

// ═══════════════════════════════════════════════════════════════════════════
// 1. individual / portfolio 区 → useD1EclCalc.pullFromD1_4
// ═══════════════════════════════════════════════════════════════════════════

describe('P18：D1-15 从 D1-4 individual/portfolio 区取数', () => {
  function ecl(map: Map<string, ChecklistResponse>) {
    return useD1EclCalc({
      allResponses: ref(map) as any,
      wpId: ref('wp-1'),
      projectId: ref('proj-1'),
      isReadonly: ref(false),
      saveImmediate: async () => {},
      debouncedSave: async () => {},
    } as any)
  }

  it('portfolio 区有数据 ⇒ d1_4DataAvailable = true', () => {
    const map = mapWith({ [D1_BD_PORTFOLIO_KEY]: [labelRow('甲公司', { priorUnadjusted: 500 })] })
    expect(ecl(map).d1_4DataAvailable.value).toBe(true)
  })

  it('三区全空 ⇒ d1_4DataAvailable = false（正面对照）', () => {
    expect(ecl(mapWith({})).d1_4DataAvailable.value).toBe(false)
  })

  it('🔴 notetype 区（用 noteType 键）单独存在**不会**被误判成 D1-4 可用', () => {
    // d1_4DataAvailable 只认 individual/portfolio 两键 —— notetype 区不是 D1-15 的取数源
    const map = mapWith({ [D1_BD_NOTETYPE_KEY]: [noteTypeRow('银行承兑汇票', 1000)] })
    expect(ecl(map).d1_4DataAvailable.value).toBe(false)
  })

  it('pullFromD1_4 把 portfolio 区的期末审定（按录入列现算）按 label↔debtor 匹配进 D1-15', () => {
    // 期末审定 = 期初未审 600 + 计提 200 + 其他 30 − 收回 10 − 转回 20 − 核销 50 + 账项 17 + 重分类 10 = 777
    const map = mapWith({ [D1_BD_PORTFOLIO_KEY]: [labelRow('甲公司', {
      priorUnadjusted: 600, currentProvision: 200, currentOther: 30, currentRecovery: 10,
      currentReversal: 20, currentWriteOff: 50, currentAje: 17, currentRje: 10,
    })] })
    const api = ecl(map)
    // 造一个 debtor 同名的 portfolio 行
    api.portfolioRows.value = [
      { ...(api.portfolioRows.value[0] ?? {}), debtor: '甲公司', balance: 1000, lossRate: 0.1,
        actualProvision: 0, shouldProvision: 0, difference: 0, autoPulled: false } as any,
    ]
    api.pullFromD1_4()
    const pulled = api.portfolioRows.value.find((r: any) => r.debtor === '甲公司') as any
    expect(pulled.actualProvision).toBe(777)
    expect(pulled.autoPulled).toBe(true)
  })

  it('🔴 只有派生列 currentAudited、没有录入列 ⇒ 不采信（期末审定一律按录入列现算，与 D1-4 页同口径）', () => {
    const badRow = { rowId: 'x', label: '甲公司', currentAudited: 777 }
    const map = mapWith({ [D1_BD_PORTFOLIO_KEY]: [badRow] })
    const api = ecl(map)
    api.portfolioRows.value = [
      { debtor: '甲公司', balance: 1000, lossRate: 0.1,
        actualProvision: 0, shouldProvision: 0, difference: 0, autoPulled: false } as any,
    ]
    api.pullFromD1_4()
    const pulled = api.portfolioRows.value.find((r: any) => r.debtor === '甲公司') as any
    // 没有录入列 ⇒ 现算为 0，不读落库里可能过期的派生值
    expect(pulled.actualProvision).toBe(0)
  })
})

describe('P18：D1-15 取数用 D1-4 页真实保存出来的数据', () => {
  it('useD1BadDebt 保存的行 ⇒ D1-15 拿到与 D1-4 页一致的期末审定', async () => {
    const saved: Array<{ item_id: string; remark: string | null }> = []
    const scope = effectScope()
    const bd = scope.run(() => useD1BadDebt({
      allResponses: ref(new Map()) as any,
      wpId: ref('wp-1'),
      projectId: ref('proj-1'),
      eclTestTotal: ref(null),
      saveImmediate: async (items: any[]) => { saved.push(...items) },
      isReadonly: ref(false),
    } as any))!
    try {
      bd.addSubRow('portfolio')
      const sub = bd.portfolioRows.value.find((r: any) => r.isSubRow)! as any
      bd.updateCell(sub.rowId, 'label', '甲公司')
      bd.updateCell(sub.rowId, 'priorUnadjusted', 600)
      bd.updateCell(sub.rowId, 'currentProvision', 200)
      bd.updateCell(sub.rowId, 'currentAje', -50)
      const expected = (bd.portfolioRows.value.find((r: any) => r.rowId === sub.rowId) as any).currentAudited
      expect(expected).toBe(750)
      await flushPendingWrites()
      const stored = saved.filter((i) => i.item_id === D1_BD_PORTFOLIO_KEY).pop()
      expect(stored, '没保存出 D1-4 组合区').toBeTruthy()
      const storedRow = JSON.parse(stored!.remark!).find((r: any) => r.label === '甲公司')
      expect(storedRow).not.toHaveProperty('currentAudited')

      const map = new Map<string, ChecklistResponse>([[D1_BD_PORTFOLIO_KEY, { item_id: D1_BD_PORTFOLIO_KEY, conclusion: null, remark: stored!.remark }]])
      const api = useD1EclCalc({
        allResponses: ref(map) as any, wpId: ref('wp-1'), projectId: ref('proj-1'), isReadonly: ref(false),
        saveImmediate: async () => {}, debouncedSave: async () => {},
      } as any)
      api.portfolioRows.value = [{ debtor: '甲公司', balance: 1000, lossRate: 0.1, actualProvision: 0,
        shouldProvision: 0, difference: 0, autoPulled: false } as any]
      api.pullFromD1_4()
      expect((api.portfolioRows.value[0] as any).actualProvision).toBe(expected)
      // ④ 合计 ↔ D1-4 期末审定合计：取数后一致；之后 D1-4 再改（④ 不跟着变）⇒ 显出差异
      expect(api.d1_4ProvisionCheck.value).toEqual({ d1_4: 750, d1_15: 750, diff: 0 })
      const changed = JSON.parse(stored!.remark!).map((r: any) => (r.label === '甲公司' ? { ...r, currentProvision: 300 } : r))
      map.set(D1_BD_PORTFOLIO_KEY, { item_id: D1_BD_PORTFOLIO_KEY, conclusion: null, remark: JSON.stringify(changed) })
      const recheck = useD1EclCalc({
        allResponses: ref(new Map(map)) as any, wpId: ref('wp-1'), projectId: ref('proj-1'), isReadonly: ref(false),
        saveImmediate: async () => {}, debouncedSave: async () => {},
      } as any)
      recheck.portfolioRows.value = api.portfolioRows.value
      expect(recheck.d1_4ProvisionCheck.value).toEqual({ d1_4: 850, d1_15: 750, diff: -100 })
      expect(useD1EclCalc({
        allResponses: ref(new Map()) as any, wpId: ref('wp-1'), projectId: ref('proj-1'), isReadonly: ref(false),
        saveImmediate: async () => {}, debouncedSave: async () => {},
      } as any).d1_4ProvisionCheck.value).toBeNull()
    } finally {
      scope.stop()
    }
  })
})

// ═══════════════════════════════════════════════════════════════════════════
// 2. D1-1 坏账区块 → readD1BadDebtByNoteType（= D1-4 明细行按票据种类求和）
//    spec formula-hub-data-chain-closure（2026-12-07）：notetype 区不再是录入源，
//    D1-1 坏账区块从 individual / portfolio 明细行的 `noteType`（或行名）按种类求和。
// ═══════════════════════════════════════════════════════════════════════════

describe('P18：D1-1 坏账区块从 D1-4 明细行按票据种类取数', () => {
  it('明细行带 noteType ⇒ readD1BadDebtByNoteType 读得到该种类', () => {
    const map = mapWith({
      [D1_BD_PORTFOLIO_KEY]: [
        { rowId: 'p1', label: '组合一', noteType: '银行承兑汇票', priorUnadjusted: 1000, currentProvision: 1000 },
      ],
    })
    const out = readD1BadDebtByNoteType(map)
    expect(out.bank.priorUnadjusted).toBe(1000)
    expect(out.bank.currentUnadjusted).toBe(2000)
  })

  it('🔴 notetype 区单独存在（旧录入值）不再被当成取数源', () => {
    const map = mapWith({ [D1_BD_NOTETYPE_KEY]: [noteTypeRow('银行承兑汇票', 1000)] })
    expect(readD1BadDebtByNoteType(map)).toEqual({})
  })

  it('🔴 变异反证：回写侧把 noteType 改名 ⇒ 行归不到种类、不计入（不静默算进某一类）', () => {
    const map = mapWith({
      'D1-cat-rows': [
        { rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 5 },
        { rowId: 'fixed-commercial', category: '商业承兑汇票', priorUnadjusted: 5 },
      ],
      [D1_BD_PORTFOLIO_KEY]: [
        { rowId: 'p1', label: '组合一', noteTypeTYPO: '银行承兑汇票', priorUnadjusted: 1000 },
      ],
    })
    const out = readD1BadDebtByNoteType(map)
    expect(out.bank.priorUnadjusted).toBe(0)
    expect(out.commercial.priorUnadjusted).toBe(0)
  })
})
