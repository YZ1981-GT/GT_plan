import { describe, expect, it } from 'vitest'
import { matchesSheetIdentity, matchesWpExtractionSheet, normalizeWpCode, normalizeWpSheetCode, resolveCurrentWpSheet } from '../wpSheetResolve'

const sheets = [
  { domain: 'wp', parent_wp_code: 'D2', sheet_code: 'D2-1', sheet_name: '审定表D2-1' },
  { domain: 'wp', parent_wp_code: 'D0', sheet_code: 'D0-2', sheet_name: '核实被函证单位信息D0-2' },
]

describe('wpSheetResolve', () => {
  it('编码归一小写并统一破折号/下划线', () => {
    expect(normalizeWpCode(' D2_1—x ')).toBe('d2-1-x')
  })

  it('sheet 身份匹配名称、编码与别名', () => {
    expect(matchesSheetIdentity({ sheet_code: 'D2-1' }, 'd2-1')).toBe(true)
    expect(matchesSheetIdentity({ sheet_name: '审定表D2-1' }, '审定表D2-1')).toBe(true)
    expect(matchesSheetIdentity({ sheet_name_aliases: ['别名页'] }, '别名页')).toBe(true)
    expect(matchesSheetIdentity({ sheet_code: 'D2-10' }, 'D2-1')).toBe(false)
  })

  it('优先宿主自有页，其次宿主册内共享页', () => {
    expect(resolveCurrentWpSheet(sheets, 'D2', '审定表D2-1', new Set())?.sheet_code).toBe('D2-1')
    expect(resolveCurrentWpSheet(sheets, 'D2', '核实被函证单位信息D0-2', new Set())).toBeNull()
    expect(resolveCurrentWpSheet(sheets, 'D2', '核实被函证单位信息D0-2', new Set(['d0-2']))?.sheet_code).toBe('D0-2')
  })

  it('sheet 名归一与抽取行归属匹配（边界锚定，禁子串串页）', () => {
    expect(normalizeWpSheetCode('E1_1', 'E1')).toBe('e1-1')
    expect(matchesWpExtractionSheet({}, '', 'D2')).toBe(true)
    expect(matchesWpExtractionSheet({ sheet_name: '审定表D2-1' }, 'D2-1', 'D2')).toBe(true)
    expect(matchesWpExtractionSheet({ anchor: 'D6-1-tb-amount' }, 'D6-1', 'D6')).toBe(true)
    expect(matchesWpExtractionSheet({ anchor: 'D6-10-tb-amount' }, 'D6-1', 'D6')).toBe(false)
  })
})
