<template>
  <div
    class="gt-virtual-table-wrapper"
    :tabindex="cellGrid ? 0 : undefined"
    :role="cellGrid ? 'grid' : undefined"
    :aria-rowcount="cellGrid ? data.length : undefined"
    :aria-colcount="cellGrid ? columns.length : undefined"
    @keydown="onGridKeydown"
  >
    <!-- 虚拟滚动模式：数据行 > 500 -->
    <el-table-v2
      v-if="useVirtual"
      :columns="virtualColumns"
      :data="data"
      :width="tableWidth"
      :height="tableHeight"
      :row-height="rowHeight"
      :header-height="headerHeight"
      :row-event-handlers="rowEventHandlers"
      :row-class="virtualRowClass"
      fixed
      @rows-rendered="onRowsRendered"
    />
    <!-- 标准模式：数据行 ≤ 500，使用 el-table -->
    <el-table
      v-else
      :data="data"
      :border="border"
      :max-height="tableHeight"
      :highlight-current-row="highlightCurrentRow"
      :row-class-name="rowClassName"
      size="small"
      style="width: 100%"
      @row-click="$emit('row-click', $event)"
      @row-dblclick="$emit('row-dblclick', $event)"
      @row-contextmenu="onElTableContextmenu"
      @selection-change="$emit('selection-change', $event)"
    >
      <slot />
    </el-table>
    <!-- 读屏播报：当前选中格（契约 virtualAnnounceText，与 GridKernel 同口径） -->
    <div v-if="cellGrid" class="gt-vt-sr-only" aria-live="polite">{{ announceText }}</div>
    <!-- 底部虚拟滚动提示 -->
    <div v-if="useVirtual" class="gt-vt-status-bar">
      <span>共 {{ data.length.toLocaleString() }} 行</span>
      <span class="gt-vt-badge">虚拟滚动已启用</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, h, onBeforeUnmount, ref, toRef, watch } from 'vue'
import { useVirtualTable, VIRTUAL_THRESHOLD, type VirtualColumn } from '@/composables/useVirtualTable'
import {
  VirtualTableAdapter,
  virtualAnnounceText,
  virtualKeyAction,
  type VirtualCellRef,
  type VirtualGridColumn,
} from '@/components/grid/virtualInteractionContract'

export interface GtVirtualTableColumn {
  key: string
  prop: string
  label: string
  width?: number
  minWidth?: number
  align?: 'left' | 'center' | 'right'
  sortable?: boolean
  formatter?: (row: any, col: any, cellValue: any) => string
}

const props = withDefaults(defineProps<{
  data: any[]
  columns?: GtVirtualTableColumn[]
  border?: boolean
  highlightCurrentRow?: boolean
  rowClassName?: string | ((params: { row: any; rowIndex: number }) => string)
  width?: number
  height?: number
  rowHeight?: number
  headerHeight?: number
  /**
   * 稳定行 key 提取器。**传了才启用 C1 交互契约**（逻辑选区 / 回收协议 / 读屏播报），
   * 不传则行为与原先完全一致（现有调用方零影响）。
   */
  rowKey?: (row: any, rowIndex: number) => string
}>(), {
  columns: () => [],
  border: true,
  highlightCurrentRow: true,
  width: 1200,
  height: 600,
  rowHeight: 36,
  headerHeight: 40,
})

const emit = defineEmits<{
  (e: 'row-click', row: any): void
  (e: 'row-dblclick', row: any): void
  (e: 'row-contextmenu', row: any, column: any, event: MouseEvent): void
  (e: 'selection-change', rows: any[]): void
  (e: 'cell-selection-change', cells: VirtualCellRef[]): void
}>()

const tableWidth = ref(props.width)
const tableHeight = ref(props.height)

/** 契约列描述：列 key 与 virtualColumns 同源（key || prop），读屏标题与表头同一份 */
const contractColumns = computed<VirtualGridColumn[]>(() =>
  props.columns.map((col) => ({
    key: col.key || col.prop,
    title: col.label,
    align: col.align,
  })),
)

/** 是否启用单元格级交互契约（仅传了 rowKey 才启用） */
const cellGrid = computed(() => typeof props.rowKey === 'function')

let adapter: VirtualTableAdapter<any> | null = null
const selectionTick = ref(0)
let offSelection: (() => void) | null = null

function ensureAdapter(): VirtualTableAdapter<any> | null {
  if (!cellGrid.value) return null
  if (!adapter) {
    adapter = new VirtualTableAdapter<any>({
      rows: props.data,
      columns: contractColumns.value,
      rowKey: props.rowKey!,
    })
    offSelection = adapter.selection.onChange(() => {
      selectionTick.value++
      emit('cell-selection-change', adapter!.selection.selectedRefs())
    })
  }
  return adapter
}
ensureAdapter()

// 数据 / 列变化：选区按行 key 收缩，编辑会话校验行身份（契约 syncData）
watch(
  () => [props.data, contractColumns.value] as const,
  ([rows, cols]) => { adapter?.syncData(rows, cols) },
)

onBeforeUnmount(() => { offSelection?.(); offSelection = null; adapter = null })

function refOf(rowData: any, rowIndex: number, colKey: string): VirtualCellRef {
  return { rowKey: props.rowKey!(rowData, rowIndex), colKey }
}

/** 渲染窗口回写：滚出窗口的编辑会话先提交再回收（契约 syncVisibleWindow） */
function onRowsRendered(info: { rowVisibleStart: number; rowVisibleEnd: number }) {
  if (!adapter) return
  const keys: string[] = []
  for (let i = info.rowVisibleStart; i <= info.rowVisibleEnd && i < props.data.length; i++) {
    if (i >= 0) keys.push(props.rowKey!(props.data[i], i))
  }
  void adapter.syncVisibleWindow(keys)
}

/** 将 GtVirtualTableColumn 转为 el-table-v2 的 VirtualColumn */
const virtualColumns = computed<VirtualColumn[]>(() =>
  props.columns.map((col) => {
    const colKey = col.key || col.prop
    const plain = col.formatter
      ? ({ rowData, cellData }: any) => col.formatter!(rowData, col, cellData)
      : null
    return {
      key: colKey,
      dataKey: col.prop,
      title: col.label,
      width: col.width || col.minWidth || 150,
      align: col.align || 'left',
      sortable: col.sortable ?? false,
      // 启用契约时一律走带选区标记的渲染；否则保持原行为（有 formatter 才自定义）
      cellRenderer: cellGrid.value
        ? ({ rowData, cellData, rowIndex }: any) => {
            const ref_ = refOf(rowData, rowIndex, colKey)
            void selectionTick.value // 选区变化时重渲染
            const selected = adapter?.selection.isInSelection(ref_) ?? false
            const text = plain ? plain({ rowData, cellData }) : (cellData == null ? '' : String(cellData))
            return h('div', {
              class: ['gt-vcell', selected ? 'gt-vcell--selected' : ''],
              role: 'gridcell',
              'aria-selected': selected ? 'true' : 'false',
              'data-row-key': ref_.rowKey,
              'data-col-key': colKey,
              style: { width: '100%', textAlign: col.align || 'left' },
              onClick: (e: MouseEvent) => {
                if (!adapter) return
                if (e.shiftKey) adapter.selection.extendTo(ref_)
                else adapter.selection.select(ref_)
              },
            }, text)
          }
        : plain
          ? ({ rowData, cellData }: any) => h('span', {}, plain({ rowData, cellData }))
          : undefined,
      headerCellRenderer: ({ column }: any) =>
        h('div', {
          class: 'gt-vcol-header',
          style: { textAlign: col.align || 'left', width: '100%', padding: '0 8px' },
        }, [h('span', { class: 'gt-vcol-title' }, col.label)]),
    }
  }),
)

/** 键盘导航：键位表来自契约 virtualKeyAction（与 GridKernel 同一张表） */
function onGridKeydown(e: KeyboardEvent) {
  if (!adapter) return
  const act = virtualKeyAction(e)
  if (act.kind === 'move') {
    e.preventDefault()
    adapter.selection.moveBy(act.dr ?? 0, act.dc ?? 0, { extend: act.extend })
  } else if (act.kind === 'cancel') {
    adapter.selection.clearSelection()
  } else if (e.key.toLowerCase() === 'a' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault()
    adapter.selection.selectAll()
  }
}

/** 读屏文案：列标题 + 行号 + 显示值（契约 virtualAnnounceText） */
const announceText = computed(() => {
  void selectionTick.value
  const sel = adapter?.selection.selection
  if (!adapter || !sel) return ''
  const row = props.data[adapter.selection.rowIndex(sel.active.rowKey)]
  const col = contractColumns.value.find((c) => c.key === sel.active.colKey)
  if (!row || !col) return ''
  const info = adapter.displayOf(sel.active, row)
  return virtualAnnounceText(col.title, adapter.selection.rowIndex(sel.active.rowKey) + 1, info.display, false)
})

const { useVirtual, rowEventHandlers } = useVirtualTable({
  rows: toRef(props, 'data'),
  columns: virtualColumns,
  width: tableWidth,
  height: tableHeight,
  rowHeight: props.rowHeight,
  headerHeight: props.headerHeight,
  onRowDblclick: (row) => emit('row-dblclick', row),
  onRowContextmenu: (row, event) => emit('row-contextmenu', row, null, event as MouseEvent),
  onRowClick: (row) => emit('row-click', row),
})

/** 虚拟模式行样式 */
function virtualRowClass({ rowIndex }: { rowIndex: number }) {
  return rowIndex % 2 === 1 ? 'gt-vrow-stripe' : ''
}

/** 供 C2/C3 接入方取得契约实例（选区 / 编辑回收 / 批注索引） */
defineExpose({ getAdapter: () => adapter })

/** el-table 右键菜单事件转发 */
function onElTableContextmenu(row: any, column: any, event: MouseEvent) {
  emit('row-contextmenu', row, column, event)
}
</script>

<style scoped>
.gt-virtual-table-wrapper {
  width: 100%;
}

.gt-vt-status-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 12px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  border-top: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-lighter);
}

.gt-vt-badge {
  color: var(--el-color-success);
  font-weight: 500;
}

.gt-vcol-header {
  display: flex;
  align-items: center;
  height: 100%;
}

.gt-vcol-title {
  font-weight: 600;
  font-size: 13px;
}

.gt-vcell--selected {
  outline: 2px solid var(--el-color-primary);
  outline-offset: -2px;
  background: var(--el-color-primary-light-9);
}

.gt-vt-sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}

:deep(.gt-vrow-stripe) {
  background: var(--el-fill-color-lighter);
}
</style>
