/**
 * I5 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["I5"] 读本表）。
 *
 * 键 = 宿主 GtI5OtherNoncurrentAssets 的 currentSheet 分发键；底稿目录 I5 不挂公式，不进表。
 * 值 = 默认页签名（模板「I5 其他非流动资产.xlsx」的页签名）。
 * 不放进 i5SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const I5_FORMULA_SHEET_MAP: Record<string, string> = {
  'I5A': '其他非流动资产实质性程序 I5A',
  'I5-1': '审定表I5-1',
  'I5-2': '明细表I5-2',
  'I5-3': '调整分录汇总I5-3',
  'I5-4': '针对性检查表I5-4',
  附注上市: '附注披露（上市公司）',
  附注国企: '附注披露（国有企业）',
}