/**
 * D6 审定表模型 · 前后端同式双侧夹具（前端侧）。spec: d5-d6-d7-formula-hub-linkage §5
 *
 * 后端 `formula_hub/d6_adjudication.py` 移植了 `readD6AdjudicationModel`；夹具
 * `backend/tests/fixtures/d6_adjudication_parity.json`，后端 `tests/formula_hub/test_d5_d6_adjudication.py` 逐值比对。
 *
 * 重新生成夹具：$env:UPDATE_D6_ADJ_PARITY='1'; node node_modules/vitest/vitest.mjs run d6AdjudicationParity
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { d6GapReason, readD6AdjudicationModel } from '../d6AdjudicationModel'
import { repoRoot } from './parityRepoRoot'

const FIXTURE = resolve(repoRoot(__dirname), 'backend/tests/fixtures/d6_adjudication_parity.json')
const UPDATE = process.env.UPDATE_D6_ADJ_PARITY === '1'

type Remarks = Record<string, string | null>
const j = (v: unknown) => JSON.stringify(v)
const DETAIL = [
  { rowId: 'a', customerName: '甲', contractType: '工程施工', priorUnadjusted: 100, priorAje: 5, priorRje: -1,
    priorAudited: 104, endUnadjusted: 300, endAje: 20, endRje: -10, endAudited: 310 },
  { rowId: 'b', customerName: '乙', contractType: '', priorUnadjusted: '50', endUnadjusted: '80.5', endAudited: 80.5 },
  { rowId: 'c', customerName: '丙', contractType: '质量保证金', endUnadjusted: 7, endAudited: 7 },
  { rowId: 'd', customerName: '丁', contractType: '工程施工', endUnadjusted: 'abc', endAje: 3 },
]
const PROVISION = [
  { rowId: 'p1', itemName: '甲', category: 'single', priorUnadjusted: 10, endUnadjusted: 12, endAje: 2 },
  { rowId: 'p2', itemName: '组合', category: 'group', endUnadjusted: 5, endRje: -1 },
  { rowId: 'p3', itemName: '其他', category: 'xx', endUnadjusted: 1 },
]

function buildCases(): Array<{ name: string; remarks: Remarks }> {
  return [
    {
      name: 'detail_and_provision',
      remarks: {
        'D6-2-rows': j(DETAIL),
        'D6-3-rows': j(PROVISION),
        'D6-1-adj-block1-rowKeys': j(['手工类型', '工程施工']),
        'D6-1-adj-block1-手工类型-currentUnadjusted': '9',
        'D6-1-adj-block1-手工类型-priorAje': '1',
        'D6-1-adj-block1-工程施工-currentAje': '999',
        'D6-1-adj-block1-deduction-currentUnadjusted': '4',
        'D6-1-adj-block2-deduction-currentUnadjusted': '1',
        'D6-1-tb-amount': '380',
      },
    },
    {
      name: 'overrides',
      remarks: {
        'D6-2-rows': j(DETAIL),
        'D6-1-adj-block1-工程施工-currentUnadjusted': '305',
        'D6-1-adj-block1-工程施工-currentUnadjusted-snap': '290',
        'D6-1-adj-block1-其他-currentUnadjusted': '80.5',
        'D6-1-adj-block1-其他-currentUnadjusted-snap': '70',
        'D6-1-adj-block1-质量保证金-currentUnadjusted': '11',
      },
    },
    {
      name: 'no_detail_manual',
      remarks: {
        'D6-1-adj-block1-rowKeys': j(['工程施工']),
        'D6-1-adj-block1-工程施工-priorUnadjusted': '7',
        'D6-1-adj-block1-工程施工-currentUnadjusted': '40',
        'D6-1-adj-block2-rowKeys': '["single", 3]',
        'D6-1-adj-block2-single-currentUnadjusted': '2',
      },
    },
    { name: 'empty', remarks: {} },
    { name: 'bad_json', remarks: { 'D6-2-rows': '{x', 'D6-3-rows': '[1]', 'D6-1-adj-block1-rowKeys': '{' } },
  ]
}

function buildFixture() {
  return {
    _comment: 'vitest d6AdjudicationParity.spec.ts 生成；pytest tests/formula_hub/test_d5_d6_adjudication.py 断言 Python 输出逐值相等',
    cases: buildCases().map((c) => {
      const model = readD6AdjudicationModel((id) => c.remarks[id] ?? null)
      return { ...c, expected: model, gap: d6GapReason(model) }
    }),
  }
}

describe('D6 审定表模型双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('原值区按合同类型不双计、手工类型保留手工格；坏账区非 group 记单项；净值 = 原值 − 坏账', () => {
    const remarks = buildCases()[0].remarks
    const m = readD6AdjudicationModel((id) => remarks[id] ?? null)
    expect(m.gross.rows.map((r) => r.rowKey)).toEqual(['手工类型', '工程施工', '其他', '质量保证金'])
    const eng = m.gross.rows[1]
    expect(eng.current).toEqual({ unadjusted: 300, aje: 23, rje: -10, audited: 313 })
    expect(m.gross.rows[0].current.unadjusted).toBe(9)
    expect(m.provision.rows.map((r) => [r.rowKey, r.label])).toEqual([['single', '按单项评估计提'], ['group', '按组合评估计提']])
    expect(m.provision.rows[0].current.audited).toBe(15)
    expect(m.net.total.current.audited).toBeCloseTo(m.gross.total.current.audited - m.provision.total.current.audited, 9)
  })
})
