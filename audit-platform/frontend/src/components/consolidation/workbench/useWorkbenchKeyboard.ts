/**
 * 工作台键盘操作（R2.2）：↑↓ 移动，← → 折叠 / 展开，Tab 切换左右栏，空格选中（左栏）或定位，
 * Enter 在右栏把左栏选中项对应到光标处，Delete 清除选中项的对应，I 标为忽略，Ctrl+Z 撤销。
 * 焦点在输入框 / 文本域 / 下拉里时不拦截。
 */
import type { WbNode } from './workbenchTree'

export type Pane = 'source' | 'target'

export interface KeyboardContext {
  active: Pane
  cursor: Record<Pane, string | null>
  visible: Record<Pane, WbNode[]>
  expanded: Record<Pane, Set<string>>
  setActive(p: Pane): void
  setCursor(p: Pane, key: string | null): void
  toggle(p: Pane, key: string, open?: boolean): void
  select(key: string): void
  linkToCursor(): void
  clearSelection(): void
  ignoreSelection(): void
  locate(p: Pane, key: string): void
  undo(): void
}

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

function move(ctx: KeyboardContext, delta: number) {
  const list = ctx.visible[ctx.active].filter((n) => n.selectable || n.kind === 'subject' || n.kind === 'heading')
  if (!list.length) return
  const index = list.findIndex((n) => n.key === ctx.cursor[ctx.active])
  const next = list[Math.min(list.length - 1, Math.max(0, index < 0 ? 0 : index + delta))]
  ctx.setCursor(ctx.active, next.key)
}

/** 处理一次按键；返回是否已处理（调用方据此 preventDefault）。 */
export function handleWorkbenchKey(ev: KeyboardEvent, ctx: KeyboardContext): boolean {
  if (isTyping(ev.target)) return false
  const key = ev.key
  if ((key === ' ' || key === 'Enter') && (ev.target as HTMLElement | null)?.closest?.('button')) return false
  const cursor = ctx.cursor[ctx.active]
  const node = ctx.visible[ctx.active].find((n) => n.key === cursor)
  if ((ev.ctrlKey || ev.metaKey) && key.toLowerCase() === 'z') { ctx.undo(); return true }
  switch (key) {
    case 'ArrowDown': move(ctx, 1); return true
    case 'ArrowUp': move(ctx, -1); return true
    case 'ArrowRight':
      if (node && (node.kind === 'subject' || node.kind === 'heading' || node.kind === 'table')) ctx.toggle(ctx.active, node.key, true)
      return true
    case 'ArrowLeft':
      if (node && (node.kind === 'subject' || node.kind === 'heading' || node.kind === 'table') && ctx.expanded[ctx.active].has(node.key)) {
        ctx.toggle(ctx.active, node.key, false)
      } else if (node?.ancestors.length) {
        ctx.setCursor(ctx.active, node.ancestors[node.ancestors.length - 1])
      }
      return true
    case 'Tab':
      ctx.setActive(ctx.active === 'source' ? 'target' : 'source')
      return true
    case ' ':
      if (node?.selectable || node?.kind === 'heading' || node?.kind === 'subject') {
        if (ctx.active === 'source' && node.selectable) ctx.select(node.key)
        ctx.locate(ctx.active, node.key)
      }
      return true
    case 'Enter':
      if (ctx.active === 'target' && node?.selectable) ctx.linkToCursor()
      return true
    case 'Delete':
    case 'Backspace':
      ctx.clearSelection()
      return true
    case 'i':
    case 'I':
      ctx.ignoreSelection()
      return true
    default:
      return false
  }
}
