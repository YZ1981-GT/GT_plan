/**
 * 工作台两栏的树（拍平成带层级的列表，渲染、键盘移动、连线定位共用同一份节点 key）。
 * 左栏：科目（单体章节标题行）→ 各级标题（表前标题行，多表章节才有）→ 表（列结构相同的企业行合入同一张表，表头不同才分表）→ 表头行 → 分组 → 行（行带企业标识）；
 * 右栏：合并附注章节标题行 → 合并表 → 表头行 → 分组 → 模板行。
 * 2026-12-14 用户拍板：左栏第一层不保留企业分组，按科目分组；科目表格列 = 行名 + 金额 + 表头行。
 * 2026-12-14 二次拍板：标题行建树形——科目与表之间按后端 items（_kind=heading/table 有序序列）插标题节点。
 */
import type { WorkbenchData } from '@/services/consolNoteWorkbenchApi'
import { sourceRowId, sourceTableId, SEP, targetRowId, targetTableId, type SourceRowRef } from './workbenchModel'

export type NodeKind = 'subject' | 'heading' | 'table' | 'header' | 'group' | 'row'

export interface WbNode {
  key: string
  kind: NodeKind
  level: number
  label: string
  sub?: string
  /** 祖先节点 key（全部展开才显示） */
  ancestors: string[]
  /** 能否被选中 / 拖动（科目、分组、表头行只是标题） */
  selectable: boolean
  rowType?: string
  amount?: number | null
  entity?: string
  sid?: string
  tableKey?: string
  ordinal?: number
  tableName?: string
  noteSection?: string
  rowRef?: SourceRowRef
  targetRow?: string
  /** 右栏合并表：是否已绑定明细模板（未绑定时点表节点给「按来源生成行」入口，任务 13） */
  templateBound?: boolean
  /** 右栏合并表：三档档位（固定/浮动/混合，spec consol-note-agg-rules-three-tiers R7.1 徽标用） */
  aggKind?: 'fixed' | 'floating' | 'mixed'
  disabled?: boolean
  reason?: string | null
  /** 科目表格里的企业标识（跨企业合表时行上显示来自哪家企业） */
  entityLabel?: string
}

/** 科目节点 key：单体章节号 + 章节标题（同一科目跨企业一致）。 */
export function subjectKey(noteSection: string, sectionTitle: string): string {
  return ['subj', noteSection, sectionTitle].join(SEP)
}

function groupNodes(prefix: string, label: string, level: number, ancestors: string[]): WbNode {
  return { key: `${prefix}${SEP}g${SEP}${label}`, kind: 'group', level, label, ancestors, selectable: false }
}

function headerNode(key: string, level: number, ancestors: string[], headers: string[]): WbNode {
  return { key, kind: 'header', level, label: headers.join('　|　'), ancestors, selectable: false }
}

type SrcSection = NonNullable<WorkbenchData['entities']>[number]['sections'][number]
type SrcTable = NonNullable<SrcSection['tables']>[number]

/** 章节条目序列：新载荷用 items（标题 + 表有序），老载荷回退 tables（纯表）。 */
function sectionItems(s: SrcSection): Array<{ table: SrcTable; path: string[] }> {
  let levels: Array<{ level: number; title: string }> = []
  const tables: Array<{ table: SrcTable; path: string[] }> = []
  for (const item of s.items?.length ? s.items : s.tables) {
    if ('_kind' in item && item._kind === 'heading') {
      levels = levels.filter((h) => h.level < item.level)
      if (item.title) levels.push(item)
    } else {
      // display_path：树形层级（无编号附表挂在编号标题下）；heading_path 是表身份，老载荷才回退它
      tables.push({ table: item, path: item.display_path ?? item.heading_path ?? levels.map((h) => h.title) })
    }
  }
  return tables
}

function appendHeadingPath(out: WbNode[], emitted: Set<string>, subject: string, path: string[]): string[] {
  const ancestors = [subject]
  for (const [i, title] of path.entries()) {
    const key = `${subject}${SEP}h${SEP}${JSON.stringify(path.slice(0, i + 1))}`
    if (!emitted.has(key)) {
      out.push({ key, kind: 'heading', level: ancestors.length, label: title, ancestors: [...ancestors], selectable: false })
      emitted.add(key)
    }
    ancestors.push(key)
  }
  return ancestors
}

export function sourceNodes(data: WorkbenchData | null): WbNode[] {
  const buckets = new Map<string, {
    noteSection: string; sectionTitle: string
    byTable: Map<string, Array<{ entityKey: string; entityName: string; table: SrcTable; path: string[] }>>
  }>()
  const refs = new Map<string, number>()
  const ordinals = new Map<string, number>()
  for (const e of data?.entities || []) {
    if (e.status !== 'found') continue
    for (const s of e.sections) {
      const key = subjectKey(s.note_section, s.section_title)
      let bucket = buckets.get(key)
      if (!bucket) {
        bucket = { noteSection: s.note_section, sectionTitle: s.section_title, byTable: new Map() }
        buckets.set(key, bucket)
      }
      for (const { table, path } of sectionItems(s)) {
        const ref = sourceTableId(e.node_key, table.table_key, table.ordinal)
        refs.set(ref, (refs.get(ref) || 0) + 1)
        const name = JSON.stringify([e.node_key, s.note_section, table.table_key])
        ordinals.set(name, (ordinals.get(name) || 0) + 1)
        const sig = JSON.stringify([path, table.name.normalize('NFKC').replace(/\s+/g, ''), table.column_paths ?? table.headers, table.ordinal])
        const group = bucket.byTable.get(sig) || []
        group.push({ entityKey: e.node_key, entityName: e.company_name || e.node_key, table, path })
        bucket.byTable.set(sig, group)
      }
    }
  }
  const out: WbNode[] = []
  const emitted = new Set<string>()
  for (const [sk, bucket] of buckets) {
    const entities = new Set([...bucket.byTable.values()].flatMap((g) => g.map((p) => p.entityKey)))
    out.push({ key: sk, kind: 'subject', level: 0, label: bucket.sectionTitle || bucket.noteSection,
      sub: `${bucket.noteSection} · ${entities.size} 家企业`, ancestors: [], selectable: false })
    for (const group of bucket.byTable.values()) {
      for (const p of group) {
        const refKey = sourceTableId(p.entityKey, p.table.table_key, p.table.ordinal)
        const ambiguous = (refs.get(refKey) || 0) > 1
        const tk = ambiguous ? `${refKey}${SEP}${sk}${SEP}${p.table.index}` : refKey
        const tableAncestors = appendHeadingPath(out, emitted, sk, p.path)
        const tableLevel = tableAncestors.length
        const headers = p.table.headers || []
        out.push({ key: tk, kind: 'table', level: tableLevel,
          label: `${p.entityName} · ${p.table.name || bucket.sectionTitle || bucket.noteSection}`,
          sub: (ordinals.get(JSON.stringify([p.entityKey, bucket.noteSection, p.table.table_key])) || 0) > 1
            ? `同名第 ${p.table.ordinal + 1} 张` : undefined,
          reason: ambiguous ? '同名同序号的来源跨章节重复，现有映射无法区分' : undefined,
          ancestors: tableAncestors, selectable: !ambiguous, entity: p.entityKey, tableKey: p.table.table_key,
          ordinal: p.table.ordinal, tableName: p.table.name, noteSection: bucket.noteSection })
        if (headers.length) out.push(headerNode(`${tk}${SEP}hdr`, tableLevel + 1, [...tableAncestors, tk], headers))
        let lastGroup = ''
        for (const r of p.table.rows) {
          const base = tableLevel + (headers.length ? 2 : 1)
          if (r.group_label && r.group_label !== lastGroup) {
            out.push(groupNodes(tk, r.group_label, base, [...tableAncestors, tk]))
          }
          lastGroup = r.group_label
          const ref: SourceRowRef = { entity: p.entityKey, tableKey: p.table.table_key, ordinal: p.table.ordinal,
            label: r.label, group: r.group, group_occurrence: r.group_occurrence, occurrence: r.occurrence,
            row_type: r.row_type }
          out.push({ key: ambiguous ? `${tk}${SEP}${sourceRowId(ref)}` : sourceRowId(ref), kind: 'row', level: r.group_label ? base + 1 : base,
            label: r.label, ancestors: [...tableAncestors, tk], selectable: !ambiguous, rowType: r.row_type,
            amount: r.amount, entity: p.entityKey, tableKey: p.table.table_key, ordinal: p.table.ordinal,
            rowRef: ref, entityLabel: group.length > 1 ? p.entityName : undefined })
        }
      }
    }
  }
  // 后来的企业可能给已有标题追加一张表，仍须在该标题的子树里连续展示。
  const children = new Map<string | undefined, WbNode[]>()
  for (const n of out) {
    const parent = n.ancestors.at(-1)
    const siblings = children.get(parent) || []
    siblings.push(n)
    children.set(parent, siblings)
  }
  function branch(parent?: string): WbNode[] {
    return (children.get(parent) || []).flatMap((n) => [n, ...branch(n.key)])
  }
  return branch()
}

export function targetNodes(data: WorkbenchData | null): WbNode[] {
  // 旧载荷无合并章节元数据时才回退单体章节。
  const sections = new Map<string, { noteSection: string; sectionTitle: string; targets: WorkbenchData['targets'] }>()
  for (const t of data?.targets || []) {
    const noteSection = t.consol_parent_key || t.standalone_note_section
    const sectionTitle = t.consol_parent || t.standalone_section_title
    const key = subjectKey(noteSection, sectionTitle)
    let sec = sections.get(key)
    if (!sec) {
      sec = { noteSection, sectionTitle, targets: [] }
      sections.set(key, sec)
    }
    sec.targets.push(t)
  }
  const out: WbNode[] = []
  const emitted = new Set<string>()
  for (const sec of sections.values()) {
    const sk = `target${SEP}${subjectKey(sec.noteSection, sec.sectionTitle)}`
    out.push({ key: sk, kind: 'subject', level: 0, label: sec.sectionTitle || sec.noteSection,
      sub: sec.noteSection, ancestors: [], selectable: false })
    for (const t of sec.targets) {
      const tk = targetTableId(t.consol_section_id)
      const ancestors = appendHeadingPath(out, emitted, sk, t.heading_path || [])
      const level = ancestors.length
      out.push({ key: tk, kind: 'table', level, label: t.title, sub: t.consol_section_id, ancestors,
        selectable: true, sid: t.consol_section_id, templateBound: Boolean(t.template_version_id),
        aggKind: t.agg_kind,
        reason: t.template_version_id ? null : '未绑定明细模板' })
      const tableAncestors = [...ancestors, tk]
      if ((t.headers || []).length) out.push(headerNode(`${tk}${SEP}hdr`, level + 1, tableAncestors, t.headers))
      const base = level + ((t.headers || []).length ? 2 : 1)
      let lastGroup = ''
      for (const r of t.template_rows) {
        if (r.group_label && r.group_label !== lastGroup) out.push(groupNodes(tk, r.group_label, base, tableAncestors))
        lastGroup = r.group_label
        out.push({ key: targetRowId(t.consol_section_id, r.target_row_id), kind: 'row',
          level: r.group_label ? base + 1 : base,
          label: r.canonical_name, ancestors: tableAncestors, selectable: true, rowType: r.row_type,
          sid: t.consol_section_id, targetRow: r.target_row_id })
      }
    }
  }
  return out
}

/** 搜索归一：全半角、大小写、空白差异不算不同。 */
export function searchKey(text: string): string {
  return String(text || '').normalize('NFKC').replace(/\s+/g, '').toLowerCase()
}

/**
 * 面板筛选：命中节点 + 它的全部祖先（保持树形上下文），按原顺序；命中的科目 / 标题 / 表连带全部后代
 * （搜到表名时整张表可见）。query 为空且不限未对应时原样返回。筛选结果不受折叠影响，调用方直接渲染。
 */
export function filterNodes(all: WbNode[], query: string, onlyKeys?: Set<string> | null): WbNode[] {
  const q = searchKey(query)
  if (!q && !onlyKeys) return all
  const hit = (n: WbNode) => (!q || searchKey(`${n.label} ${n.entityLabel || ''}`).includes(q))
    && (!onlyKeys || onlyKeys.has(n.key))
  const keep = new Set<string>()
  const subtreeRoots = new Set<string>()
  for (const n of all) {
    if (n.ancestors.some((a) => subtreeRoots.has(a))) { keep.add(n.key); continue }
    if (!hit(n)) continue
    keep.add(n.key)
    n.ancestors.forEach((a) => keep.add(a))
    if (q && n.kind !== 'row' && n.kind !== 'header' && n.kind !== 'group') subtreeRoots.add(n.key)
  }
  return all.filter((n) => keep.has(n.key))
}

/** 按树序找 after 之后的下一个 pending 节点（到尾回绕）；没有返回 null。 */
export function nextKeyIn(all: WbNode[], keys: Set<string>, after: string | null): string | null {
  const order = all.filter((n) => keys.has(n.key)).map((n) => n.key)
  if (!order.length) return null
  const pos = after ? all.findIndex((n) => n.key === after) : -1
  const next = all.find((n, i) => i > pos && keys.has(n.key))
  return next ? next.key : order[0]
}

/** 全部祖先都展开的节点（渲染与键盘移动都只走可见节点）。 */
export function visibleNodes(nodes: WbNode[], expanded: Set<string>): WbNode[] {
  return nodes.filter((n) => n.ancestors.every((a) => expanded.has(a)))
}