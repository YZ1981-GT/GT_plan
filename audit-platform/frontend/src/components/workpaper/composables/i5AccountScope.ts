/**
 * I5 其他非流动资产 —— 科目口径**单一真源**（零 Vue 依赖）。
 *
 * 报表行：BS-040（上市） / BS-050（国企）
 * 兜底标准码：（空）—— 🔴 无标准科目
 * 🔴 运行态一律取 render 下发的 `tb_source_codes`，常量只作兜底+展示。
 */
import type { TbSourceCodes } from './shared/tbSourceCodes'

export const I5_REPORT_ROW_CODE = { listed: 'BS-040', soe: 'BS-050' } as const

/** 原值兜底标准码：空串（无标准科目） */
export const I5_GROSS_FALLBACK_STANDARD = ''

/**
 * 旧版 I5-3 新增行的默认科目码 `1911`：标准科目表和各项目试算表里都没有它。
 * 只用来识别旧数据：带这个码保存的本地行代表「其他非流动资产」，读回时换成报表口径码。
 */
export const I5_LEGACY_PLACEHOLDER_ACCOUNT = '1911'

/**
 * 历史错码：`1911`（见上）与 `1901`（其他流动资产，K2 循环的兜底码）都曾被当成其他非流动资产的
 * 默认科目。其余源码不得再出现这两个字面量（判据见 `__tests__/cycleWrongLegacyAccountCodes.spec.ts`）。
 * 某项目的报表公式或报表行映射若确实把 1901 归到其他非流动资产，以它为准（运行态码一律取 `tb_source_codes`）。
 */
export const I5_WRONG_LEGACY_ACCOUNTS = [I5_LEGACY_PLACEHOLDER_ACCOUNT, '1901'] as const

/**
 * 原值查询口径（标准码集）。
 * 运行态取 render 下发的 `tb_source_codes.gross`；无溯源且无兜底码时返回空数组。
 */
export function i5GrossQueryCodes(src?: TbSourceCodes | null): string[] {
  const codes = (src?.gross_standard || []).filter(Boolean)
  return codes.length ? codes : []
}

/** 单一科目码（回写 TB / EventBus 用）；无溯源时返回空串 */
export function i5AccountCode(src?: TbSourceCodes | null): string {
  const codes = i5GrossQueryCodes(src)
  return codes[0] || ''
}
