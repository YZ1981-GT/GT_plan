import type { ConsolTreeNode } from '@/services/consolidationApi'
import { findNodeByKey } from '@/components/consolidation/composables/consolTreeView'

/**
 * 企业树刷新后解析当前节点。
 *
 * 同一 node_key 仍存在时必须采用新树里的 fresh 对象；节点已删除或旧键为空时
 * 原子回到新根。树为空时返回 null，由父页提交空态。
 */
export function resolveRefreshedConsolNode(
  root: ConsolTreeNode | null | undefined,
  previousNodeKey: string | null | undefined,
): ConsolTreeNode | null {
  if (!root) return null
  const key = String(previousNodeKey || '').trim()
  return (key ? findNodeByKey(root, key) : null) || root
}
