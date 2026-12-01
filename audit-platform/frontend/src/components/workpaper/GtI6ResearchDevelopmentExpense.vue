<template>
  <div class="i6-research-development-expense">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <div v-if="isHtmlSheet && currentSheet !== 'I6'" class="i6-header-toolbar">
        <el-segmented
          v-if="dualMode.isOoAvailable.value && i6REntrySync.presentation.value.showModeSwitch"
          :model-value="dualMode.currentMode.value"
          :options="dualMode.modeOptions"
          size="small"
          @change="dualMode.onModeChange"
        />
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-i6-research-development-expense" />
        <el-tag v-if="isHtmlSheet && !dualMode.isOoAvailable.value && !dualMode.checking.value" size="small" type="info">仅结构化视图</el-tag>
      </div>

      <!-- OnlyOffice 模式 -->
      <GtOnlyOfficeSheet
        v-if="isHtmlSheet && dualMode.currentMode.value === 'onlyoffice'"
        :wp-id="props.wpId"
        :project-id="props.projectId"
        :sheet-name="props.sheetName || ''"
        :readonly="isReadonly"
        style="height: calc(100vh - 180px)"
      />

      <!-- HTML 结构化视图 -->
      <template v-else-if="dualMode.currentMode.value === 'html'">
        <!-- 底稿目录 -->
        <I6TabIndex
          v-if="currentSheet === 'I6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I6A 程序表 -->
        <CycleTabProcedure
          v-else-if="currentSheet === 'I6A'"
          sheet-code="I6A"
          :html-data="props.htmlData"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
        />

        <!-- I6-1 审定表（损益类！73公式） -->
        <template v-else-if="currentSheet === 'I6-1'">
          <HiFourTableSourcePanel
            v-if="props.htmlData?.hi_extraction_enabled"
            :wp-code="'I6'"
            :segments="getHiExtractionSegments('I6')"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            @refresh-complete="selfLoad()"
          />
          <I6TabAdjudication
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :tb-data="tbData"
            :is-readonly="isReadonly"
            :applicable-standards="applicableStandards"
            :html-data="props.htmlData"
            @save="handleChildSave"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
          />
        </template>

        <!-- I6-2 明细表（月度12列横向） -->
        <I6TabDetail
          v-else-if="currentSheet === 'I6-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :tb-data="tbData"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I6-3 调整分录 -->
        <I6TabAdjustment
          v-else-if="currentSheet === 'I6-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I6-4 针对性检查 -->
        <I6TabTargetedCheck
          v-else-if="currentSheet === 'I6-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :year="props.year"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I6-5 截止测试（账→单据） -->
        <I6TabCutoffForward
          v-else-if="currentSheet === 'I6-5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :year="props.year"
          :all-responses="allResponses"
          :save-response="saveResponse"
          :is-readonly="isReadonly"
          @save="emit('save')"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I6-6 截止测试（单据→账） -->
        <I6TabCutoffBackward
          v-else-if="currentSheet === 'I6-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :year="props.year"
          :all-responses="allResponses"
          :save-response="saveResponse"
          :is-readonly="isReadonly"
          @save="emit('save')"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 附注披露（上市） -->
        <I6TabDisclosureListed
          v-else-if="currentSheet === '附注上市' && disclosureVis.listed"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
          @save="handleChildSave"
        />

        <!-- 附注披露（国企） -->
        <I6TabDisclosureSoe
          v-else-if="currentSheet === '附注国企' && disclosureVis.soe"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
          @save="handleChildSave"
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
 * GtI6ResearchDevelopmentExpense.vue — I6 研发费用底稿主入口
 *
 * sheetName prop v-if 分发到全部子组件，无内部 el-tabs。
 * 外层 GtWpRenderer 通过底稿目录行(chips)控制当前 sheet。
 * selfLoad: 当 htmlData prop 为 null 时自行调 render-config。
 * checklist_responses 前缀: "I6-{sheet}-{field}"
 *
 * 损益类科目（6602研发费用）— 取发生额非余额！与H10同款处理。
 * I6↔I2双向联动：费用化+资本化=研发总额（VR-I6-01）
 *
 * Spec: .kiro/specs/i6-research-development-expense/ Task 1.1
 * Requirements: 1.1-1.10
 */
import { fetchTrialBalanceRows, tbSumUnder } from '@/services/trialBalanceRows'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { ref, computed, onMounted, provide, toRef, defineAsyncComponent, inject, watch } from 'vue'
import http from '@/utils/http'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { iCycleQueryCodes, pickITbSourceCodes } from './composables/iCycleAccountScope'
import type { TbSourceCodes } from './composables/shared/tbSourceCodes'
import { useI6DualMode } from './composables/useI6DualMode'
import { useI6CrossSheet } from './composables/useI6CrossSheet'
import { resolveI6DisclosureVisibility } from './composables/i6ApplicableSheets'
import CycleTabProcedure from './shared/CycleTabProcedure.vue'
import HiFourTableSourcePanel from './shared/HiFourTableSourcePanel.vue'
// AC 1.4 / BP-10：I 循环第一处挂载（spec i-cycle-sync-foundation-and-first-canary · Task 21）。
// 文案唯一真源是 sync/entrySyncPresentation.ts —— 宿主里**不得**内联任何提示中文。
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { getHiExtractionSegments } from './composables/hiExtractionSegments'

// ─── Lazy-loaded 子组件 ──────────────────────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
const GtWpVersionTrail = defineAsyncComponent(() => import('./version-trail/GtWpVersionTrail.vue'))

// core
const I6TabIndex = defineAsyncComponent(() => import('./i6/core/I6TabIndex.vue'))
const I6TabAdjudication = defineAsyncComponent(() => import('./i6/core/I6TabAdjudication.vue'))
const I6TabDetail = defineAsyncComponent(() => import('./i6/core/I6TabDetail.vue'))
const I6TabAdjustment = defineAsyncComponent(() => import('./i6/core/I6TabAdjustment.vue'))
const I6TabTargetedCheck = defineAsyncComponent(() => import('./i6/core/I6TabTargetedCheck.vue'))
const I6TabDisclosureListed = defineAsyncComponent(() => import('./i6/core/I6TabDisclosureListed.vue'))
const I6TabDisclosureSoe = defineAsyncComponent(() => import('./i6/core/I6TabDisclosureSoe.vue'))

// cutoff
const I6TabCutoffForward = defineAsyncComponent(() => import('./i6/cutoff/I6TabCutoffForward.vue'))
const I6TabCutoffBackward = defineAsyncComponent(() => import('./i6/cutoff/I6TabCutoffBackward.vue'))

// ─── Props & Emits ───────────────────────────────────────────────────────────
const props = defineProps<{
  wpId: string
  projectId: string
  wpCode?: string
  sheetName?: string
  year?: number
  htmlData?: any
  readonly?: boolean
  applicableStandards?: string[]
}>()

const emit = defineEmits<{ (e: 'save'): void; (e: 'completed'): void; (e: 'navigate-sheet', sheetName: string): void }>()

const runtime = inject(WorkpaperRuntimeContextKey, null)

// ─── State ───────────────────────────────────────────────────────────────────
const isReadonly = computed(() => !!props.readonly)
// 适用准则：显式 prop > 本 sheet html_data > runtime context（scaffold 从 render-config
// 顶层注入）。收敛到共享 composable，兼容 v2 对象 / 逗号串 / JSON 串。
const applicableStandards = useHostApplicableStandards({
  explicit: () => props.applicableStandards,
  htmlData: () => props.htmlData,
})
const disclosureVis = computed(() => resolveI6DisclosureVisibility(applicableStandards.value))
const isLoading = ref(true)
const allResponses = ref<Map<string, any>>(new Map())
/**
 * 研发费用试算表数据。字段名沿用子组件契约（不代表科目码是 6602，那是管理费用）；
 * 值按本项目报表取数口径的研发费用科目取（未下发时标准码 6604）。
 */
const tbData = ref({
  /** 研发费用未审发生额 */
  unadjusted6602: 0,
  /** 研发费用审定发生额 */
  audited6602: 0,
})
/** 自载（父级没给 htmlData）时 render-config 下发的科目溯源；父级 htmlData 有值时不用 */
const _i6SelfLoadedTbSource = ref<TbSourceCodes | null>(null)

// ─── 双模式 useI6DualMode (OO 健康检查 + el-segmented) ──────────────────────
const dualMode = useI6DualMode({
  wpId: computed(() => props.wpId),
  sheetName: computed(() => props.sheetName || ''),
  reloadAll: async () => { await selfLoad() },
})

const crossSheet = useI6CrossSheet(allResponses)
provide('i6CrossSheet', crossSheet)

/** 当前 sheet 是否为 HTML 可渲染（有匹配子组件） */
const isHtmlSheet = computed(() => currentSheet.value !== '')

/**
 * 从 sheetName 提取编码 (I6/I6A/I6-1~I6-6/附注)
 * 损益类底稿 — 审定取发生额非余额
 */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  // 底稿目录
  if (/底稿目录/.test(name)) return 'I6'
  // 附注匹配（不可见时回退目录）
  if (/附注.*上市/.test(name)) return disclosureVis.value.listed ? '附注上市' : 'I6'
  if (/附注.*国/.test(name)) return disclosureVis.value.soe ? '附注国企' : 'I6'
  // 程序表 I6A
  if (/I6A/.test(name)) return 'I6A'
  // I6-N 编码（I6-1 到 I6-6）
  const m = name.match(/(I6-\d+)/)
  if (m) return m[1]
  // 底稿目录 I6（无后缀）
  if (/底稿目录/.test(name) || (/\bI6\b/.test(name) && !/I6-/.test(name) && !/I6A/.test(name))) return 'I6'
  return ''
})

// ─── 子组件 save 回调（持久化 checklist_responses） ────────────────────────────
async function handleChildSave(itemId: string, value: any): Promise<void> {
  if (!props.wpId) return
  const strVal = value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null
  // 乐观更新本地 Map
  allResponses.value.set(itemId, { item_id: itemId, conclusion: null, remark: strVal })
  try {
    await http.put(`/api/workpapers/${props.wpId}/checklist-responses`, {
      project_id: props.projectId,
      items: [{ item_id: itemId, conclusion: null, remark: strVal }],
    })
  } catch {
    // 静默失败，数据保留在本地
  }
}

/** 批量 save（I6-5/I6-6 截止测试等子组件契约） */
async function saveResponse(_sheetCode: string, data: Record<string, any>): Promise<void> {
  if (!props.wpId) return
  const items = Object.entries(data).map(([item_id, value]) => ({
    item_id,
    conclusion: null,
    remark: value != null ? (typeof value === 'string' ? value : JSON.stringify(value)) : null,
  }))
  for (const it of items) allResponses.value.set(it.item_id, it)
  try {
    await http.put(`/api/workpapers/${props.wpId}/checklist-responses`, {
      project_id: props.projectId,
      items,
    })
  } catch {
    // 静默失败，数据保留在本地
  }
}

// ─── TB自动取数（研发费用 — 损益类取发生额！科目取本项目报表取数口径） ─────────────
async function _loadTbData(): Promise<void> {
  if (!props.projectId) return
  const codes = iCycleQueryCodes(_i6TbSourceCodes.value, 'I6')
  if (!codes.length) {
    tbData.value = { unadjusted6602: 0, audited6602: 0 }
    return
  }
  try {
    // 经试算表唯一入口取数（年度为空时后端按项目审计年度取）；损益类未审数即本期发生额
    const { rows } = await fetchTrialBalanceRows(props.projectId, { year: props.year, accountPrefix: codes })
    tbData.value = {
      unadjusted6602: tbSumUnder(rows, codes, 'unadjusted_amount') ?? 0,
      audited6602: tbSumUnder(rows, codes, 'audited_amount') ?? 0,
    }
  } catch {
    // TB取数失败静默处理
  }
}

// ─── selfLoad ────────────────────────────────────────────────────────────────
/** 合并一个 responses 对象（{item_id: {...}}）到目标 Map —— 与 H 类宿主同款 */
function _mergeResponses(map: Map<string, any>, src: any): void {
  if (!src || typeof src !== 'object') return
  for (const [k, v] of Object.entries(src)) map.set(k, (v && typeof v === 'object' && !Array.isArray(v)) ? { item_id: k, ...v } : { item_id: k, remark: v })
}

async function selfLoad(): Promise<void> {
  try {
    if (props.htmlData) {
      const map = new Map<string, any>()
      _mergeResponses(map, props.htmlData.allResponses)
      _mergeResponses(map, props.htmlData.responses_snapshot)
      if (map.size > 0) allResponses.value = map
    } else {
      // selfLoad: 自行调用 render-config
      const res = await http.get(`/api/workpapers/${props.wpId}/render-config`, {
        params: { force_component_type: 'i6-research-development-expense' },
        _silent: true,
      } as any)
      const data = res.data?.data || res.data
      if (data?.sheets && Array.isArray(data.sheets)) {
        const map = new Map<string, any>()
        for (const sheet of data.sheets) {
          _mergeResponses(map, sheet.html_data?.allResponses)
          _mergeResponses(map, sheet.html_data?.responses_snapshot)
          // 自载场景没有父级 htmlData：科目口径取 render 下发的报表取数口径
          _i6SelfLoadedTbSource.value ??= pickITbSourceCodes(sheet.html_data)
        }
        allResponses.value = map
      }
      _i6SelfLoadedTbSource.value ??= pickITbSourceCodes(data?.html_data ?? data)
    }
  } catch (err) {
    console.warn('[GtI6ResearchDevelopmentExpense] selfLoad failed:', err)
  } finally {
    isLoading.value = false
  }
}

// openReviewDialog 由 Runtime Boundary(GtWpRenderer) 统一 provide（真实复核对话）

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供，不再本地重复接线 ───
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)
provide('i6VersionTrailRef', versionTrailRef)
provide('i6OpenVersionHistory', openVersionHistory)

// ─── tbSourceCodes provide（voucher-attach-account-mapping-closure 任务 19）───
// 父级 htmlData 优先；自载（htmlData 为空）时用 selfLoad 取到的 render 下发值
const _i6TbSourceCodes = computed(() => pickITbSourceCodes(props.htmlData) ?? _i6SelfLoadedTbSource.value)
provide('tbSourceCodes', _i6TbSourceCodes)
// 科目口径变了（render 重新下发 / 自载取到）就按新口径重新取试算表
watch(() => iCycleQueryCodes(_i6TbSourceCodes.value, 'I6').join(','), () => { void _loadTbData() })

// ─── Lifecycle ───────────────────────────────────────────────────────────────
onMounted(() => {
  // 先自载（可能带回 render 的科目溯源），再按该口径取试算表
  void selfLoad().then(() => _loadTbData())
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
const i6REntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => 'xlsx/gt-i6-research-development-expense',
})

</script>

<style scoped>
.i6-research-development-expense {
  width: 100%;
  min-height: 400px;
}
.loading-container {
  padding: 24px;
}
.i6-header-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
</style>
