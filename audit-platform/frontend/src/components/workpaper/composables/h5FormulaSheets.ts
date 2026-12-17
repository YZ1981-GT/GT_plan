/**
 * H5 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H5"] 读本表）。
 *
 * 键 = 宿主 GtH5OilGasAssets 的 currentSheet 分发键；底稿目录（H5）/ 程序表（H5A）不挂公式，不进表。
 * H5-12 两版折耗测算表共用一个分发键，值取「折耗测算表（不含减值）H5-12」。
 * 不叫 h5SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const H5_FORMULA_SHEET_MAP: Record<string, string> = {
  'H5-1': '审定表H5-1',
  'H5-2': '明细表H5-2',
  'H5-6': '分析表H5-6',
  'H5-12': '折耗测算表（不含减值）H5-12',
  'H5-13': '折耗分配分析表H5-13',
  'H5-14': '减值测算表H5-14',
}
