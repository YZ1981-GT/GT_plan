/**
 * D7 审定表模型 · 前后端同式双侧夹具（前端侧）。spec: d5-d6-d7-formula-hub-linkage §3
 *
 * 后端 `formula_hub/d7_adjudication.py` 移植了 `readD7AdjudicationModel`；本 spec 用真函数算出期望值并与
 * `backend/tests/fixtures/d7_adjudication_parity.json` 逐值比对，后端 `tests/formula_hub/test_d7_adjudication.py`
 * 用同一夹具断言 Python 输出相等。**任一侧改口径，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动模型后）：
 *   $env:UPDATE_D7_ADJ_PARITY='1'; node node_modules/vitest/vitest.mjs run d7AdjudicationParity
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { d7GapReason, readD7AdjudicationModel } from '../d7AdjudicationModel'
import { repoRoot } from './parityRepoRoot'

const FIXTURE = resolve(repoRoot(__dirname), 'backend/tests/fixtures/d7_adjudication_parity.json')
const UPDATE = process.env.UPDATE_D7_ADJ_PARITY === '1'

type Remarks = Record<string, string | null>
const j = (v: unknown) => JSON.stringify(v)
const SEGMENTS = [
  { key: 'within1', label: '1年以内（含1年）' },
  { key: 'y1to2', label: '1至2年（含2年）' },
  { key: 'y2to3', label: '2至3年（含3年）' },
  { key: 'over3', label: '3年以上' },
]
const CUSTOM = [{ key: 'seg_a', label: '6个月以内' }, { key: 'seg_b', label: '6个月以上' }]

const DETAIL = [
  { rowId: 'a', companyName: '甲', natureType: '预收货款', priorUnadjusted: 100.25, priorAje: 5, priorRje: -1,
    priorAudited: 104.25, endUnadjusted: 300, endAje: 20, endRje: -10, endAudited: 310,
    agingPrior: { within1: 104.25 }, agingAudited: { within1: 200, y1to2: 110 } },
  { rowId: 'b', companyName: '乙', natureType: '预收工程款', priorUnadjusted: '50', priorAudited: 50,
    endUnadjusted: '80.5', endAudited: 80.5, agingAudited: { y2to3: '80.5' } },
  { rowId: 'c', companyName: '丙', natureType: '', endUnadjusted: 7, endAudited: 7, agingAudited: { within1: 7 } },
  { rowId: 'd', companyName: '丁', natureType: '其他 ', endUnadjusted: 1, endAudited: 1 },
  { rowId: 'e', companyName: '戊', natureType: '开发项目预收款', endUnadjusted: 'abc', endAje: 3, endAudited: 3,
    agingAudited: [1, 2], agingPrior: null },
]

function buildCases(): Array<{ name: string; remarks: Remarks; custom?: boolean }> {
  return [
    {
      name: 'detail_sumif_with_unclassified',
      remarks: {
        'D7-2-rows': j(DETAIL),
        'D7-1-adj-nature-revenue-currentAje': '999',
        'D7-1-adj-nature-revenue-priorUnadjusted': '888',
        'D7-1-adj-nature-non-current-deduction-currentUnadjusted': '12',
        'D7-1-adj-nature-non-current-deduction-priorRje': '-1',
        'D7-1-adj-aging-within-1-year-currentAje': '15',
        'D7-1-adj-aging-1-to-2-years-priorRje': '-2',
        'D7-1-adj-aging-trial-balance-currentAudited': '401.5',
        'D7-1-adj-aging-trial-balance-priorAudited': ' ',
      },
    },
    {
      name: 'overrides',
      remarks: {
        'D7-2-rows': j(DETAIL),
        'D7-1-adj-nature-revenue-currentUnadjusted': '305',
        'D7-1-adj-nature-revenue-currentUnadjusted-snap': '290',
        'D7-1-adj-nature-engineering-currentUnadjusted': '80.5',
        'D7-1-adj-nature-engineering-currentUnadjusted-snap': '70',
        'D7-1-adj-aging-over-3-years-currentUnadjusted': '12',
      },
    },
    {
      name: 'no_detail_manual',
      remarks: {
        'D7-1-adj-nature-other-priorUnadjusted': '7',
        'D7-1-adj-nature-other-currentAje': '3',
        'D7-1-adj-nature-development-currentUnadjusted': '40',
        'D7-1-adj-aging-within-1-year-priorUnadjusted': ' 9 ',
        'D7-1-adj-aging-within-1-year-currentRje': '1e2',
        'D7-1-adj-aging-trial-balance-priorAudited': '3',
      },
    },
    { name: 'custom_segments', custom: true, remarks: { 'D7-2-rows': j([{ natureType: '其他', endUnadjusted: 5, endAudited: 5, agingAudited: { seg_a: 2, seg_b: 3 } }]) } },
    { name: 'empty', remarks: {} },
    { name: 'bad_json', remarks: { 'D7-2-rows': '{x' } },
    { name: 'non_object_rows', remarks: { 'D7-2-rows': '[1, null, "x", {}, {"natureType": "其他", "endUnadjusted": 2, "endAudited": 2}]' } },
  ]
}

function buildFixture() {
  return {
    _comment: 'vitest d7AdjudicationParity.spec.ts 生成；pytest tests/formula_hub/test_d7_adjudication.py 断言 Python 输出逐值相等',
    segments: SEGMENTS.map((s) => [s.key, s.label]),
    custom_segments: CUSTOM.map((s) => [s.key, s.label]),
    cases: buildCases().map((c) => {
      const model = readD7AdjudicationModel((id) => c.remarks[id] ?? null, c.custom ? CUSTOM : SEGMENTS)
      return { ...c, expected: model, gap: d7GapReason(model) }
    }),
  }
}

describe('D7 审定表模型双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('性质行不双计：期末审定 = 明细期末审定之和；审定表手工调整在明细有行时不参与', () => {
    const remarks = buildCases()[0].remarks
    const m = readD7AdjudicationModel((id) => remarks[id] ?? null, SEGMENTS)
    const revenue = m.nature.rows.find((r) => r.rowKey === 'revenue')!
    expect(revenue.current).toEqual({ unadjusted: 300, aje: 20, rje: -10, audited: 310 })
    expect(revenue.prior).toEqual({ unadjusted: 100.25, aje: 5, rje: -1, audited: 104.25 })
    expect(m.unclassified.count).toBe(2)
    expect(m.nature.total.current.audited).toBe(m.nature.subtotal.current.audited - 12)
    expect(m.trialBalance).toEqual({ current: 401.5, prior: null })
  })
})
