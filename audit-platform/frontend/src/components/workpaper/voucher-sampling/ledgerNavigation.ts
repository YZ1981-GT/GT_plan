import type { RouteLocationRaw } from 'vue-router'
import { ledgerRouteOfVoucherKey } from '@/utils/voucherLedgerRoute'

/** 台账「打开底稿」：带上抽凭表页签。 */
export function workpaperSheetRoute(projectId: string, wpId: string, sheet: string): RouteLocationRaw {
  const query: Record<string, string> = {}
  if (sheet) query.sheet = sheet
  return { name: 'WorkpaperEditor', params: { projectId, wpId }, query }
}

/** 台账「查看凭证」：没有科目或凭证键解析不了时返回 null，调用方不显示入口。 */
export function voucherViewRoute(
  projectId: string,
  voucherKey: string | null | undefined,
  accountCode: string | null | undefined,
) {
  return ledgerRouteOfVoucherKey(projectId, voucherKey, { accountCode })
}
