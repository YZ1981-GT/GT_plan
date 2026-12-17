/**
 * J2 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["J2"] 读本表）。
 *
 * 键 = 宿主 GtJ2DefinedBenefitPlan 的 currentSheet 分发键（宿主用原名键：底稿目录 / J2附注(上市) / J2附注(国企)）；
 * 底稿目录不进表。值 = 默认页签名（模板「J2 长期应付职工薪酬-设定受益计划净资产.xlsx」的页签名）。
 * 不放进 j2SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const J2_FORMULA_SHEET_MAP: Record<string, string> = {
  'J2A': '长期应付职工薪酬实质性程序表 J2A',
  'J2-1': '审定表J2-1',
  'J2-2': '明细表J2-2',
  'J2-3': '调整分录汇总表J2-3',
  'J2-4': '计提情况检查表J2-4',
  'J2附注(上市)': '附注披露信息（上市公司）',
  'J2附注(国企)': '附注披露信息（国有企业）',
}