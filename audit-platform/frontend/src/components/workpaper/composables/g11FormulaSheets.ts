/**
 * G11 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G11"] 读本表）。
 *
 * 键 = 宿主 GtG11 的 currentSheet 分发键（G11SheetLabels.ts 的 extractG11SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G11_SHEET_LABEL_MAP）。
 * 不放进 g11SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G11_SHEET_LABEL_MAP } from './g11SheetLabels'

export const G11_FORMULA_SHEET_MAP: Record<string, string> = {
  'G11A': G11_SHEET_LABEL_MAP.G11A,
  'G11-1': G11_SHEET_LABEL_MAP['G11-1'],
  'G11-2': G11_SHEET_LABEL_MAP['G11-2'],
  'G11-3': G11_SHEET_LABEL_MAP['G11-3'],
  'G11-4': G11_SHEET_LABEL_MAP['G11-4'],
  'G11-5': G11_SHEET_LABEL_MAP['G11-5'],
  附注上市: G11_SHEET_LABEL_MAP['附注上市'],
  附注国企: G11_SHEET_LABEL_MAP['附注国企'],
}
