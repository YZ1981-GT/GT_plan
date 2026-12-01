import {
  buildNoteColumnTree,
  type NoteColNode,
} from '@/views/composables/noteColumnTree'

export interface ConsolNoteTabColumn {
  label: string
  /** 叶子列下标；分组节点为 -1。 */
  colIndex: number
  children?: ConsolNoteTabColumn[]
}

function toTabColumn(node: NoteColNode): ConsolNoteTabColumn {
  const children = node.children?.map(toTabColumn)
  return {
    label: node.label,
    colIndex: children?.length ? -1 : (node.headerIdx ?? -1),
    ...(children?.length ? { children } : {}),
  }
}

/**
 * 合并附注编辑页复用单体附注权威列树。
 *
 * 页面原有扁平表头分支继续处理纯叶子结构；只有存在分组时返回嵌套列，避免改变
 * 平表头渲染和固定列行为。输入同时兼容 API 的 camelCase 与模板 JSON 的 snake_case。
 */
export function buildConsolNoteTabColumns(table: any): ConsolNoteTabColumn[] | null {
  const tree = buildNoteColumnTree({
    headers: Array.isArray(table?.headers) ? table.headers : [],
    multi_header: table?.multiHeader ?? table?.multi_header ?? null,
    _column_groups: table?.columnGroups ?? table?._column_groups ?? null,
    columns: table?.columns ?? null,
  })
  return tree.some((node) => node.children?.length)
    ? tree.map(toTabColumn)
    : null
}
