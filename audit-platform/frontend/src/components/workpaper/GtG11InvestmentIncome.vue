<template>
  <div class="g11-investment-income">
    <div v-if="isLoading" class="loading-container"><el-skeleton :rows="8" animated /></div>
    <template v-else>
      <div v-if="currentSheet !== '底稿目录'" class="g11-investment-income-toolbar">
        <!--
          🔴 原先绑 legacy `dualMode.currentMode` / `dualMode.onModeChange`（本地 ref）⇒ 桥的
          mode 永远不动、descriptor 恒 null，受管 sheet 切「在线编辑」后永远停在「正在打开…」。
          现在统一走 `switchRenderMode`：受管 sheet 经桥（四分支保存协议），非受管委派 legacy。
        -->
        <el-segmented
          v-if="isHtmlSheet && g11EntrySync.presentation.value.showModeSwitch"
          :model-value="renderMode"
          :options="syncModeOptions"
          size="small"
          @change="switchRenderMode"
        />
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-g11-investment-income" />
        <el-button size="small" @click="openVersionHistory()">版本历史</el-button>
        <el-tag v-if="isHtmlSheet && !dualMode.isOoAvailable.value && !isG11SyncManagedSheet" size="small" type="warning">OO不可用</el-tag>
        <el-tag v-if="isG11SyncManagedSheet && syncBusy" size="small" type="info">同步中…</el-tag>
        <el-tag v-if="syncSwitching" size="small" type="info">切换中…</el-tag>
      </div>

      <el-alert
        v-if="showCrossAlert && crossValidation.detailCrossValidation.value"
        type="warning"
        :closable="false"
        class="g11-cross-alert"
        data-testid="g11-page-cross-alert"
      >
        {{ crossValidation.detailCrossValidation.value }}
        <span class="g11-cross-chips">
          <GtIndexChip
            label="G11-1"
            :prevent-navigate="true"
            :validate="false"
            @click="jumpToG11Sheet('G11-1')"
          />
          <GtIndexChip
            label="G11-2"
            :prevent-navigate="true"
            :validate="false"
            @click="jumpToG11Sheet('G11-2')"
          />
        </span>
      </el-alert>

      <!-- G11-2 明细表受管 sheet 走 WorkpaperSyncEditorHost 真双向 -->
      <div v-if="isOoMode && isG11SyncManagedSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          v-if="syncOoDescriptor"
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
        <div v-else class="oo-loading">正在打开 G11-2 同步编辑器…</div>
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

      <G11TabProcedure
        v-else-if="currentSheet === 'G11A'"
        :html-data="props.htmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />

      <G11TabAdjudication
        :html-data="props.htmlData"
        v-else-if="currentSheet === 'G11-1'"
        :all-responses="formData.allResponses.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :debounced-save="onDebouncedSave"
        @imported="onImported"
      />

      <G11TabDetailAnalysis
        v-else-if="currentSheet === 'G11-2'"
        :all-responses="formData.allResponses.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :html-data="props.htmlData"
        :is-readonly="isReadonly"
        :debounced-save="onDebouncedSave"
        @imported="onImported"
      />

      <G11TabAdjustment
        v-else-if="currentSheet === 'G11-3'"
        :all-responses="formData.allResponses.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :audit-year="auditYear"
        :is-readonly="isReadonly"
        :debounced-save="onDebouncedSave"
        @imported="onImported"
      />

      <G11TabReturnRateAnalysis
        v-else-if="currentSheet === 'G11-4'"
        :all-responses="formData.allResponses.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        :debounced-save="onDebouncedSave"
        @imported="onImported"
      />

      <G11TabVoucherCheck
        v-else-if="currentSheet === 'G11-5'"
        :all-responses="formData.allResponses.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :audit-year="auditYear"
        :is-readonly="isReadonly"
        :debounced-save="onDebouncedSave"
        @imported="onImported"
      />

      <G11TabDisclosureListed
        v-else-if="currentSheet === '附注上市'"
        :all-responses="formData.allResponses.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :applicable-standards="applicableStandards"
        :is-readonly="isReadonly"
        :debounced-save="onDebouncedSave"
        @imported="onImported"
      />

      <G11TabDisclosureSOE
        v-else-if="currentSheet === '附注国企'"
        :all-responses="formData.allResponses.value"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :applicable-standards="applicableStandards"
        :is-readonly="isReadonly"
        :debounced-save="onDebouncedSave"
        @imported="onImported"
      />

      <template v-else-if="currentSheet === '底稿目录'">
        <div class="g-cycle-tab-index-page">
          <G11TabDirectory
            :all-responses="formData.allResponses.value"
            :available-sheets="availableSheets"
          />
          <GCycleBIndexExtras
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :sheet-name="props.sheetName"
            :wp-code="props.wpCode"
            :html-data="props.htmlData"
            :available-sheets="availableSheets"
            :all-responses="formData.allResponses.value"
          />
        </div>
      </template>

      <GtGridSheet
        v-else-if="useGridFallback"
        :html-data="props.htmlData || formData.getSheet(currentSheet)"
        :readonly="isReadonly"
      />

      <GtOnlyOfficeSheet
        v-else
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="businessReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- 版本链/复核 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtG11InvestmentIncome — G11 投资收益底稿主入口
 * sheetName v-if 分发（参照 D4/G14 精细模式）
 */
import { ref, computed, toRef, watch, onMounted, onBeforeUnmount, defineAsyncComponent, provide, inject } from 'vue'
import { useAuditCheckReport, type AuditCheckItemInput } from '@/composables/useAuditCheckReport'
import { useG11FormData } from './composables/useG11FormData'
import { useG11DualMode } from './composables/useG11DualMode'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useWorkpaperEntryInjections } from './composables/useWorkpaperEntryInjections'
import { useG11CrossValidation } from './composables/useG11CrossValidation'
import { resolveG11SheetLabel } from './composables/g11SheetLabels'
import { offerG11DisclosurePull, G11_OFFER_DISCLOSURE_PULL_EVENT, promptForG11DisclosureSource } from './composables/g11DisclosureSync'
import GtIndexChip from './GtIndexChip.vue'
import type { ChecklistResponse } from './composables/useF1FormData'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
// ── G11 sync bridge（spec: g-cycle-single-region-detail-lanes · Task 15）──
import { isGSingleRegionManagedSheet, gSingleRegionSheetKeyOf } from './sync/gSingleRegionManagedSheets'
import { useGRenderModeSwitch } from './sync/useGRenderModeSwitch'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'

const G11TabProcedure = defineAsyncComponent(() => import('./g11-investment-income/core/G11TabProcedure.vue'))
const G11TabAdjudication = defineAsyncComponent(() => import('./g11-investment-income/core/G11TabAdjudication.vue'))
const G11TabDetailAnalysis = defineAsyncComponent(() => import('./g11-investment-income/core/G11TabDetailAnalysis.vue'))
const G11TabAdjustment = defineAsyncComponent(() => import('./g11-investment-income/core/G11TabAdjustment.vue'))
const G11TabReturnRateAnalysis = defineAsyncComponent(() => import('./g11-investment-income/analysis/G11TabReturnRateAnalysis.vue'))
const G11TabVoucherCheck = defineAsyncComponent(() => import('./g11-investment-income/voucher/G11TabVoucherCheck.vue'))
const G11TabDisclosureListed = defineAsyncComponent(() => import('./g11-investment-income/core/G11TabDisclosureListed.vue'))
const G11TabDisclosureSOE = defineAsyncComponent(() => import('./g11-investment-income/core/G11TabDisclosureSOE.vue'))
const G11TabDirectory = defineAsyncComponent(() => import('./g11-investment-income/core/G11TabDirectory.vue'))
const GCycleBIndexExtras = defineAsyncComponent(() => import('./shared/GCycleBIndexExtras.vue'))
const GtGridSheet = defineAsyncComponent(() => import('./GtGridSheet.vue'))
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))

const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  htmlData?: any
  readonly?: boolean
}>()

const emit = defineEmits<{
  (e: 'jump-to-section', sheetName: string): void
}>()

const isLoading = ref(true)
const wpIdRef = computed(() => props.wpId)
const projectIdRef = computed(() => props.projectId)
const formData = useG11FormData({ wpId: wpIdRef, projectId: projectIdRef })
const crossValidation = useG11CrossValidation(formData.allResponses)
const businessReadonly = computed(() => !!props.readonly)
// 过渡期间（HTML→OnlyOffice 的 flush/projection/materialize 未结束）冻结结构化输入：
// 此刻的编辑既不会进入已读出的 projection，也会被随后的 OO 保存覆盖（spec R1.4）。
const isReadonly = computed(() => businessReadonly.value || pendingWriteBarrierActive.value)

// ─── 运行时勾稽上报「审计检查」面板（Task 4.3，旁路增强，失败静默）──────────────
// items 来自已有 useG11CrossValidation.crossCheck（G11-1↔G11-2 勾稽），不新造判定；
// passed 三态：一致→true，不一致→false，无明细数据→null（不误判 true）。
const { reportAuditChecks } = useAuditCheckReport()

function buildG11CrossCheckItems(): AuditCheckItemInput[] {
  const c = crossValidation.crossCheck.value
  return [{
    code: 'G11-1-vs-G11-2-detail',
    severity: 'warning',
    check_type: 'reconciliation',
    description: 'G11-1 审定表与 G11-2 明细表勾稽',
    message: c.message ?? 'G11-1 审定合计与 G11-2 明细合计一致',
    passed: c.hasDetailData ? c.isBalanced : null,
    actual: c.adjTotal,
    expected: c.detailTotal,
    diff: c.diff,
    sheet_hint: 'G11-1',
  }]
}

let auditCheckReportTimer: ReturnType<typeof setTimeout> | null = null
/** 本底稿有过用户写入（保存 / 导入）才上报：打开、加载引起的勾稽变化不写服务端缓存（spec page-4xx-and-open-without-write R2） */
let userWrote = false
function scheduleAuditCheckReport(): void {
  if (isReadonly.value || !userWrote) return
  if (auditCheckReportTimer) clearTimeout(auditCheckReportTimer)
  auditCheckReportTimer = setTimeout(() => {
    void reportAuditChecks(props.projectId, props.wpId, 'report_cross_check', buildG11CrossCheckItems())
  }, 1500)
}
// 保存成功后（勾稽 computed 随 allResponses / 编辑变化）debounce 上报
watch(() => crossValidation.crossCheck.value, () => scheduleAuditCheckReport())
// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供，不再本地重复接线 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const auditYear = computed(() => {
  const y =
    props.htmlData?.project_context?.audit_year
    ?? props.htmlData?.projectContext?.audit_year
    ?? props.htmlData?.audit_year
    ?? runtime?.year?.value
  const n = Number(y)
  return Number.isFinite(n) && n > 0 ? n : null
})
// 适用准则：显式 prop > 本 sheet html_data > runtime context（scaffold 从 render-config
// 顶层注入）。收敛到共享 composable，兼容 v2 对象 / 逗号串 / JSON 串。
const applicableStandards = useHostApplicableStandards({
  htmlData: () => props.htmlData,
})
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)
// ─── 科目映射码注入（凭证检查子组件通过 inject 取用）────────────────────────
import { pickGTbSourceCodes } from './composables/gCycleAccountScope'
import { pendingWriteBarrierActive } from './sync/pendingWrites'
const _g11TbSourceCodes = computed(() => pickGTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _g11TbSourceCodes)

provide('g11VersionTrailRef', versionTrailRef)
provide('g11OpenVersionHistory', openVersionHistory)

const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  if (/底稿目录/.test(name)) return '底稿目录'
  if (/附注披露/.test(name)) return name.includes('国企') ? '附注国企' : '附注上市'
  const m = name.match(/(G11A|G11-\d+)/)
  return m ? m[1] : ''
})

const isHtmlSheet = computed(() => {
  const s = currentSheet.value
  return ['G11A', 'G11-1', 'G11-2', 'G11-3', 'G11-4', 'G11-5', '底稿目录'].includes(s) || s.startsWith('附注')
})

const dualMode = useG11DualMode({
  wpId: wpIdRef,
  sheetName: computed(() => props.sheetName || ''),
  reloadAll: () => formData.loadAll(),
})

const useGridFallback = computed(() => {
  const code = currentSheet.value
  return !!code && !isHtmlSheet.value
})

const showCrossAlert = computed(() =>
  ['G11-1', 'G11-2', 'G11-3', 'G11-4'].includes(currentSheet.value),
)

function jumpToG11Sheet(code: string): void {
  emit('jump-to-section', resolveG11SheetLabel(code, availableSheets.value))
}

function onDebouncedSave(itemId: string, data: Partial<ChecklistResponse>) {
  userWrote = true
  formData.debouncedSave(itemId, data)
  scheduleAutoSnapshot()
}

// spec: tb-writeback-explicit-publish-gate Task 12：移除 g11:writeback-trial-balance
// 监听器 handleG11Writeback —— TB 回写改由 G11-1 审定表「发布到试算表」显式确认门
// （useG11Adjudication.publishToTb → POST publish-to-tb，科目6111发生额口径）承载。

function handleG11OfferDisclosurePull(e: Event): void {
  const source = (e as CustomEvent<{ source?: string }>).detail?.source
  void offerG11DisclosurePull(
    formData.allResponses.value,
    formData.debouncedSave,
    promptForG11DisclosureSource(source),
  )
}

/** 子页导入（用户动作，已在服务端落库）后重载并允许上报勾稽 */
async function onImported() {
  userWrote = true
  await reloadAll()
}

async function reloadAll() {
  await formData.loadAll()
}

const availableSheets = computed(() => {
  const metaSheets = formData.renderMeta.value?.sheets
  if (Array.isArray(metaSheets) && metaSheets.length) return metaSheets
  const fromHtml = props.htmlData?.sheets ?? props.htmlData?.render_config?.sheets
  if (Array.isArray(fromHtml) && fromHtml.length) return fromHtml
  // 对齐 G1：无 sheets 元数据时用自加载 render-config 的 sheetCache 兜底，
  // 保证底稿目录架构树非空
  return Object.keys(formData.sheetCache.value).map(sheet_name => ({ sheet_name }))
})

// 复核对话 provider 由 Runtime Boundary(GtWpRenderer) 统一提供 openReviewDialog
const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(wpIdRef)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

useWorkpaperEntryInjections({
  onJumpToSection: (sheetLabel) => emit('jump-to-section', sheetLabel),
  reloadFn: reloadAll,
})

// ── G11 sync bridge 接线（Task 15 · Requirements 4.7）───────────────────────
const G11_SYNC_ENTRY_ID = 'xlsx/gt-g11-investment-income'
const isG11SyncManagedSheet = computed(() => isGSingleRegionManagedSheet(currentSheet.value))
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(G11_SYNC_ENTRY_ID)
const syncSheetKey = computed(() => gSingleRegionSheetKeyOf(currentSheet.value) ?? 'g1102-managed')
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(G11_SYNC_ENTRY_ID),
  flushHtml: async () => {
    // 顺序刚性：先把 HTML debounce 真正落库，再 readStoreProjection——
    // 不 await 会读到未落库的旧投影（spec R1.4）。
    await formData.flushPending()
    return await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: G11_SYNC_ENTRY_ID,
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
  isManagedSheet: isG11SyncManagedSheet,
  editorHostRef: syncEditorHostRef,
})

/**
 * 同步能力单源（spec task 3.5 / AC 1.4）：开关可见性来自 entry 级三层事实
 * （静态裁决 + 运行时 readiness + 真实验收），不再由宿主的 `isHtmlSheet` 独自决定。
 * `isHtmlSheet` 保留为 sheet 级附加条件（这张 sheet 本身是不是 HTML 可渲染的）。
 */
const g11EntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => G11_SYNC_ENTRY_ID,
})

const isOoMode = computed(
  () => isHtmlSheet.value && currentSheet.value !== '底稿目录' && renderMode.value === 'onlyoffice',
)

onMounted(async () => {
  window.addEventListener(G11_OFFER_DISCLOSURE_PULL_EVENT, handleG11OfferDisclosurePull)
  await formData.loadAll()
  isLoading.value = false
})

onBeforeUnmount(() => {
  window.removeEventListener(G11_OFFER_DISCLOSURE_PULL_EVENT, handleG11OfferDisclosurePull)
  void formData.flushPending().catch(() => undefined)
})
</script>

<style scoped>
.g11-investment-income { padding: 12px; }
.loading-container { padding: 24px; }
.g11-investment-income-toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
.g11-cross-alert { margin-bottom: 8px; }
.g11-cross-chips { margin-left: 8px; display: inline-flex; gap: 6px; }
.g-cycle-tab-index-page { display: flex; flex-direction: column; gap: 12px; }

/* ─── 同步编辑器容器 ─── */
/* 🔴 必须带**视口相关的确定高度**：`WorkpaperSyncEditorHost` 根元素是 height:100% + flex 列，
   父级 auto 高度会把编辑区（flex:1; min-height:0）压扁，OnlyOffice 在页面上只剩一条
   （2026-09-22 D4 真栈实证）。模板里用了 `.oo-container` 却不定义它就是这个后果。 */
.oo-container { min-height: 600px; height: calc(100vh - 280px); overflow: hidden; border-radius: 8px; }
.oo-loading { padding: 40px 20px; text-align: center; color: #909399; font-size: 14px; }
</style>
