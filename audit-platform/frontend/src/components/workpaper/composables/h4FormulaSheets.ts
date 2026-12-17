/**
 * H4 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H4"] 读本表）。
 *
 * 键 = 宿主 GtH4EngineeringMaterials 的 currentSheet 分发键；底稿目录（H4）/ 程序表（H4A）/
 * 监盘三件套（H4-6A / H4-6 / H4-6B）不挂公式，不进表。
 * 值 = 默认页签名（取 backend/wp_templates/H「H4 工程物资.xlsx」的页签名）。
 * 不叫 h4SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const H4_FORMULA_SHEET_MAP: Record<string, string> = {
  'H4-1': '审定表H4-1',
  'H4-2': '明细表H4-2',
  'H4-3': '调整分录汇总H4-3',
  'H4-4': '增加检查表H4-4',
  'H4-5': '减少检查表H4-5',
  'H4-7': '减值测算表H4-7',
  'H4-8': '可收回金额测试表H4-8',
  附注上市: '附注披露信息（上市公司）',
  附注国企: '附注披露信息（国有企业）',
}
