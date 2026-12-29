/**
 * 合并报表 / 合并试算右键的业务动作（spec consol-five-feature-closure R5，与单体报表右键对齐）。
 *
 * - entries：查看抵销分录（试算按所点列的度量；报表与其余列取合并数口径的全部分录）
 * - individual：各企业个别数（逐数据节点；弹窗里可「进入项目」或「单体报表」定位本行）
 * - note：跳到对应的合并附注章节（按报表行名对附注目录章节标题）
 * - worksheet：打开生成这些抵销分录的合并底稿页签（按分录来源 origin）
 * - formula：查看该行公式来源（与单体报表同一弹窗，module=REPORT）
 *
 * 全部是读操作，只读身份照常可用；取不到数据给中文原因。
 */
import { ElMessage } from 'element-plus'
import type { Ref } from 'vue'
import { drillConsolRowEntries, type ConsolTrialColumnKey } from '@/services/consolidationApi'

export type ConsolCellAction = 'entries' | 'individual' | 'note' | 'worksheet' | 'formula'

/** 抵销分录来源 ⇒ 合并底稿页签 */
export const ORIGIN_SHEETS: Readonly<Record<string, string>> = {
  ws_equity_sim: 'equity_sim', ws_internal_arap: 'internal_arap',
  ws_internal_trade: 'internal_trade', ws_internal_cashflow: 'internal_cashflow',
}
const SHEET_LABELS: Readonly<Record<string, string>> = {
  equity_sim: '模拟权益法', internal_arap: '内部往来抵消', internal_trade: '内部交易抵消', internal_cashflow: '内部现金流抵消',
}
/** 试算页可穿透到分录的列；「含草稿预览」列穿透含草稿 / 待审批分录（R5.2） */
const ENTRY_MEASURES = new Set(['elim_equity', 'elim_trade', 'adjustment', 'consolidated', 'consolidated_with_drafts'])
const ENTRY_LABELS: Readonly<Record<string, string>> = { consolidated_with_drafts: '含草稿分录' }

/** 报表行名 ⇒ 合并附注章节（去掉序号、「其中：」「加：」与空白后精确比对章节标题） */
export function findNoteSection(tree: any[], rowName: string): { section_id: string; title: string } | null {
  const norm = (s: string) => String(s || '').replace(/^[\s　]*(?:[一二三四五六七八九十]+、|\d+[.、]|其中[:：]|加[:：]|减[:：])/, '')
    .replace(/[\s　：:]/g, '')
  const wanted = norm(rowName)
  if (!wanted) return null
  for (const group of tree || []) {
    const hit = (group?.children || []).find((c: any) => norm(c.title || c.label) === wanted)
    if (hit) return { section_id: hit.section_id, title: hit.title || hit.label }
  }
  return null
}

export interface ConsolCellActionDeps {
  projectId: () => string
  year: () => number | null
  row: () => any
  /** 合并试算右键所点列的度量；合并报表为 null */
  measure: () => ConsolTrialColumnKey | null
  reportType: () => string
  nodeKey: () => string | null
  noteTree: Ref<any[]>
  openNoteSection: (section: { section_id: string; title: string }) => Promise<unknown> | unknown
  openWorksheet: (sheetKey: string) => Promise<unknown> | unknown
  drill: () => { open: (req: any) => Promise<void> } | null | undefined
  openFormulaSource: (rowCode: string, label: string) => void
}

export function useConsolCellActions(deps: ConsolCellActionDeps) {
  function target() {
    const row = deps.row()
    if (!row?.row_code) {
      ElMessage.info('请在报表行上右键')
      return null
    }
    return row
  }

  async function openWorksheetOf(row: any): Promise<void> {
    const res = await drillConsolRowEntries(deps.projectId(), {
      rowCode: row.row_code, measure: 'consolidated', nodeKey: deps.nodeKey(), year: deps.year(),
    })
    const sheets = [...new Set((res?.lines || []).map((l) => ORIGIN_SHEETS[String(l.origin || '')]).filter(Boolean))]
    if (!sheets.length) {
      ElMessage.info('该行没有来自合并底稿页签的抵销分录（可能是手工录入或没有抵销）')
      return
    }
    await deps.openWorksheet(sheets[0])
    if (sheets.length > 1) {
      ElMessage.info(`该行的抵销分录还来自：${sheets.slice(1).map((s) => SHEET_LABELS[s] || s).join('、')}`)
    }
  }

  async function run(kind: ConsolCellAction): Promise<void> {
    const row = target()
    if (!row) return
    if (kind === 'entries' || kind === 'individual') {
      const picked = deps.measure()
      const measure = kind === 'individual' ? 'individual' : (picked && ENTRY_MEASURES.has(picked) ? picked : 'consolidated')
      await deps.drill()?.open({
        rowCode: row.row_code, rowName: row.row_name, linear: row.linear !== false, measure,
        label: kind === 'individual' ? '各企业个别数' : (ENTRY_LABELS[measure] || '抵销分录'), nodeKey: deps.nodeKey(), reportType: deps.reportType(),
        cell: kind === 'individual' ? (row.individual ?? null) : (row[measure] ?? row.current_period_amount ?? null),
      })
      return
    }
    if (kind === 'note') {
      const section = findNoteSection(deps.noteTree.value, row.row_name)
      if (!section) {
        ElMessage.info(`合并附注目录中没有与「${row.row_name}」同名的章节`)
        return
      }
      await deps.openNoteSection(section)
      return
    }
    if (kind === 'worksheet') {
      await openWorksheetOf(row)
      return
    }
    deps.openFormulaSource(row.row_code, row.row_name)
  }

  return { run }
}
