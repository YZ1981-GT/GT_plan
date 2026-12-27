<template>
  <div class="k2-other-current-assets">
    <div v-if="isLoading" class="loading-container">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else>
      <!-- 目录页(currentSheet==='K2')不显示双模式工具栏 -->
      <div v-if="isHtmlSheet && currentSheet !== 'K2'" class="k2-header-toolbar">
        <el-segmented
          v-if="dualMode.isOoAvailable.value && k2OEntrySync.presentation.value.showModeSwitch"
          :model-value="dualMode.currentMode.value"
          :options="dualMode.modeOptions"
          size="small"
          @change="dualMode.onModeChange"
        />
        <GtEntrySyncCapabilityNotice entry-id="xlsx/gt-k2-other-current-assets" />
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
        <K2TabIndex
          v-if="currentSheet === 'K2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- K2A 程序表（复用 GtAProgramConsole） -->
        <CycleTabProcedure
          v-else-if="currentSheet === 'K2A'"
          sheet-code="K2A"
          :html-data="props.htmlData"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :is-readonly="isReadonly"
        />

        <!-- K2-1 审定表 -->
        <K2TabAdjudication
          v-else-if="currentSheet === 'K2-1'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :tb-data="tbData"
          :prefill="adjudicationPrefill"
          :tb-source-codes="tbSourceCodes"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @remove="handleChildRemove"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- K2-2 明细表 -->
        <K2TabDetail
          v-else-if="currentSheet === 'K2-2'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :tb-source-codes="tbSourceCodes"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- K2-3 调整分录 -->
        <K2TabAdjustment
          v-else-if="currentSheet === 'K2-3'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :tb-source-codes="tbSourceCodes"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- K2-4 合同取得成本明细 -->
        <K2TabContractCost
          v-else-if="currentSheet === 'K2-4'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- K2-5 摊销测算 -->
        <K2TabAmortization
          v-else-if="currentSheet === 'K2-5'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- K2-6 检查表（凭证级测试） -->
        <K2TabCheck
          v-else-if="currentSheet === 'K2-6'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :tb-source-codes="tbSourceCodes"
          :is-readonly="isReadonly"
          :year="props.year"
          @save="handleChildSave"
          @navigate-sheet="(s: string) => emit('navigate-sheet', s)"
        />

        <!-- 附注披露（上市） -->
        <K2TabDisclosureListed
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === '附注上市'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
          @save="handleChildSave"
        />

        <!-- 附注披露（国企） -->
        <K2TabDisclosureSoe
          :applicable-standards="applicableStandards"
          v-else-if="currentSheet === '附注国企'"
          :wp-id="props.wpId"
          :project-id="props.projectId"
          :all-responses="allResponses"
          :is-readonly="isReadonly"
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
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * GtK2OtherCurrentAssets.vue — K2 其他流动资产底稿主入口
 *
 * sheetName prop v-if 分发到全部子组件，无内部 el-tabs。
 * 外层 GtWpRenderer 通过底稿目录行(chips)控制当前 sheet。
 * selfLoad: 当 htmlData prop 为 null 时自行调 render-config。
 * checklist_responses 前缀: "K2-{sheet}-{field}"
 *
 * 科目：其他流动资产（报表行 BS-014 → 实证 TB('1901')，借方/资产类）
 * 核心：合同取得成本 + 摊销测算引擎（直线法/进度法）+ 资产类三角勾稽
 *
 * Spec: .kiro/specs/k2-other-current-assets/ Task 1.1
 * Requirements: 1.1-1.10
 */
import { fetchTrialBalanceRows } from '@/services/trialBalanceRows'
import { useEntrySyncReadiness } from './sync/useEntrySyncReadiness'
import { ref, computed, onMounted, onBeforeUnmount, inject, defineAsyncComponent, toRef } from 'vue'
import { ElMessage } from 'element-plus'
import { useWorkpaperReviewThreads } from './composables/useWorkpaperReviewThreads'
import { useChecklistPersistence } from '@/composables/workpaper/useChecklistPersistence'
import { collectChecklistResponses, toChecklistPatch } from '@/composables/workpaper/checklistPersistenceHelpers'
import {
  WorkpaperRuntimeContextKey,
  type WorkpaperRuntimeContext,
} from './composables/useWorkpaperScaffold'
import {
  sumLongestPrefixOnly,
  tbQueryCodes,
  type TbSourceCodes,
} from './composables/shared/tbSourceCodes'
import CycleTabProcedure from './shared/CycleTabProcedure.vue'

/** 原值兜底标准码（报表行 BS-014 实证公式 `TB('1901','期末余额')`） */
const K2_GROSS_FALLBACK_STANDARD = '1901'
// ─── Lazy-loaded 子组件 ──────────────────────────────────────────────────────
const GtOnlyOfficeSheet = defineAsyncComponent(() => import('./GtOnlyOfficeSheet.vue'))

// core
const K2TabIndex = defineAsyncComponent(() => import('./k2/core/K2TabIndex.vue'))
const K2TabAdjudication = defineAsyncComponent(() => import('./k2/core/K2TabAdjudication.vue'))
const K2TabDetail = defineAsyncComponent(() => import('./k2/core/K2TabDetail.vue'))
const K2TabAdjustment = defineAsyncComponent(() => import('./k2/core/K2TabAdjustment.vue'))
const K2TabDisclosureListed = defineAsyncComponent(() => import('./k2/core/K2TabDisclosureListed.vue'))
const K2TabDisclosureSoe = defineAsyncComponent(() => import('./k2/core/K2TabDisclosureSoe.vue'))

// amortization
const K2TabContractCost = defineAsyncComponent(() => import('./k2/amortization/K2TabContractCost.vue'))
const K2TabAmortization = defineAsyncComponent(() => import('./k2/amortization/K2TabAmortization.vue'))

// inspection
const K2TabCheck = defineAsyncComponent(() => import('./k2/inspection/K2TabCheck.vue'))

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

// ─── State ───────────────────────────────────────────────────────────────────
const isReadonly = computed(() => !!props.readonly)
const applicableStandards = useHostApplicableStandards({ htmlData: () => props.htmlData })
const isLoading = ref(true)
const wpIdRef = computed(() => props.wpId)
const projectIdRef = computed<string | undefined>(() => props.projectId || undefined)
const persistence = useChecklistPersistence({ wpId: wpIdRef, projectId: projectIdRef })
const allResponses = persistence.responses
const runtime = inject<WorkpaperRuntimeContext | null>(WorkpaperRuntimeContextKey, null)

/**
 * 试算平衡表核对数 —— 口径由报表行 `BS-014` 映射解析得出（见 `tbSourceCodes`）。
 * 🔴 历史实现按硬编码前缀 `1231` 汇总，而 `1231` 是应收款项坏账准备，与本科目无关。
 */
const tbData = ref({ unadjusted: 0, audited: 0 })

/** K2-1 审定表明细子科目预填（来自后端 render adjudication_prefill） */
const adjudicationPrefill = computed(() =>
  Array.isArray(props.htmlData?.adjudication_prefill) ? props.htmlData.adjudication_prefill : []
)

/** 四表取数溯源（report_line_accounts 解析结果，供溯源面板 + 回写科目码） */
const tbSourceCodes = computed<TbSourceCodes | null>(() => {
  const src = props.htmlData?.tb_source_codes
  return src && typeof src === 'object' ? (src as TbSourceCodes) : null
})
provide('tbSourceCodes', tbSourceCodes)

/** 试算平衡表查询口径（标准码集）；溯源缺失时回退 `1901` */
const tbQueryStandardCodes = computed(() =>
  tbQueryCodes(tbSourceCodes.value?.gross_standard, K2_GROSS_FALLBACK_STANDARD),
)

// ─── 版本链 + 复核对话 provide（供子组件inject使用）────────────────────────
import { provide } from 'vue'
import GtEntrySyncCapabilityNotice from './sync/GtEntrySyncCapabilityNotice.vue'
import { fetchOnlyOfficeHealthy } from './sync/onlyOfficeHealth'
import {
  migrateWorkpaperSyncMode,
  workpaperSyncModeKey,
  type WorkpaperSyncStoredMode,
} from './sync/workpaperSyncModeStorage'
import { useHostApplicableStandards } from './composables/hostApplicableStandards'

const scheduleAutoSnapshot = () => runtime?.version?.scheduleAutoSnapshot?.()

// 复核对话：从runtime获取或创建no-op fallback
// 子 Tab 传的是 sectionId 字符串，须走 openReview（补齐 wpId / 当前用户）；
// 原先直调 openReviewDialog 会把字符串当成激活参数，对话框拿不到 wpId / sectionId。
const openReviewDialog = (sectionId: string) => {
  runtime?.review?.openReview?.(sectionId)
}
provide('openReviewDialog', openReviewDialog)
provide('scheduleAutoSnapshot', scheduleAutoSnapshot)

// 复核圆点
const { getThreadDot, getRowDot } = useWorkpaperReviewThreads(toRef(props, 'wpId'))
provide('getThreadDot', getThreadDot)
provide('getRowDot', getRowDot)

// ─── 双模式 (OO 健康检查 + el-segmented) ────────────────────────────────────
/** K2 的 entry_id（统一模式键的第一段）。 */
const K2_ENTRY_ID = 'xlsx/gt-k2-other-current-assets'

/** 本宿主模式 ↔ 统一真源值域（`'html' | 'oo'`）的双向映射。 */
function toStoredMode(mode: 'html' | 'onlyoffice'): WorkpaperSyncStoredMode {
  return mode === 'onlyoffice' ? 'oo' : 'html'
}

function fromStoredMode(stored: string | null): 'html' | 'onlyoffice' | null {
  if (stored === 'oo') return 'onlyoffice'
  if (stored === 'html') return 'html'
  return null
}

const dualMode = (() => {
  const currentMode = ref<'html' | 'onlyoffice'>('html')
  const isOoAvailable = ref(false)
  const checking = ref(true)
  const modeOptions = [
    { label: '结构化视图', value: 'html' },
    { label: '在线编辑', value: 'onlyoffice' },
  ]

  /** 统一模式键（三段全需；sheetKey 缺省 `default`）。 */
  function modeKey(): string {
    return workpaperSyncModeKey({
      entryId: K2_ENTRY_ID,
      wpId: props.wpId,
      sheetKey: currentSheet.value || undefined,
    })
  }

  /**
   * 迁移旧键 + 读回模式。
   *
   * 🔴 本宿主**原先没有持久化** —— 模式每次刷新都回落 'html'。本轮统一目标态为
   * 「都持久化」（与 K4/K5/K6 及 BP-6 组的 6 条一致）⇒ 这里是**新增**能力。
   * `migrateWorkpaperSyncMode` 对本 entry 无旧键可迁，调用是幂等空操作，
   * 留着是防御：用户浏览器里可能有更早版本遗留的键形态。
   */
  function loadPersistedMode(): void {
    try {
        // 🔴 capability 传 `'bidirectional'`：表达的是「本宿主的视图开关两侧都能开」
        //    （结构化视图 = 本地渲染 / OO = 在线编辑），与 entry 的写回 capability
        //    （`single_onlyoffice`）不是一回事。传后者会让 migrate 把存量 'html' 偏好
        //    回落成 'oo' 并落盘 ⇒ 老用户下次打开被强推进 OO。
        //    🔴 曾误传 `'dual'`（不在封闭域里）⇒ migrate 抛 mode_capability_unknown，
        //    被外层 catch 吞掉，连带下面读统一键那两行从未执行 ⇒ 偏好恢复整体失效。
      migrateWorkpaperSyncMode(
        { entryId: K2_ENTRY_ID, wpId: props.wpId, sheetKey: currentSheet.value || undefined },
        'bidirectional',
      )
      const stored = fromStoredMode(localStorage.getItem(modeKey()))
      if (stored) currentMode.value = stored
    } catch { /* ignore */ }
  }

  function persistMode(mode: 'html' | 'onlyoffice'): void {
    try {
      localStorage.setItem(modeKey(), toStoredMode(mode))
    } catch { /* ignore */ }
  }

  async function checkOoHealth(): Promise<void> {
    try {
      isOoAvailable.value = await fetchOnlyOfficeHealthy()
    } catch {
      isOoAvailable.value = false
    } finally {
      checking.value = false
    }
  }

  function onModeChange(val: string | number): void {
    currentMode.value = val as 'html' | 'onlyoffice'
    persistMode(currentMode.value)
  }

  // 启动时检查 OO 可用性
  loadPersistedMode()
  checkOoHealth()

  return { currentMode, isOoAvailable, checking, modeOptions, onModeChange }
})()

/** 当前 sheet 是否为 HTML 可渲染（有匹配子组件） */
const isHtmlSheet = computed(() => currentSheet.value !== '')

/**
 * 从 sheetName 提取编码 (K2/K2A/K2-1~K2-6/附注)
 * 支持格式：
 *  - "底稿目录" → K2
 *  - "实质性程序表 K2A" → K2A
 *  - "审定表K2-1" → K2-1
 *  - "附注披露信息（上市公司）" → 附注上市
 *  - "附注披露信息（国企）" → 附注国企
 *  - "明细表K2-2" → K2-2
 *  - "调整分录汇总K2-3" → K2-3
 *  - "合同取得成本明细表K2-4" → K2-4
 *  - "摊销测算表K2-5" → K2-5
 *  - "其他流动资产检查表表K2-6" → K2-6
 */
const currentSheet = computed(() => {
  const name = props.sheetName || props.wpCode || ''
  // 底稿目录
  if (/底稿目录/.test(name)) return 'K2'
  // 附注匹配
  if (/附注.*上市/.test(name)) return '附注上市'
  if (/附注.*国/.test(name)) return '附注国企'
  // 程序表 K2A
  if (/K2A/.test(name)) return 'K2A'
  // K2-N 编码（K2-1 到 K2-6）
  const m = name.match(/(K2-\d+)/)
  if (m) return m[1]
  // 底稿目录 K2（无后缀）
  if (/底稿目录/.test(name) || (/\bK2\b/.test(name) && !/K2-/.test(name) && !/K2A/.test(name))) return 'K2'
  return ''
})

// ─── 子组件 save 回调（统一 Persistence Adapter） ─────────────────────────────
async function handleChildSave(itemId: string, value: unknown): Promise<void> {
  if (!props.wpId) return
  try {
    await persistence.save(itemId, toChecklistPatch(value))
    runtime?.version.scheduleAutoSnapshot()
    emit('save')
  } catch (error) {
    ElMessage.error(persistence.stateOf(itemId).lastError || '保存失败，数据已保留在本地，请稍后重试')
    console.warn(`[GtK2OtherCurrentAssets] save failed: ${itemId}`, error)
  }
}

/**
 * 子组件删除动态行 → 清理该行全部字段键。
 *
 * `checklist_responses` 无删除端点（PUT 语义是 upsert）→ 置空串即视为无值
 * （`readNum` 归 0、`readRaw` 返空），与「行已删除」等价且不留脏数据。
 */
async function handleChildRemove(itemIds: string[]): Promise<void> {
  if (!props.wpId || !itemIds?.length) return
  for (const id of itemIds) {
    try {
      await persistence.save(id, toChecklistPatch(''))
    } catch (error) {
      console.warn(`[GtK2OtherCurrentAssets] remove failed: ${id}`, error)
    }
  }
  runtime?.version.scheduleAutoSnapshot()
  emit('save')
}

// ─── TB 自动取数（口径 = 报表行 BS-014 解析出的标准码，实证 1901） ─────────────
async function _loadTbData(): Promise<void> {
  // render 已按最长前缀归属算好 → 优先直读，避免重复请求与口径分叉
  const tv = props.htmlData?.tb_values
  if (tv && typeof tv === 'object') {
    tbData.value = {
      unadjusted: Number((tv as any).other_current_unadjusted ?? 0) || 0,
      audited: Number((tv as any).other_current_audited ?? 0) || 0,
    }
    return
  }
  if (!props.projectId) return
  // selfLoad 路径（htmlData 为 null）兜底请求：按解析出的标准码取，最长前缀求和防父子双计
  try {
    const codes = tbQueryStandardCodes.value
    const list: any[] = (await fetchTrialBalanceRows(props.projectId, { year: props.year, accountPrefix: codes })).rows
    const sum = sumLongestPrefixOnly(
      list.map((item) => ({
        code: String(item.standard_account_code ?? item.account_code ?? ''),
        unadjusted: Number(item.unadjusted_amount ?? 0) || 0,
        audited: Number(item.audited_amount ?? 0) || 0,
      })),
      codes,
    )
    tbData.value = { unadjusted: sum.unadjusted, audited: sum.audited }
  } catch {
    // TB取数失败静默处理（fail-open）
  }
}

// ─── selfLoad（统一 Persistence Adapter） ─────────────────────────────────────
async function selfLoad(): Promise<void> {
  try {
    const snapshot = props.htmlData
      ? collectChecklistResponses(
          props.htmlData.responses_snapshot,
          props.htmlData.allResponses,
          props.htmlData.checklist_responses,
        )
      : []
    if (snapshot.length > 0) persistence.hydrate(snapshot)
    else await persistence.load()
  } catch (err) {
    console.warn('[GtK2OtherCurrentAssets] selfLoad failed:', err)
  } finally {
    isLoading.value = false
  }
}

// ─── Lifecycle ───────────────────────────────────────────────────────────────
onBeforeUnmount(() => { void persistence.flush().catch(() => undefined) })

onMounted(() => {
  void selfLoad()
  void _loadTbData()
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
const k2OEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => 'xlsx/gt-k2-other-current-assets',
})

</script>

<style scoped>
.k2-other-current-assets {
  padding: 0;
  height: 100%;
}

.loading-container {
  padding: 24px;
}

.k2-header-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 16px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  background: var(--el-bg-color);
}
</style>
