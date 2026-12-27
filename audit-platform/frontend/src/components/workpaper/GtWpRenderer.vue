<!--
  GtWpRenderer.vue — 底稿 HTML 渲染器顶层路由组件

  按 componentType 分发到对应子组件（A/B/C/D/E/H/skip/univer）。
  遵循 overlay 模式：容器永远渲染，loading/error 用蒙层覆盖。
  不加顶层 v-if="loading" 守卫（避免 init 死锁）。

  锚定 spec workpaper-html-renderer Task 3.4
  Validates: Requirements 1.2（9 类路由分发）
-->
<template>
  <div class="gt-wp-renderer" :class="{ 'gt-wp-renderer--fullscreen': isWpFullscreen }" ref="containerRef">
    <!-- Loading overlay -->
    <GtLoadingOverlay
      :visible="loading"
      text="正在加载渲染配置..."
      :hint="loadingHint"
      :size="32"
    />

    <!-- Error overlay -->
    <div v-if="!loading && error" class="gt-wp-renderer__error">
      <el-result icon="error" :title="errorTitle" :sub-title="errorSubTitle">
        <template #extra>
          <el-button type="primary" @click="reload">重试</el-button>
        </template>
      </el-result>
    </div>

    <!-- Ready: dispatch by componentType -->
    <template v-if="!loading && !error && renderConfig">
      <!-- B15/合并类: 重定向到委托模块 -->
      <div v-if="renderConfig.redirect" class="gt-wp-renderer__redirect">
        <el-result icon="info" title="此底稿由独立模块承载">
          <template #sub-title>
            <span>{{ redirectHint }}</span>
          </template>
          <template #extra>
            <el-button type="primary" @click="handleRedirectNavigation">
              前往{{ redirectModuleLabel }}
            </el-button>
          </template>
        </el-result>
      </div>

      <!-- 后端适用性裁决：项目类型不匹配此底稿 -->
      <div v-else-if="isWpNotApplicable" class="gt-wp-renderer__not-applicable">
        <el-result icon="info" title="不适用">
          <template #sub-title>当前项目类型不适用此底稿</template>
        </el-result>
      </div>

      <template v-else>
      <WorkpaperBackgroundMergeBanner :wp-id="wpId" />
      <VoucherSurvivalBanner
        :project-id="runtimeProjectId" :workpaper-id="wpId" :year="preparationYear" :readonly="effectiveReadonly"
      />
      <VoucherAttachPendingBanner :project-id="runtimeProjectId" :workpaper-id="wpId" :year="preparationYear" />
      <el-alert
        v-if="schemaFallbackBanner"
        type="info"
        :closable="false"
        class="gt-wp-renderer__fallback-banner"
      >
        {{ schemaFallbackBanner }}
      </el-alert>

      <!-- 编制信息表头（workpaper 级，所有 sheet 共享）
           b-index sheet 自带等价编制信息块（GtBIndex 内置），此处跳过避免重复；
           G12/G13/G14 底稿目录 Tab 委托到循环 HTML 目录组件，需显示统一表头
           index-no-override：传当前 sheet 级索引号（如 D1A），表头右上角随 sheet 切换更新 -->
      <GtWpPreparationHeader
        v-if="showWorkpaperPreparationHeader"
        :wp-id="wpId"
        :readonly="effectiveReadonly"
        :index-no-override="activeSheetIndexNo"
      />

      <!-- Sheet 选择器（多 sheet 时显示） -->
      <div v-if="visibleSheets.length > 1 || trimmedCount > 0" class="gt-wp-renderer__sheet-tabs">
        <!-- 切换底稿：弹出本科目底稿树形结构（4 阶段），点节点跳转对应 sheet -->
        <el-popover
          v-model:visible="switchPopoverVisible"
          placement="bottom-start"
          :width="520"
          trigger="click"
          popper-class="gt-wp-renderer__switch-popover"
        >
          <template #reference>
            <el-button size="small" class="gt-wp-renderer__switch-btn">
              <el-icon class="gt-wp-renderer__switch-icon"><Switch /></el-icon>
              切换
            </el-button>
          </template>
          <div class="gt-wp-renderer__switch-tree">
            <GtBArchitectureTree
              :active-sheet="activeSheetName"
              :html-data="switchTreeHtmlData"
              @navigate="onSwitchNavigate"
            />
          </div>
        </el-popover>
        <el-tabs
          v-model="activeSheetName"
          v-tab-wheel
          type="card"
          class="gt-wp-renderer__sheet-tabs-inner"
        >
          <el-tab-pane
            v-for="sheet in tabSheets"
            :key="sheet.sheet_name"
            :name="sheet.sheet_name"
          >
            <template #label>
              <span
                v-if="sheet.sheet_name === WHOLE_EXCEL_TAB"
                class="gt-wp-renderer__tab-label gt-wp-renderer__tab-label--excel"
                title="完整 Excel（OnlyOffice 编辑整本底稿）"
              >
                <span class="gt-wp-renderer__tab-icon">📊</span>
                <span class="gt-wp-renderer__tab-name">完整Excel</span>
              </span>
              <span v-else class="gt-wp-renderer__tab-label" :class="{ 'is-trimmed': isTrimmedTab(sheet) }"
                    :title="trimmedTabTitle(sheet)">
                <span class="gt-wp-renderer__tab-icon">{{ getSheetIcon(sheet.componentType) }}</span>
                <span class="gt-wp-renderer__tab-name">{{ sheet.sheet_name }}</span>
              </span>
            </template>
          </el-tab-pane>
        </el-tabs>
        <GtWpTrimmedToggle v-if="trimmedCount > 0" v-model="showTrimmed" :count="trimmedCount" />
      </div>

      <!-- 统一功能工具栏（所有底稿类型共享，a1-dashboard 自管工具栏跳过）。
           AI 底稿复核（本页/批量）放入工具栏中间插槽，占用左右按钮之间的空档，
           全底稿统一入口覆盖 A~S 全部循环；权限门控 manager/partner/qc/admin。 -->
      <GtWpToolbar
        v-if="componentType !== 'a1-dashboard'"
        :fullscreen="isWpFullscreen"
        :wp-id="wpId"
        :readonly="effectiveReadonly"
        @export-template="onExportTemplate"
        @export-data="onExportData"
        @import-data="onImportData"
        @add-row="onAddRow"
        @toggle-fullscreen="isWpFullscreen = !isWpFullscreen"
        @open-attachments="attachmentsDrawerVisible = true"
      >
        <template #page-capabilities-compatibility>
          <el-button
            size="small"
            data-testid="formula-manager-open"
            :disabled="!runtimeProjectId || !runtimeWpCode || loading || !formulaViewAllowed"
            @click="openPageFormulaManager"
          >
            <el-icon><Setting /></el-icon> 公式管理
          </el-button>
          <!-- 行名对齐刷新（formula-row-name-alignment-confirmation Task 11）：
               走 F-SHELL compatibility outlet slot，位于「导入」右侧；只读态禁用。 -->
          <el-button
            size="small"
            :disabled="!runtimeProjectId || !runtimeWpCode || loading || effectiveReadonly"
            :loading="alignmentRefreshing"
            @click="onOpenRefreshSourceDialog"
          >
            <el-icon><Refresh /></el-icon> 刷新取数
          </el-button>
          <!-- 批量刷新（batch-refresh-workpaper-data spec Task 4） -->
          <el-button
            size="small"
            :disabled="!runtimeProjectId || loading || effectiveReadonly"
            @click="batchRefreshVisible = true"
          >
            📋 批量刷新
          </el-button>
        </template>
        <template v-if="activeSheetName && preparationYear != null" #center>
          <GtWpAiReviewToolbar
            :wp-id="wpId"
            :project-id="renderConfig?.project_id ?? ''"
            :wp-code-prefix="renderConfig?.wp_code ?? ''"
            :sheet-name="activeSheetName"
            :year="preparationYear"
            @navigate-sheet="onChildNavigateSheet"
          />
        </template>
      </GtWpToolbar>

      <!-- 内容区域 -->
      <div class="gt-wp-renderer__content">
      <!--
        附注联动复盘 P0-2：披露 sheet 顶部统一「附注同步状态条」。
        一处接入覆盖全部循环的披露表（判据=sheet 名含附注披露/上市/国企 或 X-note-listed/soe），
        解决"46 个 sync builder 就绪但生产零同步记录"的可见性缺口。只读，不代替页内同步按钮。
      -->
      <GtWpDisclosureSyncBar
        v-if="isDisclosureSheet && preparationYear != null"
        :project-id="renderConfig?.project_id ?? ''"
        :year="preparationYear"
        :wp-code="renderConfig?.wp_code ?? ''"
        :sheet-name="activeSheetName"
      />
      <!-- 注册表分发：HTML 类组件（A/B/C/D 5 种/E/H 共 10 种 componentType） -->
      <component
        v-if="preparationYear != null && rendererEntry"
        ref="activeComponentRef"
        :is="rendererEntry.component"
        :key="htmlRendererKey"
        :wp-id="wpId"
        :sheet-name="activeSheetName"
        :schema="activeSheetSchema"
        :html-data="activeSheetHtmlData"
        :readonly="effectiveReadonly"
        :component-type="effectiveRendererComponentType"
        :wp-code="renderConfig?.wp_code ?? ''"
        v-bind="extraComponentProps"
        @save="onSave"
        @subtable-toggle="onSubtableToggle"
        @standard-switch="onStandardSwitch"
        @sync-to-disclosure-notes="onSyncToDisclosureNotes"
        @jump-to-reference="onJumpToReference"
        @jump-to-section="onJumpToSection"
        @trigger-procedure-trimming-suggestion="onTrimmingSuggestion"
        @conclusion-change="onConclusionChange"
        @step-advance="onStepAdvance"
        @open-attachment="onOpenAttachment"
        @formula-saved="reload"
        @open-formula="openPageFormulaManager"
        @restore="reload"
        @navigate-sheet="onChildNavigateSheet"
      />

      <!-- 缺少项目审计年度时不挂载任何会读取年度数据的底稿组件。 -->
      <el-result v-else-if="preparationYear == null" icon="info" title="未设置审计年度">
        <template #sub-title>
          <span>请先在项目基本信息中填写审计年度，再打开底稿读取数据。</span>
        </template>
      </el-result>

      <!-- Univer 类（F/G）有模板网格数据时只读展示；C-附注披露无 schema 时也走只读网格兜底；无注册表 renderer 但有 grid cells 时兜底 -->
      <!-- OnlyOffice 渲染（非 HTML 白名单 sheet，后端标记 onlyoffice:true） -->
      <GtOnlyOfficeSheet
        v-else-if="isOnlyOfficeSheet && !onlyOfficeFallback"
        :key="activeSheetName"
        :wp-id="wpId"
        :sheet-name="isWholeExcelTab ? wholeWorkbookSheetName : activeSheetName"
        :project-id="renderConfig?.project_id ?? ''"
        :whole-workbook="isWholeExcelTab"
        :readonly="effectiveReadonly"
        @fallback="onOnlyOfficeFallback"
      />

      <!-- Grid 兜底（Univer 有网格 / C-附注无 schema / OnlyOffice 降级 / 无注册表 renderer 但有 grid cells） -->
      <template v-else-if="(componentType === 'univer' && hasGridCells) || cNoteGridFallback || noRendererGridFallback || onlyOfficeFallback">
        <div v-if="isWholeExcelTab && onlyOfficeFallback" class="gt-wp-renderer__whole-excel-fallback">
          <el-alert
            type="warning"
            :closable="false"
            show-icon
            title="OnlyOffice 暂不可用，已从整册 Excel 模板拉取只读网格展示"
            class="gt-wp-renderer__whole-excel-alert"
          />
          <div v-if="wholeExcelSheets.length" class="gt-wp-renderer__whole-excel-sheets">
            <el-select
              v-model="wholeExcelActiveSheet"
              size="small"
              filterable
              placeholder="选择 sheet"
              style="min-width: 240px"
              @change="(v: string) => loadWholeExcelGrid(v)"
            >
              <el-option v-for="s in wholeExcelSheets" :key="s" :label="s" :value="s" />
            </el-select>
            <el-tag v-if="wholeExcelTemplateName" size="small" type="info">{{ wholeExcelTemplateName }}</el-tag>
          </div>
          <div v-if="wholeExcelGridLoading" class="gt-wp-renderer__whole-excel-loading">
            <el-skeleton :rows="6" animated />
          </div>
          <GtGridSheet
            v-else
            :wp-id="wpId"
            :sheet-name="wholeExcelActiveSheet || activeSheetName"
            :schema="activeSheetSchema"
            :html-data="wholeExcelGridData"
            :readonly="true"
          />
        </div>
        <GtGridSheet
          v-else
          :wp-id="wpId"
          :sheet-name="activeSheetName"
          :schema="activeSheetSchema"
          :html-data="activeSheetHtmlData"
          :readonly="true"
        />
      </template>

      <!-- Univer 占位（无模板网格数据时） -->
      <div v-else-if="componentType === 'univer'" class="gt-wp-renderer__univer-placeholder">
        <el-result icon="info" title="表格底稿">
          <template #sub-title>
            <span>此底稿为表格类型，数据尚未导入。请先在项目中导入账套数据，系统将自动填充。</span>
          </template>
        </el-result>
      </div>

      <!-- Skip 占位 -->
      <SkippedSheetPlaceholder
        v-else-if="componentType === 'skip'"
        :sheet-name="activeSheetName"
      />

      <!-- 未知 componentType fallback（不应出现） -->
      <div v-else class="gt-wp-renderer__unknown-placeholder">
        <el-result icon="info" :title="`组件类型: ${componentType}`">
          <template #sub-title>
            <span>该底稿类型尚未支持渲染，将在后续版本中实现。</span>
          </template>
        </el-result>
      </div>
      </div><!-- /.gt-wp-renderer__content -->
      </template><!-- v-else (non-redirect) -->
    </template>

    <!-- 无布局 Runtime Hosts：统一承载当前底稿的真实复核对话与版本历史。 -->
    <GtWorkpaperRuntimeHosts
      :wp-id="wpId"
      :project-id="runtimeProjectId"
      @rollback-completed="reload"
    />

    <!-- 行名对齐确认弹窗（formula-row-name-alignment-confirmation Task 9）：
         由「刷新取数」检测到 unmatched/ambiguous 行时经 eventBus 打开。 -->
    <GtRowNameAlignmentDialog />

    <!-- 刷新取数来源选择弹窗（adopt-overwrite-and-refresh-source Task 10/11 方案 D）-->
    <RefreshSourceDialog
      v-model="refreshSourceDialogVisible"
      :wp-id="wpId"
      :project-id="runtimeProjectId ?? ''"
      :entry-id="(activeComponentRef as any)?.syncEntryId ?? null"
      :upstream-refresh="onRowNameAlignmentRefresh"
      :reload="reload"
    />

    <!-- 批量刷新弹窗（batch-refresh-workpaper-data spec Task 4） -->
    <BatchRefreshDialog
      v-model:visible="batchRefreshVisible"
      :project-id="runtimeProjectId ?? ''"
      :current-wp-code="runtimeWpCode ?? ''"
      :current-sheets="batchRefreshSheets"
      :readonly="effectiveReadonly"
      @done="reload"
    />

    <!-- 本底稿关联附件抽屉（工具栏「关联附件」打开；可编辑时支持解除关联）。 -->
    <WorkpaperAttachmentsDrawer
      v-model="attachmentsDrawerVisible"
      :wp-id="wpId"
      :project-id="renderConfig?.project_id ?? runtimeProjectId ?? ''"
      :wp-code="renderConfig?.wp_code ?? ''"
      :can-edit="!effectiveReadonly"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, toRef, onMounted, onUnmounted, watch, inject } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Switch, Setting, Refresh } from '@element-plus/icons-vue'
import http from '@/utils/http'
import {
  resolveRenderSheet,
  resolveWorkpaperSheetContext,
  useWpRenderer,
  type WorkpaperSheetContext,
  type WpComponentType,
} from '@/composables/useWpRenderer'
import { createHtmlStableContextEmitter } from '@/composables/htmlStableContextEmitter'
import { useRendererCellLocate } from '@/composables/useRendererCellLocate'
import { catalogTextAnchor } from '@/generated/catalogTextAnchors'
import { entryGroupOfHighlight, locateAdjustmentEntryGroup } from '@/composables/adjustmentEntryGroupLocate'
import { eventBus, type WorkpaperLocateCellPayload } from '@/utils/eventBus'
import { openFormulaManagerFromLocation } from '@/shell/formula/openFormulaManagerFromLocation'
import { FORMULA_MANAGER_CAPABILITY_CONTEXT } from '@/shell/formula/formulaManagerCapabilityContext'
import GtLoadingOverlay from '@/components/common/GtLoadingOverlay.vue'
import {
  getRendererEntry,
  getSheetIcon as registryGetSheetIcon,
  getContextPropsStrategy,
} from '@/components/workpaper/htmlRendererRegistry'
import {
  isCycleDelegatedIndexSheet,
  resolveCycleIndexComponentType,
} from '@/components/workpaper/composables/gCycleIndexRouting'

// ─── Sub-components (placeholder fallback) ───
// HTML 类型路由由 htmlRendererRegistry 管理（lazy load 自动）
// 仅 SkippedSheetPlaceholder 不在 registry 内（特殊占位）
import SkippedSheetPlaceholder from '@/components/workpaper/SkippedSheetPlaceholder.vue'
import GtGridSheet from '@/components/workpaper/GtGridSheet.vue'
import GtOnlyOfficeSheet from './GtOnlyOfficeSheet.vue'
import GtWpToolbar from '@/components/workpaper/GtWpToolbar.vue'
import WorkpaperAttachmentsDrawer from '@/components/workpaper/WorkpaperAttachmentsDrawer.vue'
import GtWpAiReviewToolbar from './review/GtWpAiReviewToolbar.vue'
import GtWpDisclosureSyncBar from './GtWpDisclosureSyncBar.vue'
import { isDisclosureSheetName } from './composables/disclosureSyncBar'
import GtWpPreparationHeader from '@/components/workpaper/GtWpPreparationHeader.vue'
import GtWorkpaperRuntimeHosts from '@/components/workpaper/GtWorkpaperRuntimeHosts.vue'
import GtRowNameAlignmentDialog from '@/components/formula/GtRowNameAlignmentDialog.vue'
import BatchRefreshDialog from '@/components/workpaper/shared/BatchRefreshDialog.vue'
import RefreshSourceDialog from '@/components/workpaper/shared/RefreshSourceDialog.vue'
import GtBArchitectureTree from '@/components/workpaper/GtBArchitectureTree.vue'
import GtWpTrimmedToggle from './GtWpTrimmedToggle.vue'
import { isTrimmedTab, trimmedTabTitle, useTrimmedSheetFilter } from '@/composables/trimmedSheets'
import { useProjectStore } from '@/stores/project'
import { subscribeInvalidation } from '@/services/acnr'
import { resolveEffectiveAuditYear } from '@/utils/resolveAuditYear'
import { useWorkpaperScaffold } from '@/components/workpaper/composables/useWorkpaperScaffold'
import WorkpaperBackgroundMergeBanner from '@/components/workpaper/sync/WorkpaperBackgroundMergeBanner.vue'
import VoucherSurvivalBanner from '@/components/workpaper/voucher-sampling/VoucherSurvivalBanner.vue'
import VoucherAttachPendingBanner from '@/components/workpaper/voucher-sampling/VoucherAttachPendingBanner.vue'
import { isBackgroundMerging } from '@/components/workpaper/sync/backgroundMergeRegistry'

// ─── Types ───
export interface SavePayload {
  sheet_name: string
  html_data: Record<string, any>
  schema_version?: string
}

export interface CrossRefPayload {
  source_wp_code: string
  target_wp_code: string
  cell: string
  old_value?: any
  new_value?: any
}

// ─── Props / Emits ───
const props = defineProps<{
  wpId: string
  initialSheet?: string
  initialCell?: string
  readonly?: boolean
  /** 项目 API 返回的审计年度；仅作为 render-config 缺省时的同项目回退。 */
  auditYear?: number | null
}>()
// 在线编辑的改动在后台合并期间整张底稿只读（spec oo-return-to-form-dead-end-and-save-speed R4.4）
const effectiveReadonly = computed(() => !!props.readonly || isBackgroundMerging(props.wpId))

const formulaCapabilityContext = inject(FORMULA_MANAGER_CAPABILITY_CONTEXT, null)
const formulaViewAllowed = computed(
  () => formulaCapabilityContext?.capability.value.formulaView.allowed === true,
)

const emit = defineEmits<{
  'sheet-change': [context: WorkpaperSheetContext]
  'cell-focus': [payload: { sheet: string; cell: string }]
  'save-success': [payload: SavePayload]
  /** 子组件自行持久化后的纯通知（无 html_data），外层仅刷新不再 POST /save */
  'saved-notify': []
  'cross-ref-update': [payload: CrossRefPayload]
  'trigger-procedure-trimming-suggestion': [payload: Record<string, any>]
  'conclusion-change': [conclusion: string]
  'step-advance': [step: number]
  'subtable-toggle': [subTableId: string]
  'standard-switch': [standard: string]
  'sync-to-disclosure-notes': [payload: Record<string, any>]
  'jump-to-reference': [refCode: string]
  'open-attachment': [payload: { wpId: string; sheetName: string; rowRef: string }]
}>()

// ─── Refs ───
const route = useRoute()
const router = useRouter()
const containerRef = ref<HTMLElement | null>(null)
const loadingHint = ref('')
// 内部维护 activeSheetName（支持 sheet 切换）
const internalActiveSheetName = ref<string>('')
// 「切换底稿」弹出树的可见状态
const switchPopoverVisible = ref(false)
// 完整 Excel 合成页签标识（OnlyOffice 整本编辑，放在底稿目录右侧）
const WHOLE_EXCEL_TAB = '__whole_excel__'
/** F1 函证程序：HTML 虚拟 sheet（无 xlsx 页，由 GtF1Prepayment 渲染） */
const F1_CONFIRM_SHEET = '函证程序F1-CONF'
// 统一工具栏状态
const isWpFullscreen = ref(false)
// 「本底稿关联附件」抽屉
const attachmentsDrawerVisible = ref(false)
// 子组件引用（用于转发工具栏操作）
const activeComponentRef = ref<any>(null)
// OnlyOffice 降级状态（当 GtOnlyOfficeSheet emit fallback 时切换到 GtGridSheet）
const onlyOfficeFallback = ref(false)
/** 完整Excel 降级：从整册模板抽取的网格 */
const wholeExcelGridLoading = ref(false)
const wholeExcelGridData = ref<Record<string, any>>({})
const wholeExcelSheets = ref<string[]>([])
const wholeExcelActiveSheet = ref('')
const wholeExcelTemplateName = ref('')

// ─── Composables ───
const wpIdRef = toRef(props, 'wpId')
const { renderConfig, loading, error, reload } = useWpRenderer(wpIdRef)

// Sprint 4 Task 10.1: schema 缺失智能提示
const schemaFallbackBanner = computed(() => {
  if (!renderConfig.value) return null
  const cls = renderConfig.value.wp_code
  if (cls && /^[A-E]/i.test(cls) && componentType.value === 'univer') {
    return '此底稿推荐使用 HTML 渲染器，当前因配置未就绪暂用表格模式'
  }
  return null
})

// ─── B15/合并类重定向 ─────────────────────────────────────────────────────
const MODULE_LABELS: Record<string, string> = {
  materiality: '重要性水平',
  consolidation_hub: '合并模块',
}
const redirectModuleLabel = computed(() => {
  const mod = renderConfig.value?.delegated_module || ''
  return MODULE_LABELS[mod] || mod || '目标模块'
})
const redirectHint = computed(() => {
  const mod = renderConfig.value?.delegated_module
  if (mod === 'materiality') return '重要性水平（B15）由独立的 Materiality 模块管理，点击下方按钮前往。'
  if (mod === 'consolidation_hub') return '此底稿由合并模块承载，请前往合并模块查看。'
  return '此底稿由其他模块承载。'
})
// ─── applicability overlay ───
const isWpNotApplicable = computed<boolean>(() =>
  renderConfig.value?.not_applicable === true,
)

function handleRedirectNavigation() {
  const targetPath = renderConfig.value?.target_path
  const projectId = renderConfig.value?.project_id
  if (targetPath) {
    // target_path may already contain full route (e.g. /projects/{id}/confirmation)
    // or relative path (e.g. /materiality) needing project prefix
    if (targetPath.startsWith('/projects/')) {
      router.push(targetPath)
    } else if (projectId) {
      router.push(`/projects/${projectId}${targetPath}`)
    } else {
      router.push(targetPath)
    }
  } else {
    router.back()
  }
}

// ─── Computed ───
/** render-config sheets + 科目级 HTML 虚拟页（如 F1-CONF） */
const augmentedSheets = computed(() => {
  const sheets = [...(renderConfig.value?.sheets ?? [])]
  // 根级组件类型不在 render-config 契约里（RenderConfigResponse extra=forbid）；沿用旧读取，取不到即为空
  const cfg = renderConfig.value
  const rootCt = String(
    (cfg && 'component_type' in cfg ? cfg.component_type : undefined)
      ?? (cfg && 'componentType' in cfg ? cfg.componentType : undefined)
      ?? '',
  )
  const wpCode = String(renderConfig.value?.wp_code ?? '')
  const isF1Prepayment =
    rootCt === 'f1-prepayment'
    || sheets.some((s) => String(s.componentType ?? (s as any).component_type) === 'f1-prepayment')
    || wpCode === 'F1'
    || wpCode.startsWith('F1-')
  if (
    isF1Prepayment
    && !sheets.some((s) => /F1-CONF|函证程序/i.test(String(s.sheet_name || '')))
  ) {
    sheets.push({
      sheet_name: F1_CONFIRM_SHEET,
      sheet_code: null,
      sheet_code_reason: 'frontend_virtual_without_canonical_code',
      whole_workbook: false,
      componentType: 'f1-prepayment',
      schema: null,
      html_data: { virtual: true, confirmation_procedure: true },
      cross_refs: [],
    } as (typeof sheets)[number])
  }
  return sheets
})

/** 可见 sheet：过滤 skip 类；有生效的 C 类裁剪时默认隐藏已裁页签（开关可显示，跳到已裁页签自动显示；spec c-class-one-click-trim） */
const { visibleSheets, trimmedCount, showTrimmed, sheetsFor } = useTrimmedSheetFilter(augmentedSheets,
  () => props.initialSheet, () => renderConfig.value?.c_class_trim_active === true)

function resetSheetTransientState(): void {
  onlyOfficeFallback.value = false
  wholeExcelGridData.value = {}
  wholeExcelSheets.value = []
  wholeExcelActiveSheet.value = ''
  wholeExcelTemplateName.value = ''
}

/** 所有页签激活入口的唯一选择器：先归一定位器，再只保存 canonical sheet_name。 */
function selectSheet(locator: string | null | undefined): string | null {
  if (locator === WHOLE_EXCEL_TAB && visibleSheets.value.length > 1) {
    internalActiveSheetName.value = WHOLE_EXCEL_TAB
    resetSheetTransientState()
    return WHOLE_EXCEL_TAB
  }
  const resolved = resolveRenderSheet(sheetsFor(locator), locator)
  if (!resolved) return null
  internalActiveSheetName.value = resolved.sheet_name
  resetSheetTransientState()
  return resolved.sheet_name
}

const activeSheetName = computed<string>({
  get() {
    const sheets = visibleSheets.value
    if (!sheets.length) return ''
    if (internalActiveSheetName.value === WHOLE_EXCEL_TAB && visibleSheets.value.length > 1) {
      return WHOLE_EXCEL_TAB
    }
    const selected = resolveRenderSheet(sheets, internalActiveSheetName.value)
    if (selected) return selected.sheet_name
    const initial = resolveRenderSheet(sheets, props.initialSheet)
    if (initial) return initial.sheet_name
    return visibleSheets.value[0]?.sheet_name ?? sheets[0].sheet_name
  },
  set(name: string) {
    selectSheet(name)
  },
})

const activeSheet = computed(() =>
  resolveRenderSheet(visibleSheets.value, activeSheetName.value),
)

// ─── 完整 Excel 页签（OnlyOffice 整本编辑，放在底稿目录右侧）───
// 合成页签：所有多 sheet 底稿在「底稿目录」右侧注入一个「完整Excel」页签，
// 用 OnlyOffice 打开整本 xlsx 供组员直接编辑（原生显示全部 sheet tab）。
// 其余 HTML 页签保持现状，后续精细打磨。

/** 页签列表：在第一个页签（通常是底稿目录）右侧插入「完整Excel」合成页签 */
const tabSheets = computed(() => {
  const sheets = visibleSheets.value
  if (sheets.length <= 1) return sheets
  const wholeExcelTab = {
    sheet_name: WHOLE_EXCEL_TAB,
    sheet_code: null,
    sheet_code_reason: 'whole_workbook_native_tab_unobservable',
    sheet_uid: null,
    sheet_uid_null_reason: 'whole_workbook',
    whole_workbook: true,
    componentType: 'onlyoffice-sheet' as WpComponentType,
    schema: null,
    html_data: { onlyoffice: true, whole_workbook: true, sheet_name: WHOLE_EXCEL_TAB },
    cross_refs: [],
  }
  // 底稿目录通常是第一个 → 插在其右侧；否则插在最前。
  // 除 b-index 外，也认 sheet 名含「底稿目录」（G 循环偶发被专属组件 override 时仍保持页签顺序）
  const first = sheets[0]
  const firstIsIndex =
    first?.componentType === 'b-index'
    || (!!first?.sheet_name && first.sheet_name.includes('底稿目录'))
  if (firstIsIndex) {
    return [sheets[0], wholeExcelTab, ...sheets.slice(1)]
  }
  return [wholeExcelTab, ...sheets]
})

/** 当前是否为「完整Excel」合成页签 */
const isWholeExcelTab = computed<boolean>(() => activeSheetName.value === WHOLE_EXCEL_TAB)

/** 当前宿主 context 只由 render-config identity 与 canonical 选中项投影。 */
const currentSheetContext = computed<WorkpaperSheetContext | null>(() =>
  resolveWorkpaperSheetContext(
    renderConfig.value?.wp_id,
    props.wpId,
    activeSheetName.value,
    activeSheet.value,
    isWholeExcelTab.value,
    renderConfig.value?.wp_code,
  ),
)

/** Task 11: initial/deep-link/tab/navigate/locate/section/wp reset → 同一 emitter。 */
const htmlContextEmitter = createHtmlStableContextEmitter()

function emitSheetContext(): void {
  const publication = htmlContextEmitter.publish(currentSheetContext.value)
  if (publication) emit('sheet-change', publication.context)
}

// wp 切换先清空内部选择，并 bump ownerEpoch，避免跨底稿同名 sheet 残留。
watch(() => props.wpId, (nextId) => {
  internalActiveSheetName.value = ''
  if (nextId) htmlContextEmitter.resetOwner(`wp:${nextId}`)
}, { immediate: true })

// 同一组件实例上的 deep-link 变化也必须覆盖旧的手工选择。
watch(() => props.initialSheet, (locator) => {
  if (locator) selectSheet(locator)
}, { flush: 'sync' })

// config load/reload、deep-link、手工 tab、navigate 与 locate 均只改变上述纯投影依赖，
// 最终在此进入唯一 emitter；sheet_uid/sheet_code/componentType 变化也会重新发 context。
watch(currentSheetContext, emitSheetContext, { immediate: true, flush: 'sync' })

/**
 * 当前 sheet 是否为「附注披露表」（P0-2 同步状态条判据）。
 * 各循环 sheet 命名不统一：附注披露信息（上市公司）/ 附注上市 / 附注国企 /
 * F1-note-listed / G2-note-soe 等，故用宽正则；命中后由后端 registry 决定是否有映射。
 */
const isDisclosureSheet = computed<boolean>(() =>
  isDisclosureSheetName(activeSheetName.value),
)

/** 是否为底稿目录页签（b-index 或 sheet 名含「底稿目录」；对齐后端 whole-excel 优先跳过目录） */
function isIndexSheetTab(s: { sheet_name?: string; componentType?: string } | null | undefined): boolean {
  if (!s) return false
  if (s.componentType === 'b-index') return true
  return !!(s.sheet_name && s.sheet_name.includes('底稿目录'))
}

/** 完整Excel 模式下传给 config 端点的 sheet_name（用首个真实业务 sheet，仅用于满足 URL 路径，
 *  实际 OnlyOffice 打开整本 xlsx 显示全部 tab；whole_workbook=true 时后端不加 actionLink）。
 *  必须跳过「底稿目录」：G 循环目录偶发仍挂在专属 Host 上，误传会导致 OO config/WOPI 失败并降级。 */
const wholeWorkbookSheetName = computed<string>(() => {
  const real = visibleSheets.value.find(
    (s) => s.sheet_name !== WHOLE_EXCEL_TAB && !isIndexSheetTab(s),
  )
  return real?.sheet_name
    ?? visibleSheets.value.find((s) => s.sheet_name !== WHOLE_EXCEL_TAB)?.sheet_name
    ?? ''
})

const activeSheetSchema = computed(() => activeSheet.value?.schema ?? {})
const activeSheetHtmlData = computed<any>(() => activeSheet.value?.html_data ?? {})

/**
 * 当前 sheet 的索引号（sheet 级，传给编制信息表头右上角）。
 * 从 sheet_name 末尾正则提取真实索引（如「应收票据审计程序表D1A」→ D1A、
 * 「审定表D1-1」→ D1-1），与后端 _generate_b_index_data 的 sheet 级提取口径一致；
 * 提取不到时回退 workpaper 级 wp_code（renderConfig.wp_code）。
 */
/** 从 sheet 名尾部抽索引号（如「核实被函证单位信息D0-2」→ D0-2）；本文件唯一实现。 */
function extractSheetIndexNo(sheetName: string): string {
  const m = String(sheetName || '').match(/([A-Z]\d+[A-Z]?(?:-\d+)*)\s*$/)
  return m ? m[1] : ''
}
const activeSheetIndexNo = computed<string>(() => {
  return extractSheetIndexNo(activeSheetName.value) || (renderConfig.value?.wp_code ?? '')
})
/** univer 类底稿：html_data 是否含可渲染网格 cells（决定走只读网格还是占位） */
const hasGridCells = computed<boolean>(() => {
  const hd = activeSheetHtmlData.value
  return !!hd && typeof hd === 'object' && hd.cells && Object.keys(hd.cells).length > 0
})
/**
 * 本工作簿拥有的全部 sheet 索引号（含跨循环共享页，如 D2 册内的 D0-1~D0-8）。
 * 供公式管理中心判定「某页是否属于当前实例」——该判据的真源是 render-config，
 * 不是 ACNR 的 parent_wp_code（后者指向 sheet 的原生工作簿）。
 */
const hostSheetCodes = computed<string[]>(() => {
  const codes = (renderConfig.value?.sheets ?? [])
    .map((s: any) => extractSheetIndexNo(s?.sheet_name || ''))
    .filter(Boolean)
  return [...new Set(codes)]
})

/** 当前 sheet 的 componentType（每个 sheet 独立路由） */
const componentType = computed<WpComponentType>(() => {
  if (isWholeExcelTab.value) return 'onlyoffice-sheet' as WpComponentType
  return (activeSheet.value?.componentType as WpComponentType) ?? 'skip'
})

/** G12/G13/G14 底稿目录 Tab：b-index → 循环 HTML 目录（D4TabIndex 同级） */
const isCycleDelegatedIndex = computed(() =>
  isCycleDelegatedIndexSheet(componentType.value, renderConfig.value?.wp_code ?? ''),
)

const effectiveRendererComponentType = computed<WpComponentType>(() =>
  resolveCycleIndexComponentType(componentType.value, renderConfig.value?.wp_code ?? '') as WpComponentType,
)

const showWorkpaperPreparationHeader = computed(
  () =>
    (componentType.value !== 'b-index' && componentType.value !== 'a1-dashboard')
    || isCycleDelegatedIndex.value,
)

/**
 * C-附注披露无 schema 的只读网格兜底判定。
 * GtCNoteTable 是 schema 驱动；当某附注披露 sheet 无配套 schema.sub_tables 时，
 * 后端会回退提取模板网格（html_data.cells），此时改用 GtGridSheet 只读还原模板外观，
 * 避免 GtCNoteTable 永远显示「附注披露表尚未配置」空态。
 */
const cNoteGridFallback = computed<boolean>(() => {
  if (componentType.value !== 'c-note-table') return false
  const schema = activeSheetSchema.value as any
  const hasSubTables = !!schema && Array.isArray(schema.sub_tables) && schema.sub_tables.length > 0
  return !hasSubTables && hasGridCells.value
})

/**
 * OnlyOffice sheet 判定：html_data.onlyoffice === true 时路由到 GtOnlyOfficeSheet。
 * 若 componentType 已注册 HTML 专属组件（如 d1-notes-receivable），优先结构化视图，
 * 避免历史 onlyoffice 标记或后端误判导致跳过双模式入口。
 */
const isOnlyOfficeSheet = computed<boolean>(() => {
  if (isWholeExcelTab.value) return true
  if (getRendererEntry(effectiveRendererComponentType.value)) return false
  const hd = activeSheetHtmlData.value as any
  return hd?.onlyoffice === true
})

/**
 * 有注册表组件但 html_data 是 grid 格式（非组件期望结构）时的兜底判定。
 * 后端 grid 兜底路径（多 sheet 底稿无 renderer 时从模板提取 cells）产出 grid 数据，
 * 但前端组件（如 GtDForm）期望结构化数据（rows/context 等）。
 * 当 html_data 含 cells 字段 → 直接用 GtGridSheet 渲染，跳过注册表组件。
 */
const noRendererGridFallback = computed<boolean>(() => {
  if (componentType.value === 'univer' || componentType.value === 'c-note-table') return false
  if (componentType.value === 'skip') return false
  // confirmation-* 精细组件（协作者 D0 函证模块）接收 grid cells 作为数据源，不走 grid 兜底
  if (componentType.value.startsWith('confirmation-')) return false
  // 🔴 custom（自定义底稿）同理，且更隐蔽：它的 html_data 就是 xlsx 的**恒等坐标投影**
  //    （`{cells, max_row, max_col, col_widths, merged_cells, header_rows}`，无 rows/
  //    programs/audit_rows）⇒ 恰好命中下面的 isGridOnly 判据 ⇒ rendererEntry 被强制
  //    undefined ⇒ 专属编辑器 `GtCustomWpEditor`（双模式 + 可编辑网格 + 自定义公式）
  //    **永不渲染**，用户只看到只读 GtGridSheet。
  //    「投影做对了反而把专属编辑器挤掉」—— 浏览器实测才暴露（registry 映射、
  //    render-config、componentType 全部正确，四层验证零诊断）。
  //    spec: custom-workpaper-dual-mode-formula-and-batch R2/R3（Task 26 实测发现）
  if (componentType.value === 'custom') return false
  // html_data 含 cells（grid 格式）→ 优先走 GtGridSheet，无论注册表有无组件
  if (hasGridCells.value) {
    const hd = activeSheetHtmlData.value as any
    // 确认是纯 grid 数据（不含组件期望的结构化字段）
    const isGridOnly = hd && hd.cells && !hd.rows && !hd.programs && !hd.audit_rows
    if (isGridOnly) return true
  }
  // 无注册表组件 → 走兜底
  const entry = getRendererEntry(effectiveRendererComponentType.value)
  if (entry) return false
  return hasGridCells.value
})

/** 注册表查找：HTML 类型 → component + emit 列表（lazy import）。
 *  C-附注披露走网格兜底时不用注册表组件（GtCNoteTable），改由 GtGridSheet 渲染。
 *  OnlyOffice sheet 不走注册表（走 GtOnlyOfficeSheet）。 */
const rendererEntry = computed(() =>
  cNoteGridFallback.value || noRendererGridFallback.value || (isOnlyOfficeSheet.value && !onlyOfficeFallback.value)
    ? undefined
    : getRendererEntry(effectiveRendererComponentType.value),
)

/**
 * HTML 渲染器 key：同 componentType 下切换 sheet（如 F2-21→F2-22 同属 f2-stocktake-bundle）
 * 必须强制重建，否则内部 activeTab 等状态会卡住，表现为「点页签没反应」。
 */
const htmlRendererKey = computed(() => {
  const ct = effectiveRendererComponentType.value
  // 同 componentType 多 sheet 需带 sheet，避免内部状态卡住 / 双层 tabs 错位 / OO 串页
  if (
    ct === 'f2-stocktake-bundle'
    || ct === 'f1-prepayment'
    || ct === 'g1-trading-financial-assets'
    || ct === 'g2-interest-receivable'
    || ct === 'd4-operating-revenue'
  ) {
    return `${ct}::${activeSheetName.value}`
  }
  // 其余 HTML 组件按类型复用即可，减少无谓重建与重复请求
  return ct
})

/** D 子模式需要 form-type prop；custom 需要项目上下文 */
const extraComponentProps = computed<Record<string, unknown>>(() => {
  const ct = effectiveRendererComponentType.value
  const strategy = getContextPropsStrategy(ct)

  switch (strategy) {
    case 'form-type':
      return { 'form-type': ct }
    case 'custom':
      return {
        'wp-generated': renderConfig.value?.is_real_workpaper ?? true,
        'project-id': renderConfig.value?.project_id ?? '',
        'wp-code': renderConfig.value?.wp_code ?? '',
        year: preparationYear.value,
      }
    case 'standard':
      return {
        'wp-id': props.wpId ?? '',
        'project-id': renderConfig.value?.project_id ?? '',
        'wp-code': renderConfig.value?.wp_code ?? '',
        year: preparationYear.value,
      }
    case 'none':
    default:
      return {}
  }
})

/**
 * 公式校验/注册表用年度：只认本底稿所属项目的年度。
 *
 * `useProjectStore().year` 是可切换的 UI 年度（原先初值去年，现为 null 直到取到项目年度）；它不是
 * 项目 `audit_year`，缺年度项目若用它兜底就会静默按 2025 读取调整/试算表。
 * render-config 的 `audit_year` 是后端项目年度权威值，父 Shell 的 auditYear
 * 仅在配置尚未带该字段时作为同一项目的回退；缺失时必须保持 null。
 */
const preparationYear = computed<number | null>(() => {
  const configYear = resolveEffectiveAuditYear({
    configYear: renderConfig.value?.audit_year,
  })
  if (configYear != null) return configYear
  return resolveEffectiveAuditYear({ propYear: props.auditYear })
})

// ─── Runtime Boundary ──────────────────────────────────────────────────────────
// Scaffold 在本 Renderer 实例的 setup 中仅初始化一次；直接传入 computed/ref，
// 使 render-config 与 props 更新贯穿运行时，同时不引入额外 toolbar 或布局容器。
const runtimeProjectId = computed(() => renderConfig.value?.project_id ?? '')
const runtimeWpCode = computed(() => renderConfig.value?.wp_code ?? '')
const runtimeContextReady = computed(() => !loading.value && (!!renderConfig.value || !!error.value))
// 适用准则：后端 wp_render_config 在响应顶层统一注入，交给 scaffold provide，
// 宿主经 useHostApplicableStandards 取用，不再各写一份取值链。
const runtimeApplicableStandards = computed<unknown>(
  () => renderConfig.value?.applicable_standards,
)
const runtime = useWorkpaperScaffold({
  wpId: wpIdRef,
  projectId: runtimeProjectId,
  wpCode: runtimeWpCode,
  // 项目没填审计年度为 null（不按今年兜底；运行时上下文按 number | null | undefined 声明）
  year: preparationYear,
  readonly: effectiveReadonly,
  onJumpToSection: onChildNavigateSheet,
  reloadFn: reload,
  contextReady: runtimeContextReady,
  applicableStandards: runtimeApplicableStandards,
})

// 外层编辑器的版本按钮委托给 Runtime Boundary，避免同一 HTML 底稿挂载第二个版本 Host。
// renderConfig / loading 给外壳侧栏 decision_trace 与编制说明闸门读（外壳不再自带一份 render-config，spec platform-perf-hotspots R4）。
defineExpose({ openVersionHistory: runtime.version.openVersionHistory, renderConfig, loading })

/** componentType → 图标（sheet tab 显示），委托给 registry */
function getSheetIcon(ct: string): string {
  return registryGetSheetIcon(ct)
}

// ─── 定位：workpaper:locate-cell 事件与深链初始属性（spec wp-deeplink-cell-locate-closure） ───
// 渲染配置未到时排队；先问当前组件的 locateCell 钩子，再在本渲染器根元素内找；找不到提示一次。
const rendererLocate = useRendererCellLocate({
  wpId: () => props.wpId,
  ready: () => !!renderConfig.value,
  resolveSheet: (locator) => resolveRenderSheet(sheetsFor(locator), locator),
  activeSheet: () => activeSheet.value,
  selectSheet: (name) => { selectSheet(name) },
  root: () => containerRef.value,
  component: () => activeComponentRef.value,
  wpCode: () => renderConfig.value?.wp_code ?? '',
  componentType: () => componentType.value,
  textAnchor: catalogTextAnchor,
  entryGroup: locateAdjustmentEntryGroup,
})

function onLocateCell(payload: WorkpaperLocateCellPayload) {
  rendererLocate.request(payload)
}

// 深链 ?cell= 与调整分录页跳来源底稿的 ?highlight=<source_ref>（本底稿的分录组，spec wp-deeplink-locate-residual-closure）
watch(() => [props.initialSheet, props.initialCell, entryGroupOfHighlight(route?.query?.highlight, props.wpId)] as const, ([sheetName, cellRef, entryGroup]) => {
  if (cellRef || entryGroup) rendererLocate.request({ wpId: props.wpId, sheetName: sheetName || null, cellRef: cellRef || null, entryGroup })
}, { immediate: true })

/** 行名映射确认后重刷本底稿（用新映射重算受影响行）。 */
function onRowNameAlignmentConfirmed(payload: { wpId: string; sheetCode: string }) {
  if (payload.wpId !== props.wpId) return
  reload()
}

onMounted(() => {
  eventBus.on('workpaper:locate-cell', onLocateCell)
  eventBus.on('row-name-alignment:confirmed', onRowNameAlignmentConfirmed)
})

// ACNR 项目级 SSE 实时失效订阅（acnr-invalidation-overlay-hardening R1）：
// 单点订阅（workpaper 渲染外壳，每项目一连接，引用计数复用），项目切换时重订阅。
let _acnrUnsub: (() => void) | null = null

watch(
  () => renderConfig.value?.project_id,
  (pid) => {
    // ACNR SSE 订阅生命周期管理（项目变化 → 释放旧连接 + 建新连接）
    if (_acnrUnsub) {
      _acnrUnsub()
      _acnrUnsub = null
    }
    if (pid) {
      _acnrUnsub = subscribeInvalidation(pid)
    }

    if (!pid) return
    try {
      const store = useProjectStore()
      if (pid !== store.projectId) {
        void store.loadProjectContext(pid)
      }
    } catch { /* no pinia in isolated tests */ }
  },
  { immediate: true },
)

onUnmounted(() => {
  eventBus.off('workpaper:locate-cell', onLocateCell)
  eventBus.off('row-name-alignment:confirmed', onRowNameAlignmentConfirmed)
  if (_acnrUnsub) {
    _acnrUnsub()
    _acnrUnsub = null
  }
})

const errorTitle = computed(() => {
  if (!error.value) return ''
  return '加载渲染配置失败'
})

const errorSubTitle = computed(() => {
  if (!error.value) return ''
  return error.value.message || '请检查网络连接后重试'
})

// ─── Methods ───

// OnlyOffice 降级回调：GtOnlyOfficeSheet emit('fallback') 时切换到 GtGridSheet
function onOnlyOfficeFallback() {
  onlyOfficeFallback.value = true
  // 完整Excel：从整册模板（如 G1.xlsx）拉取网格，避免空态
  if (activeSheetName.value === WHOLE_EXCEL_TAB) {
    void loadWholeExcelGrid()
  }
}

/** 从整册 Excel 模板抽取只读网格（OO 降级兜底，对齐 D4/G1 模板拉取） */
async function loadWholeExcelGrid(sheet?: string) {
  if (!props.wpId) return
  wholeExcelGridLoading.value = true
  try {
    const params: Record<string, string> = {}
    if (sheet) params.sheet = sheet
    const resp = await http.get(`/api/workpapers/${props.wpId}/whole-excel-grid`, {
      params,
      _silent: true,
    } as any)
    const data = resp.data?.data ?? resp.data ?? {}
    wholeExcelSheets.value = Array.isArray(data.sheets) ? data.sheets : []
    wholeExcelActiveSheet.value = data.active_sheet || sheet || ''
    wholeExcelTemplateName.value = data.template_name || ''
    wholeExcelGridData.value = data.html_data && typeof data.html_data === 'object'
      ? data.html_data
      : {}
    if (!wholeExcelGridData.value?.cells || !Object.keys(wholeExcelGridData.value.cells).length) {
      ElMessage.warning('整册 Excel 模板暂无可用网格内容，可点「导出模板」下载原文件')
    }
  } catch (e: any) {
    wholeExcelGridData.value = {}
    ElMessage.error('拉取整册 Excel 失败：' + (e?.response?.data?.detail || e?.message || '请稍后重试'))
  } finally {
    wholeExcelGridLoading.value = false
  }
}

// 统一工具栏操作
async function onExportTemplate() {
  if (!props.wpId) return
  // 优先委托子组件的 sheet 级别导出（D4 等结构化底稿各 sheet 有专用 API）
  const child = activeComponentRef.value
  if (child && typeof child.handleExportTemplate === 'function') {
    child.handleExportTemplate()
    return
  }
  // 降级：通用底稿级别导出
  try {
    const resp = await http.get(`/api/workpapers/${props.wpId}/export-template`, {
      responseType: 'blob',
      _silent: true,
    } as any)
    // 从 response headers 或默认文件名
    const contentDisposition = resp.headers?.['content-disposition'] || ''
    const filenameMatch = contentDisposition.match(/filename\*?=(?:UTF-8''|")?([^";]+)/i)
    const filename = filenameMatch
      ? decodeURIComponent(filenameMatch[1])
      : `${renderConfig.value?.wp_code || 'workpaper'}_模板.xlsx`
    // 创建下载链接
    const blob = new Blob([resp.data], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  } catch (e: any) {
    ElMessage.error('导出模板失败：' + (e?.response?.data?.message || e?.message || '请检查网络'))
  }
}
function onExportData() {
  // 如果子组件暴露了 handleExportData 方法，委托给它
  const child = activeComponentRef.value
  if (child && typeof child.handleExportData === 'function') {
    child.handleExportData()
  } else {
    ElMessage.info('当前底稿暂不支持导出数据')
  }
}
function onImportData() {
  // 只读（编辑锁在别的窗口 / 别人手里等）不转给子组件：子组件的导入直接调后端导入接口写库
  // （spec workpaper-multi-window-lock-gaps R2.1；工具栏按钮已禁用，这里再拦一次）
  if (effectiveReadonly.value) {
    ElMessage.warning('当前为只读，不能导入')
    return
  }
  // 如果子组件暴露了 handleImportClick / handleImport 方法，委托给它
  const child = activeComponentRef.value
  if (child && typeof child.handleImportClick === 'function') {
    child.handleImportClick()
  } else if (child && typeof child.handleImport === 'function') {
    child.handleImport()
  } else {
    ElMessage.info('当前底稿暂不支持导入')
  }
}
function onAddRow() {
  ElMessage.info('增行功能开发中')
}

function onSave(data: Record<string, any>) {
  // 防御：部分子组件（如 WpPopupSigning）自行持久化（PUT checklist-responses），
  // 其 emit('save') 不带 payload，仅作"已保存"通知。此时 data 为 undefined/空，
  // 不应构造缺 html_data 的 save-success（否则外层 POST /save 触发 422）。
  // 仅当子组件确实传回 html_data 时才走外层 parsed_data 持久化通道。
  if (data == null || typeof data !== 'object' || Array.isArray(data)) {
    emit('saved-notify')
    return
  }
  const payload: SavePayload = {
    sheet_name: activeSheetName.value,
    html_data: data,
    schema_version: renderConfig.value?.template_version || 'v2025-R5',
  }
  emit('save-success', payload)
}

function onTrimmingSuggestion(payload: Record<string, any>) {
  emit('trigger-procedure-trimming-suggestion', payload)
}

function onConclusionChange(conclusion: string) {
  emit('conclusion-change', conclusion)
}

function onStepAdvance(step: number) {
  emit('step-advance', step)
}

function onSubtableToggle(subTableId: string) {
  emit('subtable-toggle', subTableId)
}

function onStandardSwitch(standard: string) {
  emit('standard-switch', standard)
}

function onSyncToDisclosureNotes(payload: Record<string, any>) {
  emit('sync-to-disclosure-notes', payload)
}

function onJumpToReference(refCode: string) {
  emit('jump-to-reference', refCode)
}

function onJumpToSection(sheetName: string) {
  if (!sheetName || !renderConfig.value) return
  if (!selectSheet(sheetName)) ElMessage.info('未找到对应底稿 sheet')
}

/**
 * 「切换底稿」弹出树的数据源：从 visibleSheets 直接构造 navigation_rows
 * （排除底稿目录 b-index 自身），供 GtBArchitectureTree 按 4 阶段分组。
 * 不依赖 b-index sheet 的持久化 html_data，确保任意 sheet 下都可切换。
 */
const switchTreeHtmlData = computed(() => ({
  navigation_rows: visibleSheets.value
    .filter((s) => !isIndexSheetTab(s))
    .map((s, i) => {
      const name = s.sheet_name || ''
      const m = name.match(/([A-Z]\d+[A-Z]?(?:-\d+)*)\s*$/)
      return {
        seq: i + 1,
        content: name,
        sheet_name: name,
        index_ref: m ? m[1] : (renderConfig.value?.wp_code ?? ''),
        component_type: s.componentType || 'skip',
        no_print: false,
      }
    }),
}))

/** 切换底稿树节点点击 → 跳转 sheet + 关闭弹窗 */
function onSwitchNavigate(sheetName: string) {
  onJumpToSection(sheetName)
  switchPopoverVisible.value = false
}

/** 子组件 emit navigate-sheet → 使用与 deep-link/locate 相同的 canonical 选择器。 */
function onChildNavigateSheet(sheetName: string) {
  if (!sheetName) return
  if (!selectSheet(sheetName)) ElMessage.info(`未找到 sheet「${sheetName}」`)
}

function onOpenAttachment(payload: { wpId: string; sheetName: string; rowRef: string }) {
  emit('open-attachment', payload)
}

/**
 * 打开平台公式管理中心并定位到当前 sheet。
 *
 * 工具栏「公式管理」按钮与子组件 `open-formula` 事件共用本入口：位置身份一律取
 * 渲染器的 canonical 状态（activeSheetName + render-config 的 wp_code），
 * 不用子组件自带的 sheet，也不再冒泡给外层 —— 否则子页（如 D0-2）会被外层
 * 按初始页上下文打开，左树定位不到、右侧列出的是别页（如 D2-1）的公式。
 *
 * 「完整Excel」合成页签不是真实 sheet，传空表示工作簿级视图。
 */
function openPageFormulaManager() {
  // ADR-FMC-03：生产经统一命令 createOpenFormulaManagerCommand 校验后再提交完整
  // CanonicalWorkpaperLocation；缺上下文由 helper fail-closed 拒绝（不退 nodeKey）。
  const outcome = openFormulaManagerFromLocation({
    wpId: props.wpId,
    projectId: runtimeProjectId.value,
    year: preparationYear.value,
    wpCode: runtimeWpCode.value,
    sheetName: isWholeExcelTab.value ? '' : activeSheetName.value,
    // 本工作簿真实拥有的 sheet 集（render-config 是运行时权威）。跨循环共享页
    // （D2 里的 D0-*、E1 里的 E26A）靠它才能被认成「本册内页」而非外册。
    sheetCodes: hostSheetCodes.value,
    scope: 'workpaper',
    ownerEpoch: formulaCapabilityContext?.location.value?.ownerEpoch,
    contextRevision: formulaCapabilityContext?.location.value?.contextRevision,
  }, formulaCapabilityContext?.capability.value, formulaCapabilityContext?.location.value)
  if (!outcome.ok) {
    ElMessage.warning(outcome.detail)
  }
}

// ─── 行名对齐刷新（formula-row-name-alignment-confirmation Task 11）───────────
const alignmentRefreshing = ref(false)
/** 刷新取数来源选择弹窗（Task 10/11 方案 D）。 */
const refreshSourceDialogVisible = ref(false)
function onOpenRefreshSourceDialog(): void {
  refreshSourceDialogVisible.value = true
}

// ─── 批量刷新弹窗 ──────────────────────────────────────────────────────
const batchRefreshVisible = ref(false)
const batchRefreshSheets = computed(() => {
  const sheets = renderConfig.value?.sheets
  if (!Array.isArray(sheets)) return []
  return sheets.map((s: any) => ({
    name: s.sheet_name || s.name || '',
    wpCode: s.wp_code || s.sheet_code || '',
  }))
})

/**
 * 「刷新取数」：收集当前 sheet 的对齐行（行名 + 科目前缀）→ 调 /row-name-alignment →
 * 若存在 unmatched/ambiguous 行则 emit 打开对齐弹窗；否则提示已全部匹配后重刷。
 *
 * 行来源：子组件通过 defineExpose 暴露 `getRowNameAlignmentRows()`
 *   → [{ row_key, row_label, account_prefixes }]。未暴露则提示该底稿暂不支持。
 */
async function onRowNameAlignmentRefresh() {
  if (!props.wpId || !runtimeProjectId.value || !runtimeWpCode.value) {
    ElMessage.warning('当前底稿缺少完整上下文，暂时无法刷新取数')
    return
  }
  const child = activeComponentRef.value
  const collector = child && typeof child.getRowNameAlignmentRows === 'function'
    ? child.getRowNameAlignmentRows
    : null
  if (!collector) {
    ElMessage.info('当前底稿暂不支持按行名对齐刷新')
    return
  }
  const rows = collector() || []
  if (!Array.isArray(rows) || rows.length === 0) {
    ElMessage.info('当前 sheet 无可对齐的取数行')
    return
  }

  alignmentRefreshing.value = true
  try {
    const resp = await http.post(`/api/workpapers/${props.wpId}/row-name-alignment`, {
      sheet_code: extractSheetIndexNo(activeSheetName.value) || (renderConfig.value?.wp_code ?? ''),
      rows: rows.map((r: any) => ({
        row_key: String(r.row_key),
        row_label: String(r.row_label ?? r.row_key),
        account_prefixes: Array.isArray(r.account_prefixes) ? r.account_prefixes : [],
      })),
      // dataset_id 不在 render-config 契约里；沿用旧读取，取不到传 null
      dataset_id: (renderConfig.value && 'dataset_id' in renderConfig.value ? renderConfig.value.dataset_id : undefined) ?? null,
    })
    const data = resp.data?.data ?? resp.data ?? {}
    const wireRows = Array.isArray(data.rows) ? data.rows : []
    // 把行标签带回 wire（后端不含 row_label）供弹窗显示
    const labelByKey = new Map(rows.map((r: any) => [String(r.row_key), String(r.row_label ?? r.row_key)]))
    for (const w of wireRows) w.row_label = labelByKey.get(String(w.row_key)) ?? w.row_key

    if (data.has_pending) {
      // 静默按现有规则刷新数据，不弹行名对齐确认弹窗
      // 用户若需查看/编辑映射规则，通过「公式管理」入口操作
      ElMessage.success('正在刷新取数')
      reload()
    } else {
      ElMessage.success('全部行名已匹配，正在刷新取数')
      reload()
    }
  } catch (e: any) {
    ElMessage.error('刷新取数失败：' + (e?.response?.data?.detail?.message || e?.message || '请稍后重试'))
  } finally {
    alignmentRefreshing.value = false
  }
}
</script>

<style scoped>
.gt-wp-renderer {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 400px;
  display: flex;
  flex-direction: column;
}
.gt-wp-renderer--fullscreen {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 2000;
  background: #fff;
  min-height: unset;
}

.gt-wp-renderer__sheet-tabs {
  flex: 0 0 auto;
  border-bottom: 1px solid var(--el-border-color-light);
  background: var(--el-bg-color-page);
  padding: 4px 12px 0;
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.gt-wp-renderer__switch-btn {
  flex: 0 0 auto;
  margin-top: 2px;
  border-color: var(--el-color-primary-light-5);
  color: var(--el-color-primary);
}

.gt-wp-renderer__switch-icon {
  margin-right: 4px;
  vertical-align: -2px;
}

.gt-wp-renderer__sheet-tabs-inner {
  flex: 1 1 auto;
  min-width: 0;
}

.gt-wp-renderer__switch-tree {
  max-height: 60vh;
  overflow-y: auto;
}

.gt-wp-renderer__sheet-tabs-inner :deep(.el-tabs__nav-wrap) {
  margin-bottom: 0;
}

.gt-wp-renderer__sheet-tabs-inner :deep(.el-tabs__nav-wrap::after) {
  display: none;
}

.gt-wp-renderer__sheet-tabs-inner :deep(.el-tabs__header) {
  margin-bottom: 0;
  border-bottom: 0;
}

.gt-wp-renderer__sheet-tabs-inner :deep(.el-tabs__content) {
  display: none;
}

.gt-wp-renderer__sheet-tabs-inner :deep(.el-tabs__item) {
  height: 36px;
  line-height: 36px;
  font-size: var(--wp-font-size, 13px);
}

.gt-wp-renderer__tab-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 240px;
}

.gt-wp-renderer__tab-icon {
  flex: 0 0 auto;
}

.gt-wp-renderer__tab-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.gt-wp-renderer__tab-label.is-trimmed { opacity: 0.6; text-decoration: line-through; }

.gt-wp-renderer__content {
  flex: 1 1 auto;
  position: relative;
  overflow: auto;
}

.gt-wp-renderer__error {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--gt-color-bg-white, #fff);
  z-index: 99;
}

.gt-wp-renderer__univer-placeholder,
.gt-wp-renderer__unknown-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 300px;
}

.gt-wp-renderer__fallback-banner {
  margin-bottom: 8px;
}

.gt-wp-renderer__whole-excel-fallback {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 300px;
}
.gt-wp-renderer__whole-excel-alert {
  margin: 0;
}
.gt-wp-renderer__whole-excel-sheets {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.gt-wp-renderer__whole-excel-loading {
  padding: 12px;
}
</style>

<!-- Sprint 4 Task 16.4: 自动刷数 cell 全局样式（子组件需要） -->
<style>
.gt-auto-fill-cell {
  display: inline-block;
  padding: 2px 6px;
  border-radius: 3px;
  background: #f0f9ff;
  border: 1px solid #bae0ff;
  color: #0958d9;
  font-size: var(--wp-font-size, 13px);
  font-variant-numeric: tabular-nums;
  cursor: help;
  transition: all 0.2s;
}

.gt-auto-fill-cell:hover {
  background: #e6f4ff;
  border-color: #91caff;
}

.gt-auto-fill-cell--unavailable {
  background: #fff2f0;
  border: 1px dashed #ff7875;
  color: #cf1322;
}

.gt-auto-fill-cell--unavailable:hover {
  background: #fff1f0;
  border-color: #ff4d4f;
}
</style>

