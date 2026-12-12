/**
 * D2 → 附注离屏同步载荷 · 前后端同式双侧夹具（前端侧，spec formula-hub-data-chain-closure §8.11）
 *
 * 后端 `formula_hub/d2_note_sync_sources.py` 按披露表同一口径给附注 八、5 / 五、5 每个同步格记来源；口径是从前端
 * `useD2DisclosureNote` + `d2DisclosureDerive` + `buildD2SyncPayload` 移植的。本 spec 走离屏同步真实路径
 * （`d2HeadlessProvider`，与底稿披露 Tab 同一套代码）拿到真实载荷写进 `backend/tests/fixtures/d2_note_sync_parity.json`；
 * 后端 `tests/formula_hub/test_d2_note_sync_parity.py` 用同一夹具双向比对（每条来源都对得上载荷格、载荷里每个金额格都有来源）。
 * **任一侧改口径，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动口径后）：
 *   $env:UPDATE_D2_NOTE_SYNC_PARITY='1'; node node_modules/vitest/vitest.mjs run src/components/workpaper/composables/__tests__/d2NoteSyncParity.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const h = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), apiGet: vi.fn(), detail: vi.fn() }))
vi.mock('@/utils/http', () => ({ default: { get: h.get, post: h.post, put: h.put } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: h.apiGet } }))
vi.mock('@/services/auditPlatformApi', () => ({ getDisclosureNoteDetail: h.detail }))

import { d2HeadlessProvider } from '../d2HeadlessDisclosure'
import { clearAgingConfigCache, PRESET_SEGMENTS } from '@/composables/useAgingConfig'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/table_linkage.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const FIXTURE = resolve(repoRoot(), 'backend/tests/fixtures/d2_note_sync_parity.json')
const UPDATE = process.env.UPDATE_D2_NOTE_SYNC_PARITY === '1'
const j = (v: unknown) => JSON.stringify(v)

const row = (id: string, name: string, cls: string, cur: number, prior: number, end: Record<string, number>,
  pri: Record<string, number>, extra: Record<string, unknown> = {}) => ({
  rowId: id, customerName: name, creditRiskClassification: cls, currentUnadjusted: cur, currentAje: 0, currentRje: 0,
  priorAudited: prior, currentAudited: cur, agingAudited: end, agingPrior: pri, ...extra,
})
const DETAIL = [
  row('a', '甲医院', '单项计提', 300.25, 200, { within1: 300.25 }, { within1: 150, y1to2: 50 }),
  row('a2', '甲医院', '单项计提', 50, 0, { y1to2: 50 }, {}),
  row('b', '乙医院', '账龄组合', 700.1, 550, { within1: 600.05, y2to3: 100.05 }, { within1: 500, y3to4: 50 }),
  row('c', '丙诊所', '客户类型组合', 120, 90, { within1: 120 }, { within1: 90 }),
  row('d', '丁药房', '账龄组合', 33.3, 0, { y4to5: 3.3, over5: 30 }, {}, { currentAje: 3, currentUnadjusted: 30.3 }),
  row('e', '零户', '单项计提', 0, 0, {}, {}),
  row('f', '戊公司', '账龄组合', 410, 400, { within1: 410 }, { over5: 400 }),
  row('g', '己公司', '账龄组合', 410, 10, { within1: 410 }, { within1: 10 }),
]
const fixed = (id: string, prior: number, cur: number, extra: Record<string, number> = {}) => ({
  rowId: id, isFixed: true, isSubRow: false, priorAudited: prior, currentAudited: cur, currentProvision: cur - prior,
  currentReversal: 0, currentWriteOff: 0, currentOtherIncrease: 0, currentOtherDecrease: 0, ...extra,
})
const BASE: Record<string, string> = {
  'D2-detail-rows': j(DETAIL),
  'D2-bd-individual-rows': j([
    fixed('fixed-individual', 20, 35.5),
    { rowId: 's1', isSubRow: true, label: '甲医院', priorAudited: 20, currentAudited: 35.5 },
    { rowId: 's2', isSubRow: true, label: '零户', priorAudited: 0, currentAudited: 0 },
  ]),
  'D2-bd-aging-rows': j([fixed('fixed-aging', 25, 41, { currentProvision: 19, currentWriteOff: 3, currentReversal: 0 })]),
  'D2-bd-customer-rows': j([fixed('fixed-customer', 5, 12, { currentProvision: 8, currentReversal: 1, currentOtherIncrease: 2, currentOtherDecrease: 2 })]),
  'D2-writeoff-writeoff-rows': j([{ rowId: 'w1', debtorName: '乙医院', receivableType: '货款', amount: 3, reason: '注销', approvalDoc: '董事会', isRelatedParty: '否' }]),
  'D2-writeoff-reversal-rows': j([{ rowId: 'v1', debtorName: '丙诊所', amount: 1, reason: '回款', recoveryMethod: '转账', originalBasis: '组合', cumulativeProvision: 4 }]),
}

interface Seg { key: string; label: string; dayFrom: number; dayTo: number | null }
interface Case { name: string; variant: 'soe' | 'listed'; preset: string; remarks: Record<string, string>; custom?: Seg[] }

/** 自定义账龄：1年以内拆两段 ⇒ 附注多一行「1年以内小计：」 */
const CUSTOM: Seg[] = [
  { key: 'm0to6', label: '6个月以内', dayFrom: 0, dayTo: 180 },
  { key: 'm6to12', label: '6个月至1年', dayFrom: 181, dayTo: 365 },
  { key: 'y1to2', label: '1-2年', dayFrom: 366, dayTo: 730 },
  { key: 'over2', label: '2年以上', dayFrom: 731, dayTo: null },
]
const CUSTOM_DETAIL = DETAIL.map((r, i) => ({
  ...r,
  agingAudited: i % 2 ? { m0to6: r.currentAudited * 0.5, m6to12: r.currentAudited * 0.3, over2: r.currentAudited * 0.2 }
    : { m0to6: r.currentAudited },
  agingPrior: { m6to12: r.priorAudited },
}))
const PORTFOLIOS = (segs: Seg[]) => [
  { groupId: 'pf-aaaaaa111111', name: '应收中央企业客户', rows: segs.map((s, i) => ({ key: s.key, label: s.label,
    endAmount: (i + 1) * 10, priorAmount: i ? 5 : 0, provision: i, priorProvision: 0 })) },
  { groupId: 'pf-bbbbbb222222', name: '应收中央企业客户', rows: segs.map((s) => ({ key: s.key, label: s.label,
    endAmount: 7, priorAmount: 0, provision: 0.7, priorProvision: 0 })) },
]
const MANUAL_TABLES = {
  'other-portfolio-rows': [{ rowId: 'o1', name: '保证金组合', endAmount: 50, priorAmount: 40, provision: 5, priorProvision: 2 },
    { rowId: 'o2', name: '空组合', endAmount: 0, priorAmount: 0, provision: 0, priorProvision: 0 }],
  'derecognized-rows': [{ rowId: 'x1', companyName: '保理户', transferMethod: '无追索权保理', amount: 30, gainLoss: -1.5 }],
  'continued-involvement-rows': [{ rowId: 'c1', item: '证券化', transferMethod: 'ABS', assetAmount: 12, liabilityAmount: 10 },
    { rowId: 'c2', item: '保理', transferMethod: '有追索', assetAmount: 0, liabilityAmount: 4 }],
  'reversal-rows': [{ rowId: 'r1', companyName: '回款户', reversalReason: '诉讼胜诉', recoveryMethod: '银行转账',
    originalBasis: '单项', cumulativeProvision: 8, amount: 6 }],
  'individual-rows': [{ rowId: 'u1', name: '录入单项', endAmount: 66, priorAmount: 30, provision: 6, priorProvision: 3, aging: '1年以内', basis: '诉讼' },
    { rowId: 'u2', name: '录入单项', endAmount: 4, priorAmount: 0, provision: 4, priorProvision: 0, aging: '', basis: '' }],
}
const discItems = (variant: string, items: Record<string, unknown>) =>
  Object.fromEntries(Object.entries(items).map(([k, v]) => [`D2-disc-${variant}-${k}`, j(v)]))

function buildCases(): Case[] {
  return [
    { name: 'soe_five_year_derived', variant: 'soe', preset: 'FIVE_YEAR', remarks: BASE },
    {
      name: 'listed_three_year_overrides_and_user_top5',
      variant: 'listed',
      preset: 'THREE_YEAR',
      remarks: {
        ...BASE,
        'D2-disc-listed-overrides': j({ 'aging:end:within1': 1000, 'classWide:prior:aging:book': 555, 'movement:transfer': 2,
          'aging:prior:__badDebt': 40.5, 'writeoff:amount': 9 }),
        'D2-disc-listed-top5-rows': j([{ rowId: 't1', companyName: '录入户', arAmount: 88, contractAssetAmount: 2, provision: 1 }]),
      },
    },
    {
      name: 'soe_user_rows_and_top10',
      variant: 'soe',
      preset: 'FIVE_YEAR',
      remarks: {
        ...BASE,
        'D2-analysis-top10': j([{ customerName: '前十甲', endBalance: 90 }, { customerName: '前十乙', endBalance: 120 }]),
        'D2-disc-soe-individual-rows': j([{ rowId: 'u1', name: '录入单项', endAmount: 66, priorAmount: 0, provision: 6, priorProvision: 0, aging: '1年以内', basis: '诉讼' }]),
        'D2-disc-soe-overrides': j({ 'movementCat:writeoff:aging': 4, 'classWide:current:individual:prov': 30 }),
      },
    },
    { name: 'soe_detail_only', variant: 'soe', preset: 'FIVE_YEAR', remarks: { 'D2-detail-rows': BASE['D2-detail-rows'] } },
    {
      name: 'soe_custom_within1_split_and_manual_tables',
      variant: 'soe',
      preset: 'CUSTOM',
      custom: CUSTOM,
      remarks: { ...BASE, 'D2-detail-rows': j(CUSTOM_DETAIL), ...discItems('soe', { ...MANUAL_TABLES, portfolios: PORTFOLIOS(CUSTOM) }) },
    },
    {
      name: 'listed_manual_tables',
      variant: 'listed',
      preset: 'FIVE_YEAR',
      remarks: { ...BASE, ...discItems('listed', { ...MANUAL_TABLES, portfolios: PORTFOLIOS(PRESET_SEGMENTS.FIVE_YEAR as Seg[]) }) },
    },
  ]
}

const segmentsOf = (c: Case): Seg[] => (c.custom ?? PRESET_SEGMENTS[c.preset]) as Seg[]

async function payloadFor(c: Case) {
  clearAgingConfigCache()
  for (const fn of Object.values(h)) fn.mockReset()
  h.get.mockResolvedValue(Object.entries(c.remarks).map(([item_id, remark]) => ({ item_id, remark, conclusion: null })))
  h.post.mockResolvedValue({ rows_synced: 1, push_kept: [] })
  h.apiGet.mockResolvedValue({ preset: c.preset, effective_segments: segmentsOf(c), subject_overrides: {} })
  h.detail.mockResolvedValue({ table_data: { _tables: [] } })
  await d2HeadlessProvider({ projectId: 'p1', year: 2025, variant: c.variant, wpId: 'wp-d2', wpCode: 'D2',
    applicableStandards: [c.variant === 'soe' ? 'soe_standalone' : 'listed_standalone'] })
  const sent = h.post.mock.calls[0][1]
  const sub = { ...sent.sub_table_data }
  delete sub._removed_table_keys
  const columns: Record<string, Array<{ key: string; format?: string }>> = {}
  for (const [name, cols] of Object.entries(sent.columns as Record<string, Array<{ key: string; format?: string }>>)) {
    columns[name] = cols.map((col) => ({ key: col.key, ...(col.format ? { format: col.format } : {}) }))
  }
  return { sub_table_data: sub, columns }
}

async function buildFixture() {
  const cases = []
  for (const c of buildCases()) {
    const { custom: _custom, ...rest } = c
    cases.push({ ...rest, segments: segmentsOf(c).map((s) => [s.key, s.label, s.dayFrom]), payload: await payloadFor(c) })
  }
  return {
    _comment: 'vitest d2NoteSyncParity.spec.ts 经 d2HeadlessProvider 真实路径生成；pytest tests/formula_hub/test_d2_note_sync_parity.py 双向比对',
    cases,
  }
}

describe('D2 附注同步载荷双侧夹具', () => {
  beforeEach(() => clearAgingConfigCache())

  it('与后端夹具逐值一致', async () => {
    const fresh = JSON.parse(JSON.stringify(await buildFixture()))
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(fresh)
  })

  it('夹具覆盖两种口径、两种账龄方案、覆盖值与录入行', async () => {
    const fx = await buildFixture()
    expect(new Set(fx.cases.map((c) => c.variant))).toEqual(new Set(['soe', 'listed']))
    const listed = fx.cases.find((c) => c.variant === 'listed')!.payload.sub_table_data as Record<string, any[]>
    expect(listed['按账龄披露'].find((r) => r.label === '1年以内').end_amount).toBe(1000)
    expect(listed['按账龄披露'].some((r) => r.label === '3年以上')).toBe(true)
    const custom = fx.cases.find((c) => c.name.startsWith('soe_custom'))!.payload.sub_table_data as Record<string, any[]>
    expect(custom['（1）按账龄披露应收账款'].some((r) => r.label === '1年以内小计：')).toBe(true)
    // 同名组合分表用组合 id 末 6 位区分；继续涉入资产 / 负债块同名项目各一行
    expect(Object.keys(custom)).toContain('组合计提项目：应收中央企业客户（222222）')
    expect(custom['（7）应收账款转移继续涉入形成的资产、负债的金额'].filter((r) => r.label === '证券化')).toHaveLength(2)
  })

  it('国企单项计提明细合计行的计提比例按合计两格算（原先写死 0）', async () => {
    const fx = await buildFixture()
    const soe = fx.cases.find((c) => c.name === 'soe_five_year_derived')!.payload.sub_table_data as Record<string, any[]>
    const total = soe['期末单项计提坏账准备的应收账款'].find((r) => r.is_total)
    expect(total.loss_rate).toBeCloseTo((total.provision / total.end_amount) * 100, 6)
    expect(total.loss_rate).not.toBe(0)
  })
})
