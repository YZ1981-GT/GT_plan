<template>
  <div class="g6-other-bond-investment-main">
    <div v-if="isLoading" class="loading-container"><el-skeleton :rows="8" animated /></div>
    <div v-else-if="loadError" class="error-container">
      <el-card shadow="never">
        <el-result icon="error" title="数据加载失败" :sub-title="loadError">
          <template #extra>
            <el-button type="primary" @click="retrySelfLoad">重试</el-button>
          </template>
        </el-result>
      </el-card>
    </div>
    <template v-else>
      <div class="g6-other-bond-investment-main-toolbar">
        <!--
          🔴 原先绑 legacy `dualMode.currentMode` / `dualMode.onModeChange`（本地 ref）⇒ 桥的
          mode 永远不动、descriptor 恒 null，受管 sheet 切「在线编辑」后永远停在「正在打开…」。
          现在统一走 `switchRenderMode`：受管 sheet 经桥（四分支保存协议），非受管委派 legacy。
        -->
        <el-segmented
          v-if="isHtmlSheet && g6EntrySync.presentation.value.showModeSwitch"
          :model-value="renderMode"
          :options="syncModeOptions"
          size="small"
          @change="switchRenderMode"
        />
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-g6-other-bond-main" />
        <el-button size="small" @click="openVersionHistory()">版本历史</el-button>
        <el-tag v-if="isHtmlSheet && !dualMode.isOoAvailable.value && !isG6MainSyncManagedSheet" size="small" type="warning">OO不可用</el-tag>
        <el-tag v-if="isG6MainSyncManagedSheet && syncBusy" size="small" type="info">同步中…</el-tag>
        <el-tag v-if="syncSwitching" size="small" type="info">切换中…</el-tag>
      </div>

      <!-- 双模式：HTML sheet 切到 OnlyOffice -->
      <!-- G6-2 受管 sheet 走 WorkpaperSyncEditorHost 真双向 -->
      <div v-if="isOoMode && isG6MainSyncManagedSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          v-if="syncOoDescriptor"
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
        <div v-else class="oo-loading">正在打开 G6-2 同步编辑器…</div>
      </div>

      <!-- 非受管 sheet 保留 legacy GtOnlyOfficeSheet -->
      <GtOnlyOfficeSheet
        v-else-if="isOoMode"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="businessReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- G6A 实质性程序表 -->
      <G6TabProcedure
        v-else-if="currentSheet === 'procedure'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />

      <!-- G6-1 审定表 -->
      <G6TabAdjudication
        v-else-if="currentSheet === 'adjudication'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :all-responses="formData.allResponses.value"
      />

      <!-- G6-2 明细表 -->
      <G6TabDetail
        v-else-if="currentSheet === 'detail'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :all-responses="formData.allResponses.value"
        @imported="onSheetImported"
      />

      <!-- G6-3 坏账准备明细表 -->
      <G6TabBadDebtDetail
        v-else-if="currentSheet === 'badDebtDetail'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :all-responses="formData.allResponses.value"
        @imported="onSheetImported"
      />

      <!-- G6-4 调整分录汇总 -->
      <G6TabAdjustment
        v-else-if="currentSheet === 'adjustment'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :all-responses="formData.allResponses.value"
        @imported="onSheetImported"
      />

      <!-- 附注披露信息（上市公司） -->
      <G6TabDisclosureListed
        v-else-if="currentSheet === 'disclosureListed'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :all-responses="formData.allResponses.value"
        :applicable-standards="applicableStandards"
      />

      <!-- 附注披露信息（国企） -->
      <G6TabDisclosureSOE
        v-else-if="currentSheet === 'disclosureSOE'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :all-responses="formData.allResponses.value"
      />

      <!-- 底稿目录 -->
      <template v-else-if="currentSheet === 'directory'">
        <div class="g6-index-toolbar">
          <el-button size="small" @click="openVersionHistory()">版本历史</el-button>
        </div>
        <G6TabDirectory
          :all-responses="formData.allResponses.value"
          :available-sheets="availableSheets"
        />
        <GCycleBIndexExtras
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :sheet-name="props.sheetName"
          :wp-code="'G6'"
          :html-data="directoryHtmlData"
          :available-sheets="availableSheets"
          :all-responses="formData.allResponses.value"
        />
      </template>

      <!-- 兜底：未迁移/未匹配 sheet → OnlyOffice fallback -->
      <GtOnlyOfficeSheet
        v-else
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="businessReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- 复核对话与版本链 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtG6OtherBondMain.vue — G6 其他债权投资底稿(main组)主入口
 *
 * 对齐 G4/G5：formData + g6:save-items + 附注路由 + 双模式 reload
 */
import { ref, computed, toRef, onMounted, onBeforeUnmount, provide, inject, defineAsyncComponent } from 'vue'
import { useG6MainDualMode } from './composables/useG6MainDualMode'
import { useG6MainFormData } from './composables/useG6MainFormData'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import type { ChecklistResponse } from './composables/useF1FormData'
import { matchG6SaveItemsEvent } from './composables/g6CrossHelpers'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
// ── G6_MAIN sync bridge（spec: g4-g6-shared-workbook-three-entry-lanes）──
import { useGRenderModeSwitch } from './sync/useGRenderModeSwitch'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'

// ─── defineAsyncComponent 懒加载所有子组件 ───────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
const G6TabProcedure = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabProcedure.vue'),
)
const G6TabAdjudication = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabAdjudication.vue'),
)
const G6TabDetail = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabDetail.vue'),
)
const G6TabBadDebtDetail = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabBadDebtDetail.vue'),
)
const G6TabAdjustment = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabAdjustment.vue'),
)
const G6TabDisclosureListed = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabDisclosureListed.vue'),
)
const G6TabDisclosureSOE = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabDisclosureSOE.vue'),
)
const G6TabDirectory = defineAsyncComponent(
  () => import('./g6-other-bond-investment-main/core/G6TabDirectory.vue'),
)
const GCycleBIndexExtras = defineAsyncComponent(() => import('./shared/GCycleBIndexExtras.vue'))

// ─── Props ──────────────────────────────────────────────────────────────────
const props = defineProps<{
  htmlData: Record<string, any> | null
  sheetName: string
  wpId: string
  projectId: string
  readonly?: boolean
}>()

// ─── sheetName 正则 → 编码映射 ──────────────────────────────────────────────
const SHEET_CODE_MAP: Record<string, string> = {
  'G6A': 'procedure',
  'G6-1': 'adjudication',
  'G6-2': 'detail',
  'G6-3': 'badDebtDetail',
  'G6-4': 'adjustment',
  '附注披露信息（上市公司）': 'disclosureListed',
  '附注披露信息（国企）': 'disclosureSOE',
  '底稿目录': 'directory',
}

const isLoading = ref(true)
const loadError = ref<string | null>(null)
const selfLoadData = ref<Record<string, any> | null>(null)
const wpIdRef = computed(() => props.wpId)
const projectIdRef = computed(() => props.projectId)
const businessReadonly = computed(() => !!props.readonly)
// 过渡期间（HTML→OnlyOffice 的 flush/projection/materialize 未结束）冻结结构化输入：
// 此刻的编辑既不会进入已读出的 projection，也会被随后的 OO 保存覆盖（spec R1.4）。
const isReadonly = computed(() => businessReadonly.value || pendingWriteBarrierActive.value)

/** 提取当前sheetName对应的组件标识 */
const currentSheet = computed(() => {
  const name = props.sheetName || ''
  if (SHEET_CODE_MAP[name]) return SHEET_CODE_MAP[name]
  if (/G6-note-listed|附注披露.*上市|附注.*上市/.test(name)) return 'disclosureListed'
  // 🔴 「国企」「国有企业」两种写法都要认（源模板 24 份用的是「国有企业」），
  //    否则国企 TAB 会落到末尾 fallback 被误判成上市。
  if (/G6-note-soe|附注.*国(企|有)/.test(name)) return 'disclosureSOE'
  if (/G6-directory|底稿目录/.test(name)) return 'directory'
  if (/附注/.test(name)) return /国(企|有)/.test(name) ? 'disclosureSOE' : 'disclosureListed'
  const codeMatch = name.match(/(G6A|G6-[1-4])/i)
  if (codeMatch) {
    const code = codeMatch[1].toUpperCase().replace(/^G6A$/i, 'G6A')
    return SHEET_CODE_MAP[code] || ''
  }
  return ''
})

/** 已迁移为HTML专属组件的sheet列表（支持双模式切换） */
const HTML_SHEETS = new Set([
  'procedure',
  'adjudication',
  'detail',
  'badDebtDetail',
  'adjustment',
  'disclosureListed',
  'disclosureSOE',
  'directory',
])
const isHtmlSheet = computed(() => HTML_SHEETS.has(currentSheet.value))

/** 解析后的 htmlData（优先使用prop，fallback到selfLoad结果） */
const resolvedHtmlData = computed(() => props.htmlData ?? selfLoadData.value)

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

// 适用准则：显式 prop > 本 sheet html_data > runtime context（scaffold 从 render-config
// 顶层注入）。收敛到共享 composable，兼容 v2 对象 / 逗号串 / JSON 串。
const applicableStandards = useHostApplicableStandards({
  htmlData: () => resolvedHtmlData.value,
})

// ─── useG6MainFormData ──────────────────────────────────────────────────────
const formData = useG6MainFormData({
  wpId: wpIdRef,
  projectId: projectIdRef,
  onAfterSave: () => scheduleAutoSnapshot(),
})

// ─── 双模式切换 ─────────────────────────────────────────────────────────────
const dualMode = useG6MainDualMode({
  wpId: wpIdRef,
  sheetName: computed(() => props.sheetName || ''),
  reloadAll: () => formData.loadAll(),
})

const availableSheets = computed(() => {
  const hd = resolvedHtmlData.value
  const fromHtml = hd?.sheets ?? hd?.render_config?.sheets
  if (Array.isArray(fromHtml) && fromHtml.length) {
    // 统一为下划线格式（buildCycleArchitectureHtmlData 期望 sheet_name/component_type）
    return fromHtml.map((s: any) => ({
      sheet_name: s.sheet_name || s.sheetName || s.name || '',
      component_type: s.component_type || s.componentType || 'audit-sheet',
    }))
  }
  // 对齐 G1：htmlData 无 sheets 时用自加载 render-config 的 sheetCache 兜底
  return Object.keys(formData.sheetCache.value).map(sheet_name => ({ sheet_name }))
})

/** 目录页传给 GCycleBIndexExtras 的 htmlData：去除 navigation_rows 强制从 availableSheets 重建 */
const directoryHtmlData = computed(() => {
  const hd = resolvedHtmlData.value || props.htmlData
  if (!hd) return undefined
  const { navigation_rows: _, ...rest } = hd as any
  return rest as Record<string, unknown>
})

// ─── 科目映射码注入（凭证检查子组件通过 inject 取用）────────────────────────
import { pickGTbSourceCodes } from './composables/gCycleAccountScope'
import { pendingWriteBarrierActive } from './sync/pendingWrites'
const _g6TbSourceCodes = computed(() => pickGTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _g6TbSourceCodes)

provide('g6VersionTrailRef', versionTrailRef)
provide('g6OpenVersionHistory', openVersionHistory)
provide('reloadWorkpaperData', () => formData.loadAll())

const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(wpIdRef)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

/** 目录页跳转：G6TabDirectory inject('jumpToSection') → navigate-sheet → GtWpRenderer */
const emit = defineEmits<{ 'navigate-sheet': [sheetName: string] }>()
provide('jumpToSection', (sheetName: string) => emit('navigate-sheet', sheetName))

function onSheetImported(): void {
  void formData.loadAll()
}

async function handleG6SaveItems(e: Event): Promise<void> {
  const items = matchG6SaveItemsEvent(e, props.wpId)
  if (!items?.length) return
  // 失败已由写队列提示并保留草稿；监听器里不再抛（否则成了未处理的 rejection），也不建快照
  try {
    await formData.saveItemsFromEvent(items as ChecklistResponse[])
  } catch {
    return
  }
  scheduleAutoSnapshot()
}

function handleAdjudicated(e: Event): void {
  const d = (e as CustomEvent<{ accountCode: string; adjudicatedAmount: number }>).detail
  if (d?.accountCode === '1503') {
    void formData.saveImmediate('G6-1-adjudicated-amount', {
      item_id: 'G6-1-adjudicated-amount',
      conclusion: String(d.adjudicatedAmount),
      remark: null,
    })
  }
}

/** G6-3 → G6-1 减值准备单项/组合期末未审回写 */
function handleBadDebtWriteback(e: Event): void {
  const d = (e as CustomEvent<{
    individualClosing: number
    portfolioClosing: number
  }>).detail
  if (!d) return
  const map = formData.allResponses.value
  const prevRaw = map.get('G6-1-rows')?.conclusion || map.get('G6-1-rows')?.remark || '{}'
  let store: Record<string, any> = {}
  try {
    store = JSON.parse(String(prevRaw))
    if (!store || typeof store !== 'object' || Array.isArray(store)) store = {}
  } catch {
    store = {}
  }
  const note = '来自 G6-3 坏账准备明细回写'
  const patch = (key: string, amount: number) => {
    const prev = store[key] ?? {}
    const prevReason = String(prev.reasonAnalysis || '')
    store[key] = {
      ...prev,
      closingUnadjusted: amount,
      reasonAnalysis: prevReason.includes('G6-3')
        ? prevReason
        : [prevReason, note].filter(Boolean).join('；'),
    }
  }
  patch('impairment-individual', Number(d.individualClosing) || 0)
  patch('impairment-portfolio', Number(d.portfolioClosing) || 0)
  const json = JSON.stringify(store)
  void formData.saveImmediate('G6-1-rows', {
    item_id: 'G6-1-rows',
    conclusion: json,
    remark: json,
  })
}

// ─── selfLoad：始终 loadAll；htmlData 为空时再 hydrate selfLoadData ─────────
async function selfLoad(): Promise<void> {
  try {
    await formData.loadAll()
    if (props.htmlData != null) return
    const parsed = formData.parseContent()
    if (parsed && Object.keys(parsed).length > 0) {
      selfLoadData.value = parsed as Record<string, any>
    }
  } catch (err: any) {
    loadError.value = err?.message || '加载渲染配置失败'
  }
}

async function retrySelfLoad(): Promise<void> {
  loadError.value = null
  isLoading.value = true
  await selfLoad()
  isLoading.value = false
}

// ─── 生命周期 ───────────────────────────────────────────────────────────────
// ── G6_MAIN sync bridge 接线 ────────────────────────────────
const G6_MAIN_SYNC_ENTRY_ID = 'xlsx/gt-g6-other-bond-main'
/**
 * 🔴 本宿主当前**没有受管 sheet** —— 恒 `false` 是如实登记，不是遗漏。
 *
 * G6 一册多 entry 共用 `phase5_g6_other_bond`，受管行表只有 `SPEC_G605`
 * （`公允价值测试表G6-5`）且由 `GtG6OtherBondSppi` 渲染（正则 `G6-(5|…|10)`）。
 * 本宿主覆盖 G6A/G6-1..G6-4（程序表 / 审定表 / 明细表 / 坏账 / 调整表），不在受管面内。
 *
 * 原实现写 `isGSingleRegionManagedSheet(currentSheet.value)`：那清单按**短码**建 map，
 * 本宿主 `currentSheet` 返回**语义名**（`detail` / `badDebtDetail` …）⇒ 恒 `false`，
 * 但伪装成「清单里查不到」。原 fallback 键 `g602-managed` 在后端**不存在**
 * （G6 受管键只有 `g605-managed`）。
 */
const isG6MainSyncManagedSheet = computed(() => false)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(G6_MAIN_SYNC_ENTRY_ID)
/** 桥当前不挂载（受管面为空），此键仅保持类型非空 —— 用共享册真键而非不存在的 `g602-managed`。 */
const syncSheetKey = ref('g605-managed')
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(G6_MAIN_SYNC_ENTRY_ID),
  flushHtml: async () => {
    // 顺序刚性：先把 HTML debounce 真正落库，再 readStoreProjection——
    // 不 await 会读到未落库的旧投影（spec R1.4）。
    await formData.flushPending()
    return await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: G6_MAIN_SYNC_ENTRY_ID,
    })
  },
  reloadHtml: () => formData.loadAll(),
})
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
const syncBusy = computed(() => WP_BRIDGE_IN_FLIGHT_STATES.includes(syncBridge.state.value))

// 🔴 受管 sheet 必须经桥切换 —— 桥建好了但没人调 `switchToOnlyOffice()` 就是空壳：
//    `WorkpaperSyncEditorHost` 自己不 materialize，descriptor 只能由那个方法产出，
//    于是用户切「在线编辑」后永远停在「正在打开…」，而所有静态门都是绿的。
const {
  renderMode,
  modeOptions: syncModeOptions,
  switching: syncSwitching,
  switchRenderMode,
} = useGRenderModeSwitch({
  bridge: syncBridge,
  legacy: dualMode,
  isManagedSheet: isG6MainSyncManagedSheet,
  editorHostRef: syncEditorHostRef,
})

/**
 * 同步能力单源（spec task 3.5 / AC 1.4）：开关可见性来自 entry 级三层事实
 * （静态裁决 + 运行时 readiness + 真实验收），不再由宿主的 `isHtmlSheet` 独自决定。
 * `isHtmlSheet` 保留为 sheet 级附加条件（这张 sheet 本身是不是 HTML 可渲染的）。
 */
const g6EntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => G6_MAIN_SYNC_ENTRY_ID,
})

const isOoMode = computed(
  () => isHtmlSheet.value && currentSheet.value !== '底稿目录' && renderMode.value === 'onlyoffice',
)

onMounted(async () => {
  window.addEventListener('g6:save-items', handleG6SaveItems)
  window.addEventListener('substantive:adjudicated', handleAdjudicated)
  window.addEventListener('g6:bad-debt-writeback', handleBadDebtWriteback)
  await selfLoad()
  isLoading.value = false
})

onBeforeUnmount(() => {
  window.removeEventListener('g6:save-items', handleG6SaveItems)
  window.removeEventListener('substantive:adjudicated', handleAdjudicated)
  window.removeEventListener('g6:bad-debt-writeback', handleBadDebtWriteback)
})
</script>

<style scoped>
.g6-other-bond-investment-main { padding: 12px; }
.loading-container { padding: 24px; }
.error-container { padding: 24px; }
.g6-other-bond-investment-main-toolbar { margin-bottom: 8px; display: flex; gap: 8px; align-items: center; }
.g6-index-toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }

/* ─── 同步编辑器容器 ─── */
/* 🔴 必须带**视口相关的确定高度**：`WorkpaperSyncEditorHost` 根元素是 height:100% + flex 列，
   父级 auto 高度会把编辑区（flex:1; min-height:0）压扁，OnlyOffice 在页面上只剩一条
   （2026-09-22 D4 真栈实证）。模板里用了 `.oo-container` 却不定义它就是这个后果。 */
.oo-container { min-height: 600px; height: calc(100vh - 280px); overflow: hidden; border-radius: 8px; }
.oo-loading { padding: 40px 20px; text-align: center; color: #909399; font-size: 14px; }
</style>
