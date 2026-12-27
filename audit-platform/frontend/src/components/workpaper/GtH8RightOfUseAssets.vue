<template>
  <div class="h8-right-of-use-assets">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <!-- H9联动状态指示栏 -->
      <div
        class="h8-h9-linkage-bar"
        :class="h9LinkageStatus.isConsistent ? 'status-green' : 'status-red'"
      >
        <span v-if="h9LinkageStatus.isConsistent">
          ✓ H8-H9联动一致
        </span>
        <span v-else>
          ⚠ {{ h9LinkageStatus.message }}
        </span>
      </div>

      <!-- P1-⑦ 全局 TB 勾稽告警（排除审定表 tab 自带核对，仅其他 sheet 显示） -->
      <el-alert
        v-if="hasTbReconcileWarning && currentSheet !== 'H8-1'"
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 8px"
      >
        <template #title>
          审定合计(净值) {{ adjNetAudited.toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }}
          ≠ 试算平衡表({{ tbReconcileCodeText }}净额) {{ tbAuditedRou?.toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }}，
          差异 {{ tbReconcileDiff?.toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }} 元
        </template>
      </el-alert>

      <!-- 顶部工具栏（双模式切换）— 目录页隐藏 -->
      <div v-if="currentSheet !== 'H8'" class="h8-header-toolbar">
        <!--
          🔴 原来只写了 `:model-value="currentMode"`，**没有任何 `@change` / v-model** ⇒
             这个切换器点了根本不会改模式，H8 的双模式是**死的**。改 v-model 后 setter
             走 `useHSyncMode.switchMode`，四分支保存协议在那里收口。
        -->
        <el-segmented v-if="h8REntrySync.presentation.value.showModeSwitch" v-model="currentMode" :options="modeOptions" size="small" />
        <el-tag v-if="isH8SyncManagedSheet" size="small" :type="hSync.syncStateTag.value.type">
          {{ hSync.syncStateTag.value.text }}
        </el-tag>
        <el-tag v-else-if="hSync.lastNotice.value" size="small" :type="hSync.lastNotice.value.type">
          {{ hSync.lastNotice.value.text }}
        </el-tag>
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-h8-right-of-use-assets" />
      </div>

      <!--
        受管 sheet（H8-2）的在线编辑 —— 统一双向宿主。
        🔴 `.oo-container` 必须有**确定高度**（D4 踩过 height:100% 被压成一条）。
      -->
      <div v-if="currentMode === 'onlyoffice' && isH8SyncManagedSheet" class="oo-container">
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
      />

      <!-- HTML 结构化视图 -->
      <template v-else>
        <!-- 底稿目录 H8 -->
        <H8TabIndex
          v-if="currentSheet === 'H8'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :h9-linkage-status="h9LinkageStatus.status"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8A 程序表（页名留空 ⇒ 程序表由服务端按底稿编码定位） -->
        <GtAProgramConsole
          v-else-if="currentSheet === 'H8A'"
          sheet-name=""
          :html-data="props.htmlData"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :readonly="isReadonly"
        />

        <!-- H8-1 审定表（四区块：原值/折旧/减值/净额 + H8-3 账项回写） -->
        <template v-else-if="currentSheet === 'H8-1'">
          <HiFourTableSourcePanel
            v-if="props.htmlData?.hi_extraction_enabled"
            :wp-code="'H8'"
            :segments="getHiExtractionSegments('H8')"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            @refresh-complete="selfLoad()"
          />
          <H8TabAdjudication
            @save="persistResponse"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            :html-data="props.htmlData"
          />
        </template>

        <!-- 附注披露信息（上市公司） -->
        <H8TabDisclosureListed
          v-else-if="currentSheet === '附注上市'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
        />

        <!-- 附注披露信息（国有企业） -->
        <H8TabDisclosureSoe
          v-else-if="currentSheet === '附注国企'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
        />

        <!-- H8-2 明细表（源模板58列→原值/折旧/减值4区段） -->
        <H8TabDetail
          v-else-if="currentSheet === 'H8-2'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-3 调整分录汇总（Excel列+调整分录模块双向联动+A13/H8-1） -->
        <H8TabAdjustment
          v-else-if="currentSheet === 'H8-3'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :year="props.year"
        />

        <!-- H8-4 租赁的识别（段落型90行：§1~5+提示抽屉） -->
        <H8TabLeaseIdentification
          v-else-if="currentSheet === 'H8-4'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-5 租赁期的确定（段落型52行） -->
        <H8TabLeaseTerm
          v-else-if="currentSheet === 'H8-5'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-6 使用权资产初始及后续计量（按年/按月双分支） -->
        <div v-else-if="currentSheet === 'H8-6'" class="h8-branch-container">
          <div class="h8-branch-selector">
            <el-segmented
              v-model="measurementBranch"
              :options="measurementBranchOptions"
              size="default"
            />
          </div>
          <H8TabMeasurementAnnual
            v-if="measurementBranch === '按年计量'"
            @save="persistResponse"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
          />
          <H8TabMeasurementMonthly
            v-else
            @save="persistResponse"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
          />
        </div>

        <!-- H8-7 租赁变更（100行11列） -->
        <H8TabLeaseModification
          v-else-if="currentSheet === 'H8-7'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-8 折旧测算表（不含减值/含减值双分支） -->
        <div v-else-if="currentSheet === 'H8-8'" class="h8-branch-container">
          <div class="h8-branch-selector">
            <el-segmented
              v-model="depreciationBranch"
              :options="depreciationBranchOptions"
              size="default"
              @change="onDepreciationBranchChange"
            />
            <span class="branch-hint">{{ depreciationBranch === '含减值' ? '已计提减值：按减值日分段重算月折旧' : '未计提减值：直线法全期同率' }}</span>
          </div>
          <H8TabDepreciationNoImpair
            v-if="depreciationBranch === '不含减值'"
            @save="persistResponse"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            :branch="depreciationBranch"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
          />
          <H8TabDepreciationWithImpair
            v-else
            @save="persistResponse"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            :branch="depreciationBranch"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
          />
        </div>

        <!-- H8-9 折旧分配分析表 -->
        <H8TabDepreciationAlloc
          v-else-if="currentSheet === 'H8-9'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-10 减值测算表 -->
        <H8TabImpairment
          v-else-if="currentSheet === 'H8-10'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-11 可收回金额测试表 -->
        <H8TabRecoverable
          v-else-if="currentSheet === 'H8-11'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-12 减少检查表（租赁终止） -->
        <H8TabDisposalCheck
          v-else-if="currentSheet === 'H8-12'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-13 简化处理的租赁检查表 -->
        <H8TabSimplifiedCheck
          v-else-if="currentSheet === 'H8-13'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H8-14 关联交易检查表 -->
        <H8TabRelatedParty
          v-else-if="currentSheet === 'H8-14'"
          @save="persistResponse"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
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
 * GtH8RightOfUseAssets.vue — H8 使用权资产底稿主入口
 *
 * sheetName prop v-if 分发到18个子组件，无内部 el-tabs。
 * 外层 GtWpRenderer 通过底稿目录行(chips)控制当前 sheet。
 * selfLoad: 当 htmlData prop 为 null 时自行调 render-config。
 * H9联动状态栏: 初始计量一致→绿色；不一致→红色告警。
 * H8-6分支选择器: el-segmented("按年计量"/"按月计量")
 * H8-8分支选择器: el-segmented("不含减值"/"含减值")
 * useVersionTrail: autoSnapshot on save。
 * 双模式: HTML↔OnlyOffice切换。
 *
 * 科目: 1901使用权资产（借方/资产类）+ 累计折旧（贷方/备抵类）
 * CAS21核心: H8=H9+直接费用-激励
 *
 * Spec: .kiro/specs/h8-right-of-use-assets/ Task 1.1
 * Requirements: 1.1-1.10
 */
import { ref, computed, watch, onMounted, onBeforeUnmount, provide, toRef, defineAsyncComponent, inject} from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import http from '@/utils/http'
import { eventBus } from '@/utils/eventBus'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useH8CrossSheet } from './composables/useH8CrossSheet'
import HiFourTableSourcePanel from './shared/HiFourTableSourcePanel.vue'
import { getHiExtractionSegments } from './composables/hiExtractionSegments'
import { h8Scope, pickHTbSourceCodes } from './composables/hCycleAccountScope'
import { buildHSeedRowIds } from './composables/hSeedRowIdentity'

// ─── Lazy-loaded 子组件 ──────────────────────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { useHSyncMode } from './composables/useHSyncMode'
import { roundCents } from '@/utils/decimal'

/** H8 entry id（manifest 冻结值，与 `phase5_h8_right_of_use_assets.ENTRY_ID` 逐字一致）。 */
const H8_SYNC_ENTRY_ID = 'xlsx/gt-h8-right-of-use-assets'
const GtWpVersionTrail = defineAsyncComponent(() => import('./version-trail/GtWpVersionTrail.vue'))
const GtAProgramConsole = defineAsyncComponent(() => import('./GtCycleAProgramRouter.vue'))

// core/
const H8TabIndex = defineAsyncComponent(() => import('./h8/core/H8TabIndex.vue'))
const H8TabAdjudication = defineAsyncComponent(() => import('./h8/core/H8TabAdjudication.vue'))
const H8TabDetail = defineAsyncComponent(() => import('./h8/core/H8TabDetail.vue'))
const H8TabAdjustment = defineAsyncComponent(() => import('./h8/core/H8TabAdjustment.vue'))
const H8TabDisclosureListed = defineAsyncComponent(() => import('./h8/core/H8TabDisclosureListed.vue'))
const H8TabDisclosureSoe = defineAsyncComponent(() => import('./h8/core/H8TabDisclosureSoe.vue'))

// lease-judgment/
const H8TabLeaseIdentification = defineAsyncComponent(() => import('./h8/lease-judgment/H8TabLeaseIdentification.vue'))
const H8TabLeaseTerm = defineAsyncComponent(() => import('./h8/lease-judgment/H8TabLeaseTerm.vue'))
const H8TabLeaseModification = defineAsyncComponent(() => import('./h8/lease-judgment/H8TabLeaseModification.vue'))

// measurement/
const H8TabMeasurementAnnual = defineAsyncComponent(() => import('./h8/measurement/H8TabMeasurementAnnual.vue'))
const H8TabMeasurementMonthly = defineAsyncComponent(() => import('./h8/measurement/H8TabMeasurementMonthly.vue'))

// depreciation/
const H8TabDepreciationNoImpair = defineAsyncComponent(() => import('./h8/depreciation/H8TabDepreciationNoImpair.vue'))
const H8TabDepreciationWithImpair = defineAsyncComponent(() => import('./h8/depreciation/H8TabDepreciationWithImpair.vue'))
const H8TabDepreciationAlloc = defineAsyncComponent(() => import('./h8/depreciation/H8TabDepreciationAlloc.vue'))

// impairment/
const H8TabImpairment = defineAsyncComponent(() => import('./h8/impairment/H8TabImpairment.vue'))
const H8TabRecoverable = defineAsyncComponent(() => import('./h8/impairment/H8TabRecoverable.vue'))

// inspection/
const H8TabDisposalCheck = defineAsyncComponent(() => import('./h8/inspection/H8TabDisposalCheck.vue'))
const H8TabSimplifiedCheck = defineAsyncComponent(() => import('./h8/inspection/H8TabSimplifiedCheck.vue'))
const H8TabRelatedParty = defineAsyncComponent(() => import('./h8/inspection/H8TabRelatedParty.vue'))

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

const emit = defineEmits<{
  (e: 'save'): void
  (e: 'completed'): void
  (e: 'navigate-sheet', sheetName: string): void
}>()

// ─── tbSourceCodes provide（voucher-attach-account-mapping-closure 任务 17）───
const _h8TbSourceCodes = computed(() => pickHTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _h8TbSourceCodes)

// ─── State ───────────────────────────────────────────────────────────────────
const isReadonly = computed(() => !!props.readonly)
const isLoading = ref(true)
const allResponses = ref<Map<string, any>>(new Map())

// ─── H8-6 分支选择器（按年计量/按月计量） ────────────────────────────────────
const measurementBranch = ref<string>('按年计量')
const measurementBranchOptions = ['按年计量', '按月计量']

// ─── H8-8 分支选择器（不含减值/含减值） ──────────────────────────────────────
const depreciationBranch = ref<string>('不含减值')
const depreciationBranchOptions = ['不含减值', '含减值']

function hydrateDepreciationBranch() {
  const item = allResponses.value.get('H8-8-branch')
  const raw = item?.remark ?? item?.conclusion
  if (raw === '含减值' || raw === '不含减值') depreciationBranch.value = raw
}
watch(allResponses, hydrateDepreciationBranch, { immediate: true })

function onDepreciationBranchChange(val: string | number | boolean) {
  const b = val === '含减值' ? '含减值' : '不含减值'
  depreciationBranch.value = b
  persistResponse('H8-8-branch', b)
}

// ─── H9联动状态（与 useH8CrossSheet 统一多键兜底）────────────────────────────
const { h8VsH9Linkage } = useH8CrossSheet(allResponses)
const h9LinkageStatus = computed(() => {
  const link = h8VsH9Linkage.value
  // Index 用 consistent|inconsistent|unknown 三态
  if (!link.isConsistent && /未加载/.test(link.message)) {
    return { isConsistent: true, diff: 0, message: link.message, status: 'unknown' as const }
  }
  return {
    isConsistent: link.isConsistent,
    diff: link.diff,
    message: link.message,
    status: (link.isConsistent ? 'consistent' : 'inconsistent') as 'consistent' | 'inconsistent',
  }
})

// ─── P1-⑤+⑦ TB 勾稽告警（审定合计 vs 使用权资产 TB 审定净额） ────────────────
/**
 * 告警文案里的科目码。
 *
 * 🔴 原写死 `1901`（待处理财产损溢，K2 `BS-014` 域）—— 浏览器实测看到
 * 「≠ 试算平衡表(1901净额)」直接展示给审计师，破坏逻辑追溯。
 * 真族是 `1641/1651`（原值）− `1642/1652`（累计折旧），且**逐项目互斥**
 * ⇒ 只能取 render 下发的 `tb_source_codes`，未下发时退回 scope 双族兜底码。
 */
const tbReconcileCodeText = computed<string>(() => {
  const src =
    props.htmlData?.project_context?.tb_source_codes ?? props.htmlData?.tb_source_codes ?? null
  const gross = h8Scope.slotCodes(src, 'gross')
  const dep = h8Scope.slotCodes(src, 'accum_dep')
  return `${gross.join('/')}−${dep.join('/')}`
})

/** 从 htmlData.tb_values (render 策略产出) 读试算平衡表数 */
const tbAuditedRou = computed<number | null>(() => {
  const tv = props.htmlData?.tb_values
  if (!tv) return null
  const v = Number(tv.rou_asset_audited ?? 0) - Math.abs(Number(tv.rou_dep_audited ?? 0))
  return v !== 0 || Number(tv.rou_asset_audited ?? 0) !== 0 ? v : null
})

/** 审定表 H8-1 净值审定合计（从跨表键读取） */
const adjNetAudited = computed<number>(() => {
  const raw = allResponses.value.get('H8-1-net-audited-total')
  if (raw?.remark != null) return Number(raw.remark) || 0
  if (raw?.conclusion != null) return Number(raw.conclusion) || 0
  return 0
})

/** TB 核对差异（仅 TB 有值时才计算） */
const tbReconcileDiff = computed<number | null>(() => {
  if (tbAuditedRou.value == null) return null
  return roundCents(adjNetAudited.value - tbAuditedRou.value)
})

const hasTbReconcileWarning = computed(() =>
  tbReconcileDiff.value != null && Math.abs(tbReconcileDiff.value) > 1,
)

// ─── 双模式切换（统一接桥）────────────────────────────────────────────────────
//
// 🔴 原实现是**裸 ref + 静态数组**：`currentMode` 只改本地状态、`modeOptions` 连
//    OnlyOffice 健康检查都没有 ⇒ ①OO 侧编辑回不到 HTML（假双向）②服务不可用时点进去
//    才发现空白。两点都随 `useHSyncMode` 一并消除。
//
// H8-2（`明细表H8-2`）是受管表：受管 + 已接桥 ⇒ 渲染 `WorkpaperSyncEditorHost`，
// OO 侧改动经 forcesave 回写 store。其余 sheet 仍走 `GtOnlyOfficeSheet` 只读视图
// （受管面未覆盖，不得假称可双向，但**保留**可看 Excel）。
const hSync = useHSyncMode({
  entryId: H8_SYNC_ENTRY_ID,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  currentCode: computed(() => currentSheet.value),
  isReadonly,
  flushHtml: async () => {
    await flushPendingSaves()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: H8_SYNC_ENTRY_ID,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: hSync.sheetKey.value,
    }
  },
  // 打服务端而不是用 props.htmlData 快照 —— 快照是切 OO 之前的，会让 UI 假旧。
  reloadHtml: async () => { await reloadFromServer() },
})

/** 模板 `ref="syncEditorHostRef"` 的落点 —— 直接复用桥里的 ref（见 H9 宿主同款说明）。 */
const syncEditorHostRef = hSync.syncHostRef
const isH8SyncManagedSheet = computed(() => hSync.isManagedSheet.value)
const currentMode = hSync.renderMode
const modeOptions = hSync.modeOptions

// ─── 项目适用准则（供披露表判定变体） ────────────────────────────────────────
// 适用准则：本 sheet html_data > runtime context（scaffold 从 render-config 顶层注入）；
// 两者都缺时才从 template_type 派生（后端 Step 9.5 注入失败的兜底）。
const hostApplicableStandards = useHostApplicableStandards({
  htmlData: () => props.htmlData,
})
const applicableStandards = computed<string[]>(() => {
  if (hostApplicableStandards.value.length) return hostApplicableStandards.value
  const tt = props.htmlData?.project_context?.template_type
  return tt ? [`${tt}_standalone`] : []
})

// ─── sheetName → 编码提取 ────────────────────────────────────────────────────
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  // 附注匹配
  if (/附注.*上市/.test(name)) return '附注上市'
  if (/附注.*国企|附注.*国有/.test(name)) return '附注国企'
  if (/附注/.test(name)) return name.includes('国企') || name.includes('国有') ? '附注国企' : '附注上市'
  // 程序表
  if (/H8A/.test(name)) return 'H8A'
  // H8-N 编码（H8-1 到 H8-14）
  const m = name.match(/(H8-\d+)/)
  if (m) return m[1]
  // 底稿目录 H8（无后缀）
  if (/底稿目录/.test(name) || (/\bH8\b/.test(name) && !/H8-/.test(name) && !/H8A/.test(name))) return 'H8'
  return ''
})

// ─── selfLoad / reloadFromServer ─────────────────────────────────────────────
function _mergeResponses(map: Map<string, any>, src: any): void {
  if (!src || typeof src !== 'object') return
  // 注入权威 item_id：dict 值缺 item_id 时以键补齐（否则保存 items 缺 item_id 触发 422）；v 自带 item_id 则以其为准
  for (const [k, v] of Object.entries(src)) map.set(k, (v && typeof v === 'object' && !Array.isArray(v)) ? { item_id: k, ...v } : { item_id: k, remark: v })
}

/** 强制从服务端拉最新 checklist（忽略父级 htmlData 快照）— IE 导入后必用 */
async function fetchResponsesFromServer(): Promise<Map<string, any>> {
  const res = await http.get(`/api/workpapers/${props.wpId}/render-config`, {
    params: { force_component_type: 'h8-right-of-use-assets' },
    _silent: true,
  } as any)
  const data = res.data?.data || res.data
  const map = new Map<string, any>()
  if (data?.sheets && Array.isArray(data.sheets)) {
    for (const sheet of data.sheets) {
      _mergeResponses(map, sheet.html_data?.allResponses)
      _mergeResponses(map, sheet.html_data?.responses_snapshot)
    }
  }
  return map
}

async function selfLoad(): Promise<void> {
  try {
    if (props.htmlData) {
      // 从父级透传的 htmlData 中提取 responses（首屏快路径）
      const map = new Map<string, any>()
      _mergeResponses(map, props.htmlData.allResponses)
      _mergeResponses(map, props.htmlData.responses_snapshot)

      // P1-⑤ 种子 TB 核对数据到 allResponses（仅无持久化时）
      const tv = props.htmlData?.tb_values
      if (tv) {
        const tbSeedKey = 'H8-adj-tb-amount-ending'
        if (!map.has(tbSeedKey)) {
          const rouNet = Number(tv.rou_asset_closing ?? 0) - Math.abs(Number(tv.rou_dep_closing ?? 0))
          map.set(tbSeedKey, { item_id: tbSeedKey, remark: String(rouNet), conclusion: null })
        }
        const tbSeedOpening = 'H8-adj-tb-amount-opening'
        if (!map.has(tbSeedOpening)) {
          const rouNetOpening = Number(tv.rou_asset_opening ?? 0) - Math.abs(Number(tv.rou_dep_opening ?? 0))
          map.set(tbSeedOpening, { item_id: tbSeedOpening, remark: String(rouNetOpening), conclusion: null })
        }
      }

      // P1-⑥ 明细表种子预填（从 tb_balance 叶子子科目，仅 H8-2-rows 空时填入）
      // 🔴 BP-5 修复：写入目标从 H8-2-detail-prefill → H8-2-rows（真实主键）
      // 🔴 BP-6 修复：行身份从 seed-${idx}（数组下标）→ 稳定业务标识（科目编码）
      const dp = props.htmlData?.detail_prefill
      if (Array.isArray(dp) && dp.length > 0 && !map.has('H8-2-rows')) {
        const seedRowIds = buildHSeedRowIds(dp.map((item: any) => item?.account_code))
        const seedRows = dp.map((item: any, idx: number) => ({
          rowId: seedRowIds[idx],
          category: String(item.account_name || '').replace(/使用权资产[-—_·]?/, '').trim() || '未分类',
          contractNo: '',
          assetName: String(item.account_name || ''),
          costBeginUnadj: Number(item.opening ?? 0),
          costEndUnadj: Number(item.closing ?? 0),
          costIncreaseUnadj: Number(item.debit ?? 0),
          costDecreaseUnadj: Number(item.credit ?? 0),
          _source: item.source || `TB('${item.account_code}')`,
        }))
        map.set('H8-2-rows', { item_id: 'H8-2-rows', remark: JSON.stringify(seedRows), conclusion: null })
      }

      if (map.size > 0) allResponses.value = map
    } else {
      allResponses.value = await fetchResponsesFromServer()
    }
  } catch (err) {
    console.warn('[GtH8RightOfUseAssets] selfLoad failed:', err)
  } finally {
    isLoading.value = false
  }
}

/** IE 导入 / 跨表事件后：必须打服务端，避免 htmlData 快照导致 UI 假旧 */
async function reloadFromServer(): Promise<void> {
  try {
    allResponses.value = await fetchResponsesFromServer()
  } catch (err) {
    console.warn('[GtH8RightOfUseAssets] reloadFromServer failed:', err)
  }
}

// ─── 子组件 save 持久化（Bug C 修复：子 tab emit('save') 此前无人接线 → 数据不落库） ──
// 子组件契约：emit('save', itemId, value)。value 为字符串或对象（对象序列化进 remark）。
// 防抖 800ms 批量 PUT /checklist-responses，并乐观更新本地 Map 供 selfLoad/跨表读取。
const _saveTimers = new Map<string, ReturnType<typeof setTimeout>>()
/**
 * 待落库项（itemId → 本次要 PUT 的值）。
 *
 * 🔴 存在理由与 H9 宿主同款：`flushPendingSaves()` 必须能在**防抖窗口内**把同一批值
 *    立即写出去。原实现把值捕获在 `setTimeout` 闭包里，外部无从取用 ⇒ 切「在线编辑」时
 *    最后不到 800ms 的编辑会留在客户端，materialize 出的 xlsx 少这批改动（静默丢数据）。
 */
const _pendingSaves = new Map<string, { conclusion: string | null; remark: string | null }>()

/** 真正打端点（防抖到点与 flush 共用这一条路径，避免两处写法漂移）。 */
async function _dispatchPendingSave(itemId: string): Promise<void> {
  const payload = _pendingSaves.get(itemId)
  if (!payload) return
  _pendingSaves.delete(itemId)
  try {
    await http.put(`/api/workpapers/${props.wpId}/checklist-responses`, {
      project_id: props.projectId,
      items: [{ item_id: itemId, conclusion: payload.conclusion, remark: payload.remark }],
    })
  } catch (err: unknown) {
    console.warn('[GtH8] persistResponse failed:', itemId, err)
  }
}

function persistResponse(itemId: string, value: any): void {
  if (!itemId || !props.wpId) return
  const strVal = value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null
  const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
  const updated = { ...existing, item_id: itemId, remark: strVal }
  // 替换 Map 引用以触发依赖 allResponses 的 computed / watch
  const next = new Map(allResponses.value)
  next.set(itemId, updated)
  allResponses.value = next
  if (isReadonly.value) return
  _pendingSaves.set(itemId, {
    conclusion: updated.conclusion ?? null,
    remark: updated.remark ?? null,
  })
  const prev = _saveTimers.get(itemId)
  if (prev) clearTimeout(prev)
  _saveTimers.set(itemId, setTimeout(() => {
    _saveTimers.delete(itemId)
    void _dispatchPendingSave(itemId)
  }, 800))
}

/**
 * 清防抖 + 立即落库，**await 到真正写完**。切「在线编辑」前的必经一步。
 *
 * 已保存 ⇒ `_pendingSaves` 为空 ⇒ 本函数是零请求空转，切换耗时只剩桥的 materialize；
 * 未保存才在这里付出一次 PUT（正是「切换时保存」）。
 */
async function flushPendingSaves(): Promise<void> {
  for (const t of _saveTimers.values()) clearTimeout(t)
  _saveTimers.clear()
  await Promise.all([..._pendingSaves.keys()].map((id) => _dispatchPendingSave(id)))
}

// ─── provide for child components ────────────────────────────────────────────
// 复核对话由 GtWpRenderer Runtime Boundary 统一 provide，此处 inject 后 re-provide
// 使 H8 子 tab 的 GtReviewTrigger 正常工作
const runtimeOpenReview = inject<((sectionId: string, sectionLabel?: string) => void) | undefined>('openReviewDialog', undefined)
provide('openReviewDialog', runtimeOpenReview ?? (() => {}))

// 复核圆点：useWorkpaperReviewThreads provide getThreadDot/getRowDot
const wpIdRef = computed(() => props.wpId)
const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(wpIdRef)
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

provide('allResponses', allResponses)
provide('saveResponse', persistResponse)
provide('h8ReloadAll', reloadFromServer)

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供，不再本地重复接线 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)
provide('h8VersionTrailRef', versionTrailRef)
provide('h8OpenVersionHistory', openVersionHistory)

// ─── EventBus: H9联动 + TB/审定数刷新 ───────────────────────────────────────
function _handleH9Updated(): void {
  // H9租赁负债数据更新时刷新H8，保持联动数据同步
  void reloadFromServer()
}

function _handleH9PaymentUpdated(): void {
  // H9付款计划/摊销表变更时刷新H8（影响折旧测算和初始计量校验）
  void reloadFromServer()
}

function _handleTbUpdated(): void {
  // TB更新(科目1901相关)触发刷新
  void reloadFromServer()
}

// ─── Lifecycle ───────────────────────────────────────────────────────────────
onMounted(() => {
  void selfLoad()
  // Subscribe via eventBus（crossWpEventBridge 双向桥接 window↔eventBus）
  eventBus.on('tb:updated', _handleTbUpdated)
  eventBus.on('substantive:adjudicated', _handleTbUpdated)
  eventBus.on('h9:liability-updated', _handleH9Updated)
  eventBus.on('h9:lease-payment-updated', _handleH9PaymentUpdated)
})

onBeforeUnmount(() => {
  eventBus.off('tb:updated', _handleTbUpdated)
  eventBus.off('substantive:adjudicated', _handleTbUpdated)
  eventBus.off('h9:liability-updated', _handleH9Updated)
  eventBus.off('h9:lease-payment-updated', _handleH9PaymentUpdated)
  // 🔴 同 H9：裸 `clearTimeout` 会丢掉防抖窗口内那批值，必须走 flush。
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
const h8REntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => H8_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.h8-right-of-use-assets {
  padding: 0;
}

.loading-container {
  padding: 24px;
}

.h8-h9-linkage-bar {
  padding: 8px 16px;
  border-radius: 4px;
  margin-bottom: 12px;
  font-size: var(--wp-font-size, 13px);
  font-weight: 500;
}

.h8-h9-linkage-bar.status-green {
  background: #f0f9eb;
  color: #67c23a;
  border: 1px solid #e1f3d8;
}

.h8-h9-linkage-bar.status-red {
  background: #fef0f0;
  color: #f56c6c;
  border: 1px solid #fde2e2;
}

.h8-header-toolbar {
  display: flex;
  align-items: center;
  margin-bottom: 12px;
  gap: 12px;
}

/**
 * 统一双向宿主的容器。
 *
 * 🔴 必须给**确定高度**，不能用 `height: 100%`：本组件根节点是 auto 高度，`100%` 解析成
 *    父级内容高度（此刻为 0）⇒ 编辑器被压成一条，看起来像没加载。D4 踩过一次。
 */
.oo-container {
  min-height: 600px;
  height: calc(100vh - 200px);
}

.h8-branch-container {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.h8-branch-selector {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
  flex-wrap: wrap;
}

.branch-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
