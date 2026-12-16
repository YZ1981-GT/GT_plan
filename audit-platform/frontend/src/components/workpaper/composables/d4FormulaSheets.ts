/**
 * D4 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["D4"] 读本表）。
 *
 * 键 = 宿主 GtD4OperatingRevenue 的 currentSheet 分发键（宿主 KNOWN_HTML_SHEETS 由本表派生）；
 * 主入口 D4 不挂公式，不进表。值 = 默认页签名（取自 D4_SHEET_LABEL_MAP）。
 *
 * 不放进 d4SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { D4_SHEET_LABEL_MAP } from './d4SheetLabels'

const L = D4_SHEET_LABEL_MAP

export const D4_FORMULA_SHEET_MAP: Record<string, string> = {
  D4A: L.D4A,
  'D4-1': L['D4-1'],
  'D4-2': L['D4-2'],
  'D4-3': L['D4-3'],
  'D4-4': L['D4-4'],
  'D4-5': L['D4-5'],
  'D4-6': L['D4-6'],
  'D4-7': L['D4-7'],
  'D4-8': L['D4-8'],
  'D4-9': L['D4-9'],
  'D4-10': L['D4-10'],
  'D4-11': L['D4-11'],
  'D4-12': L['D4-12'],
  'D4-13': L['D4-13'],
  'D4-14': L['D4-14'],
  'D4-15': L['D4-15'],
  'D4-16': L['D4-16'],
  'D4-17': L['D4-17'],
  'D4-18': L['D4-18'],
  'D4-19': L['D4-19'],
  'D4-20': L['D4-20'],
  'D4-21': L['D4-21'],
  'D4-22A': L['D4-22A'],
  'D4-22': L['D4-22'],
  'D4-23': L['D4-23'],
  'D4-24': L['D4-24'],
  'D4-25': L['D4-25'],
  'D4-26': L['D4-26'],
  'D4-27': L['D4-27'],
  'D4-28': L['D4-28'],
  'D4-29': L['D4-29'],
  'D4-30': L['D4-30'],
  'D4-31': L['D4-31'],
  'D4-31T': L['D4-31T'],
  'D4-32': L['D4-32'],
  'D4-33': L['D4-33'],
  'D4-34': L['D4-34'],
  'D4-35': L['D4-35'],
  'D4-36': L['D4-36'],
  附注上市: L['D4-附注上市'],
  附注国企: L['D4-附注国企'],
}
