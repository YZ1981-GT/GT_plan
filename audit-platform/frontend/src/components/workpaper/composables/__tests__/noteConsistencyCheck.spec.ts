/**
 * 附注合计校对读底稿同步写入的子表（noteConsistencyCheck.ts）。
 *
 * 原先只读 `_tables` / 顶层 `rows`，而底稿同步的章节 `_tables` 只是模板骨架 ⇒ D2「校对附注」恒报「暂无可比对的合计行」。
 * 判据：①给了表与列先读 `sub_table_data[表]` 最后一个合计行的该列 ②没有该表退回旧读法 ③一致 / 不一致 / 缺表三态。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const h = vi.hoisted(() => ({ detail: vi.fn() }))
vi.mock('@/services/auditPlatformApi', () => ({ getDisclosureNoteDetail: h.detail }))

import { checkNoteConsistencyGeneric, pickNoteTotal } from '../noteConsistencyCheck'

const TABLE = '（2）按坏账准备计提方法分类披露应收账款'
const SYNCED = {
  table_data: {
    _tables: [{ name: TABLE, rows: [] }],
    sub_table_data: {
      [TABLE]: [
        { label: '按单项计提坏账准备', book_amount: 40 },
        { label: '小 计', is_total: true, row_type: 'subtotal', book_amount: 90 },
        { label: '合 计', is_total: true, book_amount: 100, provision: 7 },
      ],
      '（1）按账龄披露应收账款': [{ label: '合计', is_total: true, end_amount: 5 }],
    },
  },
}
const TARGET = { table: TABLE, field: 'book_amount' }

describe('pickNoteTotal', () => {
  it('读同步子表最后一个合计行的指定列', () => {
    expect(pickNoteTotal(SYNCED, TARGET)).toBe(100)
    expect(pickNoteTotal(SYNCED, { table: TABLE, field: 'provision' })).toBe(7)
    expect(pickNoteTotal(SYNCED, { table: TABLE, field: 'nope' })).toBeNull()
  })

  it('没有该子表退回旧读法（手工附注 _tables）', () => {
    const legacy = { table_data: { _tables: [{ rows: [{ label: '合计', values: [0, 12] }] }] } }
    expect(pickNoteTotal(legacy, TARGET)).toBe(12)
    expect(pickNoteTotal(SYNCED)).toBeNull()
  })
})

describe('checkNoteConsistencyGeneric', () => {
  beforeEach(() => { h.detail.mockReset() })

  it('一致 / 不一致 / 缺合计三态，年度为空不读附注', async () => {
    h.detail.mockResolvedValue(SYNCED)
    expect((await checkNoteConsistencyGeneric('p', 2025, '八、5', 100.004, true, TARGET)).status).toBe('ok')
    const diff = await checkNoteConsistencyGeneric('p', 2025, '八、5', 90, true, TARGET)
    expect(diff.status).toBe('diff')
    expect(diff.message).toContain('10.00')
    h.detail.mockResolvedValue({ table_data: { sub_table_data: {} } })
    expect((await checkNoteConsistencyGeneric('p', 2025, '八、5', 1, true, TARGET)).status).toBe('missing')
    h.detail.mockClear()
    expect((await checkNoteConsistencyGeneric('p', null, '八、5', 1, true, TARGET)).status).toBe('error')
    expect(h.detail).not.toHaveBeenCalled()
  })
})
