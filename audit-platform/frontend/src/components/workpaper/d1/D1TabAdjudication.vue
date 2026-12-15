<script setup lang="ts">
/**
 * D1TabAdjudication.vue — 审定表D1-1 HTML渲染
 *
 * Spec: .kiro/specs/d1-adjudication-table/
 * Task: 8.1
 *
 * 渲染三区块 el-table（原值/坏账/净值），每区块含明细行+小计行。
 * 跨sheet自动取数浅蓝色背景 + 变动率>30%红色高亮 + 试算平衡表差异。
 * 审计说明/结论区域 + AI生成 + 复核对话入口。
 */
import { useD1Persistence } from '../composables/useD1FormData'
import { ref, computed, inject, toRef, onMounted, watch, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { notifyD1ReplacedManual } from './d1ReplacedManualNotice'
import { Download } from '@element-plus/icons-vue'
import {
  useD1Adjudication,
  type AdjudicationDetailRow,
  type AdjudicationSection,
} from '../composables/useD1Adjudication'
import D1CellOverrideBadge from './D1CellOverrideBadge.vue'
import D1CellFollowBadge from './D1CellFollowBadge.vue'
import { isChangeRateExceeding } from '../composables/useD1FormulaEngine'
import { formatTemplateChangeRate, type TemplateChangeRate } from '../composables/templateChangeRate'
import type { ChecklistResponse } from '../composables/useD1FormData'
import GtReviewDot from '../GtReviewDot.vue'
import GtReviewTrigger from '../GtReviewTrigger.vue'
import { useD1TabImportExport } from '../composables/useD1TabImportExport'
import { useAuditContext } from '@/composables/useAuditContext'
import { useAdjudicationBringIn } from '../composables/useAdjudicationBringIn'
import AdjudicationBringInDialog from '@/components/adjustment/AdjudicationBringInDialog.vue'
import { DisplayPrefs_Key } from '../composables/displayPrefsKey'
import { useDisplayPrefsStore } from '@/stores/displayPrefs'
import WpAmountInput from '../shared/WpAmountInput.vue'
import {
  D1_ADJ_REVIEW_SECTION,
  d1AdjReviewSectionId,
} from '../composables/d1AdjudicationModel'
import { d1SkeletonConflictText } from '../composables/d1SkeletonConflicts'
import WpFourTableSourcePanel from '@/components/workpaper/shared/WpFourTableSourcePanel.vue'
import {
  pickDTbSourceCodes,
  normalizeDSlots,
  dCycleBasisLabel,
} from '../composables/dCycleAccountScope'

// ─── Props ───────────────────────────────────────────────────────────────────

const props = defineProps<{
  allResponses: Map<string, any>
  wpId: string
  projectId: string
  isReadonly: boolean
  sheetName?: string
  tbSeedAmount?: number
  /** 期初 TB 净额（模板 E19）；render 未下发时为 null */
  tbSeedOpeningAmount?: number | null
  /** TB 核对行取数溯源（原值 / 坏账准备 / 净额），由宿主从 render 的 project_context 派生 */
  tbSeedProvenance?: { gross: number; provision: number; net: number; hasProvision: boolean }
  /**
   * render 下发的本 sheet `html_data`（含 `tb_source_codes` / `parent_check`）。
   *
   * 🔴 必须由宿主显式传入 —— 漏传不会报错、只会让四表取数溯源恒 `undefined`
   * （Vue 对未声明的属性会静默落到根元素当 HTML 属性，`get_diagnostics`/vitest/
   * Vite transform 四层全绿），平台已登记该范式为「漏传 prop = 静默锁死」。
   */
  htmlData?: Record<string, any> | null
}>()

// ─── Inject ──────────────────────────────────────────────────────────────────

const displayPrefs = inject(DisplayPrefs_Key, null) ?? useDisplayPrefsStore()

const openReviewDialog = inject<((params: { sectionId: string; sectionLabel: string; relatedData?: Record<string, unknown> }) => void) | null>('openReviewDialog', null)
const wpIdRef = toRef(props, 'wpId') as Ref<string>
const { onExportTemplate, onExportData, onImportFile } = useD1TabImportExport(wpIdRef, 'D1-1')

// 写入经 D1 宿主的唯一写入口（写入队列 + 严格版本校验；spec d1-formula-management-and-save-integrity-closure R3）
const d1Persistence = useD1Persistence()

// ─── Composable ──────────────────────────────────────────────────────────────

const {
  adjudicationSections,
  crossSheetStatus,
  trialBalanceDiff,
  trialBalanceDiffPrior,
  auditNote,
  auditConclusion,
  autoChangeDescription,
  updateCell,
  saveAuditNote,
  saveAuditConclusion,
  aiGenerateNote,
  aiGenerateConclusion,
  // Task 33：逐格四态的「恢复取数」入口（D1CellOverrideBadge 的 @restore 调它）。
  restoreDerivedValue,
  replacedManualNotice,
  skeletonManualConflicts,
  centralAppliedGroupIds,
  recordCentralApplied,
} = useD1Adjudication({
  allResponses: toRef(props, 'allResponses') as Ref<Map<string, ChecklistResponse>>,
  wpId: toRef(props, 'wpId') as Ref<string>,
  projectId: toRef(props, 'projectId') as Ref<string>,
  saveImmediate: d1Persistence.save,
  loadSubWorkpaperData: async () => ({}),
  isReadonly: toRef(props, 'isReadonly') as Ref<boolean>,
  openReviewDialog: openReviewDialog ?? undefined,
  tbSeedAmount: computed(() => props.tbSeedAmount ?? 0) as Ref<number>,
  tbSeedOpeningAmount: computed(() => props.tbSeedOpeningAmount ?? 0) as Ref<number>,
})

// ─── D-3：打开页面时同步器把人工未审数改为跟随明细 ⇒ 弹一次提示（同一批不重复弹） ─────────
const shownReplacements = new Set<string>()

function adjRowLabel(rowId: string): string {
  const key = rowId.startsWith('bd-') ? 'bad-debt' : 'gross'
  return adjudicationSections.value.find((s) => s.sectionKey === key)?.rows.find((r) => r.rowKey === rowId)?.label ?? ''
}

watch(replacedManualNotice, (changes) => {
  notifyD1ReplacedManual(changes, shownReplacements, adjRowLabel, (v) => displayPrefs.fmtAmount(v))
}, { immediate: true })

// ─── 从集中登记带入调整（1121 应收票据，资产借方；带入期末 AJE/RJE） ─────────────
const bringInRows = computed(() => {
  const gross = adjudicationSections.value.find((s) => s.sectionKey === 'gross')
  return (gross?.rows ?? []).map((r) => ({
    rowKey: r.rowKey,
    name: r.label,
    aje: r.currentAje,
    rje: r.currentRje,
  }))
})
const {
  adjPull,
  visible: bringInVisible,
  rowOptions: bringInRowOptions,
  open: openBringInAdjustment,
  apply: onBringInApply,
} = useAdjudicationBringIn({
  projectId: toRef(props, 'projectId') as any,
  year: useAuditContext().year as any,
  subjectPrefix: '1121',
  direction: 'debit',
  subjectCode: '1121',
  wpCode: 'D1',
  subjectLabel: '应收票据(1121)',
  rows: bringInRows,
  updateCell: (rowKey: string, field: any, value: number) =>
    updateCell(rowKey, field === 'rje' ? 'current-rje' : 'current-aje', value),
  totalAudited: () => trialBalanceDiff.value.auditedAmount,
  // 后端公式中枢已自动带入的（及手工带入过的）分录组记在台账里，弹窗不再列出，防重复带入
  excludeGroupIds: centralAppliedGroupIds,
  onApplied: recordCentralApplied,
})

// ─── Loading & Active Threads ────────────────────────────────────────────────

const loading = ref(true)
const aiNoteLoading = ref(false)
const aiConclusionLoading = ref(false)

onMounted(() => {
  loading.value = false
})

// ─── Formatters ──────────────────────────────────────────────────────────────

function fmtAmount(val: number): string {
  if (val === 0) return '-'
  if (val < 0) return `<span class="negative-amount">(${displayPrefs.fmtAmount(Math.abs(val))})</span>`
  return displayPrefs.fmtAmount(val)
}

function fmtRate(rate: TemplateChangeRate): string {
  return formatTemplateChangeRate(rate)
}

function isRateExceeding(rate: TemplateChangeRate): boolean {
  return isChangeRateExceeding(rate, 0.3)
}

// ─── Table Helpers ───────────────────────────────────────────────────────────

function getAllRows(section: AdjudicationSection): AdjudicationDetailRow[] {
  return [...section.rows, section.subtotalRow]
}

function getRowClass({ row }: { row: AdjudicationDetailRow }): string {
  if (!row.isEditable) return 'is-summary'
  return ''
}

function getCellClass(row: AdjudicationDetailRow, field: string): string {
  const classes: string[] = []
  if (row.isFromCrossSheet && ['priorUnadjusted', 'currentUnadjusted'].includes(field)) {
    classes.push('cross-sheet-cell')
  }
  if (field === 'changeRate' && isRateExceeding(row.changeRate)) {
    classes.push('rate-warning')
  }
  return classes.join(' ')
}

/** D-3：该格跟随明细（有明细种类的未审数）⇒ 只读，提示见 D1CellFollowBadge。 */
function followsDetail(row: AdjudicationDetailRow, field: string): boolean {
  return Boolean(row.followFields?.includes(field))
}

function getCrossSheetTooltip(row: AdjudicationDetailRow): string {
  if (!row.isFromCrossSheet) return ''
  if (row.followFields?.length) {
    const sheet = row.rowKey.startsWith('bd-') ? 'D1-4' : 'D1-2'
    return `跟随 ${sheet} ${row.label}明细（未审数不能手工修改）`
  }
  if (row.rowKey.startsWith('gross-')) return `取自D1-2 ${row.label}行`
  if (row.rowKey.startsWith('bd-')) return `取自D1-4 坏账准备${row.label}行`
  if (row.rowKey.startsWith('net-')) return '自动计算: 原值 - 坏账准备'
  return ''
}

// ─── Context Menu ────────────────────────────────────────────────────────────

function handleCellContextMenu(row: AdjudicationDetailRow, column: any, event: MouseEvent): void {
  if (!openReviewDialog) return
  event.preventDefault()
  const field = column?.property || 'unknown'
  openReviewDialog({
    sectionId: d1AdjReviewSectionId(row.rowKey, field),
    sectionLabel: `D1-1 审定表 ${row.label} - ${column?.label || field}`,
    relatedData: { rowKey: row.rowKey, field, value: (row as any)[field] },
  })
}

// ─── AI Generate ─────────────────────────────────────────────────────────────

async function handleAiNote() {
  aiNoteLoading.value = true
  try {
    const text = await aiGenerateNote()
    if (text) {
      saveAuditNote(text)
      ElMessage.success('AI已生成审计说明')
    }
  } catch { ElMessage.warning('AI生成失败，请重试') }
  finally { aiNoteLoading.value = false }
}

async function handleAiConclusion() {
  aiConclusionLoading.value = true
  try {
    const text = await aiGenerateConclusion()
    if (text) {
      saveAuditConclusion(text)
      ElMessage.success('AI已生成审计结论')
    }
  } catch { ElMessage.warning('AI生成失败，请重试') }
  finally { aiConclusionLoading.value = false }
}


// ─── 四表库取数溯源（Task 16）────────────────────────────────────────
// 🔴 落点两套并存：D1/D2/D3/D5/D6/D7 写 `html_data` 顶层、D4 写
// `project_context` —— `pickDTbSourceCodes` 两层都读，只读一层会恒 undefined。
const dTbSourceCodes = computed(() =>
  normalizeDSlots(pickDTbSourceCodes(props.htmlData)),
)
const dSourceHints = [
  '取数口径：<code>期末余额</code>；标准码查试算平衡表、客户原始码查余额表。',
  '「本项目无此科目」与「余额为 0」是两回事 —— 前者金额显示为空，后者显示 0.00。',
]

</script>

<template>
  <div class="d1-tab-adjudication">
    <!-- 四表库取数溯源（消 dead output：消费 render 下发的 tb_source_codes；
         口径 = {{ dCycleBasisLabel('D1') }}） -->
    <WpFourTableSourcePanel
      :source-codes="dTbSourceCodes"
      gross-label="应收票据原值"
      provision-label="坏账准备-应收票据"
      fallback-row-code="BS-005"
      :hints="dSourceHints"
    />
    <div class="tab-header">
      <h4>审定表 D1-1</h4>
      <div class="toolbar-right">
        <el-button size="small" type="primary" plain :loading="adjPull.loading.value" @click="openBringInAdjustment">
          <el-icon><Download /></el-icon>带入调整
        </el-button>
        <el-button size="small" @click="onExportTemplate">导出模板</el-button>
        <el-button size="small" @click="onExportData">导出数据</el-button>
        <el-upload :show-file-list="false" accept=".xlsx" :before-upload="onImportFile">
          <el-button size="small">导入数据</el-button>
        </el-upload>
      </div>
    </div>
    <!-- D1-2 只有全 0 行、审定表未审数非零：不跟随明细（人工值保留），但与明细对不上 ⇒ 提示（勾稽 d1.gross_vs_d1_2 同判） -->
    <el-alert
      v-if="skeletonManualConflicts.length"
      class="d1-skeleton-conflict"
      type="warning"
      :closable="false"
      show-icon
      title="审定表原值与 D1-2 明细对不上"
      :description="d1SkeletonConflictText(skeletonManualConflicts)"
    />
    <!-- Loading skeleton -->
    <el-skeleton v-if="loading" :rows="12" animated />

    <template v-else>
      <!-- 三区块审定表 -->
      <div v-for="section in adjudicationSections" :key="section.sectionKey" class="section-block">
        <h4 class="section-title">{{ section.sectionLabel }}</h4>
        <el-table
          :data="getAllRows(section)"
          border
          size="small"
          :row-class-name="getRowClass"
          @cell-contextmenu="handleCellContextMenu"
        >
          <el-table-column label="项目" prop="label" width="140" fixed>
            <template #default="{ row }">
              {{ row.label }}
              <GtReviewDot v-if="row.rowKey" row-prefix="D1-adj" :row-key="row.rowKey" />
            </template>
          </el-table-column>

          <!-- 期初 -->
          <!--
            🔴 Task 33：金额格**不再**用 `!row.isFromCrossSheet` 挡编辑。
            修前 cross-sheet 命中就整行只读 ⇒ 审计师录的手工值既看不见也改不了（静默丢数据）。
            现在可编辑性只看区块本身（净值区仍恒只读，它是公式），覆盖由逐格四态
            `row.cellStates[field]` 表达，`D1CellOverrideBadge` 负责显示标记与「恢复取数」。
          -->
          <el-table-column label="期初未审" width="130" align="right">
            <template #default="{ row }">
              <WpAmountInput
                v-if="row.isEditable && !isReadonly && !followsDetail(row, 'prior-unadj')"
                :model-value="row.priorUnadjusted"
                @update:model-value="(v: number) => updateCell(row.rowKey, 'prior-unadj', v || 0)"
              />
              <el-tooltip v-else-if="row.isFromCrossSheet" :content="getCrossSheetTooltip(row)" placement="top">
                <span :class="getCellClass(row, 'priorUnadjusted')" v-html="fmtAmount(row.priorUnadjusted)" />
              </el-tooltip>
              <span v-else v-html="fmtAmount(row.priorUnadjusted)" />
              <D1CellFollowBadge :row="row" field="prior-unadj" />
              <D1CellOverrideBadge
                :row="row"
                field="prior-unadj"
                :readonly="isReadonly"
                @restore="restoreDerivedValue"
              />
            </template>
          </el-table-column>
          <el-table-column label="期初AJE" width="120" align="right">
            <template #default="{ row }">
              <WpAmountInput
                v-if="row.isEditable && !isReadonly"
                :model-value="row.priorAje"
                @update:model-value="(v: number) => updateCell(row.rowKey, 'prior-aje', v || 0)"
              />
              <span v-else v-html="fmtAmount(row.priorAje)" />
              <D1CellOverrideBadge
                :row="row"
                field="prior-aje"
                :readonly="isReadonly"
                @restore="restoreDerivedValue"
              />
            </template>
          </el-table-column>
          <el-table-column label="期初RJE" width="120" align="right">
            <template #default="{ row }">
              <WpAmountInput
                v-if="row.isEditable && !isReadonly"
                :model-value="row.priorRje"
                @update:model-value="(v: number) => updateCell(row.rowKey, 'prior-rje', v || 0)"
              />
              <span v-else v-html="fmtAmount(row.priorRje)" />
              <D1CellOverrideBadge
                :row="row"
                field="prior-rje"
                :readonly="isReadonly"
                @restore="restoreDerivedValue"
              />
            </template>
          </el-table-column>
          <el-table-column label="期初审定" width="110" align="right">
            <template #default="{ row }">
              <span style="font-weight: 600" v-html="fmtAmount(row.priorAudited)" />
            </template>
          </el-table-column>

          <!-- 期末 -->
          <el-table-column label="期末未审" width="130" align="right">
            <template #default="{ row }">
              <WpAmountInput
                v-if="row.isEditable && !isReadonly && !followsDetail(row, 'current-unadj')"
                :model-value="row.currentUnadjusted"
                @update:model-value="(v: number) => updateCell(row.rowKey, 'current-unadj', v || 0)"
              />
              <el-tooltip v-else-if="row.isFromCrossSheet" :content="getCrossSheetTooltip(row)" placement="top">
                <span :class="getCellClass(row, 'currentUnadjusted')" v-html="fmtAmount(row.currentUnadjusted)" />
              </el-tooltip>
              <span v-else v-html="fmtAmount(row.currentUnadjusted)" />
              <D1CellFollowBadge :row="row" field="current-unadj" />
              <D1CellOverrideBadge
                :row="row"
                field="current-unadj"
                :readonly="isReadonly"
                @restore="restoreDerivedValue"
              />
            </template>
          </el-table-column>
          <el-table-column label="期末AJE" width="120" align="right">
            <template #default="{ row }">
              <WpAmountInput
                v-if="row.isEditable && !isReadonly"
                :model-value="row.currentAje"
                @update:model-value="(v: number) => updateCell(row.rowKey, 'current-aje', v || 0)"
              />
              <span v-else v-html="fmtAmount(row.currentAje)" />
              <D1CellOverrideBadge
                :row="row"
                field="current-aje"
                :readonly="isReadonly"
                @restore="restoreDerivedValue"
              />
            </template>
          </el-table-column>
          <el-table-column label="期末RJE" width="120" align="right">
            <template #default="{ row }">
              <WpAmountInput
                v-if="row.isEditable && !isReadonly"
                :model-value="row.currentRje"
                @update:model-value="(v: number) => updateCell(row.rowKey, 'current-rje', v || 0)"
              />
              <span v-else v-html="fmtAmount(row.currentRje)" />
              <D1CellOverrideBadge
                :row="row"
                field="current-rje"
                :readonly="isReadonly"
                @restore="restoreDerivedValue"
              />
            </template>
          </el-table-column>
          <el-table-column label="期末审定" width="110" align="right">
            <template #default="{ row }">
              <span style="font-weight: 600" v-html="fmtAmount(row.currentAudited)" />
            </template>
          </el-table-column>

          <!-- 变动 -->
          <el-table-column label="增减变动额" width="120" align="right">
            <template #default="{ row }">
              <span v-html="fmtAmount(row.change)" />
            </template>
          </el-table-column>
          <el-table-column label="增减比例" width="100" align="right">
            <template #default="{ row }">
              <span :class="{ 'rate-warning': isRateExceeding(row.changeRate) }">
                {{ fmtRate(row.changeRate) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="原因分析" min-width="140">
            <template #default="{ row }">
              <el-input
                v-if="row.isEditable && !isReadonly"
                :model-value="row.reasonAnalysis"
                size="small"
                @change="(v: string) => updateCell(row.rowKey, 'reason', v as any)"
              />
              <span v-else>{{ row.reasonAnalysis || '-' }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <!-- 试算平衡表 -->
      <div class="trial-balance-section">
        <h4 class="section-title">试算平衡表核对</h4>
        <!-- 取数溯源：源模板 E20=E18-E19 比的是「三、应收票据净值」→ TB 侧必须取净额。
             展示原值 − 坏账准备 = 净额，便于审计师追溯口径（四表库来源见下方科目）。 -->
        <div v-if="tbSeedProvenance?.hasProvision" class="tb-provenance">
          <el-tag size="small" type="info" effect="plain">取数口径：净额</el-tag>
          <span class="tb-provenance-text">
            原值 <span v-html="fmtAmount(tbSeedProvenance.gross)" />
            − 坏账准备 <span v-html="fmtAmount(tbSeedProvenance.provision)" />
            = <strong v-html="fmtAmount(tbSeedProvenance.net)" />
          </span>
        </div>
        <!-- 模板 R19/R20：期初 E19 / E20=E18-E19，期末 I19 / I20=I18-I19 -->
        <div
          v-for="tb in [
            { period: '期初', diff: trialBalanceDiffPrior, field: 'amount-prior' },
            { period: '期末', diff: trialBalanceDiff, field: 'amount' },
          ]"
          :key="tb.period"
          class="tb-period"
        >
          <div class="tb-row">
            <span class="tb-label">{{ tb.period }}试算平衡表数:</span>
            <!-- 🔴 可编辑金额只能用 WpAmountInput：el-input-number 的 :formatter 在
                 本平台 EP 版本下不存在（千分符从不生效），见平台级数值格式铁律 -->
            <WpAmountInput
              v-if="!isReadonly"
              :model-value="tb.diff.tbAmount"
              @update:model-value="(v: number) => updateCell('tb', tb.field, v || 0)"
            />
            <span v-else v-html="fmtAmount(tb.diff.tbAmount)" />
          </div>
          <div class="tb-row">
            <span class="tb-label">{{ tb.period }}审定数:</span>
            <span style="font-weight: 600" v-html="fmtAmount(tb.diff.auditedAmount)" />
          </div>
          <!-- 🔴 一致性判定必须走 matched（按分容差）：浮点噪声会让 diff 显示 0.00 却打红 -->
          <div class="tb-row" :class="{ 'diff-warning': !tb.diff.matched }">
            <span class="tb-label">差异:</span>
            <span v-html="fmtAmount(tb.diff.diff)" />
            <el-tag v-if="tb.diff.matched" type="success" size="small" style="margin-left:8px">✓ 一致</el-tag>
            <el-tag v-else type="danger" size="small" style="margin-left:8px">✗ 存在差异</el-tag>
          </div>
        </div>
      </div>

      <!-- 1.审计说明 -->
      <div class="audit-note-section">
        <h4 class="section-title">1.审计说明</h4>
        <p class="auto-description">{{ autoChangeDescription }}</p>
        <div class="note-area">
          <span class="red-label">主要原因（比例超过30%的）：</span>
          <div class="note-input-row">
            <el-input
              v-model="auditNote"
              type="textarea"
              :rows="3"
              :disabled="isReadonly"
              placeholder="请输入审计说明..."
              @change="saveAuditNote(auditNote)"
            />
            <div class="note-actions">
              <el-button size="small" :loading="aiNoteLoading" :disabled="isReadonly" @click="handleAiNote">🤖AI</el-button>
              <GtReviewTrigger :section-id="D1_ADJ_REVIEW_SECTION.auditNote" />
            </div>
          </div>
        </div>
      </div>

      <!-- 2.审计结论 -->
      <div class="audit-conclusion-section">
        <h4 class="section-title">2.审计结论</h4>
        <div class="note-input-row">
          <el-input
            v-model="auditConclusion"
            type="textarea"
            :rows="3"
            :disabled="isReadonly"
            placeholder="请输入审计结论..."
            @change="saveAuditConclusion(auditConclusion)"
          />
          <div class="note-actions">
            <el-button size="small" :loading="aiConclusionLoading" :disabled="isReadonly" @click="handleAiConclusion">🤖AI</el-button>
            <GtReviewTrigger :section-id="D1_ADJ_REVIEW_SECTION.auditConclusion" />
          </div>
        </div>
      </div>
    </template>

    <AdjudicationBringInDialog
      v-model="bringInVisible"
      :matches="adjPull.matches.value"
      :row-options="bringInRowOptions"
      subject-label="1121 应收票据"
      :loading="adjPull.loading.value"
      @apply="onBringInApply"
    />
  </div>
</template>

<style scoped>
.d1-tab-adjudication {
  padding: 12px;
}

.tab-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tab-header h4 {
  margin: 0;
  font-size: 15px;
}

.section-block {
  margin-bottom: 20px;
}

.section-title {
  font-size: 14px;
  font-weight: 600;
  margin: 0 0 8px 0;
  color: #303133;
}

/* 小计行/净值行不可编辑样式 */
:deep(.el-table .is-summary td) {
  background-color: #f5f7fa !important;
  font-weight: 600;
}

/* 跨sheet自动取数单元格浅蓝色背景 */
.cross-sheet-cell {
  background-color: #ecf5ff;
  padding: 2px 4px;
  border-radius: 2px;
}

/* 变动率>30%红色高亮 */
.rate-warning {
  color: #f56c6c;
  font-weight: 600;
}

/* 负数红色括号 */
:deep(.negative-amount) {
  color: #f56c6c;
}

/* 试算平衡表 */
.trial-balance-section {
  margin: 20px 0;
  padding: 12px;
  background: #fafafa;
  border: 1px solid #ebeef5;
  border-radius: 4px;
}

.tb-provenance {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  padding: 6px 10px;
  border-left: 3px solid #e6a23c;
  background: #fdf6ec;
  font-size: 12px;
}

.tb-provenance-text {
  color: #606266;
  font-variant-numeric: tabular-nums;
}

.tb-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 6px 0;
  font-size: var(--wp-font-size, 13px);
}

.tb-label {
  width: 120px;
  color: #606266;
}

.diff-warning {
  color: #f56c6c;
  font-weight: 600;
}

/* 审计说明/结论 */
.audit-note-section,
.audit-conclusion-section {
  margin: 20px 0;
  padding: 12px;
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 4px;
}

.auto-description {
  font-size: var(--wp-font-size, 13px);
  color: #606266;
  margin: 0 0 8px 0;
}

.red-label {
  color: #f56c6c;
  font-weight: 600;
  font-size: var(--wp-font-size, 13px);
}

.note-area {
  margin-top: 8px;
}

.note-input-row {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  margin-top: 6px;
}

.note-input-row .el-textarea {
  flex: 1;
}

.note-actions {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

</style>
