import { describe, expect, it } from 'vitest'
import { buildWpDomainTree } from '../wpDomainTree'

const sheets = [
  { domain: 'wp', parent_wp_code: 'D2', sheet_code: 'D2-1', sheet_name: '审定表D2-1', addr_id: 'a1', cycle: 'D' },
  { domain: 'wp', parent_wp_code: 'D2', sheet_code: 'D2-2', sheet_name: '明细表D2-2', addr_id: 'a2', cycle: 'D' },
  { domain: 'wp', parent_wp_code: 'D2', sheet_code: 'D2', sheet_name: 'D2占位', addr_id: 'a3', cycle: 'D' },
]

describe('buildWpDomainTree', () => {
  it('按 cycle → parent → sheet 构建并过滤幻影占位', () => {
    const tree = buildWpDomainTree(sheets as any)
    expect(tree).toHaveLength(1)
    expect(tree[0].key).toBe('wp_cycle_d')
    expect(tree[0].children[0].key).toBe('wp_d2')
    expect(tree[0].children[0].children.map((c: any) => c._sheetCode)).toEqual(['D2-1', 'D2-2'])
  })

  it('空列表返回空数组', () => {
    expect(buildWpDomainTree([])).toEqual([])
  })
})
