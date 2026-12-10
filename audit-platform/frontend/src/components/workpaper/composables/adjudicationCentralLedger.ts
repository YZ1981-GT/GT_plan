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

/**
 * 多科目审定表（H1 / I1 等，后端 `formula_hub/adjustment_push.py`）的台账键是 `分录组 id@科目前缀`：
 * 一笔处置分录可同时动原值与累计折旧，各科目块分别记。取本块已带入的分录组 id（去掉 `@前缀`）。
 */
export function readPushAppliedGroupIds(raw: string | null | undefined, prefix: string): string[] {
  const suffix = `@${prefix}`
  return readCentralAppliedGroupIds(raw)
    .filter((k) => k.endsWith(suffix))
    .map((k) => k.slice(0, -suffix.length))
}

/** 多科目审定表记手工带入：键带 `@科目前缀`，后端推送按同键跳过这些分录组。 */
export function recordManualPushApplied(
  raw: string | null | undefined,
  prefix: string,
  groupIds: readonly string[],
  allocations: ReadonlyArray<{ rowKey: string; aje: number; rje: number }>,
): string {
  return recordManualCentralApplied(raw, groupIds.map((id) => `${id}@${prefix}`), allocations)
}

/**
 * 多科目审定表「带入调整」弹窗的台账接线：`appliedIds(前缀)` 给 `excludeGroupIds`，`recordApplied(前缀)` 给 `onApplied`
 * （只读时不记；记好的台账串交宿主 `save` 持久化）。
 */
export function pushLedgerHooks(opts: {
  read: () => string | null | undefined
  isReadonly: () => boolean
  save: (raw: string) => void
}) {
  return {
    appliedIds: (prefix: string) => readPushAppliedGroupIds(opts.read(), prefix),
    recordApplied: (prefix: string) =>
      (groupIds: string[], allocations: ReadonlyArray<{ rowKey: string; aje: number; rje: number }>): void => {
        if (opts.isReadonly() || !groupIds.length) return
        opts.save(recordManualPushApplied(opts.read(), prefix, groupIds, allocations))
      },
  }
}
