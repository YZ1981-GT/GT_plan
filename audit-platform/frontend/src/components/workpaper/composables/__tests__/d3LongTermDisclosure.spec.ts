/**
 * D3 附注「账龄超过1年的重要预收账款」按源模板取 D3-5（d3LongTermDisclosure.ts）。
 *
 * 判据：①D3-5 有行 ⇒ 两版披露只列 D3-5 的行（单位 / 期末余额 / 未结转原因），不再把 D3-2 全部超 1 年客户列进来
 * ②D3-5 没填 ⇒ 回退 D3-2 派生行，原因留空，低于 1 分的超 1 年账龄（浮点尾差）不列 ③手工行照旧追加在后。
 */
import { describe, expect, it } from 'vitest'
import { effectScope, ref } from 'vue'

import { buildD3LongTermDisclosureRows, parseD3LongTermSheetRows } from '../d3LongTermDisclosure'
import { useD3CrossSheet } from '../useD3CrossSheet'
import { useD3DisclosureListed } from '../useD3DisclosureListed'
import { useD3DisclosureSoe } from '../useD3DisclosureSoe'
import { PRESET_SEGMENTS } from '@/composables/useAgingConfig'
import type { ChecklistResponse } from '../useD3FormData'

const J = JSON.stringify
const DETAIL = {
  item_id: 'D3-det-rows', conclusion: null, remark: J([
    { rowId: 'r1', customerName: '甲公司', endAudited: 500, agingAudited: { within1: 400, y1to2: 100 } },
    { rowId: 'r2', customerName: '乙公司', endAudited: 80, agingAudited: { within1: 80 } },
    { rowId: 'r3', customerName: '丙公司', endAudited: 9, agingAudited: { within1: 8.999999999, y1to2: 0.000000001 } },
  ]),
}
const D35 = {
  item_id: 'D3-lt-rows', conclusion: null, remark: J([
    { rowId: 'a', customerName: '甲公司', endBalance: 100, reason: '工程未完工' },
    { rowId: 'b', customerName: '  ', endBalance: 7 },
  ]),
}
const MANUAL = { item_id: 'D3-note-soe-section2-rows', conclusion: null,
  remark: J([{ rowId: 's1', label: '丁公司', endAmount: 30, priorAmount: 0, reason: '诉讼中' }]) }

function section2(items: Array<{ item_id: string; remark: string; conclusion: null }>, variant: 'soe' | 'listed') {
  const scope = effectScope(true)
  const rows = scope.run(() => {
    const allResponses = ref(new Map(items.map((r) => [r.item_id, r as ChecklistResponse])))
    const options = {
      allResponses, wpId: ref('wp'), projectId: ref('p'), saveImmediate: async () => {}, debouncedSave: () => {},
      crossSheet: useD3CrossSheet({ allResponses, segments: ref(PRESET_SEGMENTS.THREE_YEAR) }),
      isReadonly: ref(false), applicableStandards: ref([variant === 'soe' ? 'soe_standalone' : 'listed_standalone']),
    }
    const c = variant === 'soe' ? useD3DisclosureSoe(options) : useD3DisclosureListed(options)
    return c.section2Rows.value.map((r) => [r.label, r.endAmount, r.reason ?? '', r.rowId.startsWith('cs-')])
  })!
  scope.stop()
  return rows
}

describe('D3 超 1 年重要预收', () => {
  it('D3-5 有行：两版都只列 D3-5（不列 D3-2 全部超 1 年客户），取数行只读', () => {
    for (const variant of ['soe', 'listed'] as const) {
      expect(section2([DETAIL, D35], variant)).toEqual([['甲公司', 100, '工程未完工', true]])
    }
    expect(section2([DETAIL, D35, MANUAL], 'soe')).toEqual([['甲公司', 100, '工程未完工', true], ['丁公司', 30, '诉讼中', false]])
  })

  it('D3-5 没填：回退 D3-2 派生，原因留空，浮点尾差的超 1 年不列', () => {
    expect(section2([DETAIL], 'soe')).toEqual([['甲公司', 500, '', true]])
  })

  it('解析：丢掉空单位行、非数组 / 坏 JSON 返回空', () => {
    expect(parseD3LongTermSheetRows(D35.remark)).toEqual([{ customerName: '甲公司', endBalance: 100, reason: '工程未完工' }])
    expect(parseD3LongTermSheetRows('{')).toEqual([])
    expect(parseD3LongTermSheetRows('{"a":1}')).toEqual([])
    expect(buildD3LongTermDisclosureRows({ sheetRows: [], crossRows: [{ customerName: '甲', endAudited: 5 }], dynamicRows: [] })
      .map((r) => r.source)).toEqual(['d3-2'])
  })
})
