<template>
  <div class="g3-dividend-receivable">
    <div v-if="isLoading" class="loading-container"><el-skeleton :rows="8" animated /></div>
    <template v-else>
      <div class="g3-dividend-receivable-toolbar">
        <!--
          🔴 原先绑 legacy `dualMode.currentMode` / `dualMode.onModeChange`（本地 ref）⇒ 桥的
          mode 永远不动、descriptor 恒 null，受管 sheet 切「在线编辑」后永远停在「正在打开…」。
          现在统一走 `switchRenderMode`：受管 sheet 经桥（四分支保存协议），非受管委派 legacy。
        -->
        <el-segmented
          v-if="isHtmlSheet && g3EntrySync.presentation.value.showModeSwitch"
          :model-value="renderMode"
          :options="syncModeOptions"
          size="small"
          @change="switchRenderMode"
        />
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-g3-dividend-receivable" />
        <el-button size="small" @click="openVersionHistory()">版本历史</el-button>
        <el-button size="small" type="primary" plain @click="openHandbook('preparation')">
          📖 编制手册
        </el-button>
        <el-tag v-if="isHtmlSheet && !dualMode.isOoAvailable.value && !isG3SyncManagedSheet" size="small" type="warning">OO不可用</el-tag>
        <el-tag v-if="isG3SyncManagedSheet && syncBusy" size="small" type="info">同步中…</el-tag>
        <el-tag v-if="syncSwitching" size="small" type="info">切换中…</el-tag>
      </div>

      <!--
        G3-2 明细表受管 sheet 走 WorkpaperSyncEditorHost 真双向。
        🔴 本宿主原先**建了桥却既不挂 `WorkpaperSyncEditorHost` 也不驱动它** ——
        `syncBridge` / `syncOoDescriptor` 全是死代码，OO 模式一律渲染 legacy
        `GtOnlyOfficeSheet`（假双向）。比「挂了却不驱动」更隐蔽：`bridgeMaterializeDriven`
        判据只扫「挂了 EditorHost 的宿主」，本文件因为没挂而根本没进扫描面。
      -->
      <div v-if="isOoMode && isG3SyncManagedSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          v-if="syncOoDescriptor"
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
        <div v-else class="oo-loading">正在打开 G3-2 同步编辑器…</div>
      </div>

      <!-- 非受管 sheet 保留 legacy GtOnlyOfficeSheet（假双向，如实登记） -->
      <GtOnlyOfficeSheet
        v-else-if="isOoMode && dualMode.isOoAvailable.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="businessReadonly"
        style="height: calc(100vh - 180px)"
        @fallback="dualMode.onOoFallback"
      />

      <CycleTabProcedure
        v-else-if="currentSheet === 'G3A'"
        sheet-code="G3A"
        :html-data="props.htmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      >
        <template #toolbar>
          <el-alert
            type="info"
            :closable="false"
            show-icon
            class="g3a-handbook-tip"
            title="本表为程序控制台：勾选拟执行程序并填索引。不熟悉编制逻辑？请打开手册。"
          />
          <el-button type="primary" size="small" @click="openHandbook('preparation')">
            📖 编制手册
          </el-button>
          <el-button size="small" @click="openHandbook('usage')">
            使用手册
          </el-button>
        </template>
      </CycleTabProcedure>

      <G3TabAdjudication
        :html-data="props.htmlData"
        v-else-if="currentSheet === 'G3-1'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="formData.allResponses.value"
        :is-readonly="isReadonly"
        :debounced-save="formData.debouncedSave"
        :audit-year="auditYear"
        @imported="onSheetImported"
      />

      <G3TabDetail
        v-else-if="currentSheet === 'G3-2'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="formData.allResponses.value"
        :is-readonly="isReadonly"
        :debounced-save="formData.debouncedSave"
        @imported="onSheetImported"
      />

      <G3TabAdjustment
        v-else-if="currentSheet === 'G3-3'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="formData.allResponses.value"
        :is-readonly="isReadonly"
        :debounced-save="formData.debouncedSave"
        :audit-year="auditYear"
        @imported="onSheetImported"
      />

      <G3TabCalcCheck
        v-else-if="currentSheet === 'G3-4'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="formData.allResponses.value"
        :is-readonly="isReadonly"
        :debounced-save="formData.debouncedSave"
        :audit-year="auditYear"
        :cutoff-date="cutoffDate"
        @imported="onSheetImported"
      />

      <G3TabOverdueCheck
        v-else-if="currentSheet === 'G3-5'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="formData.allResponses.value"
        :is-readonly="isReadonly"
        :debounced-save="formData.debouncedSave"
        @imported="onSheetImported"
      />

      <G3TabDisclosureListed
        v-else-if="currentSheet === '附注上市'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="formData.allResponses.value"
        :is-readonly="isReadonly"
        :debounced-save="formData.debouncedSave"
        :applicable-standards="applicableStandards"
      />

      <G3TabDisclosureSOE
        v-else-if="currentSheet === '附注国企'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="formData.allResponses.value"
        :is-readonly="isReadonly"
        :debounced-save="formData.debouncedSave"
        :applicable-standards="applicableStandards"
      />

      <!-- 底稿目录：对齐 G1 目录页，显示泳道卡片 -->
      <template v-else-if="currentSheet === '底稿目录'">
        <GCycleBIndexExtras
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :sheet-name="props.sheetName"
          :wp-code="props.wpCode"
          :html-data="directoryHtmlData"
          :available-sheets="availableSheets"
          :all-responses="formData.allResponses.value"
        />
      </template>

      <!-- 完整Excel：OO不可用时的友好提示 -->
      <div v-else-if="currentSheet === '完整Excel'" class="g3-excel-fallback">
        <el-empty description="完整Excel视图需要OnlyOffice服务可用">
          <template #image><span style="font-size:48px">📄</span></template>
          <el-button type="primary" size="small" @click="openHandbook('preparation')">查看编制手册</el-button>
        </el-empty>
      </div>

      <GtOnlyOfficeSheet
        v-else
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="businessReadonly"
        style="height: calc(100vh - 180px)"
      />

      <G3PreparationHandbookDialog
        v-model="handbookVisible"
        :initial-tab="handbookTab"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtG3DividendReceivable.vue — G3 应收股利底稿主入口
 *
 * Spec: .kiro/specs/g3-dividend-receivable/ Task 1.1, 9.1~9.3
 * sheetName 分发到 G3 专属子组件（G3A + G3-1~G3-5 + 附注），未迁移走 OnlyOffice
 */
import { ref, computed, toRef, onMounted, onBeforeUnmount, provide, inject, defineAsyncComponent } from 'vue'
import { useG3FormData } from './composables/useG3FormData'
import { useG3DualMode } from './composables/useG3DualMode'
import { buildDirectoryHtmlData } from './composables/gCycleIndexRouting'
import { eventBus } from '@/utils/eventBus'
import { G3SaveItemsKey, G3DetailRevisionKey } from './composables/g3InternalKeys'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import CycleTabProcedure from './shared/CycleTabProcedure.vue'
import type { ChecklistResponse } from './composables/useF1FormData'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
// ── G3 sync bridge（spec: g-cycle-single-region-detail-lanes · Task 15）──
import { isGSingleRegionManagedSheet, gSingleRegionSheetKeyOf } from './sync/gSingleRegionManagedSheets'
import { useGRenderModeSwitch } from './sync/useGRenderModeSwitch'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'

const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
const G3TabAdjudication = defineAsyncComponent(() => import('./g3-dividend-receivable/G3TabAdjudication.vue'))
const G3TabDetail = defineAsyncComponent(() => import('./g3-dividend-receivable/G3TabDetail.vue'))
const G3TabCalcCheck = defineAsyncComponent(() => import('./g3-dividend-receivable/G3TabCalcCheck.vue'))
const G3TabAdjustment = defineAsyncComponent(() => import('./g3-dividend-receivable/G3TabAdjustment.vue'))
const G3TabOverdueCheck = defineAsyncComponent(() => import('./g3-dividend-receivable/G3TabOverdueCheck.vue'))
const G3TabDisclosureListed = defineAsyncComponent(() => import('./g3-dividend-receivable/G3TabDisclosureListed.vue'))
const G3TabDisclosureSOE = defineAsyncComponent(() => import('./g3-dividend-receivable/G3TabDisclosureSOE.vue'))
const GCycleBIndexExtras = defineAsyncComponent(
  () => import('./shared/GCycleBIndexExtras.vue'),
)
const G3PreparationHandbookDialog = defineAsyncComponent(
  () => import('./g3-dividend-receivable/G3PreparationHandbookDialog.vue'),
)

const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  htmlData?: any
  readonly?: boolean
  /** 项目适用准则（上市/国企等），用于附注章节映射 */
  applicableStandards?: string[]
}>()

const isLoading = ref(true)
const wpIdRef = computed(() => props.wpId)
const projectIdRef = computed(() => props.projectId)

const emit = defineEmits<{
  (e: 'navigate-sheet', sheetName: string): void
}>()

const formData = useG3FormData({ wpId: wpIdRef, projectId: projectIdRef })
const businessReadonly = computed(() => !!props.readonly)
// 过渡期间（HTML→OnlyOffice 的 flush/projection/materialize 未结束）冻结结构化输入：
// 此刻的编辑既不会进入已读出的 projection，也会被随后的 OO 保存覆盖（spec R1.4）。
const isReadonly = computed(() => businessReadonly.value || pendingWriteBarrierActive.value)
// 适用准则：显式 prop > 本 sheet html_data > runtime context（scaffold 从 render-config
// 顶层注入）。收敛到共享 composable，兼容 v2 对象 / 逗号串 / JSON 串。
const applicableStandards = useHostApplicableStandards({
  explicit: () => props.applicableStandards,
  htmlData: () => props.htmlData,
})
const runtime = inject(WorkpaperRuntimeContextKey, null)
const openReviewDialog = inject<((sectionId: string) => void) | null>('openReviewDialog', null)
// 再提供一层：保证 G3 子树能拿到 Runtime Boundary 的复核入口（缺省 null，Tab 侧 v-if）
provide('openReviewDialog', openReviewDialog)

// ─── 科目映射码注入（凭证检查子组件通过 inject 取用）────────────────────────
import { pickGTbSourceCodes } from './composables/gCycleAccountScope'
import { pendingWriteBarrierActive } from './sync/pendingWrites'
const _g3TbSourceCodes = computed(() => pickGTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _g3TbSourceCodes)

const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(wpIdRef)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

const handbookVisible = ref(false)
const handbookTab = ref<'preparation' | 'usage'>('preparation')
function openHandbook(tab: 'preparation' | 'usage') {
  handbookTab.value = tab
  handbookVisible.value = true
}

const availableSheets = computed(() => {
  const fromHtml = props.htmlData?.sheets ?? props.htmlData?.render_config?.sheets
  if (Array.isArray(fromHtml) && fromHtml.length) return fromHtml
  // 对齐 G1：htmlData 无 sheets 时用自加载 render-config 的 sheetCache 兜底，
  // 保证底稿目录架构树非空
  return Object.keys(formData.sheetCache.value).map(sheet_name => ({ sheet_name }))
})

/** 目录页传给 GCycleBIndexExtras 的 htmlData：从 sheetCache 补全 cycle_workpapers（本循环底稿目录 grid） */
const directoryHtmlData = computed(() =>
  buildDirectoryHtmlData(props.htmlData, formData.sheetCache.value),
)

/** 与 G2 对齐：兼容 note-listed / 附注披露信息（上市公司）等模板名 */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  if (/底稿目录/.test(name)) return '底稿目录'
  if (/完整Excel|完整\s*Excel/i.test(name)) return '完整Excel'
  if (/G3-note-listed|附注披露.*上市|附注.*上市/.test(name)) return '附注上市'
  if (/G3-note-soe|附注披露.*国企|附注.*国企/.test(name)) return '附注国企'
  if (/附注/.test(name)) return name.includes('国企') ? '附注国企' : '附注上市'
  const m = name.match(/(G3A|G3-\d+)/)
  return m ? m[1] : ''
})

const isHtmlSheet = computed(() => {
  const s = currentSheet.value
  return s === 'G3A' || /^G3-[1-5]$/.test(s) || s.startsWith('附注') || s === '底稿目录' || s === '完整Excel'
})

const dualMode = useG3DualMode({
  wpId: wpIdRef,
  sheetName: computed(() => props.sheetName || ''),
  reloadAll: () => formData.loadAll(),
})

function onSheetImported(): void {
  void formData.loadAll()
}

/** 审计年度：供 G3-1 取试算 / G3-3 从调整分录模块取数；优先 htmlData，回退 Runtime */
const auditYear = computed(() =>
  props.htmlData?.project_context?.audit_year
  ?? props.htmlData?.projectContext?.audit_year
  ?? props.htmlData?.audit_year
  ?? runtime?.year?.value
  ?? null,
)

/** 资产负债表日：优先项目上下文 period_end，否则审计年度末 */
const cutoffDate = computed(() => {
  const fromCtx =
    props.htmlData?.project_context?.period_end
    ?? props.htmlData?.project_context?.audit_period_end
    ?? props.htmlData?.projectContext?.period_end
    ?? props.htmlData?.projectContext?.audit_period_end
  if (fromCtx) return String(fromCtx).slice(0, 10)
  const y = auditYear.value
  if (y != null && y !== '') {
    const n = Number(y)
    if (Number.isFinite(n) && n >= 1900) return `${Math.trunc(n)}-12-31`
  }
  return ''
})

provide('reloadWorkpaperData', () => formData.loadAll())
provide(G3DetailRevisionKey, formData.detailRevision)

provide(G3SaveItemsKey, async (items: ChecklistResponse[]) => {
  if (!Array.isArray(items) || !items.length) return
  for (const it of items) {
    if (it?.item_id) await formData.saveImmediate(it.item_id, it)
  }
  scheduleAutoSnapshot()
})

// spec: tb-writeback-explicit-publish-gate Task 12：移除 provide(G3WritebackTbKey)
// —— TB 回写改由 G3-1 审定表「发布到试算表」显式确认门（useG3Adjudication.publishToTb →
// POST publish-to-tb，科目1131余额口径）承载，不再经注入回调 → useG3FormData.writebackTrialBalance。

/** 经 eventBus 订阅（crossWpEventBridge 已桥接 window ↔ mitt） */
function handleAdjudicated(d: {
  accountCode?: string
  auditedAmount?: number
  adjudicatedAmount?: number
}): void {
  if (d?.accountCode !== '1131') return
  const amt = d.auditedAmount ?? (d as { adjudicatedAmount?: number }).adjudicatedAmount
  if (amt == null || !Number.isFinite(Number(amt))) return
  void formData.saveImmediate('G3-1-adjudicated-amount', {
    item_id: 'G3-1-adjudicated-amount',
    conclusion: String(amt),
    remark: null,
  })
}

// ── G3 sync bridge 接线（Task 15 · Requirements 4.7）───────────────────────
const G3_SYNC_ENTRY_ID = 'xlsx/gt-g3-dividend-receivable'
const isG3SyncManagedSheet = computed(() => isGSingleRegionManagedSheet(currentSheet.value))
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(G3_SYNC_ENTRY_ID)
const syncSheetKey = computed(() => gSingleRegionSheetKeyOf(currentSheet.value) ?? 'g302-managed')
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(G3_SYNC_ENTRY_ID),
  flushHtml: async () => {
    // 顺序刚性：先把 HTML debounce 真正落库，再 readStoreProjection——
    // 不 await 会读到未落库的旧投影（spec R1.4）。
    await formData.flushPending()
    return await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: G3_SYNC_ENTRY_ID,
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
  isManagedSheet: isG3SyncManagedSheet,
  editorHostRef: syncEditorHostRef,
})

/**
 * 同步能力单源（spec task 3.5 / AC 1.4）：开关可见性来自 entry 级三层事实
 * （静态裁决 + 运行时 readiness + 真实验收），不再由宿主的 `isHtmlSheet` 独自决定。
 * `isHtmlSheet` 保留为 sheet 级附加条件（这张 sheet 本身是不是 HTML 可渲染的）。
 */
const g3EntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => G3_SYNC_ENTRY_ID,
})

const isOoMode = computed(
  () => isHtmlSheet.value && currentSheet.value !== '底稿目录' && renderMode.value === 'onlyoffice',
)

onMounted(async () => {
  eventBus.on('substantive:adjudicated', handleAdjudicated)
  await formData.loadAll()
  isLoading.value = false
})

onBeforeUnmount(() => {
  eventBus.off('substantive:adjudicated', handleAdjudicated)
  void formData.flushPending().catch(() => undefined)
})
</script>

<style scoped>
.g3-dividend-receivable { padding: 12px; }
.loading-container { padding: 24px; }
.g3-dividend-receivable-toolbar { display: flex; gap: 12px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
.g3a-handbook-tip { flex: 1; min-width: 220px; margin-right: 4px; }

.g3-index-toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }

.g3-excel-fallback { padding: 48px 24px; text-align: center; }

/* ─── 同步编辑器容器 ─── */
/* 🔴 必须带**视口相关的确定高度**：`WorkpaperSyncEditorHost` 根元素是 height:100% + flex 列，
   父级 auto 高度会把编辑区（flex:1; min-height:0）压扁，OnlyOffice 在页面上只剩一条
   （2026-09-22 D4 真栈实证）。模板里用了 `.oo-container` 却不定义它就是这个后果。 */
.oo-container { min-height: 600px; height: calc(100vh - 280px); overflow: hidden; border-radius: 8px; }
.oo-loading { padding: 40px 20px; text-align: center; color: #909399; font-size: 14px; }
</style>
