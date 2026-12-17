/**
 * M5 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["M5"] 读本表）。
 *
 * 键 = 宿主 GtM5 的 currentSheet 分发键；底稿目录不挂公式，不进表。
 * 值 = 默认页签名（宿主 currentSheet 判定所认的名字）。
 * 不放进 m5SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const M5_FORMULA_SHEET_MAP: Record<string, string> = {
  'M5A': 'M5A',
  'M5-1': 'M5-1',
  'M5-2': 'M5-2',
  'M5-3': 'M5-3',
  'M5-4': 'M5-4',
  'M5-5': 'M5-5',
  '附注上市': '附注披露信息（上市公司）',
  '附注国企': '附注披露信息（国有企业）',
}
