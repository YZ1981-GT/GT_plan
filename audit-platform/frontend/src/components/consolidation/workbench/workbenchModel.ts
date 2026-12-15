/**
 * 明细对应工作台的纯数据操作（spec consol-note-mapping-workbench 任务 9）。
 * 只处理表对应 / 行对应数组，不碰网络与 DOM；组件与组合式函数都经这里改草稿，便于单测。
 */
import type { WbRowMapping, WbSourceRow, WbTableMapping, WorkbenchData } from '@/services/consolNoteWorkbenchApi'

export interface DraftState {
  tables: WbTableMapping[]
  rows: WbRowMapping[]
}

/** 来源行的引用（左栏拖拽 / 选中的单位） */
export interface SourceRowRef extends Pick<WbSourceRow, 'label' | 'group' | 'group_occurrence' | 'occurrence' | 'row_type'> {
  entity: string
  tableKey: string
  ordinal: number
}

export const SEP = '\u0001'

export function sourceTableId(entity: string, tableKey: string, ordinal: number): string {
  return ['st', entity, tableKey, ordinal].join(SEP)
}

export function sourceRowId(ref: Pick<SourceRowRef, 'entity' | 'tableKey' | 'ordinal' | 'label' | 'group' | 'group_occurrence'>): string {
  return ['sr', ref.entity, ref.tableKey, ref.ordinal, ref.label, ref.group, ref.group_occurrence].join(SEP)
}

export function targetTableId(sid: string): string {
  return ['tt', sid].join(SEP)
}

export function targetRowId(sid: string, rowId: string): string {
  return ['tr', sid, rowId].join(SEP)
}

export function rowMappingRef(m: WbRowMapping): SourceRowRef {
  return {
    entity: m.entity_node_key, tableKey: m.source_table_key, ordinal: m.source_table_ordinal, label: m.source_label,
    group: m.source_group, group_occurrence: m.source_group_occurrence, occurrence: m.source_occurrence, row_type: m.row_type,
  }
}

function sameRow(m: WbRowMapping, ref: SourceRowRef, sid: string): boolean {
  return m.consol_section_id === sid && m.entity_node_key === ref.entity && m.source_table_key === ref.tableKey
    && m.source_table_ordinal === ref.ordinal && m.source_label === ref.label && m.source_group === ref.group
    && m.source_group_occurrence === ref.group_occurrence
}

/** 同一企业同一合并表多条来源行落到同一目标 ⇒ 全部「合并映射」，只剩一条退回「映射」（与后端 normalize_merge 同口径）。 */
export function normalizeMerge(rows: WbRowMapping[]): WbRowMapping[] {
  const key = (m: WbRowMapping) => [m.entity_node_key, m.consol_section_id, m.target_row_id].join(SEP)
  const counts = new Map<string, number>()
  for (const m of rows) {
    if ((m.mapping_action === 'map' || m.mapping_action === 'map_merge') && m.target_row_id) {
      counts.set(key(m), (counts.get(key(m)) || 0) + 1)
    }
  }
  return rows.map((m) => {
    if ((m.mapping_action === 'map' || m.mapping_action === 'map_merge') && m.target_row_id) {
      return { ...m, mapping_action: (counts.get(key(m)) || 0) > 1 ? 'map_merge' : 'map' }
    }
    return m
  })
}

export function tableMappingFor(state: DraftState, entity: string, sid: string): WbTableMapping | undefined {
  return state.tables.find((t) => t.entity_node_key === entity && t.consol_section_id === sid)
}

/** unmatched 预设不是草稿对应（只为左栏「未匹配」徽标展示），任何草稿操作前先剔除。 */
export function withoutUnmatched(state: DraftState): DraftState {
  return { tables: state.tables.filter((t) => t.match_type !== 'unmatched'), rows: state.rows }
}

/** 表对应：一家企业的一张合并表只对一张单体表；换表时丢掉该对旧表的行对应（调用方随后重算行建议）。 */
export function setTableMapping(state: DraftState, entity: string, sid: string, tableKey: string, ordinal: number,
  tableName = ''): DraftState {
  const old = tableMappingFor(state, entity, sid)
  if (old && old.source_table_key === tableKey && old.source_table_ordinal === ordinal) return state
  const tables = state.tables.filter((t) => !(t.entity_node_key === entity && t.consol_section_id === sid))
  tables.push({
    entity_node_key: entity, consol_section_id: sid, source_table_key: tableKey, source_table_ordinal: ordinal,
    source_table_name: tableName, match_type: 'manual', confidence: 1, auto: true,
  })
  const rows = state.rows.filter((r) => !(r.entity_node_key === entity && r.consol_section_id === sid))
  return { tables, rows: normalizeMerge(rows) }
}

export function removeTableMapping(state: DraftState, entity: string, sid: string): DraftState {
  return {
    tables: state.tables.filter((t) => !(t.entity_node_key === entity && t.consol_section_id === sid)),
    rows: normalizeMerge(state.rows.filter((r) => !(r.entity_node_key === entity && r.consol_section_id === sid))),
  }
}

export class CrossTableError extends Error {}

function upsertRows(state: DraftState, refs: SourceRowRef[], sid: string,
  patch: Pick<WbRowMapping, 'mapping_action' | 'target_row_id'> & { ignore_reason?: string }): DraftState {
  for (const ref of refs) {
    const tm = tableMappingFor(state, ref.entity, sid)
    if (!tm || tm.source_table_key !== ref.tableKey || tm.source_table_ordinal !== ref.ordinal) {
      throw new CrossTableError(`「${ref.label}」所在的单体表还没有对应到这张合并表，请先把表拖过去建立表对应`)
    }
  }
  const rows = [...state.rows]
  for (const ref of refs) {
    const index = rows.findIndex((m) => sameRow(m, ref, sid))
    const next: WbRowMapping = {
      entity_node_key: ref.entity, consol_section_id: sid, source_table_key: ref.tableKey,
      source_table_ordinal: ref.ordinal, source_label: ref.label, source_group: ref.group,
      source_group_occurrence: ref.group_occurrence, source_occurrence: ref.occurrence, row_type: ref.row_type,
      match_type: 'manual', confidence: 1, auto: true, ...patch,
    }
    if (patch.mapping_action !== 'ignore') delete next.ignore_reason
    if (index >= 0) rows[index] = next
    else rows.push(next)
  }
  return { tables: state.tables, rows: normalizeMerge(rows) }
}

/** 行对应：把若干来源行映射到目标行（多行 ⇒ 合并映射）。来源行所在表须已对应到该合并表，否则抛 CrossTableError。 */
export function assignRows(state: DraftState, refs: SourceRowRef[], sid: string, targetRow: string): DraftState {
  return upsertRows(state, refs, sid, { mapping_action: 'map', target_row_id: targetRow })
}

export function ignoreRows(state: DraftState, refs: SourceRowRef[], sid: string, reason = '工作台标记忽略'): DraftState {
  return upsertRows(state, refs, sid, { mapping_action: 'ignore', target_row_id: null, ignore_reason: reason })
}

export function floatRows(state: DraftState, refs: SourceRowRef[], sid: string): DraftState {
  if (refs.some((r) => ['header', 'total', 'subtotal'].includes(r.row_type))) {
    throw new CrossTableError('标题、合计和小计不能作为浮动明细')
  }
  return upsertRows(state, refs, sid, { mapping_action: 'float', target_row_id: null })
}

export function clearRows(state: DraftState, refs: SourceRowRef[], sid: string): DraftState {
  return upsertRows(state, refs, sid, { mapping_action: null, target_row_id: null })
}

/** 改表后用后端重算的行建议替换受影响的（企业, 合并表）对。 */
export function replaceRowsForPairs(state: DraftState, pairs: Array<[string, string]>, presets: WbRowMapping[]): DraftState {
  const keys = new Set(pairs.map(([e, s]) => e + SEP + s))
  const rows = state.rows.filter((r) => !keys.has(r.entity_node_key + SEP + r.consol_section_id))
  rows.push(...presets.filter((r) => keys.has(r.entity_node_key + SEP + r.consol_section_id)))
  return { tables: state.tables, rows: normalizeMerge(rows) }
}

/** 某合并表在本企业对应的单体表行里，还没决定的行数（确认前提示）。 */
export function pendingRowCount(data: WorkbenchData, state: DraftState): number {
  let pending = 0
  for (const tm of state.tables) {
    const entity = data.entities.find((e) => e.node_key === tm.entity_node_key)
    const table = entity?.sections.flatMap((s) => s.tables)
      .find((t) => t.table_key === tm.source_table_key && t.ordinal === tm.source_table_ordinal)
    const target = data.targets.find((t) => t.consol_section_id === tm.consol_section_id)
    if (!table || !target?.template_version_id) continue
    for (const row of table.rows) {
      const ref = { entity: tm.entity_node_key, tableKey: tm.source_table_key, ordinal: tm.source_table_ordinal, ...row }
      const m = state.rows.find((r) => sameRow(r, ref, tm.consol_section_id))
      if (!m?.mapping_action || ((m.mapping_action === 'map' || m.mapping_action === 'map_merge')
        && !target.template_rows.some((r) => r.target_row_id === m.target_row_id))) pending += 1
    }
  }
  return pending
}

export type LinkStatus = 'confirmed' | 'review' | 'ignored'

export interface WbLink {
  id: string
  kind: 'table' | 'row'
  from: string
  /** 忽略行没有目标端，连线只画到左栏边缘 */
  to: string | null
  /** 行线折叠时退回连到的表头 */
  fromTable: string
  toTable: string
  status: LinkStatus
  matchType: string
}

/** 当前草稿的全部连线（R4.1 / R4.2）。unmatched 预设不是对应关系，不产连线。 */
export function buildLinks(state: DraftState): WbLink[] {
  const links: WbLink[] = []
  for (const t of state.tables) {
    if (t.match_type === 'unmatched') continue
    const from = sourceTableId(t.entity_node_key, t.source_table_key, t.source_table_ordinal)
    const to = targetTableId(t.consol_section_id)
    links.push({ id: `t${SEP}${from}${SEP}${to}`, kind: 'table', from, to, fromTable: from, toTable: to,
      status: t.auto ? 'confirmed' : 'review', matchType: t.match_type })
  }
  for (const r of state.rows) {
    if (!r.mapping_action) continue
    const fromTable = sourceTableId(r.entity_node_key, r.source_table_key, r.source_table_ordinal)
    const from = sourceRowId(rowMappingRef(r))
    const toTable = targetTableId(r.consol_section_id)
    const to = r.mapping_action === 'float' ? toTable
      : r.mapping_action === 'ignore' || !r.target_row_id ? null : targetRowId(r.consol_section_id, r.target_row_id)
    links.push({ id: `r${SEP}${from}${SEP}${r.consol_section_id}`, kind: 'row', from, to, fromTable, toTable,
      status: r.mapping_action === 'ignore' ? 'ignored' : r.auto ? 'confirmed' : 'review', matchType: r.match_type })
  }
  return links
}

/** 一端节点的对端节点集合（双向定位 R4.3）：表 ↔ 表、行 ↔ 行；一对多时全部返回。 */
export function counterparts(links: WbLink[], key: string): string[] {
  const out = new Set<string>()
  for (const l of links) {
    if (l.from === key && l.to) out.add(l.to)
    if (l.to === key) out.add(l.from)
  }
  return [...out]
}
