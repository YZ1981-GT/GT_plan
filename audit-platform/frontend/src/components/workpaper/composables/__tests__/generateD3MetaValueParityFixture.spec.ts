/**
 * D3 公式元数据值 · 前后端对拍夹具（前端侧生成器，Property 2）
 *
 * spec: d3-formula-center-onboarding-pilot 任务 5.3（Requirements 6.1~6.3，design C5/C6）
 *
 * 任务 5.2 给后端写入方新增了 B1（`d3_value_sources._recalc_totals_records`：D3-2 合计 H/O/T 逐行重算后求和）
 * 与 B2（`_cross_check_record`：性质≠账龄差额）。本文件用页面真函数（`recalcRowFormulas` 与
 * `readD3AdjudicationModel`——与页面同一段代码）对同一批明细行算期望值，按后端值键写进
 * `backend/tests/fixtures/formula_meta_value_parity_d3.json`；后端 `tests/formula_hub/test_d3_meta_value_parity.py`
 * 用同一输入跑写入方，逐值断言 `round(页面值, 2)` 相等。**任一侧改口径，另一侧必红。**
 *
 * 用例（tasks.md 5.3）：fast-check 生成明细行 + 三个固定例（全零 / 款项性质类外 / 空明细）。
 * 空明细用例只校验「后端不出 B1 / 夹具也不记」（后端 all_records 无行时 detail 段为空）。
 *
 * 重新生成夹具（仅在有意改动上述函数或输入后）：
 *   $env:UPDATE_D3_META_VALUE_PARITY='1'; npx vitest run src/components/workpaper/composables/__tests__/generateD3MetaValueParityFixture.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import fc from 'fast-check'
import { describe, expect, it } from 'vitest'

import { readD3AdjudicationModel } from '../d3AdjudicationModel'
import { calcTemplateChangeRate } from '../templateChangeRate'
import { recalcRowFormulas } from '../useD3Detail'

function repoRoot(): string {
  let dir = __dirname
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/d3_value_sources.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}

const ROOT = repoRoot()
const FIXTURE = resolve(ROOT, 'backend/tests/fixtures/formula_meta_value_parity_d3.json')
const UPDATE = process.env.UPDATE_D3_META_VALUE_PARITY === '1'

interface Entry { key: string; meta: string | null; value: number; digits: 2 | 4 }
interface Case { name: string; rows: object[] }

/** 与真实库项目段配置同形的段 key（后端 SEGMENTS 同款） */
const SEGMENTS = [
  { key: 'within1', label: '1年以内' },
  { key: 'y1to2', label: '1-2年' },
  { key: 'y2to3', label: '2-3年' },
  { key: 'over3', label: '3年以上' },
] as const
const NATURES = ['预收销售固定资产款', '预收销售土地使用权款', '合同不成立时已收取的对价', '其他'] as const
const j = (v: unknown) => JSON.stringify(v)

// ─── fast-check 明细行 ───────────────────────────────────────────────────────
/** 两位小数金额（两位取整边界：第三位 4 / 5 / 6 落在 round 边界） */
const amountArb = fc.integer({ min: -99999999, max: 99999999 }).map((n) => n / 100)
const rowArb = fc.record({
  rowId: fc.string({ minLength: 1, maxLength: 12 }).map((s) => `r-${s.replace(/[^a-zA-Z0-9-]/g, '') || 'x'}`),
  customerName: fc.constantFrom('客户甲', '客户乙', '客户丙', ''),
  nature: fc.constantFrom(...NATURES, '类外性质'),
  priorUnadjusted: amountArb, priorAdjustment: amountArb, priorReclass: amountArb, priorAudited: amountArb,
  credit: amountArb, debit: amountArb, entityReclass: amountArb,
  endUnadjusted: amountArb, endAje: amountArb, endRje: amountArb, endAudited: amountArb,
  agingPrior: fc.record(Object.fromEntries(SEGMENTS.map((s) => [s.key, amountArb]))),
  agingAudited: fc.record(Object.fromEntries(SEGMENTS.map((s) => [s.key, amountArb]))),
})

const RANDOM_ROWS: object[][] = Array.from({ length: 3 }, (_, i) =>
  fc.sample(fc.array(rowArb, { minLength: 1, maxLength: 6 }), { seed: 20261214 + i, numRuns: 1 })[0])

const ZERO_ROW = (nature: string) => ({
  rowId: `z-${nature}`, customerName: `全零-${nature}`, nature,
  priorUnadjusted: 0, priorAdjustment: 0, priorReclass: 0, priorAudited: 0,
  credit: 0, debit: 0, entityReclass: 0, endUnadjusted: 0, endAje: 0, endRje: 0, endAudited: 0,
  agingPrior: Object.fromEntries(SEGMENTS.map((s) => [s.key, 0])),
  agingAudited: Object.fromEntries(SEGMENTS.map((s) => [s.key, 0])),
})

const CASES: Case[] = [
  ...RANDOM_ROWS.map((rows, i) => ({ name: `random_${i}`, rows })),
  { name: 'all_zero', rows: NATURES.map(ZERO_ROW) },
  { name: 'nature_out_of_category', rows: [{ ...ZERO_ROW('类外性质'), endUnadjusted: 12.34, endAudited: 12.34 }] },
  { name: 'empty_rows', rows: [] },
]

// ─── 期望值（页面真函数） ─────────────────────────────────────────────────────

function compute(c: Case): Entry[] {
  const out: Entry[] = []
  const add = (key: string, meta: string | null, value: number, digits: 2 | 4 = 2) =>
    out.push({ key, meta, value, digits })
  if (c.rows.length === 0) return out.sort((a, b) => (a.key < b.key ? -1 : 1))

  // B1：D3-2 合计 H / O / T（页面 = rows.map(recalcRowFormulas) 后逐列求和；Q 既有记录也一并对拍）
  const recalced = c.rows.map((r) => recalcRowFormulas(r as any))
  const col = (f: 'priorAudited' | 'endBalance' | 'endUnadjusted' | 'endAudited') =>
    recalced.reduce((s, r) => s + r[f], 0)
  add('D3-det-rows:total:H', 'd3-2.prior-audited', col('priorAudited'))
  add('D3-det-rows:total:O', 'd3-2.end-balance', col('endBalance'))
  add('D3-det-rows:total:Q', 'd3-2.end-unadjusted', col('endUnadjusted'))
  add('D3-det-rows:total:T', 'd3-2.end-audited', col('endAudited'))
  // recalc-row 4 段（meta 同一条 d3-2.recalc-row；后端对拍按键断言，meta 只作绑定核查用）
  for (const f of ['priorAudited', 'endBalance', 'endUnadjusted', 'endAudited'] as const) {
    add(`D3-det-rows:total:${{ priorAudited: 'H', endBalance: 'O', endUnadjusted: 'Q', endAudited: 'T' }[f]}`,
      'd3-2.recalc-row', col(f))
  }

  // D3-2 明细按性质 / 账龄汇总（后端 detail_records / aging_records 的键）：
  // E / Q 恒写；F / G / R / S 非 0 才写（与后端「为 0 不写」同口径，meta=null 未绑定键）
  const byNature = (label: string) => c.rows.filter((r: any) => r.nature === label)
  const num = (v: unknown): number => { const n = Number(v); return Number.isFinite(n) ? n : 0 }
  const sumOf = (rows: object[], get: (r: any) => number) => rows.reduce((s, r) => s + num(get(r)), 0)
  const sumCol = (rows: object[], f: string) => sumOf(rows, (r: any) => r[f])
  const SLUG: Record<string, string> = {
    '预收销售固定资产款': 'fixed-asset-sales', '预收销售土地使用权款': 'land-use-right',
    '合同不成立时已收取的对价': 'contract-invalid', '其他': 'other',
  }
  for (const nature of NATURES) {
    const mine = byNature(nature)
    const slug = SLUG[nature]
    add(`D3-det-rows:nature-${slug}:E`, null, sumCol(mine, 'priorUnadjusted'))
    add(`D3-det-rows:nature-${slug}:Q`, null, sumCol(mine, 'endUnadjusted'))
    for (const [colName, f] of [['F', 'priorAdjustment'], ['G', 'priorReclass'], ['R', 'endAje'], ['S', 'endRje']] as const) {
      const v = sumCol(mine, f)
      if (Math.abs(v) >= 0.005) add(`D3-det-rows:nature-${slug}:${colName}`, null, v)
    }
  }
  add('D3-det-rows:total:E', null, sumCol(c.rows, 'priorUnadjusted'))
  // 明细审定账龄段（agingPrior / agingAudited 按段汇总；行内缺段键按 0）
  for (const seg of SEGMENTS) {
    add(`D3-det-rows:aging-${seg.key}:agingAudited`, null, sumOf(c.rows, (r: any) => r.agingAudited?.[seg.key]))
    add(`D3-det-rows:aging-${seg.key}:agingPrior`, null, sumOf(c.rows, (r: any) => r.agingPrior?.[seg.key]))
  }

  // 审定模型（D3-adj nature/aging 行 + 合计 + B2 差额）—— 页面 readD3AdjudicationModel 与后端
  // d3_adjudication.totals 同口径（hasDetail ⇒ 按性质 SUMIF(E/F/G/Q/R/S)、按账龄 Σ、未审取明细列）。
  // 后端 adjudication_records「aje / rje 为 0 不写」⇒ 夹具同口径过滤（hasDetail 时模型 aje/rje 恒为明细列之和）
  const remarks: Record<string, string> = { 'D3-det-rows': j(c.rows) }
  const model = readD3AdjudicationModel((id) => remarks[id] ?? null, SEGMENTS)
  for (const section of ['nature', 'aging'] as const) {
    for (const row of model[section].rows) {
      for (const period of ['prior', 'current'] as const) {
        const p = row[period]
        add(`D3-adj:${section}-${row.rowKey}:${period}-unadj`, null, p.unadjusted)
        if (Math.abs(p.aje) >= 0.005) add(`D3-adj:${section}-${row.rowKey}:${period}-aje`, null, p.aje)
        if (Math.abs(p.rje) >= 0.005) add(`D3-adj:${section}-${row.rowKey}:${period}-rje`, null, p.rje)
        add(`D3-adj:${section}-${row.rowKey}:${period}-aud`, null, p.audited)
      }
    }
    const t = model[section].total
    add(`D3-adj:${section}-total:prior-aud`, null, t.prior.audited)
    add(`D3-adj:${section}-total:current-aud`, null, t.current.audited)
  }
  // 第一档绑定的 8 段 / 4 段条目值 = 模型行 / 合计（页面审定表的显示值）
  for (const row of model.nature.rows) {
    add(`D3-adj:nature-${row.rowKey}:prior-aud`, 'd3-1.audited', row.prior.audited)
    add(`D3-adj:nature-${row.rowKey}:current-aud`, 'd3-1.audited', row.current.audited)
  }
  add('D3-adj:nature-total:prior-aud', 'd3-1.total', model.nature.total.prior.audited)
  add('D3-adj:nature-total:current-aud', 'd3-1.total', model.nature.total.current.audited)
  add('D3-adj:aging-total:prior-aud', 'd3-1.total', model.aging.total.prior.audited)
  add('D3-adj:aging-total:current-aud', 'd3-1.total', model.aging.total.current.audited)
  // D3-1 审定表逐行变动额（批 A，spec d3-value-coverage-and-crosscheck 任务 2）：期末审定 − 期初审定，
  // 0 也写（页面变动额列每行都显示，``useD3Adjudication`` changeAmount = calcChangeAmount(current, prior)）。
  // 只记 nature / aging 行（合计行没有变动额键）；meta=null（后端只按键对值，d3-1.change-amount 是 REALTIME 不绑定）。
  for (const section of ['nature', 'aging'] as const) {
    for (const row of model[section].rows) {
      add(`D3-adj:${section}-${row.rowKey}:change`, null, row.current.audited - row.prior.audited)
      // 变动率（转正小修）：D 循环模板口径 calcTemplateChangeRate（后端复用 d1_value_sources.template_change_rate），
      // 期初、期末都 0 或期初 0 期末负 ⇒ 不记（与后端「算不出不记」同口径）；比率保留 4 位（同后端 round(rate, 4)）
      const rate = calcTemplateChangeRate(row.prior.audited, row.current.audited)
      if (rate !== '' && rate !== 'N/A') {
        add(`D3-adj:${section}-${row.rowKey}:change-rate`, 'd3-1.change-rate', rate, 4)
      }
    }
  }
  // B2：性质 − 账龄（期末审定）
  add('D3-adj:cross-check:current-diff', 'd3-1.nature-aging-diff',
    model.nature.total.current.audited - model.aging.total.current.audited)

  return out.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))
}

function buildFixture() {
  return {
    _comment: 'vitest generateD3MetaValueParityFixture.spec.ts 用页面真函数 recalcRowFormulas / readD3AdjudicationModel 生成'
      + '（UPDATE_D3_META_VALUE_PARITY=1 写盘）；pytest tests/formula_hub/test_d3_meta_value_parity.py 用同一输入跑'
      + ' d3_value_sources.all_records，按 key 断言 round(value, digits) 相等。meta 为 null 的是写入方也记、'
      + '但公式中心没有绑定的字段；同一键多个 meta 视图时后端只按键对值（meta 供绑定核查）。',
    segments: SEGMENTS.map((s) => [s.key, s.label]),
    cases: CASES.map((c) => ({ name: c.name, responses: { 'D3-det-rows': j(c.rows) }, expected: compute(c) })),
  }
}

describe('D3 公式元数据值对拍夹具（Property 2: 新增值来源与页面真函数一致）', () => {
  // Feature: d3-formula-center-onboarding-pilot, Property 2: 新增值来源与页面真函数一致
  it('与后端夹具逐值一致', () => {
    const fresh = JSON.parse(JSON.stringify(buildFixture()))
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(fresh)
  })

  it('夹具覆盖 B1/B2 全部键与用例形状', () => {
    const cases = buildFixture().cases
    // 非空用例都有 B1 四键 + B2 差额键
    for (const c of cases.filter((x) => x.name !== 'empty_rows')) {
      const keys = new Set(c.expected.map((e) => e.key))
      for (const k of ['D3-det-rows:total:H', 'D3-det-rows:total:O', 'D3-det-rows:total:Q',
                       'D3-det-rows:total:T', 'D3-adj:cross-check:current-diff']) {
        expect(keys.has(k), `${c.name} 应含 ${k}`).toBe(true)
      }
    }
    // 空明细不出任何期望
    expect(cases.find((c) => c.name === 'empty_rows')!.expected).toEqual([])
    // 全部数值有限
    expect(cases.flatMap((c) => c.expected).every((e) => Number.isFinite(e.value))).toBe(true)
  })
})
