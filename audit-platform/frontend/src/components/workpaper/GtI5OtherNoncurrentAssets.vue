<template>
  <div class="i5-other-noncurrent-assets">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <div v-if="isHtmlSheet && currentSheet !== 'I5'" class="i5-header-toolbar">
        <el-segmented
          v-if="dualMode.isOoAvailable.value && i5OEntrySync.presentation.value.showModeSwitch"
          :model-value="currentSheet === 'I5-2' ? syncRenderMode : dualMode.currentMode.value"
          :options="dualMode.modeOptions"
          size="small"
          @change="onI5ModeChange"
        />
        <!--
          能力披露（spec task 3.5 / AC 1.5）：上面的模式开关一旦被同步能力单源藏起来，
          这里必须讲清楚「为什么没有在线编辑」+ 可操作的下一步。只隐藏开关不给原因，
          比显示一个打不开的假开关更糟。entry id 与开关的门用**同一个**表达式。
        -->
        <GtEntrySyncCapabilityNotice :entry-id="SYNC_ENTRY_ID" />
        <el-tag v-if="isHtmlSheet && !dualMode.isOoAvailable.value && !dualMode.checking.value" size="small" type="info">仅结构化视图</el-tag>
      </div>

      <!-- I5-2 受管明细走同步桥；其余 sheet 仍是旧 OnlyOffice 直连 -->
      <div v-if="isHtmlSheet && currentSheet === 'I5-2' && syncRenderMode === 'onlyoffice'" class="oo-container">
        <WorkpaperSyncEditorHost
          v-if="syncOoDescriptor"
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
      </div>
      <GtOnlyOfficeSheet
        v-else-if="isHtmlSheet && dualMode.currentMode.value === 'onlyoffice'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- HTML 结构化视图 -->
      <template v-else-if="dualMode.currentMode.value === 'html'">
        <!-- 底稿目录 -->
        <I5TabIndex
          v-if="currentSheet === 'I5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I5A 程序表 -->
        <CycleTabProcedure
          v-else-if="currentSheet === 'I5A'"
          sheet-code="I5A"
          :html-data="props.htmlData"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
        />

        <!-- I5-1 审定表 -->
        <template v-else-if="currentSheet === 'I5-1'">
          <HiFourTableSourcePanel
            v-if="props.htmlData?.hi_extraction_enabled"
            :wp-code="'I5'"
            :segments="getHiExtractionSegments('I5')"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            @refresh-complete="selfLoad()"
          />
          <I5TabAdjudication
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :tb-data="tbData"
            :is-readonly="isReadonly"
            :html-data="props.htmlData"
            @save="handleChildSave"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
          />
        </template>

        <!-- I5-2 明细表 -->
        <I5TabDetail
          v-else-if="currentSheet === 'I5-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I5-3 调整分录 -->
        <I5TabAdjustment
          v-else-if="currentSheet === 'I5-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :year="props.year"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I5-4 针对性检查 -->
        <I5TabTargetedCheck
          v-else-if="currentSheet === 'I5-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :year="props.year"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 附注披露（上市） -->
        <I5TabDisclosureListed
          v-else-if="currentSheet === '附注上市'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 附注披露（国企） -->
        <I5TabDisclosureSoe
          v-else-if="currentSheet === '附注国企'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 未匹配 → OnlyOffice fallback -->
        <GtOnlyOfficeSheet
          v-else
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :sheet-name="props.sheetName || ''"
          :readonly="isReadonly"
          style="height: calc(100vh - 180px)"
        />
      </template>

      <GtWpVersionTrail ref="versionTrailRef" :workpaper-id="props.wpId" :project-id="props.projectId" />
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtI5OtherNoncurrentAssets.vue — I5 其他非流动资产底稿主入口
 *
 * sheetName prop v-if 分发到全部子组件，无内部 el-tabs。
 * 外层 GtWpRenderer 通过底稿目录行(chips)控制当前 sheet。
 * selfLoad: 当 htmlData prop 为 null 时自行调 render-config。
 * checklist_responses 前缀: "I5-{sheet}-{field}"
 *
 * Spec: .kiro/specs/i5-other-noncurrent-assets/ Task 1.1
 * Requirements: 1.1-1.10
 */
import { ref, computed, onMounted, provide, toRef, inject, defineAsyncComponent } from 'vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useI5FormData } from './composables/useI5FormData'
import { useI5CrossSheet } from './composables/useI5CrossSheet'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { useI5DualMode } from './composables/useI5DualMode'
import { useWorkpaperSyncBridge } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import CycleTabProcedure from './shared/CycleTabProcedure.vue'
import HiFourTableSourcePanel from './shared/HiFourTableSourcePanel.vue'
import { getHiExtractionSegments } from './composables/hiExtractionSegments'

// ─── Lazy-loaded 子组件 ──────────────────────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
const GtWpVersionTrail = defineAsyncComponent(() => import('./version-trail/GtWpVersionTrail.vue'))

// core
const I5TabIndex = defineAsyncComponent(() => import('./i5/core/I5TabIndex.vue'))
const I5TabAdjudication = defineAsyncComponent(() => import('./i5/core/I5TabAdjudication.vue'))
const I5TabDetail = defineAsyncComponent(() => import('./i5/core/I5TabDetail.vue'))
const I5TabAdjustment = defineAsyncComponent(() => import('./i5/core/I5TabAdjustment.vue'))
const I5TabTargetedCheck = defineAsyncComponent(() => import('./i5/core/I5TabTargetedCheck.vue'))
const I5TabDisclosureListed = defineAsyncComponent(() => import('./i5/core/I5TabDisclosureListed.vue'))
const I5TabDisclosureSoe = defineAsyncComponent(() => import('./i5/core/I5TabDisclosureSoe.vue'))

// ─── Props & Emits ───────────────────────────────────────────────────────────
const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  year?: number
  htmlData?: any
  readonly?: boolean
  applicableStandards?: string[]
}>()

const emit = defineEmits<{ (e: 'save'): void; (e: 'completed'): void; (e: 'navigate-sheet', sheetName: string): void }>()

// ─── State ───────────────────────────────────────────────────────────────────
const isReadonly = computed(() => !!props.readonly)
const runtime = inject(WorkpaperRuntimeContextKey, null)
// 适用准则：显式 prop > 本 sheet html_data > runtime context（scaffold 从 render-config
// 顶层注入）。收敛到共享 composable，兼容 v2 对象 / 逗号串 / JSON 串。
const applicableStandards = useHostApplicableStandards({
  explicit: () => props.applicableStandards,
  htmlData: () => props.htmlData,
})

const wpIdRef = toRef(props, 'wpId')
const projectIdRef = toRef(props, 'projectId')
const htmlDataRef = toRef(props, 'htmlData')

const {
  isLoading,
  allResponses,
  tbData,
  renderMeta,
  selfLoad,
  saveImmediate,
} = useI5FormData(wpIdRef, projectIdRef, { htmlData: htmlDataRef })

const I5_SHEET_KEY = 'i52-gross-managed'
const syncEntryId = ref('xlsx/gt-i5-other-noncurrent-assets')
const syncSheetKey = ref(I5_SHEET_KEY)
const syncSwitching = ref(false)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry('xlsx/gt-i5-other-noncurrent-assets'),
  flushHtml: async () => {
    const snap = await readStoreProjection({
      projectId: props.projectId, wpId: props.wpId, entryId: 'xlsx/gt-i5-other-noncurrent-assets',
    })
    return { expectedRevision: snap.expectedRevision, projection: snap.projection, sheetKey: I5_SHEET_KEY }
  },
  reloadHtml: async () => { await selfLoad(true) },
})
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
const syncRenderMode = computed(() => (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html'))

async function onI5ModeChange(val: string | number | boolean): Promise<void> {
  const next = String(val) === 'onlyoffice' ? 'onlyoffice' : 'html'
  if (currentSheet.value !== 'I5-2') {
    await dualMode.onModeChange(val)
    return
  }
  if (next === syncRenderMode.value) return
  syncSwitching.value = true
  try {
    if (next === 'onlyoffice') {
      await syncBridge.switchToOnlyOffice()
      return
    }
    if (String(syncBridge.state.value) === 'applied') await syncBridge.reloadAfterApplied()
    else if (syncBridge.mode.value === 'oo' && !syncBridge.dirty.value) await syncBridge.leaveWithoutSaving()
    else if (syncBridge.canForcesave.value && syncEditorHostRef.value) await syncEditorHostRef.value.forceSave()
    else syncBridge.persistMode('html')
  } catch { /* 桥已记下原因 */ } finally { syncSwitching.value = false }
}

const crossSheet = useI5CrossSheet(allResponses)
provide('i5CrossSheet', crossSheet)
provide('i5AllResponses', allResponses)

// ─── 双模式 useI5DualMode (OO 健康检查 + el-segmented) ──────────────────────
const dualMode = useI5DualMode({
  wpId: computed(() => props.wpId),
  sheetName: computed(() => props.sheetName || ''),
  reloadAll: async () => { await selfLoad() },
})

/** 当前 sheet 是否为 HTML 可渲染（有匹配子组件） */
const isHtmlSheet = computed(() => currentSheet.value !== '')

/** 从 sheetName 提取编码 (I5/I5A/I5-1~I5-4/附注) */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  // 底稿目录
  if (/底稿目录/.test(name)) return 'I5'
  // 附注匹配
  if (/附注.*上市/.test(name)) return '附注上市'
  if (/附注.*国/.test(name)) return '附注国企'
  // 程序表 I5A
  if (/I5A/.test(name)) return 'I5A'
  // I5-N 编码（I5-1 到 I5-4）
  const m = name.match(/(I5-\d+)/)
  if (m) return m[1]
  // 底稿目录 I5（无后缀）
  if (/底稿目录/.test(name) || (/\bI5\b/.test(name) && !/I5-/.test(name) && !/I5A/.test(name))) return 'I5'
  return ''
})

// ─── 子组件 save 回调（持久化 checklist_responses） ────────────────────────────
async function handleChildSave(itemId: string, value: any): Promise<void> {
  await saveImmediate(itemId, value)
}

// ─── selfLoad（由 useI5FormData 提供） ────────────────────────────────────────

// openReviewDialog 由 Runtime Boundary(GtWpRenderer) 统一 provide（真实复核对话）

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供，不再本地重复接线 ───
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)
provide('i5VersionTrailRef', versionTrailRef)
provide('i5OpenVersionHistory', openVersionHistory)

// ─── tbSourceCodes provide（voucher-attach-account-mapping-closure 任务 19）───
// 父级 htmlData 优先；自载（htmlData 为空）时用 useI5FormData 自载取到的 render 下发值
import { pickITbSourceCodes } from './composables/iCycleAccountScope'
const _i5TbSourceCodes = computed(() => pickITbSourceCodes(props.htmlData) ?? pickITbSourceCodes(renderMeta.value))
provide('tbSourceCodes', _i5TbSourceCodes)

// ─── Lifecycle ───────────────────────────────────────────────────────────────
onMounted(() => {
  void selfLoad()
})
/**
 * 同步能力单源（spec workpaper-html-onlyoffice-bidirectional-writeback-closure
 * · task 3.5 / AC 1.4）：模式开关的可见性来自 entry 级三层事实，不由本宿主判断。
 *
 * 🔴 `SYNC_ENTRY_ID` 取自 `sync/workpaperSyncManifest.generated.ts` 里 `hostPath`
 * 指向本文件的那条 entry（manifest 是 entry 身份的生成真源）。它在这里是个字面量，
 * 所以由 `sync/__tests__/entrySyncHostWiringContract.spec.ts` 钉住两边一致 ——
 * 否则宿主与真源会各自漂移。
 *
 * 🔴 声明位置在 setup 末尾是**有意**的：`useEntrySyncReadiness` 内部
 * `watch(..., { immediate: true })` 会在 setup 期立即读下面三个 getter，放在
 * `props` 之前会让 `props` 落在 TDZ 里（运行时 ReferenceError，静态门看不出来）。
 */
const SYNC_ENTRY_ID = 'xlsx/gt-i5-other-noncurrent-assets'
const i5OEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => SYNC_ENTRY_ID,
})

</script>

<style scoped>
.i5-other-noncurrent-assets {
  width: 100%;
  min-height: 400px;
}
.loading-container {
  padding: 24px;
}
.oo-container { height: calc(100vh - 180px); min-height: 560px; display: flex; flex-direction: column; }
.i5-header-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
</style>
