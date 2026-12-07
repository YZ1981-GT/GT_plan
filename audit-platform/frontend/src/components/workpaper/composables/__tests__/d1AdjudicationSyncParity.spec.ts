/**
 * D1 审定表 ← 明细表关联 · 前后端同式双侧夹具（前端侧）
 *
 * spec: formula-hub-data-chain-closure R5（D 循环 D1）
 *
 * 后端 `app/services/formula_hub/linkage_d1.py` 逐函数移植了 `d1AdjudicationModel.ts` 的
 * `readD1Categories` / `readD1CategoryAmounts` / `readD1BadDebtByNoteType` / `syncD1DerivedIntoRows`，
 * 供中枢刷新与 D1 保存事件在不打开页面时把审定表跟明细表对齐。本 spec 用真函数算出期望值并与
 * `backend/tests/fixtures/d1_adjudication_sync_parity.json` 逐值比对；后端
 * `tests/formula_hub/test_linkage_d1.py` 用同一夹具断言 Python 输出相等。**任一侧改口径，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动上述函数后）：
 *   $env:UPDATE_D1_SYNC_PARITY='1'; node node_modules/vitest/vitest.mjs run src/components/workpaper/composables/__tests__/d1AdjudicationSyncParity.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import {
  D1_ADJ_ROWS_KEY,
  readD1AdjudicationTotals,
  readD1BadDebtByNoteType,
  readD1Categories,
  readD1CategoryAmounts,
  syncD1DerivedIntoRows,
  type D1AnchorResponse,
} from '../d1AdjudicationModel'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/linkage_d1.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const FIXTURE = resolve(repoRoot(), 'backend/tests/fixtures/d1_adjudication_sync_parity.json')
const UPDATE = process.env.UPDATE_D1_SYNC_PARITY === '1'

type Cell = { remark: string | null; conclusion: string | null }
type Responses = Record<string, Cell>

const r = (value: unknown): Cell => ({ remark: typeof value === 'string' ? value : JSON.stringify(value), conclusion: null })

const CAT_ROWS = [
  { rowId: 'fixed-bank', category: '银行承兑汇票', isFixed: true, priorUnadjusted: 100, priorAje: 0, priorRje: 0, currentIncrease: 50, currentDecrease: 30, currentAje: 0, currentRje: 0 },
  { rowId: 'fixed-commercial', category: '商业承兑汇票', isFixed: true, priorUnadjusted: 0, priorAje: 1.1, priorRje: 0, currentIncrease: 200.5, currentDecrease: 0.25, currentAje: 10, currentRje: -2.2 },
  { rowId: 'dynamic-tb-1', category: '信用证', isFixed: false, priorUnadjusted: 55021577.23, currentIncrease: 0.1, currentDecrease: 0.2 },
]
const NOTE_TYPE_ROWS = [
  { rowId: 'fixed-bank', noteType: '银行承兑汇票', priorUnadjusted: 1, currentUnadjusted: 2.5, currentAje: 0.3 },
]

function toMap(responses: Responses): Map<string, D1AnchorResponse> {
  return new Map(Object.entries(responses).map(([k, v]) => [k, { item_id: k, ...v } as D1AnchorResponse]))
}

function sync(responses: Responses): string | null {
  const map = toMap(responses)
  return syncD1DerivedIntoRows(map, readD1Categories(map), {
    gross: readD1CategoryAmounts(map),
    bd: readD1BadDebtByNoteType(map),
  })
}

function buildCases(): Array<{ name: string; responses: Responses }> {
  const fresh: Responses = { 'D1-cat-rows': r(CAT_ROWS), 'D1-bd-notetype-rows': r(NOTE_TYPE_ROWS) }
  const synced = sync(fresh)
  return [
    { name: 'fresh_creates_dynamic_rows', responses: fresh },
    { name: 'idempotent_after_sync', responses: { ...fresh, [D1_ADJ_ROWS_KEY]: { remark: synced, conclusion: null } } },
    {
      name: 'legacy_per_cell_values_kept',
      responses: {
        ...fresh,
        'D1-adj-gross-bank-current-unadj': { remark: '999', conclusion: null },
        'D1-adj-gross-bank-current-aje': { remark: '7', conclusion: null },
        'D1-adj-gross-commercial-prior-unadj': { remark: '', conclusion: '5' },
      },
    },
    {
      name: 'four_states_and_foreign_rows',
      responses: {
        'D1-cat-rows': r([{ rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 100, currentIncrease: 80, currentDecrease: 30, currentAje: 3 }]),
        [D1_ADJ_ROWS_KEY]: r([
          {
            rowId: 'gross-bank', label: '银行承兑汇票', source: 'tb',
            'prior-unadj': 80, 'prior-aje': 0, 'prior-rje': 0, 'current-unadj': 120, 'current-aje': 5, 'current-rje': 0,
            derivedSnapshot: { 'prior-unadj': 100, 'prior-aje': 0, 'prior-rje': 0, 'current-unadj': 120, 'current-aje': 0, 'current-rje': 0 },
          },
          { rowId: 'gross-zzz', label: '手工  行', source: 'manual', 'current-unadj': 42 },
          { rowId: 'bd-bank', label: '', source: 'legacy', 'prior-unadj': 0 },
        ]),
      },
    },
    {
      name: 'dirty_values',
      responses: {
        'D1-cat-rows': r([
          { rowId: 'fixed-bank', category: 'x', priorUnadjusted: '1,000.50', currentIncrease: ' 2 ', currentDecrease: true },
          { rowId: 'fixed-bank', category: 'dup', priorUnadjusted: 0.1, currentIncrease: 0.2 },
          { rowId: '', category: '商业承兑', priorUnadjusted: '0x10' },
          { rowId: 'dynamic-中文', category: '中文', priorUnadjusted: 9 },
          { rowId: 'dynamic-a b', category: '空格', priorUnadjusted: [5], currentIncrease: null },
          null,
          7,
        ]),
        'D1-bd-notetype-rows': r([{ rowId: '', noteType: null, category: '商业', currentUnadjusted: '3' }]),
        [D1_ADJ_ROWS_KEY]: { remark: '{not json', conclusion: null },
      },
    },
    {
      // 存储值与快照只差浮点尾差（≤ 0.005）⇒ 不算人工覆盖，跟随明细
      name: 'float_noise_within_tolerance',
      responses: {
        'D1-cat-rows': r([{ rowId: 'fixed-bank', category: '银行承兑汇票', priorUnadjusted: 100, currentIncrease: 80, currentDecrease: 30 }]),
        [D1_ADJ_ROWS_KEY]: r([{
          rowId: 'gross-bank', label: '银行承兑汇票', source: 'tb', 'current-unadj': 120.001,
          derivedSnapshot: { 'current-unadj': 120 },
        }]),
      },
    },
    {
      // 坏账区无上游（D1-4 按票据种类小计为空）：审定表坏账取行对象 / per-cell 手工值
      name: 'manual_provision_without_upstream',
      responses: {
        'D1-cat-rows': r(CAT_ROWS),
        'D1-adj-bd-bank-current-unadj': { remark: '12.5', conclusion: null },
        [D1_ADJ_ROWS_KEY]: r([{ rowId: 'bd-commercial', label: '商业承兑汇票', source: 'manual', 'current-unadj': 7, 'prior-unadj': 3 }]),
      },
    },
    { name: 'no_detail', responses: { [D1_ADJ_ROWS_KEY]: r([{ rowId: 'gross-bank', label: 'x', source: 'tb' }]) } },
  ]
}

function compute(responses: Responses) {
  const map = toMap(responses)
  const out = sync(responses)
  // 审定表三区块（同步前与同步后各算一次：同步后 = 打开页面后审定表 / 披露表主表 / 附注主表看到的数）
  const totalsOf = (mm: Map<string, D1AnchorResponse>) => {
    const t = readD1AdjudicationTotals(mm)
    return {
      gross: t.gross, provision: t.provision, grossTotal: t.grossTotal,
      provisionTotal: t.provisionTotal, hasData: t.hasData,
    }
  }
  const after = out === null ? map : new Map(map).set(D1_ADJ_ROWS_KEY, { item_id: D1_ADJ_ROWS_KEY, remark: out, conclusion: null } as D1AnchorResponse)
  return {
    categories: readD1Categories(map),
    gross: readD1CategoryAmounts(map),
    bd: readD1BadDebtByNoteType(map),
    synced: out === null ? null : JSON.parse(out),
    totals: totalsOf(map),
    totalsAfterSync: totalsOf(after),
  }
}

function buildFixture() {
  return {
    _comment: 'vitest d1AdjudicationSyncParity.spec.ts 生成；pytest tests/formula_hub/test_linkage_d1.py 断言 Python 输出逐值相等',
    cases: buildCases().map(c => ({ ...c, expected: compute(c.responses) })),
  }
}

describe('D1 审定表关联双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('夹具覆盖动态种类、幂等、人工覆盖不被冲掉', () => {
    const cases = Object.fromEntries(buildFixture().cases.map(c => [c.name, c.expected]))
    const fresh = cases.fresh_creates_dynamic_rows.synced as Array<Record<string, unknown>>
    expect(fresh.map(x => x.rowId)).toEqual(['gross-bank', 'gross-commercial', 'gross-c-tb-1', 'bd-bank'])
    expect(cases.idempotent_after_sync.synced).toBeNull()
    const legacy = cases.legacy_per_cell_values_kept.synced as Array<Record<string, unknown>>
    expect(legacy.find(x => x.rowId === 'gross-bank')?.['current-unadj']).toBe(999)
    const four = cases.four_states_and_foreign_rows.synced as Array<Record<string, unknown>>
    const bank = four.find(x => x.rowId === 'gross-bank')!
    expect([bank['prior-unadj'], bank['current-unadj'], bank['current-aje']]).toEqual([80, 150, 5])
    expect(cases.no_detail.synced).toBeNull()
    const noise = cases.float_noise_within_tolerance.synced as Array<Record<string, unknown>>
    expect(noise[0]['current-unadj']).toBe(150)
  })
})
