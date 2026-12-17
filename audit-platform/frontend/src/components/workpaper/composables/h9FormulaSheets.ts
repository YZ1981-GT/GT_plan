/**
 * H9 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H9"] 读本表）。
 *
 * 键 = 宿主 GtH9LeaseLiabilities 的 currentSheet 分发键（模板里 `currentSheet === 'X'` 的分支）；
 * 底稿目录（H9）/ 程序表（H9A）不挂公式，不进表。「摊销表」是纯前端计算视图（无物理 sheet，旧目录同键）。
 * 不叫 h9SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const H9_FORMULA_SHEET_MAP: Record<string, string> = {
  'H9-1': '审定表H9-1',
  'H9-2': '租赁负债明细表H9-2',
  'H9-3': '未确认融资费用明细表H9-3',
  H9摊销表: '摊销表',
  'H9-6': '关联方检查',
  附注上市: '附注披露信息（上市公司）',
  附注国企: '附注披露信息（国企）',
}
