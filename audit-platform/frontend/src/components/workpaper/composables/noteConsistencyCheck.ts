/**
 * noteConsistencyCheck — 附注一致性校对纯函数（共享）
 *
 * 披露表同步到附注后，只读比对附注现存合计行 vs 本页合计，
 * 以发现"同步了但附注侧残留旧行致合计不一致"的差异。
 */
import { ElMessage } from 'element-plus'
import { getDisclosureNoteDetail } from '@/services/auditPlatformApi'
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'

/** 要比对的附注表与列：底稿同步写的是 `table_data.sub_table_data[表名]`，合计行按列名取数 */
export interface NoteTotalTarget {
  table: string
  field: string
}

const isTotalRow = (r: any): boolean =>
  Boolean(r?.is_total) || String(r?.label ?? '').replace(/[\s\u3000]+/g, '') === '合计'

/**
 * 附注现存合计。
 *
 * 给了 `target` 先读底稿同步写入的 `sub_table_data[表名]`：取最后一个合计行（账龄表「小计」行也带 is_total，
 * 合计在后）的该列。原先只读 `_tables` / 顶层 `rows`，而底稿同步的章节 `_tables` 只是模板骨架 ⇒ 恒取不到合计、
 * 校对恒报「暂无可比对的合计行」。没有该表时退回旧读法（手工编辑的附注）：取第一个合计行的第一个非零数值。
 */
export function pickNoteTotal(detail: any, target?: NoteTotalTarget): number | null {
  const td = detail?.table_data
  const synced = target ? td?.sub_table_data?.[target.table] : undefined
  if (Array.isArray(synced)) {
    const totals = synced.filter(isTotalRow)
    const row = totals[totals.length - 1]
    const n = Number(row?.[target!.field])
    return row && Number.isFinite(n) ? n : null
  }
  const tables: any[] = Array.isArray(td?._tables) ? td._tables : []
  const candidates = tables.length > 0
    ? tables
    : (Array.isArray(td?.rows) ? [{ rows: td.rows }] : [])
  for (const t of candidates) {
    const rows: any[] = Array.isArray(t?.rows) ? t.rows : []
    const totalRow = rows.find(isTotalRow)
    if (!totalRow) continue
    const values: any[] = Array.isArray(totalRow.values) ? totalRow.values : []
    for (const v of values) {
      const n = Number(v)
      if (Number.isFinite(n) && n !== 0) return n
    }
  }
  return null
}

export interface NoteCheckResult {
  status: 'ok' | 'diff' | 'missing' | 'error'
  message: string
}

const fmt = (v: number) => v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

/**
 * 校对附注合计 vs 本页合计。
 * @param projectId - 项目 ID
 * @param year - 审计年度（项目没填为 null ⇒ 不读附注，回 error 并写明去填年度）
 * @param noteSection - 附注章节号（如 五、4）
 * @param pageTotal - 本页期末合计（由各组件提供）
 * @param silent - true=仅返回结果不弹消息；false=弹 ElMessage
 * @param target - 比对的附注表与列（底稿同步写入的子表）
 */
export async function checkNoteConsistencyGeneric(
  projectId: string,
  year: number | null,
  noteSection: string,
  pageTotal: number,
  silent = true,
  target?: NoteTotalTarget,
): Promise<NoteCheckResult> {
  const done = (r: NoteCheckResult): NoteCheckResult => {
    if (!silent && r.status === 'ok') ElMessage.success(r.message)
    else if (!silent) ElMessage.warning(r.message)
    return r
  }
  if (year == null) return done({ status: 'error', message: MISSING_AUDIT_YEAR_MESSAGE })
  try {
    const detail = await getDisclosureNoteDetail(projectId, year, noteSection)
    const noteTotal = pickNoteTotal(detail, target)
    if (noteTotal === null) {
      return done({ status: 'missing', message: `附注「${noteSection}」暂无可比对的合计行（尚未同步或附注为空）` })
    }
    if (Math.abs(noteTotal - pageTotal) <= 0.01) {
      return done({ status: 'ok', message: `附注现存合计 ${fmt(noteTotal)} 与本页合计一致` })
    }
    return done({
      status: 'diff',
      message: `附注现存合计 ${fmt(noteTotal)} 与本页合计 ${fmt(pageTotal)} 不一致（差异 ${fmt(noteTotal - pageTotal)}）：`
        + '附注可能被手工修改，或本页改动尚未同步',
    })
  } catch {
    return done({ status: 'error', message: '读取附注数据失败（附注可能尚未生成）' })
  }
}
