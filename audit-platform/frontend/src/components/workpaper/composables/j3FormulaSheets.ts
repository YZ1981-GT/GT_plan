/**
 * J3 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["J3"] 读本表）。
 *
 * 键 = 宿主 GtJ3ShareBasedPayment 的 currentSheet 分发键；底稿目录 J3 不挂公式，不进表。
 * J3-IPO（IPO 企业股权激励工具关注要点）目前无公式条目，登记备用不进表也可——保留以防后续挂公式。
 * 值 = 默认页签名（模板「J3 股份支付.xlsx」的页签名）。
 * 不放进 j3SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入，本表只供公式中心用。
 */
export const J3_FORMULA_SHEET_MAP: Record<string, string> = {
  'J3A': '股份支付实质性程序表 J3A',
  'J3-1': '股份支付情况表J3-1',
  'J3-2': '股份支付检查表J3-2',
  'J3-IPO': 'IPO企业股权激励工具关注的审计重点',
}