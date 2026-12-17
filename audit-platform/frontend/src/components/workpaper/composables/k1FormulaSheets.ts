/**
 * K1 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["K1"] 读本表）。
 *
 * 键 = 宿主 GtK1OtherReceivables.vue 的 currentSheet 分发键中挂公式的表；
 * 底稿目录（K1）与程序表（K1A）不挂公式，不进表。
 * 值 = 默认页签名（取宿主 currentSheet 判定可识别的编码名；附注两键按附注口径）。
 *
 * 不叫 k1SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const K1_FORMULA_SHEET_MAP: Record<string, string> = {
  'K1-1': 'K1-1',
  'K1-2': 'K1-2',
  'K1-3': 'K1-3',
  'K1-4': 'K1-4',
  'K1-5': 'K1-5',
  'K1-6': 'K1-6',
  'K1-7': 'K1-7',
  'K1-8': 'K1-8',
  'K1-9': 'K1-9',
  'K1-10': 'K1-10',
  'K1-11': 'K1-11',
  'K1-12': 'K1-12',
  '附注上市': '附注上市',
  '附注国企': '附注国企',
}
