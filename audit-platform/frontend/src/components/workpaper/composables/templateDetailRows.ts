/**
 * 模板驱动固定行明细表（M3-2 / M5-2 / M7-2）的落库与还原。
 *
 * 三张表都是固定行数、列来自生成文件 `mCycleDetailColumns.generated.ts`，行标签是行身份。
 * 页面保存的唯一形态是 `M{n}-2-row-{position}-data`（position 从 1 起）的 remark JSON，
 * 键就是 provider 声明的 jsonKey（M3 的前缀多一层：`M3-M3-2-row-`）。
 *
 * 还原按数字行序（`row-10` 在 `row-2` 之后），缺行用空行补齐；行标签是模板身份，
 * 库里存的行标签一律以模板为准（用户在留白行填的名称保留）。
 * 纯函数，不访问接口。
 */
import { M_CYCLE_DETAIL_COLUMNS, type MCycleDetailField } from '../m-cycle/mCycleDetailColumns.generated'

export type TemplateDetailRow = Record<string, string | number | null>

export interface TemplateDetailItem {
  remark: string | null
  conclusion: string | null
}

export interface TemplateDetailSheet {
  entry: 'M3' | 'M5' | 'M7'
  /** 条目键前缀（含末尾短横线） */
  itemPrefix: string
  rowLabels: string[]
  editableFields: MCycleDetailField[]
  /** 第一列（行标签列）的 jsonKey */
  labelKey: string
}

const ENTRIES = ['M3', 'M5', 'M7'] as const

/** 条目键前缀：与各 composable 的 `debouncedSave` 字面量逐字一致。 */
const ITEM_PREFIXES: Record<(typeof ENTRIES)[number], string> = {
  M3: 'M3-M3-2-row-',
  M5: 'M5-2-row-',
  M7: 'M7-2-row-',
}

export function templateDetailSheet(entry: 'M3' | 'M5' | 'M7'): TemplateDetailSheet {
  const sheet = M_CYCLE_DETAIL_COLUMNS[entry]
  const editableFields = (sheet?.fields ?? []).filter((field) => field.mode === 'editable')
  return {
    entry,
    itemPrefix: ITEM_PREFIXES[entry],
    rowLabels: sheet?.rowLabels ?? [],
    editableFields,
    labelKey: editableFields[0]?.jsonKey ?? 'projectName',
  }
}

/** 旧 M5 导入写在 conclusion 里的整行。能对上页面列的才留下。 */
export function legacyM5Remark(conclusion: string): string | null {
  try {
    const raw = JSON.parse(conclusion) as Record<string, unknown>
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
    const transfer = Number(raw.capital_transfer) || 0
    const offset = Number(raw.loss_offset) || 0
    const methods = [transfer ? '转增资本' : '', offset ? '弥补亏损' : ''].filter(Boolean)
    return JSON.stringify({
      itemName: String(raw.item_name || raw.category || ''),
      priorOpening: Number(raw.begin) || 0,
      increaseAmount: Number(raw.accrual) || 0,
      decreaseAmount: transfer + offset,
      decreaseMethod: methods.join('、'),
    })
  } catch {
    return null
  }
}

/** 第 position 行（从 1 起）的条目键。前缀必须与各 composable 里 `debouncedSave` 的字面量一致。 */
export function templateDetailItemId(prefix: string, position: number): string {
  return `${prefix}${position}-data`
}

/** 按模板固定行标签建空行（行标签写入第一列，留白行保持空）。 */
export function createTemplateEmptyRows(sheet: TemplateDetailSheet): TemplateDetailRow[] {
  return sheet.rowLabels.map((label, index) => {
    const row: TemplateDetailRow = { key: `${sheet.entry.toLowerCase()}-fixed-${index}` }
    for (const field of sheet.editableFields) row[field.jsonKey] = field.valueType === 'amount' ? 0 : ''
    if (label) row[sheet.labelKey] = label
    return row
  })
}

function rowItemPattern(sheet: TemplateDetailSheet): RegExp {
  return new RegExp(`^${sheet.itemPrefix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}([0-9]+)-data$`)
}

function asRow(raw: unknown, fallbackKey: string): TemplateDetailRow | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  return { ...(raw as TemplateDetailRow), key: String((raw as TemplateDetailRow).key ?? fallbackKey) }
}

/**
 * 从 checklist_responses 还原固定行。
 *
 * 按数字行序取前 N 行（N = 模板行数），缺的位置用空行补；超出模板行数的条目不回显
 * （模板没有这些行位）。行标签列以模板为准：模板有标签就写死，留白行保留库里的值。
 */
export function restoreTemplateDetailRows(
  sheet: TemplateDetailSheet,
  responses: Iterable<[string, TemplateDetailItem]>,
): TemplateDetailRow[] {
  const pattern = rowItemPattern(sheet)
  const stored = new Map<number, TemplateDetailRow>()
  for (const [itemId, item] of responses) {
    const match = pattern.exec(itemId)
    if (!match) continue
    const raw = item.remark || item.conclusion
    if (!raw) continue
    try {
      const row = asRow(JSON.parse(raw), `${sheet.entry.toLowerCase()}-stored-${match[1]}`)
      if (row) stored.set(Number(match[1]), row)
    } catch { /* 坏 JSON 不回显 */ }
  }
  return createTemplateEmptyRows(sheet).map((empty, index) => {
    const row = stored.get(index + 1)
    if (!row) return empty
    const merged: TemplateDetailRow = { ...empty, ...row }
    const label = sheet.rowLabels[index]
    if (label) merged[sheet.labelKey] = label
    return merged
  })
}
