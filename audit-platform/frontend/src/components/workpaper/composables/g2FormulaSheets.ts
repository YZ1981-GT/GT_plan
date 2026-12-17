/**
 * G2 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G2"] 读本表）。
 *
 * 键 = 宿主 GtG2 的 currentSheet 分发键（G2SheetLabels.ts 的 extractG2SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G2_SHEET_LABEL_MAP）。
 * 不放进 g2SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G2_SHEET_LABEL_MAP } from './g2SheetLabels'

export const G2_FORMULA_SHEET_MAP: Record<string, string> = {
  'G2A': G2_SHEET_LABEL_MAP.G2A,
  'G2-1': G2_SHEET_LABEL_MAP['G2-1'],
  'G2-2': G2_SHEET_LABEL_MAP['G2-2'],
  'G2-3': G2_SHEET_LABEL_MAP['G2-3'],
  'G2-4': G2_SHEET_LABEL_MAP['G2-4'],
  'G2-5': G2_SHEET_LABEL_MAP['G2-5'],
  'G2-6': G2_SHEET_LABEL_MAP['G2-6'],
  'G2-7': G2_SHEET_LABEL_MAP['G2-7'],
  'G2-8': G2_SHEET_LABEL_MAP['G2-8'],
  'G2-ECL': G2_SHEET_LABEL_MAP['G2-ECL'],
  附注上市: G2_SHEET_LABEL_MAP['附注上市'],
  附注国企: G2_SHEET_LABEL_MAP['附注国企'],
}
