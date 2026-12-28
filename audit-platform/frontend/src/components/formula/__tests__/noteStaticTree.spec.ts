import { describe, expect, it } from 'vitest'
import { STATIC_NOTE_TREE } from '../noteStaticTree'

describe('STATIC_NOTE_TREE', () => {
  it('静态降级树非空且章节 key 唯一', () => {
    expect(STATIC_NOTE_TREE.length).toBeGreaterThan(5)
    const keys = STATIC_NOTE_TREE.map(g => g.key)
    expect(new Set(keys).size).toBe(keys.length)
    expect(STATIC_NOTE_TREE.every(g => Array.isArray(g.children) && g.children.length > 0)).toBe(true)
  })
})
