/**
 * D6 披露「按组合明细」损失率往返守卫（spec d6-disclosure-groups-push 任务 1）。
 *
 * 载入时 `lossRate` 乘 100（存储为分数、显示为百分数），保存必须除回 100：
 * 否则录入 5（%）→ 落库 5 → 重载 500。本用例把 `debouncedSave` 当作落库，
 * 再把落库的值喂回 `allResponses` 模拟页面重载，断言往返不变。
 */
import { describe, expect, it } from 'vitest'
import { nextTick, ref } from 'vue'
import { useD6Disclosure } from '../useD6Disclosure'
import type { ChecklistResponse } from '../useD6FormData'

const KEY = 'D6-note-listed-section4-groups'

function setup() {
  const allResponses = ref(new Map<string, ChecklistResponse>())
  const saved: string[] = []
  const d6 = useD6Disclosure({
    allResponses,
    crossSheet: {
      adjudicationForDisclosure: ref({}) as any,
      eclForDisclosure: ref({}) as any,
      impairmentChangesForDisclosure: ref({}) as any,
    },
    saveImmediate: async () => {},
    debouncedSave: (_k: string, patch: { remark?: string }) => { if (patch.remark) saved.push(patch.remark) },
    wpId: ref('wp-1'),
    projectId: ref('proj-1'),
  } as any)
  return { d6, allResponses, saved }
}

async function reload(allResponses: any, remark: string) {
  allResponses.value = new Map([[KEY, { item_id: KEY, conclusion: null, remark } as ChecklistResponse]])
  await nextTick()
}

describe('D6 组合明细损失率往返', () => {
  it('录入 5（%）→ 落库 → 重载仍显示 5，且落库的是分数 0.05', async () => {
    const { d6, allResponses, saved } = setup()
    d6.addGroup()
    d6.fillGroupAgingBands(0, ['1年以内'])
    const rowId = d6.groupedDetails.value[0].rows[0].rowId
    d6.updateGroupedCell(0, rowId, 'lossRate', 5)
    const last = saved[saved.length - 1]
    expect(JSON.parse(last)[0].rows[0].lossRate).toBeCloseTo(0.05, 10)
    await reload(allResponses, last)
    expect(d6.groupedDetails.value[0].rows[0].lossRate).toBeCloseTo(5, 10)
  })

  it('连续重载 3 次不放大', async () => {
    const { d6, allResponses, saved } = setup()
    d6.addGroup()
    d6.fillGroupAgingBands(0, ['1年以内'])
    d6.updateGroupedCell(0, d6.groupedDetails.value[0].rows[0].rowId, 'lossRate', 2.5)
    let remark = saved[saved.length - 1]
    for (let i = 0; i < 3; i++) {
      await reload(allResponses, remark)
      // 重载后随手再保存一次（例如改了别的格），不应改变损失率
      d6.updateGroupedCell(0, d6.groupedDetails.value[0].rows[0].rowId, 'balance', 100 + i)
      remark = saved[saved.length - 1]
    }
    await reload(allResponses, remark)
    expect(d6.groupedDetails.value[0].rows[0].lossRate).toBeCloseTo(2.5, 10)
  })

  it('上年损失率按录入值原样往返（页面口径为百分数、不做 ×100）', async () => {
    const { d6, allResponses, saved } = setup()
    d6.addGroup()
    d6.fillGroupAgingBands(0, ['1年以内'])
    d6.updateGroupedCell(0, d6.groupedDetails.value[0].rows[0].rowId, 'priorLossRate', 4)
    await reload(allResponses, saved[saved.length - 1])
    expect(d6.groupedDetails.value[0].rows[0].priorLossRate).toBeCloseTo(4, 10)
  })
})
