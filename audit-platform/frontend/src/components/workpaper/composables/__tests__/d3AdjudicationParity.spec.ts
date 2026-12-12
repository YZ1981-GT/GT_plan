/**
 * D3 审定表模型 · 前后端同式双侧夹具（前端侧）
 *
 * spec: d3-d4-formula-hub-linkage §3.1
 *
 * 后端 `app/services/formula_hub/d3_adjudication.py` 移植了 `d3AdjudicationModel.readD3AdjudicationModel`，供附注主表推送
 * 与公式管理来源记录在不打开页面时按审定表口径取数。本 spec 用真函数算出期望值并与
 * `backend/tests/fixtures/d3_adjudication_parity.json` 逐值比对；后端 `tests/formula_hub/test_d3_adjudication.py`
 * 用同一夹具断言 Python 输出相等。**任一侧改口径，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动模型后）：
 *   $env:UPDATE_D3_ADJ_PARITY='1'; node node_modules/vitest/vitest.mjs run src/components/workpaper/composables/__tests__/d3AdjudicationParity.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { d3GapReason, readD3AdjudicationModel } from '../d3AdjudicationModel'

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

const FIXTURE = resolve(repoRoot(), 'backend/tests/fixtures/d3_adjudication_parity.json')
const UPDATE = process.env.UPDATE_D3_ADJ_PARITY === '1'

type Remarks = Record<string, string | null>
const j = (v: unknown) => JSON.stringify(v)
const SEGMENTS = [
  { key: 'within1', label: '1年以内（含1年）' },
  { key: 'y1to2', label: '1至2年' },
  { key: 'y2to3', label: '2至3年' },
  { key: 'over3', label: '3年以上' },
]
const CUSTOM = [{ key: 'seg_a', label: '6个月以内' }, { key: 'seg_b', label: '6个月以上' }]

const DETAIL = [
  { rowId: 'a', customerName: '甲', nature: '其他', priorUnadjusted: 100.25, priorAdjustment: 5, priorReclass: -1,
    priorAudited: 104.25, endUnadjusted: 300, endAje: 20, endRje: -10, endAudited: 310,
    agingPrior: { within1: 104.25 }, agingAudited: { within1: 200, y1to2: 110 } },
  { rowId: 'b', customerName: '乙', nature: '预收销售固定资产款', priorUnadjusted: '50', priorAudited: 50,
    endUnadjusted: '80.5', endAudited: 80.5, agingAudited: { y2to3: '80.5' } },
  { rowId: 'c', customerName: '丙', nature: '', endUnadjusted: 7, endAudited: 7, agingAudited: { within1: 7 } },
  { rowId: 'd', customerName: '丁', nature: '其他 ', endUnadjusted: 1, endAudited: 1 },
  { rowId: 'e', customerName: '戊', nature: '合同不成立时已收取的对价', endUnadjusted: 'abc', endAje: 3, endAudited: 3,
    agingAudited: [1, 2], agingPrior: null },
]

function buildCases(): Array<{ name: string; remarks: Remarks; custom?: boolean }> {
  return [
    {
      // 明细有行：性质行 SUMIF，审定表手工调整 / 期初不参与；账龄行调整取手工
      name: 'detail_sumif_with_unclassified',
      remarks: {
        'D3-det-rows': j(DETAIL),
        'D3-adj-nature-other-currentAje': '999',
        'D3-adj-nature-other-priorUnadjusted': '888',
        'D3-adj-aging-within-1-year-currentAje': '15',
        'D3-adj-aging-1-to-2-years-priorRje': '-2',
      },
    },
    {
      // 期末未审四态：snap 记着旧派生、stored 被 OO 改过 ⇒ S4 显示覆盖值；snap 为空 + stored 非零 ⇒ S2
      name: 'overrides',
      remarks: {
        'D3-det-rows': j(DETAIL),
        'D3-adj-nature-other-currentUnadjusted': '305',
        'D3-adj-nature-other-currentUnadjusted-snap': '290',
        'D3-adj-nature-fixed-asset-sales-currentUnadjusted': '80.5',
        'D3-adj-nature-fixed-asset-sales-currentUnadjusted-snap': '70',
        'D3-adj-aging-over-3-years-currentUnadjusted': '12',
      },
    },
    {
      name: 'no_detail_manual',
      remarks: {
        'D3-adj-nature-other-priorUnadjusted': '7',
        'D3-adj-nature-other-currentAje': '3',
        'D3-adj-nature-land-use-right-currentUnadjusted': '40',
        'D3-adj-aging-within-1-year-priorUnadjusted': ' 9 ',
        'D3-adj-aging-within-1-year-currentRje': '1e2',
      },
    },
    { name: 'custom_segments', custom: true, remarks: { 'D3-det-rows': j([{ nature: '其他', endUnadjusted: 5, endAudited: 5, agingAudited: { seg_a: 2, seg_b: 3 } }]) } },
    { name: 'empty', remarks: {} },
    { name: 'bad_json', remarks: { 'D3-det-rows': '{x' } },
    { name: 'non_object_rows', remarks: { 'D3-det-rows': '[1, null, "x", {}, {"nature": "其他", "endUnadjusted": 2, "endAudited": 2}]' } },
  ]
}

function buildFixture() {
  return {
    _comment: 'vitest d3AdjudicationParity.spec.ts 生成；pytest tests/formula_hub/test_d3_adjudication.py 断言 Python 输出逐值相等',
    segments: SEGMENTS.map((s) => [s.key, s.label]),
    custom_segments: CUSTOM.map((s) => [s.key, s.label]),
    cases: buildCases().map((c) => {
      const model = readD3AdjudicationModel((id) => c.remarks[id] ?? null, c.custom ? CUSTOM : SEGMENTS)
      return { ...c, expected: model, gap: d3GapReason(model) }
    }),
  }
}

describe('D3 审定表模型双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('性质行不双计：期末审定 = 明细期末审定之和', () => {
    const remarks = buildCases()[0].remarks
    const m = readD3AdjudicationModel((id) => remarks[id] ?? null, SEGMENTS)
    const other = m.nature.rows.find((r) => r.rowKey === 'other')!
    expect(other.current).toEqual({ unadjusted: 300, aje: 20, rje: -10, audited: 310 })
    expect(other.prior).toEqual({ unadjusted: 100.25, aje: 5, rje: -1, audited: 104.25 })
    expect(m.unclassified.count).toBe(2) // 空性质与「其他 」（带空格）
    const within1 = m.aging.rows[0]
    expect(within1.current.audited).toBe(207) // 200 + 7；手工调整 15 只做拆分
    expect(within1.current.aje).toBe(15)
  })
})
