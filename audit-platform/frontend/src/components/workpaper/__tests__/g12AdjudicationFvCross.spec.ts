/**
 * G12-1 审定表「G12-2 与 G12-4 公允价值测试不一致」提示的取数口径。
 *
 * G12-2 行模型改成净敞口明细（item / indexRef / instrumentFvCumulative / purchasePortion）后，
 * G12-2、G12-4 两页都先经 `mapG12HedgeDetailForFvCross` 换成 `hedgeRelationId` 形态再比对；
 * G12-1 却把原始行直接交给 `findG12FvCrossMismatches` ⇒ 行上没有 `hedgeRelationId`，
 * 每行都被跳过，G12-1 页上的这条提示永远不出现。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { findG12FvCrossMismatches } from '../composables/useG12CrossValidate'
import { mapG12HedgeDetailForFvCross, type G12HedgeDetailRow } from '../composables/useG12HedgeDetail'
import type { ChecklistResponse } from '../composables/useF1FormData'

function hedgeRow(over: Partial<G12HedgeDetailRow>): G12HedgeDetailRow {
  return {
    rowId: 'r1',
    seq: 1,
    item: '外币净头寸',
    netPosition: '',
    hedgingInstrument: '远期合约',
    rowKind: 'fv_allocation',
    instrumentFvCumulative: 0,
    salesPortion: 0,
    purchasePortion: 0,
    fvCheck: true,
    hedgeAdjAmortization: 0,
    netHedgePnl: 0,
    indexRef: '',
    remark: '',
    ...over,
  }
}

describe('G12-1 FV 交叉核对', () => {
  it('G12-2 明细行经映射后能与 G12-4 比出差异', () => {
    const rows = [hedgeRow({ indexRef: 'HR-1', instrumentFvCumulative: 100, purchasePortion: -80 })]
    const allResponses = new Map<string, ChecklistResponse>([
      ['G12-fv-test-rows', {
        item_id: 'G12-fv-test-rows',
        conclusion: null,
        remark: JSON.stringify([{ hedgeRelationId: 'HR-1', instrumentFVChange: 50, itemFVChange: 80 }]),
      }],
    ])
    const mismatches = findG12FvCrossMismatches(mapG12HedgeDetailForFvCross(rows), allResponses)
    expect(mismatches).toHaveLength(1)
    expect(mismatches[0]).toMatchObject({ hedgeRelationId: 'HR-1', field: 'instrumentFVChange', variance: 50 })
  })

  it('G12TabAdjudication 与 G12-2/G12-4 页同口径：先映射再比对', () => {
    const src = readFileSync(resolve(__dirname, '../g12-net-hedge-gains/core/G12TabAdjudication.vue'), 'utf-8')
    expect(src).toContain('findG12FvCrossMismatches(mapG12HedgeDetailForFvCross(adj.hedge.rows.value), props.allResponses)')
    expect(src).not.toMatch(/findG12FvCrossMismatches\(adj\.hedge\.rows\.value/)
  })
})
