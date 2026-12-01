import { describe, expect, it } from 'vitest'
import type { ConsolTreeNode } from '@/services/consolidationApi'
import { resolveRefreshedConsolNode } from '../composables/consolNodeRefresh'

function node(key: string, label: string, children: ConsolTreeNode[] = []): ConsolTreeNode {
  return {
    node_key: key,
    display_name: label,
    company_code: key,
    company_name: label,
    kind: 'aggregate',
    role: 'consol',
    children,
  } as ConsolTreeNode
}

describe('resolveRefreshedConsolNode', () => {
  it('同 key 仍存在时返回新树里的 fresh 对象', () => {
    const old = node('child', '旧名称')
    const fresh = node('child', '新名称')
    const root = node('root', '集团', [fresh])

    const resolved = resolveRefreshedConsolNode(root, old.node_key)
    expect(resolved).toBe(fresh)
    expect(resolved?.display_name).toBe('新名称')
  })

  it('当前节点已删除、旧键为空或占位时统一回到新根', () => {
    const root = node('fresh-root', '新集团')
    expect(resolveRefreshedConsolNode(root, 'deleted')).toBe(root)
    expect(resolveRefreshedConsolNode(root, '')).toBe(root)
    expect(resolveRefreshedConsolNode(root, 'root:consol')).toBe(root)
  })

  it('空树返回 null，不保留旧节点', () => {
    expect(resolveRefreshedConsolNode(null, 'old')).toBeNull()
  })
})
