/**
 * J1 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["J1"] 读本表）。
 *
 * 键 = 宿主 GtJ1EmployeeCompensation 的 currentSheet 分发键（宿主用原名键：J1附注(上市) / J1附注(国企) / IPO-tips）；
 * 底稿目录 J1-index 不挂公式，不进表。值 = 默认页签名（模板「J1 应付职工薪酬.xlsx」的页签名）。
 * 不放进 j1SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const J1_FORMULA_SHEET_MAP: Record<string, string> = {
  'J1A': '应付职工薪酬实质性程序表 J1A',
  'J1-1': '审定表J1-1',
  'J1-2': '明细表J1-2',
  'J1-3': '调整分录汇总表J1-3',
  'J1-4': '月度分析表J1-4',
  'J1-5': '与同行业对比分析表J1-5',
  'J1-6': '计提情况检查表J1-6',
  'J1-7': '分配情况检查表J1-7',
  'J1-8': '检查表J1-8',
  'J1-9': '非货币性福利检查表J1-9',
  'J1-10': '辞退福利检查表J1-10',
  'J1附注(上市)': '附注披露信息（上市公司）',
  'J1附注(国企)': '附注披露信息（国有企业）',
  'IPO-tips': 'IPO企业薪酬审计提示',
}