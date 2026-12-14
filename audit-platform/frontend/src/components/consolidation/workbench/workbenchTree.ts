/**
 * 工作台两栏的树（拍平成带层级的列表，渲染、键盘移动、连线定位共用同一份节点 key）。
 * 左栏：科目（单体章节标题行）→ 各级标题（表前标题行，多表章节才有）→ 表（列结构相同的企业行合入同一张表，表头不同才分表）→ 表头行 → 分组 → 行（行带企业标识）；
 * 右栏：合并附注章节标题行 → 合并表 → 表头行 → 分组 → 模板行。
 * 2026-12-14 用户拍板：左栏第一层不保留企业分组，按科目分组；科目表格列 = 行名 + 金额 + 表头行。
 * 2026-12-14 二次拍板：标题行建树形——科目与表之间按后端 items（_kind=heading/table 有序序列）插标题节点。
 */
import type { WbSourceItem, WorkbenchData } from '@/services/consolNoteWorkbenchApi'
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

/** 列结构签名：表头逐列比对（数量与内容全同才算同一列结构）。 */
function headerSig(headers: string[]): string {
  return JSON.stringify(headers || [])
}

/** 表名比较键：去编号前缀（（1）/1./一、等）与空白（与后端 normalize_table_key 同口径的简版）。 */
function tableNameKey(name: string): string {
  let text = String(name || '').replace(/\s+/g, '')
  const re = /^([（(][0-9一二三四五六七八九十]+[）)]|[0-9一二三四五六七八九十]+[、.．)）])/
  let prev: string | null = null
  while (prev !== text) {
    prev = text
    text = text.replace(re, '')
  }
  return text
}

type SrcSection = NonNullable<WorkbenchData['entities']>[number]['sections'][number]
type SrcTable = NonNullable<SrcSection['tables']>[number]

/** 章节条目序列：新载荷用 items（标题 + 表有序），老载荷回退 tables（纯表）。 */
function sectionItems(s: SrcSection): Array<{ kind: 'heading'; title: string } | { kind: 'table'; table: SrcTable }> {
  const items = s.items
  if (Array.isArray(items) && items.length) {
    return items.map((it) => it._kind === 'heading'
      ? { kind: 'heading' as const, title: it.title }
      : { kind: 'table' as const, table: it as unknown as SrcTable })
  }
  return (s.tables || []).map((table) => ({ kind: 'table' as const, table }))
}

export function sourceNodes(data: WorkbenchData | null): WbNode[] {
  // 第一层 = 科目：同一科目下、**同一张表**（表名归一化后相同且列结构相同）的跨企业表归并进同一张科目表格；
  // 表名不同（如「货币资金」与「受限」）或列结构不同 ⇒ 各自成表（表名带企业名）。
  // 行身份仍按企业的 sourceRowId（表对应 / 连线 anchor 不变）。
  // 科目与表之间按 items 的标题行条目插标题节点（同一科目下标题按出现顺序去重归并）。
  const buckets = new Map<string, {
    noteSection: string; sectionTitle: string
    byTable: Map<string, { headers: string[]; firstSeen: number; parts: Array<{ entityKey: string; entityName: string; table: SrcTable; heading: string }> }>
    /** 标题首次出现序：与表桶共用一个插入序轴——Map 插入序即 items 流首次出现序，交错输出直接按插入序走 */
    headingOrder: Map<string, number>
    order: number
  }>()
  for (const e of data?.entities || []) {
    if (e.status !== 'found') continue
    for (const s of e.sections) {
      const key = subjectKey(s.note_section, s.section_title)
      let bucket = buckets.get(key)
      if (!bucket) {
        bucket = { noteSection: s.note_section, sectionTitle: s.section_title, byTable: new Map(), headingOrder: new Map(), order: 0 }
        buckets.set(key, bucket)
      }
      let lastHeading = ''
      for (const item of sectionItems(s)) {
        if (item.kind === 'heading') {
          lastHeading = item.title
          if (!bucket.headingOrder.has(item.title)) bucket.headingOrder.set(item.title, bucket.order++)
          continue
        }
        const t = item.table
        // 表身份 =（表名归一化键, 列结构签名）：「货币资金」与「受限」列结构相同也是两张表
        const sig = `${tableNameKey(t.name)}${SEP}${headerSig(t.headers)}`
        let group = bucket.byTable.get(sig)
        if (!group) { group = { headers: t.headers || [], parts: [], firstSeen: bucket.order++ }; bucket.byTable.set(sig, group) }
        group.parts.push({ entityKey: e.node_key, entityName: e.company_name || e.node_key, table: t, heading: lastHeading })
      }
    }
  }
  const out: WbNode[] = []
  for (const bucket of buckets.values()) {
    const sk = subjectKey(bucket.noteSection, bucket.sectionTitle)
    const entities = new Set<string>()
    for (const g of bucket.byTable.values()) for (const p of g.parts) entities.add(p.entityKey)
    out.push({ key: sk, kind: 'subject', level: 0, label: bucket.sectionTitle || bucket.noteSection,
      sub: `${bucket.noteSection} · ${entities.size} 家企业`, ancestors: [], selectable: false })
    // 标题行与表按来源流首次出现顺序**交错**输出（标题→其下的表→下一标题→…，用户 2026-12-14 反馈）：
    // 每个标题 / 表桶记 items 流里的首次出现序号，统一排序后输出；同序号时标题在前
    const headingKeys = new Map<string, string>()
    const entries: Array<{ at: number; kind: 'heading'; title: string } | { at: number; kind: 'table'; sig: string }> = []
    for (const [title, at] of bucket.headingOrder) entries.push({ at, kind: 'heading', title })
    for (const [sig, g] of bucket.byTable) entries.push({ at: g.firstSeen, kind: 'table', sig })
    entries.sort((a, b) => a.at - b.at || (a.kind === b.kind ? 0 : a.kind === 'heading' ? -1 : 1))
    for (const entry of entries) {
      if (entry.kind === 'heading') {
        const hk = `${sk}${SEP}h${SEP}${entry.title}`
        headingKeys.set(entry.title, hk)
        out.push({ key: hk, kind: 'heading', level: 1, label: entry.title, ancestors: [sk], selectable: false })
        continue
      }
      const g = bucket.byTable.get(entry.sig)!
      const multi = g.parts.length > 1
      for (const p of g.parts) {
        const tk = sourceTableId(p.entityKey, p.table.table_key, p.table.ordinal)
        const hk = p.heading ? headingKeys.get(p.heading) : undefined
        const tableAncestors = hk ? [sk, hk] : [sk]
        const tableLevel = hk ? 2 : 1
        out.push({ key: tk, kind: 'table', level: tableLevel,
          label: `${p.entityName} · ${p.table.name || bucket.sectionTitle || bucket.noteSection}`,
          sub: multi ? '同名同列结构的表已并入本节点；表名或列结构不同才分表' : undefined,
          ancestors: tableAncestors, selectable: true, entity: p.entityKey, tableKey: p.table.table_key,
          ordinal: p.table.ordinal, tableName: p.table.name })
        if (g.headers.length) out.push(headerNode(`${tk}${SEP}hdr`, tableLevel + 1, [...tableAncestors, tk], g.headers))
        let lastGroup = ''
        for (const r of p.table.rows) {
          const base = tableLevel + (g.headers.length ? 2 : 1)
          if (r.group_label && r.group_label !== lastGroup) {
            out.push(groupNodes(tk, r.group_label, base, [...tableAncestors, tk]))
          }
          lastGroup = r.group_label
          const ref: SourceRowRef = { entity: p.entityKey, tableKey: p.table.table_key, ordinal: p.table.ordinal,
            label: r.label, group: r.group, group_occurrence: r.group_occurrence, occurrence: r.occurrence,
            row_type: r.row_type }
          out.push({ key: sourceRowId(ref), kind: 'row', level: r.group_label ? base + 1 : base,
            label: r.label, ancestors: [...tableAncestors, tk], selectable: true, rowType: r.row_type,
            amount: r.amount, entity: p.entityKey, tableKey: p.table.table_key, ordinal: p.table.ordinal,
            rowRef: ref, entityLabel: multi ? p.entityName : undefined })
        }
      }
    }
  }
  return out
}

export function targetNodes(data: WorkbenchData | null): WbNode[] {
  // 第一层 = 合并附注章节标题行（note_section + section_title），下挂该章节的合并表
  const sections = new Map<string, { noteSection: string; sectionTitle: string; targets: WorkbenchData['targets'] }>()
  for (const t of data?.targets || []) {
    const key = subjectKey(t.standalone_note_section, t.standalone_section_title)
    let sec = sections.get(key)
    if (!sec) {
      sec = { noteSection: t.standalone_note_section, sectionTitle: t.standalone_section_title, targets: [] }
      sections.set(key, sec)
    }
    sec.targets.push(t)
  }
  const out: WbNode[] = []
  for (const sec of sections.values()) {
    const sk = subjectKey(sec.noteSection, sec.sectionTitle)
    out.push({ key: sk, kind: 'subject', level: 0, label: sec.sectionTitle || sec.noteSection,
      sub: sec.noteSection, ancestors: [], selectable: false })
    for (const t of sec.targets) {
      const tk = targetTableId(t.consol_section_id)
      out.push({ key: tk, kind: 'table', level: 1, label: t.title, sub: t.consol_section_id, ancestors: [sk],
        selectable: true, sid: t.consol_section_id, templateBound: Boolean(t.template_version_id),
        aggKind: t.agg_kind,
        reason: t.template_version_id ? null : '未绑定明细模板，点我按来源生成行' })
      if ((t.headers || []).length) out.push(headerNode(`${tk}${SEP}hdr`, 2, [sk, tk], t.headers))
      const base = (t.headers || []).length ? 3 : 2
      let lastGroup = ''
      for (const r of t.template_rows) {
        if (r.group_label && r.group_label !== lastGroup) out.push(groupNodes(tk, r.group_label, base, [sk, tk]))
        lastGroup = r.group_label
        out.push({ key: targetRowId(t.consol_section_id, r.target_row_id), kind: 'row',
          level: r.group_label ? base + 1 : base,
          label: r.canonical_name, ancestors: [sk, tk], selectable: true, rowType: r.row_type,
          sid: t.consol_section_id, targetRow: r.target_row_id })
      }
    }
  }
  return out
}

/** 全部祖先都展开的节点（渲染与键盘移动都只走可见节点）。 */
export function visibleNodes(nodes: WbNode[], expanded: Set<string>): WbNode[] {
  return nodes.filter((n) => n.ancestors.every((a) => expanded.has(a)))
}