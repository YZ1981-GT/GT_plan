/**
 * H1-8「发布联动 H6」（h1:disposal-completed）里的一行 → H6-2 清理明细入参（createFromH1Disposal）。
 *
 * H1 发的字段见 useH1DisposalCheck.publishDisposalCompleted：name / originalCost / accDep / impairment /
 * netValue / assetNo / disposalMethod / disposalDate。旧载荷的 assetName / accumulatedDepreciation /
 * impairmentProvision / decreaseType / method / transferDate 仍认。原先处置原因不读 disposalMethod ⇒ 恒为空。
 */

/** createFromH1Disposal 的入参 */
export interface H6FromH1DisposalInput {
  assetName: string
  originalCost: number
  accDep: number
  impairment?: number
  refH1Code: string
  disposalReason?: string
  startDate?: string
}

function text(v: unknown): string {
  return v == null || v === '' ? '' : String(v)
}

export function h1DisposalRowToH6Input(row: Record<string, unknown>): H6FromH1DisposalInput {
  const originalCost = Number(row.originalCost) || 0
  const impairment = Number(row.impairment ?? row.impairmentProvision) || 0
  // 含减值准备，与 H1-8 净值口径一致：缺累计折旧时由 原值 − 减值 − 净值 反推
  const accDep = Number(
    row.accDep ?? row.accumulatedDepreciation ?? (originalCost - impairment - (Number(row.netValue) || 0)),
  ) || 0
  const assetNo = text(row.assetNo)
  return {
    assetName: text(row.name) || text(row.assetName) || '未命名资产',
    originalCost,
    accDep,
    impairment,
    refH1Code: assetNo ? `H1-8-${assetNo}` : text(row.refH1Code),
    disposalReason: text(row.disposalReason) || text(row.disposalMethod) || text(row.decreaseType) || text(row.method),
    startDate: text(row.startDate) || text(row.disposalDate) || text(row.transferDate),
  }
}
