/**
 * G10 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G10"] 读本表）。
 *
 * 键 = 宿主 GtG10 的 currentSheet 分发键（G10SheetLabels.ts 的 extractG10SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G10_SHEET_LABEL_MAP）。
 * 不放进 g10SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G10_SHEET_LABEL_MAP } from './g10SheetLabels'

export const G10_FORMULA_SHEET_MAP: Record<string, string> = {
  'G10A': G10_SHEET_LABEL_MAP.G10A,
  'G10-1': G10_SHEET_LABEL_MAP['G10-1'],
  'G10-2': G10_SHEET_LABEL_MAP['G10-2'],
  'G10-3': G10_SHEET_LABEL_MAP['G10-3'],
  'G10-4': G10_SHEET_LABEL_MAP['G10-4'],
  'G10-5': G10_SHEET_LABEL_MAP['G10-5'],
  'G10-6': G10_SHEET_LABEL_MAP['G10-6'],
  'G10-7': G10_SHEET_LABEL_MAP['G10-7'],
  'G10-8': G10_SHEET_LABEL_MAP['G10-8'],
  附注上市: G10_SHEET_LABEL_MAP['附注上市'],
  附注国企: G10_SHEET_LABEL_MAP['附注国企'],
}
