/**
 * L2-2 明细「用户写过」的跨页签信号（spec page-4xx-and-open-without-write R4.3）。
 *
 * L2 两个披露页签的数据全由 L2-2 明细现算（`useL2Disclosure` 只读 `L2-L2-2-rows`），本页没有录入控件；
 * 宿主按页签 `v-if` 渲染，披露页签与明细页签不会同时挂载 ⇒ 披露页签自己感知不到用户改了明细。
 * 这里按底稿记「明细保存成功 / 导入成功」的次数，披露页签按 `(底稿, 版本)` 记已消费到的次数：
 * 有新的用户写才放行自动同步（`noteUserEdit`），只打开不编辑仍不同步。
 *
 * 只在内存里：刷新页面 / 新窗口后要靠平台刷新同步，与其他披露页签一致。
 */
import { ref, watch } from 'vue'

export const L2_DETAIL_ROWS_ITEM = 'L2-L2-2-rows'

const detailWriteRevision = ref<Record<string, number>>({})
const consumedRevision = new Map<string, number>()

/** 当前窗口里该底稿 L2-2 明细被用户写成功的次数 */
export function l2DetailWriteRevision(wpId: string): number {
  return detailWriteRevision.value[wpId] ?? 0
}

/** 明细保存或导入成功后调用（只在写请求成功之后，避免披露页签读到旧数据） */
export function noteL2DetailWritten(wpId: string): void {
  if (!wpId) return
  detailWriteRevision.value = { ...detailWriteRevision.value, [wpId]: l2DetailWriteRevision(wpId) + 1 }
}

export interface WatchL2DetailWritesOptions {
  wpId: () => string
  variant: 'listed' | 'soe'
  /** 有新的明细写入时调用（披露页签里传 `() => autoSync.noteUserEdit()`） */
  onWritten: () => void
  /** 页签已挂载期间又有写入时，先重新载入再放行同步 */
  reload: () => Promise<void> | void
}

/** 在披露页签 setup 里调用：挂载时与之后每次明细写入，若有未消费的写入就放行同步 */
export function watchL2DetailWrites(opts: WatchL2DetailWritesOptions): void {
  let initial = true
  watch(
    () => l2DetailWriteRevision(opts.wpId()),
    async (rev) => {
      const isInitial = initial
      initial = false
      const key = `${opts.wpId()}:${opts.variant}`
      if (rev <= (consumedRevision.get(key) ?? 0)) return
      consumedRevision.set(key, rev)
      if (!isInitial) await opts.reload()
      opts.onWritten()
    },
    { immediate: true },
  )
}

/** 测试隔离用 */
export function resetL2DetailWriteSignal(): void {
  detailWriteRevision.value = {}
  consumedRevision.clear()
}
