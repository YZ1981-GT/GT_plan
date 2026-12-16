<template>
  <div class="d7-contract-liabilities">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <LinkagePushNoticeAlert :notice="pushNotice" test-id="d7-push-notice" />
      <div v-if="showModeToolbar" class="d7-mode-toolbar">
        <el-segmented v-if="d7CEntrySync.presentation.value.showModeSwitch" v-model="renderMode" :options="renderModeOptions" size="small" :disabled="isD7DetailSheet && syncBusy" />
        <el-tag v-if="!isD7DetailSheet && !dualMode.ooAvailable.value" size="small" type="warning">OO不可用</el-tag>
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-d7-contract-liabilities" />
      </div>

      <!-- G5-1 D7-2 canary：统一双向路径（descriptor → WorkpaperSyncEditorHost） -->
      <!-- 🔴 必须包在带确定高度的容器里，否则 host 的 height:100% 解析成 auto、
           编辑区被压扁（见 workpaperSyncEditorHostSizing 守卫）。 -->
      <div v-if="renderMode === 'onlyoffice' && isD7DetailSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
      </div>

      <!-- 其余 sheet 的在线编辑仍走 legacy GtOnlyOfficeSheet -->
      <GtOnlyOfficeSheet
        v-else-if="renderMode === 'onlyoffice'"
        :key="ooSheetName"
        :wp-id="props.wpId"
        :sheet-name="ooSheetName"
        :project-id="props.projectId"
        :readonly="isReadonly"
        @fallback="onOoFallback"
      />

      <!-- epoch：载入最新数据后各页重新从数据读一次（各页大多在挂载时把行解析成本地状态） -->
      <div v-else :key="pushNotice.epoch.value" class="d7-tab-body">
        <D7TabIndex
          v-if="currentSheet === 'D7' || currentSheet === 'skip'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :available-sheets="availableSheets"
        />

        <D7TabProcedure
          v-else-if="currentSheet === 'D7A'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :html-data="props.htmlData"
          :is-readonly="isReadonly"
        />

        <D7TabAdjudication
          v-else-if="currentSheet === 'D7-1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :html-data="props.htmlData"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
        />

        <D7TabDetail
          v-else-if="currentSheet === 'D7-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D7TabAdjustment
          v-else-if="currentSheet === 'D7-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D7TabAnalysis
          v-else-if="currentSheet === 'D7-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
        />

        <D7TabLongTerm
          v-else-if="currentSheet === 'D7-5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D7TabRelatedParty
          v-else-if="currentSheet === 'D7-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D7TabVoucherCheck
          v-else-if="currentSheet === 'D7-7'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :year="d7Year"
        />

        <D7TabDisclosure
          v-else-if="currentSheet === '附注上市'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          variant="listed"
          :applicable-standards="applicableStandards"
        />

        <D7TabDisclosure
          v-else-if="currentSheet === '附注国企'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          variant="soe"
          :applicable-standards="applicableStandards"
        />

        <D7TabIndex
          v-else
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :available-sheets="availableSheets"
        />
      </div>
    </template>

    <GtWpReviewRail
      v-if="!isLoading && renderMode !== 'onlyoffice'"
      :section-id="d7ReviewSection.id"
      :section-label="d7ReviewSection.label"
    />
    <!-- 复核对话与版本链 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
  </div>
</template>

<script setup lang="ts">
/**
 * GtD7ContractLiabilities.vue — D7 合同负债底稿主入口（比照 D5）
 */
import { ref, computed, onMounted, onBeforeUnmount, provide, toRef, inject, defineAsyncComponent, watch } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useD7FormData } from './composables/useD7FormData'
import { useLinkagePushNotice } from './composables/useLinkagePushNotice'
import LinkagePushNoticeAlert from './LinkagePushNoticeAlert.vue'
import { useD7CrossSheet } from './composables/useD7CrossSheet'
import { useD7EntryDualMode, type D7RenderMode } from './composables/useD7EntryDualMode'
import { resolveD7SheetCode } from './composables/useD7SheetRouting'
import { managedSheetsForEntry } from './sync/workpaperSyncManagedSheets.generated'
import { resolveCycleReviewSection } from './composables/cycleReviewSectionMap'
import { useAgingConfig } from '@/composables/useAgingConfig'
import GtWpReviewRail from './GtWpReviewRail.vue'
import { useWorkpaperEntryInjections } from './composables/useWorkpaperEntryInjections'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useD7ReviewThreads } from './composables/useD7ReviewThreads'
import D7TabIndex from './d7/D7TabIndex.vue'
import D7TabProcedure from './d7/D7TabProcedure.vue'
import GtOnlyOfficeSheet from './GtOnlyOfficeSheet.vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
// G5-1 Phase 5 D7 canary：D7-2 明细走统一双向路径（descriptor → WorkpaperSyncEditorHost），
// 与 GtD1NotesReceivable / GtD2AccountsReceivable 同构；其余 sheet 仍走 useD7EntryDualMode。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'

const D7TabAdjudication = defineAsyncComponent(() => import('./d7/D7TabAdjudication.vue'))
const D7TabDetail = defineAsyncComponent(() => import('./d7/D7TabDetail.vue'))
const D7TabAdjustment = defineAsyncComponent(() => import('./d7/D7TabAdjustment.vue'))
const D7TabAnalysis = defineAsyncComponent(() => import('./d7/D7TabAnalysis.vue'))
const D7TabLongTerm = defineAsyncComponent(() => import('./d7/D7TabLongTerm.vue'))
const D7TabRelatedParty = defineAsyncComponent(() => import('./d7/D7TabRelatedParty.vue'))
const D7TabVoucherCheck = defineAsyncComponent(() => import('./d7/D7TabVoucherCheck.vue'))
const D7TabDisclosure = defineAsyncComponent(() => import('./d7/D7TabDisclosure.vue'))

const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  year?: number
  htmlData?: any
  readonly?: boolean
}>()

const emit = defineEmits<{
  (e: 'save'): void
  (e: 'completed'): void
  (e: 'jump-to-section', sheetName: string): void
}>()

const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })

const formData = useD7FormData({
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  htmlData: toRef(props, 'htmlData'),
})
const {
  allResponses,
  isLoading,
  loadAll,
  saveImmediate,
  debouncedSave,
  saveBatch,
  flushPendingSave,
} = formData

// 后台更新本底稿（formula.pushed：公式中枢关联 / 已审批调整带入 / D7-2 跟随四表）与保存版本冲突：提示 + 只重载被改的条目
// （spec d5-d6-d7-formula-hub-linkage R5；与 D2 / D3 同一套 useLinkagePushNotice）
const pushNotice = useLinkagePushNotice({
  projectId: toRef(props, 'projectId'), wpId: toRef(props, 'wpId'), itemPrefix: 'D7-',
  reloadItems: (ids) => formData.reloadItems(ids), discard: (id) => formData.cancelPendingSave(id),
})
watch(formData.conflictItems, (ids) => {
  if (!ids.length) return
  pushNotice.markConflict(ids)
  formData.conflictItems.value = []
})
onBeforeUnmount(() => pushNotice.close())

// 项目账龄配置段（subject='D7', 2-period）供跨表账龄聚合按段进行
const { segments: d7AgingSegments } = useAgingConfig(toRef(props, 'projectId'), 'D7')
const crossSheet = useD7CrossSheet({ allResponses, segments: d7AgingSegments })

// ─── Project Context (from render-config) ────────────────────────────
const projectContext = computed(() => {
  const hd = props.htmlData
  return hd?.project_context || hd?.render_config?.project_context || {}
})

const relatedParties = computed<string[]>(() => projectContext.value.related_parties || [])
const d7BsDate = computed<string>(() => projectContext.value.bs_date || '')
const d7TbAmount = computed<number>(() => projectContext.value.tb_amount || 0)

provide('d7RelatedParties', relatedParties)
provide('d7BsDate', d7BsDate)
provide('d7TbAmount', d7TbAmount)

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

async function saveImmediateWithSnapshot(...args: Parameters<typeof saveImmediate>): Promise<void> {
  await saveImmediate(...args)
  scheduleAutoSnapshot()
}

const currentSheet = computed(() => resolveD7SheetCode(props.sheetName || 'D7'))
const d7ReviewSection = computed(() => resolveCycleReviewSection('D7', currentSheet.value))
const d7Year = computed<number | null>(() => props.year || parseInt(projectContext.value.audit_year || '0') || null)

const availableSheets = computed(() =>
  props.htmlData?.sheets ?? props.htmlData?.render_config?.sheets ?? [],
)

const wpIdRefForReview = toRef(props, 'wpId')

const { getThreadDot, getRowDot } = useD7ReviewThreads(wpIdRefForReview)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)
provide('d7VersionTrailRef', versionTrailRef)
provide('d7OpenVersionHistory', openVersionHistory)

// 科目映射码注入：凭证检查子组件通过 inject 取到后用于挂凭前缀匹配
import { pickDTbSourceCodes } from './composables/dCycleAccountScope'
import { D7_FORMULA_SHEET_MAP } from './composables/d7FormulaSheets'
const _d7TbSourceCodes = computed(() => pickDTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _d7TbSourceCodes)

useWorkpaperEntryInjections({
  onJumpToSection: (sheetLabel) => emit('jump-to-section', sheetLabel),
  reloadFn: () => loadAll(),
})

// 可挂公式页签由公式页签清单派生（spec formula-center-subject-rollout；表内不含 D7 主入口）
const KNOWN_HTML_SHEETS = new Set(['D7', ...Object.keys(D7_FORMULA_SHEET_MAP)])

const showModeToolbar = computed(() =>
  currentSheet.value !== 'skip' && currentSheet.value !== 'D7' && KNOWN_HTML_SHEETS.has(currentSheet.value),
)

const dualMode = useD7EntryDualMode({
  wpId: toRef(props, 'wpId'),
  currentSheet,
  availableSheets,
  reloadAllResponses: () => loadAll(),
})

const ooSheetName = computed(() =>
  dualMode.resolveOoSheetName() || props.sheetName || '底稿目录',
)

// ─── G5-1 D7-2 canary：useWorkpaperSyncBridge + store-projection flush ────────
//
// 🔴 只覆盖 D7-2「合同负债明细」（manifest entry 的 managed sheet = d72-managed）。
// flushHtml 先 flushPendingSave（flush 掉 2s debounce 未落库的行）再 readStoreProjection。
// 不在前端重造 27 列→stable-key 映射；账龄 nested（agingPrior/agingAudited）由服务端
// store-projection + phase5_d7 的 _resolve_json_path/_set_json_path 处理。
const D7_SYNC_ENTRY_ID = 'xlsx/gt-d7-contract-liabilities'

/**
 * 受管 sheet 集合 —— **从 provider 派生**（Property 15），不再写死单张。
 * D7 provider 侧受管区是 **6 张**（d71/d72/d74/d75/d76/d77），改造前前端只认 d72。
 * 🔴 键换算走后端权威 `excelName` + 前端 `resolveD7SheetCode`，不做字符串推演（裁决 G3）。
 */
const D7_MANAGED_SHEET_BY_CODE: ReadonlyMap<string, string> = new Map(
  managedSheetsForEntry(D7_SYNC_ENTRY_ID).map(
    (s) => [resolveD7SheetCode(s.excelName), s.sheetKey] as const,
  ),
)
const isD7DetailSheet = computed(() => D7_MANAGED_SHEET_BY_CODE.has(currentSheet.value))
const syncSwitching = ref(false)
/** 统一宿主实例 —— 切回结构化视图前用它 forceSave()（内部走 room forcesave）。 */
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(D7_SYNC_ENTRY_ID)
/** 🔴 computed 而非一次性 ref（Property 15）：否则切 sheet 后仍指向 d72-managed。 */
const syncSheetKey = computed(
  () => D7_MANAGED_SHEET_BY_CODE.get(currentSheet.value) ?? '',
)
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(D7_SYNC_ENTRY_ID),
  flushHtml: async () => {
    await flushPendingSave()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: D7_SYNC_ENTRY_ID,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      // 🔴 桥内 `flushed.sheetKey ?? sheetKey()` flushed 优先 ⇒ 必须回传当前 sheet 的键。
      sheetKey: syncSheetKey.value,
    }
  },
  reloadHtml: async (_minimumRevision: number) => {
    await loadAll()
  },
})
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
const syncBusy = computed(
  () =>
    syncSwitching.value
    || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(syncBridge.state.value)),
)

// renderMode / 切换：D7-2 走 syncBridge，其余 sheet 沿用 useD7EntryDualMode。
const renderMode = computed({
  get: (): D7RenderMode =>
    isD7DetailSheet.value
      ? (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html')
      : dualMode.mode.value,
  set: (v: D7RenderMode) => {
    if (isD7DetailSheet.value) void switchRenderMode(v)
    else void dualMode.switchMode(v)
  },
})

const renderModeOptions = computed(() => [
  { label: '结构化视图', value: 'html' as const },
  {
    label: '在线编辑',
    value: 'onlyoffice' as const,
    disabled: isD7DetailSheet.value ? isReadonly.value : !dualMode.ooAvailable.value,
  },
])

async function switchRenderMode(target: D7RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isD7DetailSheet.value) return
    syncSwitching.value = true
    try {
      await syncBridge.switchToOnlyOffice()
    } catch {
      // lastError / feedback 已由桥写入；保持 html
    } finally {
      syncSwitching.value = false
    }
    return
  }
  // → html
  if (syncBridge.mode.value !== 'oo') {
    syncBridge.persistMode('html')
    return
  }
  syncSwitching.value = true
  try {
    if (String(syncBridge.state.value) === 'applied') {
      await syncBridge.reloadAfterApplied()
    } else if (syncBridge.mode.value === 'oo' && !syncBridge.dirty.value) {
      // 🔴 一个字都没改就点「结构化视图」⇒ clean close 直接回表单，**不**发强制保存。
      // 改这一处之前，这条最常见的路径必然走到：冻结 forcesave → Command Service 返回
      // 码 4（无改动）→ `forcesave_frozen` → 界面一条红字「文档没有检测到改动…」，而人
      // 还留在 OO 里（真栈实测形态）。那不是错误，是「未改动直接返回」这条路以前不存在。
      // `dirty` 为真时**不走**这条（桥里也会 refuse），留给下面的 forceSave 真保存 ——
      // 绝不静默丢弃编辑。
      await syncBridge.leaveWithoutSaving()
    } else if (syncBridge.canForcesave.value && syncEditorHostRef.value) {
      await syncEditorHostRef.value.forceSave()
    } else {
      syncBridge.persistMode('html')
    }
  } catch {
    // 保持 OO；错误在桥上
  } finally {
    syncSwitching.value = false
  }
}

function onOoFallback(): void {
  void dualMode.switchMode('html')
}

async function saveImmediateBatch(
  items: Array<{ item_id: string; conclusion: string | null; remark: string | null }>,
): Promise<void> {
  await saveBatch(items.map(item => ({
    itemId: item.item_id,
    data: { conclusion: item.conclusion, remark: item.remark },
  })))
  scheduleAutoSnapshot()
}

onMounted(async () => {
  await loadAll()
})
/**
 * 同步能力单源（spec workpaper-html-onlyoffice-bidirectional-writeback-closure
 * · task 3.5 / AC 1.4）：模式开关的可见性来自 entry 级三层事实（静态裁决 + 运行时
 * readiness + 真实验收），不由本宿主的局部判断决定。
 *
 * 🔴 声明位置在 setup 末尾是**有意**的：`useEntrySyncReadiness` 内部
 * `watch(..., { immediate: true })` 会在 setup 期立即读下面三个 getter，放在
 * `props` 之前会让 `props` 落在 TDZ 里（运行时 ReferenceError，静态门看不出来）。
 */
const d7CEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D7_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.d7-contract-liabilities {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.d7-mode-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

/* 🔴 在线编辑区必须拿到**视口相关的确定高度**：`WorkpaperSyncEditorHost` 根元素是
   height:100% + flex 列，父级为 auto 高度时编辑区被压扁，OnlyOffice 在页面上只剩一条
   （2026-09-22 用户真栈实测，D4-2 同款缺陷；本文件由 workpaperSyncEditorHostSizing
   守卫一并抓出）。数值与 D4 全部子 tab 的 `.oo-container` 逐字同款。 */
.oo-container {
  min-height: 600px;
  height: calc(100vh - 280px);
  overflow: hidden;
  border-radius: 8px;
}
</style>
