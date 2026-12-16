/**
 * F3 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["F3"] 读本表）。
 *
 * 键 = 宿主 GtF3NotesPayable 的 currentSheet 分发键（模板里 `currentSheet === 'X'` 的各分支）；
 * 底稿目录不挂公式，不进表。值 = 默认页签名（F3 没有 f3SheetLabels.ts，取模板 F/F3 应付票据.xlsx 的页签名，
 * 程序表页签名去掉模板里多出的末尾空格，与 cycleProcedureSheets 的 F3A 一致）。
 *
 * 不放进 *SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const F3_FORMULA_SHEET_MAP: Record<string, string> = {
  F3A: '应付票据实质性程序表F3A',
  'F3-1': '审定表F3-1',
  'F3-2': '明细表F3-2',
  'F3-3': '调整分录汇总F3-3',
  'F3-4': '应付票据（带息）利息测算表F3-4',
  'F3-5': '逾期票据检查F3-5',
  'F3-6': '关联方及交易检查表F3-6',
  'F3-7': '应付票据检查表F3-7',
  附注上市: '附注披露信息(上市公司)',
  附注国企: '附注披露信息(国企)',
}
