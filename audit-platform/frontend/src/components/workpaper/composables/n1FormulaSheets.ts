/**
 * N1 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["N1"] 读本表）。
 *
 * 键 = 宿主 GtN1 的 currentSheet 分发键；底稿目录不挂公式，不进表。
 * 值 = 默认页签名（宿主 currentSheet 判定所认的名字）。
 * 不放进 n1SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const N1_FORMULA_SHEET_MAP: Record<string, string> = {
  'N1A': 'N1A',
  'N1-1': 'N1-1',
  'N1-2': 'N1-2',
  'N1-4': 'N1-4',
  'N1-5': 'N1-5',
}
