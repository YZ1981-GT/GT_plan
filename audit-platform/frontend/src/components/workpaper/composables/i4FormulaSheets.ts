/**
 * I4 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["I4"] 读本表）。
 *
 * 键 = 宿主 GtI4LongTermPrepaid 的 currentSheet 分发键；底稿目录 I4 不挂公式，不进表。
 * 值 = 默认页签名（模板「I4 长期待摊费用.xlsx」的页签名）。
 * 不放进 i4SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const I4_FORMULA_SHEET_MAP: Record<string, string> = {
  'I4A': '长期待摊费用实质性程序 I4A',
  'I4-1': '审定表I4-1',
  'I4-2': '明细表I4-2',
  'I4-3': '调整分录汇总I4-3',
  'I4-4': '摊销政策检查表I4-4',
  'I4-5': '针对性检查表I4-5',
  'I4-6': '摊销测算I4-6',
  'I4-7': '摊销测算表I4-7（工作量法）',
  附注上市: '附注披露（上市公司）',
  附注国企: '附注披露（国有企业）',
}