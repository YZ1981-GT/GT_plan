/**
 * D5 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["D5"] 读本表）。
 *
 * 键 = 宿主 GtD5ReceivablesFinancing 的 currentSheet 分发键（宿主 KNOWN_HTML_SHEETS 由本表派生）；
 * 主入口 D5（底稿目录）不挂公式，不进表。值 = 默认页签名（取自 D5_SHEET_LABEL_MAP）。
 *
 * 不放进 d5SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { D5_SHEET_LABEL_MAP } from './d5SheetLabels'

export const D5_FORMULA_SHEET_MAP: Record<string, string> = {
  D5A: D5_SHEET_LABEL_MAP.D5A,
  'D5-1': D5_SHEET_LABEL_MAP['D5-1'],
  'D5-2': D5_SHEET_LABEL_MAP['D5-2'],
  'D5-3': D5_SHEET_LABEL_MAP['D5-3'],
  'D5-4': D5_SHEET_LABEL_MAP['D5-4'],
  附注上市: D5_SHEET_LABEL_MAP['D5-附注上市'],
  附注国企: D5_SHEET_LABEL_MAP['D5-附注国企'],
}
