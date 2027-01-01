<template>
  <div class="m6-retained-earnings">
    <!-- 加载状态 -->
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <!-- 根据外层 GtWpRenderer 传入的 sheetName 分发到对应子组件 -->
    <template v-else>
      <!-- M6 底稿目录 -->
      <M6TabIndex
        v-if="currentSheet === 'index'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
      />
      <!-- 程序表 M6A（复用 GtAProgramConsole，不参与双模式） -->
      <GtAProgramConsole
        v-else-if="currentSheet === 'procedure'"
        :wp-id="props.wpId"
        sheet-name="M6A"
        :schema="{ columns: [], rows: [] }"
        :html-data="{ programs: [], trim_decisions: [] }"
        :readonly="isReadonly"
      />
      <!-- Q6A修订前 sheet → 跳过/fallback（不参与双模式） -->
      <div v-else-if="currentSheet === 'skip-q6a'" class="skip-sheet-placeholder">
        <el-empty description="Q6A修订前sheet已跳过（无需编制）" />
      </div>
      <!-- 其余 HTML sheet：结构化 / OnlyOffice 双模式切换（健康门控） -->
      <template v-else>
        <div class="mode-toggle-bar">
          <el-segmented
            v-if="m6REntrySync.presentation.value.showModeSwitch"
            :model-value="currentSheet === 'M6-2' ? syncRenderMode : dualMode.mode.value"
            :options="modeToggleOptions"
            size="small"
            @change="onM6ModeChange"
          />
          <!-- BP-7 MC-12: 未接入双向回写的 notice（常显摘要 + tooltip 细节） -->
          <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-m6-retained-earnings" />
        </div>

        <div v-if="currentSheet === 'M6-2' && syncRenderMode === 'onlyoffice'" class="oo-container">
          <WorkpaperSyncEditorHost
            v-if="syncOoDescriptor"
            ref="syncEditorHostRef"
            :descriptor="syncOoDescriptor"
            :bridge="syncBridge"
          />
        </div>
        <template v-else-if="dualMode.mode.value === 'html'">
          <!-- M6-1 审定表（权益类贷方！期末=期初+贷方-借方） -->
          <M6TabAdjudication
            v-if="currentSheet === 'M6-1'"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :is-readonly="isReadonly"
            @navigate="handleNavigate"
          />
          <!-- M6-2 明细表（利润分配结转公式链！核心！） -->
          <M6TabDetail
            v-else-if="currentSheet === 'M6-2'"
            :key="m6DetailReloadKey"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :is-readonly="isReadonly"
            @navigate="handleNavigate"
          />
          <!-- M6-3 调整分录汇总（借贷平衡） -->
          <M6TabAdjustment
            v-else-if="currentSheet === 'M6-3'"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :is-readonly="isReadonly"
            @navigate="handleNavigate"
          />
          <!-- M6-4 未分配利润检查表 -->
          <M6TabRetainedCheck
            v-else-if="currentSheet === 'M6-4'"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :is-readonly="isReadonly"
            @navigate="handleNavigate"
          />
          <!-- 附注披露信息（上市公司） -->
          <M6TabDisclosureListed
          :applicable-standards="applicableStandards"
            v-else-if="currentSheet === 'disclosure-listed'"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :is-readonly="isReadonly"
            @navigate="handleNavigate"
          />
          <!-- 附注披露信息（国有企业） -->
          <M6TabDisclosureSoe
          :applicable-standards="applicableStandards"
            v-else-if="currentSheet === 'disclosure-soe'"
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :is-readonly="isReadonly"
            @navigate="handleNavigate"
          />
          <!-- OnlyOffice fallback: 未迁移 sheet -->
          <GtOnlyOfficeSheet
            v-else
            :wp-id="props.wpId"
            :sheet-name="props.sheetName ?? ''"
            style="height: 100%; min-height: 600px"
          />
        </template>

        <!-- OnlyOffice 在线编辑模式 -->
        <GtOnlyOfficeSheet
          v-else
          :wp-id="props.wpId"
          :sheet-name="dualMode.resolveOoSheetName()"
          style="height: 100%; min-height: 600px"
        />
      </template>
    </template>

  </div>
</template>

<script setup lang="ts">
/**
 * GtM6RetainedEarnings.vue — M6 未分配利润底稿主入口
 *
 * 由外层 GtWpRenderer 的 sheet 目录行控制当前显示的 sheet。
 * 组件接收 sheetName prop，正则提取编码（M6/M6A/M6-1~M6-4），v-if 分发到对应子组件。
 * 不使用内部 el-tabs（避免双层 Tab 问题）。
 *
 * 科目覆盖：4104 利润分配-未分配利润（**贷方/权益类！**）
 * 核心铁律：期末=期初+贷方-借方（本年净利润转入时贷方增加，分配时借方减少）
 * 特殊功能：①权益类贷方公式 ②利润分配结转核心公式链（期末=期初+净利润-盈余公积-股利）
 *           ③上游接收本年利润 ④下游驱动M5盈余公积计提+M1股利分配 ⑤TB回写(4104)
 *
 * selfLoad: 当 htmlData 为 null 时自行调 render-config 加载数据。
 *
 * 集成（Phase 6）：
 * - EventBus: substantive:adjudicated(4104) / 'm6:net-profit' / 'm6:profit-distributed'
 * - 订阅: 'm5:surplus-accrual' / 'm1:declared-confirmed' / adjustment:created
 * - 跨底稿联动: TB回写(4104) + M6净利润→M5计提基数 + M6分配股利→M1
 * - 版本追踪: useVersionTrail(autoSnapshot)
 * - 复核对话: provide openReviewDialog → 子组件 inject
 */
import { ref, computed, inject, onMounted, onBeforeUnmount, provide, toRef, defineAsyncComponent } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import http from '@/utils/http'
import { WorkpaperRuntimeContextKey, type WorkpaperRuntimeContext } from './composables/useWorkpaperScaffold'
import { useM6EntryDualMode } from './composables/useM6EntryDualMode'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useWorkpaperSyncBridge } from './sync/useWorkpaperSyncBridge'
import { readStoreProjection } from './sync/workpaperSyncApi'
import { capabilityForEntry } from './sync/workpaperSyncCapability'
import WorkpaperSyncEditorHost from './sync/WorkpaperSyncEditorHost.vue'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'

// ─── Lazy-loaded child components ────────────────────────────────────────────

// Core
const M6TabIndex = defineAsyncComponent(() => import('./m6/core/M6TabIndex.vue'))
const M6TabAdjudication = defineAsyncComponent(() => import('./m6/core/M6TabAdjudication.vue'))
const M6TabDetail = defineAsyncComponent(() => import('./m6/core/M6TabDetail.vue'))
const M6TabAdjustment = defineAsyncComponent(() => import('./m6/core/M6TabAdjustment.vue'))
const M6TabDisclosureListed = defineAsyncComponent(() => import('./m6/core/M6TabDisclosureListed.vue'))
const M6TabDisclosureSoe = defineAsyncComponent(() => import('./m6/core/M6TabDisclosureSoe.vue'))

// Inspection
const M6TabRetainedCheck = defineAsyncComponent(() => import('./m6/inspection/M6TabRetainedCheck.vue'))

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
 * M6TabIndex 目录行点击→通知外层 GtWpRenderer 切换 sheetName。
 * 注意：GtWpRenderer 监听 @navigate-sheet，故此处必须 emit 'navigate-sheet'。
 */
function handleNavigate(sheetName: string) {
  parentEmit('navigate-sheet', sheetName)
}

// ─── State ───────────────────────────────────────────────────────────────────

const isLoading = ref(true)
const m6DetailReloadKey = ref(0)
const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })

// ─── sheetName → 子组件分发 ──────────────────────────────────────────────────

/**
 * 当前激活的 sheet（由外层 GtWpRenderer 通过 sheetName prop 控制）。
 * GtWpRenderer 传入完整 sheet_name（如"审定表M6-1"），
 * 正则提取编码来匹配子组件。
 *
 * 映射关系：
 *   底稿目录                         → index              → M6TabIndex
 *   未分配利润实质性程序表M6A        → procedure          → GtAProgramConsole (复用)
 *   审定表M6-1                       → M6-1               → M6TabAdjudication（权益类贷方！）
 *   明细表M6-2                       → M6-2               → M6TabDetail（利润分配结转公式链！）
 *   调整分录汇总M6-3                 → M6-3               → M6TabAdjustment
 *   未分配利润检查表M6-4             → M6-4               → M6TabRetainedCheck
 *   附注披露信息（上市公司）         → disclosure-listed  → M6TabDisclosureListed
 *   附注披露信息（国有企业）         → disclosure-soe     → M6TabDisclosureSoe
 *   Q6A修订前                        → skip-q6a           → placeholder (跳过)
 *   参考－会计规定                   → OO fallback        → GtOnlyOfficeSheet
 */
const currentSheet = computed(() => {
  const name = props.sheetName || ''

  // Q6A修订前 sheet → 跳过
  if (name.includes('Q6A') && name.includes('修订前')) return 'skip-q6a'

  // 提取 M6-N 编码（M6-1 ~ M6-4）
  const codeMatch = name.match(/M6-[1-4]/)
  if (codeMatch) return codeMatch[0]

  // 程序表 M6A
  if (name.match(/M6A/) || name.includes('实质性程序表')) return 'procedure'

  // 附注特殊匹配
  if (name.includes('上市公司')) return 'disclosure-listed'
  if (name.includes('国有企业')) return 'disclosure-soe'

  // 底稿目录（默认）
  if (name.includes('底稿目录') || name === 'M6' || name === '') return 'index'

  // 未匹配（会计规定辅助等）→ OO fallback
  return name
})

// ─── 双模式（HTML ↔ OnlyOffice，健康门控"拉取成功才切"，对齐 D4/M1 范式） ───
// index/procedure/skip-q6a 不参与双模式；其余 HTML sheet 上方显示 segmented 切换栏。
const dualMode = useM6EntryDualMode({
  wpId: toRef(props, 'wpId') as any,
  currentSheet,
  reloadAllResponses: async () => {
    // 各子组件在 mount 时自加载各自 formData；此处仅重跑 render-config 预热。
    await selfLoad()
  },
})

const modeToggleOptions = computed(() => [
  { label: '结构化', value: 'html' as const },
  {
    label: dualMode.ooAvailable.value ? 'OnlyOffice（拉取成功）' : 'OnlyOffice（不可用）',
    value: 'onlyoffice' as const,
    disabled: !dualMode.ooAvailable.value,
  },
])

const M6_ENTRY = 'xlsx/gt-m6-retained-earnings'
const M6_SHEET_KEY = 'm601-managed'
const syncEntryId = ref(M6_ENTRY)
const syncSheetKey = ref(M6_SHEET_KEY)
const syncEditorHostRef = ref<{ forceSave: () => Promise<{ operationId: string }> } | null>(null)
const syncBridge = useWorkpaperSyncBridge({
  entryId: syncEntryId,
  wpId: toRef(props, 'wpId'),
  projectId: toRef(props, 'projectId'),
  sheetKey: syncSheetKey,
  capability: capabilityForEntry(M6_ENTRY),
  flushHtml: async () => {
    const snap = await readStoreProjection({ projectId: props.projectId, wpId: props.wpId, entryId: M6_ENTRY })
    return { expectedRevision: snap.expectedRevision, projection: snap.projection, sheetKey: M6_SHEET_KEY }
  },
  reloadHtml: async () => {
    // M6TabDetail 自己从 checklist API 加载；递增 key 强制重新挂载，立即读到 OO 回写值。
    m6DetailReloadKey.value += 1
  },
})
const syncOoDescriptor = computed(() => syncBridge.descriptor.value)
const syncRenderMode = computed(() => (syncBridge.mode.value === 'oo' ? 'onlyoffice' : 'html'))

async function onM6ModeChange(val: string | number | boolean): Promise<void> {
  if (currentSheet.value !== 'M6-2') {
    await dualMode.switchMode(val as any)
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
const _m6TbSourceCodes = computed(() => pickMTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _m6TbSourceCodes)

// ─── 监听 m6:save-items → 保存后自动快照（版本链能力来自 Runtime Boundary） ──

function handleM6SaveItems(_e: Event): void {
  runtime?.version.scheduleAutoSnapshot()
}

// ─── selfLoad ────────────────────────────────────────────────────────────────

async function selfLoad() {
  if (props.htmlData) {
    // 从 props 提供的数据初始化
    isLoading.value = false
    return
  }

  // 当 htmlData 为空时（bundle 内嵌场景），自行加载 render-config
  try {
    await http.get(`/api/workpapers/${props.wpId}/render-config`, { _silent: true } as any)
  } catch (err) {
    console.warn('[GtM6RetainedEarnings] selfLoad failed:', err)
  }

  isLoading.value = false
}

// ─── Lifecycle ───────────────────────────────────────────────────────────────

onMounted(() => {
  window.addEventListener('m6:save-items', handleM6SaveItems)
  selfLoad()
})

onBeforeUnmount(() => {
  window.removeEventListener('m6:save-items', handleM6SaveItems)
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
const m6REntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => 'xlsx/gt-m6-retained-earnings',
})

</script>

<style scoped>
.oo-container { height: calc(100vh - 180px); min-height: 560px; display: flex; flex-direction: column; }
.m6-retained-earnings {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.skip-sheet-placeholder {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 300px;
}

.mode-toggle-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
}
</style>
