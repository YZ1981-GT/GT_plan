/**
 * H3 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H3"] 读本表）。
 *
 * 键 = 宿主 GtH3InvestmentProperty 的 currentSheet 分发键；底稿目录（H3）/ 程序表（H3A）不挂公式，不进表。
 * H3-1 / H3-2 / H3-5 / H3-7 各是成本与公允两版共用一个分发键，值取宿主 tab 默认的成本模式版。
 * 不叫 h3SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const H3_FORMULA_SHEET_MAP: Record<string, string> = {
  'H3-1': '审定表（成本模式）H3-1',
  'H3-2': '明细表（成本模式）H3-2',
  'H3-3': '调整分录汇总H3-3',
  'H3-6': '互转审核表H3-6',
  'H3-7': '折旧测算表（成本模式不含减值）H3-7',
  'H3-8': '公允价值复核表H3-8',
  'H3-10': '减值测算表H3-10',
  'H3-11': '可收回金额测试表H3-11',
  'H3-14': '租金收入测算表H3-14',
  附注上市: '附注披露信息（上市公司）',
  附注国企: '附注披露信息（国有企业）',
}
