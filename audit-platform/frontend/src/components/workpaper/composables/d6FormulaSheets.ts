/**
 * D6 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["D6"] 读本表）。
 *
 * 键 = 宿主 GtD6ContractAssets 的 currentSheet 分发键（宿主 KNOWN_HTML_SHEETS 由本表派生）；
 * 主入口 D6（底稿目录）不挂公式，不进表。值 = 默认页签名（取自 D6_SHEET_LABEL_MAP）。
 *
 * 不放进 d6SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { D6_SHEET_LABEL_MAP } from './d6SheetLabels'

export const D6_FORMULA_SHEET_MAP: Record<string, string> = {
  D6A: D6_SHEET_LABEL_MAP.D6A,
  'D6-1': D6_SHEET_LABEL_MAP['D6-1'],
  'D6-2': D6_SHEET_LABEL_MAP['D6-2'],
  'D6-3': D6_SHEET_LABEL_MAP['D6-3'],
  'D6-4': D6_SHEET_LABEL_MAP['D6-4'],
  'D6-5': D6_SHEET_LABEL_MAP['D6-5'],
  'D6-6': D6_SHEET_LABEL_MAP['D6-6'],
  'D6-7': D6_SHEET_LABEL_MAP['D6-7'],
  'D6-8': D6_SHEET_LABEL_MAP['D6-8'],
  'D6-9': D6_SHEET_LABEL_MAP['D6-9'],
  附注上市: D6_SHEET_LABEL_MAP['D6-附注上市'],
  附注国企: D6_SHEET_LABEL_MAP['D6-附注国企'],
}
