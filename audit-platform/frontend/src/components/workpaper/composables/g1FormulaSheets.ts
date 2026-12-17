/**
 * G1 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G1"] 读本表）。
 *
 * 键 = 宿主 GtG1 的 currentSheet 分发键（G1SheetLabels.ts 的 extractG1SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G1_SHEET_LABEL_MAP）。
 * 不放进 g1SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G1_SHEET_LABEL_MAP } from './g1SheetLabels'

export const G1_FORMULA_SHEET_MAP: Record<string, string> = {
  'G1A': G1_SHEET_LABEL_MAP.G1A,
  'G1-1': G1_SHEET_LABEL_MAP['G1-1'],
  'G1-2': G1_SHEET_LABEL_MAP['G1-2'],
  'G1-3': G1_SHEET_LABEL_MAP['G1-3'],
  'G1-4': G1_SHEET_LABEL_MAP['G1-4'],
  'G1-5': G1_SHEET_LABEL_MAP['G1-5'],
  'G1-6': G1_SHEET_LABEL_MAP['G1-6'],
  'G1-7': G1_SHEET_LABEL_MAP['G1-7'],
  'G1-8': G1_SHEET_LABEL_MAP['G1-8'],
  'G1-9': G1_SHEET_LABEL_MAP['G1-9'],
  'G1-10': G1_SHEET_LABEL_MAP['G1-10'],
  'G1-11': G1_SHEET_LABEL_MAP['G1-11'],
  'G1-12': G1_SHEET_LABEL_MAP['G1-12'],
  'G1-13': G1_SHEET_LABEL_MAP['G1-13'],
  'G1-14': G1_SHEET_LABEL_MAP['G1-14'],
  附注上市: G1_SHEET_LABEL_MAP['附注上市'],
  附注国企: G1_SHEET_LABEL_MAP['附注国企'],
}
