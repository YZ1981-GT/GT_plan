/**
 * M10-2 明细单一存储形态（spec writer-bulk-m10-review-followups R4 / 任务 12~13）。
 *
 * 还原规则读后端测试同用的样例 backend/tests/fixtures/m10_detail_rows_cases.json，
 * 后端 tests/services/test_m10_detail_rows.py 对同一份样例断言 restore_rows；任一侧改规则另一侧必红。
 */
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

vi.mock('element-plus', () => ({ ElMessageBox: { prompt: vi.fn() } }))

import {
  M10_DETAIL_STORED_FIELDS,
  restoreM10DetailRows,
  toStoredM10DetailRow,
  useM10Detail,
  type M10DetailRow,
  type M10StoredDetailItem,
} from '../useM10Detail'

// __tests__ → composables → workpaper → components → src → frontend → audit-platform → 仓库根
const CASES_PATH = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '../../../../../../../backend/tests/fixtures/m10_detail_rows_cases.json',
)
const FIXTURE = JSON.parse(readFileSync(CASES_PATH, 'utf-8')) as {
  stored_fields: string[]
  cases: Array<{ name: string; items: Array<[string, string | null, string | null]>; expected_rows: Record<string, unknown>[] }>
}

function toItems(items: Array<[string, string | null, string | null]>): Array<[string, M10StoredDetailItem]> {
  return items.map(([itemId, remark, conclusion]) => [itemId, { remark, conclusion }])
}

describe('M10-2 落库形态与后端一致', () => {
  it('落库键清单与样例 stored_fields 逐项相同', () => {
    expect([...M10_DETAIL_STORED_FIELDS]).toEqual(FIXTURE.stored_fields)
  })

  it.each(FIXTURE.cases.map(c => [c.name, c] as const))('%s', (_name, testCase) => {
    const { rows } = restoreM10DetailRows(toItems(testCase.items))
    expect(rows.map(toStoredM10DetailRow)).toEqual(testCase.expected_rows)
  })

  it('只回显出来的旧导入条目进入待改写清单', () => {
    const { legacyItemIds } = restoreM10DetailRows(toItems([
      ['M10-2-row-0002', null, '{"instrument_name":"乙"}'],
      ['M10-2-row-0001', null, '{"instrument_name":"甲"}'],
      ['M10-2-row-0003', null, '{坏'],
      ['M10-2-row-1-data', '{"key":"p1","instrumentName":"甲改"}', null],
    ]))
    expect(legacyItemIds).toEqual(['M10-2-row-0001', 'M10-2-row-0002'])
  })
})

function setup(entries: Array<[string, string | null, string | null]>) {
  const allResponses = ref(new Map<string, { item_id: string; remark: string | null; conclusion: string | null }>(
    entries.map(([itemId, remark, conclusion]) => [itemId, { item_id: itemId, remark, conclusion }]),
  ))
  const saves: Array<[string, { remark?: string | null; conclusion?: string | null }]> = []
  const debouncedSave = vi.fn((itemId: string, data: { remark?: string | null; conclusion?: string | null }) => {
    saves.push([itemId, data])
    const existing = allResponses.value.get(itemId) ?? { item_id: itemId, remark: null, conclusion: null }
    allResponses.value.set(itemId, { ...existing, ...data })
  })
  const detailRows = ref<M10DetailRow[]>([])
  const detail = useM10Detail({ debouncedSave, allResponses } as any, detailRows)
  detail.restoreRows()
  return { detail, detailRows, saves }
}

const page = (position: number, name: string) =>
  [`M10-2-row-${position}-data`, JSON.stringify({ key: `k${position}`, instrumentName: name }), null] as [string, string, null]

describe('useM10Detail 保存', () => {
  it('删行后逐行前移写回，并清空原末行条目', () => {
    const { detail, detailRows, saves } = setup([page(1, '甲'), page(2, '乙'), page(3, '丙')])
    expect(detailRows.value.map(r => r.instrumentName)).toEqual(['甲', '乙', '丙'])

    detail.removeRow(0)

    expect(saves.map(([id]) => id)).toEqual(['M10-2-row-1-data', 'M10-2-row-2-data', 'M10-2-row-3-data'])
    expect(JSON.parse(saves[0][1].remark as string).instrumentName).toBe('乙')
    expect(JSON.parse(saves[1][1].remark as string).instrumentName).toBe('丙')
    expect(saves[2][1]).toEqual({ remark: '', conclusion: '' })
  })

  it('回显旧导入形态后的第一次保存整体改写成页面形态并清空旧条目', () => {
    const { detail, saves } = setup([
      ['M10-2-row-0001', null, '{"instrument_name":"旧甲","period_begin":1}'],
      ['M10-2-row-0002', null, '{"instrument_name":"旧乙","period_begin":2}'],
    ])

    detail.updateRow(1, 'beginning', 20)
    expect(saves.map(([id]) => id)).toEqual([
      'M10-2-row-1-data', 'M10-2-row-2-data', 'M10-2-row-0001', 'M10-2-row-0002',
    ])
    const written = saves.slice(0, 2).map(([, data]) => JSON.parse(data.remark as string))
    expect(written.map(row => [row.instrumentName, row.beginning])).toEqual([['旧甲', 1], ['旧乙', 20]])
    expect(Object.keys(written[0])).toEqual([...M10_DETAIL_STORED_FIELDS])
    expect(saves.slice(2).map(([, data]) => data)).toEqual([
      { remark: '', conclusion: '' }, { remark: '', conclusion: '' },
    ])

    saves.length = 0
    detail.updateRow(0, 'beginning', 10)
    expect(saves.map(([id]) => id)).toEqual(['M10-2-row-1-data'])  // 已改写过，之后只写改动行
  })

  it('行序连续时按数字行序回显，逐行保存只写改动行', () => {
    // 接口按 item_id 字符串排序返回：row-1、row-10、row-2 …
    const names = ['一', '二', '三', '四', '五', '六', '七', '八', '九', '十']
    const entries = names.map((name, index) => page(index + 1, name))
    const { detail, detailRows, saves } = setup([entries[0], entries[9], ...entries.slice(1, 9)])
    expect(detailRows.value.map(r => r.instrumentName)).toEqual(names)

    detail.updateRow(9, 'remark', '第十行')
    expect(saves).toHaveLength(1)
    expect(saves[0][0]).toBe('M10-2-row-10-data')
    expect(JSON.parse(saves[0][1].remark as string)).toMatchObject({ key: 'k10', instrumentName: '十', remark: '第十行' })
  })

  it('行序不连续时第一次保存整体改写成第 1..N 行并清空多出的条目', () => {
    const { detail, detailRows, saves } = setup([page(1, '甲'), page(10, '癸'), page(2, '乙')])
    expect(detailRows.value.map(r => r.instrumentName)).toEqual(['甲', '乙', '癸'])

    detail.updateRow(2, 'remark', '第三行')
    expect(saves.map(([id]) => id)).toEqual(['M10-2-row-1-data', 'M10-2-row-2-data', 'M10-2-row-3-data', 'M10-2-row-10-data'])
    expect(JSON.parse(saves[2][1].remark as string)).toMatchObject({ key: 'k10', instrumentName: '癸', remark: '第三行' })
    expect(saves[3][1]).toEqual({ remark: '', conclusion: '' })
  })
})
