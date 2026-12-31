<template>
  <div class="g6-other-bond-investment-ecl">
    <div v-if="isLoading" class="loading-container"><el-skeleton :rows="8" animated /></div>
    <div v-else-if="loadError" class="error-container">
      <el-card shadow="never">
        <el-result icon="error" title="数据加载失败" :sub-title="loadError">
          <template #extra>
            <el-button type="primary" @click="retrySelfLoad">重试</el-button>
          </template>
        </el-result>
      </el-card>
    </div>
    <template v-else>
      <div class="g6-other-bond-investment-ecl-toolbar">
        <el-segmented
          v-if="isHtmlSheet && g6OEntrySync.presentation.value.showModeSwitch"
          :model-value="dualMode.currentMode.value"
          :options="dualMode.modeOptions.value"
          size="small"
          @change="dualMode.onModeChange"
        />
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-g6-other-bond-investment-ecl" />
        <el-button size="small" @click="openVersionHistory()">版本历史</el-button>
        <el-tag v-if="isHtmlSheet && !dualMode.isOoAvailable.value" size="small" type="warning">OO不可用</el-tag>
      </div>

      <G6EclSheetStatusBar
        v-if="isHtmlSheet && dualMode.currentMode.value !== 'onlyoffice'"
        :all-responses="formData.allResponses.value"
      />

      <!-- 双模式：HTML sheet 切到 OnlyOffice -->
      <GtOnlyOfficeSheet
        v-if="isHtmlSheet && dualMode.currentMode.value === 'onlyoffice'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- G6-11 三阶段划分 -->
      <G6TabStageClassification
        v-else-if="currentSheet === 'stageClassification'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />

      <!-- G6-12 减值准备测算表 -->
      <G6TabImpairmentCalc
        v-else-if="currentSheet === 'impairmentCalc'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @imported="onSheetImported"
      />

      <!-- G6-13 预期信用损失计量测试 -->
      <G6TabEclMeasurement
        v-else-if="currentSheet === 'eclMeasurement'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
      />

      <!-- G6-14 减值准备转回核销检查 -->
      <G6TabReversalWriteOff
        v-else-if="currentSheet === 'reversalWriteOff'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @imported="onSheetImported"
      />

      <!-- G6-15 凭证检查表 -->
      <G6TabVoucherCheck
        v-else-if="currentSheet === 'voucherCheck'"
        :html-data="resolvedHtmlData"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :is-readonly="isReadonly"
        @imported="onSheetImported"
      />

      <!-- 兜底：未迁移/未匹配 sheet → OnlyOffice fallback -->
      <GtOnlyOfficeSheet
        v-else
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- 版本链/复核 Host 由 Runtime Boundary(GtWpRenderer) 统一挂载 -->
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtG6OtherBondInvestmentEcl.vue — G6 其他债权投资底稿(ECL组)主入口
 *
 * 已注册：htmlRendererRegistry 将 componentType `g6-other-bond-investment-ecl`
 * 异步加载本文件（短名变量 GtG6OtherBondEcl → import InvestmentEcl）。
 * 根目录 `GtG6OtherBondEcl.vue` 为历史简版桩，不再被 registry 引用。
 *
 * sheetName正则提取编码(G6-11~G6-15) → v-if分发到5个defineAsyncComponent子组件
 * 未匹配 → OnlyOffice fallback
 * 集成：onAfterSave snapshot + dualMode.reloadAll + provide reloadWorkpaperData
 *       + g6:save-items + @imported 重载 + 始终 loadAll
 */
import { ref, computed, onMounted, onBeforeUnmount, provide, inject, defineAsyncComponent } from 'vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { useG6EclDualMode } from './composables/useG6EclDualMode'
import { useG6EclFormData, type ChecklistResponse } from './composables/useG6EclFormData'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { matchG6SaveItemsEvent } from './composables/g6CrossHelpers'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'

// ─── defineAsyncComponent 懒加载所有子组件 ───────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
const G6EclSheetStatusBar = defineAsyncComponent(
  () => import('./g6-other-bond-investment-ecl/G6EclSheetStatusBar.vue'),
)
const G6TabStageClassification = defineAsyncComponent(
  () => import('./g6-other-bond-investment-ecl/impairment/G6TabStageClassification.vue'),
)
const G6TabImpairmentCalc = defineAsyncComponent(
  () => import('./g6-other-bond-investment-ecl/impairment/G6TabImpairmentCalc.vue'),
)
const G6TabEclMeasurement = defineAsyncComponent(
  () => import('./g6-other-bond-investment-ecl/impairment/G6TabEclMeasurement.vue'),
)
const G6TabReversalWriteOff = defineAsyncComponent(
  () => import('./g6-other-bond-investment-ecl/impairment/G6TabReversalWriteOff.vue'),
)
const G6TabVoucherCheck = defineAsyncComponent(
  () => import('./g6-other-bond-investment-ecl/voucher/G6TabVoucherCheck.vue'),
)

// ─── Props ──────────────────────────────────────────────────────────────────
const props = defineProps<{
  htmlData: Record<string, any> | null
  sheetName: string
  wpId: string
  projectId: string
  readonly?: boolean
}>()

// ─── sheetName 正则 → 编码映射 ──────────────────────────────────────────────
const SHEET_CODE_MAP: Record<string, string> = {
  'G6-11': 'stageClassification',
  'G6-12': 'impairmentCalc',
  'G6-13': 'eclMeasurement',
  'G6-14': 'reversalWriteOff',
  'G6-15': 'voucherCheck',
}

const isLoading = ref(true)
const loadError = ref<string | null>(null)
const selfLoadData = ref<Record<string, any> | null>(null)
const wpIdRef = computed(() => props.wpId)
const projectIdRef = computed(() => props.projectId)
const isReadonly = computed(() => !!props.readonly)

/** 提取当前sheetName对应的组件标识 */
const currentSheet = computed(() => {
  const name = props.sheetName || ''

  // 正则匹配：G6-11/G6-12/G6-13/G6-14/G6-15
  const codeMatch = name.match(/G6-1([1-5])/)
  if (codeMatch) {
    const code = `G6-1${codeMatch[1]}`
    return SHEET_CODE_MAP[code] || ''
  }

  return ''
})

/** 已迁移为HTML专属组件的sheet列表（支持双模式切换） */
const HTML_SHEETS = new Set([
  'stageClassification',
  'impairmentCalc',
  'eclMeasurement',
  'reversalWriteOff',
  'voucherCheck',
])
const isHtmlSheet = computed(() => HTML_SHEETS.has(currentSheet.value))

/** 解析后的 htmlData（优先使用prop，fallback到selfLoad结果） */
const resolvedHtmlData = computed(() => props.htmlData ?? selfLoadData.value)

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)

// ─── useG6EclFormData ───────────────────────────────────────────────────────
const formData = useG6EclFormData({
  wpId: wpIdRef,
  projectId: projectIdRef,
  onAfterSave: () => scheduleAutoSnapshot(),
})

// ─── 双模式切换（切回 HTML 时 reloadAll） ───────────────────────────────────
const dualMode = useG6EclDualMode({
  wpId: wpIdRef,
  sheetName: computed(() => props.sheetName || ''),
  reloadAll: () => formData.loadAll(),
})

// ─── 科目映射码注入（凭证检查子组件通过 inject 取用）────────────────────────
import { pickGTbSourceCodes } from './composables/gCycleAccountScope'
const _g6EclTbSourceCodes = computed(() => pickGTbSourceCodes(props.htmlData))
provide('tbSourceCodes', _g6EclTbSourceCodes)

provide('g6VersionTrailRef', versionTrailRef)
provide('g6OpenVersionHistory', openVersionHistory)
provide('reloadWorkpaperData', () => formData.loadAll())

function onSheetImported(): void {
  void formData.loadAll()
}

async function handleG6SaveItems(e: Event): Promise<void> {
  const items = matchG6SaveItemsEvent(e, props.wpId)
  if (!items?.length) return
  // 失败已由写队列提示并保留草稿；监听器里不再抛（否则成了未处理的 rejection），也不建快照
  try {
    await formData.saveItemsFromEvent(items as ChecklistResponse[])
  } catch {
    return
  }
  scheduleAutoSnapshot()
}

// ─── selfLoad：始终 loadAll；htmlData 缺失时再填充 selfLoadData ─────────────
async function selfLoad(): Promise<void> {
  try {
    await formData.loadAll()
    if (props.htmlData != null) return
    const parsed = formData.parseContent()
    if (parsed && Object.keys(parsed).length > 0) {
      selfLoadData.value = parsed as Record<string, any>
    }
  } catch (err: any) {
    loadError.value = err?.message || '加载渲染配置失败'
  }
}

async function retrySelfLoad(): Promise<void> {
  loadError.value = null
  isLoading.value = true
  await selfLoad()
  isLoading.value = false
}

// ─── 生命周期 ───────────────────────────────────────────────────────────────
onMounted(async () => {
  window.addEventListener('g6:save-items', handleG6SaveItems)
  await selfLoad()
  isLoading.value = false
})

onBeforeUnmount(() => {
  window.removeEventListener('g6:save-items', handleG6SaveItems)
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
const g6OEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => 'xlsx/gt-g6-other-bond-investment-ecl',
})

</script>

<style scoped>
.g6-other-bond-investment-ecl { padding: 12px; }
.loading-container { padding: 24px; }
.error-container { padding: 24px; }
.g6-other-bond-investment-ecl-toolbar { margin-bottom: 8px; display: flex; gap: 8px; align-items: center; }
</style>
