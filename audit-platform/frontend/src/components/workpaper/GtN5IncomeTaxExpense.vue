<template>
  <div class="n5-income-tax-expense">
    <div v-if="isLoading" class="loading-container"><el-skeleton :rows="8" animated /></div>
    <template v-else>
      <div v-if="isHtmlSheet && currentSheet !== 'N5' && currentSheet !== '底稿目录'" class="n5-income-tax-expense-toolbar">
        <el-segmented
          v-if="n5IEntrySync.presentation.value.showModeSwitch"
          :model-value="currentSheet === 'N5-2' ? syncRenderMode : dualMode.currentMode.value"
          :options="dualMode.modeOptions"
          size="small"
          @change="onN5ModeChange"
        />
        <el-tag v-if="!dualMode.isOoAvailable.value" size="small" type="warning">OO不可用</el-tag>
        <!--
          AC 1.4 的「可操作原因」—— 未注册 adapter 却给出可点的模式切换时必须常显。
          spec: n2-n5-json-table-identity-and-cross-entry-readonly（BP-7，与 canary 同形）
        -->
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-n5-income-tax-expense" />
      </div>

      <!-- N5-2 受管明细走同步桥 -->
      <div v-if="isHtmlSheet && currentSheet === 'N5-2' && syncRenderMode === 'onlyoffice'" class="oo-container">
        <WorkpaperSyncEditorHost
          v-if="syncOoDescriptor"
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
      </div>
      <GtOnlyOfficeSheet
        v-else-if="isHtmlSheet && currentMode === 'onlyoffice'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
        @fallback="dualMode.onOoLoadFailed"
      />

      <!-- N5A 程序表 → OnlyOffice fallback -->
      <GtOnlyOfficeSheet
        v-else-if="currentSheet === 'N5A'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- N3A 原底稿 → skip，走 OnlyOffice fallback -->
      <GtOnlyOfficeSheet
        v-else-if="currentSheet === 'N3A'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- 底稿目录 -->
      <N5TabIndex
        v-else-if="currentSheet === 'N5' || currentSheet === '底稿目录'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-1 审定表（损益类，36公式，当期+递延） -->
      <N5TabAdjudication
        v-else-if="currentSheet === 'N5-1'"
        :all-responses="allResponsesRef"
        :wp-id="wpIdRef"
        :project-id="projectIdRef"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-2 明细表（38×10，8公式） -->
      <N5TabDetail
        v-else-if="currentSheet === 'N5-2'"
        :key="n5DetailReloadKey"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-3 调整分录 -->
      <N5TabAdjustment
        v-else-if="currentSheet === 'N5-3'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-4 当期所得税费用计算表（82×7，核心） -->
      <N5TabCurrentTaxCalc
        v-else-if="currentSheet === 'N5-4'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-5 纳税调整明细表（107×8，虚拟滚动） -->
      <N5TabTaxAdjustment
        v-else-if="currentSheet === 'N5-5'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-6 税收优惠明细表（54×6，10公式） -->
      <N5TabTaxBenefit
        v-else-if="currentSheet === 'N5-6'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-6-1 加计扣除研发费用情况明细表（43×7，17公式） -->
      <N5TabRdSuperDeduction
        v-else-if="currentSheet === 'N5-6-1'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-6-2 高新技术企业认定条件检查表（18×13） -->
      <N5TabHighTechCheck
        v-else-if="currentSheet === 'N5-6-2'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-7 财产损失明细表（15×7，12公式） -->
      <N5TabPropertyLoss
        v-else-if="currentSheet === 'N5-7'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- N5-8 递延所得税费用核对表（44×10，12公式） -->
      <N5TabDeferredReconcile
        v-else-if="currentSheet === 'N5-8'"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
        @navigate-sheet="handleNavigate"
      />

      <!-- 附注（上市）—— 🔴 必须传 projectId，否则同步按钮永久锁死 -->
      <N5TabDisclosureListed
          :applicable-standards="applicableStandards"
        v-else-if="currentSheet === N5_SHEET_DISCLOSURE_LISTED"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
      />

      <!-- 附注（国企）—— 源模板 tab 名缺右括号 `附注披露信息（国企`，判定用「包含国企」 -->
      <N5TabDisclosureSoe
          :applicable-standards="applicableStandards"
        v-else-if="currentSheet === N5_SHEET_DISCLOSURE_SOE"
        :all-responses="allResponsesRef"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
      />

      <!-- 兜底：skip sheet / 未迁移 → OnlyOffice fallback -->
      <GtOnlyOfficeSheet
        v-else
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtN5IncomeTaxExpense.vue — N5 所得税费用底稿主入口
 *
 * Spec: .kiro/specs/n5-income-tax-expense/ Task 1.1
 * 科目: 6801所得税费用（损益类/借方）
 * 取数规则: 本期发生额（从tb_ledger），与N4/H10/I6/L8同款
 * sheetName 分发到 N5 专属子组件（N5-1~N5-8/N5-6-1/N5-6-2），N5A/N3A走 OnlyOffice 兜底
 * 集成：useWorkpaperVersionToolbar(autoSnapshot on save) + provide('openReviewDialog')
 * EventBus：substantive:adjudicated(6801)；审定数经 publish-to-tb 写 6801（A类利润表「所得税费用」行）
 *
 * Requirements: 1.1, 1.2, 1.3, 1.6, 1.7, 1.8, 1.9, 1.11
 */
import { ref, computed, inject, onMounted, onBeforeUnmount, provide, defineAsyncComponent, toRef } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { ElMessage } from 'element-plus'
import { WorkpaperRuntimeContextKey, type WorkpaperRuntimeContext } from './composables/useWorkpaperScaffold'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { fetchOnlyOfficeHealthy } from './sync/onlyOfficeHealth'
import { eventBus } from '@/utils/eventBus'
import http from '@/utils/http'

import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useWorkpaperSyncBridge } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
// ─── defineAsyncComponent lazy 加载子组件 ────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))

// core/
const N5TabIndex = defineAsyncComponent(() => import('./n5/core/N5TabIndex.vue'))
const N5TabAdjudication = defineAsyncComponent(() => import('./n5/core/N5TabAdjudication.vue'))
const N5TabDetail = defineAsyncComponent(() => import('./n5/core/N5TabDetail.vue'))
const N5TabAdjustment = defineAsyncComponent(() => import('./n5/core/N5TabAdjustment.vue'))
const N5TabDisclosureListed = defineAsyncComponent(() => import('./n5/core/N5TabDisclosureListed.vue'))
const N5TabDisclosureSoe = defineAsyncComponent(() => import('./n5/core/N5TabDisclosureSoe.vue'))

import {
  N5_SHEET_DISCLOSURE_LISTED,
  N5_SHEET_DISCLOSURE_SOE,
  isN5HtmlSheet,
  normalizeN5SheetName,
} from './composables/n5SheetRouting'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'

// calc/
const N5TabCurrentTaxCalc = defineAsyncComponent(() => import('./n5/calc/N5TabCurrentTaxCalc.vue'))
const N5TabTaxAdjustment = defineAsyncComponent(() => import('./n5/calc/N5TabTaxAdjustment.vue'))
const N5TabDeferredReconcile = defineAsyncComponent(() => import('./n5/calc/N5TabDeferredReconcile.vue'))

// benefit/
const N5TabTaxBenefit = defineAsyncComponent(() => import('./n5/benefit/N5TabTaxBenefit.vue'))
const N5TabRdSuperDeduction = defineAsyncComponent(() => import('./n5/benefit/N5TabRdSuperDeduction.vue'))
const N5TabHighTechCheck = defineAsyncComponent(() => import('./n5/benefit/N5TabHighTechCheck.vue'))
const N5TabPropertyLoss = defineAsyncComponent(() => import('./n5/benefit/N5TabPropertyLoss.vue'))

// ─── Props / Emits ───────────────────────────────────────────────────────────
const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  htmlData?: any
  readonly?: boolean
  year?: number
}>()

const emit = defineEmits<{
  (e: 'save'): void
  (e: 'completed'): void
  (e: 'navigate-sheet', sheetName: string): void
}>()

/**
 * 子组件目录行/返回按钮 emit navigate/navigate-sheet → 转发为 navigate-sheet 给外层 GtWpRenderer。
 * 铁律：GtWpRenderer 监听 @navigate-sheet，主入口必须 emit 'navigate-sheet'。
 * 已知遗留修复：N5TabIndex emit('navigate') 但父组件此前未绑 @navigate → 点击目录无法切 sheet。
 */
function handleNavigate(sheetName: string): void {
  emit('navigate-sheet', sheetName)
}

// ─── 状态 ────────────────────────────────────────────────────────────────────
const isLoading = ref(true)
const n5DetailReloadKey = ref(0)
const wpIdRef = computed(() => props.wpId)
const projectIdRef = computed(() => props.projectId)
const yearRef = computed<number | null>(() => props.year ?? null)
const allResponses = ref<Map<string, any>>(new Map())
const allResponsesRef = computed(() => allResponses.value)
const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })
// ─── Runtime Boundary（GtWpRenderer 统一提供 版本/复核/AI + 挂真实 Host） ───
const runtime = inject<WorkpaperRuntimeContext | null>(WorkpaperRuntimeContextKey, null)

// ─── 双模式 ──────────────────────────────────────────────────────────────────
/**
 * 🔴 这里原先与 N4 宿主**逐字同形**的 `onModeChange: () => {}` 空实现（BP-5 / NC-13）。
 *
 * spec: n2-n5-json-table-identity-and-cross-entry-readonly Task 6
 * 复用 foundation Task 13 在 canary N4 上已验证的改造形态，**不并行各自发明**：
 * 统一能力层探针 + 不带 disabled 的 modeOptions + 失败显式回落并提示。
 */
const currentMode = ref<'html' | 'onlyoffice'>('html')
const isOoAvailable = ref(true)
const modeOptions = [
  { label: 'HTML', value: 'html' },
  { label: 'OnlyOffice', value: 'onlyoffice' },
]

async function onModeChange(val: string | number | boolean): Promise<void> {
  const next = String(val) === 'onlyoffice' ? 'onlyoffice' : 'html'
  if (next === currentMode.value) return
  if (next === 'onlyoffice') {
    const healthy = await fetchOnlyOfficeHealthy(true)
    isOoAvailable.value = healthy
    if (!healthy) {
      currentMode.value = 'html'
      ElMessage.warning('OnlyOffice 服务当前不可用，已保持 HTML 模式')
      return
    }
  }
  currentMode.value = next
  // 切回 HTML 时重读数据：在线编辑期间 OnlyOffice 的保存会回写，HTML 侧须重新取数
  //（与 useWorkpaperEntryDualMode 切回 HTML 时 reloadAllResponses 同一做法）。
  if (next === 'html') void selfLoad()
}

/** GtOnlyOfficeSheet @fallback：文档渲染/超时失败 → 回落 HTML 并标记不可用 */
function onOoLoadFailed(): void {
  isOoAvailable.value = false
  currentMode.value = 'html'
  ElMessage.warning('OnlyOffice 文档加载失败，已回落 HTML 模式')
}

const dualMode = { currentMode, modeOptions, isOoAvailable, onModeChange, onOoLoadFailed }

// ─── sheetName 归一（纯函数，见 composables/n5SheetRouting.ts）────────────────
// 🔴 披露判定前置于 wp_code 正则 + 国企多写法全认（源模板 tab 名缺右括号）
const currentSheet = computed(() => normalizeN5SheetName(props.sheetName, props.wpCode))

const N5_ENTRY = 'xlsx/gt-n5-income-tax-expense'
const N5_SHEET_KEY = 'n52-managed'
const syncEntryId = ref(N5_ENTRY)
const syncSheetKey = ref(N5_SHEET_KEY)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(N5_ENTRY),
  flushHtml: async () => {
    const snap = await readStoreProjection({ projectId: props.projectId, wpId: props.wpId, entryId: N5_ENTRY })
    return { expectedRevision: snap.expectedRevision, projection: snap.projection, sheetKey: N5_SHEET_KEY }
  },
  reloadHtml: async () => {
    await selfLoad()
    // N5TabDetail 有自己的 formData；强制重挂载才能立即从 checklist API 读回镜像值。
    n5DetailReloadKey.value += 1
  },
})
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
const syncRenderMode = computed(() => (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html'))

async function onN5ModeChange(val: string | number | boolean): Promise<void> {
  if (currentSheet.value !== 'N5-2') {
    await onModeChange(val)
    return
  }
  const next = String(val) === 'onlyoffice' ? 'onlyoffice' : 'html'
  if (next === syncRenderMode.value) return
  try {
    if (next === 'onlyoffice') {
      await syncBridge.switchToOnlyOffice()
      return
    }
    if (String(syncBridge.state.value) === 'applied') await syncBridge.reloadAfterApplied()
    else if (syncBridge.mode.value === 'oo' && !syncBridge.dirty.value) await syncBridge.leaveWithoutSaving()
    else if (syncBridge.canForcesave.value && syncEditorHostRef.value) await syncEditorHostRef.value.forceSave()
    else syncBridge.persistMode('html')
  } catch { /* 桥已记下原因 */ }
}

/** skip sheet 列表（N3A原底稿标记skip走OO兜底） */
const SKIP_SHEETS = ['N3A']

/** HTML 专属组件渲染的 sheet（支持双模式切换）；N5A/N3A走 OnlyOffice */
const isHtmlSheet = computed(() => {
  if (SKIP_SHEETS.some(sk => (props.sheetName || '').includes(sk))) return false
  return isN5HtmlSheet(currentSheet.value)
})

// ─── selfLoad（bundle内嵌场景 htmlData 为 null 时自加载） ─────────────────────
/**
 * 合并一个 responses 来源到目标 Map。
 * 后端 N5 render 策略实际输出键为 `responses_snapshot`（dict {item_id: {...}}）；
 * 历史/其他策略可能用 `checklist_responses` 或 `allResponses`，三键都合并，兼容 dict 与 array 两种形态。
 */
function _mergeResponses(map: Map<string, any>, src: any): void {
  if (!src || typeof src !== 'object') return
  if (Array.isArray(src)) {
    for (const r of src) {
      if (r?.item_id) map.set(r.item_id, r)
    }
    return
  }
  // 注入权威 item_id：dict 值缺 item_id 时以键补齐（否则保存 items 缺 item_id 触发 422）；v 自带 item_id 则以其为准
  for (const [k, v] of Object.entries(src)) map.set(k, (v && typeof v === 'object' && !Array.isArray(v)) ? { item_id: k, ...v } : { item_id: k, remark: v })
}

/**
 * 提取审定表预填 + 四表取数种子（TB 核对与取数溯源用）。
 *
 * 🔴 selfLoad 与 `props.htmlData` 两条路径都必须调用：渲染器提供 htmlData 时
 * selfLoad 被跳过，只合并 responses 会让 `n5TrialBalance` / `n5TbSourceCodes`
 * 恒为 null → 审定表 TB 核对条与「从四表库带入」按钮完全不渲染。
 */
function _absorbFourTableKeys(h: any): void {
  if (!h || typeof h !== 'object') return
  if (h.adjudication_prefill && !adjudicationPrefill.value) {
    adjudicationPrefill.value = h.adjudication_prefill
  }
  // 🔴 `trial_balance` 原为 dead output（后端输出、前端零消费）→ 接入 TB 核对
  if (h.trial_balance && !tbTrialBalance.value) tbTrialBalance.value = h.trial_balance
  if (h.tb_source_codes && !tbSourceCodes.value) tbSourceCodes.value = h.tb_source_codes
}

async function selfLoad(): Promise<void> {
  try {
    const res = await http.get(`/api/workpapers/${props.wpId}/render-config`, {
      params: { project_id: props.projectId },
    })
    const sheets = res.data?.data?.sheets || res.data?.sheets || []
    const map = new Map<string, any>()
    for (const sheet of sheets) {
      _mergeResponses(map, sheet?.html_data?.responses_snapshot)
      _mergeResponses(map, sheet?.html_data?.checklist_responses)
      _mergeResponses(map, sheet?.html_data?.allResponses)
    }
    if (map.size > 0) allResponses.value = map
    for (const sheet of sheets) _absorbFourTableKeys(sheet?.html_data)
  } catch (e) {
    console.error('[N5] selfLoad failed:', e)
  }
}

provide('reloadWorkpaperData', selfLoad)
provide('n5Year', yearRef)

// ─── 复核圆点（GtReviewDot 依赖 getThreadDot/getRowDot；Runtime Boundary 只 provide openReviewDialog） ───
const reviewThreads = useWorkpaperReviewThreads(wpIdRef)
provide('getThreadDot', reviewThreads.getThreadDot)
provide('getRowDot', reviewThreads.getRowDot)

// ─── 审定表预填 + 版本快照 ──────────────────────────────────────────────────
const adjudicationPrefill = ref<any>(null)
provide('n5AdjudicationPrefill', adjudicationPrefill)
/** 四表取数：`trial_balance`（本期发生额）+ `tb_source_codes`（报表行溯源） */
const tbTrialBalance = ref<any>(null)
const tbSourceCodes = ref<any>(null)
provide('n5TrialBalance', tbTrialBalance)
provide('n5TbSourceCodes', tbSourceCodes)
provide('tbSourceCodes', tbSourceCodes)
provide('scheduleAutoSnapshot', () => runtime?.version.scheduleAutoSnapshot())
onMounted(async () => {
  // OO 可用性预检（统一能力层带 TTL 缓存 + 并发去重；不 await，不挡取数与事件订阅）
  void fetchOnlyOfficeHealthy().then((healthy) => { isOoAvailable.value = healthy })

  // 如果 htmlData 为 null（selfLoad 场景），自行加载
  if (!props.htmlData) {
    await selfLoad()
  } else {
    // 从 htmlData 解析 responses（兼容 responses_snapshot / checklist_responses / allResponses）
    const map = new Map<string, any>()
    _mergeResponses(map, props.htmlData?.responses_snapshot)
    _mergeResponses(map, props.htmlData?.checklist_responses)
    _mergeResponses(map, props.htmlData?.allResponses)
    allResponses.value = map
    _absorbFourTableKeys(props.htmlData)
  }
  isLoading.value = false

  // ─── EventBus 订阅 ─────────────────────────────────────────────────
  eventBus.on('disclosure:refresh' as any, onDisclosureRefresh)
  eventBus.on('deferred-tax:asset-updated', onDeferredTaxUpdate)
  eventBus.on('deferred-tax:liability-updated', onDeferredTaxUpdate)
})

onBeforeUnmount(() => {
  eventBus.off('disclosure:refresh' as any, onDisclosureRefresh)
  eventBus.off('deferred-tax:asset-updated', onDeferredTaxUpdate)
  eventBus.off('deferred-tax:liability-updated', onDeferredTaxUpdate)
})

// ─── EventBus handlers ──────────────────────────────────────────────────────
function onDisclosureRefresh(): void {
  selfLoad()
}

function onDeferredTaxUpdate(): void {
  // N1/N3递延税变动 → 刷新N5-8递延核对数据
  selfLoad()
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
const n5IEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => 'xlsx/gt-n5-income-tax-expense',
})

</script>

<style scoped>
.n5-income-tax-expense { padding: 12px; }
.loading-container { padding: 24px; }
.oo-container { height: calc(100vh - 180px); min-height: 560px; display: flex; flex-direction: column; }
.n5-income-tax-expense-toolbar { margin-bottom: 8px; display: flex; gap: 8px; align-items: center; }
</style>
