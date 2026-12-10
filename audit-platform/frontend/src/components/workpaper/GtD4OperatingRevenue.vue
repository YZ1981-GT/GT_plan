<template>
  <div class="d4-operating-revenue">
    <!-- 加载状态 -->
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <!-- 根据外层 GtWpRenderer 传入的 sheetName 分发到对应子组件 -->
    <template v-else>
      <el-alert v-if="pushNotice.notice.value" :type="pushNotice.notice.value.kind === 'conflict' ? 'error' : 'info'"
        :closable="pushNotice.notice.value.kind !== 'conflict'" show-icon class="d4-push-notice"
        data-testid="d4-push-notice" @close="pushNotice.dismiss()"
        :title="pushNotice.notice.value.kind === 'conflict'
          ? `本底稿 ${pushNotice.notice.value.itemIds.length} 项数据已被后台或他人更新，刚才的修改没保存`
          : `后台已更新本底稿 ${pushNotice.notice.value.itemIds.length} 项数据（调整分录带入 / 明细跟随序时账）`">
        <el-button size="small" type="primary" link :loading="pushNotice.reloading.value"
          @click="pushNotice.loadLatest()">载入最新数据</el-button>
      </el-alert>
      <div v-if="showModeToolbar && !isD4DedicatedSyncSheet" class="d4-mode-toolbar">
        <el-segmented v-if="d4OEntrySync.presentation.value.showModeSwitch" v-model="renderMode" :options="renderModeOptions" size="small" :disabled="isD4DetailSheet && syncBusy" />
        <el-tag v-if="isLegacyOoBlocked" size="small" type="info" title="本表尚未接入双向同步，在线编辑的改动无法回写到结构化数据，故暂不开放，以免数据丢失">
          本表暂不支持在线编辑
        </el-tag>
        <el-tag v-else-if="!isD4DetailSheet && !isD4DedicatedSyncSheet && !dualMode.ooAvailable.value" size="small" type="warning">OO不可用</el-tag>
        <GtEntrySyncCapabilityNotice v-if="!isD4DedicatedSyncSheet" entry-id="xlsx/gt-d4-operating-revenue" />
      </div>

      <!-- D4-2 由外层统一桥接；D4-5 与 IPO/舞弊子表由自身组件管理双向模式。
           🔴 必须包在带**确定高度**的 `.oo-container` 里：宿主 `WorkpaperSyncEditorHost`
           的 `.wp-sync-editor-host` 是 `height:100%` + flex 列，父级高度为 auto 时它只能
           退到自己的 `min-height` 兜底，编辑区被压成一条，OnlyOffice 里什么都看不清
           （用户实测截图）。D4 那 28 个子 tab 全都有这个容器，只有这里漏了。 -->
      <div v-if="renderMode === 'onlyoffice' && isD4DetailSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
      </div>

      <!-- legacy 单向通道：仅限无结构化 store 载荷的表（D4 目录 / D4A、D4-22A 程序表 /
           D4-31T 访谈示例）「看原册」之用。有 store 载荷但未接双向桥的表由
           `isLegacyOoBlocked` 挡在外面，绝不放进本分支（否则 OO 侧改动静默丢失）。 -->
      <GtOnlyOfficeSheet
        v-else-if="renderMode === 'onlyoffice' && !isD4DedicatedSyncSheet && !isLegacyOoBlocked"
        :key="ooSheetName"
        :wp-id="props.wpId"
        :sheet-name="ooSheetName"
        :project-id="props.projectId"
        :readonly="businessReadonly"
        @fallback="onOoFallback"
      />

      <!-- epoch：载入最新数据后各页重新从数据读一次 -->
      <div v-else :key="pushNotice.epoch.value" class="d4-tab-body">
      <!-- D4 主sheet (fallback) -->
      <D4TabIndex
        v-if="currentSheet === 'D4' || currentSheet === 'skip'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
        :ipo-group-visible="crossSheet.ipoGroupVisible.value"
        :has-export-business="crossSheet.hasExportBusiness.value"
        :available-sheets="availableSheets"
      />
      <!-- 程序表 D4A -->
      <D4TabProcedure
        v-else-if="currentSheet === 'D4A' || currentSheet === '应收口径'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :html-data="props.htmlData"
        :is-readonly="isReadonly"
      />
      <!-- D4-1 审定表 -->
      <D4TabAdjudication ref="d4AdjRef" v-else-if="currentSheet === 'D4-1'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" :html-data="props.htmlData" />
      <!-- D4-2 主营明细 -->
      <D4TabRevenueDetail v-else-if="currentSheet === 'D4-2'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-3 其他明细 -->
      <D4TabOtherRevenue v-else-if="currentSheet === 'D4-3'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-4 调整分录 -->
      <D4TabAdjustment v-else-if="currentSheet === 'D4-4'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-5 政策检查 -->
      <D4TabPolicyCheck v-else-if="currentSheet === 'D4-5'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-6 ~ D4-11 分析程序 -->
      <D4TabIndicator v-else-if="currentSheet === 'D4-6'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" :html-data="props.htmlData" />
      <D4TabMarginMonthly v-else-if="currentSheet === 'D4-7'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" :html-data="props.htmlData" />
      <D4TabProductMargin v-else-if="currentSheet === 'D4-8'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabCustomerStructure v-else-if="currentSheet === 'D4-9'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabCustomerPrice v-else-if="currentSheet === 'D4-10'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabProductPrice v-else-if="currentSheet === 'D4-11'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-12 ~ D4-20 检查程序 -->
      <D4TabContract v-else-if="currentSheet === 'D4-12'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabErpCheck v-else-if="currentSheet === 'D4-13'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabVoucherCheck v-else-if="currentSheet === 'D4-14'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabCompleteness v-else-if="currentSheet === 'D4-15'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabExport v-else-if="currentSheet === 'D4-16'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabCutoffForward v-else-if="currentSheet === 'D4-17'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabCutoffBackward v-else-if="currentSheet === 'D4-18'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabDiscount v-else-if="currentSheet === 'D4-19'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabReturn v-else-if="currentSheet === 'D4-20'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-21 关联方 -->
      <D4TabRelatedPrice v-else-if="currentSheet === 'D4-21'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-22 ~ D4-32 IPO/舞弊 -->
      <D4TabIpoProcedure
        v-else-if="currentSheet === 'D4-22A'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <D4TabIpoIndicator v-else-if="currentSheet === 'D4-22'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabInvoiceCompare v-else-if="currentSheet === 'D4-23'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabThirdParty v-else-if="currentSheet === 'D4-24'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabDealer v-else-if="currentSheet === 'D4-25'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabOverseas v-else-if="currentSheet === 'D4-26'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabUndisclosedRp v-else-if="currentSheet === 'D4-27'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabCustomerChecklist v-else-if="currentSheet === 'D4-28'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabCustomerDetail v-else-if="currentSheet === 'D4-29'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabInterviewSummary v-else-if="currentSheet === 'D4-30'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabInterviewDetail v-else-if="currentSheet === 'D4-31'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabInterviewTemplate v-else-if="currentSheet === 'D4-31T'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabFundFlow v-else-if="currentSheet === 'D4-32'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- D4-33 ~ D4-36 其他收入 -->
      <D4TabOtherMargin v-else-if="currentSheet === 'D4-33'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabOtherContract v-else-if="currentSheet === 'D4-34'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabOtherCheck v-else-if="currentSheet === 'D4-35'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <D4TabOtherCutoff v-else-if="currentSheet === 'D4-36'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" />
      <!-- 附注（上市/国企） -->
      <D4TabDisclosureListed v-else-if="currentSheet === '附注上市'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" :html-data="props.htmlData" :applicable-standards="applicableStandards" />
      <D4TabDisclosureSoe v-else-if="currentSheet === '附注国企'" :wp-id="props.wpId" :project-id="props.projectId" :all-responses="allResponses" :is-readonly="isReadonly" :html-data="props.htmlData" :applicable-standards="applicableStandards" />
      <!-- Fallback: 未匹配的 sheetName 默认显示目录 -->
      <D4TabIndex
        v-else
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
        :ipo-group-visible="crossSheet.ipoGroupVisible.value"
        :has-export-business="crossSheet.hasExportBusiness.value"
        :available-sheets="availableSheets"
      />
      </div>
    </template>

    <GtWpReviewRail
      v-if="!isLoading && renderMode !== 'onlyoffice'"
      :section-id="d4ReviewSection.id"
      :section-label="d4ReviewSection.label"
    />
    <!-- 复核对话与版本链 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
  </div>
</template>

<script setup lang="ts">
/**
 * GtD4OperatingRevenue.vue — D4 营业收入底稿主入口
 *
 * 由外层 GtWpRenderer 的 sheet 目录行控制当前显示的 sheet。
 * 组件接收 sheetName prop，按 v-if 分发到对应子组件。
 * 不再使用内部 el-tabs（避免双层 Tab 问题）。
 *
 * 科目覆盖：6001 主营业务收入 + 6051 其他业务收入（损益类/贷方科目）
 * IPO/舞弊组可见性由 business_category 字段控制。
 * selfLoad: 当 htmlData 为 null 时自行调 render-config 加载数据。
 */
import { ref, computed, onMounted, onBeforeUnmount, provide, toRef, inject, defineAsyncComponent, watch } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useD4FormData, type ChecklistResponse } from './composables/useD4FormData'
import { useLinkagePushNotice } from './composables/useLinkagePushNotice'
import { useD4ImportExport, type D4ImportableSheet } from './composables/useD4ImportExport'
// 注：D4_MAIN_REVENUE_STANDARD / D4_OTHER_REVENUE_STANDARD 原仅用于已移除的
//     handleD4Writeback 孤儿监听器（spec tb-writeback-explicit-publish-gate Task 17 批C），一并移除 import。
import { useD4CrossSheet } from './composables/useD4CrossSheet'
import { useD4PriceWriteback } from './composables/useD4PriceWriteback'
import { resolveCycleReviewSection } from './composables/cycleReviewSectionMap'
import GtWpReviewRail from './GtWpReviewRail.vue'
import { useWorkpaperEntryInjections } from './composables/useWorkpaperEntryInjections'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useD4ReviewThreads } from './composables/useD4ReviewThreads'
import { useD4EntryDualMode, type D4RenderMode } from './composables/useD4EntryDualMode'
import { isD4LegacyOoBlocked } from './composables/d4Constants'
import { isSkipWorkpaperSheet } from './composables/workpaperSkipSheets'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import GtOnlyOfficeSheet from './GtOnlyOfficeSheet.vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
// G5-1 Phase 5 D4 canary：D4-2 明细走统一双向路径（descriptor → WorkpaperSyncEditorHost）；
// 其余 40+ sheet 仍走 useD4EntryDualMode。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { pendingWriteBarrierActive } from './sync/pendingWrites'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'

// ─── Lazy-loaded child components ────────────────────────────────────────────

// Core
import D4TabIndex from './d4/core/D4TabIndex.vue'
import D4TabProcedure from './d4/core/D4TabProcedure.vue'
const D4TabAdjudication = defineAsyncComponent(() => import('./d4/core/D4TabAdjudication.vue'))
const D4TabRevenueDetail = defineAsyncComponent(() => import('./d4/core/D4TabRevenueDetail.vue'))
const D4TabOtherRevenue = defineAsyncComponent(() => import('./d4/core/D4TabOtherRevenue.vue'))
const D4TabAdjustment = defineAsyncComponent(() => import('./d4/core/D4TabAdjustment.vue'))
const D4TabDisclosureListed = defineAsyncComponent(() => import('./d4/core/D4TabDisclosureListed.vue'))
const D4TabDisclosureSoe = defineAsyncComponent(() => import('./d4/core/D4TabDisclosureSoe.vue'))

// Policy
const D4TabPolicyCheck = defineAsyncComponent(() => import('./d4/policy/D4TabPolicyCheck.vue'))

// Analysis
const D4TabIndicator = defineAsyncComponent(() => import('./d4/analysis/D4TabIndicator.vue'))
const D4TabMarginMonthly = defineAsyncComponent(() => import('./d4/analysis/D4TabMarginMonthly.vue'))
const D4TabProductMargin = defineAsyncComponent(() => import('./d4/analysis/D4TabProductMargin.vue'))
const D4TabCustomerStructure = defineAsyncComponent(() => import('./d4/analysis/D4TabCustomerStructure.vue'))
const D4TabCustomerPrice = defineAsyncComponent(() => import('./d4/analysis/D4TabCustomerPrice.vue'))
const D4TabProductPrice = defineAsyncComponent(() => import('./d4/analysis/D4TabProductPrice.vue'))

// Inspection
const D4TabContract = defineAsyncComponent(() => import('./d4/inspection/D4TabContract.vue'))
const D4TabErpCheck = defineAsyncComponent(() => import('./d4/inspection/D4TabErpCheck.vue'))
const D4TabVoucherCheck = defineAsyncComponent(() => import('./d4/inspection/D4TabVoucherCheck.vue'))
const D4TabCompleteness = defineAsyncComponent(() => import('./d4/inspection/D4TabCompleteness.vue'))
const D4TabExport = defineAsyncComponent(() => import('./d4/inspection/D4TabExport.vue'))
const D4TabCutoffForward = defineAsyncComponent(() => import('./d4/inspection/D4TabCutoffForward.vue'))
const D4TabCutoffBackward = defineAsyncComponent(() => import('./d4/inspection/D4TabCutoffBackward.vue'))
const D4TabDiscount = defineAsyncComponent(() => import('./d4/inspection/D4TabDiscount.vue'))
const D4TabReturn = defineAsyncComponent(() => import('./d4/inspection/D4TabReturn.vue'))

// Related
const D4TabRelatedPrice = defineAsyncComponent(() => import('./d4/related/D4TabRelatedPrice.vue'))

// IPO
const D4TabIpoProcedure = defineAsyncComponent(() => import('./d4/ipo/D4TabIpoProcedure.vue'))
const D4TabIpoIndicator = defineAsyncComponent(() => import('./d4/ipo/D4TabIpoIndicator.vue'))
const D4TabInvoiceCompare = defineAsyncComponent(() => import('./d4/ipo/D4TabInvoiceCompare.vue'))
const D4TabThirdParty = defineAsyncComponent(() => import('./d4/ipo/D4TabThirdParty.vue'))
const D4TabDealer = defineAsyncComponent(() => import('./d4/ipo/D4TabDealer.vue'))
const D4TabOverseas = defineAsyncComponent(() => import('./d4/ipo/D4TabOverseas.vue'))
const D4TabUndisclosedRp = defineAsyncComponent(() => import('./d4/ipo/D4TabUndisclosedRp.vue'))
const D4TabCustomerChecklist = defineAsyncComponent(() => import('./d4/ipo/D4TabCustomerChecklist.vue'))
const D4TabCustomerDetail = defineAsyncComponent(() => import('./d4/ipo/D4TabCustomerDetail.vue'))
const D4TabInterviewSummary = defineAsyncComponent(() => import('./d4/ipo/D4TabInterviewSummary.vue'))
const D4TabInterviewDetail = defineAsyncComponent(() => import('./d4/ipo/D4TabInterviewDetail.vue'))
const D4TabInterviewTemplate = defineAsyncComponent(() => import('./d4/ipo/D4TabInterviewTemplate.vue'))
const D4TabFundFlow = defineAsyncComponent(() => import('./d4/ipo/D4TabFundFlow.vue'))

// Other
const D4TabOtherMargin = defineAsyncComponent(() => import('./d4/other/D4TabOtherMargin.vue'))
const D4TabOtherContract = defineAsyncComponent(() => import('./d4/other/D4TabOtherContract.vue'))
const D4TabOtherCheck = defineAsyncComponent(() => import('./d4/other/D4TabOtherCheck.vue'))
const D4TabOtherCutoff = defineAsyncComponent(() => import('./d4/other/D4TabOtherCutoff.vue'))

// ─── Props / Emits ───────────────────────────────────────────────────────────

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

// ─── Composables ─────────────────────────────────────────────────────────────

const businessReadonly = computed(() => !!props.readonly)
const isReadonly = computed(() => businessReadonly.value || pendingWriteBarrierActive.value)

/**
 * 适用准则：htmlData > runtime context（scaffold 从 render-config 顶层注入）。
 * 🔴 setup 顶层调用（内部 `inject`）。
 */
const applicableStandards = useHostApplicableStandards({
  htmlData: () => props.htmlData,
})

const formData = useD4FormData({
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
})
const { flushPendingSave } = formData

// 后台更新本底稿（formula.pushed：公式中枢关联 / 已审批调整带入 / D4-2 跟随序时账）与保存版本冲突：提示 + 只重载被改的条目
// （spec d3-d4-formula-hub-linkage R6；与 D2 / D3 同一套 useLinkagePushNotice）
const pushNotice = useLinkagePushNotice({
  projectId: toRef(props, 'projectId'), wpId: toRef(props, 'wpId'), itemPrefix: 'D4-',
  reloadItems: (ids) => formData.reloadItems(ids), discard: (id) => formData.cancelPendingSave(id),
})
watch(formData.conflictItems, (ids) => {
  if (!ids.length) return
  pushNotice.markConflict(ids)
  formData.conflictItems.value = []
})
onBeforeUnmount(() => pushNotice.close())
provide('d4SaveItems', async (items: ChecklistResponse[]) => {
  await formData.saveBatch(items.map(item => ({
    itemId: item.item_id,
    data: { conclusion: item.conclusion ?? null, remark: item.remark ?? null },
  })))
})

// 直接传 Ref<Map>，禁止 computed(() => map.value) —— 否则子表 watch remark 丢响应，
// OO→HTML 镜像后的新行（如 GTROW）不会进 D4TabRevenueDetail DOM。
const allResponses = formData.allResponses

const crossSheet = useD4CrossSheet({
  allResponses: formData.allResponses,
  projectContext: formData.projectContext,
})

// 🔴 价格分析 / 审定表派生联动：子表 inject('d4CrossSheet')；无 provide 则导入按钮永久「上游未就绪」。
provide('d4CrossSheet', crossSheet)

// 科目映射码注入：凭证检查子组件通过 inject 取到后用于挂凭前缀匹配
import { pickDTbSourceCodes } from './composables/dCycleAccountScope'
const _d4TbSourceCodes = computed(() => pickDTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _d4TbSourceCodes)

// 🔴 方案 C 接收端必须挂在宿主生命周期内，否则 d4:price-abnormal 又成「发了无人听」。
useD4PriceWriteback({
  allResponses: formData.allResponses,
  onPersist: (item) => {
    window.dispatchEvent(new CustomEvent('d4:save-items', { detail: { items: [item] } }))
  },
})

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供，不再本地重复接线 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

// ─── State ───────────────────────────────────────────────────────────────────

const isLoading = ref(true)
const d4AdjRef = ref<any>(null)

/**
 * 当前激活的 sheet（由外层 GtWpRenderer 通过 sheetName prop 控制）。
 * GtWpRenderer 传入的是完整 sheet_name（如"营业收入审定表D4-1"），
 * 需要提取末尾的编码部分（D4-1）来匹配子组件。
 */
const currentSheet = computed(() => {
  const name = props.sheetName || 'D4'
  if (isSkipWorkpaperSheet(name)) return 'skip'
  if (name.includes('访谈记录与核对')) return 'D4-31T'
  // 提取末尾的D4编码（D4/D4A/D4-1/D4-22A等格式）
  const match = name.match(/D4(?:-\d+)?[A-Z]?$|D4$|D0-5$/)
  if (match) return match[0]
  // 附注特殊匹配
  if (name.includes('上市')) return '附注上市'
  if (name.includes('国企') || name.includes('国有')) return '附注国企'
  return name
})

const d4ReviewSection = computed(() => resolveCycleReviewSection('D4', currentSheet.value))

const availableSheets = computed(() =>
  props.htmlData?.sheets ?? props.htmlData?.render_config?.sheets ?? [],
)

const wpIdRefForReview = toRef(props, 'wpId')

const { getThreadDot, getRowDot } = useD4ReviewThreads(wpIdRefForReview)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)
provide('d4VersionTrailRef', versionTrailRef)
provide('d4OpenVersionHistory', openVersionHistory)

// ─── 审计年度：供子表取数（序时账导入/附注TB刷新）统一使用，避免硬编码"当前年-1" ───
const d4AuditYear = computed<number | null>(() => {
  if (props.year && props.year > 0) return props.year
  const end = formData.projectContext.value?.audit_period_end
  if (end) {
    const y = parseInt(String(end).slice(0, 4), 10)
    if (y > 0) return y
  }
  return null
})
provide('d4AuditYear', d4AuditYear)

// 子 Tab 导入 xlsx 成功后主动重载 allResponses（否则界面停留在旧值）。
// selfLoad → formData.loadAll() 刷新 formData.allResponses（子表 watch 的同一 Map 引用）。
provide('reloadWorkpaperData', selfLoad)

useWorkpaperEntryInjections({
  onJumpToSection: (sheetLabel) => emit('jump-to-section', sheetLabel),
  reloadFn: () => formData.loadAll(),
})

const KNOWN_HTML_SHEETS = new Set([
  'D4', 'D4A', 'D4-1', 'D4-2', 'D4-3', 'D4-4', 'D4-5', 'D4-6', 'D4-7', 'D4-8', 'D4-9', 'D4-10', 'D4-11',
  'D4-12', 'D4-13', 'D4-14', 'D4-15', 'D4-16', 'D4-17', 'D4-18', 'D4-19', 'D4-20', 'D4-21',
  'D4-22A', 'D4-22', 'D4-23', 'D4-24', 'D4-25', 'D4-26', 'D4-27', 'D4-28', 'D4-29', 'D4-30', 'D4-31', 'D4-31T', 'D4-32',
  'D4-33', 'D4-34', 'D4-35', 'D4-36', '附注上市', '附注国企',
])

const showModeToolbar = computed(() =>
  currentSheet.value !== 'skip'
  && currentSheet.value !== 'D4'
  && currentSheet.value !== 'D4-5' // D4-5 政策检查：tab 内自管 dualMode / sync host
  && KNOWN_HTML_SHEETS.has(currentSheet.value),
)

const dualMode = useD4EntryDualMode({
  wpId: toRef(props, 'wpId'),
  currentSheet,
  availableSheets,
  reloadAllResponses: () => formData.loadAll(),
})

const ooSheetName = computed(() =>
  dualMode.resolveOoSheetName() || props.sheetName || 'D4-1',
)

// ─── G5-1 D4-2/D4-3 canary：useWorkpaperSyncBridge + store-projection flush ────────
// 🔴 本 map 驱动**宿主自身**的 syncBridge（isD4DetailSheet 分支）。仅 D4-2/D4-3 真正走这条
//    宿主桥。D4-6/7/30/31/32 虽在此列，但它们同时在下方 isD4DedicatedSyncSheet 里 ——
//    dedicated 分支使 renderMode 恒 'html'、宿主工具栏与宿主桥都不渲染，故这几条是**死配置**
//    （由各自子组件自管桥消费 sheetKey），保留仅因删除需连带核对 syncSheetKey 兜底默认值，
//    无可见 bug。新增自管 sheet 时**不应**再往本 map 加键，直接进 isD4DedicatedSyncSheet 即可。
const D4_SYNC_ENTRY_ID = 'xlsx/gt-d4-operating-revenue'
const D4_SHEET_KEY_BY_CODE: Record<string, string> = {
  'D4-2': 'd42-managed',
  'D4-3': 'd43-managed',
  'D4-6': 'd46-managed',
  'D4-7': 'd47-managed',
  'D4-30': 'd4-30-managed',
  'D4-31': 'd4-31-managed',
  'D4-32': 'd4-32-managed',
}
const isD4DetailSheet = computed(() => currentSheet.value != null && currentSheet.value in D4_SHEET_KEY_BY_CODE)
// 🔴 自管双模式的 sheet：由**子组件自身**接 useWorkpaperSyncBridge + WorkpaperSyncEditorHost
//    管理「表格视图 ↔ 在线编辑」。宿主对它们**不得**再渲染自己的 legacy 模式切换器 ——
//    否则页面上出现两个模式切换器叠加，用户点到宿主那个会走 legacy `GtOnlyOfficeSheet`
//    （整册、不定位到目标 sheet、且「两侧数据未互通」），而真正的双向同步桥被埋在下面。
//    D4-25/26/27/28（IPO 检查表，d4-ipo-checklist-dual-mode-writeback-and-formula）此前
//    漏登记，实测出现双切换器 + 误入 legacy 路径。
//    D4-15/16（检查表，d4-inspection-writeback-formula-io B2）同理接子组件 sync bridge，
//    必须一并登记 —— 否则宿主对它们仍渲染 legacy 通知（「两侧数据未互通」）+ legacy dualMode。
//    D4-1（审定表，d4-1-adjudication-bidirectional-writeback-and-formula-io Task 7）改造为
//    子组件自管 sync bridge（sheetKey=d41-managed，同 entry gt-d4-operating-revenue），
//    必须登记为 dedicated —— 否则宿主对它叠加 legacy 双切换器（点到宿主那个走整册
//    GtOnlyOfficeSheet「两侧数据未互通」），真正的双向同步桥被埋在下面。
//    D4-21/22/23/24（关联方/IPO 检查表，d4-21-24 spec）后端契约 d421~d424-managed 早已就绪，
//    但前端此前仍是 legacy GtOnlyOfficeSheet（inventory 记的「半接入」）。批次A 迁到子组件自管
//    sync bridge，必须一并登记为 dedicated。
//    D4-9（重要客户结构分析，d4-9-customer-structure-bidirectional-writeback）改造为子组件
//    自管 sync bridge（**共享** entry xlsx/gt-d4-operating-revenue，sheetKey=d49-managed，
//    与 D4-1 同架构、不建独立 entry；早期设计曾拟独立 entry xlsx/gt-d4-customer-structure，
//    实现阶段并入共享 entry，见 D4TabCustomerStructure.vue 的 D4_9_ENTRY），
//    必须登记为 dedicated —— 否则宿主对它叠加 legacy 双切换器 + 走整册 GtOnlyOfficeSheet。
const isD4DedicatedSyncSheet = computed(() =>
  ['D4-1', 'D4-4', 'D4-5', 'D4-6', 'D4-7', 'D4-8', 'D4-9', 'D4-10', 'D4-11', 'D4-12', 'D4-13', 'D4-14', 'D4-15', 'D4-16', 'D4-17', 'D4-18', 'D4-19', 'D4-20', 'D4-21', 'D4-22', 'D4-23', 'D4-24', 'D4-25', 'D4-26', 'D4-27', 'D4-28', 'D4-29', 'D4-30', 'D4-31', 'D4-32', 'D4-33', 'D4-34', 'D4-35', 'D4-36'].includes(
    currentSheet.value || '',
  ),
)
// 🔴 legacy OnlyOffice 通道**禁入**判定（名单与判据的单一真源在 `d4Constants.ts`）。
//    含义：本表有结构化 store 载荷但尚未接双向同步桥 ⇒ 连 legacy 假桥也不给，避免 OO 侧
//    改动静默丢失。原模板里的 `currentSheet !== 'D4-5'` 单点特判已收敛进该名单。
const isLegacyOoBlocked = computed(() => isD4LegacyOoBlocked(currentSheet.value))

const syncSwitching = ref(false)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(D4_SYNC_ENTRY_ID)
const syncSheetKey = computed(() => D4_SHEET_KEY_BY_CODE[currentSheet.value] || 'd42-managed')
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(D4_SYNC_ENTRY_ID),
  flushHtml: async () => {
    await flushPendingSave()
    const sheetKey = D4_SHEET_KEY_BY_CODE[currentSheet.value] || 'd42-managed'
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: D4_SYNC_ENTRY_ID,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey,
    }
  },
  reloadHtml: async (_minimumRevision: number) => {
    await formData.loadAll()
  },
})
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
const syncBusy = computed(
  () =>
    syncSwitching.value
    || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(syncBridge.state.value)),
)

// renderMode / 切换：D4-2 走 syncBridge，其余 sheet 沿用 useD4EntryDualMode。
//
// 🔴 dedicated sync sheet（D4-25/26/27/28/29… 由子组件自管 sync 双模式）**绝不**参与宿主
//    的 legacy dualMode：宿主的 `renderMode` 对它们恒为 `'html'`、setter 为 no-op。
//    否则会两头咬人——`dualMode.mode` 是宿主级单例、切 sheet 不重置：在 D4-26 点过「在线
//    编辑」会把它置成 `onlyoffice`，切到 D4-28 后残留，`renderMode` 继续返回 `onlyoffice`
//    → 宿主 legacy `GtOnlyOfficeSheet` 分支被激活，与子组件自己的 sync 切换器叠加，
//    出现「双切换器 + 两侧数据未互通」。dedicated sheet 的模式只由子组件的 sync bridge
//    表达，宿主一律不读/不写 legacy ref，从根上杜绝这个竞态。
const renderMode = computed({
  get: (): D4RenderMode => {
    if (isD4DedicatedSyncSheet.value) return 'html'
    // 🔴 legacy 禁入名单：恒 'html'。不能只靠模板分支挡 —— `dualMode.mode` 是宿主级单例
    //    且切 sheet 不重置（见上方 dedicated 段注释的同源竞态），在别的 sheet 点过「在线
    //    编辑」后切到禁入表，getter 会残留 'onlyoffice' 使 el-segmented 选中态错位。
    if (isLegacyOoBlocked.value) return 'html'
    return isD4DetailSheet.value
      ? (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html')
      : dualMode.mode.value
  },
  set: (v: D4RenderMode) => {
    if (isD4DedicatedSyncSheet.value) return // 子组件自管，宿主不介入
    if (isLegacyOoBlocked.value) return // 未接双向桥，不放进 legacy 单向通道
    if (isD4DetailSheet.value) void switchRenderMode(v)
    else void dualMode.switchMode(v)
  },
})

const renderModeOptions = computed(() => [
  { label: '结构化视图', value: 'html' as const },
  {
    label: '在线编辑',
    value: 'onlyoffice' as const,
    // 禁入名单一律 disabled（优先于 OO 健康与只读判断）：OO 服务再健康也不该放进单向通道。
    disabled: isLegacyOoBlocked.value
      ? true
      : isD4DetailSheet.value
        ? isReadonly.value
        : !dualMode.ooAvailable.value,
  },
])

async function switchRenderMode(target: D4RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isD4DetailSheet.value) return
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

// ─── D4-2 ↔ D4-3 等 isD4DetailSheet 之间切 tab 时重定位 OO ──────────────────
// 🔴 根因：D4-2/D4-3 共用宿主级 syncBridge（同一 entry、同一 room/generation），切 tab
//    只改 syncSheetKey，descriptor 不变 → WorkpaperSyncEditorHost 的 mountKey 相同 →
//    编辑器不重建 → OO 继续显示旧 sheet。
//    修复：检测到 isD4DetailSheet 间 tab 切换且当前在 OO 模式，先关闭当前 OO 会话再
//    重新 switchToOnlyOffice（产生新 descriptor，带新 sheetKey → OO 定位到正确 sheet）。
watch(currentSheet, async (newSheet, oldSheet) => {
  if (newSheet === oldSheet) return
  // 只处理 D4DetailSheet 之间的切换（如 D4-2 → D4-3）
  const newIsDetail = newSheet != null && newSheet in D4_SHEET_KEY_BY_CODE
  const oldIsDetail = oldSheet != null && oldSheet in D4_SHEET_KEY_BY_CODE
  if (!newIsDetail || !oldIsDetail) return
  // 只在 OO 模式下才需要切换
  if (syncBridge.mode.value !== 'oo') return
  syncSwitching.value = true
  try {
    // dirty 时先 forceSave 再 leave；clean 时直接 leave
    if (syncBridge.dirty.value) {
      if (syncBridge.canForcesave.value && syncEditorHostRef.value) {
        await syncEditorHostRef.value.forceSave()
      }
      // forceSave 成功后 桥进入 applied → reloadAfterApplied 回 html → 重新 switchToOnlyOffice
      await syncBridge.reloadAfterApplied()
    } else {
      await syncBridge.leaveWithoutSaving()
    }
    // 重新打开：此时 syncSheetKey 已指向新 sheet，materialize 会带新 sheetKey
    await syncBridge.switchToOnlyOffice()
  } catch {
    // 失败在桥上已记录；回落到 HTML 视图
  } finally {
    syncSwitching.value = false
  }
})

function onOoFallback(): void {
  void dualMode.switchMode('html')
}

async function saveImmediateBatch(
  items: Array<{ item_id: string; conclusion: string | null; remark: string | null }>,
): Promise<void> {
  await formData.saveBatch(items.map(item => ({
    itemId: item.item_id,
    data: { conclusion: item.conclusion, remark: item.remark },
  })))
  scheduleAutoSnapshot()
}



// ─── selfLoad ────────────────────────────────────────────────────────────────

async function selfLoad() {
  if (props.htmlData?.projectContext) {
    formData.projectContext.value = props.htmlData.projectContext
  }

  // htmlData 有无都要拉 checklist：OO→HTML 镜像写在 D4-2-rows，跳过 load 会让明细表「共 0 行」
  try {
    await formData.loadAll()
  } catch (err) {
    console.warn('[GtD4OperatingRevenue] selfLoad failed:', err)
  } finally {
    isLoading.value = false
  }
}

// ─── 子表持久化：监听 d4:save-items → 经 formData 直接 PUT 落库 ────────────────
// 修复：此前主入口无监听器，所有经 window event 保存的子表数据从不落库。
// 各子 composable flushSave 发 CustomEvent('d4:save-items', {items:[{item_id,conclusion,remark}]})。

async function handleD4SaveItems(e: Event): Promise<void> {
  const items = (e as CustomEvent<{ items: ChecklistResponse[] }>).detail?.items
  if (!Array.isArray(items) || items.length === 0) return
  // window.dispatchEvent 不等待异步 listener。formData 队列已在真实 HTTP 边界登记 pending；
  // 此处只消费 rejection，避免控制台产生未处理 Promise，保存成功后才排自动快照。
  try {
    await formData.saveBatch(
      items
        .filter(it => it && it.item_id)
        .map(it => ({
          itemId: it.item_id,
          data: { conclusion: it.conclusion ?? null, remark: it.remark ?? null },
        })),
    )
  } catch {
    return
  }
  scheduleAutoSnapshot()
}

// ─── 审定表 TB 回写：已移除孤儿监听器（spec tb-writeback-explicit-publish-gate Task 17 批C） ──
// 原 handleD4Writeback 监听 window 'd4:writeback-trial-balance' → formData.writebackTrialBalance
// 落库 trial_balance。但 M1（D4-1 改造）已从 useD4Adjudication.publishAdjudicated 移除该
// dispatch，全仓已无 dispatcher ⇒ 此监听器 + useD4FormData.writebackTrialBalance 均为孤儿死代码
// （grep 实证 0 dispatcher / 0 其他消费）。TB 回写走显式发布门 publish-to-tb（D4-1 已改造）。

// ─── Lifecycle ───────────────────────────────────────────────────────────────

onMounted(() => {
  window.addEventListener('d4:save-items', handleD4SaveItems)
  selfLoad()
})

onBeforeUnmount(() => {
  window.removeEventListener('d4:save-items', handleD4SaveItems)
})

// ─── 导入导出委托（GtWpRenderer 工具栏 → 包装组件 → D4 专用 API）───────
// 包装组件直接用 useD4ImportExport + currentSheet，省去逐子组件 ref 转发。
// 多子类型 sheet（D4-20/D4-34/D4-36）后端不支持裸编号，需映射到默认子类型。
const d4Io = useD4ImportExport({
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
})

/** 后端不支持导出的 sheet（问答/程序表/模板/附注等非数据表类型） */
const EXPORT_UNSUPPORTED_SHEETS = new Set(['D4', 'D4A', 'D4-5', 'D4-22A', 'D4-31T', 'skip', '附注上市', '附注国企'])

/** 多子类型 sheet → 后端接受的默认子类型映射 */
const SHEET_DEFAULT_SUBTYPE: Record<string, string> = {
  'D4-20': 'D4-20-provision',   // 销售退货：默认导出重新测算表
  'D4-34': 'D4-34-rental',      // 合同测算：默认导出房屋租赁
  'D4-36': 'D4-36-forward',     // 截止性测试：默认导出账到单据
}

/** 将 currentSheet 解析为后端接受的 sheet ID */
function resolveExportSheet(): D4ImportableSheet | null {
  const raw = currentSheet.value
  if (!raw || EXPORT_UNSUPPORTED_SHEETS.has(raw)) return null
  return (SHEET_DEFAULT_SUBTYPE[raw] ?? raw) as D4ImportableSheet
}

function handleExportTemplate() {
  const sheet = resolveExportSheet()
  if (sheet) d4Io.exportTemplate(sheet)
}
function handleExportData() {
  const sheet = resolveExportSheet()
  if (sheet) d4Io.exportData(sheet)
}
async function handleImportClick() {
  const sheet = resolveExportSheet()
  if (!sheet) return
  const input = document.createElement('input')
  input.type = 'file'; input.accept = '.xlsx'
  input.onchange = async () => {
    const f = input.files?.[0]
    if (f) {
      await d4Io.importData(sheet, f)
      formData.loadAll()
    }
  }
  input.click()
}

defineExpose({
  // 🔴 spec workpaper-sync-adopt-overwrite-and-refresh-source Task 10/11（方案 D）：
  //    RefreshSourceDialog 经宿主 GtWpRenderer 的 activeComponentRef 读本值。
  //    只有带 sync entry 的业务组件才暴露它（AC 11.1：业务组件提供 entry_id）；
  //    缺它的底稿 ⇒ 弹窗的「覆盖表单」自动禁用（Requirement 5.7 / Task 10.3）。
  syncEntryId: D4_SYNC_ENTRY_ID,
  handleExportTemplate,
  handleExportData,
  handleImportClick,
  /**
   * 行名对齐行：所有 D4 sheet 统一返回当前 sheet 标识。
   * 后端 _resolve_account_prefixes(wp_code, sheet_code) 按 sheet_code 自动查科目前缀。
   * D4-1 审定表有专门的逐行对齐（d4AdjRef），其余 sheet 走通用模式。
   */
  getRowNameAlignmentRows: () => {
    // D4-1 审定表：逐行对齐（有产品行细粒度）
    const adjRows = d4AdjRef.value?.getRowNameAlignmentRows?.()
    if (adjRows && adjRows.length > 0) return adjRows
    // 其余 sheet：返回当前 sheet 作为一个整体对齐行，后端按 sheet_code 查科目前缀
    const sheet = currentSheet.value
    if (!sheet || sheet === 'D4' || sheet === 'skip') return null
    return [{ row_key: sheet, row_label: sheet, account_prefixes: [] }]
  },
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
const d4OEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D4_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.d4-operating-revenue {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.d4-push-notice {
  margin-bottom: 8px;
}
.d4-mode-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

/* 与 D4 全部 28 个子 tab 的 `.oo-container` 逐字同款 —— 在线编辑区必须拿到**确定高度**，
   否则 `WorkpaperSyncEditorHost` 的 `height:100%` 解析成 auto、编辑区被压扁。 */
.oo-container {
  min-height: 600px;
  height: calc(100vh - 280px);
  overflow: hidden;
  border-radius: 8px;
}
</style>
