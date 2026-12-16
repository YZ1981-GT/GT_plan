/**
 * F4 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["F4"] 读本表）。
 *
 * 键 = 宿主 GtF4AccountsPayable 的 currentSheet 分发键（页签名里的 F4A / F4-n；「附注披露」含「国企」为附注国企，
 * 否则为附注上市）；主入口 F4（底稿目录）不挂公式，不进表。
 * 值 = 默认页签名：F4 没有 f4SheetLabels.ts，取模板「F4 应付账款.xlsx」的页签名。
 *
 * 不放进 *SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const F4_FORMULA_SHEET_MAP: Record<string, string> = {
  F4A: '应付账款实质性程序表F4A',
  'F4-1': '审定表F4-1',
  'F4-2': '明细表F4-2',
  'F4-3': '调整分录汇总F4-3',
  'F4-4': '实质性分析F4-4',
  'F4-5': '长期挂账检查表F4-5',
  'F4-6': '关联方及交易检查表F4-6',
  'F4-7': '未入账检查表F4-7',
  'F4-8': '应付账款检查表F4-8',
  'F4-9': '供应商融资检查表F4-9',
  附注上市: '附注披露信息(上市公司)',
  附注国企: '附注披露信息(国企)',
}
