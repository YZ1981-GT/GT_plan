<template>

  <div class="d1-notes-receivable" :class="{ 'is-readonly': review.isReadonly.value }">

    <div v-if="isLoading" class="loading-container">

      <el-skeleton :rows="8" animated />

    </div>



    <template v-else>

      <!-- 双模式工具栏（结构化 HTML ↔ OnlyOffice） -->

      <div v-if="showModeToolbar" class="d1-mode-toolbar">

        <el-segmented v-if="d1NEntrySync.presentation.value.showModeSwitch" v-model="renderMode" :options="renderModeOptions" size="small" :disabled="isD1DetailSheet && syncBusy" />

        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-d1-notes-receivable" />

        <el-tag v-if="formSaving" type="info" size="small">保存中…</el-tag>

      </div>



      <!-- G5-1 D1-3 canary：统一双向路径（descriptor → WorkpaperSyncEditorHost） -->
      <WorkpaperSyncEditorHost
        v-if="renderMode === 'onlyoffice' && isD1DetailSheet"
        ref="syncEditorHostRef"
        :descriptor="syncOoDescriptor"
        :bridge="syncBridge"
      />

      <!-- 其余 sheet 的在线编辑仍走 legacy GtOnlyOfficeSheet -->
      <GtOnlyOfficeSheet

        v-else-if="renderMode === 'onlyoffice'"

        :key="ooSheetName"

        :wp-id="props.wpId"

        :sheet-name="ooSheetName"

        :project-id="props.projectId"

        :readonly="props.readonly ?? false"

        @fallback="onOoFallback"

      />



      <template v-else>

      <!-- 全局勾稽告警（跨 sheet 聚合，ECL/坏账/贴现披露口径）-->

      <div v-if="globalAlerts.length" class="d1-global-alerts">

        <el-alert

          v-for="(a, i) in globalAlerts"

          :key="`d1-galert-${i}`"

          :type="a.type"

          :closable="false"

          show-icon

          :title="a.text"

        />

      </div>

      <!-- 保存被拒（版本冲突等）：队列已冻结，必须载入最新数据后重做（R3.2） -->
      <el-alert v-if="saveBlocked" type="error" :closable="false" show-icon class="d1-save-blocked"
        data-testid="d1-save-blocked" :title="saveBlocked.message">
        <el-button size="small" type="primary" :loading="pushReloading" @click="loadLatest">载入最新数据</el-button>
      </el-alert>
      <!-- 公式推送：后台已更新本底稿（不静默替换正在编辑的内容，R3.6） -->
      <el-alert v-else-if="pushNotice" type="info" :closable="true" show-icon class="d1-save-blocked"
        data-testid="d1-push-notice" :title="`后台已按公式推送更新 ${pushNotice.count} 项数据`" @close="pushNotice = null">
        <el-button size="small" :loading="pushReloading" @click="loadLatest">载入最新数据（放弃未保存的修改）</el-button>
      </el-alert>

      <!-- dataEpoch：载入最新数据后整体重挂，各页重新从数据读一次 -->
      <div :key="dataEpoch" class="d1-tab-body">

      <!-- 底稿目录 / D1 主入口 -->

      <D1TabIndex

        v-if="currentSheet === 'directory' || currentSheet === 'D1' || currentSheet === 'skip'"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :all-responses="allResponses"

        :is-readonly="props.readonly ?? false"

        :available-sheets="availableSheets"

      />



      <!-- 程序表 D1A -->

      <D1TabProcedure

        v-else-if="currentSheet === 'D1A'"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :html-data="props.htmlData"

        :is-readonly="props.readonly ?? false"

      />



      <template v-else-if="currentSheet === 'D1-1'">
      <!-- D-2：审定表全零与「未填」不可区分 ⇒ 编制人显式确认无业务（审定表 Tab 外层，不改 Tab 本身） -->
      <D1ZeroConfirmBar :all-responses="allResponses" :is-readonly="props.readonly ?? false" />

      <D1TabAdjudication

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"
        :html-data="props.htmlData"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

        :tb-seed-amount="tbNotesReceivableAmount"
        :tb-seed-opening-amount="tbNotesReceivableOpeningAmount"

        :tb-seed-provenance="tbNotesReceivableProvenance"

      />
      </template>

      <D1TabDetailCategory

        v-else-if="currentSheet === 'D1-2'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabDetailCustomer

        v-else-if="currentSheet === 'D1-3'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

        :related-parties="relatedParties"

        :bs-date="bsDate"

      />

      <D1TabBadDebt

        v-else-if="currentSheet === 'D1-4'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabDisclosure

        v-else-if="currentSheet === '附注上市'"

        variant="listed"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :applicable-standards="applicableStandards"

      />

      <D1TabDisclosure

        v-else-if="currentSheet === '附注国企'"

        variant="soe"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :applicable-standards="applicableStandards"

      />

      <D1TabPolicyCheck

        v-else-if="currentSheet === 'D1-14'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

      />

      <D1TabEclCalc

        v-else-if="currentSheet === 'D1-15'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

      />

      <D1TabBusinessMode

        v-else-if="currentSheet === 'D1-6'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabMemoReconciliation

        v-else-if="currentSheet === 'D1-7'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabEndorsementDetail

        v-else-if="currentSheet === 'D1-8'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabInterestCheck

        v-else-if="currentSheet === 'D1-9'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabInventoryCount

        v-else-if="currentSheet === 'D1-10'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabRelatedPartyCheck

        v-else-if="currentSheet === 'D1-11'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabPledgeCheck

        v-else-if="currentSheet === 'D1-12'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabVoucherCheck

        v-else-if="currentSheet === 'D1-13'"

        :all-responses="allResponses"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

        :year="props.year"

      />

      <D1TabWriteoffCheck

        v-else-if="currentSheet === 'D1-16'"

        :all-responses="allResponses"

        :oo-session-active="crossSheetWriteBlocked"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />

      <D1TabAdjustment

        v-else-if="currentSheet === 'D1-5'"

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :all-responses="allResponses"

        :is-readonly="props.readonly ?? false"

        :sheet-name="props.sheetName"

      />



      <!-- 分析提示等 → OnlyOffice -->

      <div v-else-if="useOnlyOfficeFallback" class="d1-fallback-sheet">

        <GtOnlyOfficeSheet

          :wp-id="props.wpId"

          :sheet-name="props.sheetName || ''"

          :project-id="props.projectId"

        />

      </div>



      <!-- 未识别 sheet → 目录兜底 -->

      <D1TabIndex

        v-else

        :wp-id="props.wpId"

        :project-id="props.projectId"

        :all-responses="allResponses"

        :is-readonly="props.readonly ?? false"

        :available-sheets="availableSheets"

      />

      </div>

      </template>

    </template>

    <GtWpReviewRail
      v-if="!isLoading && renderMode !== 'onlyoffice'"
      :section-id="d1ReviewSection.id"
      :section-label="d1ReviewSection.label"
    />
    <!-- 复核对话与版本链 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->

  </div>

</template>



<script setup lang="ts">

/**

 * GtD1NotesReceivable.vue — D1 应收票据底稿主入口（比照 D2/D4 架构）

 */

import { ref, computed, defineAsyncComponent, toRef, inject, onMounted, onBeforeUnmount, provide, watch } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { subscribeProjectEvent } from '@/services/sse/projectEventStream'

import { useD1FormData, D1_PERSISTENCE_KEY } from './composables/useD1FormData'

import { useD1Procedure } from './composables/useD1Procedure'

import { useD1Review } from './composables/useD1Review'

import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useWorkpaperEntryInjections } from './composables/useWorkpaperEntryInjections'
import { useDisplayPrefsStore } from '@/stores/displayPrefs'

import { useD1ReviewThreads } from './composables/useD1ReviewThreads'

import { useD1CrossSheet } from './composables/useD1CrossSheet'

import { useD1EntryDualMode, type D1RenderMode } from './composables/useD1EntryDualMode'

import { useD1EventBus } from './composables/useD1EventBus'

import { resolveD1SheetCode } from './composables/useD1SheetRouting'

import { resolveD1SheetLabel } from './composables/d1SheetLabels'
import { resolveD1ReviewSection } from './composables/d1ReviewSectionMap'
import GtWpReviewRail from './GtWpReviewRail.vue'

import D1TabIndex from './d1/D1TabIndex.vue'

import D1TabDisclosure from './d1/D1TabDisclosure.vue'

import D1TabAdjudication from './d1/D1TabAdjudication.vue'
import D1ZeroConfirmBar from './d1/D1ZeroConfirmBar.vue'

import D1TabDetailCategory from './d1/D1TabDetailCategory.vue'

import D1TabDetailCustomer from './d1/D1TabDetailCustomer.vue'

import D1TabBadDebt from './d1/D1TabBadDebt.vue'

import GtOnlyOfficeSheet from './GtOnlyOfficeSheet.vue'

import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'

// G5-1 Phase 5 D1 canary：D1-3「按客户明细」走统一双向路径（descriptor → WorkpaperSyncEditorHost），
// 与 GtD2AccountsReceivable 同构；其余 sheet 仍走 useD1EntryDualMode 的 legacy GtOnlyOfficeSheet。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'

import { readStoreProjection } from './sync/workpaperSyncApi'

import { capabilityForEntry } from './sync/workpaperSyncCapability'

import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { pickDTbSourceCodes } from './composables/dCycleAccountScope'



const D1TabProcedure = defineAsyncComponent(() => import('./d1/D1TabProcedure.vue'))

const D1TabPolicyCheck = defineAsyncComponent(() => import('./d1/D1TabPolicyCheck.vue'))

const D1TabEclCalc = defineAsyncComponent(() => import('./d1/D1TabEclCalc.vue'))

const D1TabBusinessMode = defineAsyncComponent(() => import('./d1/D1TabBusinessMode.vue'))

const D1TabMemoReconciliation = defineAsyncComponent(() => import('./d1/D1TabMemoReconciliation.vue'))

const D1TabEndorsementDetail = defineAsyncComponent(() => import('./d1/D1TabEndorsementDetail.vue'))

const D1TabInterestCheck = defineAsyncComponent(() => import('./d1/D1TabInterestCheck.vue'))

const D1TabInventoryCount = defineAsyncComponent(() => import('./d1/D1TabInventoryCount.vue'))

const D1TabRelatedPartyCheck = defineAsyncComponent(() => import('./d1/D1TabRelatedPartyCheck.vue'))

const D1TabPledgeCheck = defineAsyncComponent(() => import('./d1/D1TabPledgeCheck.vue'))

const D1TabVoucherCheck = defineAsyncComponent(() => import('./d1/D1TabVoucherCheck.vue'))

const D1TabWriteoffCheck = defineAsyncComponent(() => import('./d1/D1TabWriteoffCheck.vue'))

const D1TabAdjustment = defineAsyncComponent(() => import('./d1/D1TabAdjustment.vue'))



const props = defineProps<{

  wpId: string

  projectId: string

  wpCode: string

  year: number

  readonly?: boolean

  sheetName?: string

  htmlData?: any

}>()



const emit = defineEmits<{

  (e: 'save'): void

  (e: 'completed'): void

  (e: 'jump-to-section', sheetName: string): void

}>()



const isLoading = ref(true)



const {

  allResponses,

  loadAll,

  hydrate,

  reload,

  blocked: saveBlocked,

  dataEpoch,

  saveImmediate,

  saveDebouncedText,

  flushPendingSave,

  saving: formSaving,

} = useD1FormData(toRef(props, 'wpId'), toRef(props, 'projectId'))

// 切换 sheet：等旧页面卸载时的保存落库后，若服务端数据已变（后台关联 / 推送写过）就换成最新再挂新页面，
// 免得新页面拿旧版本保存被 409（spec d1-formula-management-and-save-integrity-closure R3.2）
watch(() => props.sheetName, () => {
  void flushPendingSave().catch(() => undefined).then(() => reload({ onlyIfChanged: true }))
}, { flush: 'post' })

// ─── 公式推送提示条（SSE formula.pushed，做法同 E1 / K1：只提示，用户点了才载入）────────
const pushNotice = ref<{ count: number } | null>(null)
const pushReloading = ref(false)
const _pushSub = subscribeProjectEvent(props.projectId, 'formula.pushed', (data: any) => {
  if (!data || data.dry_run || !Array.isArray(data.wp_ids) || !data.wp_ids.includes(props.wpId)) return
  const items = (Array.isArray(data.changed_items) ? data.changed_items : [])
    .filter((id: unknown) => typeof id === 'string' && id.startsWith('D1-'))
  if (items.length) pushNotice.value = { count: items.length }
})

async function loadLatest(): Promise<void> {
  pushReloading.value = true
  try {
    if (await reload()) pushNotice.value = null
  } finally {
    pushReloading.value = false
  }
}



const procedure = useD1Procedure(allResponses, saveImmediate)



const review = useD1Review(

  allResponses,

  procedure.procedureProgress,

  procedure.canInputOverallConclusion,

  saveImmediate,

  computed(() => props.readonly ?? false),

)



const currentSheet = computed<string>(() => resolveD1SheetCode(props.sheetName || ''))

const relatedParties = computed<string[]>(() => {
  const raw = props.htmlData?.project_context?.related_parties
    ?? props.htmlData?.projectContext?.related_parties
  if (!Array.isArray(raw)) return []
  return raw
    .map((p: unknown) => {
      if (typeof p === 'string') return p
      if (p && typeof p === 'object') {
        const o = p as Record<string, unknown>
        return String(o.name ?? o.party_name ?? o.partyName ?? '')
      }
      return ''
    })
    .filter(Boolean)
})

const d1ReviewSection = computed(() => resolveD1ReviewSection(currentSheet.value))

/**
 * 试算平衡表应收票据**净额**（原值 1121 − 坏账准备 1231-01）：由 render 提供，
 * 供 D1-1 审定表 TB↔审定净值核对行做 seed 回退。
 *
 * 🔴 净额口径（不是原值）：源模板 `审定表D1-1` 的差异数 `E20=E18-E19`，E18 是
 * 「三、应收票据净值」小计 → 被比较的「试算平衡表数」必然是净额；`report_config`
 * 的 BS-005 在 soe_standalone 下公式亦为 `TB('1121')-TB('1231-01')`。取原值会让核对行
 * 显示一个恰好等于坏账准备的**假差异**（实测项目 0ec33ac9：1,162,288.03）。
 *
 * 主路径是 Tier A 公式 `D1-adj-tb-amount` 求值后 transient seed 到锚点；本值仅在
 * 该公式缺失/被停用时兜底，两者同口径。
 */
const tbNotesReceivableAmount = computed<number>(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext
  const v = Number(ctx?.tb_amount)
  return Number.isFinite(v) ? v : 0
})

/** 期初 TB 数（模板 E19）：render 未下发时为 null（区别于真实的 0）。 */
const tbNotesReceivableOpeningAmount = computed<number | null>(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext
  const raw = ctx?.tb_opening_amount
  if (raw === undefined || raw === null || raw === '') return null
  const v = Number(raw)
  return Number.isFinite(v) ? v : null
})

/** TB 核对行取数溯源：原值 / 坏账准备 / 净额，供审定表 tooltip 展示（可追溯口径）。 */
const tbNotesReceivableProvenance = computed<{
  gross: number; provision: number; net: number; hasProvision: boolean
}>(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext
  const num = (v: unknown): number => {
    const n = Number(v)
    return Number.isFinite(n) ? n : 0
  }
  const hasProvision = ctx?.tb_amount_gross !== undefined
  const gross = hasProvision ? num(ctx?.tb_amount_gross) : num(ctx?.tb_amount)
  return {
    gross,
    provision: num(ctx?.tb_provision_amount),
    net: num(ctx?.tb_amount),
    hasProvision,
  }
})

// 资产负债表日（render 提供）：供 D1-3 期后兑付取数窗口
const bsDate = computed<string>(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext
  return String(ctx?.bs_date ?? '')
})



const availableSheets = computed(() =>

  props.htmlData?.sheets ?? props.htmlData?.render_config?.sheets ?? [],

)



const KNOWN_HTML_SHEETS = new Set([

  'directory', 'D1', 'D1A',

  'D1-1', 'D1-2', 'D1-3', 'D1-4', 'D1-5', 'D1-6', 'D1-7', 'D1-8', 'D1-9',

  'D1-10', 'D1-11', 'D1-12', 'D1-13', 'D1-14', 'D1-15', 'D1-16',

  '附注上市', '附注国企',

])



const KNOWN_ONLYOFFICE_SHEETS = new Set(['analysis-hint'])



const useOnlyOfficeFallback = computed(() => {

  const sheet = currentSheet.value

  if (!sheet) return !!props.sheetName

  return KNOWN_ONLYOFFICE_SHEETS.has(sheet)

})



const showModeToolbar = computed(() =>

  KNOWN_HTML_SHEETS.has(currentSheet.value) && !useOnlyOfficeFallback.value
  && currentSheet.value !== 'directory' && currentSheet.value !== 'D1' && currentSheet.value !== 'skip',

)



const dualMode = useD1EntryDualMode({

  wpId: toRef(props, 'wpId'),

  currentSheet,

  availableSheets,

  reloadAllResponses: () => loadAll(),

})



const ooSheetName = computed(() =>

  resolveD1SheetLabel(currentSheet.value, availableSheets.value)

    || props.sheetName

    || 'D1-1',

)



// ─── G5-1 D1-3 canary：useWorkpaperSyncBridge + store-projection flush ───────
//
// 🔴 只覆盖 D1-3「按客户明细」（manifest entry 的 managed sheet = d13-managed）。
// flushHtml 必须先 flushPendingSave，再 readStoreProjection：HTML debounce 未落库时
// 服务端投影仍是旧 store（与 D2 缺陷 A 同型）。不在前端重造 15 列→stable-key 映射
// （Requirement 6.1）；overlay 脚手架由服务端 store-projection 叠加。

const D1_SYNC_ENTRY_ID = 'xlsx/gt-d1-notes-receivable'

const D1_MANAGED_SHEET_KEY = 'd13-managed'

const isD1DetailSheet = computed(() => currentSheet.value === 'D1-3')

const isReadonly = computed(() => props.readonly ?? false)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })

const syncSwitching = ref(false)

/** 统一宿主实例 —— 切回结构化视图前用它 forceSave()（内部走 room forcesave）。 */
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)

const syncEntryId = ref(D1_SYNC_ENTRY_ID)

const syncSheetKey = ref(D1_MANAGED_SHEET_KEY)

const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  // 谓词：capability 从 source-backed manifest 现算，禁止宿主内联字面量
  capability: capabilityForEntry(D1_SYNC_ENTRY_ID),
  flushHtml: async () => {
    // 必须等写入落库（含各页私有防抖，经 pendingWrites 屏障）；失败抛出 ⇒ 桥保持结构化视图
    await flushPendingSave()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: D1_SYNC_ENTRY_ID,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: D1_MANAGED_SHEET_KEY,
    }
  },
  reloadHtml: async (_minimumRevision: number) => {
    await loadAll()
  },
})

/** 避免 `:descriptor="syncBridge.descriptor.value"` 丢失对 ref 的追踪 */
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)

/**
 * entry 级「跨 sheet 直写 store 必须让路」信号（需求 5.7 · P17 第三写入方定序）。
 *
 * 🔴 **为什么不能用 `renderMode`**：`renderMode` 是**当前显示 sheet** 的模式。
 * D1-3 走 `syncBridge`、其余 sheet 走 `dualMode`，两者是**两个独立的 mode 源**
 * ⇒ 在 D1-3 切到「在线编辑」（`syncBridge.mode='oo'`）后导航到 D1-16，
 * `renderMode` 读的是 `dualMode.mode`（仍为 `html`）⇒ D1-16 的 HTML 表单会正常渲染，
 * **而 D1-3 的 OO 会话还开着**。这正是 P17 要堵的分叉窗口 ——
 * 此时 D1-16 的「同步到D1-4」若直写 `D1-bd-portfolio-rows`，
 * 就与已 materialize 的产物分叉。
 *
 * 口径与工具栏 `syncBusy` 一致（`mode==='oo'` ∪ 在途），不另造判断源。
 */
const crossSheetWriteBlocked = computed(
  () =>
    syncBridge.mode.value === 'oo'
    || syncSwitching.value
    || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(syncBridge.state.value)),
)

/** 切换中或桥处于在途状态时禁用工具栏（供模板 disabled 门控）。 */
const syncBusy = computed(
  () =>
    syncSwitching.value
    || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(syncBridge.state.value)),
)



// renderMode / 切换：D1-3 走 syncBridge，其余 sheet 沿用 useD1EntryDualMode。
const renderMode = computed({

  get: (): D1RenderMode =>
    isD1DetailSheet.value
      ? (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html')
      : dualMode.mode.value,

  set: (v: D1RenderMode) => {
    if (isD1DetailSheet.value) void switchRenderMode(v)
    else void dualMode.switchMode(v)
  },

})



const renderModeOptions = computed(() => [

  { label: '结构化视图', value: 'html' as const },

  {

    label: '在线编辑',

    value: 'onlyoffice' as const,

    disabled: isD1DetailSheet.value ? isReadonly.value : !dualMode.ooAvailable.value,

  },

])



async function switchRenderMode(target: D1RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isD1DetailSheet.value) return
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
      // 回写已完成但自动 reload 未跑完时，点结构化视图应主动 reload（§9.6）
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



const crossSheet = useD1CrossSheet({ allResponses })

useD1EventBus(allResponses, saveDebouncedText)



// ─── 全局勾稽告警（跨 sheet 聚合）─────────────────────────────────────────
function fmtYuan(v: number): string {
  return v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
const globalAlerts = computed<Array<{ type: 'warning' | 'info' | 'success'; text: string }>>(() => {
  const alerts: Array<{ type: 'warning' | 'info' | 'success'; text: string }> = []
  const sheet = currentSheet.value
  // ① ECL 模型应计提 vs D1-4 坏账准备审定：差异>1 元提示（ECL/坏账 tab 内已自处理，排除避重复）
  if (sheet !== 'D1-15' && sheet !== 'D1-4') {
    const should = crossSheet.eclShouldProvision.value
    const diff = crossSheet.eclVsBadDebtDiff.value
    if (should > 0 && Math.abs(diff) > 1) {
      alerts.push({
        type: 'warning',
        text: `ECL 勾稽差异：D1-15 模型应计提减值 ${fmtYuan(should)} 元 与 D1-4 坏账准备审定合计 ${fmtYuan(crossSheet.badDebtTotalAudited.value)} 元 相差 ${fmtYuan(diff)} 元，请核对减值计提口径。`,
      })
    }
  }
  // ② D1-8 已贴现未终止确认票据：需表外披露 / 与 D5 应收款项融资勾稽（D1-8 tab 内已自处理，排除）
  if (sheet !== 'D1-8') {
    const disc = crossSheet.discountNotDerecognizedTotal.value
    if (disc > 0) {
      alerts.push({
        type: 'info',
        text: `D1-8 已贴现尚未终止确认票据 ${fmtYuan(disc)} 元：仍应列示应收票据并作表外披露，请与 D5 应收款项融资／附注质押担保勾稽。`,
      })
    }
  }
  return alerts
})

const wpIdRef = toRef(props, 'wpId')

const projectIdRef = toRef(props, 'projectId')



// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

// 各页唯一的写入口（保存成功后触发版本快照）
provide(D1_PERSISTENCE_KEY, {
  save: async (items) => {
    const ok = await saveImmediate(items)
    if (ok) scheduleAutoSnapshot()
    return ok
  },
  saveDebounced: saveDebouncedText,
})

const { getThreadDot, getRowDot } = useD1ReviewThreads(wpIdRef)
provide('d1GetThreadDot', getThreadDot)
provide('d1GetRowDot', getRowDot)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

useWorkpaperEntryInjections({
  onJumpToSection: (sheetLabel) => emit('jump-to-section', sheetLabel),
  // 导入 / 版本回滚后台已整体改写数据：换成最新数据并重挂页面（只在挂载时读数据的页面才会刷新，
  // 版本号也随之更新 —— 否则下一次保存会因版本过期被拒）
  reloadFn: async () => { await reload() },
})

const _d1TbSourceCodes = computed(() => pickDTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _d1TbSourceCodes)

provide('d1SuppressLocalOo', true)

provide('d1CrossSheet', crossSheet)

provide('d1VersionTrailRef', versionTrailRef)

provide('d1OpenVersionHistory', openVersionHistory)

// 显示偏好收敛到单一真源（useDisplayPrefsStore），不再提供硬编码闭包。
// 过渡期同时保留字符串 key，值改为真 store，使未迁移 tab 立即获得正确单位/字号/负数行为。
// DisplayPrefs_Key 由 Runtime Boundary 统一 provide；保留字符串 key 供未迁移子 tab 使用。
const displayPrefs = useDisplayPrefsStore()
provide('displayPrefs', displayPrefs)



async function selfLoad(): Promise<void> {

  if (props.htmlData?.responses_snapshot) {

    // 以 Map 键为权威 item_id 注入；快照里库中已有的行带 version，作保存的 if_match 基线
    hydrate(props.htmlData.responses_snapshot)

    isLoading.value = false

    return

  }

  try {

    await loadAll()

  } catch (err) {

    console.warn('[GtD1NotesReceivable] selfLoad failed:', err)

  } finally {

    isLoading.value = false

  }

}



onMounted(() => { void selfLoad() })



onBeforeUnmount(() => {

  void flushPendingSave().catch(() => undefined)
  _pushSub.close()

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
const d1NEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D1_SYNC_ENTRY_ID,
})

</script>



<style scoped>

.d1-notes-receivable {

  padding: 16px;

  max-width: 1400px;

  margin: 0 auto;

  min-height: 100%;

  display: flex;

  flex-direction: column;

}

.d1-notes-receivable.is-readonly {

  pointer-events: auto;

}

.d1-mode-toolbar {

  display: flex;

  align-items: center;

  gap: 12px;

  margin-bottom: 12px;

}

.d1-save-blocked {

  margin-bottom: 12px;

}

.d1-tab-body {

  display: flex;

  flex-direction: column;

  flex: 1;

}

.d1-global-alerts {

  display: flex;

  flex-direction: column;

  gap: 8px;

  margin-bottom: 12px;

}

.loading-container {

  padding: 24px 0;

}

.d1-fallback-sheet {

  display: flex;

  flex-direction: column;

  min-height: calc(100vh - 280px);

}

.d1-fallback-sheet :deep(.gt-onlyoffice-sheet) {

  flex: 1;

  min-height: calc(100vh - 340px);

}

.amount-negative {

  color: #f56c6c;

}

</style>

