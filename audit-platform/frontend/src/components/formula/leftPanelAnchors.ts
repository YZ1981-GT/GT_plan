/**
 * leftPanelAnchors.ts — 公式管理中心左栏「数据源」当前页 anchors 的单一真源
 *                        （Task 3.2 / ADR-FMC-05）
 *
 * 背景（修复的缺陷 P1-左栏非当前页地址）：
 *   旧左栏默认调 `useAcnr().listSheets()` 建 TB/report/note/wp/aux/合并/表间/数据质量
 *   **全局五域树**（`acnrDrivenTree`，§1 #6 实测），与右栏「当前页公式」口径错位 ——
 *   用户在某一张 sheet 上打开公式管理，左栏却列出全平台所有 sheet 的地址。
 *
 * 本模块把左栏默认行为收敛为**只显精确当前 sheet 的 `addr_id`**（ADR-FMC-05）：
 *   - 默认模式 = 当前页 anchors：据 `{project_id, wp_id, sheet_uid}` 调当前 sheet 的
 *     anchors（`GET /api/acnr/anchors?wp_code&sheet` 即 `useAcnr().listCells`），
 *     只显属于精确当前 sheet（`{wp_code}/{sheet}` 命名空间）的 `addr_id`。
 *   - 「全局浏览」是**独立显式按钮**触发的模式，**不**作为缺上下文时的默认回退。
 *   - 当前页 location identity（project_id + wp_id + sheet_uid）**任一缺失 → fail-closed**：
 *     返回空集 + 显式告警，**不退回全局树**（ADR-FMC-05 硬约束）。
 *   - 左栏每行带同一 location identity（projectId/wpId/sheetUid），与右栏对齐。
 *   - 「全册上下文」（2026-12-13 修复）：从底稿页打开、但当前页没有单一 sheet 编码
 *     （底稿目录 / 完整 Excel / 附注页 / 坐标目录未登记的页）时，project_id + wp_id + wp_code
 *     齐备 ⇒ mode='whole-workbook'，左栏按 sheet 分组列**本底稿**全部页的地址（只限本册，
 *     不是全平台全局树）。只有连底稿身份都缺时才 fail-closed。
 *
 * 纯逻辑抽离（仿 Task 1.2 sheetIdentityMatch.ts / 1.4 formulaRowKind.ts）：本模块不依赖
 * 组件挂载、不发请求；anchors 数据由调用方（FormulaManagerDialog）经 useAcnr().listCells
 * 取得后传入，便于单测直接断言模式决策与树构建、变异反证。
 */

import type { AcnrCellEntry, AcnrSheetEntry } from '@/services/acnr/useAcnr'
import { isListedCell } from '@/services/acnr/cellListing'
import type { OwnSheetNode } from './ownSheetNodes'

/**
 * 左栏模式。current-sheet 为默认；whole-workbook 为底稿页的全册视图（本底稿全部页）；
 * global-browse 为显式按钮；fail-closed 为缺底稿身份兜底。
 */
export type LeftPanelMode = 'current-sheet' | 'whole-workbook' | 'global-browse' | 'fail-closed'

/** 当前页 location identity（左右栏每行共享的同一身份）。 */
export interface LocationIdentity {
  projectId: string
  wpId: string
  /** 当前 sheet 唯一标识（本仓口径 = 解析后的结构化 sheet_code，如 `E1-1`）。 */
  sheetUid: string
}

/** 左栏当前页 anchor 树节点（每行带同一 location identity）。 */
export interface LeftPanelAnchorNode {
  key: string
  label: string
  icon: string
  /** ACNR addr_id（精确当前 sheet 命名空间内）。 */
  _addrId: string
  /** 左右栏对齐用：同一 location identity 挂在每行。 */
  _identity: LocationIdentity
  /** cell 语义/地址元信息（供右侧或 tooltip 用）。 */
  _cellAddress?: string | null
  _semanticLabel?: string | null
}

/** 全册视图的 sheet 分组节点（本底稿的一页；子节点为该页 anchors）。 */
export interface LeftPanelSheetGroupNode {
  key: string
  label: string
  icon: string
  /** 该页的 ACNR sheet addr_id（如 `D1/D1-2`、共享页 `D0/D0-1`）。 */
  _addrId: string
  /** 该页的 location identity（sheetUid = 该页 sheet_code）。 */
  _identity: LocationIdentity
  /** 宿主底稿编码（加载公式恒按宿主实例，共享页也不例外）。 */
  _wpCode: string
  _sheetCode: string
  /** 标记：全册视图的页分组，点击即切到该页公式。 */
  _wbSheetGroup: true
  /** 该页登记地址数（> 0 时显示角标）。 */
  count?: number
  children: LeftPanelAnchorNode[]
}

export type LeftPanelNode = LeftPanelAnchorNode | LeftPanelSheetGroupNode

/** 左栏加载输入：当前页身份 + 宿主底稿编码（全册上下文判定用）。 */
export type LeftPanelIdentityInput = Partial<LocationIdentity> & { wpCode?: string }

/** 全册视图里一页的数据（sheet 目录条目 + 该页 anchors）。 */
export interface WorkbookSheetSource {
  sheet: AcnrSheetEntry
  cells: AcnrCellEntry[]
}

/** 左栏默认加载结果（current-sheet / whole-workbook / fail-closed）。 */
export interface LeftPanelLoadResult {
  mode: LeftPanelMode
  nodes: LeftPanelNode[]
  /** fail-closed 时的显式告警文案（非 fail-closed 为空串）。 */
  warning: string
  /** 命中的 location identity（current-sheet 模式有值；whole-workbook / fail-closed 为 null）。 */
  identity: LocationIdentity | null
}

/**
 * 判定当前页 location identity 是否完整（project_id + wp_id + sheet_uid 三者齐备）。
 * 任一为空/空白 → 不完整（调用方据此 fail-closed）。
 */
export function hasCompleteLocationIdentity(
  identity: Partial<LocationIdentity> | null | undefined,
): identity is LocationIdentity {
  if (!identity) return false
  const pid = (identity.projectId || '').trim()
  const wid = (identity.wpId || '').trim()
  const uid = (identity.sheetUid || '').trim()
  return !!pid && !!wid && !!uid
}

/**
 * 判定是否具备底稿（工作簿）身份：project_id + wp_id + wp_code 三者齐备。
 * 当前页没有单一 sheet 编码时，有此身份即为合法的「全册上下文」。
 */
export function hasWorkbookIdentity(identity: LeftPanelIdentityInput | null | undefined): boolean {
  if (!identity) return false
  return !!(identity.projectId || '').trim()
    && !!(identity.wpId || '').trim()
    && !!(identity.wpCode || '').trim()
}

/**
 * 决定左栏默认模式。
 *   - identity 完整 → 'current-sheet'（默认只显当前页 anchors）。
 *   - 无单一当前页但底稿身份齐备 → 'whole-workbook'（只列本底稿全部页）。
 *   - 其余 → 'fail-closed'（空集 + 告警，**不退全局树**）。
 * 注意：'global-browse' **不**由本函数产出 —— 它只能由用户点「全局浏览」按钮显式进入，
 * 故本函数永不返回 'global-browse'（避免缺身份被静默兜底成全局浏览）。
 */
export function decideLeftPanelMode(
  identity: LeftPanelIdentityInput | null | undefined,
): Exclude<LeftPanelMode, 'global-browse'> {
  if (hasCompleteLocationIdentity(identity)) return 'current-sheet'
  return hasWorkbookIdentity(identity) ? 'whole-workbook' : 'fail-closed'
}

/** fail-closed 告警文案（缺底稿身份，不列任何地址、不退全局）。 */
export function buildFailClosedWarning(
  identity: LeftPanelIdentityInput | null | undefined,
): string {
  const missing: string[] = []
  if (!(identity?.projectId || '').trim()) missing.push('项目')
  if (!(identity?.wpId || '').trim()) missing.push('底稿实例')
  if (!(identity?.sheetUid || '').trim() && !(identity?.wpCode || '').trim()) missing.push('底稿编码与当前页')
  const miss = missing.length ? missing.join('、') : '当前页身份'
  return (
    `缺少${miss}标识，无法定位当前页地址 —— 左栏已置空（不回退全局地址树）。` +
    `请从目标底稿页面打开公式管理，或点「全局浏览」查看全平台地址。`
  )
}

/**
 * 从当前 sheet 的 anchors（`useAcnr().listCells` 返回的 AcnrCellEntry[]）构建左栏节点。
 * 每个节点带同一 location identity（左右栏对齐）；anchors 本就来自
 * `GET /api/acnr/anchors?wp_code&sheet`，命名空间已是精确当前 sheet（`{wp_code}/{sheet}`）。
 *
 * 防御：丢弃无 addr_id 的条目、deprecated 条目（目录已弃用的坐标不进当前页选址）。
 */
export function buildCurrentSheetAnchorNodes(
  cells: AcnrCellEntry[] | null | undefined,
  identity: LocationIdentity,
): LeftPanelAnchorNode[] {
  if (!Array.isArray(cells) || !cells.length) return []
  const nodes: LeftPanelAnchorNode[] = []
  const seen = new Set<string>()
  for (const c of cells) {
    const addrId = (c?.addr_id || '').trim()
    if (!addrId) continue
    if (!isListedCell(c)) continue
    if (seen.has(addrId)) continue
    seen.add(addrId)
    const label = (c.cell_label || c.cell_address || addrId) as string
    nodes.push({
      key: `anchor_${addrId}`,
      label,
      icon: '',
      _addrId: addrId,
      _identity: identity,
      _cellAddress: c.cell_address ?? null,
      _semanticLabel: c.semantic_label ?? null,
    })
  }
  return nodes
}

function normalizeCode(value: string | null | undefined): string {
  return (value || '').trim().toLowerCase().replace(/—/g, '-').replace(/_/g, '-')
}

/**
 * 从 ACNR sheet 目录挑出本底稿的全部页（只限本册，不含别的底稿）。
 *
 * - 宿主下发了 render-config 的 sheet 集（hostSheetCodes）：以它为准、按它的顺序（= 页签顺序）；
 *   跨循环共享页（D1 册里的 D0-*）的目录父是别的底稿，也靠它认成本册内页。
 * - 未下发：退回 `parent_wp_code === wpCode`，排除「底稿自身作为子 sheet」的占位条目（D1/D1）。
 * 同一 sheet_code 只取一条。
 */
export function selectWorkbookSheets(
  sheets: AcnrSheetEntry[] | null | undefined,
  wpCode: string,
  hostSheetCodes?: string[] | null,
): AcnrSheetEntry[] {
  if (!Array.isArray(sheets) || !sheets.length) return []
  const want = normalizeCode(wpCode)
  if (!want) return []
  const wpSheets = sheets.filter((s) => s?.domain === 'wp' && !!(s.sheet_code || '').trim())
  const host = (hostSheetCodes || []).map(normalizeCode).filter(Boolean)
  const picked: AcnrSheetEntry[] = []
  const seen = new Set<string>()
  if (host.length) {
    for (const code of host) {
      if (seen.has(code)) continue
      const own = wpSheets.filter((s) => normalizeCode(s.sheet_code) === code)
      // 同编码多条时优先本册父底稿的条目
      const entry = own.find((s) => normalizeCode(s.parent_wp_code) === want) || own[0]
      if (!entry) continue
      seen.add(code)
      picked.push(entry)
    }
    return picked
  }
  for (const s of wpSheets) {
    const code = normalizeCode(s.sheet_code)
    if (normalizeCode(s.parent_wp_code) !== want || code === want || seen.has(code)) continue
    seen.add(code)
    picked.push(s)
  }
  return picked
}

/**
 * 全册视图左栏：每页一个分组节点（子节点为该页 anchors），每行带该页自己的 location identity。
 * 分组 key 用 `wp_` 前缀 + `_wpCode/_sheetCode`，点击时与全局底稿树一样切到该页公式。
 */
export function buildWholeWorkbookNodes(
  sources: WorkbookSheetSource[] | null | undefined,
  base: { projectId: string; wpId: string; wpCode: string },
  ownNodes: OwnSheetNode[] = [],
): LeftPanelSheetGroupNode[] {
  const groups = (Array.isArray(sources) ? sources : []).map(({ sheet, cells }) => {
    const sheetCode = sheet.sheet_code
    const identity: LocationIdentity = { projectId: base.projectId, wpId: base.wpId, sheetUid: sheetCode }
    const children = buildCurrentSheetAnchorNodes(cells, identity)
    return {
      key: `wp_wbsheet_${normalizeCode(sheetCode).replace(/-/g, '_')}`,
      label: sheet.display_label || sheetCode,
      icon: '',
      _addrId: sheet.addr_id,
      _identity: identity,
      _wpCode: base.wpCode,
      _sheetCode: sheetCode,
      _wbSheetGroup: true as const,
      ...(children.length ? { count: children.length } : {}),
      children,
    }
  })
  // 后端声明的独立节点（坐标目录里没有的表，见 ownSheetNodes.ts）：追加在本册各页之后，没有地址子节点
  const seen = new Set(groups.map((g) => g._sheetCode))
  for (const n of ownNodes) {
    if (seen.has(n.sheetCode)) continue
    seen.add(n.sheetCode)
    groups.push({
      key: `wp_wbsheet_${normalizeCode(n.sheetCode).replace(/-/g, '_')}`,
      label: n.label,
      icon: '',
      _addrId: '',
      _identity: { projectId: base.projectId, wpId: base.wpId, sheetUid: n.sheetCode },
      _wpCode: base.wpCode,
      _sheetCode: n.sheetCode,
      _wbSheetGroup: true as const,
      children: [],
    })
  }
  return groups
}

/**
 * 左栏默认加载的唯一入口：据 identity 产出 current-sheet / whole-workbook / fail-closed。
 *
 * - identity 完整：mode='current-sheet'，nodes=当前页 anchors（每行带 identity），warning=''。
 * - 无单一当前页但底稿身份齐备：mode='whole-workbook'，nodes=本底稿各页分组（workbookLoader 取）。
 * - 底稿身份也不齐：mode='fail-closed'，nodes=[]，warning=显式告警，identity=null。
 *   **绝不**在此退回全局树（全局浏览只能走 buildGlobalBrowse* 的显式按钮）。
 *
 * @param identity 当前页 location identity（project_id/wp_id/sheet_uid）+ 宿主 wp_code
 * @param cellsLoader 异步取当前 sheet anchors 的函数（注入 useAcnr().listCells 以便单测）
 * @param workbookLoader 异步取本底稿全部页及其 anchors 的函数（全册上下文用）
 * @param ownNodes 后端声明的独立节点（全册视图追加在本册各页之后）
 */
export async function loadCurrentSheetLeftPanel(
  identity: LeftPanelIdentityInput | null | undefined,
  cellsLoader: () => Promise<AcnrCellEntry[]>,
  workbookLoader?: () => Promise<WorkbookSheetSource[]>,
  ownNodes: OwnSheetNode[] = [],
): Promise<LeftPanelLoadResult> {
  const mode = decideLeftPanelMode(identity)
  if (mode === 'whole-workbook') {
    const sources = workbookLoader ? await workbookLoader() : []
    return {
      mode,
      nodes: buildWholeWorkbookNodes(sources, {
        projectId: (identity!.projectId || '').trim(),
        wpId: (identity!.wpId || '').trim(),
        wpCode: (identity!.wpCode || '').trim(),
      }, ownNodes),
      warning: '',
      identity: null,
    }
  }
  if (!hasCompleteLocationIdentity(identity)) {
    return {
      mode: 'fail-closed',
      nodes: [],
      warning: buildFailClosedWarning(identity),
      identity: null,
    }
  }
  // 左右栏对齐的身份只含三键（wpCode 只用于全册判定，不挂到每行）
  const sheetIdentity: LocationIdentity = {
    projectId: identity.projectId,
    wpId: identity.wpId,
    sheetUid: identity.sheetUid,
  }
  const cells = await cellsLoader()
  return {
    mode: 'current-sheet',
    nodes: buildCurrentSheetAnchorNodes(cells, sheetIdentity),
    warning: '',
    identity: sheetIdentity,
  }
}
