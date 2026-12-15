<template>
  <svg class="gt-wb-links" :width="size.w" :height="size.h" aria-hidden="true">
    <path v-for="p in paths" :key="p.id" :d="p.d" class="gt-wb-link" :class="[`gt-wb-link--${p.status}`, {
      'gt-wb-link--paired': p.paired, 'gt-wb-link--table': p.kind === 'table' }]">
      <title>{{ p.title }}</title>
    </path>
  </svg>
</template>

<script setup lang="ts">
/**
 * 两栏之间的连线层（R4.1 / R4.2 / R4.4）：按两端节点的位置画三次贝塞尔线；行节点不可见时退回连到表头，
 * 两端都不在可视区的线不画。滚动、展开折叠、窗口缩放后由父组件调用 ``redraw``（requestAnimationFrame 节流）。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import type { WbLink } from './workbenchModel'

const props = defineProps<{
  links: WbLink[]
  paired: Set<string>
  /** 连线层的定位容器（两栏的公共父元素） */
  container: HTMLElement | null
  sourceBody: HTMLElement | null
  targetBody: HTMLElement | null
  matchLabel: (type: string) => string
  ancestors: Map<string, string[]>
  filtered: { side: 'source' | 'target'; tables: Set<string> } | null
}>()

interface DrawnPath { id: string; d: string; status: string; kind: string; paired: boolean; title: string }
const paths = ref<DrawnPath[]>([])
const size = ref({ w: 0, h: 0 })
let frame = 0

function anchor(body: HTMLElement | null, key: string | null, fallback: string, base: DOMRect): { y: number; x: number; visible: boolean } | null {
  if (!body) return null
  const keys = [key, fallback, ...(props.ancestors.get(fallback) || []).slice().reverse()]
  const el = keys.filter(Boolean).map((id) => body.querySelector<HTMLElement>(`[data-wb-key="${CSS.escape(id!)}"]`))
    .find(Boolean)
  if (!el) return null
  const r = el.getBoundingClientRect()
  const box = body.getBoundingClientRect()
  const y = r.top + r.height / 2
  return { y: y - base.top, x: 0, visible: y >= box.top && y <= box.bottom }
}

function draw() {
  frame = 0
  const c = props.container
  if (!c || !props.sourceBody || !props.targetBody) { paths.value = []; return }
  const base = c.getBoundingClientRect()
  const left = props.sourceBody.getBoundingClientRect().right - base.left
  const right = props.targetBody.getBoundingClientRect().left - base.left
  size.value = { w: base.width, h: base.height }
  const out: DrawnPath[] = []
  for (const l of props.links) {
    const filter = props.filtered
    if (filter && !filter.tables.has(filter.side === 'source' ? l.fromTable : l.toTable)) continue
    const a = anchor(props.sourceBody, l.from, l.fromTable, base)
    const b = l.to ? anchor(props.targetBody, l.to, l.toTable, base) : null
    if (!a || (!a.visible && (!b || !b.visible))) continue
    const x2 = b ? right : left + 18
    const y2 = b ? b.y : a.y
    const mid = (left + x2) / 2
    out.push({
      id: l.id, status: l.status, kind: l.kind, paired: props.paired.has(l.from) || (!!l.to && props.paired.has(l.to)),
      d: `M ${left} ${a.y} C ${mid} ${a.y}, ${mid} ${y2}, ${x2} ${y2}`,
      title: `${l.kind === 'table' ? '表对应' : '行对应'}：${props.matchLabel(l.matchType)}`,
    })
  }
  paths.value = out
}

function redraw() {
  if (!frame) frame = requestAnimationFrame(draw)
}

let observer: ResizeObserver | null = null
onMounted(() => {
  observer = new ResizeObserver(redraw)
  if (props.container) observer.observe(props.container)
  window.addEventListener('resize', redraw)
  redraw()
})
onBeforeUnmount(() => {
  observer?.disconnect()
  window.removeEventListener('resize', redraw)
  if (frame) cancelAnimationFrame(frame)
})

defineExpose({ redraw })
</script>

<style scoped>
.gt-wb-links { position: absolute; inset: 0; pointer-events: none; overflow: visible; z-index: 2; }
.gt-wb-link { fill: none; stroke-width: 1.2; opacity: 0.75; }
.gt-wb-link--table { stroke-width: 2; }
.gt-wb-link--confirmed { stroke: var(--el-color-success); }
.gt-wb-link--review { stroke: var(--el-color-warning); stroke-dasharray: 4 3; }
.gt-wb-link--ignored { stroke: var(--gt-color-text-tertiary, #909399); stroke-dasharray: 2 3; }
.gt-wb-link--paired { stroke-width: 3; opacity: 1; }
</style>
