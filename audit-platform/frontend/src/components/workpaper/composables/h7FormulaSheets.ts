/**
 * H7 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H7"] 读本表）。
 *
 * 键 = 宿主 GtH7BiologicalAssets 的 currentSheet 分发键；底稿目录（H7）/ 程序表（H7A）不挂公式，不进表。
 * H7-1 / H7-2 / H7-6 / H7-7 / H7-11 各是成本与公允两版共用一个分发键，值取成本模式版。
 * 不叫 h7SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const H7_FORMULA_SHEET_MAP: Record<string, string> = {
  'H7-1': '审定表（成本模式）H7-1',
  'H7-2': '明细表（成本模式）H7-2',
  'H7-11': '折旧测算表（不含减值）-直线法H7-11',
  'H7-14': '互转审核表H7-14',
}
