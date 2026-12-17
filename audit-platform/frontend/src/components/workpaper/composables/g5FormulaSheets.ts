/**
 * G5 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G5"] 读本表）。
 *
 * 键 = 宿主 GtG5 的 currentSheet 分发键（G5SheetLabels.ts 的 extractG5SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G5_SHEET_LABEL_MAP）。
 * 不放进 g5SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G5_SHEET_LABEL_MAP } from './g5SheetLabels'

export const G5_FORMULA_SHEET_MAP: Record<string, string> = {
  'G5A': G5_SHEET_LABEL_MAP.G5A,
  'G5-1': G5_SHEET_LABEL_MAP['G5-1'],
  'G5-2': G5_SHEET_LABEL_MAP['G5-2'],
  'G5-3': G5_SHEET_LABEL_MAP['G5-3'],
  'G5-4': G5_SHEET_LABEL_MAP['G5-4'],
  'G5-5': G5_SHEET_LABEL_MAP['G5-5'],
  'G5-6': G5_SHEET_LABEL_MAP['G5-6'],
  'G5-7': G5_SHEET_LABEL_MAP['G5-7'],
  'G5-8': G5_SHEET_LABEL_MAP['G5-8'],
  'G5-9': G5_SHEET_LABEL_MAP['G5-9'],
  'G5-10': G5_SHEET_LABEL_MAP['G5-10'],
  'G5-11': G5_SHEET_LABEL_MAP['G5-11'],
  'G5-12': G5_SHEET_LABEL_MAP['G5-12'],
  附注上市: G5_SHEET_LABEL_MAP['附注上市'],
  附注国企: G5_SHEET_LABEL_MAP['附注国企'],
}
