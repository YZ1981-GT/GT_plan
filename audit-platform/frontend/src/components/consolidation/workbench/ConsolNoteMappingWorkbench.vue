<template>
  <el-dialog :model-value="visible" fullscreen append-to-body destroy-on-close class="gt-wb-dialog"
    :title="`明细对应工作台 · ${wb.data.value?.consol_parent || '…'}`" :before-close="beforeClose">
    <div class="gt-wb" tabindex="0" @keydown="onKeydown" data-testid="consol-note-workbench">
      <div class="gt-wb__toolbar">
        <el-tag size="small" type="info">{{ stats.usable_entity_count }}/{{ stats.entity_count }} 家企业可用</el-tag>
        <el-tag size="small" :type="stats.table_needs_review ? 'warning' : 'success'">
          表对应 {{ stateTables.length }}（需复核 {{ stats.table_needs_review }}）</el-tag>
        <el-tag v-if="stats.table_unmatched" size="small" type="info">未匹配 {{ stats.table_unmatched }}</el-tag>
        <el-tag size="small" :type="wb.pending.value ? 'danger' : 'success'">未处理行 {{ wb.pending.value }}</el-tag>
        <el-tag v-if="wb.templateId.value" size="small" type="primary" closable @close="wb.load({ template: null })">
          已引用模板</el-tag>
        <span class="gt-wb__spacer" />
        <el-button size="small" :disabled="!wb.canUndo.value" @click="wb.undo()">撤销</el-button>
        <el-button size="small" @click="templateMode = 'pick'">引用模板</el-button>
        <el-button size="small" :disabled="readonly" @click="templateMode = 'save'">保存为模板</el-button>
        <el-dropdown size="small" @command="onExport">
          <el-button size="small">导出</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="blank">导出空模板</el-dropdown-item>
              <el-dropdown-item command="prefilled">导出半成品（含当前对应）</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-button size="small" :disabled="readonly" @click="fileInput?.click()">导入</el-button>
        <input ref="fileInput" type="file" accept=".xlsx" class="gt-wb__file" @change="onImportFile" />
        <el-button size="small" :loading="wb.loading.value" @click="wb.load()">刷新</el-button>
      </div>
      <el-alert v-if="unusable.length" type="warning" :closable="false" show-icon class="gt-wb__alert"
        :title="`${unusable.length} 家企业的单体附注不可用，不参与对应`">
        <span v-for="e in unusable.slice(0, 6)" :key="e.node_key" class="gt-wb__alert-item">
          {{ e.company_name || e.node_key }}：{{ e.reason || '读不到来源' }}</span>
      </el-alert>
      <div ref="panesEl" v-loading="wb.loading.value" class="gt-wb__panes">
        <WorkbenchPane ref="sourcePane" side="source" title="下属企业单体附注" :active="active === 'source'"
          hint="拖表到右侧表 = 表对应；拖行到右侧行 = 行对应（Ctrl / Shift 多选）" empty-text="没有可用的下属企业附注"
          :nodes="shown.source" :expanded="expanded.source" :selected="selected" :paired="focus.paired.value"
          :cursor="cursor.source" :decisions="sourceBadges"
          @toggle="(k: string) => toggle('source', k)" @select="onSelect" @locate="(k: string) => focus.locate('source', k)"
          @dragstart="onDragStart" @scroll="redraw" @activate="active = 'source'" />
        <div class="gt-wb__gutter" />
        <WorkbenchPane ref="targetPane" side="target" title="合并附注目标结构" :active="active === 'target'"
          hint="点表或行可在左侧定位对应来源；未绑定模板的表点「按来源生成行」" empty-text="本科目没有可对应的合并表"
          :nodes="shown.target" :expanded="expanded.target" :selected="targetSelected" :paired="focus.paired.value"
          :cursor="cursor.target" :decisions="targetBadges"
          @toggle="(k: string) => toggle('target', k)" @select="onTargetSelect"
          @locate="(k: string) => focus.locate('target', k)" @drop="onDrop" @scroll="redraw" @activate="active = 'target'" />
        <WorkbenchLinks ref="linksRef" :links="wb.links.value" :paired="focus.paired.value" :container="panesEl"
          :source-body="sourcePane?.bodyEl ?? null" :target-body="targetPane?.bodyEl ?? null" :match-label="matchLabel" />
      </div>
    </div>
    <template #footer>
      <div class="gt-wb__footer">
        <span class="gt-wb__keys">键盘：↑↓ 移动 · ← → 折叠 / 展开 · Tab 切换左右 · 空格选中 · Enter 对应 · Delete 清除 · I 忽略 · Ctrl+Z 撤销</span>
        <el-button @click="requestClose">关闭</el-button>
        <el-button :disabled="readonly || !wb.dirty.value" :loading="wb.saving.value" @click="wb.saveDraft()">保存草稿</el-button>
        <el-button type="warning" :disabled="readonly" :loading="wb.saving.value" @click="onConfirm(false)">确认映射</el-button>
        <el-button type="primary" :disabled="readonly" :loading="wb.saving.value" @click="onConfirm(true)">确认并汇总</el-button>
      </div>
    </template>
  </el-dialog>

  <WorkbenchTemplateDialog v-if="templateMode" :mode="templateMode" :project-id="projectId"
    :template-type="wb.data.value?.template_type || ''" :consol-parent="wb.data.value?.consol_parent || ''"
    :scope="wb.scope()" :payload="wb.payload()" @close="templateMode = null" @pick="onPickTemplate" />
  <WorkbenchImportPreview v-if="importResult" :result="importResult" :data="wb.data.value"
    @close="importResult = null" @adopt="onAdoptImport" />
  <WorkbenchGenerateDialog v-if="generateFor" :project-id="projectId" :year="year"
    :consol-section-id="generateFor.consol_section_id" :target-title="generateFor.title" :readonly="readonly"
    @close="generateFor = null" @generated="onGenerated" />
  <WorkbenchAggSettings v-if="aggSettingsFor" :consol-section-id="aggSettingsFor.consol_section_id"
    :title="aggSettingsFor.title" :headers="aggSettingsFor.headers" :agg-kind="aggSettingsFor.aggKind"
    :initial="wb.aggOptions.value[aggSettingsFor.consol_section_id]" :entities="entityTreeNodes"
    @close="aggSettingsFor = null" @apply="onApplyAgg" />
</template>

<script setup lang="ts">
/**
 * 合并附注明细对应工作台（spec consol-note-mapping-workbench）：左 = 下属企业单体附注，右 = 合并目标结构。
 * 拖拽 / 键盘建立表对应与行对应，连线显示对应关系，点任一侧的表或行在对侧定位并专用高亮。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  exportWorkbench, importWorkbench, type WbAggOption, type WbImportResult, type WbStats,
} from '@/services/consolNoteWorkbenchApi'
import { getWorksheetTree, type ConsolTreeNode } from '@/services/consolidationApi'
import WorkbenchPane, { type NodeBadge } from './WorkbenchPane.vue'
import WorkbenchLinks from './WorkbenchLinks.vue'
import WorkbenchTemplateDialog from './WorkbenchTemplateDialog.vue'
import WorkbenchImportPreview from './WorkbenchImportPreview.vue'
import WorkbenchGenerateDialog from './WorkbenchGenerateDialog.vue'
import WorkbenchAggSettings from './WorkbenchAggSettings.vue'
import { errorMessage, useWorkbenchDraft } from './useWorkbenchDraft'
import { handleWorkbenchKey, type Pane } from './useWorkbenchKeyboard'
import { useWorkbenchFocus } from './useWorkbenchFocus'
import { MATCH_LABELS } from './workbenchLabels'
import { rowMappingRef, sourceRowId, sourceTableId, targetRowId, targetTableId, type SourceRowRef } from './workbenchModel'
import { sourceNodes, targetNodes, visibleNodes, type WbNode } from './workbenchTree'

const props = defineProps<{
  visible: boolean
  projectId: string
  year: number
  /** 当前章节号（科目由后端按章节映射换算） */
  sectionId?: string
  consolParent?: string
  nodeKey?: string | null
  readonly?: boolean
}>()
const emit = defineEmits<{ (e: 'update:visible', v: boolean): void; (e: 'confirmed'): void }>()

const wb = useWorkbenchDraft(() => props.projectId,
  () => ({ year: props.year, consol_parent: props.consolParent || '', node_key: props.nodeKey || null }),
  () => props.sectionId || '')

const active = ref<Pane>('source')
const expanded = ref<Record<Pane, Set<string>>>({ source: new Set(), target: new Set() })
const cursor = ref<Record<Pane, string | null>>({ source: null, target: null })
const selected = ref<Set<string>>(new Set())
const targetSelected = ref<Set<string>>(new Set())
const dragKey = ref<string | null>(null)
const templateMode = ref<'pick' | 'save' | null>(null)
const importResult = ref<WbImportResult | null>(null)
/** 未绑定模板的合并表「按来源生成行」预览弹窗目标（任务 13 / R1.6） */
const generateFor = ref<{ consol_section_id: string; title: string } | null>(null)
/** 「汇总设置」弹层目标表（spec consol-note-agg-rules-three-tiers 任务 4 / R7.2） */
const aggSettingsFor = ref<{ consol_section_id: string; title: string; headers: string[];
  aggKind?: 'fixed' | 'floating' | 'mixed' } | null>(null)
/** 企业树节点（汇总设置「选择节点」的勾选树数据；合并项目树接口，取数失败降级为空清单） */
const consolTree = ref<any[] | null>(null)
const entityTreeNodes = computed(() => consolTree.value || [])
const fileInput = ref<HTMLInputElement | null>(null)
const panesEl = ref<HTMLElement | null>(null)
const sourcePane = ref<InstanceType<typeof WorkbenchPane> | null>(null)
const targetPane = ref<InstanceType<typeof WorkbenchPane> | null>(null)
const linksRef = ref<InstanceType<typeof WorkbenchLinks> | null>(null)

const nodes = { source: computed(() => sourceNodes(wb.data.value)), target: computed(() => targetNodes(wb.data.value)) }
const shown = computed(() => ({
  source: visibleNodes(nodes.source.value, expanded.value.source),
  target: visibleNodes(nodes.target.value, expanded.value.target),
}))
const nodeByKey = computed(() => new Map([...nodes.source.value, ...nodes.target.value].map((n) => [n.key, n])))
const unusable = computed(() => (wb.data.value?.entities || []).filter((e) => e.status !== 'found'))
const stats = computed<WbStats>(() => wb.data.value?.stats || {
  entity_count: 0, usable_entity_count: 0, target_count: 0, table_pairs: 0, table_mapped: 0, table_confirmed: 0,
  table_needs_review: wb.state.value.tables.filter((t) => !t.auto).length, table_unmatched: 0, row_total: 0,
  row_done: 0, row_pending: 0, row_needs_review: 0,
})
/** 草稿里的真实表对应（unmatched 预设不是对应关系，不计入「表对应 N」与连线）。 */
const stateTables = computed(() => wb.state.value.tables.filter((t) => t.match_type !== 'unmatched'))
const matchLabel = (type: string) => MATCH_LABELS[type] || type

const focus = useWorkbenchFocus({
  links: wb.links,
  nodes,
  expanded: {
    source: computed({ get: () => expanded.value.source, set: (v) => { expanded.value = { ...expanded.value, source: v } } }),
    target: computed({ get: () => expanded.value.target, set: (v) => { expanded.value = { ...expanded.value, target: v } } }),
  },
  bodies: { source: () => sourcePane.value?.bodyEl ?? null, target: () => targetPane.value?.bodyEl ?? null },
  onMoved: () => redraw(),
})

function redraw() {
  linksRef.value?.redraw()
}

async function open() {
  await wb.load()
  loadConsolTree()
  // 默认展开到表一级（科目、各级标题、合并表），行按需展开
  // 展开到科目、标题行与表三级，行 / 分组 / 表头行随表一起展开（用户拍板：标题行建树形 + 科目表格必须有表头行在）
  expanded.value = {
    source: new Set(nodes.source.value.filter((n) => n.kind === 'subject' || n.kind === 'heading' || n.kind === 'table').map((n) => n.key)),
    target: new Set(nodes.target.value.filter((n) => n.kind === 'subject' || n.kind === 'heading' || n.kind === 'table').map((n) => n.key)),
  }
  selected.value = new Set()
  focus.clear()
  await nextTick()
  redraw()
}

watch(() => props.visible, (v) => { if (v) void open() }, { immediate: true })
watch([() => wb.links.value, expanded, shown], () => nextTick(redraw))

/**
 * 企业树（汇总设置「选择节点」的勾选数据）：非阻断加载，失败静默降级为空清单
 * （弹层内显示「暂无可勾选的企业节点」提示，不影响工作台其余功能）。
 */
async function loadConsolTree() {
  try {
    const res = await getWorksheetTree(props.projectId)
    const tree = (res as any)?.tree
    consolTree.value = tree ? [toAggTreeNode(tree)] : []
  } catch {
    consolTree.value = []
  }
}

interface AggTreeNode { node_key: string; label: string; children?: AggTreeNode[] }
function toAggTreeNode(n: ConsolTreeNode): AggTreeNode {
  return {
    node_key: n.node_key,
    label: n.display_name || n.company_name || n.node_key,
    children: (n.children || []).map(toAggTreeNode),
  }
}

/** 打开某张合并表的「汇总设置」（固定表也可打开：范围选择对固定行求和生效，归并部分禁用）。 */
function openAggSettings(sid: string) {
  const target = (wb.data.value?.targets || []).find((t) => t.consol_section_id === sid)
  if (!target) return
  aggSettingsFor.value = {
    consol_section_id: sid, title: target.title, headers: target.headers || [],
    aggKind: target.agg_kind,
  }
}

/** 汇总设置「应用」：写回草稿 agg_options（每表独立），后续「保存草稿 / 确认映射」原样带回。 */
function onApplyAgg(option: WbAggOption) {
  if (!aggSettingsFor.value) return
  wb.setAggOption(aggSettingsFor.value.consol_section_id, option)
  aggSettingsFor.value = null
}

function toggle(side: Pane, key: string, open?: boolean) {
  const next = new Set(expanded.value[side])
  if (open ?? !next.has(key)) next.add(key)
  else next.delete(key)
  expanded.value = { ...expanded.value, [side]: next }
}

let anchorKey: string | null = null
function onSelect(key: string, additive: boolean, range: boolean) {
  cursor.value = { ...cursor.value, source: key }
  active.value = 'source'
  const node = nodeByKey.value.get(key)
  if (range && anchorKey) {
    const list = shown.value.source.filter((n) => n.selectable && n.kind === node?.kind)
    const [a, b] = [list.findIndex((n) => n.key === anchorKey), list.findIndex((n) => n.key === key)]
    if (a >= 0 && b >= 0) {
      selected.value = new Set(list.slice(Math.min(a, b), Math.max(a, b) + 1).map((n) => n.key))
      return
    }
  }
  const next = additive ? new Set(selected.value) : new Set<string>()
  if (additive && next.has(key)) next.delete(key)
  else next.add(key)
  selected.value = next
  anchorKey = key
}

function onTargetSelect(key: string) {
  cursor.value = { ...cursor.value, target: key }
  targetSelected.value = new Set([key])
  active.value = 'target'
  // 未绑定明细模板的合并表：点表节点打开「按来源生成行」预览（任务 13 / R1.6）
  const node = nodeByKey.value.get(key)
  if (node?.kind === 'table' && node.sid && !node.templateBound && !props.readonly) {
    generateFor.value = { consol_section_id: node.sid, title: node.label }
  }
  // 已绑定模板的合并表：点表节点打开「汇总设置」（spec consol-note-agg-rules-three-tiers 任务 4）；
  // 未绑定模板的表先走生成弹窗，不叠开汇总设置
  if (node?.kind === 'table' && node.sid && node.templateBound) {
    openAggSettings(node.sid)
  }
}

/** 生成成功后重新载入工作台（右栏模板行来自新绑定版本）；未保存的草稿改动先提醒。 */
async function onGenerated() {
  generateFor.value = null
  if (wb.dirty.value) {
    const ok = await ElMessageBox.confirm('生成会重新载入工作台，当前未保存的草稿改动会丢失。继续吗？', '按来源生成',
      { type: 'warning', confirmButtonText: '继续', cancelButtonText: '取消' }).then(() => true, () => false)
    if (!ok) return
  }
  await wb.load()
  await open()
}

function onDragStart(key: string) {
  dragKey.value = key
  if (!selected.value.has(key)) selected.value = new Set([key])
}

function selectedSourceNodes(): WbNode[] {
  return [...selected.value].map((k) => nodeByKey.value.get(k)).filter((n): n is WbNode => !!n && n.selectable)
}

/** 把左栏选中的表 / 行对应到右栏 ``targetKey``（拖放与 Enter 共用）。 */
async function applyTo(targetKey: string) {
  const target = nodeByKey.value.get(targetKey)
  const sources = selectedSourceNodes()
  if (!target?.sid || !sources.length || props.readonly) return
  if (target.kind === 'table') {
    const tables = sources.filter((n) => n.kind === 'table')
    if (!tables.length) { ElMessage.warning('行请拖到右侧合并表的具体行上；表才拖到合并表上'); return }
    for (const t of tables) await wb.linkTable(t.entity!, target.sid, t.tableKey!, t.ordinal!, t.tableName || '')
  } else if (target.kind === 'row') {
    const rows = sources.filter((n) => n.kind === 'row' && n.rowRef)
    if (!rows.length) { ElMessage.warning('单体表请拖到右侧的合并表标题上建立表对应'); return }
    wb.linkRows(rows.map((n) => n.rowRef!), target.sid, target.targetRow!)
  }
  await focus.locate('target', targetKey)
}

function onDrop(targetKey: string) {
  void applyTo(targetKey).finally(() => { dragKey.value = null })
}

function sidsOf(ref: { entity: string; tableKey: string; ordinal: number }): string[] {
  return wb.state.value.tables.filter((t) => t.entity_node_key === ref.entity && t.source_table_key === ref.tableKey
    && t.source_table_ordinal === ref.ordinal).map((t) => t.consol_section_id)
}

function clearSelection() {
  for (const n of selectedSourceNodes()) {
    if (n.kind === 'row' && n.rowRef) for (const sid of sidsOf(n.rowRef)) wb.clear([n.rowRef], sid)
    if (n.kind === 'table') {
      for (const sid of sidsOf({ entity: n.entity!, tableKey: n.tableKey!, ordinal: n.ordinal! })) wb.unlinkTable(n.entity!, sid)
    }
  }
}

function ignoreSelection() {
  const rows = selectedSourceNodes().filter((n) => n.kind === 'row' && n.rowRef)
  if (!rows.length) { ElMessage.info('请先在左栏选中要忽略的行'); return }
  for (const n of rows) for (const sid of sidsOf(n.rowRef!)) wb.ignore([n.rowRef as SourceRowRef], sid)
}

function onKeydown(ev: KeyboardEvent) {
  const handled = handleWorkbenchKey(ev, {
    active: active.value, cursor: cursor.value, visible: shown.value, expanded: expanded.value,
    setActive: (p) => { active.value = p },
    setCursor: (p, key) => {
      cursor.value = { ...cursor.value, [p]: key }
      if (key) document.querySelector(`[data-wb-key="${CSS.escape(key)}"]`)?.scrollIntoView({ block: 'nearest' })
    },
    toggle, select: (key) => onSelect(key, true, false), linkToCursor: () => cursor.value.target && applyTo(cursor.value.target),
    clearSelection, ignoreSelection, locate: (p, key) => focus.locate(p, key), undo: wb.undo,
  })
  if (handled) ev.preventDefault()
}

const targetRowNames = computed(() => new Map((wb.data.value?.targets || []).flatMap((t) =>
  t.template_rows.map((r) => [targetRowId(t.consol_section_id, r.target_row_id), r.canonical_name] as const))))

/** 两栏节点上的状态标签：对到哪 / 忽略 / 未处理（左栏）；收了几家 / 几行（右栏）。 */
const sourceBadges = computed(() => {
  const out = new Map<string, NodeBadge>()
  const titles = new Map((wb.data.value?.targets || []).map((t) => [t.consol_section_id, t.consol_section_id]))
  for (const t of wb.state.value.tables) {
    if (t.match_type === 'unmatched') continue  // 未匹配不是对应关系，不进「→」标签
    const key = sourceTableId(t.entity_node_key, t.source_table_key, t.source_table_ordinal)
    const prev = out.get(key)
    out.set(key, { text: prev ? `${prev.text}、${titles.get(t.consol_section_id)}` : `→ ${titles.get(t.consol_section_id) || t.consol_section_id || '?'}`,
      tone: t.auto && (!prev || prev.tone === 'ok') ? 'ok' : 'review' })
  }
  const mappedTables = new Set(wb.state.value.tables.map((t) => sourceTableId(t.entity_node_key, t.source_table_key, t.source_table_ordinal)))
  for (const n of nodes.source.value) {
    if (n.kind === 'row' && mappedTables.has(sourceTableId(n.entity!, n.tableKey!, n.ordinal!))) {
      out.set(n.key, { text: '未处理', tone: 'pending' })
    }
  }
  for (const r of wb.state.value.rows) {
    if (!r.mapping_action) continue
    const key = sourceRowId(rowMappingRef(r))
    const text = r.mapping_action === 'ignore' ? '忽略'
      : `→ ${targetRowNames.value.get(targetRowId(r.consol_section_id, r.target_row_id || '')) || '?'}${r.mapping_action === 'map_merge' ? '（合并）' : ''}`
    out.set(key, { text, tone: r.mapping_action === 'ignore' ? 'ignored' : r.auto ? 'ok' : 'review' })
  }
  // 未匹配标签（逐表匹配不遗漏）：后端 table_presets 里 match_type=unmatched 的条目，
  // 若该表在前端草稿里没有对应，则标为「未匹配」提醒用户处理。
  // 表节点 key 可能是跨企业归并后的代表节点 ⇒ 用 sourceTableId 精确匹配，归并桶里的其他企业也一并标。
  const tableNodeKeys = new Map<string, string[]>()
  for (const n of nodes.source.value) {
    if (n.kind !== 'table' || !n.entity || n.tableKey == null) continue
    const list = tableNodeKeys.get(sourceTableId(n.entity, n.tableKey, n.ordinal!)) || []
    list.push(n.key)
    tableNodeKeys.set(sourceTableId(n.entity, n.tableKey, n.ordinal!), list)
  }
  const presetTables = new Map<string, boolean>()
  for (const m of wb.data.value?.table_mappings || []) {
    if (m.match_type !== 'unmatched') continue
    // data 里的旧预设条目若已被当前草稿的真实对应取代，不再标未匹配
    if (mappedTables.has(sourceTableId(m.entity_node_key, m.source_table_key, m.source_table_ordinal))) continue
    presetTables.set(sourceTableId(m.entity_node_key, m.source_table_key, m.source_table_ordinal), true)
  }
  for (const [key] of presetTables) {
    if (mappedTables.has(key)) continue  // 草稿里已对应，不标未匹配
    for (const nodeKey of tableNodeKeys.get(key) || []) {
      out.set(nodeKey, { text: '未匹配', tone: 'pending' })
    }
  }
  return out
})

const targetBadges = computed(() => {
  const out = new Map<string, NodeBadge>()
  const count = (key: string) => {
    const prev = out.get(key)
    const n = (prev ? Number(prev.text.replace(/\D/g, '')) : 0) + 1
    return n
  }
  for (const t of wb.state.value.tables) {
    const key = targetTableId(t.consol_section_id)
    out.set(key, { text: `${count(key)} 张来源表`, tone: 'ok' })
  }
  for (const r of wb.state.value.rows) {
    if ((r.mapping_action !== 'map' && r.mapping_action !== 'map_merge') || !r.target_row_id) continue
    const key = targetRowId(r.consol_section_id, r.target_row_id)
    out.set(key, { text: `${count(key)} 行`, tone: 'ok' })
  }
  // 档位徽标（固定/浮动/混合）+ 当前汇总范围摘要（spec consol-note-agg-rules-three-tiers R7.1）
  const KIND_LABEL: Record<string, string> = { fixed: '固定', floating: '浮动', mixed: '混合' }
  for (const t of wb.data.value?.targets || []) {
    if (!t.agg_kind) continue
    const key = targetTableId(t.consol_section_id)
    const parts = [KIND_LABEL[t.agg_kind] || t.agg_kind]
    const opt = wb.aggOptions.value[t.consol_section_id]
    if (opt?.scope?.kind === 'direct') parts.push('直接下属')
    else if (opt?.scope?.kind === 'picked') parts.push(`已选 ${opt.scope.node_keys?.length || 0} 家`)
    // 缺省 / all = 全级次：与后端缺省语义一致，仅在用户显式选过时才显示摘要（不刷屏）
    out.set(key, { text: parts.join(' · '), tone: 'pending' })
  }
  return out
})

async function onExport(kind: 'blank' | 'prefilled') {
  if (kind === 'prefilled' && wb.dirty.value) {
    ElMessage.info('半成品按已保存的对应导出；当前未保存的改动请先「保存草稿」或「确认映射」')
  }
  try {
    await exportWorkbench(props.projectId, wb.scope(), kind)
  } catch (err) {
    ElMessage.error(errorMessage(err, '导出失败'))
  }
}

async function onImportFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    importResult.value = await importWorkbench(props.projectId, wb.scope(), file)
  } catch (err) {
    ElMessage.error(errorMessage(err, '导入失败'))
  }
}

function onAdoptImport() {
  if (!importResult.value) return
  wb.adoptImport({ table_mappings: importResult.value.table_mappings, row_mappings: importResult.value.row_mappings })
  importResult.value = null
  ElMessage.success('导入的对应已放进草稿，确认无误后点「确认映射」生效')
}

async function onPickTemplate(id: string) {
  templateMode.value = null
  if (wb.dirty.value) {
    const ok = await ElMessageBox.confirm('引用模板会按模板重新生成预设，当前未保存的改动会丢失。继续吗？', '引用模板',
      { type: 'warning', confirmButtonText: '继续', cancelButtonText: '取消' }).then(() => true, () => false)
    if (!ok) return
  }
  await wb.load({ template: id, useDraft: false })
  ElMessage.success('已按模板生成预设，请核对后确认')
}

async function onConfirm(apply: boolean) {
  if (wb.pending.value > 0) {
    ElMessage.warning(`还有 ${wb.pending.value} 行未处理（映射或忽略），处理完再确认`)
    return
  }
  if (!wb.state.value.tables.length) { ElMessage.warning('还没有任何表对应'); return }
  const res = await wb.confirm(apply)
  if (!res) return
  const failed = (res.applied || []).filter((a) => Boolean(a.code))   // 汇总失败的表带错误码
  ElMessage[failed.length ? 'warning' : 'success'](
    `已确认 ${res.table_mapping_count} 条表对应、${res.bound_count} 家企业的行对应`
    + (apply ? `；汇总 ${(res.applied || []).length - failed.length} 张表成功${failed.length ? `，${failed.length} 张失败：${failed[0].message}` : ''}` : ''))
  emit('confirmed')
  await open()
}

async function requestClose() {
  if (wb.dirty.value) {
    const ok = await ElMessageBox.confirm('有未保存的改动，关闭后会丢失。确定关闭？', '关闭工作台',
      { type: 'warning', confirmButtonText: '关闭', cancelButtonText: '继续编辑' }).then(() => true, () => false)
    if (!ok) return
  }
  emit('update:visible', false)
}

/** 对话框关闭由 visible 受控：右上角关闭走同一确认，不直接 done() */
function beforeClose() {
  void requestClose()
}
</script>

<style scoped>
.gt-wb { display: flex; flex-direction: column; height: 100%; min-height: 0; outline: none; }
.gt-wb__toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 8px; flex-shrink: 0; }
.gt-wb__spacer { flex: 1; }
.gt-wb__file { display: none; }
.gt-wb__alert { margin-bottom: 8px; flex-shrink: 0; }
.gt-wb__alert-item { display: inline-block; margin-right: 12px; font-size: 12px; }
.gt-wb__panes { position: relative; flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) 96px minmax(0, 1fr); }
.gt-wb__gutter { min-width: 0; }
.gt-wb__footer { display: flex; align-items: center; gap: 8px; }
.gt-wb__keys { flex: 1; text-align: left; font-size: 12px; color: var(--gt-color-text-tertiary, #909399); }
</style>

<style>
/* 全屏弹窗主体撑满，两栏各自滚动（不是整页滚） */
.gt-wb-dialog.el-dialog.is-fullscreen { display: flex; flex-direction: column; }
.gt-wb-dialog .el-dialog__body { flex: 1; min-height: 0; overflow: hidden; display: flex; flex-direction: column; }
</style>
