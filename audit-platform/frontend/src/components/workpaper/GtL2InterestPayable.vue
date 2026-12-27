<template>
  <div class="l2-interest-payable">
    <!-- 加载状态 -->
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <!-- 根据外层 GtWpRenderer 传入的 sheetName 分发到对应子组件 -->
    <template v-else>
      <div v-if="isProcedureSheet" class="l2-procedure-toolbar">
        <el-segmented
          v-if="procedureDualMode.showModeSwitch.value"
          :model-value="procedureDualMode.currentMode.value"
          :options="procedureDualMode.modeOptions.value"
          size="small"
          @change="procedureDualMode.onModeChange"
        />
        <!-- BP-7 / AC 1.4：能力诚实披露。文案真源在 sync/entrySyncPresentation.ts，
             已注册 bidirectional 的 entry 自动返 null 不渲染 ⇒ 无需本地条件。 -->
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-l2-interest-payable" />
        <el-tag v-if="!procedureDualMode.isOoAvailable.value" size="small" type="warning">OO不可用</el-tag>
      </div>

      <GtOnlyOfficeSheet
        v-if="isProcedureSheet && procedureDualMode.currentMode.value === 'onlyoffice'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || 'L2A'"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- L2 主sheet 底稿目录 -->
      <L2TabIndex
        v-else-if="currentSheet === 'L2'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @navigate="handleNavigate"
      />
      <!-- 程序表 L2A -->
      <CycleTabProcedure
        v-else-if="currentSheet === 'L2A'"
        sheet-code="L2A"
        :html-data="props.htmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <!-- L2-1 审定表 -->
      <L2TabAdjudication
        v-else-if="currentSheet === 'L2-1'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <!-- L2-2 明细表 -->
      <L2TabDetail
        v-else-if="currentSheet === 'L2-2'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <!-- L2-3 调整分录 -->
      <L2TabAdjustment
        v-else-if="currentSheet === 'L2-3'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <!-- L2-4 应付利息检查表 -->
      <L2TabInterestCheck
        v-else-if="currentSheet === 'L2-4'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <!-- 附注（上市/国企） -->
      <L2TabDisclosureListed
          :applicable-standards="applicableStandards"
        v-else-if="currentSheet === '附注上市'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <L2TabDisclosureSoe
          :applicable-standards="applicableStandards"
        v-else-if="currentSheet === '附注国企'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />
      <!-- OnlyOffice fallback: 未迁移 sheet -->
      <GtOnlyOfficeSheet
        v-else
        :wp-id="props.wpId"
        :sheet-name="props.sheetName ?? ''"
        style="height: 100%; min-height: 600px"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtL2InterestPayable.vue — L2 应付利息底稿主入口
 *
 * 由外层 GtWpRenderer 的 sheet 目录行控制当前显示的 sheet。
 * 组件接收 sheetName prop，正则提取末尾编码（L2/L2-1~L2-4/L2A），v-if 分发到对应子组件。
 * 不使用内部 el-tabs（避免双层 Tab 问题）。
 *
 * 科目覆盖：2231 应付利息（贷方/负债类！期末=期初+贷方-借方）
 * selfLoad: 当 htmlData 为 null 时自行调 render-config 加载数据。
 *
 * 集成：
 * - EventBus: substantive:adjudicated / l1:interest-calculated / l3:interest-calculated
 * - 跨底稿联动: 接收L1/L3利息测算，联动L8财务费用
 * - 版本追踪: useVersionTrail(autoSnapshot)
 * - 复核对话: provide openReviewDialog → 子组件 inject
 */
import { ref, computed, inject, onMounted, provide, defineAsyncComponent, toRef } from 'vue'
import http from '@/utils/http'
import { useCycleHtmlOoDualMode } from './composables/useCycleHtmlOoDualMode'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import CycleTabProcedure from './shared/CycleTabProcedure.vue'
import { WorkpaperRuntimeContextKey, type WorkpaperRuntimeContext } from './composables/useWorkpaperScaffold'

// ─── Lazy-loaded child components ────────────────────────────────────────────

// Core
const L2TabIndex = defineAsyncComponent(() => import('./l2/core/L2TabIndex.vue'))
const L2TabAdjudication = defineAsyncComponent(() => import('./l2/core/L2TabAdjudication.vue'))
const L2TabDetail = defineAsyncComponent(() => import('./l2/core/L2TabDetail.vue'))
const L2TabAdjustment = defineAsyncComponent(() => import('./l2/core/L2TabAdjustment.vue'))
const L2TabDisclosureListed = defineAsyncComponent(() => import('./l2/core/L2TabDisclosureListed.vue'))
const L2TabDisclosureSoe = defineAsyncComponent(() => import('./l2/core/L2TabDisclosureSoe.vue'))

// Inspection
const L2TabInterestCheck = defineAsyncComponent(() => import('./l2/inspection/L2TabInterestCheck.vue'))

// Shared
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'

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
 * L2TabIndex 目录行点击→通知外层 GtWpRenderer 切换 sheetName。
 * 外层 GtWpRenderer 监听 @navigate-sheet（对齐 K1 范式），此处 emit 向上传递请求。
 */
function handleNavigate(sheetName: string) {
  parentEmit('navigate-sheet', sheetName)
}

// ─── State ───────────────────────────────────────────────────────────────────

const isLoading = ref(true)
const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })

/**
 * 当前激活的 sheet（由外层 GtWpRenderer 通过 sheetName prop 控制）。
 * GtWpRenderer 传入完整 sheet_name（如"审定表L2-1"），
 * 正则提取末尾编码（L2/L2-1~L2-4/L2A）来匹配子组件。
 */
const currentSheet = computed(() => {
  const name = props.sheetName || 'L2'
  // 底稿目录 sheet → 显示 L2 底稿目录（对齐 K1）
  if (name.includes('底稿目录')) return 'L2'
  // 提取末尾的L2编码（L2/L2A/L2-1~L2-4）
  const match = name.match(/L2(?:-\d+)?[A-Z]?$|L2$/)
  if (match) return match[0]
  // 附注特殊匹配
  if (name.includes('上市')) return '附注上市'
  if (name.includes('国企')) return '附注国企'
  return name
})

const isProcedureSheet = computed(() => currentSheet.value === 'L2A')
/**
 * 同步能力单源（spec task 3.5 / AC 1.4）：模式开关的可见性来自 entry 级三层事实，
 * 不由宿主或 OO 服务探活独自决定。下方把它作为 `entrySync` 传给双模式 composable。
 */
const l2EntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => 'xlsx/gt-l2-interest-payable',
})

const procedureDualMode = useCycleHtmlOoDualMode({
  wpId: toRef(props, 'wpId') as any,
  storagePrefix: 'l2-proc:',
  entrySync: l2EntrySync,
})

// ─── Runtime Boundary（GtWpRenderer 统一提供 版本/复核/AI/displayPrefs + 挂真实 Host） ───
// 复核对话与版本历史由 Runtime Boundary 统一 provide('openReviewDialog') + version 承载，
// 本主入口不再本地 useWorkpaperReviewProvide / useWorkpaperVersionToolbar（避免重复 provider/Host）。
const runtime = inject<WorkpaperRuntimeContext | null>(WorkpaperRuntimeContextKey, null)
provide('scheduleAutoSnapshot', () => runtime?.version.scheduleAutoSnapshot())

// ─── 复核圆点（子组件 GtReviewTrigger 依赖） ───
const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(toRef(props, 'wpId'))
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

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
    console.warn('[GtL2InterestPayable] selfLoad failed:', err)
  }

  isLoading.value = false
}

// ─── Lifecycle ───────────────────────────────────────────────────────────────

onMounted(() => {
  selfLoad()
})
</script>

<style scoped>
.l2-interest-payable {
  padding: 12px;
}

.loading-container {
  padding: 24px;
}

.l2-procedure-toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
</style>
