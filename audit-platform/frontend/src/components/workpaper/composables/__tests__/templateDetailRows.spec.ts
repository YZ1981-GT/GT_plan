/**
 * M3-2 / M5-2 / M7-2 固定行明细表的还原（templateDetailRows）。
 *
 * 三张表此前只保存不回显：刷新后页面是空行，下一次编辑会把空行写回覆盖已存数据。
 * 还原按数字行序（row-10 在 row-2 之后）、缺行补空行、行标签以模板为准。
 */
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

import {
  createTemplateEmptyRows,
  restoreTemplateDetailRows,
  templateDetailSheet,
  type TemplateDetailItem,
} from '../templateDetailRows'
import { useM3Detail, type M3DetailRow } from '../useM3Detail'
import { useM5Detail } from '../useM5Detail'
import { useM7Detail } from '../useM7Detail'

function items(entries: Array<[string, string | null]>): Array<[string, TemplateDetailItem]> {
  return entries.map(([itemId, remark]) => [itemId, { remark, conclusion: null }])
}

describe('固定行明细表还原', () => {
  it('M5：乱序条目按数字行序回位，缺行补空行，行标签以模板为准', () => {
    const sheet = templateDetailSheet('M5')
    const rows = restoreTemplateDetailRows(sheet, items([
      ['M5-2-row-2-data', JSON.stringify({ key: 'k2', itemName: '被改掉', increaseAmount: 200 })],
      ['M5-2-row-10-data', JSON.stringify({ key: 'k10', itemName: '超出模板的行', increaseAmount: 999 })],
      ['M5-2-row-1-data', JSON.stringify({ key: 'k1', itemName: '法定盈余公积', priorOpening: 100 })],
      ['M5-2-row-4-data', JSON.stringify({ key: 'k4', itemName: '其他', decreaseAmount: 40 })],
    ]))

    expect(rows).toHaveLength(sheet.rowLabels.length)
    expect(rows.map(row => row.itemName)).toEqual(sheet.rowLabels)
    expect(rows[0]).toMatchObject({ key: 'k1', priorOpening: 100 })
    expect(rows[1]).toMatchObject({ key: 'k2', increaseAmount: 200 })
    expect(rows[2]).toMatchObject({ key: 'm5-fixed-2', increaseAmount: 0 })  // 第 3 行没有存过
    expect(rows[3]).toMatchObject({ key: 'k4', decreaseAmount: 40 })
  })

  it('M3：留白行保留用户填的名称，有标签的行写死模板标签', () => {
    const sheet = templateDetailSheet('M3')
    const blankIndex = sheet.rowLabels.findIndex(label => label === '')
    expect(blankIndex).toBeGreaterThan(0)

    const rows = restoreTemplateDetailRows(sheet, items([
      ['M3-M3-2-row-1-data', JSON.stringify({ key: 'k1', category: '用户改的标签', priorOpening: 50 })],
      [`M3-M3-2-row-${blankIndex + 1}-data`, JSON.stringify({ key: 'kb', category: '自填类别', currentIncrease: 7 })],
    ]))

    expect(rows[0].category).toBe(sheet.rowLabels[0])
    expect(rows[blankIndex]).toMatchObject({ key: 'kb', category: '自填类别', currentIncrease: 7 })
  })

  it('M7：坏 JSON 与空条目不回显，其余行按位还原', () => {
    const sheet = templateDetailSheet('M7')
    const rows = restoreTemplateDetailRows(sheet, items([
      ['M7-2-row-1-data', '{坏'],
      ['M7-2-row-2-data', ''],
      ['M7-2-row-3-data', JSON.stringify({ key: 'k3', projectName: '其他（请注明）', currentIncrease: 30 })],
    ]))

    expect(rows[0]).toMatchObject({ key: 'm7-fixed-0', currentIncrease: 0 })
    expect(rows[1]).toMatchObject({ key: 'm7-fixed-1' })
    expect(rows[2]).toMatchObject({ key: 'k3', currentIncrease: 30 })
  })

  it('空行的字段类型与建空行一致（金额 0、文本空串）', () => {
    const sheet = templateDetailSheet('M7')
    const [empty] = createTemplateEmptyRows(sheet)
    const [restored] = restoreTemplateDetailRows(sheet, [])
    expect(restored).toEqual(empty)
  })
})

function setup(entry: 'M3' | 'M5' | 'M7', useDetail: typeof useM3Detail, entries: Array<[string, string]>) {
  const allResponses = ref(new Map(entries.map(([itemId, remark]) => [itemId, { item_id: itemId, remark, conclusion: null }])))
  const saves: Array<[string, { remark?: string }]> = []
  const debouncedSave = vi.fn((itemId: string, data: { remark?: string }) => { saves.push([itemId, data]) })
  const detailRows = ref<M3DetailRow[]>([])
  const detail = useDetail({ debouncedSave, allResponses } as any, detailRows)
  detail.restoreRows()
  return { detail, detailRows, saves }
}

describe('composable 接入', () => {
  it('M3：还原后编辑只写改动行，条目键从 1 起', () => {
    const { detail, detailRows, saves } = setup('M3', useM3Detail, [
      ['M3-M3-2-row-1-data', JSON.stringify({ key: 'k1', category: '减资回购股份', priorOpening: 100 })],
    ])
    expect(detailRows.value[0]).toMatchObject({ key: 'k1', priorOpening: 100 })

    detail.updateRow(0, 'priorOpening', 110)
    expect(saves).toHaveLength(1)
    expect(saves[0][0]).toBe('M3-M3-2-row-1-data')
    expect(JSON.parse(saves[0][1].remark as string)).toMatchObject({ key: 'k1', priorOpening: 110 })
  })

  it('M5：还原后保存全部行按 1..N 写回', () => {
    const { detail, saves } = setup('M5', useM5Detail as unknown as typeof useM3Detail, [
      ['M5-2-row-1-data', JSON.stringify({ key: 'k1', itemName: '法定盈余公积', increaseAmount: 5 })],
    ])
    detail.saveAll()
    expect(saves.map(([id]) => id)).toEqual(['M5-2-row-1-data', 'M5-2-row-2-data', 'M5-2-row-3-data', 'M5-2-row-4-data'])
    expect(JSON.parse(saves[0][1].remark as string)).toMatchObject({ key: 'k1', increaseAmount: 5 })
  })

  it('M7：第 7 行的条目键是 row-7', () => {
    const { detail, detailRows, saves } = setup('M7', useM7Detail as unknown as typeof useM3Detail, [])
    expect(detailRows.value).toHaveLength(7)
    detail.updateRow(6, 'currentIncrease', 70)
    expect(saves[0][0]).toBe('M7-2-row-7-data')
  })
})
