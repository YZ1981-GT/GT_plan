<template>
  <div class="i3-goodwill">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <div v-if="isHtmlSheet && currentSheet !== 'I3'" class="i3-header-toolbar">
        <el-segmented
          v-if="dualMode.isOoAvailable.value && i3GEntrySync.presentation.value.showModeSwitch"
          :model-value="dualMode.currentMode.value"
          :options="dualMode.modeOptions"
          size="small"
          @change="dualMode.onModeChange"
        />
        <!--
          能力披露（spec task 3.5 / AC 1.5）：上面的模式开关一旦被同步能力单源藏起来，
          这里必须讲清楚「为什么没有在线编辑」+ 可操作的下一步。只隐藏开关不给原因，
          比显示一个打不开的假开关更糟。entry id 与开关的门用**同一个**表达式。
        -->
        <GtEntrySyncCapabilityNotice :entry-id="SYNC_ENTRY_ID" />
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
        <!-- 底稿目录 I3 -->
        <I3TabIndex
          v-if="currentSheet === 'I3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I3A 程序表 → OO fallback（程序表） -->
        <GtOnlyOfficeSheet
          v-else-if="currentSheet === 'I3A'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :sheet-name="props.sheetName || ''"
          :readonly="isReadonly"
          style="height: calc(100vh - 180px)"
        />

        <!-- I3-1 审定表（66公式，商誉不摊销！） -->
        <template v-else-if="currentSheet === 'I3-1'">
          <HiFourTableSourcePanel
            v-if="props.htmlData?.hi_extraction_enabled"
            :wp-code="'I3'"
            :segments="getHiExtractionSegments('I3')"
            :all-responses="allResponses"
            :is-readonly="isReadonly"
            @refresh-complete="selfLoad()"
          />
          <I3TabAdjudication
            :wp-id="props.wpId"
            :project-id="props.projectId"
            :all-responses="allResponses"
            :tb-data="tbData"
            :is-readonly="isReadonly"
            :html-data="props.htmlData"
            @save="handleChildSave"
            @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
          />
        </template>

        <!-- I3-2 明细表（原值/减值双表滚动） -->
        <I3TabDetail
          v-else-if="currentSheet === 'I3-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
        />

        <!-- I3-3 调整分录汇总 -->
        <I3TabAdjustment
          v-else-if="currentSheet === 'I3-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I3-4 入账价值测算表 -->
        <I3TabInitialValue
          v-else-if="currentSheet === 'I3-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I3-5 针对性检查表 -->
        <I3TabTargetedCheck
          v-else-if="currentSheet === 'I3-5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I3-6 商誉减值测试（CGU分摊） -->
        <I3TabImpairmentTest
          v-else-if="currentSheet === 'I3-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I3-7 可收回金额测试（对齐致同 Excel：公允净额 + DCF/CAPM） -->
        <I3TabRecoverableTest
          v-else-if="currentSheet === 'I3-7'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- I3-8 复核公司减值测试过程及结论（对齐 Excel 1~11 + 二） -->
        <I3TabReviewProcess
          v-else-if="currentSheet === 'I3-8'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 附注披露（上市公司） -->
        <I3TabDisclosureListed
          v-else-if="currentSheet === '附注上市'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
          :cross-sheet-auto-fill="crossSheet.disclosureAutoFill.value"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 附注披露（国有企业） -->
        <I3TabDisclosureSoe
          v-else-if="currentSheet === '附注国企'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          :applicable-standards="applicableStandards"
          :cross-sheet-auto-fill="crossSheet.disclosureAutoFill.value"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 市场平均收益率参考数据 → OO fallback -->
        <GtOnlyOfficeSheet
          v-else-if="currentSheet === '参考数据'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :sheet-name="props.sheetName || ''"
          :readonly="isReadonly"
          style="height: calc(100vh - 180px)"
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
 * GtI3Goodwill.vue — I3 商誉底稿主入口
 *
 * sheetName prop v-if 分发到全部11个子组件，无内部 el-tabs。
 * 外层 GtWpRenderer 通过底稿目录行(chips)控制当前 sheet。
 * selfLoad: 当 htmlData prop 为 null 时自行调 render-config。
 *
 * 商誉核心特殊：
 * - 不摊销！仅年度减值测试
 * - 期末=期初+新并购-减值（只减不增）
 * - DCF资产组(CGU)模型
 * - 减值先冲商誉再分摊至资产组其他资产
 *
 * Spec: .kiro/specs/i3-goodwill/ Task 1.1
 * Requirements: 1.1-1.10
 */
import { fetchTrialBalanceRows, tbSumUnder } from '@/services/trialBalanceRows'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { ref, computed, onMounted, provide, toRef, defineAsyncComponent, inject, watch } from 'vue'
import { ElMessage } from 'element-plus'
import http from '@/utils/http'
import { I_SEGMENT_COST, iCycleQueryCodes, pickITbSourceCodes } from './composables/iCycleAccountScope'
import type { TbSourceCodes } from './composables/shared/tbSourceCodes'
import { WorkpaperRuntimeContextKey } from './composables/useWorkpaperScaffold'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'
import { useI3DualMode } from './composables/useI3DualMode'
import { useI3CrossSheet } from './composables/useI3CrossSheet'
import HiFourTableSourcePanel from './shared/HiFourTableSourcePanel.vue'
import { getHiExtractionSegments } from './composables/hiExtractionSegments'

// ─── Lazy-loaded 子组件 ──────────────────────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))
const GtWpVersionTrail = defineAsyncComponent(() => import('./version-trail/GtWpVersionTrail.vue'))

// core
const I3TabIndex = defineAsyncComponent(() => import('./i3/core/I3TabIndex.vue'))
const I3TabAdjudication = defineAsyncComponent(() => import('./i3/core/I3TabAdjudication.vue'))
const I3TabDetail = defineAsyncComponent(() => import('./i3/core/I3TabDetail.vue'))
const I3TabAdjustment = defineAsyncComponent(() => import('./i3/core/I3TabAdjustment.vue'))
const I3TabInitialValue = defineAsyncComponent(() => import('./i3/core/I3TabInitialValue.vue'))
const I3TabTargetedCheck = defineAsyncComponent(() => import('./i3/core/I3TabTargetedCheck.vue'))
const I3TabDisclosureListed = defineAsyncComponent(() => import('./i3/core/I3TabDisclosureListed.vue'))
const I3TabDisclosureSoe = defineAsyncComponent(() => import('./i3/core/I3TabDisclosureSoe.vue'))

// impairment
const I3TabImpairmentTest = defineAsyncComponent(() => import('./i3/impairment/I3TabImpairmentTest.vue'))
const I3TabRecoverableTest = defineAsyncComponent(() => import('./i3/impairment/I3TabRecoverableTest.vue'))
const I3TabReviewProcess = defineAsyncComponent(() => import('./i3/impairment/I3TabReviewProcess.vue'))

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

// 适用准则：显式 prop > 本 sheet html_data > runtime context（scaffold 从 render-config
// 顶层注入）。收敛到共享 composable，兼容 v2 对象 / 逗号串 / JSON 串。
const applicableStandards = useHostApplicableStandards({
  explicit: () => props.applicableStandards,
  htmlData: () => props.htmlData,
})

// ─── State ───────────────────────────────────────────────────────────────────
const isReadonly = computed(() => !!props.readonly)
const isLoading = ref(true)
const allResponses = ref<Map<string, any>>(new Map())
/**
 * 商誉原值试算表数据。字段名沿用子组件契约（1711 是标准码），值按本项目报表取数口径给
 * 商誉原值段的科目取；render 未下发时用标准码 1711。
 */
const tbData = ref({
  unadjusted1711: 0,
  audited1711: 0,
})
/** 自载（父级没给 htmlData）时 render-config 下发的科目溯源；父级 htmlData 有值时不用 */
const _i3SelfLoadedTbSource = ref<TbSourceCodes | null>(null)

// 跨 sheet 联动（供子页 inject）
const crossSheet = useI3CrossSheet(allResponses)
provide('i3CrossSheet', crossSheet)
provide('i3AllResponses', allResponses)

// ─── 双模式 useI3DualMode (OO 健康检查 + el-segmented) ──────────────────────
const wpIdRef = computed(() => props.wpId)
const dualMode = useI3DualMode({
  wpId: wpIdRef,
  sheetName: computed(() => props.sheetName || ''),
  reloadAll: async () => { void selfLoad() },
})

/** 当前 sheet 是否为 HTML 可渲染（有匹配子组件） */
const isHtmlSheet = computed(() => currentSheet.value !== '')

/** 从 sheetName 提取编码 (I3/I3A/I3-1~I3-8/附注) */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  // 附注匹配
  if (/附注.*上市/.test(name)) return '附注上市'
  if (/附注.*国企|国有企业/.test(name)) return '附注国企'
  if (/附注/.test(name)) return name.includes('国企') || name.includes('国有') ? '附注国企' : '附注上市'
  // 程序表 I3A
  if (/I3A/.test(name)) return 'I3A'
  // 市场平均收益率(参考数据) → OO fallback
  if (/市场平均收益率/.test(name)) return '参考数据'
  // I3-N 编码（I3-1 到 I3-8）
  const m = name.match(/(I3-\d+)/)
  if (m) return m[1]
  // 底稿目录 I3（无后缀）
  if (/底稿目录/.test(name) || (/\bI3\b/.test(name) && !/I3-/.test(name) && !/I3A/.test(name))) return 'I3'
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
  } catch (err: any) {
    const msg = err?.response?.data?.detail || err?.response?.data?.message || err?.message || '保存失败'
    console.error('[GtI3Goodwill] save failed:', itemId, err)
    ElMessage.error(`底稿保存失败（${itemId}）：${msg}`)
  }
}

// ─── TB自动取数（商誉原值，科目取本项目报表取数口径） ─────────────────────────────
async function _loadTbData(): Promise<void> {
  if (!props.projectId) return
  const codes = iCycleQueryCodes(_i3TbSourceCodes.value, 'I3', I_SEGMENT_COST)
  if (!codes.length) return
  try {
    // 经试算表唯一入口取数（年度为空时后端按项目审计年度取）
    const { rows } = await fetchTrialBalanceRows(props.projectId, { year: props.year, accountPrefix: codes })
    tbData.value = {
      unadjusted1711: tbSumUnder(rows, codes, 'unadjusted_amount') ?? 0,
      audited1711: tbSumUnder(rows, codes, 'audited_amount') ?? 0,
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
        params: { force_component_type: 'i3-goodwill' },
        _silent: true,
      } as any)
      const data = res.data?.data || res.data
      if (data?.sheets && Array.isArray(data.sheets)) {
        const map = new Map<string, any>()
        for (const sheet of data.sheets) {
          _mergeResponses(map, sheet.html_data?.allResponses)
          _mergeResponses(map, sheet.html_data?.responses_snapshot)
          // 自载场景没有父级 htmlData：科目口径取 render 下发的报表取数口径
          _i3SelfLoadedTbSource.value ??= pickITbSourceCodes(sheet.html_data)
        }
        allResponses.value = map
      }
      _i3SelfLoadedTbSource.value ??= pickITbSourceCodes(data?.html_data ?? data)
    }
  } catch (err) {
    console.warn('[GtI3Goodwill] selfLoad failed:', err)
  } finally {
    isLoading.value = false
  }
}

// openReviewDialog 由 Runtime Boundary(GtWpRenderer) 统一 provide（真实复核对话）

// ─── Runtime Boundary：版本链/复核由 GtWpRenderer 统一提供，不再本地重复接线 ───
const runtime = inject(WorkpaperRuntimeContextKey, null)
const versionTrailRef = runtime?.version.versionTrailRef ?? ref<{ openDrawer: () => void } | null>(null)
const openVersionHistory = runtime?.version.openVersionHistory ?? (() => undefined)
const scheduleAutoSnapshot = runtime?.version.scheduleAutoSnapshot ?? (() => undefined)
provide('i3VersionTrailRef', versionTrailRef)
provide('i3OpenVersionHistory', openVersionHistory)

// ─── tbSourceCodes provide（voucher-attach-account-mapping-closure 任务 19）───
// 父级 htmlData 优先；自载（htmlData 为空）时用 selfLoad 取到的 render 下发值
const _i3TbSourceCodes = computed(() => pickITbSourceCodes(props.htmlData) ?? _i3SelfLoadedTbSource.value)
provide('tbSourceCodes', _i3TbSourceCodes)
// 科目口径变了（render 重新下发 / 自载取到）就按新口径重新取试算表
watch(
  () => iCycleQueryCodes(_i3TbSourceCodes.value, 'I3', I_SEGMENT_COST).join(','),
  () => { void _loadTbData() },
)

// ─── Lifecycle ───────────────────────────────────────────────────────────────
onMounted(() => {
  // 先自载（可能带回 render 的科目溯源），再按该口径取试算表
  void selfLoad().then(() => _loadTbData())
})
/**
 * 同步能力单源（spec workpaper-html-onlyoffice-bidirectional-writeback-closure
 * · task 3.5 / AC 1.4）：模式开关的可见性来自 entry 级三层事实，不由本宿主判断。
 *
 * 🔴 `SYNC_ENTRY_ID` 取自 `sync/workpaperSyncManifest.generated.ts` 里 `hostPath`
 * 指向本文件的那条 entry（manifest 是 entry 身份的生成真源）。它在这里是个字面量，
 * 所以由 `sync/__tests__/entrySyncHostWiringContract.spec.ts` 钉住两边一致 ——
 * 否则宿主与真源会各自漂移。
 *
 * 🔴 声明位置在 setup 末尾是**有意**的：`useEntrySyncReadiness` 内部
 * `watch(..., { immediate: true })` 会在 setup 期立即读下面三个 getter，放在
 * `props` 之前会让 `props` 落在 TDZ 里（运行时 ReferenceError，静态门看不出来）。
 */
const SYNC_ENTRY_ID = 'xlsx/gt-i3-goodwill'
const i3GEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => SYNC_ENTRY_ID,
})

</script>

<style scoped>
.i3-goodwill {
  width: 100%;
  min-height: 400px;
}

.loading-container {
  padding: 24px;
}

.i3-header-toolbar {
  padding: 8px 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  display: flex;
  align-items: center;
  gap: 12px;
}
</style>
