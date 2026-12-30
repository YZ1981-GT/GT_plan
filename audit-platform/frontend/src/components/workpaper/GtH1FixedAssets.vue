<template>
  <div class="h1-fixed-assets">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <!--
        双模式切换器（OO 模式也需可见，否则无法切回结构化）。
        🔴 改 `v-model` 且**不带 `:disabled`**：原 `:disabled="ooChecking"` 在切换进行中
        锁死切换器、点击被吞（D4 bug ③）。健康门禁在 `useHSyncMode.switchMode` 里 await 兜底。
      -->
      <div v-if="showModeSwitch" class="h1-mode-switch-bar">
        <el-segmented v-if="h1FEntrySync.presentation.value.showModeSwitch" v-model="currentMode" :options="modeOptions" size="small" />
        <!--
          能力披露（spec task 3.5 / AC 1.5）：上面的模式开关一旦被同步能力单源藏起来，
          这里必须讲清楚「为什么没有在线编辑」+ 可操作的下一步。只隐藏开关不给原因，
          比显示一个打不开的假开关更糟。entry id 与开关的门用**同一个**表达式。
        -->
        <GtEntrySyncCapabilityNotice :entry-id="H1_SYNC_ENTRY_ID" />
        <el-tag size="small" :type="hSync.syncStateTag.value.type">
          {{ hSync.syncStateTag.value.text }}
        </el-tag>
      </div>

      <!--
        受管 sheet（减少检查表H1-8）的在线编辑 —— 统一双向宿主。
        🔴 `.oo-container` 必须有**确定高度**（D4 踩过 height:100% 被压成一条）。
      -->
      <div v-if="currentMode === 'onlyoffice' && isH1SyncManagedSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          ref="syncEditorHostRef"
          :descriptor="hSync.descriptor.value"
          :bridge="hSync.syncBridge"
        />
      </div>

      <!-- 非受管 sheet 的 OnlyOffice 模式（legacy 只读视图，无双向回写） -->
      <GtOnlyOfficeSheet
        v-else-if="currentMode === 'onlyoffice'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
        @fallback="onOoLoadFailed"
      />

      <!-- HTML 结构化视图 -->
      <template v-else>
        <!-- 底稿目录 -->
        <H1TabIndex
          v-if="currentSheet === 'H1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1A 程序表 -->
        <CycleTabProcedure
          v-else-if="currentSheet === 'H1A'"
          sheet-code="H1A"
          :html-data="props.htmlData"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
        />

        <!-- H1-1 审定表 -->
        <H1TabAdjudication
          v-else-if="currentSheet === 'H1-1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :html-data="resolvedHtmlData"
        />

        <!-- H1-2 明细表 -->
        <H1TabDetail
          v-else-if="currentSheet === 'H1-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-3 调整分录 -->
        <H1TabAdjustment
          v-else-if="currentSheet === 'H1-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-4 闲置检查 -->
        <H1TabIdleCheck
          v-else-if="currentSheet === 'H1-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-5 会计政策 -->
        <H1TabPolicyCheck
          v-else-if="currentSheet === 'H1-5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-6 分析表 -->
        <H1TabAnalysis
          v-else-if="currentSheet === 'H1-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-7 增加检查 -->
        <H1TabAdditionCheck
          v-else-if="currentSheet === 'H1-7'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :year="h1Year"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H1-8 减少检查 -->
        <H1TabDisposalCheck
          v-else-if="currentSheet === 'H1-8'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :year="h1Year"
        />

        <!-- H1-9 监盘计划 -->
        <H1TabStocktakePlan
          v-else-if="currentSheet === 'H1-9'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H1-10 盘点检查 -->
        <H1TabStocktakeCheck
          v-else-if="currentSheet === 'H1-10'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H1-11 监盘小结 -->
        <H1TabStocktakeSummary
          v-else-if="currentSheet === 'H1-11'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H1-12 折旧测算 (3分支：不含减值/含减值/多次减值，导入时按减值联动推荐) -->
        <template v-else-if="currentSheet === 'H1-12'">
          <div class="dep-branch-selector" style="margin-bottom:12px;padding:0 16px;display:flex;align-items:center;gap:12px;flex-wrap:wrap">
            <el-segmented
              v-model="depreciationBranch"
              :options="[
                { label: '不含减值-直线法', value: 'A' },
                { label: '含减值', value: 'B' },
                { label: '多次减值', value: 'C' },
              ]"
              size="small"
            />
            <span style="font-size:12px;color:var(--el-text-color-secondary)">
              三表联动：按资产减值余额/次数自动推荐分支；支持从 H1-2 或企业台账一键导入测算
            </span>
          </div>
          <H1TabDepreciationStraight
            v-if="depreciationBranch === 'A'"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            :period-end="h1PeriodEnd"
            @branch-change="onDepBranchChange"
          />
          <H1TabDepreciationImpair
            v-else-if="depreciationBranch === 'B'"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            :period-end="h1PeriodEnd"
            @branch-change="onDepBranchChange"
          />
          <H1TabDepreciationMulti
            v-else
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            :period-end="h1PeriodEnd"
            @branch-change="onDepBranchChange"
          />
        </template>

        <!-- H1-13 折旧分配（跨科目核对：类别×费用矩阵 → F5/D5/K8/K9/I6） -->
        <H1TabDepreciationAlloc
          v-else-if="currentSheet === 'H1-13'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :depreciation-by-category="depreciationForAlloc.byCategory"
          :depreciation-total="depreciationForAlloc.total"
        />

        <!-- H1-14 减值测算 -->
        <H1TabImpairment
          v-else-if="currentSheet === 'H1-14'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-15 可收回金额 -->
        <H1TabRecoverable
          v-else-if="currentSheet === 'H1-15'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-16 房屋建筑物权属 -->
        <H1TabTitleBuilding
          v-else-if="currentSheet === 'H1-16'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-17 运输设备权属 -->
        <H1TabTitleVehicle
          v-else-if="currentSheet === 'H1-17'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :html-data="props.htmlData"
          :period-end="h1PeriodEnd"
        />

        <!-- H1-18 关联交易 -->
        <H1TabRelatedParty
          v-else-if="currentSheet === 'H1-18'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-19 经营租出 -->
        <H1TabOperatingLease
          v-else-if="currentSheet === 'H1-19'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H1-20 融资租出 -->
        <H1TabFinanceLease
          v-else-if="currentSheet === 'H1-20'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- 附注披露（上市） -->
        <H1TabDisclosureListed
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === '附注上市'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :template-type="projectTemplateType"
          :report-scope="projectReportScope"
        />

        <!-- 附注披露（国企） -->
        <H1TabDisclosureSoe
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === '附注国企'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :template-type="projectTemplateType"
          :report-scope="projectReportScope"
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

      <!-- 复核对话与版本链 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtH1FixedAssets.vue — H1 固定资产底稿主入口
 *
 * sheetName prop v-if 分发到全部22个子组件，无内部 el-tabs。
 * 外层 GtWpRenderer 通过底稿目录行(chips)控制当前 sheet。
 * selfLoad: 当 htmlData prop 为 null 时自行调 render-config。
 * useVersionTrail: autoSnapshot on save。
 *
 * Spec: .kiro/specs/h1-fixed-assets/ Task 6.1
 * Requirements: 1.2-1.3, 17.1
 */
import { ref, computed, onMounted, onUnmounted, provide, toRef, inject, defineAsyncComponent, watch } from 'vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import http from '@/utils/http'
import { eventBus } from '@/utils/eventBus'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useH1CrossSheet } from './composables/useH1CrossSheet'
// Task 45 曾用 `usePilotBridgeAdapter`（零 API 空壳，见下方 hSync 注释）；现直接接统一双向桥。
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { useHSyncMode } from './composables/useHSyncMode'

/** H1 entry id（manifest 冻结值，与 `pilot_h1_grouped_dynamic.PILOT_ENTRY_ID` 逐字一致）。 */
const H1_SYNC_ENTRY_ID = 'xlsx/gt-h1-fixed-assets'
import {
  buildDetailSeedRows,
  seedH1DetailRows,
  H1_DETAIL_ROWS_ITEM,
  type H1FourTablePrefill,
} from './composables/h1FourTablePrefill'
import { useStagedPrefill } from './sync/stagedPrefill'
import { registerPendingFlusher } from './sync/pendingWrites'
import { resolveH1ProjectContext } from './composables/h1ProjectContext'
import CycleTabProcedure from './shared/CycleTabProcedure.vue'
import { pickHTbSourceCodes } from './composables/hCycleAccountScope'

// ─── Lazy-loaded 子组件 ──────────────────────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))

// core — H1TabIndex 非 lazy（底稿目录轻量，首屏必显）
import H1TabIndex from './h1/core/H1TabIndex.vue'
const H1TabAdjudication = defineAsyncComponent(() => import('./h1/core/H1TabAdjudication.vue'))
const H1TabDetail = defineAsyncComponent(() => import('./h1/core/H1TabDetail.vue'))
const H1TabAdjustment = defineAsyncComponent(() => import('./h1/core/H1TabAdjustment.vue'))
const H1TabAnalysis = defineAsyncComponent(() => import('./h1/core/H1TabAnalysis.vue'))
const H1TabDisclosureListed = defineAsyncComponent(() => import('./h1/core/H1TabDisclosureListed.vue'))
const H1TabDisclosureSoe = defineAsyncComponent(() => import('./h1/core/H1TabDisclosureSoe.vue'))

// inspection
const H1TabIdleCheck = defineAsyncComponent(() => import('./h1/inspection/H1TabIdleCheck.vue'))
const H1TabPolicyCheck = defineAsyncComponent(() => import('./h1/inspection/H1TabPolicyCheck.vue'))
const H1TabAdditionCheck = defineAsyncComponent(() => import('./h1/inspection/H1TabAdditionCheck.vue'))
const H1TabDisposalCheck = defineAsyncComponent(() => import('./h1/inspection/H1TabDisposalCheck.vue'))
const H1TabTitleBuilding = defineAsyncComponent(() => import('./h1/inspection/H1TabTitleBuilding.vue'))
const H1TabTitleVehicle = defineAsyncComponent(() => import('./h1/inspection/H1TabTitleVehicle.vue'))
const H1TabRelatedParty = defineAsyncComponent(() => import('./h1/inspection/H1TabRelatedParty.vue'))
const H1TabOperatingLease = defineAsyncComponent(() => import('./h1/inspection/H1TabOperatingLease.vue'))
const H1TabFinanceLease = defineAsyncComponent(() => import('./h1/inspection/H1TabFinanceLease.vue'))

// stocktake
const H1TabStocktakePlan = defineAsyncComponent(() => import('./h1/stocktake/H1TabStocktakePlan.vue'))
const H1TabStocktakeCheck = defineAsyncComponent(() => import('./h1/stocktake/H1TabStocktakeCheck.vue'))
const H1TabStocktakeSummary = defineAsyncComponent(() => import('./h1/stocktake/H1TabStocktakeSummary.vue'))

// depreciation
const H1TabDepreciationStraight = defineAsyncComponent(() => import('./h1/depreciation/H1TabDepreciationStraight.vue'))
const H1TabDepreciationImpair = defineAsyncComponent(() => import('./h1/depreciation/H1TabDepreciationImpair.vue'))
const H1TabDepreciationMulti = defineAsyncComponent(() => import('./h1/depreciation/H1TabDepreciationMulti.vue'))
const H1TabDepreciationAlloc = defineAsyncComponent(() => import('./h1/depreciation/H1TabDepreciationAlloc.vue'))

// impairment
const H1TabImpairment = defineAsyncComponent(() => import('./h1/impairment/H1TabImpairment.vue'))
const H1TabRecoverable = defineAsyncComponent(() => import('./h1/impairment/H1TabRecoverable.vue'))

// ─── Props & Emits ───────────────────────────────────────────────────────────
const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  year?: number
  htmlData?: any
  readonly?: boolean
}>()

const emit = defineEmits<{ (e: 'save'): void; (e: 'completed'): void; (e: 'navigate-sheet', sheetName: string): void }>()

// 目录卡片跳转（H1TabIndex → GtWpRenderer）
provide('jumpToSection', (sheetName: string) => emit('navigate-sheet', sheetName))

// ─── tbSourceCodes provide（voucher-attach-account-mapping-closure 任务 17）───
const _h1TbSourceCodes = computed(() => pickHTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _h1TbSourceCodes)

// ─── Runtime Boundary（须早于 dual-mode，供 autoSave 快照）──────────────────
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)
provide('h1VersionTrailRef', versionTrailRef)
provide('h1OpenVersionHistory', openVersionHistory)

// ─── State ───────────────────────────────────────────────────────────────────
const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })
const isLoading = ref(true)
const allResponses = ref<Map<string, any>>(new Map())
/** 合并 props.htmlData 与 selfLoad 的 render 元数据（含 TB 分类预填） */
const resolvedHtmlData = ref<any>(props.htmlData || null)

/** H1-12 → H1-13 按分类折旧额（跨 sheet computed） */
const { depreciationForAlloc } = useH1CrossSheet(allResponses)
const depreciationBranch = ref<'A' | 'B' | 'C'>('A')

/** 从 sheetName 提取编码 (H1/H1A/H1-1~H1-20/附注) */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  // 附注匹配
  // 注意：H1 源模板国企 sheet 名是「附注披露信息（国有企业）」——用的是「国有企业」
  // 而非其他循环的「国企」。只认「国企」会落到末尾 fallback 被误判成上市，
  // 导致国企 TAB 渲染上市组件（实测踩中）。故两种写法都要认。
  if (/附注.*上市|H1-note-listed/.test(name)) return '附注上市'
  if (/附注.*国企|附注.*国有|H1-note-soe/.test(name)) return '附注国企'
  if (/附注/.test(name)) return name.includes('国企') || name.includes('国有') ? '附注国企' : '附注上市'
  // 程序表
  const mA = name.match(/H1A/)
  if (mA) return 'H1A'
  // H1-N 编码（H1-1 到 H1-20）
  const m = name.match(/(H1-\d+)/)
  if (m) return m[1]
  // 底稿目录 H1（无后缀）
  if (/底稿目录/.test(name) || (/\bH1\b/.test(name) && !/H1-/.test(name) && !/H1A/.test(name))) return 'H1'
  return ''
})

// ─── 双模式切换（统一接桥，替代空壳 usePilotBridgeAdapter）─────────────────────
//
// 🔴 原实现是 `usePilotBridgeAdapter`，它的 docstring 声称「底层全部委派给 sync bridge」，
//    实现里却是：`switchMode()` 只置 `currentMode` + 写 localStorage（**零 API 调用**）、
//    `isOoAvailable` 硬编码 `ref(true)`、`ooConfig` 恒 `null`（自称「仅作兼容占位」）。
//    ⇒ H1 此前**没有**真双向回写：切 OO 渲染的是 legacy 只读 `GtOnlyOfficeSheet`，
//    切回 HTML 只是重读 store，OO 侧的编辑从未被 materialize / forcesave / apply 回来。
//    （同一诊断也写在 `sync/useD2SyncBridge.ts` 的模块头 —— D2 当时为此另建了真桥。）
//
// 🔴 H1 是全 H **唯一** `adapter_registered=True` 的 entry（契约 `h1.disposal_check` +
//    manifest capability=bidirectional）⇒ 后端早就通了，卡的一直是前端这层空壳。
const hSync = useHSyncMode({
  entryId: H1_SYNC_ENTRY_ID,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  currentCode: computed(() => currentSheet.value),
  isReadonly,
  flushHtml: async () => {
    // 🔴 原 `flushBeforeOo` 传的是 `scheduleAutoSnapshot()` —— 那不是 flush（见
    //    `flushPendingSaves` 的注释）。防抖窗口 800ms。
    await flushPendingSaves()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: H1_SYNC_ENTRY_ID,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: hSync.sheetKey.value,
    }
  },
  reloadHtml: async () => { await selfLoad() },
})

/** 模板 `ref="syncEditorHostRef"` 的落点 —— 直接复用桥里的 ref。 */
const syncEditorHostRef = hSync.syncHostRef
const isH1SyncManagedSheet = computed(() => hSync.isManagedSheet.value)
const modeOptions = hSync.modeOptions
const currentMode = hSync.renderMode

/**
 * C1：底稿目录 / 程序表不支持在线编辑。
 *
 * 🔴 表达成 computed + `lastNotice`，**不**做成 `modeOptions` 的 `disabled` ——
 *    切换器一旦 disabled，点击会被彻底吞掉（D4 已实证的 bug ③）。同 H2 的处置。
 */
const h1OnlineEditAllowed = computed(() => {
  const s = currentSheet.value
  return s !== '' && s !== 'H1' && !s.endsWith('A')
})

watch(currentMode, (mode) => {
  if (mode === 'onlyoffice' && !h1OnlineEditAllowed.value) {
    hSync.lastNotice.value = {
      text: '底稿目录与程序表没有可编辑的表格内容，不支持在线编辑。',
      type: 'warning',
    }
    void hSync.switchMode('html')
  }
})

/** legacy OO 组件加载失败的兜底（只对**非受管** sheet 生效）。 */
function onOoLoadFailed(): void {
  void hSync.switchMode('html')
}

/** 资产负债表日：供 H1-17 年检过期判定等 */
const h1PeriodEnd = computed(() => {
  const ctx = props.htmlData?.project_context ?? props.htmlData?.projectContext ?? {}
  return (
    ctx.period_end
    || ctx.audit_period_end
    || ctx.bs_date
    || props.htmlData?.period_end
    || ''
  ) as string
})

/**
 * 附注披露口径（权威变体源 = projects.template_type / report_scope，由 render project_context 注入）。
 * 上市披露表只能同步上市章节（五、22）、国企只能同步国企章节（八、22），不可混用。
 */
const h1ProjectContext = computed(() => resolveH1ProjectContext(props.htmlData))
const projectTemplateType = computed(() => h1ProjectContext.value.templateType)
const projectReportScope = computed(() => h1ProjectContext.value.reportScope)

// ─── 四表取数（灰度 H1_FOUR_TABLE_EXTRACTION_ENABLED，关闭时载荷不存在）────────
/** 后端 render 注入的四表取数载荷（明细/序时账增减/对方科目可用性） */
const fourTablePrefill = computed<H1FourTablePrefill | null>(() => {
  const hd: any = resolvedHtmlData.value || props.htmlData || {}
  return (hd.h1_four_table_prefill ?? hd.h1FourTablePrefill ?? null) as H1FourTablePrefill | null
})
provide('h1FourTablePrefill', fourTablePrefill)

/**
 * 打开底稿时放进本地 Map、还没保存的 H1-2 四表种子行。登记在 stagedPrefill：标题栏提示「有带入数据未保存」，
 * 点「保存带入的数据」按 Map 当前明细整表保存并立即发出（spec page-4xx-and-open-without-write R4.4）。
 * H1-2 第一次编辑经 persistResponse 整表保存时清除。
 */
const detailSeedStaged = useStagedPrefill({
  wpId: () => props.wpId,
  label: 'H1-2 固定资产明细',
  flush: async () => {
    if (isReadonly.value) return
    const raw = allResponses.value.get(H1_DETAIL_ROWS_ITEM)?.remark
    if (raw) persistResponse(H1_DETAIL_ROWS_ITEM, raw)
    await flushPendingSaves()
  },
})

/**
 * 四表取数 → H1-2 种子行（Persist_First，Req1.3 / Req6.2）
 * - 默认仅在 H1-2 明细为空时写入，绝不覆盖审计师已录数据
 * - force=true（「重新取数」）覆盖取数行，保留手工新增行
 */
function seedDetailFromFourTable(force = false, persist = true): number {
  if (isReadonly.value) return 0
  // 打开底稿时 persist=false：只放进内存，H1-2 第一次编辑整表保存（spec page-4xx-and-open-without-write R2）
  const seeded = seedH1DetailRows({
    responses: allResponses.value,
    seeds: buildDetailSeedRows(fourTablePrefill.value),
    force,
    persist,
    persistResponse,
  })
  if (!persist && !force && seeded > 0) detailSeedStaged.mark()
  return seeded
}
provide('h1SeedDetailFromFourTable', seedDetailFromFourTable)

/** 审计年度：优先 prop，其次从资产负债表日提取，最后回退当前年（供抽凭引擎） */
const h1Year = computed(() => {
  if (props.year) return props.year
  const m = /^(\d{4})/.exec(h1PeriodEnd.value || '')
  if (m) return Number(m[1])
  return null
})

const showHtmlToolbar = computed(() => {
  const s = currentSheet.value
  // 目录 sheet（H1）不显示工具栏（目录页无编辑对象）
  // 注：el-segmented 切换器独立于此 v-if，确保 OO 模式也能切回
  return s !== '' && s !== 'H1' && currentMode.value !== 'onlyoffice'
})

/** 双模式切换器是否可见（OO 模式也需要，否则无法切回结构化） */
const showModeSwitch = computed(() => {
  const s = currentSheet.value
  return s !== '' && s !== 'H1'
})

// ─── selfLoad ────────────────────────────────────────────────────────────────
/** 合并一个 responses 对象（{item_id: {...}}）到目标 Map */
function _mergeResponses(map: Map<string, any>, src: any): void {
  if (!src || typeof src !== 'object') return
  // 注入权威 item_id：dict 值缺 item_id 时以键补齐（否则保存 items 缺 item_id 触发 422）；v 自带 item_id 则以其为准
  for (const [k, v] of Object.entries(src)) map.set(k, (v && typeof v === 'object' && !Array.isArray(v)) ? { item_id: k, ...v } : { item_id: k, remark: v })
}

async function selfLoad(): Promise<void> {
  try {
    if (props.htmlData) {
      resolvedHtmlData.value = props.htmlData
      const map = new Map<string, any>()
      _mergeResponses(map, props.htmlData.allResponses)
      _mergeResponses(map, props.htmlData.responses_snapshot)
      if (map.size > 0) allResponses.value = map
    } else {
      const res = await http.get(`/api/workpapers/${props.wpId}/render-config`, {
        params: { force_component_type: 'h1-fixed-assets' },
        _silent: true,
      } as any)
      const data = res.data?.data || res.data
      // 顶层或首个 sheet 的 html_data 均可带 TB 预填
      const topHd = data?.html_data || data
      let mergedHd: any = topHd && typeof topHd === 'object' ? { ...topHd } : {}
      if (data?.sheets && Array.isArray(data.sheets)) {
        const map = new Map<string, any>()
        for (const sheet of data.sheets) {
          _mergeResponses(map, sheet.html_data?.allResponses)
          _mergeResponses(map, sheet.html_data?.responses_snapshot)
          const hd = sheet.html_data
          if (hd?.adjudication_category_prefill && !mergedHd.adjudication_category_prefill) {
            mergedHd = { ...mergedHd, ...hd }
          }
          if (hd?.tb_values && !mergedHd.tb_values) {
            mergedHd = { ...mergedHd, tb_values: hd.tb_values }
          }
        }
        allResponses.value = map
      }
      if (Object.keys(mergedHd).length) resolvedHtmlData.value = mergedHd
    }
  } catch (err) {
    console.warn('[GtH1FixedAssets] selfLoad failed:', err)
  } finally {
    isLoading.value = false
    const br = allResponses.value.get('H1-12-branch')?.remark
    if (br === 'A' || br === 'B' || br === 'C') depreciationBranch.value = br
  }
}

// ─── 子组件 save 持久化（H2/H7 范式：entry 未接持久化 → 补 persistResponse+provide） ──
// 子组件契约：inject('saveResponse')(itemId, value, opts?)。value 为字符串或对象（对象序列化进 remark）。
// 防抖 800ms 批量 PUT /checklist-responses，并乐观更新本地 Map；默认 conclusion=null，C6 等可显式传 conclusion。
const _saveTimers = new Map<string, ReturnType<typeof setTimeout>>()
function persistResponse(
  itemId: string,
  value: any,
  opts?: { conclusion?: string | null },
): void {
  if (!itemId || !props.wpId) return
  const strVal = value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null
  const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
  const conclusion = opts?.conclusion !== undefined ? opts.conclusion : null
  const updated = {
    ...existing,
    item_id: itemId,
    remark: strVal,
    ...(opts?.conclusion !== undefined ? { conclusion: opts.conclusion } : {}),
  }
  allResponses.value.set(itemId, updated)
  if (isReadonly.value) return
  // H1-2 整表保存（第一次编辑 / 「重新取数」/ 保存带入的数据）带走了内存里的种子行
  if (itemId === H1_DETAIL_ROWS_ITEM) detailSeedStaged.clear()
  const payload = { item_id: itemId, conclusion, remark: updated.remark ?? null }
  _pending.set(itemId, payload)
  const prev = _saveTimers.get(itemId)
  if (prev) clearTimeout(prev)
  _saveTimers.set(itemId, setTimeout(() => {
    _saveTimers.delete(itemId)
    _pending.delete(itemId)
    void _putResponses([payload])
  }, 800))
}

/**
 * 还在防抖窗口里、尚未发出的载荷（item_id → payload）。
 *
 * 🔴 原实现把载荷**只**闭包在 timer 回调里 ⇒ `clearTimeout` 之后无从重建，
 *    flush 只能丢弃。显式留一份，`flushPendingSaves` 才能「清防抖 + 立即发」。
 */
const _pending = new Map<string, { item_id: string; conclusion: string | null; remark: string | null }>()

function _putResponses(
  items: Array<{ item_id: string; conclusion: string | null; remark: string | null }>,
): Promise<unknown> {
  return http
    .put(`/api/workpapers/${props.wpId}/checklist-responses`, {
      project_id: props.projectId,
      items,
    })
    .then(() => { scheduleAutoSnapshot() })
    .catch((err: unknown) => console.warn('[GtH1] persistResponse failed:', err))
}

/**
 * 清防抖 + 立即落库，**await 到真正写完** —— 切「在线编辑」前的必经一步。
 *
 * 🔴 原 `usePilotBridgeAdapter` 的 `flushBeforeOo` 传的是
 *    `async () => { scheduleAutoSnapshot() }` —— 那**根本不是 flush**：它只排了一次版本
 *    快照，防抖窗口里的 800ms 编辑一格都没落库。materialize 出的 xlsx 会少掉那批改动
 *    且毫无提示。
 */
async function flushPendingSaves(): Promise<void> {
  for (const t of _saveTimers.values()) clearTimeout(t)
  _saveTimers.clear()
  if (_pending.size === 0) return
  const items = [..._pending.values()]
  _pending.clear()
  await _putResponses(items)
}
// 「保存带入的数据」逐个补存后经写入屏障等防抖：子页签（H1-1 / H1-13 等）补存走本宿主 800ms 防抖，这里让它立即发出并等写完
registerPendingFlusher(flushPendingSaves)

// ─── provide for child components ────────────────────────────────────────────
// openReviewDialog 由 Runtime Boundary(GtWpRenderer) 统一 provide，子组件 inject 命中祖先
provide('allResponses', allResponses)
provide('saveResponse', persistResponse)

// 复核圆点：GtReviewTrigger 依赖 getThreadDot/getRowDot 才渲染蓝/红点
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(toRef(props, 'wpId'))
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

function onDepBranchChange(b: 'A' | 'B' | 'C') {
  if (b === 'A' || b === 'B' || b === 'C') {
    depreciationBranch.value = b
    persistResponse('H1-12-branch', b)
  }
}

watch(depreciationBranch, (b) => {
  const cur = allResponses.value.get('H1-12-branch')?.remark
  if (cur !== b) persistResponse('H1-12-branch', b)
})

// ─── Lifecycle ───────────────────────────────────────────────────────────────

// 审定数变更 / 试算表更新 → 刷新 allResponses（各子 tab 含附注据此重算跨 sheet 取数）。
// 经 crossWpEventBridge 统一，无论源底稿走 window 还是 eventBus 都能命中。
let _refreshTimer: ReturnType<typeof setTimeout> | null = null
function _handleAdjudicatedRefresh(): void {
  if (_refreshTimer) clearTimeout(_refreshTimer)
  // 重新载入会冲掉只在内存里的四表种子行：载入后再放一次（仍不保存）
  _refreshTimer = setTimeout(() => { void selfLoad().then(() => { seedDetailFromFourTable(false, false) }) }, 400)
}

onMounted(() => {
  void selfLoad().then(() => { seedDetailFromFourTable(false, false) })
  // 版本追踪：已集成 useVersionTrail — createSnapshot 由保存流程触发

  // 附注/取数联动：审定数变更或 TB 更新时刷新（P1 — 修 H1 附注刷新 double no-op）
  eventBus.on('substantive:adjudicated', _handleAdjudicatedRefresh)
  eventBus.on('trial-balance:updated', _handleAdjudicatedRefresh)

  // C6 前置控制完成 → 持久化 H1A 前置状态（eventBus + window 双活通道；
  // 后端不广播 control:c6-completed topic，故不再订阅 SSE 死路径）
  eventBus.on('control:c6-completed' as any, _handleC6Completed)
  window.addEventListener('control:c6-completed', _handleC6CompletedWindow)
})

function _applyC6Prerequisite(payload?: any): void {
  const remark = `C6完成于 ${payload?.timestamp || new Date().toISOString()}`
  persistResponse('H1A-c6-prerequisite', remark, { conclusion: 'Y' })
}

function _handleC6Completed(payload?: any): void {
  _applyC6Prerequisite(payload)
}

function _handleC6CompletedWindow(e: Event): void {
  _applyC6Prerequisite((e as CustomEvent).detail)
}

onUnmounted(() => {
  if (_refreshTimer) clearTimeout(_refreshTimer)
  eventBus.off('substantive:adjudicated', _handleAdjudicatedRefresh)
  eventBus.off('trial-balance:updated', _handleAdjudicatedRefresh)
  eventBus.off('control:c6-completed' as any, _handleC6Completed)
  window.removeEventListener('control:c6-completed', _handleC6CompletedWindow)
  // 🔴 卸载前把 800ms 防抖窗口里那批改动落库（裸 clearTimeout 会静默丢掉它们 ——
  //    H9/H8/H6/H10 同源缺陷已修，这是同一条）。
  void flushPendingSaves()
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
const h1FEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => H1_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.h1-fixed-assets {
  width: 100%;
  min-height: 400px;
}

.loading-container {
  padding: 24px;
}

.h1-header-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

/*
 * 🔴 `height: 100%` 会被父级压成一条（D4 踩过）：OnlyOffice iframe 需要
 *    **确定**高度才撑得开，min-height 兜住父级无高度时的退化。
 */
.oo-container {
  width: 100%;
  min-height: 600px;
  height: calc(100vh - 200px);
}
</style>
