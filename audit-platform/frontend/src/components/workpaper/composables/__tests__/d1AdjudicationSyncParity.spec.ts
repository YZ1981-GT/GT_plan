/**
 * D1 审定表 ← 明细表关联 · 前后端同式双侧夹具（前端侧）
 *
 * spec: formula-hub-data-chain-closure R5（D 循环 D1）
 *
 * 后端 `app/services/formula_hub/linkage_d1.py` 逐函数移植了 `d1AdjudicationModel.ts` 的
 * `readD1Categories` / `readD1CategoryAmounts` / `deriveD1NoteTypeRows`（D1-4 明细行按票据种类求和）/
 * `readD1BadDebtByNoteType` / `syncD1DerivedIntoRows`，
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
  deriveD1NoteTypeRows,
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
/** D1-4 明细行：行名写明（银行承兑）/ 显式选择（信用证）/ 找不到种类（按单项那行）/ 全零行（不计） */
const BD_PORTFOLIO = [
  { rowId: 'fixed-portfolio', label: '按组合计提', isSubRow: false, priorUnadjusted: 0 },
  { rowId: 'sub-1', label: '银行承兑汇票组合', isSubRow: true, priorUnadjusted: 1, currentProvision: 1.5, currentAje: 0.3 },
  { rowId: 'sub-2', label: '应收A公司', noteType: '信用证', isSubRow: true, priorUnadjusted: 2, priorAje: 0.4, currentProvision: 1, currentRecovery: 0.5, currentRje: -0.1 },
]
const BD_INDIVIDUAL = [
  { rowId: 'fixed-individual', label: '按单项计提', isSubRow: false, priorUnadjusted: 5, currentWriteOff: 1, currentOther: 0.25 },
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
  const fresh: Responses = {
    'D1-cat-rows': r(CAT_ROWS), 'D1-bd-portfolio-rows': r(BD_PORTFOLIO), 'D1-bd-individual-rows': r(BD_INDIVIDUAL),
  }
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
        'D1-bd-portfolio-rows': r([
          { rowId: '', label: '商业 承兑汇票', priorUnadjusted: '3', currentProvision: ' 1 ' },
          { rowId: 'x', label: '中文', noteType: '  中文  ', currentProvision: '1,000.5' },
          null,
          7,
        ]),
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
    {
      // D-3：有明细的种类未审数跟随明细、旧人工值进 replacedManual；调整列人工值保留；
      //      坏账银行承兑在 D1-4 没有明细行（只有商业承兑行）⇒ 仍可人工
      name: 'manual_unadj_follows_detail',
      responses: {
        'D1-cat-rows': r([CAT_ROWS[0], CAT_ROWS[1]]),
        'D1-bd-portfolio-rows': r([{ rowId: 'sub-c', label: '商业承兑汇票组合', priorUnadjusted: 2, currentProvision: 3 }]),
        [D1_ADJ_ROWS_KEY]: r([
          { rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual', 'prior-unadj': 100, 'current-unadj': 999, 'current-aje': 7 },
          { rowId: 'gross-commercial', label: '商业承兑汇票', source: 'tb', 'current-unadj': 300, derivedSnapshot: { 'current-unadj': 200.25 } },
          { rowId: 'bd-bank', label: '银行承兑汇票', source: 'manual', 'prior-unadj': 40, 'current-unadj': 45 },
          { rowId: 'bd-commercial', label: '商业承兑汇票', source: 'legacy', 'current-unadj': 9 },
        ]),
      },
    },
    {
      // D-3 收尾：D1-2 银行承兑只有金额全 0 的骨架行（页面保存整表时落库）⇒ 不算有明细，审定表人工未审数保留、
      //           不记 replacedManual；商业承兑有非零行 ⇒ 照常跟随
      name: 'zero_skeleton_row_keeps_manual',
      responses: {
        'D1-cat-rows': r([
          { rowId: 'fixed-bank', category: '银行承兑汇票', isFixed: true, priorUnadjusted: 0, priorAje: 0, priorRje: 0, currentIncrease: 0, currentDecrease: 0, currentAje: 0, currentRje: 0 },
          { rowId: 'fixed-finance', category: '财务公司承兑汇票', isFixed: true, priorUnadjusted: 0, currentIncrease: 0, currentDecrease: 0 },
          CAT_ROWS[1],
          { rowId: 'dynamic-new', category: '', isFixed: false, priorUnadjusted: 0 },
        ]),
        [D1_ADJ_ROWS_KEY]: r([
          { rowId: 'gross-bank', label: '银行承兑汇票', source: 'manual', 'prior-unadj': 12345, 'current-unadj': 12345 },
          { rowId: 'gross-commercial', label: '商业承兑汇票', source: 'manual', 'current-unadj': 1 },
        ]),
      },
    },
    {
      // 已经记过旧值、存储值已等于明细 ⇒ 不再改写 replacedManual（再关联不重复提示）
      name: 'replaced_manual_kept_after_follow',
      responses: {
        'D1-cat-rows': r([CAT_ROWS[0]]),
        [D1_ADJ_ROWS_KEY]: r([
          { rowId: 'gross-bank', label: '银行承兑汇票', source: 'tb',
            'prior-unadj': 100, 'prior-aje': 0, 'prior-rje': 0, 'current-unadj': 120, 'current-aje': 0, 'current-rje': 0,
            derivedSnapshot: { 'prior-unadj': 100, 'prior-aje': 0, 'prior-rje': 0, 'current-unadj': 120, 'current-aje': 0, 'current-rje': 0 },
            replacedManual: { 'current-unadj': 999, bad: 'x' } },
        ]),
      },
    },
    {
      // D1-2 只有银行承兑有余额 ⇒ 没写种类的「按组合计提」行归银行承兑
      name: 'single_category_infers_type',
      responses: {
        'D1-cat-rows': r([CAT_ROWS[0], { rowId: 'fixed-commercial', category: '商业承兑汇票', priorUnadjusted: 0 }]),
        'D1-bd-portfolio-rows': r([{ rowId: 'fixed-portfolio', label: '按组合计提', priorUnadjusted: 4, currentProvision: 2 }]),
      },
    },
    {
      // 显式选了 D1-2 没有的种类 ⇒ 不另起一行（D1-1 没有落点），算找不到种类
      name: 'explicit_unknown_type_unclassified',
      responses: {
        'D1-cat-rows': r(CAT_ROWS),
        'D1-bd-portfolio-rows': r([{ rowId: 'sub-9', label: '银行承兑汇票组合', noteType: '供应链票据', priorUnadjusted: 6 }]),
      },
    },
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
    noteType: deriveD1NoteTypeRows(map),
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
    expect(fresh.map(x => x.rowId)).toEqual([
      'gross-bank', 'gross-commercial', 'gross-c-tb-1', 'bd-bank', 'bd-commercial', 'bd-c-tb-1',
    ])
    // 按票据种类小计 = 明细行按种类求和：银行承兑 ← 行名，信用证 ← 显式选择，按单项那行找不到种类
    const nt = cases.fresh_creates_dynamic_rows.noteType
    expect(nt.rows.map((x: { rowId: string }) => x.rowId)).toEqual(['fixed-bank', 'fixed-commercial', 'dynamic-tb-1'])
    expect(nt.rows[0].currentUnadjusted).toBe(2.5)
    expect(nt.unclassified).toMatchObject({ count: 1, labels: ['按单项计提'] })
    expect(cases.single_category_infers_type.bd.bank.currentUnadjusted).toBe(6)
    expect(cases.explicit_unknown_type_unclassified.noteType.unclassified.count).toBe(1)
    expect(cases.idempotent_after_sync.synced).toBeNull()
    // D-3：有明细的种类，旧 per-cell 人工未审数改为跟随明细（旧值留在 replacedManual）；人工 AJE 仍保留
    const legacy = cases.legacy_per_cell_values_kept.synced as Array<Record<string, unknown>>
    const legacyBank = legacy.find(x => x.rowId === 'gross-bank')!
    expect([legacyBank['current-unadj'], legacyBank['current-aje']]).toEqual([120, 7])
    expect(legacyBank.replacedManual).toEqual({ 'current-unadj': 999 })
    const four = cases.four_states_and_foreign_rows.synced as Array<Record<string, unknown>>
    const bank = four.find(x => x.rowId === 'gross-bank')!
    expect([bank['prior-unadj'], bank['current-unadj'], bank['current-aje']]).toEqual([100, 150, 5])
    expect(bank.replacedManual).toEqual({ 'prior-unadj': 80 })
    // 没有明细的种类（gross-zzz 手工行、坏账区无 D1-4）不跟随
    expect(four.find(x => x.rowId === 'gross-zzz')?.['current-unadj']).toBe(42)
    const follow = Object.fromEntries((cases.manual_unadj_follows_detail.synced as Array<Record<string, unknown>>).map(x => [x.rowId, x]))
    expect([follow['gross-bank']['prior-unadj'], follow['gross-bank']['current-unadj'], follow['gross-bank']['current-aje']]).toEqual([100, 120, 7])
    expect(follow['gross-bank'].replacedManual).toEqual({ 'current-unadj': 999 })
    expect(follow['gross-commercial'].replacedManual).toEqual({ 'current-unadj': 300 })
    expect([follow['bd-bank']['prior-unadj'], follow['bd-bank']['current-unadj']]).toEqual([40, 45])
    expect(follow['bd-bank'].replacedManual).toBeUndefined()
    expect([follow['bd-commercial']['current-unadj'], follow['bd-commercial'].replacedManual]).toEqual([5, { 'current-unadj': 9 }])
    expect(cases.manual_unadj_follows_detail.totalsAfterSync.provision.bank.currentUnadjusted).toBe(45)
    expect(cases.manual_unadj_follows_detail.totals.gross.bank.currentUnadjusted).toBe(120)
    // D-3 收尾：D1-2 只有全 0 行的种类不跟随（人工值不清零、不记旧值）；有非零行的种类照常跟随
    const skel = Object.fromEntries((cases.zero_skeleton_row_keeps_manual.synced as Array<Record<string, unknown>>).map(x => [x.rowId, x]))
    expect([skel['gross-bank']['prior-unadj'], skel['gross-bank']['current-unadj']]).toEqual([12345, 12345])
    expect(skel['gross-bank'].replacedManual).toBeUndefined()
    expect([skel['gross-commercial']['current-unadj'], skel['gross-commercial'].replacedManual]).toEqual([200.25, { 'current-unadj': 1 }])
    expect(cases.zero_skeleton_row_keeps_manual.totalsAfterSync.gross.bank.currentUnadjusted).toBe(12345)
    const kept = cases.replaced_manual_kept_after_follow
    expect(kept.synced).toBeNull()
    expect(kept.totals.gross.bank.currentUnadjusted).toBe(120)
    expect(cases.no_detail.synced).toBeNull()
    const noise = cases.float_noise_within_tolerance.synced as Array<Record<string, unknown>>
    expect(noise[0]['current-unadj']).toBe(150)
  })
})
