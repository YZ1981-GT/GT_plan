/**
 * formulaCsvExport.spec.ts — CSV 序列化纯函数（spec formula-ux-improvement-batch R4）。
 * 逗号/引号/换行转义、BOM、空数组 3 例。
 */
import { describe, expect, it } from 'vitest'
import { rowsToCsv } from '../formulaCsvExport'

describe('rowsToCsv', () => {
  it('逗号、引号、换行转义', () => {
    const rows = [
      {
        row_code: 'A,B',
        row_name: '含"引号"',
        formula: "第一行\n第二行",
        formula_category: 'auto_calc',
        formula_source: 'src',
        computed: '100.00',
      },
    ]
    const csv = rowsToCsv(rows)
    // BOM 开头
    expect(csv.charCodeAt(0)).toBe(0xFEFF)
    const body = csv.slice(1) // 去掉 BOM
    const lines = body.split('\r\n')
    expect(lines).toHaveLength(2) // header + 1 row
    // 含逗号的字段被引号包裹
    expect(lines[1]).toContain('"A,B"')
    // 含引号的字段引号翻倍
    expect(lines[1]).toContain('"含""引号"""')
    // 含换行的字段被引号包裹
    expect(lines[1]).toContain('"第一行\n第二行"')
  })

  it('BOM 前缀（\\uFEFF）', () => {
    const csv = rowsToCsv([{ row_code: 'X' }])
    expect(csv[0]).toBe('\uFEFF')
  })

  it('空数组只有 header 行', () => {
    const csv = rowsToCsv([])
    expect(csv.charCodeAt(0)).toBe(0xFEFF)
    const body = csv.slice(1)
    const lines = body.split('\r\n')
    expect(lines).toHaveLength(1)
    expect(lines[0]).toBe('行次,项目,公式,分类,来源,计算值')
  })
})