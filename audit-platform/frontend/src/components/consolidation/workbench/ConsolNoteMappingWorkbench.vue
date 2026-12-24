<template>
  <el-dialog :model-value="visible" fullscreen append-to-body destroy-on-close class="gt-wb-dialog"
    :title="`明细对应工作台 · ${wb.data.value?.consol_parent || '…'}`" :before-close="beforeClose">
    <div class="gt-wb" tabindex="0" @keydown="onKeydown" data-testid="consol-note-workbench">
      <div class="gt-wb__toolbar">
        <el-tag size="small" type="info">{{ stats.usable_entity_count }}/{{ stats.entity_count }} 家企业可用</el-tag>
        <el-tag size="small" :type="reviewCount ? 'warning' : 'success'">
          表对应 {{ stateTables.length }}（需复核 {{ reviewCount }}）</el-tag>
        <el-tag v-if="unmatchedCount" size="small" type="info">未匹配 {{ unmatchedCount }}</el-tag>
        <el-button v-if="focus.filter.value" size="small" @click="focus.clear()">显示全部表</el-button>
        <el-tag size="small" :type="wb.pending.value ? 'danger' : 'success'">未处理行 {{ wb.pending.value }}</el-tag>
        <el-tag v-if="wb.templateId.value" size="small" type="primary" closable @close="wb.load({ template: null })">
          已引用模板</el-tag>
        <span class="gt-wb__spacer" />
        <el-button size="small" :disabled="readonly" @click="floatSelection">浮动保留</el-button>
        <el-button size="small" :disabled="readonly" @click="ignoreSelection">忽略</el-button>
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
        title="部分单体附注不可用，缺失章节不参与对应">
        <span v-for="e in unusable.slice(0, 6)" :key="e.node_key" class="gt-wb__alert-item">
          {{ e.company_name || e.node_key }}：{{ e.reason || '读不到来源' }}</span>
      </el-alert>
      <div ref="panesEl" v-loading="wb.loading.value" class="gt-wb__panes">
        <WorkbenchPane ref="sourcePane" side="source" title="下属企业单体附注" :active="active === 'source'"
          hint="拖表到右侧表 = 表对应；拖行到右侧行 = 行对应（Ctrl / Shift 多选）" empty-text="没有可用的下属企业附注"
          :nodes="shown.source" :expanded="expanded.source" :selected="selected" :paired="focus.paired.value"
          :cursor="cursor.source" :decisions="sourceBadges"
          v-model:search="paneSearch.source" v-model:only-pending="paneOnlyPending.source"
          :pending-count="pendingKeys.source.size" @next-pending="nextPending('source')"
          @toggle="(k: string) => toggle('source', k)" @expand-mode="(m: ExpandMode) => setExpandMode('source', m)" @select="onSelect" @locate="(k: string) => focus.locate('source', k)"
          @dragstart="onDragStart" @scroll="redraw" @activate="active = 'source'" />
        <div class="gt-wb__gutter" />
        <WorkbenchPane ref="targetPane" side="target" title="合并附注目标结构" :active="active === 'target'"
          hint="点科目/标题筛选对应表；点表/行定位全部来源" empty-text="本科目没有可对应的合并表"
          :nodes="shown.target" :expanded="expanded.target" :selected="targetSelected" :paired="focus.paired.value"
          :cursor="cursor.target" :decisions="targetBadges" :readonly="readonly" @table-action="onTableAction"
          v-model:search="paneSearch.target" v-model:only-pending="paneOnlyPending.target"
          :pending-count="pendingKeys.target.size" @next-pending="nextPending('target')"
          @toggle="(k: string) => toggle('target', k)" @expand-mode="(m: ExpandMode) => setExpandMode('target', m)" @select="onTargetSelect"
          @locate="(k: string) => focus.locate('target', k)" @drop="onDrop" @scroll="redraw" @activate="active = 'target'" />
        <WorkbenchLinks ref="linksRef" :links="wb.links.value" :paired="focus.paired.value" :container="panesEl"
          :source-body="sourcePane?.bodyEl ?? null" :target-body="targetPane?.bodyEl ?? null" :match-label="matchLabel"
          :ancestors="ancestorsByKey" :filtered="focus.filter.value" />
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
    :blocked-reason="importBlockedReason" :busy="checkingImport"
    @close="importPreview = null" @adopt="onAdoptImport" />
  <WorkbenchGenerateDialog v-if="generateFor" :project-id="projectId" :year="year"
    :consol-section-id="generateFor.consol_section_id" :target-title="generateFor.title" :readonly="readonly"
    @close="generateFor = null" @generated="onGenerated" />
  <WorkbenchAggSettings v-if="aggSettingsFor" :consol-section-id="aggSettingsFor.consol_section_id"
    :title="aggSettingsFor.title" :headers="aggSettingsFor.headers" :agg-kind="aggSettingsFor.aggKind"
    :agg-kind-degraded="aggSettingsFor.aggKindDegraded"
    :suggested-columns="aggSettingsFor.suggestedColumns"
    :initial="wb.aggOptions.value[aggSettingsFor.consol_section_id]" :entities="entityTreeNodes"
    :tree-ready="consolTree !== null"
    @close="aggSettingsFor = null" @apply="onApplyAgg" />
</template>

<script setup lang="ts">
/**
 * 合并附注明细对应工作台（spec consol-note-mapping-workbench）：左 = 下属企业单体附注，右 = 合并目标结构。
 * 拖拽 / 键盘建立表对应与行对应，连线显示对应关系，点任一侧的表或行在对侧定位并专用高亮。
 */
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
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
import { filterNodes, nextKeyIn, sourceNodes, targetNodes, visibleNodes, type WbNode } from './workbenchTree'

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
const importPreview = shallowRef<{ result: WbImportResult; file: File; context: string; loaded: typeof wb.data.value } | null>(null)
const importResult = computed(() => importPreview.value?.result)
const checkingImport = ref(false)
const importFailure = ref('')
let importRequest = 0
/** 未绑定模板的合并表「按来源生成行」预览弹窗目标（任务 13 / R1.6） */
const generateFor = ref<{ consol_section_id: string; title: string } | null>(null)
/** 「汇总设置」弹层目标表（spec consol-note-agg-rules-three-tiers 任务 4 / R7.2） */
const aggSettingsFor = ref<{ consol_section_id: string; title: string; headers: string[];
  aggKind?: 'fixed' | 'floating' | 'mixed'
  aggKindDegraded?: boolean
  suggestedColumns?: { unit: { header: string; index: number } | null
    type: { header: string; index: number } | null } | null } | null>(null)
/** 企业树节点（汇总设置「选择节点」的勾选树数据；合并项目树接口，取数失败降级为空清单） */
const consolTree = ref<AggTreeNode[] | null>(null)
let treeRequest = 0
const entityTreeNodes = computed(() => consolTree.value || [])
const fileInput = ref<HTMLInputElement | null>(null)
const panesEl = ref<HTMLElement | null>(null)
const sourcePane = ref<InstanceType<typeof WorkbenchPane> | null>(null)
const targetPane = ref<InstanceType<typeof WorkbenchPane> | null>(null)
const linksRef = ref<InstanceType<typeof WorkbenchLinks> | null>(null)

const nodes = { source: computed(() => sourceNodes(wb.data.value)), target: computed(() => targetNodes(wb.data.value)) }
const nodeByKey = computed(() => new Map([...nodes.source.value, ...nodes.target.value].map((n) => [n.key, n])))
const ancestorsByKey = computed(() => new Map([...nodeByKey.value].map(([key, n]) => [key, n.ancestors])))
const unusable = computed(() => (wb.data.value?.entities || []).filter((e) => e.status !== 'found' || e.reason))
const stats = computed<WbStats>(() => wb.data.value?.stats || {
  entity_count: 0, usable_entity_count: 0, target_count: 0, table_pairs: 0, table_mapped: 0, table_confirmed: 0,
  table_needs_review: wb.state.value.tables.filter((t) => !t.auto).length, table_unmatched: 0, row_total: 0,
  row_done: 0, row_pending: 0, row_needs_review: 0,
})
/** 草稿里的真实表对应（unmatched 预设不是对应关系，不计入「表对应 N」与连线）。 */
const stateTables = computed(() => wb.state.value.tables.filter((t) => t.match_type !== 'unmatched'))
const matchLabel = (type: string) => MATCH_LABELS[type] || type

const draftKinds = computed(() => {
  const kinds = new Map<string, 'fixed' | 'floating' | 'mixed'>()
  if (!wb.dirty.value) return kinds
  const pairs = new Map(stateTables.value.map((m) => [JSON.stringify([m.entity_node_key, m.consol_section_id]), m]))
  const fixed = new Set<string>()
  const floating = new Set<string>()
  const decided = new Set<string>()
  for (const r of wb.state.value.rows) {
    const table = pairs.get(JSON.stringify([r.entity_node_key, r.consol_section_id]))
    if (!table || table.source_table_key !== r.source_table_key || table.source_table_ordinal !== r.source_table_ordinal
      || !r.mapping_action || ['header', 'total', 'subtotal'].includes(r.row_type)) continue
    const sid = r.consol_section_id
    decided.add(sid)
    if (r.mapping_action === 'float' && !r.target_row_id) floating.add(sid)
    if ((r.mapping_action === 'map' || r.mapping_action === 'map_merge') && r.target_row_id
      && targetRowNames.value.has(targetRowId(sid, r.target_row_id))) fixed.add(sid)
  }
  for (const sid of decided) {
    if (floating.has(sid)) kinds.set(sid, fixed.has(sid) ? 'mixed' : 'floating')
    else if (!wb.pending.value) kinds.set(sid, 'fixed')
  }
  return kinds
})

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

/** 每栏的搜索词与「只看未对应」；有筛选时按筛选结果整树展示（不受折叠影响，免得命中节点被收起看不见）。 */
const paneSearch = ref<Record<Pane, string>>({ source: '', target: '' })
const paneOnlyPending = ref<Record<Pane, boolean>>({ source: false, target: false })

function visibleSide(side: Pane) {
  const query = paneSearch.value[side].trim()
  if (query || paneOnlyPending.value[side]) {
    return filterNodes(nodes[side].value, query, paneOnlyPending.value[side] ? pendingKeys.value[side] : null)
  }
  const all = nodes[side].value
  const filter = focus.filter.value
  if (filter?.side !== side) return visibleNodes(all, expanded.value[side])
  const parents = new Set(all.filter((n) => filter.tables.has(n.key)).flatMap((n) => n.ancestors))
  return visibleNodes(all.filter((n) => parents.has(n.key) || filter.tables.has(n.key)
    || n.ancestors.some((a) => filter.tables.has(a))), expanded.value[side])
}
const shown = computed(() => ({ source: visibleSide('source'), target: visibleSide('target') }))

function redraw() {
  linksRef.value?.redraw()
}

async function open(resetTemplate = false) {
  void loadConsolTree()
  await wb.load(resetTemplate ? { template: null } : undefined)
  // 默认展开到表一级（科目、各级标题、合并表），行按需展开
  // 展开到科目、标题行与表三级，行 / 分组 / 表头行随表一起展开（用户拍板：标题行建树形 + 科目表格必须有表头行在）
  expanded.value = { source: expandedFor('source', 'all'), target: expandedFor('target', 'all') }
  selected.value = new Set()
  focus.clear()
  await nextTick()
  redraw()
}

watch(() => [props.visible, props.projectId, props.year, props.sectionId, props.consolParent, props.nodeKey] as const,
  (current, previous) => {
    if (!current[0]) {
      importRequest += 1
      importPreview.value = null
      return
    }
    void open(previous && current.slice(1).some((value, i) => value !== previous[i + 1]))
  }, { immediate: true })
watch([() => wb.links.value, expanded, shown], () => nextTick(redraw))

/**
 * 企业树（汇总设置「选择节点」的勾选数据）：非阻断加载，失败静默降级为空清单
 * （弹层内显示「暂无可勾选的企业节点」提示，不影响工作台其余功能）。
 */
async function loadConsolTree() {
  const request = ++treeRequest
  consolTree.value = null
  try {
    const { tree } = await getWorksheetTree(props.projectId)
    if (request === treeRequest) consolTree.value = tree ? [toAggTreeNode(tree)] : []
  } catch {
    if (request === treeRequest) consolTree.value = null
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
    aggKind: draftKinds.value.get(sid) || target.agg_kind,
    aggKindDegraded: !wb.dirty.value && target.agg_kind_degraded,
    // 归并列两档建议由后端载荷给出（复盘①单一来源）；缺失 = 无候选，弹层按「只能平汇」降级
    suggestedColumns: target.suggested_merge_columns || null,
  }
}

/** 汇总设置「应用」：写回草稿 agg_options（每表独立），后续「保存草稿 / 确认映射」原样带回。 */
function onApplyAgg(option: WbAggOption) {
  if (!aggSettingsFor.value) return
  wb.setAggOption(aggSettingsFor.value.consol_section_id, option)
  aggSettingsFor.value = null
}

/** 可折叠节点按档位展开：all = 科目 / 标题 / 表全展开（打开时的默认，表下显示表头与行）；
 *  tables = 只展开科目与标题，表列出但收起（看结构）；none = 全部折叠到科目。 */
type ExpandMode = 'all' | 'tables' | 'none'
function expandedFor(side: Pane, mode: ExpandMode): Set<string> {
  if (mode === 'none') return new Set()
  const kinds = mode === 'all' ? ['subject', 'heading', 'table'] : ['subject', 'heading']
  return new Set(nodes[side].value.filter((n) => kinds.includes(n.kind)).map((n) => n.key))
}
function setExpandMode(side: Pane, mode: ExpandMode) {
  expanded.value = { ...expanded.value, [side]: expandedFor(side, mode) }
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
}

function onTableAction(key: string) {
  const node = nodeByKey.value.get(key)
  if (node?.kind !== 'table' || !node.sid || props.readonly) return
  if (node.templateBound) openAggSettings(node.sid)
  else generateFor.value = { consol_section_id: node.sid, title: node.label }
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
    const counts = new Map<string, WbNode[]>()
    for (const t of tables) counts.set(t.entity!, [...(counts.get(t.entity!) || []), t])
    const conflicts = [...counts.values()].filter((group) => group.length > 1).flat()
    if (conflicts.length) {
      ElMessage.warning(`无法对应到「${target.label}」：同一企业只能对应一张单体表（${conflicts.map((t) => `${t.label}${t.sub ? ` · ${t.sub}` : ''}`).join('、')}）。原对应未变。`)
      return
    }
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

function floatSelection() {
  const rows = selectedSourceNodes().flatMap((n) => n.rowRef ? [n.rowRef] : [])
  if (!rows.length) { ElMessage.info('请先在左栏选中要浮动保留的明细行'); return }
  const candidates = rows.map(sidsOf)
  const focused = cursor.value.target ? nodeByKey.value.get(cursor.value.target)?.sid : undefined
  const shared = candidates[0].filter((sid) => candidates.every((list) => list.includes(sid)))
  const sid = focused && shared.includes(focused) ? focused : shared.length === 1 ? shared[0] : undefined
  if (!sid) { ElMessage.warning('请先建立表对应，并在右栏选择这些行对应的合并表'); return }
  if (!wb.data.value?.targets.find((t) => t.consol_section_id === sid)?.template_version_id) {
    ElMessage.warning('请先绑定这张合并表的明细模板'); return
  }
  wb.float(rows, sid)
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
    const text = r.mapping_action === 'ignore' ? '忽略' : r.mapping_action === 'float' ? '浮动保留'
      : `→ ${targetRowNames.value.get(targetRowId(r.consol_section_id, r.target_row_id || '')) || '目标行已失效'}${r.mapping_action === 'map_merge' ? '（合并）' : ''}`
    const prev = out.get(key)
    const split = sidsOf(rowMappingRef(r)).length > 1
    const label = split ? `${r.consol_section_id}：${text}` : text
    out.set(key, { text: split && prev && prev.text !== '未处理' ? `${prev.text} · ${label}` : label,
      tone: r.mapping_action === 'ignore' ? 'ignored' : r.auto ? 'ok' : 'review' })
  }
  const presets = new Map((wb.data.value?.table_mappings || []).filter((m) => m.match_type === 'unmatched').map((m) => [
    JSON.stringify([sourceTableId(m.entity_node_key, m.source_table_key, m.source_table_ordinal), m.source_note_section || '']), m,
  ]))
  for (const n of nodes.source.value) {
    if (n.kind !== 'table') continue
    const ref = sourceTableId(n.entity!, n.tableKey!, n.ordinal!)
    const preset = presets.get(JSON.stringify([ref, n.noteSection || ''])) || presets.get(JSON.stringify([ref, '']))
    const existing = out.get(n.key)
    const conflict = n.reason || (preset?.candidate_target_ids || []).some((sid) =>
      !stateTables.value.some((m) => m.entity_node_key === n.entity && m.consol_section_id === sid))
    if (conflict) {
      out.set(n.key, { text: `${existing ? `${existing.text} · ` : ''}待复核`, tone: 'review', reason: n.reason || preset?.reason })
    } else if (!existing) {
      out.set(n.key, { text: '未匹配', tone: 'pending' })
    }
  }
  return out
})

const unmatchedCount = computed(() => [...sourceBadges.value.values()].filter((b) => b.text === '未匹配').length)
const reviewCount = computed(() => stateTables.value.filter((t) => !t.auto).length
  + nodes.source.value.filter((n) => n.kind === 'table' && sourceBadges.value.get(n.key)?.text.endsWith('待复核')).length)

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
    const kind = draftKinds.value.get(t.consol_section_id) || t.agg_kind
    if (!kind) continue
    const key = targetTableId(t.consol_section_id)
    const degraded = t.agg_kind_degraded && !draftKinds.value.has(t.consol_section_id)
    const parts = [degraded ? `${KIND_LABEL[kind]}（来源未对上）` : KIND_LABEL[kind]]
    const opt = wb.aggOptions.value[t.consol_section_id]
    if (opt?.scope?.kind === 'direct') parts.push('直接下属')
    else if (opt?.scope?.kind === 'picked') parts.push(`已选 ${opt.scope.node_keys?.length || 0} 家`)
    // 缺省 / all = 全级次：与后端缺省语义一致，仅在用户显式选过时才显示摘要（不刷屏）
    out.set(key, { text: parts.join(' · '), tone: 'pending' })
  }
  return out
})

/** 「未对应」节点：左栏 = 未匹配的表 / 已对表但行未处理；右栏 = 没收到来源表的合并表 / 没收到来源行的模板行。 */
const pendingKeys = computed<Record<Pane, Set<string>>>(() => {
  const source = new Set([...sourceBadges.value].filter(([, b]) => b.tone === 'pending').map(([k]) => k))
  const mappedTables = new Set(wb.state.value.tables.map((t) => targetTableId(t.consol_section_id)))
  const mappedRows = new Set(wb.state.value.rows
    .filter((r) => (r.mapping_action === 'map' || r.mapping_action === 'map_merge') && r.target_row_id)
    .map((r) => targetRowId(r.consol_section_id, r.target_row_id!)))
  const target = new Set(nodes.target.value.filter((n) => (n.kind === 'table' && !mappedTables.has(n.key))
    || (n.kind === 'row' && !mappedRows.has(n.key))).map((n) => n.key))
  return { source, target }
})

function nextPending(side: Pane) {
  const pool = nodes[side].value
  const key = nextKeyIn(pool, pendingKeys.value[side], cursor.value[side])
  if (!key) return
  const node = pool.find((n) => n.key === key)!
  // 展开祖先，确保跳到的节点可见
  expanded.value = { ...expanded.value, [side]: new Set([...expanded.value[side], ...node.ancestors]) }
  active.value = side
  cursor.value = { ...cursor.value, [side]: key }
  void nextTick(() => document.querySelector(`[data-wb-key="${CSS.escape(key)}"]`)?.scrollIntoView({ block: 'center' }))
}

async function onExport(kind: 'blank' | 'prefilled') {
  if (!wb.data.value || wb.loading.value) return
  if (kind === 'prefilled' && wb.dirty.value) {
    ElMessage.info('请先保存草稿，再导出当前编制的半成品')
    return
  }
  try {
    await exportWorkbench(props.projectId, wb.scope(), kind, wb.templateId.value)
  } catch (err) {
    ElMessage.error(errorMessage(err, '导出失败'))
  }
}

const importContext = () => JSON.stringify([
  props.projectId, props.year, props.sectionId, props.consolParent, props.nodeKey, wb.templateId.value,
])
const importBlockedReason = computed(() => {
  const preview = importPreview.value
  if (!preview) return ''
  if (props.readonly) return '当前没有编辑权限'
  if (!props.visible || preview.context !== importContext() || preview.loaded !== wb.data.value) {
    return '工作台范围或模板已变化，请重新导入预览'
  }
  if (preview.result.draft_version !== wb.draftVersion.value) return '已保存草稿发生变化，请刷新工作台后重新导入'
  if (wb.loading.value || wb.saving.value) return '请等待工作台操作完成'
  return importFailure.value
})

async function onImportFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || props.readonly || !wb.data.value || wb.loading.value || !props.visible) return
  const request = ++importRequest
  const context = importContext()
  const loaded = wb.data.value
  importPreview.value = null
  importFailure.value = ''
  try {
    const result = await importWorkbench(props.projectId, wb.scope(), file, wb.templateId.value)
    if (request === importRequest && props.visible && context === importContext() && loaded === wb.data.value) {
      importPreview.value = { result, file, context, loaded }
    }
  } catch (err) {
    if (request === importRequest && props.visible && context === importContext()) {
      ElMessage.error(errorMessage(err, '导入失败'))
    }
  }
}

async function onAdoptImport() {
  const preview = importPreview.value
  if (!preview || preview.result.invalid.length || importBlockedReason.value || checkingImport.value) return
  checkingImport.value = true
  try {
    const empty = !preview.result.table_mappings.length
    if (empty || wb.dirty.value) {
      const text = empty ? '文件没有表对应，采用后会清空工作台草稿。' : '采用文件会替换当前未保存的对应。'
      const ok = await ElMessageBox.confirm(text, '采用导入结果',
        { type: 'warning', confirmButtonText: '采用', cancelButtonText: '取消' }).then(() => true, () => false)
      if (!ok || importPreview.value !== preview || importBlockedReason.value) return
    }
    const current = await importWorkbench(props.projectId, wb.scope(), preview.file, wb.templateId.value)
    if (importPreview.value !== preview || importBlockedReason.value) return
    if (current.draft_version !== preview.result.draft_version) {
      importFailure.value = '已保存草稿发生变化，请刷新工作台后重新导入'
      return
    }
    if (current.invalid.length || current.preview_revision !== preview.result.preview_revision) {
      importFailure.value = '来源、目标模板或已有对应已变化，请重新导入预览'
      return
    }
    wb.adoptImport({ table_mappings: current.table_mappings, row_mappings: current.row_mappings })
    importPreview.value = null
    ElMessage.success('导入的对应已放进草稿，可保存草稿后继续编制')
  } catch (err) {
    if (importPreview.value === preview) importFailure.value = errorMessage(err, '复核失败，请重新导入预览')
  } finally {
    checkingImport.value = false
  }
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

function checkAggOptions(): string | undefined {
  const data = wb.data.value
  if (!data) return '工作台尚未加载'
  if (data.scope_valid === false) return '当前节点已不在企业树中，请重新选择'
  const sections = new Set(wb.state.value.tables.map((t) => t.consol_section_id))
  const treeKeys = new Map<string, string[]>()
  function index(node: AggTreeNode): string[] {
    const leaves = node.children?.length ? node.children.flatMap(index) : [node.node_key]
    treeKeys.set(node.node_key, leaves)
    return leaves
  }
  entityTreeNodes.value.forEach(index)
  for (const sid of sections) {
    const title = data.targets.find((t) => t.consol_section_id === sid)?.title || sid
    const option = wb.aggOptions.value[sid]
    const conflicts = data.agg_option_conflicts?.[sid]
    if (!option && conflicts?.length) return `表「${title}」的已确认汇总设置不一致：${conflicts.join('、')}，请重新设置`
    if (option?.scope?.kind === 'picked') {
      const keys = option.scope.node_keys || []
      if (!keys.length) return `表「${title}」请至少勾选一个企业节点`
      if (consolTree.value === null) return `表「${title}」暂无法核对企业树，请重新打开工作台`
      const unknown = keys.filter((key) => !treeKeys.has(key))
      if (unknown.length) return `表「${title}」勾选的企业节点已失效：${unknown.join('、')}`
      const picked = new Set(keys.flatMap((key) => treeKeys.get(key) || []))
      if (!data.entities.some((e) => picked.has(e.node_key))) return `表「${title}」的汇总范围与当前节点没有交集`
    }
  }
}

async function onConfirm(apply: boolean) {
  if (wb.pending.value > 0) {
    ElMessage.warning(`还有 ${wb.pending.value} 行未处理，请选择固定映射、浮动保留或忽略`)
    return
  }
  if (!wb.state.value.tables.length) { ElMessage.warning('还没有任何表对应'); return }
  const rangeError = checkAggOptions()
  if (rangeError) { ElMessage.warning(rangeError); return }
  const res = await wb.confirm(apply)
  if (!res) return
  const entries = res.applied || []
  const failed = entries.filter((a) => Boolean(a.code))   // 汇总失败的表带错误码
  const skipped = res.skipped || []   // 未绑定明细模板且没有行处理的表：只保存了表对应
  ElMessage[failed.length || skipped.length ? 'warning' : 'success'](
    `已确认 ${res.table_mapping_count} 条表对应、${res.bound_count} 家企业的行对应`
    + (apply ? `；汇总 ${entries.length - failed.length} 张表成功${failed.length ? `，${failed.length} 张失败：${failed[0].message}` : ''}` : '')
    + (skipped.length ? `；${skipped.length} 张表未绑定明细模板已跳过` : ''))
  // 三档汇总回报（R7.3）：逐表中文口径摘要（范围 N 家 / 平汇 X 行 / 归并 Y 组），多行通知展示；跳过的表逐张列在后面
  const lines = [...entries.map((a) => a.agg_report || a.message), ...skipped.map((s) => `${s.title}：${s.reason}`)]
    .filter(Boolean)
  if (lines.length) {
    ElNotification({
      title: failed.length ? '汇总结果（部分失败）' : skipped.length ? '确认结果（部分表已跳过）' : '汇总结果',
      message: lines.map((t) => `<div>${t}</div>`).join(''),
      type: failed.length || skipped.length ? 'warning' : 'success',
      duration: 0,
    })
  }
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
