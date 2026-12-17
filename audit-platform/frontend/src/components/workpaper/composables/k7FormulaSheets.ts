/**
 * K7 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["K7"] 读本表）。
 *
 * 键 = 宿主 GtK7DeferredIncome.vue 的 currentSheet 分发键中挂公式的表；
 * 底稿目录（K7）与程序表（K7A）不挂公式，不进表。
 * 值 = 默认页签名（取宿主 currentSheet 判定可识别的编码名；附注两键按附注口径）。
 *
 * 不叫 k7SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const K7_FORMULA_SHEET_MAP: Record<string, string> = {
  'K7-1': 'K7-1',
  'K7-2': 'K7-2',
  'K7-4': 'K7-4',
  'K7-5': 'K7-5',
  '附注上市': '附注上市',
  '附注国企': '附注国企',
}
