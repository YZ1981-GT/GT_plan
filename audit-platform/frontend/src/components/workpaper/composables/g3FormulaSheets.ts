/**
 * G3 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G3"] 读本表）。
 *
键 = 宿主 GtG3DividendReceivable 的 currentSheet 判定键（G3A / G3-n / 附注两版）；
 * 底稿目录、完整Excel 不挂公式，不进表。G3 没有 g3SheetLabels.ts，值 = 模板「G3 应收股利.xlsx」的页签名。
 * 不放进 g3SheetLabels.ts（尚不存在）：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
export const G3_FORMULA_SHEET_MAP: Record<string, string> = {
  'G3A': '应收股利实质性程序表G3A',
  'G3-1': '审定表G3-1',
  'G3-2': '明细表G3-2',
  'G3-3': '调整分录汇总G3-3',
  'G3-4': '测算及检查表G3-4',
  'G3-5': '长期未收回款项检查表G3-5',
  '附注上市': '附注披露信息（上市公司）',
  '附注国企': '附注披露信息（国企）',
}
