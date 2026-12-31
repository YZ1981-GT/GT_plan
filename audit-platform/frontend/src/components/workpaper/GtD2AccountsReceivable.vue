<template>
  <div class="d2-accounts-receivable">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <!-- 双模式工具栏 -->
      <div v-if="showModeToolbar" class="d2-mode-toolbar">
        <el-segmented
          v-if="d2AEntrySync.presentation.value.showModeSwitch"
          v-model="renderMode"
          :options="renderModeOptions"
          size="small"
        />
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-d2-accounts-receivable" />
        <!-- 运行时同步状态：区分「正在同步 / 不可用原因 / 上次结果」，不合并成一句「成功」 -->
        <el-tag v-if="syncBusy" type="warning" size="small">
          同步中…
        </el-tag>
        <el-tooltip
          v-else-if="syncUnavailableReason"
          :content="syncUnavailableReason"
          placement="bottom"
        >
          <el-tag type="danger" size="small">在线编辑不可用</el-tag>
        </el-tooltip>
        <el-tooltip
          v-else-if="syncFeedbackOk"
          :content="syncFeedbackOk"
          placement="bottom"
        >
          <el-tag type="success" size="small">已同步</el-tag>
        </el-tooltip>
        <el-tag v-if="saving" type="info" size="small">保存中…</el-tag>
      </div>

      <!-- OnlyOffice 在线编辑（统一路径：descriptor → WorkpaperSyncEditorHost） -->
      <!-- D2-2 canary：只在明细表走 USER_SYNC_PREFIX；其它 sheet 不挂 legacy GtOnlyOfficeSheet -->
      <!-- 🔴 必须包在带确定高度的容器里，否则 host 的 height:100% 解析成 auto、
           编辑区被压扁（见 workpaperSyncEditorHostSizing 守卫）。 -->
      <div v-if="renderMode === 'onlyoffice' && isD2SyncedSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
      </div>

      <!-- HTML 结构化视图 -->
      <template v-else>
      <!-- 后台（公式中枢关联 / 已审批调整带入 / 明细跟随四表）改了本底稿，或保存因版本冲突被拒：只提示，点了才载入 -->
      <el-alert v-if="pushNotice.notice.value" :type="pushNotice.notice.value.kind === 'conflict' ? 'error' : 'info'"
        :closable="pushNotice.notice.value.kind !== 'conflict'" show-icon class="d2-unclassified-alert"
        data-testid="d2-push-notice" @close="pushNotice.dismiss()"
        :title="pushNotice.notice.value.kind === 'conflict'
          ? '本底稿已被后台或他人更新，刚才的修改没保存'
          : `后台已更新本底稿 ${pushNotice.notice.value.itemIds.length} 项数据（调整分录带入 / 明细跟随四表）`">
        <span>当前页面仍显示打开时的数据；载入后这几项以最新数据为准（其余未保存的修改保留）。</span>
        <el-button size="small" type="primary" link :loading="pushNotice.reloading.value"
          @click="pushNotice.loadLatest()">载入最新数据</el-button>
      </el-alert>
      <!-- dataEpoch：载入最新数据后各页重挂，重新从数据读一次 -->
      <div :key="pushNotice.epoch.value" class="d2-tab-body">
      <!-- D2-2 未填「信用风险组合方式」的行不进 D2-1 的 SUMIF 汇总：点名行数与金额，免得 D2-1 合计静默为 0
           （spec writeback-followup-issue-closure R11.2；crossSheet 是普通对象，模板里嵌套 computed 须写 .value） -->
      <el-alert
        v-if="crossSheet.unclassifiedDetail.value.count > 0"
        type="warning"
        :closable="false"
        show-icon
        class="d2-unclassified-alert"
      >
        D2-2 明细表有 {{ crossSheet.unclassifiedDetail.value.count }} 行未填「信用风险组合方式」，
        合计审定数 {{ fmtAmt(crossSheet.unclassifiedDetail.value.totalAudited) }} 未汇总进 D2-1 审定表；
        可在 D2-2 明细表工具栏一次设置，设置前附注主表按试算表列示。
      </el-alert>
      <!-- D2 主入口 / 目录 -->
      <D2TabIndex
        v-if="currentSheet === 'D2' || currentSheet === '目录'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />

      <!-- 程序表 D2A -->
      <D2TabProcedure
        v-else-if="currentSheet === 'D2A'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :html-data="props.htmlData"
        :is-readonly="isReadonly"
      />

      <!-- 核心组 -->
      <D2TabAdjudication
        v-else-if="currentSheet === 'D2-1'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :html-data="props.htmlData"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />
      <D2TabDetail
        v-else-if="currentSheet === 'D2-2'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
        :related-parties="relatedParties"
        :bs-date="bsDate"
      />
      <D2TabBadDebt
        v-else-if="currentSheet === 'D2-3'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />
      <D2TabAdjustment
        v-else-if="currentSheet === 'D2-4'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />

      <!-- 附注披露（上市公司） -->
      <D2TabDisclosure
        v-else-if="currentSheet === '附注上市'"
        variant="listed"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
        />

      <!-- 附注披露（国企） -->
      <D2TabDisclosure
        v-else-if="currentSheet === '附注国企'"
        variant="soe"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
        />

      <!-- 分析程序 -->
      <D2TabAnalysis
        v-else-if="currentSheet === 'D2-5'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />

      <!-- 检查程序组：受管检查表走独立 entry 的宿主（自己的模式工具栏 + 在线编辑挂点） -->
      <GtD2Inspection
        v-else-if="isD2InspectionSheet"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-key="d2InspectionSheetKey"
        :readonly="isReadonly"
        :saving="saving"
        :flush-pending-save="flushInspectionPendingSave"
        :reload-data="reloadInspectionData"
      >
        <D2TabRelatedParty
          v-if="currentSheet === 'D2-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />
        <D2TabVoucherCheck
          v-else-if="currentSheet === 'D2-7'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :bs-date="bsDate"
        />
        <D2TabEcl
          v-else-if="currentSheet === 'D2-9'"
          ecl-focus="D2-9"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />
        <D2TabWriteoffCheck
          v-else-if="currentSheet === 'D2-11'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />
        <D2TabPledgeCheck
          v-else-if="currentSheet === 'D2-12'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />
        <D2TabBizModel
          v-else-if="currentSheet === 'D2-13'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />
      </GtD2Inspection>
      <D2TabPolicyCheck
        v-else-if="currentSheet === 'D2-8'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />
      <D2TabEcl
        v-else-if="currentSheet === 'D2-10'"
        ecl-focus="D2-10"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />
      <D2TabCutoff
        v-else-if="currentSheet === '截止测试' || (props.sheetName && props.sheetName.includes('截止'))"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
        :bs-date="bsDate"
      />

      <!-- 未迁移 sheet → OnlyOffice 降级 -->
      <GtOnlyOfficeSheet
        v-else-if="useOnlyOfficeFallback"
        :key="props.sheetName"
        :wp-id="props.wpId"
        :sheet-name="props.sheetName || ''"
        :project-id="props.projectId"
        :readonly="isReadonly"
        @fallback="onlyOfficeFallback = true"
      />

      <!-- 最终兜底：目录 -->
      <D2TabIndex
        v-else
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :all-responses="allResponses"
        :is-readonly="isReadonly"
      />
      </div>
      </template>
    </template>

    <GtWpReviewRail
      v-if="!isLoading && renderMode !== 'onlyoffice'"
      :section-id="d2ReviewSection.id"
      :section-label="d2ReviewSection.label"
    />
  </div>
</template>

<script setup lang="ts">
/**
 * GtD2AccountsReceivable.vue — D2 应收账款底稿主入口
 */
import { ref, computed, onMounted, onBeforeUnmount, provide, inject, toRef, watch, defineAsyncComponent, type Ref } from 'vue'
import { useLinkagePushNotice } from './composables/useLinkagePushNotice'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useAgingConfig } from '@/composables/useAgingConfig'
import { useD2FormData, type ChecklistResponse } from './composables/useD2FormData'
import { useD2CrossSheet } from './composables/useD2CrossSheet'
import { useDisplayPrefsStore } from '@/stores/displayPrefs'
import { useD2TabImportExport } from './composables/useD2TabImportExport'
import { isD2ImportableSheet, type ImportableSheet } from './composables/useD2ImportExport'
// 2026-09-10: DEC-10 解除后迁统一路径。`useD2SyncBridge` + `/d2-sync/*` 仍保留
// 至 ONLYOFFICE_VERIFIED（DEC-08），但本宿主不再调用它们。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { trackPendingWrite } from './sync/pendingWrites'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import GtD2Inspection from './GtD2Inspection.vue'
// Re-export getSheetNameFromD2Code which was also in the deleted module.
// The sheet name resolution function is kept inline since it's pure data.
const D2_SHEET_MAP: Record<string, string> = {
  D2: 'D2', 目录: 'D2', D2A: 'D2A',
  'D2-1': 'D2-1', 'D2-2': 'D2-2', 'D2-3': 'D2-3', 'D2-4': 'D2-4',
  'D2-5': 'D2-5', 'D2-6': 'D2-6', 'D2-7': 'D2-7', 'D2-8': 'D2-8',
  'D2-9': 'D2-9', 'D2-10': 'D2-10', 'D2-11': 'D2-11', 'D2-12': 'D2-12',
  'D2-13': 'D2-13',
  附注上市: '附注披露信息(上市公司)', 附注国企: '附注披露信息(国企)',
  截止测试: '截止测试',
}
function getSheetNameFromD2Code(code: string): string {
  if (D2_SHEET_MAP[code]) return D2_SHEET_MAP[code]
  if (code.includes('截止')) return code
  return code
}
type D2RenderMode = 'html' | 'onlyoffice'
const D2_SYNC_ENTRY_ID = 'xlsx/gt-d2-accounts-receivable'
/**
 * D2 受管 sheet 集合：sheet 代号 → 后端 sheet_key（与 pilot_d2_large_json /
 * phase5_d2_03_bad_debt / phase5_d2_01_adjudication 契约声明一致）。
 * spec workpaper-sync-registration-isolation-and-d2-republish · Requirement 6.1：
 * 受管清单跟随后端灰度开关（开关打开后三张均可切在线编辑）。
 * - D2-2 明细表 → d22-managed（双向，已接）
 * - D2-3 坏账准备 → d23-managed（双向，本 spec 扩容）
 * - D2-1 审定表 → d21-managed（静态区，本 spec 扩容）
 * entryId 在 D2 内始终单值（一册一 entry），故各受管 sheet 共用 D2_SYNC_ENTRY_ID。
 *
 * 检查工作簿 D2-6~D2-13 属于独立 entry xlsx/gt-d2-inspection，由 GtD2Inspection.vue
 * 承载（自己的同步桥与模式工具栏，第一期验收任务 10），下方 D2_INSPECTION_SHEET_KEYS 单独声明。
 */
const D2_MANAGED_SHEET_KEYS: Record<string, string> = {
  'D2-2': 'd22-managed',
  'D2-3': 'd23-managed',
  'D2-1': 'd21-managed',
}

/**
 * D2 检查工作簿受管 sheet 集合（独立 entry xlsx/gt-d2-inspection，与 pilot_d2_inspection 契约一致）。
 * D2-8（纯文本政策）与 D2-10（前端模型与模板不同构）不受管，留在本宿主的结构化视图。
 */
const D2_INSPECTION_SHEET_KEYS: Record<string, string> = {
  'D2-6': 'd26-managed',
  'D2-7': 'd27-managed',
  'D2-9': 'd29-managed',
  'D2-11': 'd211-managed',
  'D2-12': 'd212-managed',
  'D2-13': 'd213-managed',
}
/** 与后端 D2 默认 managed sheet_key / materialize 取证脚本一致（D2-2 明细表）。 */
const D2_MANAGED_SHEET_KEY = 'd22-managed'
import { resolveCycleReviewSection } from './composables/cycleReviewSectionMap'
import GtWpReviewRail from './GtWpReviewRail.vue'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useD2ReviewThreads } from './composables/useD2ReviewThreads'
import { D2_SAVE_ITEMS_KEY } from './composables/d2InjectionKeys'
import { normalizeD2SheetName } from './composables/d2Constants'
import { D2_SHEET_LABEL_MAP } from './composables/d2SheetLabels'
import D2TabIndex from './d2/D2TabIndex.vue'
import GtOnlyOfficeSheet from './GtOnlyOfficeSheet.vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { pickDTbSourceCodes } from './composables/dCycleAccountScope'

const D2TabProcedure = defineAsyncComponent(() => import('./d2/D2TabProcedure.vue'))
const D2TabAdjudication = defineAsyncComponent(() => import('./d2/D2TabAdjudication.vue'))
const D2TabDetail = defineAsyncComponent(() => import('./d2/D2TabDetail.vue'))
const D2TabBadDebt = defineAsyncComponent(() => import('./d2/D2TabBadDebt.vue'))
const D2TabAdjustment = defineAsyncComponent(() => import('./d2/D2TabAdjustment.vue'))
const D2TabDisclosure = defineAsyncComponent(() => import('./d2/D2TabDisclosure.vue'))
const D2TabAnalysis = defineAsyncComponent(() => import('./d2/D2TabAnalysis.vue'))
const D2TabRelatedParty = defineAsyncComponent(() => import('./d2/D2TabRelatedParty.vue'))
const D2TabVoucherCheck = defineAsyncComponent(() => import('./d2/D2TabVoucherCheck.vue'))
const D2TabPolicyCheck = defineAsyncComponent(() => import('./d2/D2TabPolicyCheck.vue'))
const D2TabEcl = defineAsyncComponent(() => import('./d2/D2TabEcl.vue'))
const D2TabWriteoffCheck = defineAsyncComponent(() => import('./d2/D2TabWriteoffCheck.vue'))
const D2TabPledgeCheck = defineAsyncComponent(() => import('./d2/D2TabPledgeCheck.vue'))
const D2TabBizModel = defineAsyncComponent(() => import('./d2/D2TabBizModel.vue'))
const D2TabCutoff = defineAsyncComponent(() => import('./d2/D2TabCutoff.vue'))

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
const runtime = inject(WorkpaperRuntimeContextKey, null)

const formData = useD2FormData(toRef(props, 'wpId'), toRef(props, 'projectId'), toRef(props, 'htmlData'))
const allResponses = computed(() => formData.allResponses.value)
const saving = formData.saving
// 后台更新本底稿（formula.pushed，含公式中枢关联 / 调整带入）与保存版本冲突：提示 + 只重载被改的条目
const pushNotice = useLinkagePushNotice({
  projectId: toRef(props, 'projectId'), wpId: toRef(props, 'wpId'), itemPrefix: 'D2-',
  reloadItems: (ids) => formData.reloadItems(ids), discard: (id) => formData.cancelPendingSave(id),
})
watch(formData.conflictItems, (ids) => {
  if (!ids.length) return
  pushNotice.markConflict(ids)
  formData.conflictItems.value = []
})

/**
 * 项目账龄配置（枚举账龄：3年段 / 5年段 / 自定义）——D2 全部账龄口径的单一真源。
 * 审定表/明细/分析/ECL/政策检查/披露表都消费这一份，禁止各 tab 自建段清单。
 */
const { segments: d2AgingSegments, preset: d2AgingPreset } = useAgingConfig(
  toRef(props, 'projectId') as Ref<string>,
  'D2',
)
const crossSheet = useD2CrossSheet({
  allResponses,
  agingSegments: d2AgingSegments,
  // D2-2↔TB 核对用 1122 **原值**审定额（不是净额锚点 D2-adj-tb-amount）
  tbGrossAmount: computed(() => formData.tbReference.value.grossAudited),
})

// D2 只消费 GtWpRenderer 已初始化的版本能力，不再创建第二个 toolbar/Host。
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

const bsDate = computed(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext
  if (ctx?.bs_date) return ctx.bs_date
  if (props.year) return `${props.year}-12-31`
  return ''
})

const relatedParties = computed<string[]>(() => {
  const raw = props.htmlData?.project_context?.related_parties
  return Array.isArray(raw) ? raw : []
})

const isLoading = ref(true)
const onlyOfficeFallback = ref(false)
const syncSwitching = ref(false)

/** 统一宿主实例 —— 切回结构化视图前用它 `forceSave()`（内部走 room forcesave）。 */
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)

const currentSheet = computed(() => normalizeD2SheetName(props.sheetName))
/**
 * 当前 sheet 是否在受管清单内（spec d2-sync-coverage Task 16：集合从受管清单派生，
 * 不再硬编码单张字面量 'D2-2'）。D2-2 明细表 + D2-3 坏账准备均可切在线编辑。
 */
const isD2SyncedSheet = computed(() => currentSheet.value in D2_MANAGED_SHEET_KEYS)
/** 当前 sheet 是否属检查工作簿（独立 entry，由 GtD2Inspection 承载）及其后端 sheet_key。 */
const isD2InspectionSheet = computed(() => currentSheet.value in D2_INSPECTION_SHEET_KEYS)
const d2InspectionSheetKey = computed(() => D2_INSPECTION_SHEET_KEYS[currentSheet.value] ?? '')
/** 检查工作簿宿主的两个钩子：页面数据仍在本宿主的 formData 里。 */
const flushInspectionPendingSave = () => formData.flushPendingSave()
const reloadInspectionData = () => formData.loadAll()
/** 当前受管 sheet 对应的后端 sheet_key（随 currentSheet 计算；非受管时回退 D2-2）。 */
const currentSyncSheetKey = computed(
  () => D2_MANAGED_SHEET_KEYS[currentSheet.value] ?? D2_MANAGED_SHEET_KEY,
)

const d2ReviewSection = computed(() => resolveCycleReviewSection('D2', currentSheet.value))

// ─── G4 host canary：useWorkpaperSyncBridge + store-projection flush ─────────
//
// 🔴 flushHtml 必须先 flushPendingSave，再 readStoreProjection：HTML debounce 未落库
// 时服务端投影仍是旧 store（与 2026-09-06 缺陷 A 同型）。
// 🔴 不得在前端重造 39 列→stable-key 映射（Requirement 6.1）；overlay 脚手架由服务端
// store-projection 叠加（DEC-10 解除后的 materialize-ready 语义）。
const syncEntryId = ref(D2_SYNC_ENTRY_ID)
/** syncSheetKey 随当前受管 sheet 计算（D2-2→d22-managed / D2-3→d23-managed）。 */
const syncSheetKey = computed(() => currentSyncSheetKey.value)
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  // 谓词 8：capability 从 source-backed manifest 现算，禁止宿主内联字面量。
  // spec Task 16：读 ref（syncEntryId）而非构造时字面量，消除「字面量与 ref 两个真源」。
  // entryId 在 D2 内始终单值（一册一 entry），capability 不因切 sheet 而变。
  capability: capabilityForEntry(syncEntryId.value),
  flushHtml: async () => {
    await formData.flushPendingSave()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: syncEntryId.value,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: syncSheetKey.value,
    }
  },
  reloadHtml: async (_minimumRevision: number) => {
    await formData.loadAll()
  },
})

/** 避免 `:descriptor="syncBridge.descriptor.value"` 丢失对 ref 的追踪 */
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)

const syncBusy = computed(
  () =>
    syncSwitching.value
    || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(syncBridge.state.value)),
)
const syncUnavailableReason = computed(() => {
  if (!isD2SyncedSheet.value) {
    // 🔴 spec Task 16（裁决 E5）：非受管 sheet 保持直接禁用 + 显式中文原因，
    // 不得退化成静默无反应或落 legacy 假双向。检查工作簿的受管表有自己的工具栏（GtD2Inspection）。
    return '本页不在在线编辑范围（审定表明细表 D2-1/D2-2/D2-3 与检查表 D2-6/D2-7/D2-9/D2-11~D2-13 可切换）；当前走结构化视图'
  }
  const err = syncBridge.lastError.value
  return err ? `${err.errorCode}: ${err.message}` : ''
})
const syncFeedbackOk = computed(() => {
  const fb = syncBridge.feedback.value
  return fb.kind === 'success' ? fb.message : ''
})

const renderMode = computed({
  get: (): D2RenderMode => (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html'),
  set: (v: D2RenderMode) => {
    void switchRenderMode(v)
  },
})

const renderModeOptions = computed(() => [
  { label: '结构化视图', value: 'html' as const },
  {
    label: '在线编辑',
    value: 'onlyoffice' as const,
    disabled: !isD2SyncedSheet.value || isReadonly.value,
  },
])

async function switchRenderMode(target: D2RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isD2SyncedSheet.value) return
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

const KNOWN_HTML_SHEETS = new Set(['D2', '目录', ...Object.keys(D2_SHEET_LABEL_MAP)])

const showModeToolbar = computed(() =>
  currentSheet.value !== 'skip' && currentSheet.value !== 'D2' && currentSheet.value !== '目录'
  && KNOWN_HTML_SHEETS.has(currentSheet.value) && !isD2InspectionSheet.value,
)

const useOnlyOfficeFallback = computed(() => {
  if (onlyOfficeFallback.value) return false
  return props.sheetName != null && !KNOWN_HTML_SHEETS.has(currentSheet.value)
})

const wpIdRef = toRef(props, 'wpId')

const { getThreadDot, getRowDot } = useD2ReviewThreads(wpIdRef)
provide('d2GetThreadDot', getThreadDot)
provide('d2GetRowDot', getRowDot)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

provide('d2CrossSheet', crossSheet)

const displayPrefs = useDisplayPrefsStore()
const fmtAmt = (v: number) => displayPrefs.fmt(v)

const _d2TbSourceCodes = computed(() => pickDTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _d2TbSourceCodes)

provide('d2AgingSegments', d2AgingSegments)
provide('d2AgingPreset', d2AgingPreset)
provide('d2VersionTrailRef', runtime?.version.versionTrailRef)
provide('d2OpenVersionHistory', openVersionHistory)

// ─── P0-2: provide/inject 替代 window event ──────────────────────────────
// 子 tab 通过 inject(D2_SAVE_ITEMS_KEY) 保存数据，不再用全局 window.dispatchEvent。
// 优势：类型安全、组件隔离（同页面多 D2 实例不冲突）、无需生命周期管理。
async function d2SaveItems(items: ChecklistResponse[]): Promise<void> {
  if (!Array.isArray(items) || items.length === 0) return
  try {
    // 🔴 R20：登记在途写入 —— 全部 D2 子 Tab 的保存都经这里（注入或 window 事件），桥切
    //    「在线编辑」前的 flushPendingWrites() 据此等它写完，再让 flushHtml 读 store-projection。
    await trackPendingWrite(formData.saveItemsFromEvent(items))
    scheduleAutoSnapshot()
    emit('save')
  } catch {
    // Adapter 已保留 dirty/error 状态并由 useD2FormData 给出可见错误；失败时不发保存事件/快照。
  }
}

provide(D2_SAVE_ITEMS_KEY, d2SaveItems)
// 子 Tab（含附注披露页）导入 xlsx 成功后主动重载：口径同 D4 宿主 selfLoad（快照非空则 hydrate 快照，否则 loadAll）。键缺失时子页只会静默走 rehydrate 分支，导入后界面停在旧值、且严格版本校验下下一次保存必进冲突横幅。
provide('reloadWorkpaperData', selfLoad)

// 向后兼容：保留 window event 监听，过渡期内旧写法仍能工作
function handleD2SaveItems(e: Event): void {
  const items = (e as CustomEvent<{ items: ChecklistResponse[] }>).detail?.items
  if (Array.isArray(items) && items.length > 0) {
    void d2SaveItems(items)
  }
}

// ─── P0-3 + P1-4/5: selfLoad 严格类型 + merge 策略 ─────────────────────────
async function selfLoad(): Promise<void> {
  const snapshot = props.htmlData?.responses_snapshot
  // P1-4: 仅当 snapshot 非空对象时才使用（避免部分 htmlData 丢失完整数据）
  if (snapshot && typeof snapshot === 'object' && Object.keys(snapshot).length > 0) {
    const items = Object.entries(snapshot).map(([itemId, raw]) => {
      const entry = raw as Record<string, unknown>
      return {
        item_id: String(entry?.item_id ?? itemId),
        conclusion: (entry?.conclusion as string | null) ?? null,
        remark: (entry?.remark as string | null) ?? null,
        wp_ref: (entry?.wp_ref as string | null) ?? null,
        version: (entry?.version as string | undefined),
        updated_at: (entry?.updated_at as string | undefined),
      }
    })
    formData.hydrate(items)
    isLoading.value = false
    // 快照路径不走 loadAll：单独取一次试算表参考数（D2-2↔TB 原值核对），不阻塞首屏
    void formData.loadTbReference()
    return
  }
  // P1-5: 否则从 API 加载完整数据
  try {
    await formData.loadAll()
  } catch (err) {
    console.warn('[GtD2AccountsReceivable] selfLoad failed:', err)
  } finally {
    isLoading.value = false
  }
}

onMounted(() => {
  window.addEventListener('d2:save-items', handleD2SaveItems)
  void selfLoad()
})

onBeforeUnmount(() => {
  window.removeEventListener('d2:save-items', handleD2SaveItems)
  pushNotice.close()
  void formData.flushPendingSave().catch(() => undefined)
})

// ─── 导入导出委托：宿主工具栏经 GtWpRenderer.activeComponentRef 调用 ─────────
// 目录 / 程序表 / 附注 / 截止测试等页不在导入导出清单内 ⇒ 传 null，由 composable 提示「当前 sheet 不支持导入导出」，
// 不再把页名原样发给后端换一个 400。
const importableSheet = computed<ImportableSheet | null>(() =>
  isD2ImportableSheet(currentSheet.value) ? currentSheet.value : null,
)
const d2Io = useD2TabImportExport(
  toRef(props, 'wpId') as Ref<string>,
  toRef(props, 'projectId') as Ref<string>,
  importableSheet,
)

function handleExportTemplate() { d2Io.onExportTemplate() }
function handleExportData() { d2Io.onExportData() }
function handleImportClick() {
  // 宿主工具栏点「导入」时，创建隐藏的 file input 供用户选文件
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = '.xlsx'
  input.onchange = () => {
    const file = input.files?.[0]
    if (file) d2Io.onImportFile(file)
  }
  input.click()
}

defineExpose({
  syncEntryId: D2_SYNC_ENTRY_ID,
  handleExportTemplate,
  handleExportData,
  handleImportClick,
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
const d2AEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => D2_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.d2-accounts-receivable {
  padding: 12px;
}

.d2-accounts-receivable :deep(.amount-negative) {
  color: #f56c6c;
}

.loading-container {
  padding: 24px;
}

.d2-mode-toolbar {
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
