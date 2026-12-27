<template>
  <div class="h4-engineering-materials">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <!-- 顶部工具栏（双模式切换）— 目录页隐藏 -->
      <div v-if="currentSheet !== 'H4'" class="h4-header-toolbar">
        <!--
          v-model 而非 :model-value + @change：setter 走 useHSyncMode.switchMode，
          四分支保存协议在那里收口。
          🔴 也删掉了 `:disabled="!isOoAvailable && currentMode === 'html'"` ——
             健康未就绪时该条件恒真，整个切换器被锁死、点击被彻底忽略（D4 bug ③）。
             健康门禁已移进 switchMode（await 兜底 + 不可用时明确告知）。
        -->
        <el-segmented v-if="h4EEntrySync.presentation.value.showModeSwitch" v-model="currentMode" :options="modeOptions" size="small" />
        <el-tag v-if="isH4SyncManagedSheet" size="small" :type="hSync.syncStateTag.value.type">
          {{ hSync.syncStateTag.value.text }}
        </el-tag>
        <el-tag v-else-if="hSync.lastNotice.value" size="small" :type="hSync.lastNotice.value.type">
          {{ hSync.lastNotice.value.text }}
        </el-tag>
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-h4-engineering-materials" />
      </div>

      <!--
        受管 sheet（H4-2）的在线编辑 —— 统一双向宿主。
        🔴 `.oo-container` 必须有**确定高度**（D4 踩过 height:100% 被压成一条）。
      -->
      <div v-if="currentMode === 'onlyoffice' && isH4SyncManagedSheet" class="oo-container">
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
        <!-- 底稿目录 -->
        <H4TabIndex
          v-if="currentSheet === 'H4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4A 程序表（selfLoad；页名留空 ⇒ 程序表由服务端按底稿编码定位） -->
        <GtAProgramConsole
          v-else-if="currentSheet === 'H4A'"
          sheet-name=""
          :html-data="props.htmlData"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :readonly="isReadonly"
        />

        <!-- H4-1 审定表 -->
        <H4TabAdjudication
          v-else-if="currentSheet === 'H4-1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :html-data="props.htmlData"
        />

        <!-- 附注披露信息（上市公司） -->
        <H4TabDisclosureListed
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === '附注上市'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- 附注披露信息（国有企业） -->
        <H4TabDisclosureSoe
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === '附注国企'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H4-2 明细表 -->
        <H4TabDetail
          v-else-if="currentSheet === 'H4-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H4-3 调整分录汇总 -->
        <H4TabAdjustment
          v-else-if="currentSheet === 'H4-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
        />

        <!-- H4-4 增加检查表 -->
        <H4TabAdditionCheck
          v-else-if="currentSheet === 'H4-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :year="props.year"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4-5 减少检查表 -->
        <H4TabDisposalCheck
          v-else-if="currentSheet === 'H4-5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :year="props.year"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4-6A 监盘计划 -->
        <H4TabStocktakePlan
          v-else-if="currentSheet === 'H4-6A'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4-6 盘点检查表 -->
        <H4TabStocktakeCheck
          v-else-if="currentSheet === 'H4-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4-6B 监盘小结 -->
        <H4TabStocktakeSummary
          v-else-if="currentSheet === 'H4-6B'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4-7 减值测算表 -->
        <H4TabImpairment
          v-else-if="currentSheet === 'H4-7'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :sheet-name="props.sheetName || ''"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4-8 可收回金额测试表（HTML测算为主，OO对照） -->
        <H4TabRecoverable
          v-else-if="currentSheet === 'H4-8'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :sheet-name="props.sheetName || ''"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- H4-9 关联交易检查表 -->
        <H4TabRelatedParty
          v-else-if="currentSheet === 'H4-9'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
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
 * GtH4EngineeringMaterials.vue — H4 工程物资底稿主入口
 *
 * sheetName prop v-if 分发到全部12个子组件，无内部 el-tabs。
 * 外层 GtWpRenderer 通过底稿目录行(chips)控制当前 sheet。
 * selfLoad: 当 htmlData prop 为 null 时自行调 render-config。
 * useVersionTrail: autoSnapshot on save。
 * 双模式: HTML↔OnlyOffice切换+OO健康检查。
 *
 * Spec: .kiro/specs/h4-engineering-materials/ Task 1.1
 * Requirements: 1.1, 1.2, 1.6, 1.7, 1.8, 1.9
 */
import { ref, computed, onMounted, onBeforeUnmount, provide, toRef, inject, defineAsyncComponent, nextTick } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useH4FormData } from './composables/useH4FormData'
import { useHSyncMode } from './composables/useHSyncMode'
import { useH4CrossSheet } from './composables/useH4CrossSheet'
import { buildH4DetailSeedRows } from './composables/h4DetailPrefill'
import { pickHTbSourceCodes } from './composables/hCycleAccountScope'
import { eventBus } from '@/utils/eventBus'

// ─── Lazy-loaded 子组件 ──────────────────────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { readStoreProjection } from './sync/workpaperSyncApi'

/** H4 entry id（manifest 冻结值，与 `phase5_h4_engineering_materials.ENTRY_ID` 逐字一致）。 */
const H4_SYNC_ENTRY_ID = 'xlsx/gt-h4-engineering-materials'
// 版本 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载
const GtAProgramConsole = defineAsyncComponent(() => import('./GtCycleAProgramRouter.vue'))

// core
const H4TabIndex = defineAsyncComponent(() => import('./h4/core/H4TabIndex.vue'))
const H4TabAdjudication = defineAsyncComponent(() => import('./h4/core/H4TabAdjudication.vue'))
const H4TabDetail = defineAsyncComponent(() => import('./h4/core/H4TabDetail.vue'))
const H4TabAdjustment = defineAsyncComponent(() => import('./h4/core/H4TabAdjustment.vue'))
const H4TabDisclosureListed = defineAsyncComponent(() => import('./h4/core/H4TabDisclosureListed.vue'))
const H4TabDisclosureSoe = defineAsyncComponent(() => import('./h4/core/H4TabDisclosureSoe.vue'))

// inspection
const H4TabAdditionCheck = defineAsyncComponent(() => import('./h4/inspection/H4TabAdditionCheck.vue'))
const H4TabDisposalCheck = defineAsyncComponent(() => import('./h4/inspection/H4TabDisposalCheck.vue'))
const H4TabStocktakeCheck = defineAsyncComponent(() => import('./h4/inspection/H4TabStocktakeCheck.vue'))
const H4TabStocktakePlan = defineAsyncComponent(() => import('./h4/inspection/H4TabStocktakePlan.vue'))
const H4TabStocktakeSummary = defineAsyncComponent(() => import('./h4/inspection/H4TabStocktakeSummary.vue'))
const H4TabRelatedParty = defineAsyncComponent(() => import('./h4/inspection/H4TabRelatedParty.vue'))

// impairment
const H4TabImpairment = defineAsyncComponent(() => import('./h4/impairment/H4TabImpairment.vue'))
const H4TabRecoverable = defineAsyncComponent(() => import('./h4/impairment/H4TabRecoverable.vue'))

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

// ─── tbSourceCodes provide（voucher-attach-account-mapping-closure 任务 17）───
const _h4TbSourceCodes = computed(() => pickHTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _h4TbSourceCodes)

// ─── FormData（加载/保存/TB/回写） ────────────────────────────────────────────
const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })
const formData = useH4FormData({
  wpId: toRef(props, 'wpId') as any,
  projectId: toRef(props, 'projectId') as any,
})
const {
  isLoading,
  allResponses,
  tbValues,
  saveResponse,
  flushPending,
  // 注：writebackTrialBalance 已从 useH4FormData 移除（零消费死代码，此前 destructure 从不调用）；
  // TB 回写走 H4TabAdjudication 显式发布门。spec: tb-writeback-explicit-publish-gate Task 17。
  mergeHtmlData,
  selfLoad: formSelfLoad,
  loadAllResponses,
} = formData

// ─── 双模式 HTML ↔ OnlyOffice（统一接桥，替代 useH4DualMode）──────────────────
//
// H4-2（`明细表H4-2`）是受管表：受管 + 已接桥 ⇒ 渲染 `WorkpaperSyncEditorHost`，
// OO 侧改动经 forcesave 回写 store。其余 sheet 仍走 `GtOnlyOfficeSheet` 只读视图
// （受管面未覆盖，不得假称可双向，但**保留**可看 Excel）。
//
// 🔴 换掉 `useH4DualMode` 的两个理由：① 它不建桥 ⇒ OO 侧编辑回不到 HTML（假双向）；
//    ② 它的 `isOoAvailable` 被宿主用在 `:disabled` 上，健康检查未就绪时该条件恒真、
//       整个切换器被锁死、点击被彻底忽略（D4 已实证的 bug ③）。
//
// 🔴 载体是 `formdata_composable`（H9/H6/H8 都是 host_inline）⇒ flush 钩子取
//    `useH4FormData` 导出的 `flushPending`，不是宿主内联函数。
//    它本就是 `useH4DualMode` 的 `autoSave`，语义一致（清防抖 + 立即落库）。
const hSync = useHSyncMode({
  entryId: H4_SYNC_ENTRY_ID,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  currentCode: computed(() => currentSheet.value),
  isReadonly,
  flushHtml: async () => {
    // 不 flush 就把最后一批防抖内的编辑留在客户端，materialize 出的 xlsx 会少这批改动。
    await flushPending()
    const snap = await readStoreProjection({
      projectId: props.projectId,
      wpId: props.wpId,
      entryId: H4_SYNC_ENTRY_ID,
    })
    return {
      expectedRevision: snap.expectedRevision,
      projection: snap.projection,
      sheetKey: hSync.sheetKey.value,
    }
  },
  reloadHtml: async () => { await bootstrapLoad() },
})

/** 模板 `ref="syncEditorHostRef"` 的落点 —— 直接复用桥里的 ref（见 H9 宿主同款说明）。 */
const syncEditorHostRef = hSync.syncHostRef
const isH4SyncManagedSheet = computed(() => hSync.isManagedSheet.value)
const currentMode = hSync.renderMode
const modeOptions = hSync.modeOptions

/** 从 sheetName 提取编码 (H4/H4A/H4-1~H4-9/附注) */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  if (/附注.*上市/.test(name)) return '附注上市'
  if (/附注.*国企|附注.*国有/.test(name)) return '附注国企'
  if (/附注/.test(name)) return name.includes('国企') || name.includes('国有') ? '附注国企' : '附注上市'
  if (/H4A/.test(name)) return 'H4A'
  const m = name.match(/(H4-\d+[A-Z]?)/)
  if (m) return m[1]
  if (/底稿目录/.test(name) || (/\bH4\b/.test(name) && !/H4-/.test(name) && !/H4A/.test(name))) return 'H4'
  return ''
})

/** 合并 htmlData 或走 FormData selfLoad */
async function bootstrapLoad(): Promise<void> {
  try {
    if (props.htmlData) {
      mergeHtmlData(props.htmlData)
      // sheets 数组中的 tb_values 一并合并
      if (Array.isArray(props.htmlData.sheets)) {
        for (const sheet of props.htmlData.sheets) {
          if (sheet.html_data?.tb_values) mergeHtmlData(sheet.html_data)
          if (sheet.html_data?.responses_snapshot) mergeHtmlData(sheet.html_data)
        }
      }
      // 补充 checklist 全量（覆盖 snapshot 可能不全）
      try { await loadAllResponses() } catch { /* ignore */ }
      formData.isLoading.value = false
    } else {
      await formSelfLoad()
    }
  } catch (err) {
    console.warn('[GtH4EngineeringMaterials] bootstrapLoad failed:', err)
    formData.isLoading.value = false
  }
}

// ─── provide for child components ────────────────────────────────────────────
provide('allResponses', allResponses)
provide('h4TbValues', tbValues)


const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)
provide('h4VersionTrailRef', versionTrailRef)
provide('h4OpenVersionHistory', openVersionHistory)

/** 子组件 save：走 FormData，落库后触发版本快照 */
function persistResponse(itemId: string, value: any): void {
  if (!itemId) return
  if (isReadonly.value) {
    const strVal = value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null
    const existing = allResponses.value.get(itemId) || { item_id: itemId, conclusion: null, remark: null }
    allResponses.value.set(itemId, { ...existing, item_id: itemId, remark: strVal })
    return
  }
  void saveResponse(itemId, value).then(() => { scheduleAutoSnapshot() })
}
provide('saveResponse', persistResponse)

// 复核圆点：GtReviewTrigger 依赖 getThreadDot/getRowDot 才渲染蓝/红点
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
const { getThreadDot: h4GetThreadDot, getRowDot: h4GetRowDot } = useWorkpaperReviewThreads(toRef(props, 'wpId'))
provide('getThreadDot', h4GetThreadDot)
provide('getRowDot', h4GetRowDot)

// ─── CrossSheet 勾稽引擎（供全局告警 + 子组件消费） ────────────────────────────
const crossSheet = useH4CrossSheet(allResponses)
provide('h4CrossSheet', crossSheet)

// ─── 全局勾稽告警（主入口顶部展示，排除正在查看的对应 tab） ──────────────────
const globalAlerts = computed(() => {
  const alerts: Array<{ type: string; msg: string }> = []
  const sheet = currentSheet.value
  // 审定↔明细勾稽（H4-2 tab 内已显示，主入口排除）
  if (sheet !== 'H4-2') {
    const avd = crossSheet.adjudicationVsDetail.value
    if (!avd.isMatch && (crossSheet.adjudicationTotals.value.adjudicatedTotal !== 0 || crossSheet.detailTotal.value !== 0)) {
      alerts.push({ type: 'warning', msg: `H4-1 审定合计与 H4-2 明细合计差异 ${avd.diff.toLocaleString('zh-CN', { minimumFractionDigits: 2 })}` })
    }
  }
  return alerts
})

onMounted(() => {
  void bootstrapLoad().then(() => {
    // #2: 种子接线 — 灰度开启时从 detail_prefill 自动种子 H4-2 明细
    nextTick(() => {
      const prefill = props.htmlData?.detail_prefill
      const existingRemark = allResponses.value.get('H4-2-rows')?.remark
      const seedRows = buildH4DetailSeedRows(prefill, existingRemark)
      if (seedRows) {
        // 内存态写入（未编辑不落库，composable 的 watch 会消费）
        allResponses.value.set('H4-2-rows', {
          item_id: 'H4-2-rows',
          remark: JSON.stringify(seedRows),
          conclusion: null,
        })
      }
    })
  })
  window.addEventListener('tb:updated', _handleTbUpdated)
  window.addEventListener('substantive:adjudicated', _handleTbUpdated)
})

onBeforeUnmount(() => {
  window.removeEventListener('tb:updated', _handleTbUpdated)
  window.removeEventListener('substantive:adjudicated', _handleTbUpdated)
  void flushPending()
})

function _handleTbUpdated(e: Event) {
  const detail = (e as CustomEvent).detail
  if (
    !detail
    || !detail.accountCode
    || detail.accountCode === '1605'
    || detail.accountCode === '1604'
    || detail.wpCode === 'H4'
    || detail.wpCode === 'H2'
  ) {
    void bootstrapLoad()
  }
}
/**
 * 同步能力单源（spec workpaper-html-onlyoffice-bidirectional-writeback-closure
 * · task 3.5 / AC 1.4）：模式开关的可见性来自 entry 级三层事实（静态裁决 + 运行时
 * readiness + 真实验收），不由本宿主的局部判断决定。
 *
 * 🔴 声明位置在 setup 末尾是**有意**的：`useEntrySyncReadiness` 内部
 * `watch(..., { immediate: true })` 会在 setup 期立即读下面三个 getter，放在
 * `props` 之前会让 `props` 落在 TDZ 里（运行时 ReferenceError，静态门看不出来）。
 */
const h4EEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => H4_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.h4-engineering-materials {
  width: 100%;
  min-height: 400px;
}

.loading-container {
  padding: 24px;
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

.h4-header-toolbar {
  display: flex;
  align-items: center;
  padding: 8px 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-blank);
}
</style>
