/**
 * N2 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["N2"] 读本表）。
 *
 * 键 = 宿主 GtN2 的 currentSheet 分发键；底稿目录不挂公式，不进表。
 * 值 = 默认页签名（宿主 currentSheet 判定所认的名字）。
 * 不放进 n2SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const N2_FORMULA_SHEET_MAP: Record<string, string> = {
  'N2A': 'N2A',
  'N2-1': 'N2-1',
  'N2-2': 'N2-2',
  'N2-8': 'N2-8',
  'N2-9': 'N2-9',
  'N2-10': 'N2-10',
}
