/**
 * D4 审定表派生行口径 · 前后端同式双侧夹具（前端侧）
 *
 * spec: d3-d4-formula-hub-linkage §4.1
 *
 * 后端 `app/services/formula_hub/d4_adjudication.py` 移植了 `d4AdjudicationModel.readD4DetailAggregates`；本 spec 用真函数
 * 算出期望值并与 `backend/tests/fixtures/d4_adjudication_parity.json` 逐值比对，后端 `tests/formula_hub/test_d4_adjudication.py`
 * 用同一夹具断言 Python 输出相等。**任一侧改口径，另一侧必红。**
 *
 * 重新生成夹具（仅在有意改动模型后）：
 *   $env:UPDATE_D4_ADJ_PARITY='1'; node node_modules/vitest/vitest.mjs run src/components/workpaper/composables/__tests__/d4AdjudicationParity.spec.ts
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { effectScope, ref } from 'vue'

import { readD4DetailAggregates } from '../d4AdjudicationModel'
import { useD4Adjudication } from '../useD4Adjudication'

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

const FIXTURE = resolve(repoRoot(), 'backend/tests/fixtures/d4_adjudication_parity.json')
const UPDATE = process.env.UPDATE_D4_ADJ_PARITY === '1'

type Remarks = Record<string, string | null>
const j = (v: unknown) => JSON.stringify(v)
const months = (v: number | string) => Array(12).fill(v)

function buildCases(): Array<{ name: string; remarks: Remarks }> {
  return [
    {
      name: 'main_and_other',
      remarks: {
        'D4-2-rows': j([
          { rowId: 'a', product: '批发_纯销', months: months(100.5), auditAdjustment: 30, priorUnadjusted: 900, priorAdjustment: -5 },
          { rowId: 'b', product: '批发_纯销', months: [1, '2', 'x', null], auditAdjustment: '4' },
          { rowId: 'c', product: '', months: months(1) },
          { rowId: 'd', product: '物流_仓储', months: 'bad', priorUnadjusted: '7' },
        ]),
        'D4-3-rows': j([
          { rowId: 'o1', item: '出租固定资产', currentUnadjusted: 50, currentAdjustment: -2, priorUnadjusted: 40, priorAdjustment: 1 },
          { rowId: 'o2', item: '未命名', currentUnadjusted: 3 },
        ]),
      },
    },
    { name: 'empty', remarks: {} },
    { name: 'bad_json', remarks: { 'D4-2-rows': '{x', 'D4-3-rows': '[1, null, "x", {}]' } },
  ]
}

function buildFixture() {
  return {
    _comment: 'vitest d4AdjudicationParity.spec.ts 生成；pytest tests/formula_hub/test_d4_adjudication.py 断言 Python 输出逐值相等',
    cases: buildCases().map((c) => ({ ...c, expected: readD4DetailAggregates((id) => c.remarks[id] ?? null) })),
  }
}

describe('D4 审定表派生行口径双侧夹具', () => {
  it('与后端夹具逐值一致', () => {
    const fresh = buildFixture()
    if (UPDATE) writeFileSync(FIXTURE, JSON.stringify(fresh, null, 2) + '\n', 'utf-8')
    const stored = JSON.parse(readFileSync(FIXTURE, 'utf-8'))
    expect(stored).toEqual(JSON.parse(JSON.stringify(fresh)))
  })

  it('审定表页派生行：未审 = 月份之和、审计调整取 D4-2 O（不双计）', () => {
    const remarks = buildCases()[0].remarks
    const allResponses = ref(new Map(Object.entries(remarks).map(([k, v]) => [k, { item_id: k, conclusion: null, remark: v }]))) as any
    const scope = effectScope()
    const api = scope.run(() => useD4Adjudication({ wpId: ref('wp'), projectId: ref('p'), allResponses, isReadonly: ref(true) }))!
    try {
      const main = api.sections.value.find((s) => s.sectionKey === 'main-revenue')!
      const row = main.rows.find((r) => r.label === '批发_纯销')!
      expect(row.currentUnadjusted).toBeCloseTo(100.5 * 12 + 3, 6)
      expect(row.currentAje).toBe(34)
      expect(row.currentAudited).toBeCloseTo(100.5 * 12 + 3 + 34, 6)
      expect(row.priorUnadjusted).toBe(900)
      expect(row.priorAje).toBe(-5)
      expect(api.mainCrossValidation.value).toBeNull()
    } finally {
      scope.stop()
    }
  })
})
