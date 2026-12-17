/**
 * H6 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H6"] 读本表）。
 *
 * 键 = 宿主 GtH6AssetDisposalClearing 的 currentSheet 分发键；底稿目录（H6）/ 程序表（H6A）不挂公式，不进表。
 * 旧目录的附注条目挂在键「附注披露」下，宿主分发键是「附注上市 / 附注国企」两版共用披露组件，
 * 元数据条目双挂两表（@sheet 附注上市、附注国企）。
 * 不叫 h6SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const H6_FORMULA_SHEET_MAP: Record<string, string> = {
  'H6-1': '审定表H6-1',
  'H6-2': '明细表H6-2',
  'H6-3': '调整分录汇总H6-3',
  'H6-4': '检查表H6-4',
  附注上市: '附注披露信息（上市公司）',
  附注国企: '附注披露信息（国有企业）',
}
