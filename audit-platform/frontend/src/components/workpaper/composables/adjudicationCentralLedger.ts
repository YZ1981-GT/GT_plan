/**
 * 集中调整带入台账（D1 `D1-adj-central-applied` / D2 `D2-adj-central-applied` 同形）：
 * `{分录组 id: {by: 'manual' | 'backend', …}, _cells?: {...}}`。
 *
 * 后端公式中枢把分配无歧义的已审批调整自动带入并记 `by: 'backend'`；「带入调整」弹窗手工带入后记 `by: 'manual'`。
 * 台账里的分录组弹窗不再列出，两边都不会重复带入。`_` 开头的键是后端写入检查点，不是分录组。
 */

/** 台账里已带入的分录组 id。 */
export function readCentralAppliedGroupIds(raw: string | null | undefined): string[] {
  if (!raw) return []
  try {
    const data = JSON.parse(raw)
    return data && typeof data === 'object' && !Array.isArray(data) ? Object.keys(data).filter((k) => !k.startsWith('_')) : []
  } catch {
    return []
  }
}

/** 记手工带入：返回新的台账串（已在台账的组不改；键排序与后端同形）。 */
export function recordManualCentralApplied(
  raw: string | null | undefined,
  groupIds: readonly string[],
  allocations: ReadonlyArray<{ rowKey: string; aje: number; rje: number }>,
): string {
  let data: Record<string, unknown> = {}
  try {
    const parsed = JSON.parse(raw || '{}')
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) data = parsed
  } catch { /* 坏台账按空处理 */ }
  for (const id of groupIds) {
    if (!(id in data)) data[id] = { by: 'manual', allocations: allocations.map((a) => ({ ...a })) }
  }
  const sorted: Record<string, unknown> = {}
  for (const k of Object.keys(data).sort()) sorted[k] = data[k]
  return JSON.stringify(sorted)
}
