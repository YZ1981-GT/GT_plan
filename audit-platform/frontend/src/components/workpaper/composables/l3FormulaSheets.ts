/**
 * L3 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["L3"] 读本表）。
 *
 * 键 = 宿主 GtL3 的 currentSheet 分发键；底稿目录不挂公式，不进表。
 * 值 = 默认页签名（宿主 currentSheet 判定所认的名字）。
 * 不放进 l3SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const L3_FORMULA_SHEET_MAP: Record<string, string> = {
  'L3A': 'L3A',
  'L3-1': 'L3-1',
  'L3-2': 'L3-2',
  'L3-3': 'L3-3',
  'L3-4': 'L3-4',
  'L3-5': 'L3-5',
  'L3-8': 'L3-8',
  'L3-9': 'L3-9',
  '附注上市': '附注上市',
  '附注国企': '附注国企',
}
