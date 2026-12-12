/**
 * D2 审定表模型 · 前后端同式双侧夹具（前端侧）
 *
 * spec: formula-hub-data-chain-closure §8.8（D2 应收账款）
 *
 * 后端 `app/services/formula_hub/d2_adjudication.py` 移植了 `d2AdjudicationModel.readD2AdjudicationTotals`，
 * 供附注主表推送与公式管理来源记录在不打开页面时按审定表口径取数。本 spec 用真函数算出期望值并与
 * `backend/tests/fixtures/d2_adjudication_parity.json` 逐值比对；后端 `tests/formula_hub/test_d2_adjudication.py`
 * 用同一夹具断言 Python 输出相等。**任一侧改口径，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动模型后）：
 *   $env:UPDATE_D2_ADJ_PARITY='1'; node node_modules/vitest/vitest.mjs run src/components/workpaper/composables/__tests__/d2AdjudicationParity.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { readD2AdjudicationTotals } from '../d2AdjudicationModel'
import { useD2Adjudication } from '../useD2Adjudication'
import { useD2CrossSheet } from '../useD2CrossSheet'
import { ref } from 'vue'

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

const FIXTURE = resolve(repoRoot(), 'backend/tests/fixtures/d2_adjudication_parity.json')
const UPDATE = process.env.UPDATE_D2_ADJ_PARITY === '1'

type Remarks = Record<string, string | null>
const j = (v: unknown) => JSON.stringify(v)

const DETAIL = [
  { rowId: 'a', creditRiskClassification: '单项计提', currentUnadjusted: 100.25, currentAje: 5, currentRje: -1, priorAudited: 80, currentAudited: 104.25 },
  { rowId: 'b', creditRiskClassification: '账龄组合', currentUnadjusted: '200.5', currentAje: 0, currentRje: 0, priorAudited: 150, currentAudited: 200.5 },
  { rowId: 'c', creditRiskClassification: '账龄组合', S: 30, Z: 1, AA: 2, priorAudited: '10abc', currentAudited: 33 },
  { rowId: 'd', creditRiskClassification: '', AI: '客户类型组合', currentUnadjusted: 7, priorAudited: 0 },
  { rowId: 'e', creditRiskClassification: '', currentUnadjusted: 999, priorAudited: 500, currentAudited: 999 },
  { rowId: 'f', creditRiskClassification: '账龄组合 ', currentUnadjusted: 1, currentAudited: 1 },
]
const BD = {
  'D2-bd-individual-rows': j([{ rowId: 'fixed-individual', isFixed: true, priorAudited: 3, currentAudited: 4.5 }, { rowId: 's', isFixed: false, currentAudited: 99 }]),
  'D2-bd-aging-rows': j([{ rowId: 'fixed-aging', isFixed: true, priorAudited: '6', currentAudited: 12 }]),
}

function buildCases(): Array<{ name: string; remarks: Remarks }> {
  return [
    { name: 'detail_sumif_with_unclassified', remarks: { 'D2-detail-rows': j(DETAIL), ...BD } },
    {
      // 明细有行：分类取 SUMIF，审定表手工未审不参与；期初调整只取手工
      name: 'detail_wins_over_manual',
      remarks: {
        'D2-detail-rows': j(DETAIL),
        'D2-adj-aging-current-unadjusted': '5000',
        'D2-adj-aging-prior-aje': '2.5',
        'D2-adj-individual-prior-rje': '-1',
      },
    },
    {
      name: 'no_detail_manual',
      remarks: {
        'D2-adj-individual-current-unadjusted': '300',
        'D2-adj-individual-current-aje': '10',
        'D2-adj-aging-prior-unadjusted': '1,000',
        'D2-adj-customer-type-current-rje': ' 7 ',
        'D2-bd-customer-rows': j([{ rowId: 'fixed-customer-type', isFixed: 'yes', currentAudited: 1 }]),
      },
    },
    { name: 'empty', remarks: {} },
    { name: 'bad_json', remarks: { 'D2-detail-rows': '{x', 'D2-bd-aging-rows': '[1, null, {"isFixed": true, "currentAudited": "2"}]' } },
  ]
}

function buildFixture() {
  return {
    _comment: 'vitest d2AdjudicationParity.spec.ts 生成；pytest tests/formula_hub/test_d2_adjudication.py 断言 Python 输出逐值相等',
    cases: buildCases().map((c) => ({ ...c, expected: readD2AdjudicationTotals((id) => c.remarks[id] ?? null) })),
  }
}

function asResponses(remarks: Remarks) {
  return ref(new Map(Object.entries(remarks).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }]))) as any
}

describe('D2 审定表模型双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('审定表页与披露表读同一模型（明细有行时手工未审不进附注）', () => {
    const remarks = buildCases()[1].remarks
    const expected = readD2AdjudicationTotals((id) => remarks[id] ?? null)
    const adj = useD2Adjudication({ wpId: ref('wp'), projectId: ref('p'), allResponses: asResponses(remarks), isReadonly: ref(true) })
    const cross = useD2CrossSheet({ allResponses: asResponses(remarks) })
    const aging = expected.classes.find((c) => c.rowKey === 'aging')!
    expect(aging.current.unadjusted).toBeCloseTo(230.5, 6) // 200.5 + 30（旧列名 S）；「账龄组合 」带空格不算、手工 5000 不参与
    expect(adj.adjudicationRows.value.find((r) => r.rowKey === 'aging')!.currentAudited).toBeCloseTo(aging.current.audited, 6)
    expect(cross.adjudicationForDisclosure.value.aging.current).toBeCloseTo(aging.current.audited, 6)
    expect(cross.adjudicationForDisclosure.value.aging.prior).toBeCloseTo(aging.prior.audited, 6)
    expect(cross.adjudicationForDisclosure.value.total.current).toBeCloseTo(expected.total.current.audited, 6)
    expect(expected.unclassified.count).toBe(2)
  })
})
