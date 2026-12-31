<template>
  <div class="f1-prepayment">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <div v-if="showHtmlToolbar" class="f1-header-toolbar">
        <el-segmented
          v-if="f1PEntrySync.presentation.value.showModeSwitch"
          v-model="renderMode"
          :options="dualMode.modeOptions"
          size="small"
          :disabled="isF1SyncManagedSheet && syncBusy"
        />
        <el-button size="small" @click="versionToolbar.openVersionHistory()">版本历史</el-button>
        <el-tag v-if="!dualMode.isOoAvailable.value" size="small" type="warning">OO不可用</el-tag>
        <el-tag v-if="isF1SyncManagedSheet && syncBusy" size="small" type="info">同步中…</el-tag>
        <el-tag v-if="f1SyncManagedDisabledReason" size="small" type="warning">{{ f1SyncManagedDisabledReason }}</el-tag>
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-f1-prepayment" />
      </div>

      <!-- 在线编辑模式：受管 sheet 走 WorkpaperSyncEditorHost（真双向），非受管走 legacy GtOnlyOfficeSheet -->
      <!-- F1 canary 受管 sheet 真双向路径（spec: f1-sync-coverage-and-first-canary · Task 10） -->
      <div v-if="renderMode === 'onlyoffice' && isF1SyncManagedSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
      </div>
      <!-- 非受管 sheet 保留 legacy GtOnlyOfficeSheet（假双向，如实登记） -->
      <GtOnlyOfficeSheet
        v-else-if="renderMode === 'onlyoffice'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <template v-else>
        <CycleTabProcedure
          v-if="currentSheet === 'F1A'"
          sheet-code="F1A"
          :html-data="props.htmlData"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
        />

        <F1TabAdjudication
          v-else-if="currentSheet === 'F1-1'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :tb-amount-seed="f1TbAmountSeed"
          :tb-leaf-amount="f1TbLeafAmount"
          :nature-prefill="f1NaturePrefill"
          :tb-source-codes="f1TbSourceCodes"
          :tb-cross-cycle-codes="f1TbCrossCycleCodes"
          :aging-segments="f1AgingSegments"
        />

        <F1TabDetail
          v-else-if="currentSheet === 'F1-2'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :aging-scope="agingScope"
          :tb-amount-seed="f1TbAmountSeed"
        />

        <F1TabAdjustment
          v-else-if="currentSheet === 'F1-3'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
        />

        <F1TabAnalysis
          v-else-if="currentSheet === 'F1-4'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :save-immediate-strict="saveImmediateStrict"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :tb-context="f1TbContext"
        />

        <F1TabLongTerm
          v-else-if="currentSheet === 'F1-5'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
        />

        <F1TabRelatedParty
          v-else-if="currentSheet === 'F1-6'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :related-parties="f1RelatedParties"
        />

        <F1TabComprehensiveCheck
          v-else-if="currentSheet === 'F1-7'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :year="props.year"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
        />

        <F1TabDisclosureListed
          v-else-if="currentSheet === '附注上市'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :year="props.year"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :applicable-standards="applicableStandards"
          :aging-segments="f1AgingSegments"
          :impairment-prefill="f1ImpairmentPrefill"
          :tb-source-codes="f1TbSourceCodes"
          :report-amount="f1TbAmountSeed"
        />

        <F1TabDisclosureSoe
          v-else-if="currentSheet === '附注国企'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :year="props.year"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
          :debounced-save="debouncedSave"
          :cross-sheet="crossSheet"
          :applicable-standards="applicableStandards"
          :aging-segments="f1AgingSegments"
          :impairment-prefill="f1ImpairmentPrefill"
          :tb-source-codes="f1TbSourceCodes"
          :report-amount="f1TbAmountSeed"
          :client-name="f1ClientName"
        />

        <F1TabConfirmationProcedure
          v-else-if="currentSheet === 'F1-CONF'"
          :all-responses="allResponses"
          :wp-id="wpIdRef"
          :project-id="projectIdRef"
          :is-readonly="isReadonly"
          :save-immediate="saveImmediate"
        />

        <!-- 兜底：未识别 sheet → OnlyOffice -->
        <GtOnlyOfficeSheet
          v-else
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :sheet-name="props.sheetName || ''"
          :readonly="isReadonly"
          style="height: calc(100vh - 180px)"
        />
      </template>
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtF1Prepayment.vue — F1 预付账款底稿主入口
 *
 * 比照 GtF3NotesPayable / GtF4AccountsPayable：
 * 外层 GtWpRenderer 通过 sheetName 分发，无内层 el-tabs（避免双层嵌套）。
 *
 * 科目覆盖：1123 预付账款（借方科目/资产类）
 */
import { ref, computed, onMounted, provide, inject, toRef, defineAsyncComponent } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { ElMessage } from 'element-plus'
import { useF1FormData } from './composables/useF1FormData'
import { useF1CrossSheet } from './composables/useF1CrossSheet'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useF1AgingScope } from './composables/useF1AgingScope'
import { F1_DETAIL_ITEM_ID, autoSeedF1DetailFromAux } from './composables/useF1DetailAutoSeed'
import { useStagedPrefill } from './sync/stagedPrefill'
import { useF1DualMode } from './composables/useF1DualMode'
import { WorkpaperRuntimeContextKey, type WorkpaperRuntimeContext } from './composables/useWorkpaperScaffold'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { pickF1TbSourceCodes } from './composables/f1AccountScope'
import { f1ClientNameOf, f1ImpairmentPrefillOf } from './composables/f1HostRenderContext'
import CycleTabProcedure from './shared/CycleTabProcedure.vue'

const F1TabAdjudication = defineAsyncComponent(() => import('./f1/F1TabAdjudication.vue'))
const F1TabDetail = defineAsyncComponent(() => import('./f1/F1TabDetail.vue'))
const F1TabAdjustment = defineAsyncComponent(() => import('./f1/F1TabAdjustment.vue'))
const F1TabAnalysis = defineAsyncComponent(() => import('./f1/F1TabAnalysis.vue'))
const F1TabLongTerm = defineAsyncComponent(() => import('./f1/F1TabLongTerm.vue'))
const F1TabRelatedParty = defineAsyncComponent(() => import('./f1/F1TabRelatedParty.vue'))
const F1TabConfirmationProcedure = defineAsyncComponent(() => import('./f1/F1TabConfirmationProcedure.vue'))
const F1TabComprehensiveCheck = defineAsyncComponent(() => import('./f1/F1TabComprehensiveCheck.vue'))
const F1TabDisclosureListed = defineAsyncComponent(() => import('./f1/F1TabDisclosureListed.vue'))
const F1TabDisclosureSoe = defineAsyncComponent(() => import('./f1/F1TabDisclosureSoe.vue'))
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
// ── F1 canary（spec: f1-sync-coverage-and-first-canary · Task 10）──────
// 受管 sheet 走 syncBridge 真双向路径；非受管保留 legacy GtOnlyOfficeSheet。
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { managedSheetsForEntry } from './sync/workpaperSyncManagedSheets.generated'

const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  year?: number
  htmlData?: any
  readonly?: boolean
}>()

defineEmits<{
  (e: 'save'): void
  (e: 'completed'): void
}>()

const isLoading = ref(true)
const isReadonly = computed(() => !!props.readonly)
const wpIdRef = computed(() => props.wpId)
const projectIdRef = computed(() => props.projectId)
const sheetNameRef = computed(() => props.sheetName || '')

/** 从 sheetName 提取 F1A / F1-1~F1-7 / 附注 / 函证编码 */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  if (/F1-note-listed|附注披露.*上市|附注.*上市/.test(name)) return '附注上市'
  // 🔴「国企」与「国有企业」两种写法都要认：平台 24 份源模板用的是「国有企业」，
  //   只写 /国企/ 会让国企 TAB 落到末尾 fallback 再误判成上市（H1/I1 等曾踩中）。
  if (/F1-note-soe|附注披露.*(国企|国有)|附注.*(国企|国有)/.test(name)) return '附注国企'
  if (/附注/.test(name)) {
    return name.includes('国企') || name.includes('国有') ? '附注国企' : '附注上市'
  }
  if (/函证|F1-CONF|F1CONF/i.test(name)) return 'F1-CONF'
  const m = name.match(/(F1A|F1-\d+)/i)
  return m ? m[1].toUpperCase().replace(/^F1A$/i, 'F1A') : ''
})

const showHtmlToolbar = computed(() => {
  const s = currentSheet.value
  return s.startsWith('F1-') || s === 'F1A' || s.startsWith('附注') || s === 'F1-CONF'
})

/** F1-4 跨循环锚点余额：后端 render 注入的 tb_balance 存货/应付期末数 */
const f1TbContext = computed(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext ?? {}
  return {
    inventoryBalance: Number(ctx.inventory_balance_current ?? 0) || 0,
    payableBalance: Number(ctx.payable_balance_current ?? 0) || 0,
  }
})

/** 关联方清单：后端 render 注入，供 F1-6 完整性校验 */
const f1RelatedParties = computed<string[]>(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext ?? {}
  const raw = ctx.related_parties
  return Array.isArray(raw) ? raw.map(String).filter(Boolean) : []
})

/** F1-1 试算核对 1123 数：后端 render 注入，只读回退 seed */
const f1TbAmountSeed = computed(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext ?? {}
  return Number(ctx.prepaid_tb_amount ?? 0) || 0
})

/** 科目余额表叶子合计（与 f1TbAmountSeed 并列，供溯源面板显示两口径差异） */
const f1TbLeafAmount = computed(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext ?? {}
  return Number(ctx.prepaid_tb_leaf_amount ?? 0) || 0
})

/** 四表库取数溯源（report_config BS-008 规则映射解析结果） */
const f1TbSourceCodes = computed(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext ?? {}
  return ctx.tb_source_codes
})

/** F1-4 跨循环锚点科目来源（存货 BS-010 / 应付账款 BS-045） */
const f1TbCrossCycleCodes = computed(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext ?? {}
  return ctx.tb_cross_cycle_codes
})

/**
 * 被审计单位名称 —— 国企披露②表「债权单位」列的缺省值。
 *
 * 源 xlsx `附注披露信息(国企)` A18~A20 = `=RIGHT($A$3,LEN($A$3)-SEARCH("：",$A$3))`
 * （从底稿目录「被审计单位：XXX」截出）。这里改读 render 已下发的
 * `project_context.client_name`，不去解析底稿目录 sheet 的单元格。
 */
const f1ClientName = computed<string>(() => f1ClientNameOf(props.htmlData))

/**
 * F1-1「按性质分类」四表库预填（render `adjudication_prefill.nature`）。
 * 后端只输出**实际出现**的性质桶 → 前端「只覆盖出现的类别、不清零未出现的类别」。
 */
const f1NaturePrefill = computed<Record<string, { opening?: number; closing?: number }>>(() => {
  const raw = props.htmlData?.adjudication_prefill?.nature
    ?? props.htmlData?.adjudicationPrefill?.nature
  return raw && typeof raw === 'object' ? raw : {}
})

/**
 * 减值准备（坏账准备-预付账款）四表库预填（render `impairment_prefill`）。
 * `null` = 四表库无该备抵科目 → 披露侧保持手工录入（宁缺勿造）。
 */
const f1ImpairmentPrefill = computed(() => f1ImpairmentPrefillOf(props.htmlData))

// 适用准则：显式 prop > 本 sheet html_data > runtime context（scaffold 从 render-config
// 顶层注入）。收敛到共享 composable，兼容 v2 对象 / 逗号串 / JSON 串。
const applicableStandards = useHostApplicableStandards({
  htmlData: () => props.htmlData,
})

const formData = useF1FormData({
  wpId: wpIdRef,
  projectId: projectIdRef,
})

const {
  allResponses,
  loadAll,
  saveImmediate: formSaveImmediate,
  saveImmediateStrict: formSaveImmediateStrict,
  debouncedSave: formDebouncedSave,
} = formData

/**
 * 打开时四表库自动归集的 F1-2 明细只进内存（persist=false）：登记在 stagedPrefill，标题栏提示
 * 「有带入数据未保存」，点「保存带入的数据」或切在线编辑前整表保存；F1-2 第一次编辑整表保存时清除（R4.4）。
 */
const detailSeedStaged = useStagedPrefill({
  wpId: () => props.wpId,
  label: 'F1-2 明细',
  flush: async () => {
    if (isReadonly.value) return
    const raw = allResponses.value.get(F1_DETAIL_ITEM_ID)?.remark
    // 严格版：保存失败时拒绝，提示保留（不抛错的 saveImmediate 会让失败也像成功）
    if (raw) await formSaveImmediateStrict(F1_DETAIL_ITEM_ID, { remark: raw })
  },
})
function rawSaveImmediate(...args: Parameters<typeof formSaveImmediate>): ReturnType<typeof formSaveImmediate> {
  if (args[0] === F1_DETAIL_ITEM_ID) detailSeedStaged.clear()
  return formSaveImmediate(...args)
}
function debouncedSave(...args: Parameters<typeof formDebouncedSave>): void {
  if (args[0] === F1_DETAIL_ITEM_ID) detailSeedStaged.clear()
  formDebouncedSave(...args)
}

const runtime = inject(WorkpaperRuntimeContextKey, null)
// 显式按运行时版本工具栏的子集声明：两个来源的 wrapSaveImmediate 泛型签名不同，联合类型上不可调用
type F1VersionToolbar = Pick<WorkpaperRuntimeContext['version'], 'versionTrailRef' | 'openVersionHistory' | 'scheduleAutoSnapshot' | 'wrapSaveImmediate'>
const versionToolbar: F1VersionToolbar = runtime?.version ?? {
  versionTrailRef: ref<{ openDrawer: () => void } | null>(null),
  openVersionHistory: () => undefined,
  scheduleAutoSnapshot: () => undefined,
  wrapSaveImmediate: (<T,>(fn: T): T => fn),
}
const { versionTrailRef, openVersionHistory } = versionToolbar
const saveImmediate = versionToolbar.wrapSaveImmediate(rawSaveImmediate)
const saveImmediateStrict = versionToolbar.wrapSaveImmediate(formSaveImmediateStrict)

provide('f1VersionTrailRef', versionTrailRef)
provide('f1OpenVersionHistory', openVersionHistory)

// ─── 科目映射码注入（凭证检查子组件通过 inject 取用）────────────────────────
const _f1TbSourceCodes = computed(() => pickF1TbSourceCodes(props.htmlData))
provide('tbSourceCodes', _f1TbSourceCodes)

/**
 * 🔴 F1 账龄口径单一真源（表级枚举覆盖 > 项目配置 > 3年段）。
 * 一处装配后注入 crossSheet / 审定表 / 附注 / F1-4 / F1-5 / F1-6，
 * 避免明细表切 5 年段后审定表与附注仍按 3 年段（3 年以上金额丢失、超 1 年筛选漏行）。
 */
const agingScope = useF1AgingScope({
  allResponses,
  projectId: projectIdRef,
  debouncedSave,
  isReadonly,
})
const f1AgingSegments = agingScope.segments
provide('f1AgingScope', agingScope)
provide('f1AgingSegments', f1AgingSegments)
const crossSheet = useF1CrossSheet({ allResponses, segments: f1AgingSegments })

const dualMode = useF1DualMode({
  wpId: wpIdRef,
  sheetName: sheetNameRef,
  reloadAll: () => loadAll(),
})

// ── F1 canary sync bridge（spec: f1-sync-coverage-and-first-canary · Task 10）──────
// 受管 sheet 集合从 provider 受管清单派生，不前端硬编码（需求 1.6）。
const F1_SYNC_ENTRY_ID = 'xlsx/gt-f1-prepayment'
/** 受管 sheet 编码 → syncBridge 的 sheet_key 映射，键和值都来自契约生成物。 */
const F1_MANAGED_SHEET_BY_CODE: ReadonlyMap<string, string> = new Map(
  managedSheetsForEntry(F1_SYNC_ENTRY_ID).flatMap((sheet) => {
    const match = sheet.excelName.match(/(F1A|F1-\d+)/i)
    return match ? [[match[1].toUpperCase(), sheet.sheetKey] as const] : []
  }),
)
/** F1-2 的 nested 账龄只有三年段与当前契约口径兼容。 */
const isF1AgingSyncCompatible = computed(
  () => currentSheet.value !== 'F1-2' || agingScope.preset.value === 'THREE_YEAR',
)
const f1SyncManagedDisabledReason = computed(() => {
  if (currentSheet.value !== 'F1-2' || isF1AgingSyncCompatible.value) return ''
  return `F1-2 当前账龄口径为${agingScope.preset.value}，受管双向同步仅支持三年段，已保留非受管模式`
})
/** 当前 sheet 是否走 syncBridge 真双向路径。 */
const isF1SyncManagedSheet = computed(() =>
  isF1AgingSyncCompatible.value && F1_MANAGED_SHEET_BY_CODE.has(currentSheet.value),
)
const syncSwitching = ref(false)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncEntryId = ref(F1_SYNC_ENTRY_ID)
const syncSheetKey = computed(() => F1_MANAGED_SHEET_BY_CODE.get(currentSheet.value) ?? '')
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(F1_SYNC_ENTRY_ID),
  flushHtml: async () => {
    // 先等待所有 debounce / 即时写入落库，再读取最新 projection，避免旧快照覆盖刚保存的 HTML 编辑。
    await formData.flushPendingSave()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: F1_SYNC_ENTRY_ID,
    })
    // 🔴 修复缺陷③：原直接 `return snap`（StoreProjectionSnapshot 不含 sheetKey）。
    // WorkpaperSyncFlushResult 需要 sheetKey，桥用 `flushed.sheetKey ?? sheetKey()` 兜底。
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: syncSheetKey.value,
    }
  },
  reloadHtml: async (minimumRevision: number) => {
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: F1_SYNC_ENTRY_ID,
    })
    if (snap.expectedRevision < minimumRevision) {
      throw new Error(
        `HTML 数据版本 ${snap.expectedRevision} 低于 OnlyOffice 已应用版本 ${minimumRevision}`,
      )
    }
    await formData.loadAll()
  },
})
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
const syncSwitching2 = ref(false)
const syncBusy = computed(() =>
  syncSwitching.value || syncSwitching2.value
  || (WP_BRIDGE_IN_FLIGHT_STATES as readonly string[]).includes(String(syncBridge.state.value)),
)

// ─── 受管 sheet 的 4 分支保存协议（照 D3 switchRenderMode）───────────────────
type F1RenderMode = 'html' | 'onlyoffice'

const renderMode = computed({
  get: (): F1RenderMode =>
    isF1SyncManagedSheet.value
      ? (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html')
      : dualMode.currentMode.value,
  set: (v: F1RenderMode) => {
    if (isF1SyncManagedSheet.value) void switchRenderMode(v)
    else void dualMode.switchMode(v)
  },
})

async function switchRenderMode(target: F1RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isF1SyncManagedSheet.value) return
    syncSwitching2.value = true
    try { await syncBridge.switchToOnlyOffice() } catch { /* 桥已记 lastError */ } finally { syncSwitching2.value = false }
    return
  }
  if (syncBridge.mode.value !== 'oo') { syncBridge.persistMode('html'); return }
  syncSwitching2.value = true
  try {
    if (String(syncBridge.state.value) === 'applied') {
      await syncBridge.reloadAfterApplied()
    } else if (syncBridge.mode.value === 'oo' && !syncBridge.dirty.value) {
      await syncBridge.leaveWithoutSaving()
    } else if (syncBridge.canForcesave.value && syncEditorHostRef.value) {
      await syncEditorHostRef.value.forceSave()
    } else {
      ElMessage.warning('在线编辑存在未保存修改，当前未满足强制保存条件，仍保持在线编辑模式')
    }
  } catch { /* 保持 OO */ } finally { syncSwitching2.value = false }
}

provide('reloadWorkpaperData', loadAll)

// ─── 复核圆点 ─────────────────────────────────────────────────────────────────
const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(wpIdRef)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

async function selfLoad() {
  if (props.htmlData) {
    // htmlData 已由 render-config 注入，仍拉 checklist 全量
  }
  try {
    await loadAll()
    // 四表库自动取数：F1-2 明细为空时，从 tb_aux_balance(1123) 归集落库并级联刷新
    // （手工优先，仅空表时执行；下游 F1-1/附注读持久化的 F1-det-rows）
    await autoSeedF1DetailFromAux({
      wpId: wpIdRef,
      projectId: projectIdRef,
      isReadonly,
      allResponses,
      reloadAll: () => loadAll(),
      onStaged: () => detailSeedStaged.mark(),
    })
  } catch (err) {
    console.warn('[GtF1Prepayment] selfLoad failed:', err)
  } finally {
    isLoading.value = false
  }
}

// ─── TB 回写：已移除 f1:writeback-trial-balance 监听器（spec tb-writeback-explicit-publish-gate Task 3） ──
// 原 handleF1Writeback 监听 window 'f1:writeback-trial-balance' → useF1FormData.writebackTrialBalance
// 落库 trial_balance，绕过显式确认门。改造后 TB 回写由审定表 F1TabAdjudication 的
// publishToTb（显式二次确认 → publish-to-tb 端点）承载；publishAdjudicated 只 emit substantive:adjudicated。
onMounted(() => {
  void selfLoad()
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
const f1PEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => F1_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.f1-prepayment {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.f1-header-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
  padding: 8px 12px;
  background: #f5f7fa;
  border-radius: 6px;
}

/* 🔴 在线编辑区必须拿到视口相关的确定高度：WorkpaperSyncEditorHost 根元素是
   height:100% + flex 列，父级为 auto 高度时编辑区被压扁（D4/E1 同款，
   workpaperSyncEditorHostSizing 守卫覆盖）。 */
.oo-container {
  min-height: 600px;
  height: calc(100vh - 200px);
}
</style>
