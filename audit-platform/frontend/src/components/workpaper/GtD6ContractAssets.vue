<template>
  <div class="d6-contract-assets">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <LinkagePushNoticeAlert :notice="pushNotice" test-id="d6-push-notice" />

      <div v-if="showModeToolbar" class="d6-mode-toolbar">
        <el-segmented v-if="d6CEntrySync.presentation.value.showModeSwitch" v-model="renderMode" :options="renderModeOptions" size="small" :disabled="isD6DetailSheet && syncBusy" />
        <el-tag v-if="!isD6DetailSheet && !dualMode.ooAvailable.value" size="small" type="warning">OO不可用</el-tag>
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-d6-contract-assets" />
      </div>

      <!-- G5-1 D6-2 canary：统一双向路径（descriptor → WorkpaperSyncEditorHost） -->
      <!-- 🔴 必须包在带确定高度的容器里，否则 host 的 height:100% 解析成 auto、
           编辑区被压扁（见 workpaperSyncEditorHostSizing 守卫）。 -->
      <div v-if="renderMode === 'onlyoffice' && isD6DetailSheet" class="oo-container">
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
      <div v-else :key="pushNotice.epoch.value" class="d6-tab-body">
        <!-- 全局勾稽告警 -->
        <el-alert
          v-for="(alert, idx) in filteredGlobalAlerts"
          :key="idx"
          :type="alert.type"
          :title="alert.message"
          :closable="false"
          show-icon
          style="margin-bottom: 8px"
        />

        <D6TabIndex
          v-if="currentSheet === 'D6' || currentSheet === 'skip'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :available-sheets="availableSheets"
        />

        <D6TabProcedure
          v-else-if="currentSheet === 'D6A'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :html-data="props.htmlData"
          :is-readonly="isReadonly"
        />

        <D6TabAdjudication
          v-else-if="currentSheet === 'D6-1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :html-data="props.htmlData"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
        />

        <D6TabDetail
          v-else-if="currentSheet === 'D6-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D6TabImpairmentDetail
          v-else-if="currentSheet === 'D6-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
        />

        <D6TabAdjustment
          v-else-if="currentSheet === 'D6-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D6TabRelatedParty
          v-else-if="currentSheet === 'D6-5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D6TabVoucherCheck
          v-else-if="currentSheet === 'D6-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
          :year="props.year"
        />

        <D6TabPolicyCheck
          v-else-if="currentSheet === 'D6-7'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D6TabEclCalculation
          v-else-if="currentSheet === 'D6-8'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
        />

        <D6TabWriteoffCheck
          v-else-if="currentSheet === 'D6-9'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediateWithSnapshot"
          :debounced-save="debouncedSave"
        />

        <D6TabDisclosure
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

        <D6TabDisclosure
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

        <D6TabIndex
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
      :section-id="d6ReviewSection.id"
      :section-label="d6ReviewSection.label"
    />
    <!-- 复核对话与版本链 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
  </div>
</template>

<script setup lang="ts">
/**
 * GtD6ContractAssets.vue — D6 合同资产底稿主入口（比照 D5）
 */
import { ref, computed, onMounted, onBeforeUnmount, provide, toRef, inject, defineAsyncComponent, watch } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useD6FormData } from './composables/useD6FormData'
import { useLinkagePushNotice } from './composables/useLinkagePushNotice'
import LinkagePushNoticeAlert from './LinkagePushNoticeAlert.vue'
import { useD6CrossSheet } from './composables/useD6CrossSheet'
import { useD6EntryDualMode, type D6RenderMode } from './composables/useD6EntryDualMode'
import { resolveD6SheetCode } from './composables/useD6SheetRouting'
import { managedSheetsForEntry } from './sync/workpaperSyncManagedSheets.generated'
import { resolveCycleReviewSection } from './composables/cycleReviewSectionMap'
import GtWpReviewRail from './GtWpReviewRail.vue'
import { useWorkpaperEntryInjections } from './composables/useWorkpaperEntryInjections'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useD6ReviewThreads } from './composables/useD6ReviewThreads'
import D6TabIndex from './d6/D6TabIndex.vue'
import D6TabProcedure from './d6/D6TabProcedure.vue'
import GtOnlyOfficeSheet from './GtOnlyOfficeSheet.vue'
// G5-1 Phase 5 D6 canary：D6-2 明细走统一双向路径（descriptor → WorkpaperSyncEditorHost），
// 与 GtD1/GtD3/GtD7 同构；其余 sheet 仍走 useD6EntryDualMode。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'

const D6TabAdjudication = defineAsyncComponent(() => import('./d6/D6TabAdjudication.vue'))
const D6TabDetail = defineAsyncComponent(() => import('./d6/D6TabDetail.vue'))
const D6TabImpairmentDetail = defineAsyncComponent(() => import('./d6/D6TabImpairmentDetail.vue'))
const D6TabAdjustment = defineAsyncComponent(() => import('./d6/D6TabAdjustment.vue'))
const D6TabRelatedParty = defineAsyncComponent(() => import('./d6/D6TabRelatedParty.vue'))
const D6TabVoucherCheck = defineAsyncComponent(() => import('./d6/D6TabVoucherCheck.vue'))
const D6TabPolicyCheck = defineAsyncComponent(() => import('./d6/D6TabPolicyCheck.vue'))
const D6TabEclCalculation = defineAsyncComponent(() => import('./d6/D6TabEclCalculation.vue'))
const D6TabWriteoffCheck = defineAsyncComponent(() => import('./d6/D6TabWriteoffCheck.vue'))
const D6TabDisclosure = defineAsyncComponent(() => import('./d6/D6TabDisclosure.vue'))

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

const formData = useD6FormData({
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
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

// 后台更新本底稿（formula.pushed：公式中枢关联 / 已审批调整带入 D6-2 / D6-3 / D6-2 跟随四表）与保存版本冲突：
// 提示 + 只重载被改的条目（spec d5-d6-d7-formula-hub-linkage R5；与 D2 / D3 / D5 / D7 同一套 useLinkagePushNotice）
const pushNotice = useLinkagePushNotice({
  projectId: toRef(props, 'projectId'), wpId: toRef(props, 'wpId'), itemPrefix: 'D6-',
  reloadItems: (ids) => formData.reloadItems(ids), discard: (id) => formData.cancelPendingSave(id),
})
watch(formData.conflictItems, (ids) => {
  if (!ids.length) return
  pushNotice.markConflict(ids)
  formData.conflictItems.value = []
})
onBeforeUnmount(() => pushNotice.close())

const crossSheet = useD6CrossSheet({ allResponses })

// ─── 全局勾稽告警 ───────────────────────────────────────────────────────
const globalAlerts = computed(() => {
  const alerts: Array<{ type: 'warning' | 'info' | 'success'; message: string; excludeSheets: string[] }> = []

  // D6-1审定合计↔TB 1141差异
  const tbAmount = crossSheet.blockTotals.value.block3.total
  const tbStored = allResponses.value.get('D6-1-tb-amount')?.remark
  const tbRef = tbStored ? parseFloat(tbStored) : 0
  if (tbRef > 0 && Math.abs(tbAmount - tbRef) > 1) {
    alerts.push({
      type: 'warning',
      message: `D6-1审定净值合计(${tbAmount.toLocaleString()}) ↔ 试算平衡表合同资产净额(${tbRef.toLocaleString()}) 差异 ${(tbAmount - tbRef).toLocaleString()}`,
      excludeSheets: ['D6-1'],
    })
  }

  // D6-8 ECL应计提 vs D6-3账面坏账差异
  const eclDiff = crossSheet.eclVsImpairmentDiff.value
  if (eclDiff.isSignificant) {
    alerts.push({
      type: 'warning',
      message: `D6-8 ECL应计提 ↔ D6-3账面坏账差异 ${eclDiff.diff.toLocaleString()} 元`,
      excludeSheets: ['D6-8', 'D6-3'],
    })
  }

  return alerts
})

const filteredGlobalAlerts = computed(() => {
  return globalAlerts.value.filter(a => !a.excludeSheets.includes(currentSheet.value))
})

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

async function saveImmediateWithSnapshot(...args: Parameters<typeof saveImmediate>): Promise<void> {
  await saveImmediate(...args)
  scheduleAutoSnapshot()
}

const currentSheet = computed(() => resolveD6SheetCode(props.sheetName || 'D6'))
const d6ReviewSection = computed(() => resolveCycleReviewSection('D6', currentSheet.value))

const availableSheets = computed(() =>
  props.htmlData?.sheets ?? props.htmlData?.render_config?.sheets ?? [],
)

const wpIdRefForReview = toRef(props, 'wpId')

const { getThreadDot, getRowDot } = useD6ReviewThreads(wpIdRefForReview)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)
provide('d6VersionTrailRef', versionTrailRef)
provide('d6OpenVersionHistory', openVersionHistory)

// 科目映射码注入：凭证检查子组件通过 inject 取到后用于挂凭前缀匹配
import { pickDTbSourceCodes } from './composables/dCycleAccountScope'
const _d6TbSourceCodes = computed(() => pickDTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _d6TbSourceCodes)

useWorkpaperEntryInjections({
  onJumpToSection: (sheetLabel) => emit('jump-to-section', sheetLabel),
  reloadFn: () => loadAll(),
})

const KNOWN_HTML_SHEETS = new Set([
  'D6', 'D6A', 'D6-1', 'D6-2', 'D6-3', 'D6-4', 'D6-5', 'D6-6', 'D6-7', 'D6-8', 'D6-9',
  '附注上市', '附注国企',
])

const showModeToolbar = computed(() =>
  currentSheet.value !== 'skip' && currentSheet.value !== 'D6' && KNOWN_HTML_SHEETS.has(currentSheet.value),
)

const dualMode = useD6EntryDualMode({
  wpId: toRef(props, 'wpId'),
  currentSheet,
  availableSheets,
  reloadAllResponses: () => loadAll(),
})

const ooSheetName = computed(() =>
  dualMode.resolveOoSheetName() || props.sheetName || '底稿目录',
)

// ─── G5-1 D6-2 canary：useWorkpaperSyncBridge + store-projection flush ────────
//
// 🔴 只覆盖 D6-2「合同资产明细」（manifest entry 的 managed sheet = d62-managed）。
// flushHtml 先 flushPendingSave（flush 掉 debounce 未落库的行）再 readStoreProjection。
// 账龄 FLAT（agePrior1y/ageEnd1y）由服务端 store-projection + phase5_d6 处理。
const D6_SYNC_ENTRY_ID = 'xlsx/gt-d6-contract-assets'

/**
 * 受管 sheet 集合 —— **从 provider 派生**（Property 15），不再写死单张。
 * D6 provider 侧受管区是 **7 张**（d61/d62/d63/d65/d66/d68/d69），改造前前端只认 d62。
 * 🔴 键换算走后端权威 `excelName` + 前端 `resolveD6SheetCode`，不做字符串推演（裁决 G3）。
 */
const D6_MANAGED_SHEET_BY_CODE: ReadonlyMap<string, string> = new Map(
  managedSheetsForEntry(D6_SYNC_ENTRY_ID).map(
    (s) => [resolveD6SheetCode(s.excelName), s.sheetKey] as const,
  ),
)
const isD6DetailSheet = computed(() => D6_MANAGED_SHEET_BY_CODE.has(currentSheet.value))
const syncSwitching = ref(false)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(D6_SYNC_ENTRY_ID)
/** 🔴 computed 而非一次性 ref（Property 15）：否则切 sheet 后仍指向 d62-managed。 */
const syncSheetKey = computed(
  () => D6_MANAGED_SHEET_BY_CODE.get(currentSheet.value) ?? '',
)
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(D6_SYNC_ENTRY_ID),
  flushHtml: async () => {
    await flushPendingSave()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: D6_SYNC_ENTRY_ID,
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

// renderMode / 切换：D6-2 走 syncBridge，其余 sheet 沿用 useD6EntryDualMode。
const renderMode = computed({
  get: (): D6RenderMode =>
    isD6DetailSheet.value
      ? (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html')
      : dualMode.mode.value,
  set: (v: D6RenderMode) => {
    if (isD6DetailSheet.value) void switchRenderMode(v)
    else void dualMode.switchMode(v)
  },
})

const renderModeOptions = computed(() => [
  { label: '结构化视图', value: 'html' as const },
  {
    label: '在线编辑',
    value: 'onlyoffice' as const,
    disabled: isD6DetailSheet.value ? isReadonly.value : !dualMode.ooAvailable.value,
  },
])

async function switchRenderMode(target: D6RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isD6DetailSheet.value) return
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

// ── D6 受管 sheet 间切 tab 时重定位 OO（D4 同款）──────────────────────────────
watch(currentSheet, async (newSheet, oldSheet) => {
  if (newSheet === oldSheet) return
  const newIsManaged = D6_MANAGED_SHEET_BY_CODE.has(newSheet)
  const oldIsManaged = oldSheet != null && D6_MANAGED_SHEET_BY_CODE.has(oldSheet)
  if (!newIsManaged || !oldIsManaged) return
  if (syncBridge.mode.value !== 'oo') return
  syncSwitching.value = true
  try {
    if (!syncBridge.dirty.value) await syncBridge.leaveWithoutSaving()
    await syncBridge.switchToOnlyOffice()
  } catch { /* 桥已记 lastError */ } finally { syncSwitching.value = false }
})

async function saveImmediateBatch(
  items: Array<{ item_id: string; conclusion: string | null; remark: string | null }>,
): Promise<void> {
  await saveBatch(items.map(item => ({
    itemId: item.item_id,
    data: { conclusion: item.conclusion, remark: item.remark },
  })))
  scheduleAutoSnapshot()
}

// 🔴 原先订阅会话事件 `adjustment:created` 整页重载；已审批调整现由公式管理带入 D6-2 / D6-3 明细，
//    后台改动经 formula.pushed 由 pushNotice 提示、只重载被改的条目。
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
const d6CEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D6_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.d6-contract-assets {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.d6-mode-toolbar {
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
