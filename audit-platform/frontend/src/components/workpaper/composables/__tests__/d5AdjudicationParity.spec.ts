/**
 * D5 审定表模型 · 前后端同式双侧夹具（前端侧）。spec: d5-d6-d7-formula-hub-linkage §4
 *
 * 后端 `formula_hub/d5_adjudication.py` 移植了 `readD5AdjudicationModel`；夹具
 * `backend/tests/fixtures/d5_adjudication_parity.json`，后端 `tests/formula_hub/test_d5_d6_adjudication.py` 逐值比对。
 *
 * 重新生成夹具：$env:UPDATE_D5_ADJ_PARITY='1'; node node_modules/vitest/vitest.mjs run d5AdjudicationParity
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { d5GapReason, readD5AdjudicationModel } from '../d5AdjudicationModel'
import { repoRoot } from './parityRepoRoot'

const FIXTURE = resolve(repoRoot(__dirname), 'backend/tests/fixtures/d5_adjudication_parity.json')
const UPDATE = process.env.UPDATE_D5_ADJ_PARITY === '1'

type Remarks = Record<string, string | null>
const j = (v: unknown) => JSON.stringify(v)
const DETAIL = [
  { rowId: 'a', itemName: '甲银行承兑', category: '应收票据', priorUnadjusted: 100, priorAje: 5, priorRje: -1,
    priorAudited: 104, endUnadjusted: 300, endAje: 20, endRje: -10, endAudited: 310 },
  { rowId: 'b', itemName: '乙', category: '应收账款', priorUnadjusted: '50', priorAudited: 50, endUnadjusted: '80.5', endAudited: 80.5 },
  { rowId: 'c', itemName: '丙', category: '', endUnadjusted: 7, endAudited: 7 },
  { rowId: 'd', itemName: '丁', category: '应收票据', endUnadjusted: 'abc', endAje: 3, endAudited: 3 },
]

function buildCases(): Array<{ name: string; remarks: Remarks }> {
  return [
    {
      name: 'detail_with_fair_value',
      remarks: {
        'D5-2-rows': j(DETAIL),
        'D5-4-rows': j([
          { category: '应收票据', faceValue: 313, fairValue: 305 },
          { category: '应收账款', faceValue: '80.5', fairValue: '80' },
          { faceValue: 'x', fairValue: 'x' },
        ]),
        'D5-1-adj-notes-receivable-currentAje': '999',
        'D5-1-adj-oci-change-priorUnadjusted': '2',
        'D5-1-adj-oci-change-currentAje': '1',
        'D5-1-tb-amount': '384.5',
      },
    },
    {
      // D5-4 只测算了应收票据（「从 D5-2 导入」的默认结果）：应收账款按账面计量，不产生公允价值变动
      name: 'partial_fair_value',
      remarks: {
        'D5-2-rows': j(DETAIL),
        'D5-4-rows': j([{ category: '应收票据', faceValue: 313, fairValue: 305 }]),
      },
    },
    {
      name: 'overrides',
      remarks: {
        'D5-2-rows': j(DETAIL),
        'D5-4-rows': j([{ faceValue: 400, fairValue: 380 }]),
        'D5-1-adj-notes-receivable-currentUnadjusted': '305',
        'D5-1-adj-notes-receivable-currentUnadjusted-snap': '290',
        'D5-1-adj-oci-change-currentUnadjusted': '9',
      },
    },
    {
      name: 'no_detail_manual',
      remarks: {
        'D5-1-adj-accounts-receivable-priorUnadjusted': '7',
        'D5-1-adj-accounts-receivable-currentUnadjusted': '40',
        'D5-1-adj-oci-change-currentUnadjusted': '3',
        'D5-1-adj-trial-balance-priorUnadjusted': '7',
      },
    },
    { name: 'empty', remarks: {} },
    { name: 'bad_json', remarks: { 'D5-2-rows': '{x', 'D5-4-rows': '[1]' } },
  ]
}

function buildFixture() {
  return {
    _comment: 'vitest d5AdjudicationParity.spec.ts 生成；pytest tests/formula_hub/test_d5_d6_adjudication.py 断言 Python 输出逐值相等',
    cases: buildCases().map((c) => {
      const model = readD5AdjudicationModel((id) => c.remarks[id] ?? null)
      return { ...c, expected: model, gap: d5GapReason(model) }
    }),
  }
}

describe('D5 审定表模型双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('应收票据行不双计；OCI = D5-4 各行（票面 − 公允价值）合计；公允价值合计 = 小计 − OCI', () => {
    const remarks = buildCases()[0].remarks
    const m = readD5AdjudicationModel((id) => remarks[id] ?? null)
    const notes = m.rows[0]
    expect(notes.current).toEqual({ unadjusted: 300, aje: 23, rje: -10, audited: 313 })
    expect(notes.prior).toEqual({ unadjusted: 100, aje: 5, rje: -1, audited: 104 })
    expect(m.fairValue).toBe(385)
    expect(m.oci.current.unadjusted).toBeCloseTo(8 + 0.5, 9)
    // 小计 313 + 80.5 = 393.5；OCI 审定 = 8.5 + 账项调整 1
    expect(m.fairValueTotal.current.audited).toBeCloseTo(393.5 - 9.5, 9)
    expect(m.unclassified.count).toBe(1)
  })

  it('D5-4 只测算应收票据时，应收账款余额不被当成公允价值变动扣掉', () => {
    const remarks = buildCases()[1].remarks
    const m = readD5AdjudicationModel((id) => remarks[id] ?? null)
    expect(m.subtotal.current.audited).toBeCloseTo(393.5, 9)
    expect(m.oci.current.unadjusted).toBeCloseTo(8, 9)
    // 应收票据按公允价值 305、应收账款按账面 80.5
    expect(m.fairValueTotal.current.audited).toBeCloseTo(305 + 80.5, 9)
  })
})
