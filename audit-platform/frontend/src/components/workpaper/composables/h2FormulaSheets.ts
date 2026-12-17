/**
 * H2 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["H2"] 读本表）。
 *
 * 键 = 宿主 GtH2ConstructionInProgress 的 currentSheet 分发键；底稿目录（H2）/ 程序表（H2A）不挂公式，不进表。
 * 值 = 默认页签名（取 backend/wp_templates/H「H2 在建工程.xlsx」的页签名）。
 * 不叫 h2SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const H2_FORMULA_SHEET_MAP: Record<string, string> = {
  'H2-1': '审定表H2-1',
  'H2-2': '明细表H2-2',
  'H2-5': '转固时点检查表H2-5',
  'H2-8': '增加检查表H2-8',
  'H2-9': '减少检查表H2-9',
  'H2-10': '利息资本化测算表（无专门借款）H2-10',
  'H2-11': '利息资本化测算表（有专门借款）H2-11',
  'H2-15': '减值测算表H2-15',
  附注上市: '附注披露信息（上市公司）',
  附注国企: '附注披露信息（国有企业）',
}
