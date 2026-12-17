<template>
  <div class="m8-general-risk-reserve">
    <!-- 加载状态 -->
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <!-- 根据外层 GtWpRenderer 传入的 sheetName 分发到对应子组件 -->
    <template v-else>
      <!-- 试算表里找不到一般风险准备科目时提示（不阻断；原按「行业」整页拦截，平台没有行业来源） -->
      <WpAccountAbsenceHint
        :project-id="props.projectId"
        cycle="M"
        account-name="一般风险准备"
        usual-scope="一般风险准备通常只在金融企业（银行、证券、保险等）计提"
        :accounts-found="accountsFound"
      />
      <!-- 双模式切换（结构化 / OnlyOffice，sync bridge 真双向） -->
      <div v-if="currentSheet !== 'index' && currentSheet !== 'procedure'" class="mode-toggle-bar">
        <el-segmented
          v-if="m8GEntrySync.presentation.value.showModeSwitch"
          :model-value="renderMode"
          :options="renderModeOptions"
          size="small"
          @change="(v: any) => { renderMode = v }"
        />
          <GtEntrySyncCapabilityNotice :entry-id="M8_SYNC_ENTRY_ID" />
      </div>

      <div v-if="renderMode === 'onlyoffice' && isM8SyncedSheet" class="oo-container">
        <WorkpaperSyncEditorHost
          ref="syncEditorHostRef"
          :descriptor="syncOoDescriptor"
          :bridge="syncBridge"
        />
      </div>

      <!-- HTML 结构化模式 -->
      <template v-else>
        <!-- M8 底稿目录 -->
        <M8TabIndex
          v-if="currentSheet === 'index'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          @navigate="handleNavigate"
        />
        <!-- 程序表 M8A（复用 GtAProgramConsole） -->
        <GtAProgramConsole
          v-else-if="currentSheet === 'procedure'"
          :wp-id="props.wpId"
          sheet-name="M8A"
          :schema="{ columns: [], rows: [] }"
          :html-data="{ programs: [], schema: { columns: [], rows: [] } }"
          :readonly="isReadonly"
        />
        <!-- M8-1 审定表（权益类贷方！期末=期初+贷方-借方） -->
        <M8TabAdjudication
          v-else-if="currentSheet === 'M8-1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          @navigate="handleNavigate"
        />
        <!-- M8-2 明细表（22公式，权益类计提明细） -->
        <M8TabDetail
          v-else-if="currentSheet === 'M8-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          @navigate="handleNavigate"
        />
        <!-- M8-3 调整分录汇总（借贷平衡） -->
        <M8TabAdjustment
          v-else-if="currentSheet === 'M8-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          @navigate="handleNavigate"
        />
        <!-- M8-4 一般风险准备测试表（风险资产计提测试，13公式） -->
        <M8TabRiskTest
          v-else-if="currentSheet === 'M8-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          @navigate="handleNavigate"
        />
        <!-- 附注披露信息（上市公司） -->
        <M8TabDisclosureListed
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === 'disclosure-listed'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          @navigate="handleNavigate"
        />
        <!-- 附注披露信息（国有企业） -->
        <M8TabDisclosureSoe
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === 'disclosure-soe'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
          @navigate="handleNavigate"
        />
        <!-- OnlyOffice fallback: 未迁移 sheet / Q8A修订前 / 针对性测试删除 -->
        <GtOnlyOfficeSheet
          v-else
          :wp-id="props.wpId"
          :sheet-name="props.sheetName"
          style="height: 100%; min-height: 600px"
        />
      </template>
    </template>

  </div>
</template>

<script setup lang="ts">
/**
 * GtM8GeneralRiskReserve.vue — M8 一般风险准备底稿主入口
 *
 * 由外层 GtWpRenderer 的 sheet 目录行控制当前显示的 sheet。
 * 组件接收 sheetName prop，正则提取编码（M8/M8A/M8-1~M8-4），v-if 分发到对应子组件。
 * 不使用内部 el-tabs（避免双层 Tab 问题）。
 *
 * 科目覆盖：一般风险准备（**贷方/权益类！**）
 * 核心铁律：期末=期初+贷方-借方（计提时贷方增加，转回/使用时借方减少）
 * 特殊功能：①权益类贷方公式 ②试算表无一般风险准备科目时提示 ③按风险资产期末余额计提测试（1.5%）
 *
 * selfLoad: 当 htmlData 为 null 时自行调 render-config 加载数据。
 * 科目提示: 渲染返回 accounts_found=false 时顶部提示（不阻断，WpAccountAbsenceHint）；不按行业拦截
 *   （平台没有项目级行业来源，原 project_info.industry 恒空 ⇒ 所有项目整页拦截；
 *   spec trim-followup-residual-findings-closure R1）。不适用的底稿走程序裁剪。
 *
 * 集成（Phase 6）：
 * - EventBus: substantive:adjudicated(一般风险准备) / adjustment:created
 * - 跨底稿联动: TB回写(一般风险准备)
 * - 版本追踪: useVersionTrail(autoSnapshot)
 * - 复核对话: provide openReviewDialog → 子组件 inject
 */
import { ref, computed, inject, onMounted, onBeforeUnmount, provide, toRef, defineAsyncComponent } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import http from '@/utils/http'
import { WorkpaperRuntimeContextKey, type WorkpaperRuntimeContext } from './composables/useWorkpaperScaffold'
import { useWorkpaperSyncBridge, WP_BRIDGE_IN_FLIGHT_STATES } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import WpAccountAbsenceHint from './shared/WpAccountAbsenceHint.vue'

// ─── Lazy-loaded child components ────────────────────────────────────────────

// Core
const M8TabIndex = defineAsyncComponent(() => import('./m8/core/M8TabIndex.vue'))
const M8TabAdjudication = defineAsyncComponent(() => import('./m8/core/M8TabAdjudication.vue'))
const M8TabDetail = defineAsyncComponent(() => import('./m8/core/M8TabDetail.vue'))
const M8TabAdjustment = defineAsyncComponent(() => import('./m8/core/M8TabAdjustment.vue'))
const M8TabDisclosureListed = defineAsyncComponent(() => import('./m8/core/M8TabDisclosureListed.vue'))
const M8TabDisclosureSoe = defineAsyncComponent(() => import('./m8/core/M8TabDisclosureSoe.vue'))

// Calc
const M8TabRiskTest = defineAsyncComponent(() => import('./m8/calc/M8TabRiskTest.vue'))

// Shared
const GtAProgramConsole = defineAsyncComponent(() => import('./GtAProgramConsole.vue'))
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))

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

const parentEmit = defineEmits<{
  (e: 'save'): void
  (e: 'completed'): void
  (e: 'navigate-sheet', sheetName: string): void
}>()

/**
 * M8TabIndex 目录行点击→通知外层 GtWpRenderer 切换 sheetName。
 * 注意：GtWpRenderer 监听 @navigate-sheet，故此处必须 emit 'navigate-sheet'。
 */
function handleNavigate(sheetName: string) {
  parentEmit('navigate-sheet', sheetName)
}

// ─── State ───────────────────────────────────────────────────────────────────

const isLoading = ref(true)
const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })

// ─── 科目提示（渲染返回 accounts_found；自加载时从 render-config 取） ──────────
const selfLoadedAccountsFound = ref<boolean | null>(null)
/**
 * @formula 试算表中找到「一般风险准备」科目（渲染返回 accounts_found）
 * @name 适用性提示
 * @category logic_check
 * @sheet M8-4
 * @id m8-4.accounts-found
 * @order 30
 * @source 试算表中找不到一般风险准备科目时页面顶部提示，并给程序裁剪入口，不阻断编制（accountsFound）
 * @owner WpAccountAbsenceHint
 */
const accountsFound = computed<boolean | null>(() =>
  typeof props.htmlData?.accounts_found === 'boolean' ? props.htmlData.accounts_found : selfLoadedAccountsFound.value)

// ─── sheetName → 子组件分发 ──────────────────────────────────────────────────

/**
 * 当前激活的 sheet（由外层 GtWpRenderer 通过 sheetName prop 控制）。
 * GtWpRenderer 传入完整 sheet_name（如"审定表M8-1"），
 * 正则提取编码来匹配子组件。
 *
 * 映射关系：
 *   底稿目录                              → index             → M8TabIndex
 *   一般风险准备实质性程序表M8A           → procedure         → GtAProgramConsole (复用)
 *   审定表M8-1                            → M8-1              → M8TabAdjudication（权益类贷方！）
 *   明细表M8-2                            → M8-2              → M8TabDetail（计提明细22公式）
 *   调整分录汇总M8-3                      → M8-3              → M8TabAdjustment
 *   一般风险准备测试表M8-4                → M8-4              → M8TabRiskTest（风险资产计提测试13公式）
 *   附注披露信息（上市公司）              → disclosure-listed → M8TabDisclosureListed
 *   附注披露信息（国有企业）              → disclosure-soe    → M8TabDisclosureSoe
 *   Q8A修订前/针对性测试删除/参考        → OO fallback       → GtOnlyOfficeSheet
 */
const currentSheet = computed(() => {
  const name = props.sheetName || ''

  // 提取 M8-N 编码（M8-1 ~ M8-4）
  const codeMatch = name.match(/M8-[1-4]/)
  if (codeMatch) return codeMatch[0]

  // 程序表 M8A
  if (name.match(/M8A/) || name.includes('实质性程序表')) return 'procedure'

  // 附注特殊匹配
  if (name.includes('上市公司')) return 'disclosure-listed'
  if (name.includes('国有企业')) return 'disclosure-soe'

  // 底稿目录（默认）
  if (name.includes('底稿目录') || name === 'M8' || name === '') return 'index'

  // 未匹配（Q8A修订前/针对性测试删除/会计规定辅助等）→ OO fallback
  return name
})

// ─── sync bridge（HTML ↔ OnlyOffice 真双向，参照 D2 统一路径） ──────────────
// 后端 contract 仅声明 1 个受管 sheet：明细表M8-2 → m801-managed（现读 contract 确认）。

const M8_SYNC_ENTRY_ID = 'xlsx/gt-m8-general-risk-reserve'
const M8_MANAGED_SHEET_KEYS: Record<string, string> = { 'M8-2': 'm801-managed' }

const isM8SyncedSheet = computed(() => currentSheet.value in M8_MANAGED_SHEET_KEYS)
const syncEntryId = ref(M8_SYNC_ENTRY_ID)
const syncSheetKey = computed(() => M8_MANAGED_SHEET_KEYS[currentSheet.value] ?? 'm801-managed')
const syncSwitching = ref(false)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)

const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(syncEntryId.value),
  flushHtml: async () => {
    const snap = await readStoreProjection({ projectId: props.projectId, wpId: props.wpId, entryId: syncEntryId.value })
    return { expectedRevision: snap.expectedRevision, projection: snap.projection, sheetKey: syncSheetKey.value }
  },
  reloadHtml: async (_minimumRevision: number) => { await selfLoad() },
})

const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
type M8RenderMode = 'html' | 'onlyoffice'

const renderMode = computed({
  get: (): M8RenderMode => (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html'),
  set: (v: M8RenderMode) => { void switchRenderMode(v) },
})

const renderModeOptions = computed(() => [
  { label: '结构化视图', value: 'html' as const },
  { label: '在线编辑', value: 'onlyoffice' as const, disabled: !isM8SyncedSheet.value || isReadonly.value },
])

async function switchRenderMode(target: M8RenderMode): Promise<void> {
  if (target === renderMode.value) return
  if (target === 'onlyoffice') {
    if (!isM8SyncedSheet.value) return
    syncSwitching.value = true
    try { await syncBridge.switchToOnlyOffice() } catch { /* lastError 已由桥写入 */ } finally { syncSwitching.value = false }
    return
  }
  if (syncBridge.mode.value !== 'oo') { syncBridge.persistMode('html'); return }
  syncSwitching.value = true
  try {
    if (String(syncBridge.state.value) === 'applied') { await syncBridge.reloadAfterApplied() }
    else if (syncBridge.mode.value === 'oo' && !syncBridge.dirty.value) { await syncBridge.leaveWithoutSaving() }
    else if (syncBridge.canForcesave.value && syncEditorHostRef.value) { await syncEditorHostRef.value.forceSave() }
    else { syncBridge.persistMode('html') }
  } catch { /* 保持 OO */ } finally { syncSwitching.value = false }
}

// ─── Runtime Boundary（GtWpRenderer 统一提供 版本/复核/AI/displayPrefs + 挂真实 Host） ───
// 复核对话与版本历史由 Runtime Boundary 统一 provide('openReviewDialog') + version 承载，
// 本主入口不再本地 new GtReviewDialog / useWorkpaperVersionToolbar（避免重复 provider/Host）。
const runtime = inject<WorkpaperRuntimeContext | null>(WorkpaperRuntimeContextKey, null)
provide('scheduleAutoSnapshot', () => runtime?.version.scheduleAutoSnapshot())

// 复核圆点（GtReviewTrigger/GtReviewDot 消费）
const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(toRef(props, 'wpId'))
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

// ─── tbSourceCodes provide（voucher-attach-account-mapping-closure 任务 19）───
import { pickMTbSourceCodes } from './composables/mCycleAccountScope'
const _m8TbSourceCodes = computed(() => pickMTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _m8TbSourceCodes)

// ─── 监听 m8:save-items → 保存后自动快照（版本链能力来自 Runtime Boundary） ──

function handleM8SaveItems(_e: Event): void {
  runtime?.version.scheduleAutoSnapshot()
}

// ─── selfLoad ────────────────────────────────────────────────────────────────

async function selfLoad() {
  if (props.htmlData) {
    // props.htmlData 来自 GtWpRenderer 传入的当前 sheet 的 html_data（accountsFound 直接读它）
    isLoading.value = false
    return
  }

  // 当 htmlData 为空时（bundle 内嵌场景），自行加载 render-config
  try {
    const res = await http.get(
      `/api/workpapers/${props.wpId}/render-config?force_component_type=m8-general-risk-reserve`,
      { _silent: true } as any,
    )
    const data = (res as any)?.data ?? res
    // render-config 返回 { sheets: [{ html_data: { accounts_found, ... } }] }
    const found = data?.sheets?.[0]?.html_data?.accounts_found
    if (typeof found === 'boolean') selfLoadedAccountsFound.value = found
  } catch (err) {
    console.warn('[GtM8GeneralRiskReserve] selfLoad failed:', err)
  }

  isLoading.value = false
}

// ─── Lifecycle ───────────────────────────────────────────────────────────────

onMounted(() => {
  window.addEventListener('m8:save-items', handleM8SaveItems)
  selfLoad()
})

onBeforeUnmount(() => {
  window.removeEventListener('m8:save-items', handleM8SaveItems)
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
const m8GEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => M8_SYNC_ENTRY_ID,
})

</script>

<style scoped>
.m8-general-risk-reserve {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.mode-toggle-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
  padding: 0 4px;
}

.oo-container {
  height: 80vh;
  min-height: 600px;
}
</style>
