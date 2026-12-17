/**
 * L1 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["L1"] 读本表）。
 *
 * 键 = 宿主 GtL1 的 currentSheet 分发键；底稿目录不挂公式，不进表。
 * 值 = 默认页签名（宿主 currentSheet 判定所认的名字）。
 * 不放进 l1SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const L1_FORMULA_SHEET_MAP: Record<string, string> = {
  'L1A': 'L1A',
  'L1-1': 'L1-1',
  'L1-2': 'L1-2',
  'L1-3': 'L1-3',
  'L1-4': 'L1-4',
  'L1-5': 'L1-5',
  'L1-7': 'L1-7',
  'L1-8': 'L1-8',
  '附注上市': '附注上市',
  '附注国企': '附注国企',
}
