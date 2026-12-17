/**
 * I3 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["I3"] 读本表）。
 *
 * 键 = 宿主 GtI3Goodwill 的 currentSheet 分发键；底稿目录 I3 不挂公式，不进表。
 * 「参考数据」（市场平均收益率 2017）是 OO fallback 只读参考页，不挂公式，不进表。
 * 值 = 默认页签名（模板「I3 商誉.xlsx」的页签名）。
 * 不放进 i3SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const I3_FORMULA_SHEET_MAP: Record<string, string> = {
  'I3A': '商誉实质性程序 I3A',
  'I3-1': '审定表I3-1',
  'I3-2': '明细表I3-2',
  'I3-3': '调整分录汇总I3-3',
  'I3-4': '入账价值测算表I3-4',
  'I3-5': '针对性检查表I3-5',
  'I3-6': '商誉减值测试I3-6',
  'I3-7': '可收回金额测试I3-7',
  'I3-8': '复核公司减值测试过程及结论I3-8',
  附注上市: '附注披露（上市公司）',
  附注国企: '附注披露（国有企业）',
}