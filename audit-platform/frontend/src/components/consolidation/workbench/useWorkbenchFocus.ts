/**
 * 双向定位（R4.3）：点一侧的表 / 行 ⇒ 求对端节点 ⇒ 展开对端父链 ⇒ 滚动到第一个对端 ⇒ 两端加专用高亮。
 * 一对多（一张合并表收多家企业的表）时对端全部高亮。
 */
import { nextTick, ref, type Ref } from 'vue'
import { counterparts, type WbLink } from './workbenchModel'
import type { WbNode } from './workbenchTree'
import type { Pane } from './useWorkbenchKeyboard'

export function useWorkbenchFocus(opts: {
  links: Ref<WbLink[]>
  nodes: Record<Pane, Ref<WbNode[]>>
  expanded: Record<Pane, Ref<Set<string>>>
  bodies: Record<Pane, () => HTMLElement | null>
  onMoved?: () => void
}) {
  const paired = ref<Set<string>>(new Set())
  const filter = ref<{ side: Pane; tables: Set<string> } | null>(null)
  let revision = 0

  function reveal(side: Pane, keys: string[]) {
    const byKey = new Map(opts.nodes[side].value.map((n) => [n.key, n]))
    const next = new Set(opts.expanded[side].value)
    for (const key of keys) for (const a of byKey.get(key)?.ancestors || []) next.add(a)
    opts.expanded[side].value = next
  }

  async function locate(side: Pane, key: string) {
    const other: Pane = side === 'source' ? 'target' : 'source'
    const node = opts.nodes[side].value.find((n) => n.key === key)
    const group = node?.kind === 'heading' || node?.kind === 'subject'
    const local = group ? opts.nodes[side].value.filter((n) => n.kind === 'table' && n.ancestors.includes(key)).map((n) => n.key) : [key]
    const otherKeys = new Set(opts.nodes[other].value.map((n) => n.key))
    const ends = [...new Set(local.flatMap((id) => counterparts(opts.links.value, id)))].filter((id) => otherKeys.has(id))
    const current = ++revision
    filter.value = group && ends.length ? { side: other, tables: new Set(ends) } : null
    paired.value = new Set([key, ...(group ? local.filter((id) => counterparts(opts.links.value, id).some((end) => otherKeys.has(end))) : []), ...ends])
    if (!ends.length) return
    if (group) {
      reveal(side, local)
      opts.expanded[side].value = new Set([...opts.expanded[side].value, key])
    }
    reveal(other, ends)
    await nextTick()
    if (current !== revision) return
    const body = opts.bodies[other]()
    const first = body?.querySelector<HTMLElement>(`[data-wb-key="${CSS.escape(ends[0])}"]`)
    first?.scrollIntoView?.({ block: 'nearest' })
    opts.onMoved?.()
  }

  function clear() {
    revision++
    filter.value = null
    paired.value = new Set()
  }

  return { paired, filter, locate, clear }
}
