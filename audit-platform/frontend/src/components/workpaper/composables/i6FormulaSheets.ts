/**
 * I6 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["I6"] 读本表）。
 *
 * 键 = 宿主 GtI6ResearchDevelopmentExpense 的 currentSheet 分发键；底稿目录 I6 不挂公式，不进表。
 * 值 = 默认页签名（模板「I6 研发费用.xlsx」的页签名）。
 * 不放进 i6SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const I6_FORMULA_SHEET_MAP: Record<string, string> = {
  'I6A': '研发费用实质性程序 I6A',
  'I6-1': '审定表I6-1',
  'I6-2': '明细表I6-2',
  'I6-3': '调整分录汇总I6-3',
  'I6-4': '其他针对性检查表I6-4',
  'I6-5': '截止性测试（账到单据）I6-5',
  'I6-6': '截止性测试（单据到账）I6-6',
  附注上市: '附注披露（上市公司）',
  附注国企: '附注披露（国有企业）',
}