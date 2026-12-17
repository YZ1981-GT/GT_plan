/**
 * G9 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G9"] 读本表）。
 *
 * 键 = 宿主 GtG9 的 currentSheet 分发键（G9SheetLabels.ts 的 extractG9SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G9_SHEET_LABEL_MAP）。
 * 不放进 g9SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G9_SHEET_LABEL_MAP } from './g9SheetLabels'

export const G9_FORMULA_SHEET_MAP: Record<string, string> = {
  'G9A': G9_SHEET_LABEL_MAP.G9A,
  'G9-1': G9_SHEET_LABEL_MAP['G9-1'],
  'G9-2': G9_SHEET_LABEL_MAP['G9-2'],
  'G9-3': G9_SHEET_LABEL_MAP['G9-3'],
  'G9-4': G9_SHEET_LABEL_MAP['G9-4'],
  'G9-5': G9_SHEET_LABEL_MAP['G9-5'],
  'G9-6': G9_SHEET_LABEL_MAP['G9-6'],
  'G9-调整': '借贷平衡校验G9-调整',
  附注上市: G9_SHEET_LABEL_MAP['附注上市'],
  附注国企: G9_SHEET_LABEL_MAP['附注国企'],
}
