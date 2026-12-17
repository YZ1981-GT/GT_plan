/**
 * H10 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H10"] 读本表）。
 *
 * 键 = 宿主 GtH10AssetDisposalIncome 的 currentSheet 分发键；底稿目录 / 程序表（H10A）不挂公式，不进表
 * （与 h10SheetLabels.ts 的 extractH10SheetCode 同键；「底稿目录」分发键挂 H10TabDirectory，无公式）。
 * 不叫 h10SheetLabels.ts：该文件已在 ACNR 发布输入指纹里（改了要重新发布目录），本表只供公式中心用。
 */
export const H10_FORMULA_SHEET_MAP: Record<string, string> = {
  'H10-1': '审定表H10-1',
  'H10-2': '明细表H10-2',
  'H10-3': '调整分录汇总H10-3',
  'H10-4': '检查表H10-4',
  附注上市: '附注披露信息（上市公司）',
  附注国企: '附注披露信息（国企）',
}
