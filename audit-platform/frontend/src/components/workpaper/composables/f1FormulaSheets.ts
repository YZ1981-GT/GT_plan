/**
 * F1 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["F1"] 读本表）。
 *
 * 键 = 宿主 GtF1Prepayment 的 currentSheet 分发键；主入口 F1（底稿目录）与兜底的完整 Excel 不挂公式，不进表。
 * 值 = 默认页签名（F1 没有页签标签表，取模板 F1 预付账款.xlsx 的页签名；F1-CONF 是 GtWpRenderer 补的
 * HTML 虚拟页签「函证程序F1-CONF」，不在模板与 render-config 页签清册里）。
 *
 * 不叫 f1SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const F1_FORMULA_SHEET_MAP: Record<string, string> = {
  F1A: '预付账款实质性程序表F1A',
  'F1-1': '审定表F1-1',
  'F1-2': '明细表F1-2',
  'F1-3': '调整分录汇总F1-3',
  'F1-4': '实质性分析F1-4',
  'F1-5': '长期挂款检查表F1-5',
  'F1-6': '关联方及交易检查表F1-6',
  'F1-7': '预付账款检查表F1-7',
  附注上市: '附注披露信息(上市公司)',
  附注国企: '附注披露信息(国企)',
  'F1-CONF': '函证程序F1-CONF',
}
