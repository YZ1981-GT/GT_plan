import { describe, expect, it } from 'vitest'
import { filterNodes, nextKeyIn, searchKey, type WbNode } from '../workbenchTree'

const n = (key: string, kind: WbNode['kind'], label: string, ancestors: string[] = []): WbNode =>
  ({ key, kind, level: ancestors.length, label, ancestors, selectable: kind === 'table' || kind === 'row' })

const tree: WbNode[] = [
  n('s', 'subject', '应收账款'),
  n('h1', 'heading', '（1）按账龄披露应收账款', ['s']),
  n('t1', 'table', '甲公司 · （1）按账龄披露应收账款', ['s', 'h1']),
  n('r1', 'row', '1年以内（含1年）', ['s', 'h1', 't1']),
  n('r2', 'row', '1至2年', ['s', 'h1', 't1']),
  n('h3', 'heading', '（3）本期计提、收回或转回的坏账准备情况', ['s']),
  n('h3a', 'heading', '收回或转回的坏账准备', ['s', 'h3']),
  n('t3', 'table', '甲公司 · 收回或转回的坏账准备', ['s', 'h3', 'h3a']),
  n('r3', 'row', '合计', ['s', 'h3', 'h3a', 't3']),
]

describe('工作台筛选', () => {
  it('搜行名：保留命中行与全部祖先，不带同表其他行', () => {
    expect(filterNodes(tree, '1至2').map((x) => x.key)).toEqual(['s', 'h1', 't1', 'r2'])
  })

  it('搜表名 / 标题：命中节点整棵子树可见；全半角与空白不敏感', () => {
    expect(filterNodes(tree, '收回 或转回').map((x) => x.key)).toEqual(['s', 'h3', 'h3a', 't3', 'r3'])
    expect(searchKey('（１）Ａ　b')).toBe('(1)ab')
  })

  it('只看未对应：按给定集合过滤并保留祖先；与搜索词同时生效', () => {
    const pending = new Set(['r2', 'r3'])
    expect(filterNodes(tree, '', pending).map((x) => x.key)).toEqual(['s', 'h1', 't1', 'r2', 'h3', 'h3a', 't3', 'r3'])
    expect(filterNodes(tree, '合计', pending).map((x) => x.key)).toEqual(['s', 'h3', 'h3a', 't3', 'r3'])
  })

  it('无筛选原样返回', () => {
    expect(filterNodes(tree, '  ')).toBe(tree)
  })

  it('下一个未对应：按树序往后找，到尾回绕；没有返回 null', () => {
    const pending = new Set(['r1', 'r3'])
    expect(nextKeyIn(tree, pending, null)).toBe('r1')
    expect(nextKeyIn(tree, pending, 'r1')).toBe('r3')
    expect(nextKeyIn(tree, pending, 'r3')).toBe('r1')
    expect(nextKeyIn(tree, new Set(), 'r1')).toBeNull()
  })
})
