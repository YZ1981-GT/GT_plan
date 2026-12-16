/**
 * D7 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["D7"] 读本表）。
 *
 * 键 = 宿主 GtD7ContractLiabilities 的 currentSheet 分发键（宿主 KNOWN_HTML_SHEETS 由本表派生）；
 * 主入口 D7（底稿目录）不挂公式，不进表。值 = 默认页签名（取自 D7_SHEET_LABEL_MAP）。
 *
 * 不放进 d7SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { D7_SHEET_LABEL_MAP } from './d7SheetLabels'

export const D7_FORMULA_SHEET_MAP: Record<string, string> = {
  D7A: D7_SHEET_LABEL_MAP.D7A,
  'D7-1': D7_SHEET_LABEL_MAP['D7-1'],
  'D7-2': D7_SHEET_LABEL_MAP['D7-2'],
  'D7-3': D7_SHEET_LABEL_MAP['D7-3'],
  'D7-4': D7_SHEET_LABEL_MAP['D7-4'],
  'D7-5': D7_SHEET_LABEL_MAP['D7-5'],
  'D7-6': D7_SHEET_LABEL_MAP['D7-6'],
  'D7-7': D7_SHEET_LABEL_MAP['D7-7'],
  附注上市: D7_SHEET_LABEL_MAP['D7-附注上市'],
  附注国企: D7_SHEET_LABEL_MAP['D7-附注国企'],
}
