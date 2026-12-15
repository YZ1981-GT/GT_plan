<template>
  <div class="gt-wb-pane" :class="{ 'gt-wb-pane--active': active }" @click="$emit('activate')">
    <div class="gt-wb-pane__head">
      <span class="gt-wb-pane__title">{{ title }}</span>
      <span class="gt-wb-pane__hint">{{ hint }}</span>
      <span class="gt-wb-pane__tools">
        <el-button size="small" link :disabled="!nodes.length" @click.stop="$emit('expand-mode', 'all')">全部展开</el-button>
        <el-button size="small" link :disabled="!nodes.length" title="只列出各级标题和表，收起表内的行"
          @click.stop="$emit('expand-mode', 'tables')">收起到表</el-button>
        <el-button size="small" link :disabled="!nodes.length" @click.stop="$emit('expand-mode', 'none')">全部折叠</el-button>
      </span>
    </div>
    <div class="gt-wb-pane__filter" @click.stop>
      <el-input :model-value="search" size="small" clearable placeholder="搜索表名 / 行名 / 企业"
        class="gt-wb-pane__search" @update:model-value="(v: string) => $emit('update:search', v)" />
      <el-checkbox :model-value="onlyPending" size="small"
        @update:model-value="(v: string | number | boolean) => $emit('update:onlyPending', Boolean(v))">只看未对应</el-checkbox>
      <el-button size="small" link type="primary" :disabled="!pendingCount" @click="$emit('next-pending')">
        下一个未对应（{{ pendingCount }}）</el-button>
    </div>
    <div ref="bodyEl" class="gt-wb-pane__body" :data-wb-side="side" @scroll.passive="$emit('scroll')">
      <div v-for="n in nodes" :key="n.key" :data-wb-key="n.key"
        class="gt-wb-node" :class="nodeClass(n)" :style="{ paddingLeft: `${8 + n.level * 16}px` }"
        :draggable="side === 'source' && n.selectable"
        :title="n.reason || undefined"
        @dragstart="onDragStart(n, $event)"
        @dragover.prevent="side === 'target' && n.selectable && ($event.dataTransfer!.dropEffect = 'link')"
        @drop.prevent="side === 'target' && n.selectable && $emit('drop', n.key)"
        @click.stop="onClick(n, $event)">
        <span v-if="n.kind === 'subject' || n.kind === 'table' || n.kind === 'heading'" class="gt-wb-node__caret"
          @click.stop="$emit('toggle', n.key)">{{ expanded.has(n.key) ? '▾' : '▸' }}</span>
        <span v-else class="gt-wb-node__caret" />
        <span class="gt-wb-node__label">{{ n.label }}</span>
        <span v-if="n.sub" class="gt-wb-node__sub">{{ n.sub }}</span>
        <span v-if="n.entityLabel" class="gt-wb-node__entity">{{ n.entityLabel }}</span>
        <span v-if="n.kind === 'row' && n.amount != null" class="gt-wb-node__amount">{{ formatAmount(n.amount) }}</span>
        <span v-if="decisions.get(n.key)" class="gt-wb-node__badge" :class="`gt-wb-node__badge--${decisions.get(n.key)!.tone}`"
          :title="decisions.get(n.key)?.reason">
          {{ decisions.get(n.key)!.text }}</span>
        <span v-if="(n.reason || decisions.get(n.key)?.reason) && n.kind !== 'row'" class="gt-wb-node__warn"
          :title="n.reason || decisions.get(n.key)?.reason">{{ n.reason || decisions.get(n.key)?.reason }}</span>
        <el-button v-if="side === 'target' && n.kind === 'table' && !readonly" size="small" link type="primary"
          class="gt-wb-node__action" @click.stop="$emit('table-action', n.key)">
          {{ n.templateBound ? '汇总设置' : '按来源生成行' }}
        </el-button>
      </div>
      <el-empty v-if="!nodes.length" :description="emptyText" :image-size="60" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import type { WbNode } from './workbenchTree'

export interface NodeBadge { text: string; tone: 'ok' | 'review' | 'ignored' | 'pending'; reason?: string }

const props = defineProps<{
  side: 'source' | 'target'
  title: string
  hint: string
  emptyText: string
  nodes: WbNode[]
  expanded: Set<string>
  selected: Set<string>
  paired: Set<string>
  cursor: string | null
  active: boolean
  readonly?: boolean
  decisions: Map<string, NodeBadge>
  search?: string
  onlyPending?: boolean
  pendingCount?: number
}>()

const emit = defineEmits<{
  (e: 'toggle', key: string): void
  (e: 'expand-mode', mode: 'all' | 'tables' | 'none'): void
  (e: 'update:search', value: string): void
  (e: 'update:onlyPending', value: boolean): void
  (e: 'next-pending'): void
  (e: 'select', key: string, additive: boolean, range: boolean): void
  (e: 'locate', key: string): void
  (e: 'table-action', key: string): void
  (e: 'dragstart', key: string): void
  (e: 'drop', key: string): void
  (e: 'scroll'): void
  (e: 'activate'): void
}>()

const bodyEl = ref<HTMLElement | null>(null)
defineExpose({ bodyEl })

function nodeClass(n: WbNode) {
  return {
    [`gt-wb-node--${n.kind}`]: true,
    'gt-wb-node--selected': props.selected.has(n.key),
    'gt-wb-node--paired': props.paired.has(n.key),
    'gt-wb-node--cursor': props.cursor === n.key,
    'gt-wb-node--disabled': n.disabled,
    'gt-wb-node--total': n.rowType === 'total' || n.rowType === 'subtotal',
  }
}

function onClick(n: WbNode, ev: MouseEvent) {
  if (!n.selectable) {
    if (n.kind === 'subject' || n.kind === 'heading') {
      emit('activate')
      emit('locate', n.key)
    }
    return
  }
  emit('select', n.key, ev.ctrlKey || ev.metaKey, ev.shiftKey)
  emit('locate', n.key)
}

function onDragStart(n: WbNode, ev: DragEvent) {
  if (!n.selectable) return
  ev.dataTransfer?.setData('text/plain', n.key)
  if (ev.dataTransfer) ev.dataTransfer.effectAllowed = 'link'
  emit('dragstart', n.key)
}

function formatAmount(v: number): string {
  return v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
</script>

<style scoped>
.gt-wb-pane { display: flex; flex-direction: column; min-width: 0; min-height: 0; border: 1px solid var(--gt-color-border, #dcdfe6); border-radius: 4px; background: var(--gt-color-bg-white, #fff); }
.gt-wb-pane--active { border-color: var(--el-color-primary); }
.gt-wb-pane__head { display: flex; align-items: baseline; gap: 8px; padding: 6px 10px; border-bottom: 1px solid var(--gt-color-border-light, #ebeef5); flex-shrink: 0; }
.gt-wb-pane__title { font-weight: 600; font-size: 13px; }
.gt-wb-pane__hint { font-size: 12px; color: var(--gt-color-text-tertiary, #909399); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.gt-wb-pane__tools { margin-left: auto; flex-shrink: 0; display: flex; gap: 2px; }
.gt-wb-pane__tools .el-button + .el-button { margin-left: 4px; }
.gt-wb-pane__filter { display: flex; align-items: center; gap: 10px; padding: 4px 10px; border-bottom: 1px solid var(--gt-color-border-light, #ebeef5); flex-shrink: 0; }
.gt-wb-pane__search { width: 220px; flex-shrink: 1; min-width: 120px; }
.gt-wb-pane__body { flex: 1; min-height: 0; overflow: auto; position: relative; }
.gt-wb-node { display: flex; align-items: center; gap: 6px; min-height: 26px; padding-right: 8px; font-size: 12px; cursor: pointer; border-left: 3px solid transparent; white-space: nowrap; }
.gt-wb-node:hover { background: var(--gt-color-bg-hover, #f5f7fa); }
.gt-wb-node--subject { font-weight: 600; background: var(--gt-color-bg-light, #fafafa); }
.gt-wb-node--heading { font-weight: 600; color: var(--gt-color-text-secondary, #606266); }
.gt-wb-node--table { font-weight: 600; }
.gt-wb-node--group { color: var(--gt-color-text-secondary, #606266); font-style: italic; cursor: default; }
.gt-wb-node--header { color: var(--gt-color-text-secondary, #606266); cursor: default; background: var(--gt-color-bg-light, #fafafa); border-top: 1px solid var(--gt-color-border-light, #ebeef5); border-bottom: 1px solid var(--gt-color-border-light, #ebeef5); }
.gt-wb-node--total .gt-wb-node__label { font-weight: 600; }
.gt-wb-node--disabled { color: var(--gt-color-text-tertiary, #909399); }
.gt-wb-node--selected { background: var(--el-color-primary-light-9); }
.gt-wb-node--cursor { outline: 1px dashed var(--el-color-primary); outline-offset: -1px; }
/* 双向定位的专用高亮：与悬停 / 选中区分（R4.3） */
.gt-wb-node--paired { background: var(--gt-wb-paired-bg, #fff4d6); border-left-color: var(--gt-wb-paired-bar, #e6a23c); }
.gt-wb-node__caret { width: 12px; flex-shrink: 0; color: var(--gt-color-text-tertiary, #909399); }
.gt-wb-node__label { overflow: hidden; text-overflow: ellipsis; }
.gt-wb-node__sub { color: var(--gt-color-text-tertiary, #909399); font-weight: normal; overflow: hidden; text-overflow: ellipsis; }
.gt-wb-node__entity { flex-shrink: 0; padding: 0 6px; border-radius: 8px; font-size: 11px; line-height: 18px; background: var(--gt-color-bg-light, #f4f4f5); color: var(--gt-color-text-secondary, #606266); max-width: 120px; overflow: hidden; text-overflow: ellipsis; }
.gt-wb-node__amount { margin-left: auto; color: var(--gt-color-text-secondary, #606266); font-variant-numeric: tabular-nums; }
.gt-wb-node__badge { margin-left: auto; padding: 0 6px; border-radius: 8px; font-size: 11px; line-height: 18px; max-width: 160px; overflow: hidden; text-overflow: ellipsis; }
.gt-wb-node__amount + .gt-wb-node__badge { margin-left: 6px; }
.gt-wb-node__badge--ok { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.gt-wb-node__badge--review { background: var(--el-color-warning-light-9); color: var(--el-color-warning); }
.gt-wb-node__badge--ignored { background: var(--gt-color-bg-light, #f4f4f5); color: var(--gt-color-text-tertiary, #909399); }
.gt-wb-node__badge--pending { background: var(--el-color-danger-light-9); color: var(--el-color-danger); }
.gt-wb-node__action { flex-shrink: 0; }
.gt-wb-node__warn { color: var(--el-color-warning); font-weight: normal; font-size: 11px; overflow: hidden; text-overflow: ellipsis; }
</style>
