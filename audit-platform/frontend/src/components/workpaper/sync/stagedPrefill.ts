/**
 * 「自动带入但还没保存」的数据登记表（spec page-4xx-and-open-without-write R4.4）。
 *
 * 打开底稿不写库之后，预填 / 回填 / 格式迁移得到的值只放在内存里，随该区块第一次用户编辑一起保存。
 * 代价是用户没编辑过时，公式推送、一致性门禁、附注都看不到这些值。宿主在把带入值写进内存时 `mark()`，
 * 在自己的补存函数里 `clear()`；底稿标题栏下的提示条据此显示，并提供「保存带入的数据」。
 *
 * - 登记随调用方的 effect scope 注销（页签卸载即消失；下次打开会重新带入，不丢数据）。
 * - 同时登记一个写入屏障 flusher：切在线编辑前先保存暂存值（在线编辑投影读库里的数据）。
 * - 响应式靠「普通 Map + 版本号」：`reactive(Map)` 会把条目包成 Proxy，注销时的恒等判断失效
 *   （同 `workpaperDraftOverlay` 的说明）。各条目自己的 `active` 是 ref，读取时自然被追踪。
 */
import { getCurrentScope, onScopeDispose, readonly, ref, type Ref } from 'vue'
import { PendingWritesFlushError, flushPendingWrites, registerPendingFlusher } from './pendingWrites'

export interface StagedPrefillOptions {
  /** 宿主所属底稿 id（与底稿编辑页的 wpId 比对） */
  wpId: () => string | null | undefined
  /** 用户可见的中文标签，如「K1 审定表」 */
  label: string
  /** 把暂存值保存下来（宿主既有的补存函数）；成功返回后本模块会自动 `clear()` */
  flush: () => unknown
}

export interface StagedPrefillHandle {
  /** 有带入值只进了内存 */
  mark(): void
  /** 暂存值已保存（或已被用户保存带走） */
  clear(): void
  readonly active: Readonly<Ref<boolean>>
}

interface Entry {
  readonly wpId: () => string | null | undefined
  readonly label: string
  readonly active: Ref<boolean>
  readonly flush: () => unknown
}

const entries = new Map<symbol, Entry>()
const version = ref(0)
/**
 * `saveStagedPrefill` 已逐条补存过，随后调 `flushPendingWrites` 只为等防抖与在途写入：
 * 这期间屏障里的暂存 flusher 不再补存（否则失败的那条会补两次，别的底稿的暂存也被顺带保存）。
 */
let barrierSuppressed = false

async function runFlush(entry: Entry): Promise<void> {
  await entry.flush()
  entry.active.value = false
}

export function useStagedPrefill(opts: StagedPrefillOptions): StagedPrefillHandle {
  const active = ref(false)
  const handle: StagedPrefillHandle = {
    mark: () => { active.value = true },
    clear: () => { active.value = false },
    active: readonly(active),
  }
  if (!getCurrentScope()) return handle
  const key = Symbol(opts.label)
  const entry: Entry = { wpId: opts.wpId, label: opts.label, active, flush: opts.flush }
  entries.set(key, entry)
  version.value += 1
  registerPendingFlusher(async () => {
    if (active.value && !barrierSuppressed) await runFlush(entry)
  })
  onScopeDispose(() => {
    if (entries.delete(key)) version.value += 1
  })
  return handle
}

/** 该底稿当前有暂存的宿主标签（去重、按登记顺序；响应式） */
export function stagedPrefillLabels(wpId: string | null | undefined): string[] {
  void version.value
  if (!wpId) return []
  const out: string[] = []
  for (const entry of entries.values()) {
    if (entry.active.value && entry.wpId() === wpId && !out.includes(entry.label)) out.push(entry.label)
  }
  return out
}

export class StagedPrefillSaveError extends Error {
  readonly reasons: readonly string[]

  constructor(reasons: readonly string[]) {
    const unique = [...new Set(reasons)]
    super(`有 ${unique.length} 处带入的数据没有保存成功：${unique.slice(0, 3).join('；')}`)
    this.name = 'StagedPrefillSaveError'
    this.reasons = unique
  }
}

function reasonOf(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message.trim()
  return '保存失败'
}

/**
 * 保存该底稿全部暂存值：依次调各宿主的补存函数，再等防抖与在途写入结束。
 * 任一失败在末尾汇总抛 `StagedPrefillSaveError`（其余照常保存）。
 */
export async function saveStagedPrefill(wpId: string): Promise<void> {
  const reasons: string[] = []
  const flushed: Entry[] = []
  for (const entry of [...entries.values()]) {
    if (!entry.active.value || entry.wpId() !== wpId) continue
    try {
      await runFlush(entry)
      flushed.push(entry)
    } catch (error) {
      reasons.push(`${entry.label}：${reasonOf(error)}`)
    }
  }
  // flushPendingWrites 同步调起各 flusher（各自第一个 await 之前就读到标志）⇒ 标志在 await 前设、返回后清即可
  barrierSuppressed = true
  const waiting = flushPendingWrites()
  barrierSuppressed = false
  try {
    await waiting
  } catch (error) {
    if (error instanceof PendingWritesFlushError) reasons.push(...error.reasons)
    else reasons.push(reasonOf(error))
    // 补存多数走防抖保存：flush 返回只代表「已排队」，真正失败要等这里才知道。分不清是哪一条失败，
    // 本轮补存过的提示一律保留，用户重试时重存一遍（同值，幂等）
    for (const entry of flushed) entry.active.value = true
  }
  if (reasons.length > 0) throw new StagedPrefillSaveError(reasons)
}

/** 测试隔离用 */
export function _clearStagedPrefill(): void {
  entries.clear()
  version.value += 1
}
