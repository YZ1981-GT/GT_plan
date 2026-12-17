/**
 * G12 公式中心页签清单：公式元数据合法 `@sheet` 的唯一来源，键的先后 = 公式中心表顺序
 * （生成器 backend/scripts/gen/gen_formula_meta.py 的 CONFIGS["G12"] 读本表）。
 *
 * 键 = 宿主 GtG12 的 currentSheet 分发键（G12SheetLabels.ts 的 extractG12SheetCode
 * 或宿主内联判定的输出键）；底稿目录不挂公式，不进表。值 = 默认页签名（取自 G12_SHEET_LABEL_MAP）。
 * 不放进 g12SheetLabels.ts：ACNR 地址目录把 *SheetLabels.ts 当发布输入（改了要重新发布目录），本表只供公式中心用。
 */
import { G12_SHEET_LABEL_MAP } from './g12SheetLabels'

export const G12_FORMULA_SHEET_MAP: Record<string, string> = {
  'G12A': G12_SHEET_LABEL_MAP.G12A,
  'G12-1': G12_SHEET_LABEL_MAP['G12-1'],
  'G12-2': G12_SHEET_LABEL_MAP['G12-2'],
  'G12-3': G12_SHEET_LABEL_MAP['G12-3'],
  'G12-4': G12_SHEET_LABEL_MAP['G12-4'],
  'G12-5': G12_SHEET_LABEL_MAP['G12-5'],
  'G12-6': G12_SHEET_LABEL_MAP['G12-6'],
  'G12-凭证': '凭证异常判定G12-凭证',
  附注上市: G12_SHEET_LABEL_MAP['附注上市'],
  附注国企: G12_SHEET_LABEL_MAP['附注国企'],
}
