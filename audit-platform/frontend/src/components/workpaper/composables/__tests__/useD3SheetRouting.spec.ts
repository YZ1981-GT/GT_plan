import { describe, it, expect } from 'vitest'
import { resolveD3SheetCode } from '../useD3SheetRouting'
import { D3_SHEET_LABEL_MAP } from '../d3SheetLabels'

describe('resolveD3SheetCode', () => {
  it('D3 主入口', () => {
    expect(resolveD3SheetCode('D3')).toBe('D3')
    expect(resolveD3SheetCode('预收账款D3')).toBe('D3')
  })

  it('尾部编码优先', () => {
    expect(resolveD3SheetCode('预收账款审定表D3-1')).toBe('D3-1')
    expect(resolveD3SheetCode('预收账款明细表D3-2')).toBe('D3-2')
    expect(resolveD3SheetCode('预收账款审计程序表D3A')).toBe('D3A')
  })

  it('附注披露路由', () => {
    expect(resolveD3SheetCode('附注披露信息（上市公司）')).toBe('附注上市')
    expect(resolveD3SheetCode('附注披露信息（国企）')).toBe('附注国企')
  })

  it('附注国企默认名含「国有」也路由到附注国企（Q2 / G4）', () => {
    // 标签表默认名「附注披露信息（国有企业）」不含「国企」，路由必须认「国有」
    expect(resolveD3SheetCode('附注披露信息（国有企业）')).toBe('附注国企')
  })

  it('模糊关键字兜底', () => {
    expect(resolveD3SheetCode('账龄1年以上检查表')).toBe('D3-5')
    expect(resolveD3SheetCode('关联关系及交易检查表')).toBe('D3-6')
  })

  it('跳过页与目录、空名', () => {
    expect(resolveD3SheetCode('GT_Custom')).toBe('skip')
    expect(resolveD3SheetCode('底稿目录')).toBe('directory')
    expect(resolveD3SheetCode('')).toBe('D3')
  })
})

describe('D3_SHEET_LABEL_MAP — 键序与宿主集合（spec d3-formula-center-onboarding-pilot 任务 2.1）', () => {
  it('键与顺序钉死（不含 D3 主入口；键序即生成物表顺序）', () => {
    expect(Object.keys(D3_SHEET_LABEL_MAP)).toEqual([
      'D3A', 'D3-1', 'D3-2', 'D3-3', 'D3-4', 'D3-5', 'D3-6', 'D3-7',
      '附注上市', '附注国企',
    ])
    expect('D3' in D3_SHEET_LABEL_MAP).toBe(false)
  })

  it('往返性质：每个键的默认 sheet 名经路由回到自己的键（R1.3）', () => {
    for (const [key, label] of Object.entries(D3_SHEET_LABEL_MAP)) {
      expect(resolveD3SheetCode(label), `默认名 ${label} 应路由回 ${key}`).toBe(key)
    }
  })

  it('宿主 KNOWN_HTML_SHEETS 派生集合与原 12 项相等（G3：目录键是 directory）', () => {
    // 与 GtD3PrepaidAccounts.vue 的派生写法保持一致
    const derived = new Set(['directory', 'D3', ...Object.keys(D3_SHEET_LABEL_MAP)])
    const original = new Set([
      'directory', 'D3', 'D3A',
      'D3-1', 'D3-2', 'D3-3', 'D3-4', 'D3-5', 'D3-6', 'D3-7',
      '附注上市', '附注国企',
    ])
    expect(derived).toEqual(original)
  })
})