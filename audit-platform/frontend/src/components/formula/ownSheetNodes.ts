/**
 * ownSheetNodes.ts — 公式管理中心左树的「独立节点」（后端声明、坐标目录里没有的表）
 *
 * 背景：左树底稿页节点来自 ACNR sheet 目录；有的表（D2「截止测试」）是宿主页面自带页签、不在
 * ACNR 目录里，但后端把它的公式单独成一个节点（`SubjectSpec.own_node_sheets`）。
 * `GET /api/workpapers/{wpId}/formulas` 在有这类条目时返回：
 *   - `own_nodes: [{ sheet_code, label }]`（按后端登记顺序）
 *   - `own_node_current`（请求带 `sheet_name` 且经科目页签解析落到某个独立节点时）
 * 前端只认这里的声明建节点、定位，不写死任何表名。
 *
 * 顺序：后端把其余非编码表（附注）都归到审定表节点，不单独成节点 ⇒ 左树里独立节点追加在
 * 宿主底稿的编码表之后即与后端全册顺序（编码表 → 独立节点 → 附注）一致。
 */

/** 后端声明的独立节点。 */
export interface OwnSheetNode {
  /** 节点编码 = surfaced 条目 `sheet_codes` 里的值（右栏按它精确过滤）。 */
  sheetCode: string
  /** 显示名（中文页签名）。 */
  label: string
}

/** 读 `GET /formulas` 响应里的 `own_nodes`；字段缺失 / 形状不对 ⇒ `[]`。同编码只取一条。 */
export function parseOwnSheetNodes(resp: unknown): OwnSheetNode[] {
  const raw = (resp as { own_nodes?: unknown } | null | undefined)?.own_nodes
  if (!Array.isArray(raw)) return []
  const out: OwnSheetNode[] = []
  for (const n of raw) {
    const sheetCode = typeof n?.sheet_code === 'string' ? n.sheet_code.trim() : ''
    if (!sheetCode || out.some((o) => o.sheetCode === sheetCode)) continue
    const label = typeof n?.label === 'string' && n.label.trim() ? n.label.trim() : sheetCode
    out.push({ sheetCode, label })
  }
  return out
}

/** 响应里的 `own_node_current`，且必须是已声明的节点；否则 `''`。 */
export function ownNodeCurrent(resp: unknown, nodes: OwnSheetNode[]): string {
  const raw = (resp as { own_node_current?: unknown } | null | undefined)?.own_node_current
  const code = typeof raw === 'string' ? raw.trim() : ''
  return code && nodes.some((n) => n.sheetCode === code) ? code : ''
}

export function isOwnSheet(nodes: OwnSheetNode[], sheetCode: string): boolean {
  return !!sheetCode && nodes.some((n) => n.sheetCode === sheetCode)
}

/** 全局底稿树里独立节点的 key（`wp_` 前缀：点击走底稿页分支）。 */
export function ownNodeTreeKey(wpCode: string, sheetCode: string): string {
  return `wp_own_${(wpCode || '').trim().toLowerCase().replace(/-/g, '_')}_${sheetCode}`
}

/** 全局底稿树：宿主底稿下的独立节点（叶子，带 `_wpCode/_sheetCode`）；已有同编码子节点的跳过。 */
export function ownNodeTreeChildren(
  wpCode: string,
  nodes: OwnSheetNode[],
  existingSheetCodes: string[] = [],
): Array<{ key: string; label: string; icon: string; _wpCode: string; _sheetCode: string; _ownNode: true }> {
  return nodes
    .filter((n) => !existingSheetCodes.includes(n.sheetCode))
    .map((n) => ({
      key: ownNodeTreeKey(wpCode, n.sheetCode),
      label: n.label,
      icon: '',
      _wpCode: wpCode,
      _sheetCode: n.sheetCode,
      _ownNode: true as const,
    }))
}
