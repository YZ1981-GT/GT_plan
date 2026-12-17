/**
 * G8 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G8"] 读本表）。
 *
 * 键 = 宿主 GtG8 的 currentSheet 分发键（G8SheetLabels.ts 的 extractG8SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G8_SHEET_LABEL_MAP）。
 * 不放进 g8SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G8_SHEET_LABEL_MAP } from './g8SheetLabels'

export const G8_FORMULA_SHEET_MAP: Record<string, string> = {
  'G8A': G8_SHEET_LABEL_MAP.G8A,
  'G8-1': G8_SHEET_LABEL_MAP['G8-1'],
  'G8-2': G8_SHEET_LABEL_MAP['G8-2'],
  'G8-3': G8_SHEET_LABEL_MAP['G8-3'],
  'G8-4': G8_SHEET_LABEL_MAP['G8-4'],
  'G8-5': G8_SHEET_LABEL_MAP['G8-5'],
  'G8-6': G8_SHEET_LABEL_MAP['G8-6'],
  附注上市: G8_SHEET_LABEL_MAP['附注上市'],
  附注国企: G8_SHEET_LABEL_MAP['附注国企'],
}
