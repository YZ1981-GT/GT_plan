import { describe, expect, it } from 'vitest'
import { isEmptyAmount, pruneEmptyDefaultRows } from '../disclosureDynamicRows'

describe('isEmptyAmount', () => {
  it.each([null, undefined, '', ' ', 0, '0', '0.00', '1,0x', Number.NaN])('%s 视为无内容', (v) => {
    expect(isEmptyAmount(v)).toBe(true)
  })
  it.each([1, -0.01, '1,234.5', '-3'])('%s 有内容', (v) => {
    expect(isEmptyAmount(v)).toBe(false)
  })
})

describe('pruneEmptyDefaultRows', () => {
  const rows = [
    { label: '增值税', end: 10, prior: null },
    { label: '消费税', end: 0, prior: null },
    { label: '房产税', end: null, prior: -2 },
    { label: '用户行', end: null, prior: null, keepMe: true },
    { label: '合计', end: 8, prior: -2, is_total: true },
    { label: '空合计', end: null, prior: null, is_total: true },
  ]

  it('只去掉金额全空 / 全零的行，合计行与 keep 行保留，顺序不变', () => {
    const out = pruneEmptyDefaultRows(rows, ['end', 'prior'], { keep: (r) => r.keepMe === true })
    expect(out.map((r) => r.label)).toEqual(['增值税', '房产税', '用户行', '合计', '空合计'])
  })

  it('不改入参', () => {
    const copy = JSON.parse(JSON.stringify(rows))
    pruneEmptyDefaultRows(rows, ['end', 'prior'])
    expect(rows).toEqual(copy)
  })

  it('只看声明的金额列：其他列有值不算', () => {
    expect(pruneEmptyDefaultRows([{ label: 'x', note: '说明', end: 0 }], ['end'])).toEqual([])
  })
})
