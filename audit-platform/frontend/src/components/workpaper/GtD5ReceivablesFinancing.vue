<template>
  <div class="d5-receivables-financing">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <LinkagePushNoticeAlert :notice="pushNotice" test-id="d5-push-notice" />

      <div v-if="showModeToolbar" class="d5-mode-toolbar">
        <el-segmented v-if="d5REntrySync.presentation.value.showModeSwitch" v-model="renderMode" :options="renderModeOptions" size="small" :disabled="isD5DetailSheet && syncBusy" />
        <el-tag v-if="!isD5DetailSheet && !dualMode.ooAvailable.value" size="small" type="warning">OO不可用</el-tag>
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-d5-receivables-financing" />
      </div>

      <!-- G5-1 D5-2 canary：统一双向路径（descriptor → WorkpaperSyncEditorHost） -->
      <!-- 🔴 必须包在带确定高度的容器里，否则 host 的 height:100% 解析成 auto、
           编辑区被压扁（见 workpaperSyncEditorHostSizing 守卫）。 -->
      <div v-if="renderMode === 'onlyoffice' && isD5DetailSheet" class="oo-container">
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
      <div v-else :key="pushNotice.epoch.value" class="d5-tab-body">
        <D5TabIndex
          v-if="currentSheet === 'D5' || currentSheet === 'skip'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :available-sheets="availableSheets"
        />

        <D5TabProcedure
          v-else-if="currentSheet === 'D5A'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :html-data="props.htmlData"
          :is-readonly="isReadonly"
        />

        <D5TabAdjudication
          v-else-if="currentSheet === 'D5-1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :html-data="props.htmlData"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
        />

        <D5TabVoucherCheck
          v-else-if="currentSheet === 'D5-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :year="props.year"
          :bs-date="periodEnd"
        />

        <D5TabAdjustment
          v-else-if="currentSheet === 'D5-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
        />

        <D5TabFairValue
          v-else-if="currentSheet === 'D5-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :period-end="periodEnd"
          :default-discount-rate="defaultDiscountRate"
        />

        <D5TabDisclosure
          v-else-if="currentSheet === '附注上市'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :applicable-standards="applicableStandards"
        />

        <D5TabDisclosure
          v-else-if="currentSheet === '附注国企'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          :all-responses="allResponses"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :applicable-standards="applicableStandards"
        />

        <D5TabIndex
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
      :section-id="d5ReviewSection.id"
      :section-label="d5ReviewSection.label"
    />
    <!-- 复核对话与版本链 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
  </div>
</template>

<script setup lang="ts">
/**
 * GtD5ReceivablesFinancing.vue — D5 应收款项融资底稿主入口（比照 D4）
 */
import { ref, computed, onMounted, onBeforeUnmount, provide, toRef, inject, defineAsyncComponent, watch } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useD5FormData } from './composables/useD5FormData'
import { useLinkagePushNotice } from './composables/useLinkagePushNotice'
import LinkagePushNoticeAlert from './LinkagePushNoticeAlert.vue'
import { useD5CrossSheet } from './composables/useD5CrossSheet'
import { useD5EntryDualMode, type D5RenderMode } from './composables/useD5EntryDualMode'
import { resolveD5SheetCode } from './composables/useD5SheetRouting'
import { managedSheetsForEntry } from './sync/workpaperSyncManagedSheets.generated'
import { resolveCycleReviewSection } from './composables/cycleReviewSectionMap'
import GtWpReviewRail from './GtWpReviewRail.vue'
import { useWorkpaperEntryInjections } from './composables/useWorkpaperEntryInjections'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useD5ReviewThreads } from './composables/useD5ReviewThreads'
import { parseNum } from './composables/useD5FormulaEngine'
import D5TabIndex from './d5/D5TabIndex.vue'
import D5TabProcedure from './d5/D5TabProcedure.vue'
import GtOnlyOfficeSheet from './GtOnlyOfficeSheet.vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
// G5-1 Phase 5 D5 canary：D5-2 明细走统一双向路径（descriptor → WorkpaperSyncEditorHost），
// 与 GtD1/GtD3/GtD6/GtD7 同构；其余 sheet 仍走 useD5EntryDualMode。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'

const D5TabAdjudication = defineAsyncComponent(() => import('./d5/D5TabAdjudication.vue'))
const D5TabVoucherCheck = defineAsyncComponent(() => import('./d5/D5TabVoucherCheck.vue'))
const D5TabAdjustment = defineAsyncComponent(() => import('./d5/D5TabAdjustment.vue'))
const D5TabFairValue = defineAsyncComponent(() => import('./d5/D5TabFairValue.vue'))
const D5TabDisclosure = defineAsyncComponent(() => import('./d5/D5TabDisclosure.vue'))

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

const formData = useD5FormData({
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

// 后台更新本底稿（formula.pushed：公式中枢关联 / 已审批调整带入 / D5-2 跟随四表）与保存版本冲突：提示 + 只重载被改的条目
// （spec d5-d6-d7-formula-hub-linkage R5；与 D2 / D3 / D7 同一套 useLinkagePushNotice）
const pushNotice = useLinkagePushNotice({
  projectId: toRef(props, 'projectId'), wpId: toRef(props, 'wpId'), itemPrefix: 'D5-',
  reloadItems: (ids) => formData.reloadItems(ids), discard: (id) => formData.cancelPendingSave(id),
})
watch(formData.conflictItems, (ids) => {
  if (!ids.length) return
  pushNotice.markConflict(ids)
  formData.conflictItems.value = []
})
onBeforeUnmount(() => pushNotice.close())

const crossSheet = useD5CrossSheet({ allResponses })

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

const currentSheet = computed(() => resolveD5SheetCode(props.sheetName || 'D5'))
const d5ReviewSection = computed(() => resolveCycleReviewSection('D5', currentSheet.value))

const availableSheets = computed(() =>
  props.htmlData?.sheets ?? props.htmlData?.render_config?.sheets ?? [],
)

const wpIdRefForReview = toRef(props, 'wpId')

const { getThreadDot, getRowDot } = useD5ReviewThreads(wpIdRefForReview)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)
provide('d5VersionTrailRef', versionTrailRef)
provide('d5OpenVersionHistory', openVersionHistory)

useWorkpaperEntryInjections({
  onJumpToSection: (sheetLabel) => emit('jump-to-section', sheetLabel),
  reloadFn: () => loadAll(),
})

const KNOWN_HTML_SHEETS = new Set([
  'D5', 'D5A', 'D5-1', 'D5-2', 'D5-3', 'D5-4', '附注上市', '附注国企',
])

const showModeToolbar = computed(() =>
  currentSheet.value !== 'skip' && currentSheet.value !== 'D5' && KNOWN_HTML_SHEETS.has(currentSheet.value),
)

const dualMode = useD5EntryDualMode({
  wpId: toRef(props, 'wpId'),
  currentSheet,
  availableSheets,
  reloadAllResponses: () => loadAll(),
})

const ooSheetName = computed(() =>
  dualMode.resolveOoSheetName() || props.sheetName || '底稿目录',
)

// ─── G5-1 canary：useWorkpaperSyncBridge + store-projection flush ─────────────
//
// 🔴 覆盖面已从「只 D5-2 一张」扩到 **provider 契约声明的全部受管 sheet**
//    （spec d567-sync-coverage Property 15）。清单由 `managedSheetsForEntry` 下发，
//    见下方 `D5_MANAGED_SHEET_BY_CODE`。
const D5_SYNC_ENTRY_ID = 'xlsx/gt-d5-receivables-financing'

/**
 * 受管 sheet 集合 —— **从 provider 派生**（Property 15），不再写死单张。
 *
 * 🔴 改造前是 `const D5_MANAGED_SHEET_KEY = 'd52-managed'` + `currentSheet === 'D5-2'`，
 *    而 provider 侧 D5 受管区早已是 **3 张**（d51/d52/d54）⇒ 另两张在前端根本进不了
 *    在线编辑通道，是「声明层扩了、UI 不认」的两真源缺陷。
 * 🔴 键换算用后端权威 `excelName` 过前端自己的 `resolveD5SheetCode`，**不做字符串推演**
 *    （裁决 G3；且 `d51-managed` 的真实 sheet 名是 `审定表D5`、**无 `-1` 后缀**，推演必错）。
 */
const D5_MANAGED_SHEET_BY_CODE: ReadonlyMap<string, string> = new Map(
  managedSheetsForEntry(D5_SYNC_ENTRY_ID).map(
    (s) => [resolveD5SheetCode(s.excelName), s.sheetKey] as const,
  ),
)
const isD5DetailSheet = computed(() => D5_MANAGED_SHEET_BY_CODE.has(currentSheet.value))
const syncSwitching = ref(false)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(D5_SYNC_ENTRY_ID)
/**
 * 🔴 必须是 **computed**（Property 15 的「读 Ref」半句）：原来是 `ref(字面量)` 一次性初始化，
 *    切到别的受管 sheet 后它仍指向 d52-managed ⇒ 桥会把编辑 materialize 进错的受管区。
 */
const syncSheetKey = computed(
  () => D5_MANAGED_SHEET_BY_CODE.get(currentSheet.value) ?? '',
)
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(D5_SYNC_ENTRY_ID),
  flushHtml: async () => {
    await flushPendingSave()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: D5_SYNC_ENTRY_ID,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      // 🔴 必须回传**当前** sheet 的受管键：桥内是 `flushed.sheetKey ?? sheetKey()`
      //    —— flushed 优先，写死字面量会让任何 sheet 的编辑都落进 d52-managed。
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

// renderMode / 切换：D5-2 走 syncBridge，其余 sheet 沿用 useD5EntryDualMode。
const renderMode = computed({
  get: (): D5RenderMode =>
    isD5DetailSheet.value
      ? (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html')
      : dualMode.mode.value,
  set: (v: D5RenderMode) => {
    if (isD5DetailSheet.value) void switchRenderMode(v)
    else void dualMode.switchMode(v)
  },
})

const renderModeOptions = computed(() => [
  { label: '结构化视图', value: 'html' as const },
  {
    label: '在线编辑',
    value: 'onlyoffice' as const,
    disabled: isD5DetailSheet.value ? isReadonly.value : !dualMode.ooAvailable.value,
  },
])

async function switchRenderMode(target: D5RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isD5DetailSheet.value) return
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

// ── D5 受管 sheet 间切 tab 时重定位 OO（D4 同款）──────────────────────────────
// 受管 sheet 共用宿主级 syncBridge，切 tab 只改 syncSheetKey → descriptor 不变 →
// 编辑器不重建。修复：检测到受管 sheet 间切 tab 且在 OO 模式，先 leave 再重开。
watch(currentSheet, async (newSheet, oldSheet) => {
  if (newSheet === oldSheet) return
  const newIsManaged = D5_MANAGED_SHEET_BY_CODE.has(newSheet)
  const oldIsManaged = oldSheet != null && D5_MANAGED_SHEET_BY_CODE.has(oldSheet)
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

const periodEnd = computed(() => {
  const fromHtml = props.htmlData?.project_context?.period_end
  if (fromHtml) return fromHtml
  return props.year ? `${props.year}-12-31` : '2025-12-31'
})

const defaultDiscountRate = computed(() => {
  const resp = allResponses.value.get('D5-4-default-rate')
  return parseNum(resp?.remark)
})

const d5TbAmount = computed(() => {
  const resp = allResponses.value.get('D5-1-tb-amount')
  if (resp?.remark) return parseNum(resp.remark)
  // 从 htmlData project_context 回退
  return parseNum(props.htmlData?.project_context?.tb_amount)
})

provide('d5TbAmount', d5TbAmount)
provide('d5BsDate', periodEnd)

// 科目映射码注入：凭证检查子组件通过 inject 取到后用于挂凭前缀匹配
import { pickDTbSourceCodes } from './composables/dCycleAccountScope'
const _d5TbSourceCodes = computed(() => pickDTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _d5TbSourceCodes)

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
const d5REntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D5_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.d5-receivables-financing {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.d5-mode-toolbar {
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
