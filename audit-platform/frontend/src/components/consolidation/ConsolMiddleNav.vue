<template>
  <div class="cm-nav">
    <div class="cm-nav-header">
      <span class="cm-nav-title">企业树</span>
      <el-tooltip content="重新读取企业树（按各项目的企业代码、上级代码与与上级关系自动生成）" placement="bottom">
        <el-button size="small" :loading="loading" data-testid="cm-reload" @click="loadTree">↻ 重新读取</el-button>
      </el-tooltip>
      <el-tooltip content="查看企业树版本与差异（合并计算不需要确认；推送时自动记录版本）" placement="bottom">
        <el-button size="small" data-testid="cm-scope-confirm" @click="eventBus.emit('consol-open-scope-confirm')">📋 树版本</el-button>
      </el-tooltip>
    </div>
    <div v-if="modeText" class="cm-nav-mode" data-testid="cm-mode">合并方式：{{ modeText }}</div>
    <div v-if="versionLabel.text" class="cm-nav-mode">
      <el-tooltip :content="versionLabel.tip" placement="right">
        <span class="cm-nav-version" :class="{ 'cm-nav-version--changed': structuralChange }" data-testid="cm-version">{{ versionLabel.text }}</span>
      </el-tooltip>
    </div>
    <!-- 树结构变化只提示、不拦截（spec consol-autotree-linkage-closure R1.4）：读时计算已按当前树，推送后记录新版本 -->
    <div v-if="structuralChange" class="cm-nav-changed" data-testid="cm-tree-changed">
      <div class="cm-nav-changed-title">企业树结构已变化</div>
      <div>{{ diffText }}。页面已按当前树读时计算；重新推送后更新已生成的合并报表与附注，并记录新版本。</div>
      <el-button size="small" type="warning" data-testid="cm-repush" @click="eventBus.emit('consol-request-push')">重新推送</el-button>
    </div>
    <div class="cm-nav-search">
      <el-input v-model="search" size="small" placeholder="搜索企业名称或代码" clearable data-testid="cm-search" />
    </div>

    <!-- 企业树：只渲染后端按三码推导的结果，节点键为 node_key；当前节点由合并页广播同步高亮 -->
    <div class="cm-tree">
      <el-tree ref="treeRef" :data="treeData" :props="{ label: 'label', children: 'children' }"
        node-key="key" default-expand-all highlight-current :expand-on-click-node="false"
        :filter-node-method="filterNode"
        @node-click="onNodeClick" @node-contextmenu="onNodeContextMenu">
        <template #default="{ data }">
          <span class="cm-tree-node" :class="`cm-tree-node--${data.kind}`" :data-node-key="data.key">
            <span class="cm-tree-icon">{{ data.icon }}</span>
            <span class="cm-tree-label" :title="data.viaText || data.label">{{ data.label }}</span>
            <el-tag v-if="data.relationText" size="small" effect="plain" class="cm-tree-tag">{{ data.relationText }}</el-tag>
            <el-tooltip v-if="data.warnText" :content="data.warnText" placement="right">
              <span class="cm-tree-warn">⚠</span>
            </el-tooltip>
            <!-- 企业节点刷新按钮（hover 显示）；差额节点金额来自分录，不提供 -->
            <el-button v-if="!data.isElim" size="small" link class="cm-refresh-btn"
              title="重新读取该单位已生成的报表和附注" @click.stop="openRefreshDialog(data)">
              ↻
            </el-button>
          </span>
        </template>
      </el-tree>
      <el-empty v-if="!treeData.length && !loading" :description="emptyText" :image-size="40" />
    </div>

    <!-- 树形右键菜单 -->
    <Teleport to="body">
      <Transition name="cm-ctx-fade">
        <div v-if="treeContextMenu.visible" class="cm-context-menu"
          :style="{ left: treeContextMenu.x + 'px', top: treeContextMenu.y + 'px' }"
          @contextmenu.prevent>
          <div class="cm-ctx-header">{{ treeContextMenu.nodeName }}</div>
          <div class="cm-ctx-divider" />
          <!-- 差额户：金额来自归属它的分录（R7.2：点击不自动弹抽屉，这里打开差额分录） -->
          <template v-if="treeContextMenu.nodeData?.isElim">
            <div class="cm-ctx-item" data-testid="cm-ctx-elim-entries" @click="treeCtxOpenElim"><span class="cm-ctx-icon">📝</span> 差额分录</div>
            <div class="cm-ctx-item" @click="treeCtxViewReport"><span class="cm-ctx-icon">📋</span> 查看调整与抵销</div>
          </template>
          <template v-else>
            <div class="cm-ctx-item" @click="treeCtxAggregateDirect"><span class="cm-ctx-icon">Σ</span> 直接下级汇总</div>
            <div class="cm-ctx-item" @click="treeCtxAggregateCustom"><span class="cm-ctx-icon">📊</span> 自定义汇总</div>
            <div class="cm-ctx-divider" />
            <div class="cm-ctx-item" @click="treeCtxRefresh"><span class="cm-ctx-icon">↻</span> 重新读取</div>
            <div class="cm-ctx-item" @click="treeCtxViewReport"><span class="cm-ctx-icon">📋</span> 查看报表</div>
            <div class="cm-ctx-item" @click="treeCtxViewNote"><span class="cm-ctx-icon">📝</span> 查看附注</div>
          </template>
        </div>
      </Transition>
    </Teleport>

    <!-- 重新读取范围选择弹窗：只重读已生成内容，不声称执行后台计算。 -->
    <el-dialog v-model="showRefreshDialog" :title="`重新读取 — ${refreshTarget.name}`" width="420px" append-to-body>
      <p style="font-size: var(--gt-font-size-sm);color: var(--gt-color-text-secondary);margin-bottom:12px">
        选择要从服务端重新读取的已生成内容。需要重新计算时，请使用主工具栏“更新合并结果”。
      </p>
      <div class="cm-refresh-options">
        <el-checkbox v-model="refreshOptions.allReports" @change="onAllReportsChange">全部报表（6张）</el-checkbox>
        <div v-show="!refreshOptions.allReports" class="cm-refresh-sub">
          <el-checkbox v-model="refreshOptions.balance_sheet">资产负债表</el-checkbox>
          <el-checkbox v-model="refreshOptions.income_statement">利润表</el-checkbox>
          <el-checkbox v-model="refreshOptions.cash_flow_statement">现金流量表</el-checkbox>
          <el-checkbox v-model="refreshOptions.equity_statement">权益变动表</el-checkbox>
          <el-checkbox v-model="refreshOptions.cash_flow_supplement">现金流附表</el-checkbox>
          <el-checkbox v-model="refreshOptions.impairment_provision">资产减值准备表</el-checkbox>
        </div>
        <el-checkbox v-model="refreshOptions.notes">附注目录与当前章节</el-checkbox>
      </div>
      <template #footer>
        <el-button @click="showRefreshDialog = false">取消</el-button>
        <el-button type="primary" @click="doRefresh">重新读取</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, nextTick, onMounted, onUnmounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import type { TreeNodeData } from 'element-plus'
import { getWorksheetTree, type ConsolTreeNode, type ConsolTreeResponse } from '@/services/consolidationApi'
import { isAborted } from '@/components/consolidation/composables/consolRequestGuard'
import { eventBus, type ConsolCurrentNodePayload } from '@/utils/eventBus'
import { relationLabel } from '@/utils/groupRelation'
import {
  buildNameIndex,
  flagTags,
  modeLabel,
  nodeIcon,
  nodeLabel,
  scopeVersionLabel,
  treeDiffSummary,
  viaLabel,
} from '@/components/consolidation/composables/consolTreeView'

defineOptions({ name: 'ConsolMiddleNav' })

interface NavNode {
  key: string
  label: string
  icon: string
  kind: string
  role: string
  isElim: boolean
  companyCode: string
  relationText: string
  warnText: string
  viaText: string
  children?: NavNode[]
}

const route = useRoute()
const projectId = computed(() => route.params.projectId as string)
const loading = ref(false)
const loadError = ref('')
const response = ref<ConsolTreeResponse | null>(null)
let treeLoadSequence = 0
let treeLoadController: AbortController | null = null

const modeText = computed(() => modeLabel(response.value?.mode, response.value?.mode_label))
const emptyText = computed(() => loadError.value || response.value?.message || '暂无企业树')

// ─── 企业树版本（spec consol-autotree-linkage-closure R1.4~R1.6）──────────────────
const scopeVersion = computed(() => response.value?.scope_version ?? null)
const versionLabel = computed(() => scopeVersionLabel(scopeVersion.value))
/** 与已记录版本相比有结构变化（新增 / 移除 / 上级变化 / 类型或关系变化；改名不算） */
const structuralChange = computed(() => Boolean(scopeVersion.value?.revision && scopeVersion.value.structural_change))
const diffText = computed(() => treeDiffSummary(scopeVersion.value?.diff) || '节点有变化')

// ─── 搜索与当前节点高亮（R7.1：合并页只保留这一棵树）──────────────────────────────
const treeRef = ref<any>(null)
const search = ref('')
const currentKey = ref<string | null>(null)

function filterNode(value: string, raw: TreeNodeData): boolean {
  const data = raw as NavNode // el-tree 回传的就是 treeData 里的 NavNode
  const q = (value || '').trim().toLowerCase()
  if (!q) return true
  return data.label.toLowerCase().includes(q) || (data.companyCode || '').toLowerCase().includes(q)
}

watch(search, (q) => treeRef.value?.filter?.(q))

function applyTreeState() {
  if (search.value) treeRef.value?.filter?.(search.value)
  if (currentKey.value) treeRef.value?.setCurrentKey?.(currentKey.value)
}

/** 合并页广播的当前节点（组织图 / 试算页 / 差额表切换节点也会回写）⇒ 同步高亮 */
function onCurrentNode(payload: ConsolCurrentNodePayload) {
  if (!payload || payload.projectId !== projectId.value) return
  currentKey.value = payload.nodeKey
  nextTick(applyTreeState)
}

// 后端树 → 导航节点（键 = node_key；标签 = 带角色后缀的展示名）
const treeData = computed<NavNode[]>(() => {
  const root = response.value?.tree
  if (!root) return []
  const names = buildNameIndex(root)
  function build(node: ConsolTreeNode): NavNode {
    const flags = flagTags(node)
    return {
      key: node.node_key,
      label: nodeLabel(node),
      icon: nodeIcon(node),
      kind: node.kind,
      role: node.role,
      isElim: node.kind === 'elim',
      companyCode: node.company_code,
      relationText: relationLabel(node.relation),
      warnText: flags.map((f) => f.hint || f.label).join('；'),
      viaText: viaLabel(node, names),
      children: node.children?.length ? node.children.map(build) : undefined,
    }
  }
  return [build(root)]
})

async function loadTree() {
  const requestedProjectId = projectId.value
  if (!requestedProjectId) return
  const sequence = ++treeLoadSequence
  treeLoadController?.abort()
  const controller = new AbortController()
  treeLoadController = controller
  loading.value = true
  loadError.value = ''
  try {
    const result = await getWorksheetTree(requestedProjectId, controller.signal)
    if (sequence !== treeLoadSequence || requestedProjectId !== projectId.value) return
    response.value = result
  } catch (error) {
    if (sequence !== treeLoadSequence || controller.signal.aborted || isAborted(error)) return
    response.value = null
    loadError.value = '加载企业树失败，请稍后重试'
  } finally {
    if (sequence === treeLoadSequence) loading.value = false
  }
  if (sequence !== treeLoadSequence) return
  await nextTick()
  applyTreeState()
  if (!currentKey.value) eventBus.emit('consol-current-node-request')
}

function payloadOf(data: NavNode) {
  return { companyCode: data.companyCode, label: data.label, nodeKey: data.key, role: data.role, kind: data.kind }
}

function onNodeClick(data: NavNode) {
  // 通过事件总线通知合并页（差额节点由合并页打开差额分录面板）
  eventBus.emit('consol-tree-select', payloadOf(data))
}

// ─── 树形右键菜单（差额节点金额来自分录，不提供汇总/刷新菜单） ─────────────────
const treeContextMenu = reactive({ visible: false, x: 0, y: 0, nodeName: '', nodeData: null as NavNode | null })

function onNodeContextMenu(e: Event, data: NavNode) {
  const me = e as MouseEvent
  me.preventDefault()
  me.stopPropagation()
  treeContextMenu.nodeName = data.label || ''
  treeContextMenu.nodeData = data
  setTimeout(() => {
    treeContextMenu.x = me.clientX
    treeContextMenu.y = me.clientY
    treeContextMenu.visible = true
  }, 0)
}

function closeTreeCtxMenu() { treeContextMenu.visible = false }

function treeCtxAggregateDirect() {
  closeTreeCtxMenu()
  const data = treeContextMenu.nodeData
  if (!data) return
  eventBus.emit('consol-tree-aggregate', { mode: 'direct', companyCode: data.companyCode, companyName: data.label, nodeKey: data.key })
}

function treeCtxAggregateCustom() {
  closeTreeCtxMenu()
  const data = treeContextMenu.nodeData
  if (!data) return
  eventBus.emit('consol-tree-aggregate', { mode: 'custom', companyCode: data.companyCode, companyName: data.label, nodeKey: data.key })
}

function treeCtxRefresh() {
  closeTreeCtxMenu()
  if (treeContextMenu.nodeData) openRefreshDialog(treeContextMenu.nodeData)
}

/** 差额户右键「📝 差额分录」：由合并页打开分录面板 */
function treeCtxOpenElim() {
  closeTreeCtxMenu()
  const data = treeContextMenu.nodeData
  if (data?.isElim) eventBus.emit('consol-open-elim-panel', { nodeKey: data.key })
}

function treeCtxViewReport() {
  closeTreeCtxMenu()
  const data = treeContextMenu.nodeData
  if (!data) return
  eventBus.emit('consol-tree-select', { ...payloadOf(data), isReport: true, reportType: 'balance_sheet' })
}

function treeCtxViewNote() {
  closeTreeCtxMenu()
  const data = treeContextMenu.nodeData
  if (!data) return
  eventBus.emit('consol-tree-select', { ...payloadOf(data), switchTab: 'consol_note' })
}

function onDocClickTree(e: MouseEvent) {
  if (!(e.target as HTMLElement)?.closest('.cm-context-menu')) closeTreeCtxMenu()
}

// ─── 重新读取已生成内容 ──────────────────────────────────────────────────────
const showRefreshDialog = ref(false)
const refreshTarget = reactive({ code: '', name: '', nodeKey: '' })
const refreshOptions = reactive({
  allReports: true,
  balance_sheet: true, income_statement: true, cash_flow_statement: true,
  equity_statement: true, cash_flow_supplement: true, impairment_provision: true,
  notes: true,
})

function openRefreshDialog(data: NavNode) {
  refreshTarget.code = data.companyCode || ''
  refreshTarget.name = data.label || ''
  refreshTarget.nodeKey = data.key
  refreshOptions.allReports = true
  refreshOptions.balance_sheet = true; refreshOptions.income_statement = true
  refreshOptions.cash_flow_statement = true; refreshOptions.equity_statement = true
  refreshOptions.cash_flow_supplement = true; refreshOptions.impairment_provision = true
  refreshOptions.notes = true
  showRefreshDialog.value = true
}

function onAllReportsChange(val: string | number | boolean) {
  const v = !!val
  refreshOptions.balance_sheet = v; refreshOptions.income_statement = v
  refreshOptions.cash_flow_statement = v; refreshOptions.equity_statement = v
  refreshOptions.cash_flow_supplement = v; refreshOptions.impairment_provision = v
}

function doRefresh() {
  const types: string[] = []
  if (refreshOptions.allReports) {
    types.push('all_reports')
  } else {
    for (const k of ['balance_sheet', 'income_statement', 'cash_flow_statement', 'equity_statement', 'cash_flow_supplement', 'impairment_provision'] as const) {
      if (refreshOptions[k]) types.push(k)
    }
  }
  if (refreshOptions.notes) types.push('notes')
  if (!types.length) return

  // 这里只重新读取服务端已有结果；后台计算统一由主工具栏“更新合并结果”发起。
  eventBus.emit('consol-refresh-entity', {
    companyCode: refreshTarget.code,
    companyName: refreshTarget.name,
    nodeKey: refreshTarget.nodeKey,
    types,
  })
  showRefreshDialog.value = false
}

// 一键刷新 / 分录变更完成后重新读取企业树（诊断与合并方式可能变化）
function onRefreshDone() { loadTree() }

watch(projectId, (pid, old) => {
  if (!pid || pid === old) return
  currentKey.value = null
  response.value = null
  void loadTree()
})

onMounted(() => {
  eventBus.on('consol-current-node', onCurrentNode)
  loadTree()
  document.addEventListener('click', onDocClickTree)
  eventBus.on('consol-refresh-done', onRefreshDone)
})

onUnmounted(() => {
  treeLoadController?.abort()
  treeLoadController = null
  document.removeEventListener('click', onDocClickTree)
  eventBus.off('consol-refresh-done', onRefreshDone)
  eventBus.off('consol-current-node', onCurrentNode)
})

defineExpose({ loadTree })
</script>

<style scoped>
.cm-nav { display: flex; flex-direction: column; height: 100%; }
.cm-nav-header {
  padding: 10px 12px; border-bottom: 1px solid var(--gt-color-border-light, #e8e4f0);
  display: flex; justify-content: space-between; align-items: center; flex-shrink: 0;
}
.cm-nav-title { font-size: var(--gt-font-size-sm); font-weight: 700; color: var(--gt-color-primary); }
.cm-nav-mode {
  padding: 4px 12px; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary);
  border-bottom: 1px solid var(--gt-color-border-light, #e8e4f0);
}
.cm-nav-version { cursor: help; }
.cm-nav-version--changed { color: var(--gt-color-wheat); font-weight: 600; }
.cm-nav-changed {
  margin: 6px 8px 0; padding: 6px 8px; border-radius: var(--gt-radius-sm, 4px);
  background: var(--gt-color-wheat-light); font-size: var(--gt-font-size-xs); color: var(--gt-color-text-primary);
  display: flex; flex-direction: column; gap: 4px; align-items: flex-start;
}
.cm-nav-changed-title { font-weight: 600; }
.cm-nav-search { padding: 6px 8px 0; }
.cm-tree { flex: 1; overflow-y: auto; padding: 6px; }
.cm-tree-node { display: flex; align-items: center; font-size: var(--gt-font-size-xs); gap: 4px; min-width: 0; }
.cm-tree-icon { font-size: var(--gt-font-size-sm); }
.cm-tree-label { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cm-tree-tag { font-size: var(--gt-font-size-xs); }
.cm-tree-warn { color: var(--gt-color-wheat, #d9b56b); cursor: help; }
.cm-tree-node--elim .cm-tree-label { color: var(--gt-color-wheat, #b8923e); font-style: italic; }
.cm-tree-node--aggregate .cm-tree-label { font-weight: 600; }
.cm-refresh-btn { opacity: 0; transition: opacity 0.15s; margin-left: auto; font-size: var(--gt-font-size-xs); padding: 0 2px; }
.cm-tree-node:hover .cm-refresh-btn { opacity: 1; }
.cm-refresh-options { display: flex; flex-direction: column; gap: 8px; padding: 4px 0; }
.cm-refresh-sub { padding-left: 24px; display: flex; flex-direction: column; gap: 4px; }

/* 树形右键菜单 */
.cm-context-menu {
  position: fixed; z-index: 10001; background: var(--gt-color-bg-white);
  border-radius: 8px; box-shadow: 0 6px 24px rgba(0,0,0,0.15); padding: 6px 0; min-width: 180px;
  border: 1px solid var(--gt-color-border-purple);
}
.cm-ctx-header { padding: 6px 14px; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); }
.cm-ctx-divider { height: 1px; background: var(--gt-color-primary-bg); margin: 2px 0; }
.cm-ctx-item {
  padding: 8px 14px; font-size: var(--gt-font-size-sm); cursor: pointer; color: var(--gt-color-text-primary);
  display: flex; align-items: center; gap: 6px; transition: background 0.1s;
}
.cm-ctx-item:hover { background: var(--gt-color-primary-bg); color: var(--gt-color-primary); }
.cm-ctx-icon { width: 18px; text-align: center; }
.cm-ctx-fade-enter-active { transition: opacity 0.1s, transform 0.1s; }
.cm-ctx-fade-leave-active { transition: opacity 0.08s; }
.cm-ctx-fade-enter-from { opacity: 0; transform: scale(0.95); }
.cm-ctx-fade-leave-to { opacity: 0; }
</style>
