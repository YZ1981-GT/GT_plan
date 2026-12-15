/**
 * D1-1 打开页面时同步器把人工未审数改为跟随明细（D-3，spec consol-note-d1-refresh-integrity）⇒ 弹一次中文提示。
 *
 * 后端关联看到的已经是明细值、公式中心不会再提示，所以页面自己提示；同一批替换（同格、同旧值、同新值）只弹一次。
 */
import { h } from 'vue'
import { ElNotification } from 'element-plus'
import type { D1ReplacedManualChange } from '../composables/d1AdjudicationModel'

const UNADJ_FIELD_LABELS: Record<string, string> = { 'prior-unadj': '期初未审', 'current-unadj': '期末未审' }
const MAX_LINES = 5

export function d1ReplacedManualKey(c: D1ReplacedManualChange): string {
  return `${c.rowId}|${c.field}|${c.old}|${c.now}`
}

/** 每格一句：「原值·银行承兑汇票·期末未审：12,345.00 → 0.00（跟随 D1-2）」。 */
export function d1ReplacedManualLine(
  c: D1ReplacedManualChange,
  labelOf: (rowId: string) => string,
  fmt: (v: number) => string,
): string {
  const isBd = c.rowId.startsWith('bd-')
  return `${isBd ? '坏账准备' : '原值'}·${labelOf(c.rowId) || c.rowId}·${UNADJ_FIELD_LABELS[c.field] ?? c.field}：`
    + `${fmt(c.old)} → ${fmt(c.now)}（跟随 ${isBd ? 'D1-4' : 'D1-2'}）`
}

/**
 * 没弹过的替换才弹（`shown` 由页面持有，记已提示的格）；返回本次提示的格数（0 = 没弹）。
 * 渲染上下文外的 VNode 拿不到 scoped 样式 ⇒ 换行用内联样式。
 */
export function notifyD1ReplacedManual(
  changes: readonly D1ReplacedManualChange[],
  shown: Set<string>,
  labelOf: (rowId: string) => string,
  fmt: (v: number) => string,
): number {
  const fresh = changes.filter((c) => !shown.has(d1ReplacedManualKey(c)))
  if (!fresh.length) return 0
  for (const c of fresh) shown.add(d1ReplacedManualKey(c))
  const lines = fresh.slice(0, MAX_LINES).map((c) => d1ReplacedManualLine(c, labelOf, fmt))
  if (fresh.length > MAX_LINES) lines.push(`……等共 ${fresh.length} 格`)
  ElNotification({
    type: 'warning',
    title: `审定表有 ${fresh.length} 格人工未审数已改为跟随明细`,
    message: h('div', { style: 'white-space: pre-line' },
      `${lines.join('\n')}\n有明细的票据种类，未审数取 D1-2 / D1-4 明细、不能手工修改；原人工值已保留，可在格子悬浮查看原值。`),
    duration: 0,
  })
  return fresh.length
}
