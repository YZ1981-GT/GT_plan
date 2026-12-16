/**
 * F5 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["F5"] 读本表）。
 *
 * 键 = 宿主 GtF5CostOfSales 的 currentSheet 分发键（页签名里的 F5A / F5-n，即模板里 `currentSheet === 'X'` 的各分支）；
 * 底稿目录不挂公式，不进表；F5 没有附注页签。值 = 默认页签名：F5 没有 f5SheetLabels.ts，取模板「F5 营业成本.xlsx」的页签名
 * （F5-1 模板页签名就是「营业务成本审定表F5-1」，照抄不改）。
 *
 * 不放进 *SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const F5_FORMULA_SHEET_MAP: Record<string, string> = {
  F5A: '营业成本实质性程序表F5A',
  'F5-1': '营业务成本审定表F5-1',
  'F5-2': '主营业务成本月度明细表F5-2',
  'F5-3': '其他业务成本明细表F5-3',
  'F5-4': '调整分录汇总F5-4',
  'F5-5': '与上年度比较分析表F5-5',
  'F5-6': '销售数量与结转成本数量核对明细表F5-6',
  'F5-7': '成本倒轧表F5-7',
  'F5-8': '重大调整核查表F5-8',
}
