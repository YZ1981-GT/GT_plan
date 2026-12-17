/**
 * G14 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G14"] 读本表）。
 *
 * 键 = 宿主 GtG14 的 currentSheet 分发键（G14SheetLabels.ts 的 extractG14SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G14_SHEET_LABEL_MAP）。
 * 不放进 g14SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G14_SHEET_LABEL_MAP } from './g14SheetLabels'

export const G14_FORMULA_SHEET_MAP: Record<string, string> = {
  'G14A': G14_SHEET_LABEL_MAP.G14A,
  'G14-1': G14_SHEET_LABEL_MAP['G14-1'],
  'G14-2': G14_SHEET_LABEL_MAP['G14-2'],
  'G14-3': G14_SHEET_LABEL_MAP['G14-3'],
  附注上市: G14_SHEET_LABEL_MAP['附注上市'],
  附注国企: G14_SHEET_LABEL_MAP['附注国企'],
}
