/**
 * G13 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G13"] 读本表）。
 *
 * 键 = 宿主 GtG13 的 currentSheet 分发键（G13SheetLabels.ts 的 extractG13SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G13_SHEET_LABEL_MAP）。
 * 不放进 g13SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G13_SHEET_LABEL_MAP } from './g13SheetLabels'

export const G13_FORMULA_SHEET_MAP: Record<string, string> = {
  'G13A': G13_SHEET_LABEL_MAP.G13A,
  'G13-1': G13_SHEET_LABEL_MAP['G13-1'],
  'G13-2': G13_SHEET_LABEL_MAP['G13-2'],
  'G13-3': G13_SHEET_LABEL_MAP['G13-3'],
  'G13-跨源': '跨底稿勾稽G13-跨源',
  附注上市: G13_SHEET_LABEL_MAP['附注上市'],
  附注国企: G13_SHEET_LABEL_MAP['附注国企'],
}
