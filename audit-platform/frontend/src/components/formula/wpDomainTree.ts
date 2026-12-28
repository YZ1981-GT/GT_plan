/** 底稿域树构建（从 FormulaManagerDialog 拆出的纯函数）。 */
import type { AcnrSheetEntry } from '@/services/acnr/useAcnr'
import { wpCodeNaturalCompare, sortSheetsForGroup, groupHeaderLabel } from '@/services/acnr/sheetDisplayName'
import { cycleLabel } from '@/components/workpaper/generation/generationPlanModel'
import { ownNodeTreeChildren, type OwnSheetNode } from './ownSheetNodes'
import { normalizeWpCode } from './wpSheetResolve'

/**
 * 底稿域树：cycle → parent_wp_code → sheet。
 * 显示名读目录 display_label（后端 display.py 单一来源），这里只排序（sortSheetsForGroup，T30）。
 */
export function buildWpDomainTree(sheets: AcnrSheetEntry[], own?: { wpCode: string; nodes: OwnSheetNode[] }) {
  const ownParent = normalizeWpCode(own?.wpCode || '')
  // 过滤掉 sheet_code === parent_wp_code 的幻影条目（catalog 中"底稿自身作为子 sheet"的占位，
  // 如 D1 parent 下有 sheet_code='D1' 与 sheet_code='D1-1' 重复，前者是冗余占位应排除）
  const wpSheets = sheets.filter(s => s.domain === 'wp' && s.sheet_code !== s.parent_wp_code)
  const byCycle = new Map<string, AcnrSheetEntry[]>()
  for (const s of wpSheets) {
    const c = s.cycle || s.parent_wp_code?.charAt(0) || '?'
    if (!byCycle.has(c)) byCycle.set(c, [])
    byCycle.get(c)!.push(s)
  }
  const cycleNodes: any[] = []
  for (const [cycle, cycleSheets] of [...byCycle.entries()].sort((a, b) => wpCodeNaturalCompare(a[0], b[0]))) {
    const byParent = new Map<string, AcnrSheetEntry[]>()
    for (const s of cycleSheets) {
      const p = s.parent_wp_code
      if (!byParent.has(p)) byParent.set(p, [])
      byParent.get(p)!.push(s)
    }
    const parentNodes = [...byParent.entries()]
      .sort((a, b) => wpCodeNaturalCompare(a[0], b[0]))
      .map(([parentCode, parentSheets]) => {
        const children = sortSheetsForGroup(parentSheets).map(({ entry, label }) => ({
          key: `wp_${entry.sheet_code?.replace(/-/g, '_')?.toLowerCase() || entry.addr_id}`,
          label,
          icon: '',
          _addrId: entry.addr_id,
          _wpCode: parentCode,
          _sheetCode: entry.sheet_code || '',
        }))
        const ownChildren = ownParent && normalizeWpCode(parentCode) === ownParent
          ? ownNodeTreeChildren(parentCode, own!.nodes, children.map((c) => c._sheetCode))
          : []
        children.push(...(ownChildren as any[]))
        return {
          key: `wp_${parentCode.toLowerCase()}`,
          label: groupHeaderLabel(parentCode, parentSheets),
          icon: '',
          children,
          _wpCode: parentCode,
          _sheetCode: '',
        }
      })
    cycleNodes.push({
      key: `wp_cycle_${cycle.toLowerCase()}`,
      label: cycleLabel(cycle.toUpperCase()),
      icon: '',
      children: parentNodes,
    })
  }
  return cycleNodes
}
