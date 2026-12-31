import { describe, expect, it } from 'vitest'
import { pickB60Tab } from '../b60InitialTab'

describe('B60 整册初始页签（spec trim-review-retro-improvements R1）', () => {
  const visible = ['B60', 'B60-1', 'B60-3']

  it('请求的页签可见才选中', () => {
    expect(pickB60Tab('B60-1', visible)).toBe('B60-1')
    expect(pickB60Tab(' B60-3 ', visible)).toBe('B60-3')
  })

  it('不可见、空、非字符串（路由数组参数）一律不选', () => {
    expect(pickB60Tab('B60A', visible)).toBeNull()
    expect(pickB60Tab('', visible)).toBeNull()
    expect(pickB60Tab(undefined, visible)).toBeNull()
    expect(pickB60Tab(['B60-1'], visible)).toBeNull()
  })
})
