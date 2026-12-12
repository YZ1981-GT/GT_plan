/**
 * 后台更新本底稿时的提示与「载入最新数据」（spec adjustment-detail-dimensions 复盘）。
 *
 * 后端公式中枢（底稿表间关联、已审批调整按明细维度推送 / 插行、明细跟随四表）提交后发 `formula.pushed`
 * （`stages: ['linkage']`，与公式推送同一事件）。页面不静默替换正在编辑的内容，只提示；用户点了才只重载被改过的条目，
 * 其余未保存的编辑保留。页面拿旧版本保存被 CAS 拒（409 / 428）时同样走这里：放弃这几条的本地修改、载入最新、
 * `epoch` 加一让各页重新从数据读一次（各页大多在挂载时把行解析成本地状态）。
 */
import { ref, type Ref } from 'vue'
import { subscribeProjectEvent } from '@/services/sse/projectEventStream'

export interface PushNoticeState {
  /** 后台改过的本底稿条目 */
  itemIds: string[]
  /** 'pushed' = 后台更新提示；'conflict' = 保存被拒（必须载入后重做） */
  kind: 'pushed' | 'conflict'
}

/** 事件里属于本底稿、条目前缀匹配的已改条目；不相关返回空。纯函数。 */
export function pushedItemsFor(data: unknown, wpId: string, itemPrefix: string): string[] {
  const d = data as { dry_run?: unknown; wp_ids?: unknown; changed_items?: unknown } | null
  if (!d || d.dry_run || !Array.isArray(d.wp_ids) || !d.wp_ids.includes(wpId)) return []
  const items = Array.isArray(d.changed_items) ? d.changed_items : []
  return [...new Set(items.filter((id): id is string => typeof id === 'string' && id.startsWith(itemPrefix)))]
}

export function useLinkagePushNotice(opts: {
  projectId: Ref<string>
  wpId: Ref<string>
  itemPrefix: string
  /** 只重载这几条（共享持久化层 reloadItems） */
  reloadItems: (itemIds: readonly string[]) => Promise<string[]>
  /** 放弃这几条的本地未保存修改（共享持久化层 cancel） */
  discard: (itemId: string) => void
  /** 不传 = 不订阅（测试） */
  subscribe?: typeof subscribeProjectEvent
}) {
  const notice = ref<PushNoticeState | null>(null)
  const reloading = ref(false)
  const epoch = ref(0)

  const sub = (opts.subscribe ?? subscribeProjectEvent)(opts.projectId.value, 'formula.pushed', (data: unknown) => {
    const items = pushedItemsFor(data, opts.wpId.value, opts.itemPrefix)
    if (!items.length || notice.value?.kind === 'conflict') return
    const merged = new Set([...(notice.value?.itemIds ?? []), ...items])
    notice.value = { kind: 'pushed', itemIds: [...merged].sort() }
  })

  /** 保存被拒：记下这几条，提示必须载入最新后重做 */
  function markConflict(itemIds: readonly string[]): void {
    const merged = new Set([...(notice.value?.itemIds ?? []), ...itemIds])
    notice.value = { kind: 'conflict', itemIds: [...merged].sort() }
  }

  async function loadLatest(): Promise<boolean> {
    const current = notice.value
    if (!current || reloading.value) return false
    reloading.value = true
    try {
      for (const id of current.itemIds) opts.discard(id)
      await opts.reloadItems(current.itemIds)
      notice.value = null
      epoch.value += 1
      return true
    } catch {
      return false
    } finally {
      reloading.value = false
    }
  }

  function close(): void {
    sub?.close?.()
  }

  return { notice, reloading, epoch, markConflict, loadLatest, dismiss: () => { notice.value = null }, close }
}
