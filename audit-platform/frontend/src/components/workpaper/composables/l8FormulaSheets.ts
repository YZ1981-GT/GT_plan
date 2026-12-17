/**
 * L8 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["L8"] 读本表）。
 *
 * 键 = 宿主 GtL8 的 currentSheet 分发键；底稿目录不挂公式，不进表。
 * 值 = 默认页签名（宿主 currentSheet 判定所认的名字）。
 * 不放进 l8SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const L8_FORMULA_SHEET_MAP: Record<string, string> = {
  'L8A': 'L8A',
  'L8-1': 'L8-1',
  'L8-2': 'L8-2',
  'L8-3': 'L8-3',
  'L8-4': 'L8-4',
  'L8-5': 'L8-5',
}
