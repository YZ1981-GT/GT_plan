<template>
<div class="d5-fair-value">
    <!-- 编制提示 -->
    <details class="guidance-details">
      <summary>📋 编制提示</summary>
      <div class="guidance-content">
        <p>1. 应收款项融资以公允价值计量（FVOCI），本表对出售模式的应收票据/账款按贴现法测算期末公允价值。</p>
        <p>2. 贴现公式：贴现利息 = 票面金额 × 市场贴现利率 × 剩余天数 ÷ 365；公允价值 = 票面金额 − 贴现利息。灰底列为自动计算列，不可手工编辑。</p>
        <p>3. 可设置全表默认贴现利率，并逐行覆盖；市场贴现利率的选取依据应在审计说明中评价其合理性。</p>
        <p>4. 公允价值层次（第二/第三层次）判定依据需披露；本表贴现利息合计即 D5-1 审定表「减：其他综合收益-公允价值变动」的期末未审数，没列入本表的明细按账面计量。</p>
      </div>
    </details>

    <!-- 审计目标 -->
    <el-alert
      type="info"
      :closable="false"
      title="审计目标：评价应收款项融资公允价值测算所采用市场贴现利率的合理性与公允价值层次判定的恰当性，确认公允价值及其变动（OCI）计量准确。"
      class="objective-alert"
    />

    <!-- 方法论上下文 -->
    <details class="amber-context">
      <summary>📖 方法论上下文：CAS22 FVOCI 公允价值计量</summary>
      <div class="amber-content">
        <p><strong>FVOCI 分类条件（CAS22第18条）：</strong>金融资产同时满足：①合同现金流量特征仅为对本金和以未偿付本金金额为基础的利息的支付（SPPI测试）；②管理金融资产的业务模式为既以收取合同现金流量为目标又以出售金融资产为目标（出售模式）。</p>
        <p><strong>贴现法估值依据：</strong>采用市场贴现利率对票面金额进行贴现，计算公允价值。贴现利息 = 票面金额 × 市场贴现利率 × 剩余天数 ÷ 365；公允价值 = 票面金额 − 贴现利息。利率选取应基于可观察市场数据。</p>
        <p><strong>公允价值层次判定：</strong>第二层次 — 使用可观察市场数据（如银行间市场贴现利率、同业报价）；第三层次 — 使用不可观察输入值（如内部模型估计）。层次判定应在附注中披露。</p>
      </div>
    </details>

    <!-- OCI差异提示 -->
    <el-alert
      v-if="ociDiffMessage"
      type="warning"
      :title="ociDiffMessage"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
    />

    <!-- 贴现利率合理性预警 -->
    <el-alert
      v-if="rateReasonabilityWarnings.length > 0"
      type="warning"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
    >
      <template #title>
        贴现利率异常：{{ rateReasonabilityWarnings.length }}笔偏离加权平均利率超200bp
      </template>
      <div v-for="w in rateReasonabilityWarnings" :key="w.rowId" style="font-size:12px">
        {{ w.itemName }}：利率{{ (w.rate * 100).toFixed(2) }}%，偏离{{ (w.deviation * 100).toFixed(0) }}bp
      </div>
    </el-alert>

    <!-- 到期日预警 -->
    <el-alert
      v-if="maturityWarnings.overdue.length > 0"
      type="error"
      :closable="false"
      show-icon
      style="margin-bottom: 8px"
    >
      <template #title>
        已逾期未兑付：{{ maturityWarnings.overdue.length }}笔，金额{{ fmtAmount(maturityWarnings.overdueTotal) }}
      </template>
      <span style="font-size:12px">逾期票据信用风险显著增加，应评估ECL阶段升级(阶段二/三)</span>
    </el-alert>
    <el-alert
      v-if="maturityWarnings.nearMaturity.length > 0"
      type="warning"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
    >
      即将到期(30天内)：{{ maturityWarnings.nearMaturity.length }}笔，金额{{ fmtAmount(maturityWarnings.nearMaturityTotal) }}
    </el-alert>

    <!-- 工具栏 -->
    <div class="tab-toolbar">
      <div class="toolbar-left">
        <el-button size="small" type="primary" :disabled="isReadonly" @click="addRow">+ 添加测算行</el-button>
        <el-button size="small" plain :disabled="isReadonly" @click="importFromDetail">从明细表带入</el-button>
        <div class="default-rate-config">
          <span class="rate-label">全表默认贴现利率：</span>
          <el-input-number
            :model-value="defaultDiscountRate"
            :min="0"
            :max="1"
            :step="0.001"
            :precision="4"
            :controls="false"
            size="small"
            style="width: 100px"
            :disabled="isReadonly"
            @change="(val: number | undefined) => setDefaultRate(val ?? 0)"
          />
          <span class="rate-pct">{{ ((defaultDiscountRate ?? 0) * 100).toFixed(2) }}%</span>
        </div>
      </div>
      <div class="toolbar-right">
        <el-dropdown size="small" trigger="click" :disabled="isReadonly">
          <el-button size="small">导入导出 ▾</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item @click="exportTemplate">导出模板</el-dropdown-item>
              <el-dropdown-item @click="exportData">导出数据</el-dropdown-item>
              <el-dropdown-item>
                <el-upload
                  :show-file-list="false"
                  accept=".xlsx"
                  :auto-upload="false"
                  :disabled="isReadonly || importing"
                  @change="(f: any) => onImportFile(f.raw || f)"
                >
                  <span>导入数据</span>
                </el-upload>
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <span class="chip-wrap"><GtIndexChip value="wp:D5-1" :context-project-id="projectId" /></span>
        <el-tag size="small" type="info">共 {{ rows.length }} 行</el-tag>
      </div>
    </div>

    <!-- 到期预警统计 -->
    <div v-if="showMaturityStats" class="maturity-stats">
      <div class="stat-card stat-expired">
        <div class="stat-value">{{ maturityStats.expired.count }}</div>
        <div class="stat-label">已逾期</div>
        <div class="stat-amount">{{ fmtAmount(maturityStats.expired.amount) }}</div>
      </div>
      <div class="stat-card stat-near">
        <div class="stat-value">{{ maturityStats.nearExpiry.count }}</div>
        <div class="stat-label">30天内到期</div>
        <div class="stat-amount">{{ fmtAmount(maturityStats.nearExpiry.amount) }}</div>
      </div>
      <div class="stat-card stat-normal">
        <div class="stat-value">{{ maturityStats.normal.count }}</div>
        <div class="stat-label">正常</div>
        <div class="stat-amount">{{ fmtAmount(maturityStats.normal.amount) }}</div>
      </div>
    </div>

    <!-- 公允价值测算表 -->
    <el-table
      :data="rows"
      size="small"
      border
      stripe
      style="width: 100%"
      @cell-contextmenu="onCellContextMenu"
    >
      <!-- A: 类别 -->
      <el-table-column label="类别" width="100">
        <template #default="{ row }">
          <el-select
            v-if="!isReadonly"
            :model-value="row.category"
            size="small"
            placeholder="类别"
            @change="(val: string) => updateCell(row.rowId, 'category', val)"
          >
            <el-option label="应收票据" value="应收票据" />
            <el-option label="应收账款" value="应收账款" />
          </el-select>
          <span v-else>{{ row.category }}</span>
        </template>
      </el-table-column>

      <!-- B: 明细项目 -->
      <el-table-column label="明细项目" width="120">
        <template #default="{ row }">
          <el-input
            v-if="!isReadonly"
            :model-value="row.itemName"
            size="small"
            @change="(val: string) => updateCell(row.rowId, 'itemName', val)"
          />
          <span v-else>{{ row.itemName }}</span>
        </template>
      </el-table-column>

      <!-- C: 票据号 -->
      <el-table-column label="票据号" width="130">
        <template #default="{ row }">
          <el-input
            v-if="!isReadonly"
            :model-value="row.billNo"
            size="small"
            @change="(val: string) => updateCell(row.rowId, 'billNo', val)"
          />
          <span v-else>{{ row.billNo }}</span>
        </template>
      </el-table-column>

      <!-- D: 票面金额 -->
      <el-table-column label="票面金额" width="120" align="right">
        <template #default="{ row }">
          <WpAmountInput
            v-if="!isReadonly"
            :model-value="row.faceValue"
            size="small"
            style="width:100%"
            @change="(val: number) => updateCell(row.rowId, 'faceValue', val ?? 0)"
          />
          <span v-else>{{ fmtAmount(row.faceValue) }}</span>
        </template>
      </el-table-column>

      <!-- E: 计量日 -->
      <el-table-column label="计量日" width="130">
        <template #default="{ row }">
          <el-date-picker
            v-if="!isReadonly"
            :model-value="row.measurementDate"
            type="date"
            size="small"
            value-format="YYYY-MM-DD"
            style="width:100%"
            @update:model-value="(val: string) => updateCell(row.rowId, 'measurementDate', val || '')"
          />
          <span v-else>{{ row.measurementDate }}</span>
        </template>
      </el-table-column>

      <!-- F: 到期日 -->
      <el-table-column label="到期日" width="130">
        <template #default="{ row }">
          <el-date-picker
            v-if="!isReadonly"
            :model-value="row.maturityDate"
            type="date"
            size="small"
            value-format="YYYY-MM-DD"
            style="width:100%"
            @update:model-value="(val: string) => updateCell(row.rowId, 'maturityDate', val || '')"
          />
          <span v-else>{{ row.maturityDate }}</span>
        </template>
      </el-table-column>

      <!-- G: 剩余天数 (自动) -->
      <el-table-column label="剩余天数" width="90" align="right" class-name="auto-calc-col">
        <template #default="{ row }">
          <span :class="{ 'warning-cell': row.remainingDays <= 0 && row.maturityDate }">
            {{ row.remainingDays }}
          </span>
        </template>
      </el-table-column>

      <!-- H: 市场贴现利率 -->
      <el-table-column label="贴现利率" width="100" align="right">
        <template #default="{ row }">
          <el-input-number
            v-if="!isReadonly"
            :model-value="row.discountRate"
            :min="0"
            :max="1"
            :step="0.001"
            :precision="4"
            :controls="false"
            size="small"
            style="width:100%"
            @change="(val: number | undefined) => updateCell(row.rowId, 'discountRate', val ?? 0)"
          />
          <span v-else>{{ (row.discountRate * 100).toFixed(2) }}%</span>
        </template>
      </el-table-column>

      <!-- I: 贴现利息 (自动) -->
      <el-table-column label="贴现利息" width="110" align="right" class-name="auto-calc-col">
        <template #default="{ row }">
          <span class="auto-calc">{{ fmtAmount(row.discountInterest) }}</span>
        </template>
      </el-table-column>

      <!-- J: 贴现金额 (自动) -->
      <el-table-column label="贴现金额" width="110" align="right" class-name="auto-calc-col">
        <template #default="{ row }">
          <span class="auto-calc">{{ fmtAmount(row.discountAmount) }}</span>
        </template>
      </el-table-column>

      <!-- K: 公允价值 (自动) -->
      <el-table-column label="公允价值" width="110" align="right" class-name="auto-calc-col">
        <template #default="{ row }">
          <span class="auto-calc">{{ fmtAmount(row.fairValue) }}</span>
        </template>
      </el-table-column>

      <!-- L: 公允价值层次 -->
      <el-table-column label="层次" width="110">
        <template #default="{ row }">
          <el-tooltip :content="FV_HIERARCHY_TOOLTIP" placement="top">
            <el-select
              v-if="!isReadonly"
              :model-value="row.fvHierarchy"
              size="small"
              placeholder="层次"
              @change="(val: string) => updateCell(row.rowId, 'fvHierarchy', val)"
            >
              <el-option label="第二层次" value="第二层次" />
              <el-option label="第三层次" value="第三层次" />
            </el-select>
            <span v-else>
              {{ row.fvHierarchy }}
              <el-tag v-if="row.fvHierarchy" size="small" type="info" effect="plain">附注</el-tag>
            </span>
          </el-tooltip>
        </template>
      </el-table-column>

      <!-- M: 备注 -->
      <el-table-column label="备注" min-width="100">
        <template #default="{ row }">
          <el-input
            v-if="!isReadonly"
            :model-value="row.remark"
            size="small"
            @change="(val: string) => updateCell(row.rowId, 'remark', val)"
          />
          <span v-else>{{ row.remark }}</span>
        </template>
      </el-table-column>

      <!-- 操作列 -->
      <el-table-column label="操作" width="60" align="center" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="!isReadonly"
            type="danger"
            text
            size="small"
            @click="removeRow(row.rowId)"
          >
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 合计行 -->
    <div class="total-row">
      <span>票面合计：{{ fmtAmount(totalRow.faceValue) }}</span>
      <span>贴现利息合计：{{ fmtAmount(totalRow.discountInterest) }}</span>
      <span class="fv-total">公允价值合计：{{ fmtAmount(totalRow.fairValue) }}</span>
    </div>

    <!-- 审计意见区（卡片式） -->
    <el-card class="opinion-card" shadow="never">
      <template #header>
        <div class="opinion-header">
          <span class="opinion-title">审计说明与结论</span>
          <div class="opinion-chips">
            <GtIndexChip value="wp:D5-1" :context-project-id="projectId" />
          </div>
        </div>
      </template>

      <!-- 利率参考 -->
      <details class="guidance-details" style="margin-bottom: 16px">
        <summary>📊 利率参考（评价贴现利率合理性）</summary>
        <div class="rate-reference-grid">
          <div class="rate-item">
            <span class="rate-item-label">央行LPR(1Y)</span>
            <el-input-number
              v-model="rateRefs.lpr1y"
              :precision="4"
              :step="0.001"
              :min="0"
              :max="1"
              :controls="false"
              size="small"
              :disabled="isReadonly"
              style="width: 100px"
            />
            <span class="rate-item-pct">{{ ((rateRefs.lpr1y || 0) * 100).toFixed(2) }}%</span>
          </div>
          <div class="rate-item">
            <span class="rate-item-label">SHIBOR(3M)</span>
            <el-input-number
              v-model="rateRefs.shibor3m"
              :precision="4"
              :step="0.001"
              :min="0"
              :max="1"
              :controls="false"
              size="small"
              :disabled="isReadonly"
              style="width: 100px"
            />
            <span class="rate-item-pct">{{ ((rateRefs.shibor3m || 0) * 100).toFixed(2) }}%</span>
          </div>
          <div class="rate-item">
            <span class="rate-item-label">同业贴现率</span>
            <el-input-number
              v-model="rateRefs.interbank"
              :precision="4"
              :step="0.001"
              :min="0"
              :max="1"
              :controls="false"
              size="small"
              :disabled="isReadonly"
              style="width: 100px"
            />
            <span class="rate-item-pct">{{ ((rateRefs.interbank || 0) * 100).toFixed(2) }}%</span>
          </div>
          <div class="rate-item">
            <span class="rate-item-label">城商行贴现率</span>
            <el-input-number
              v-model="rateRefs.cityBank"
              :precision="4"
              :step="0.001"
              :min="0"
              :max="1"
              :controls="false"
              size="small"
              :disabled="isReadonly"
              style="width: 100px"
            />
            <span class="rate-item-pct">{{ ((rateRefs.cityBank || 0) * 100).toFixed(2) }}%</span>
          </div>
          <div class="rate-item">
            <span class="rate-item-label">国股银票贴现率</span>
            <el-input-number
              v-model="rateRefs.nationalBill"
              :precision="4"
              :step="0.001"
              :min="0"
              :max="1"
              :controls="false"
              size="small"
              :disabled="isReadonly"
              style="width: 100px"
            />
            <span class="rate-item-pct">{{ ((rateRefs.nationalBill || 0) * 100).toFixed(2) }}%</span>
          </div>
          <div class="rate-item">
            <span class="rate-item-label">被审计单位采用率</span>
            <el-input-number
              v-model="rateRefs.entityRate"
              :precision="4"
              :step="0.001"
              :min="0"
              :max="1"
              :controls="false"
              size="small"
              :disabled="isReadonly"
              style="width: 100px"
            />
            <span class="rate-item-pct">{{ ((rateRefs.entityRate || 0) * 100).toFixed(2) }}%</span>
          </div>
        </div>
      </details>

      <div class="opinion-section">
        <div class="opinion-section-header">
          <span class="opinion-section-label">1. 审计说明（评价贴现利率合理性 + 层次判定依据）</span>
          <div class="opinion-actions">
            <el-tooltip :content="aiTip" placement="top">
              <el-button size="small" type="primary" plain :loading="aiLoading"
                :disabled="isReadonly || !aiAvailable" @click="genFairValueNote">🤖 AI辅助</el-button>
            </el-tooltip>
            <el-button size="small" @click="openReviewDialog('D5-4-note')">💬</el-button>
          </div>
        </div>
        <el-input
          v-model="auditNotes.explanation"
          type="textarea"
          :autosize="{ minRows: 4, maxRows: 8 }"
          :disabled="isReadonly"
          placeholder="评价市场贴现利率选取依据的合理性，说明公允价值层次判定依据..."
        />
      </div>

      <div class="opinion-section">
        <div class="opinion-section-header">
          <span class="opinion-section-label">2. 审计结论</span>
          <div class="opinion-actions">
            <el-button size="small" @click="openReviewDialog('D5-4-conclusion')">💬</el-button>
          </div>
        </div>
        <el-input
          v-model="auditNotes.conclusion"
          type="textarea"
          :autosize="{ minRows: 3, maxRows: 7 }"
          :disabled="isReadonly"
          placeholder="对公允价值测算结果的总结性结论..."
        />
      </div>
    </el-card>
</div>
</template>

<script setup lang="ts">
import WpAmountInput from '../shared/WpAmountInput.vue'
/**
 * D5TabFairValue.vue — D5-4 公允价值测算
 *
 * el-table 13列，自动计算列灰底（G/I/J/K）
 * 贴现公式：票面 × 利率 × 天数 / 365（与 useD5FormulaEngine.calcDiscountInterest 同口径）
 * 全表默认利率 + 逐行可覆盖
 * OCI差异提示（黄色el-alert）
 *
 * Task: 15.1
 * Requirements: 6.1-6.10, 10.7
 */
import { ref, computed, inject, toRef, watch, type Ref } from 'vue'
import { useD5FairValue, FV_HIERARCHY_TOOLTIP } from '../composables/useD5FairValue'
import type { ChecklistResponse } from '../composables/useD5FormData'
import { useD5ImportExport } from '../composables/useD5ImportExport'
import { useD5AiGenerate } from '../composables/useD5AiGenerate'

// @ts-ignore
import GtIndexChip from '../GtIndexChip.vue'

// ─── Props ───────────────────────────────────────────────────────────────────

const props = defineProps<{
  wpId: string
  projectId: string
  isReadonly: boolean
  allResponses: Map<string, ChecklistResponse>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  periodEnd: string
  defaultDiscountRate: number
}>()

const allResponsesRef = toRef(props, 'allResponses') as unknown as Ref<Map<string, ChecklistResponse>>

// ─── Inject ──────────────────────────────────────────────────────────────────

const openReviewDialog = inject<(sectionId: string) => void>('openReviewDialog', () => {})
const reloadWorkpaperData = inject<(() => Promise<void>) | null>('reloadWorkpaperData', null)

const wpIdRef = computed(() => props.wpId) as unknown as Ref<string>
const { importing, exportTemplate, exportData, importData } = useD5ImportExport({
  wpId: wpIdRef,
  sheetCode: 'D5-4',
  onImported: () => reloadWorkpaperData?.() ?? Promise.resolve(),
})

async function onImportFile(file: File) {
  await importData(file)
}

// ─── Composable ──────────────────────────────────────────────────────────────

const {
  rows,
  totalRow,
  ociDiffMessage,
  addRow,
  removeRow,
  updateCell,
  setDefaultRate,
  auditNotes,
  rateReasonabilityWarnings,
  maturityWarnings,
  importFromDetail,
} = useD5FairValue({
  allResponses: allResponsesRef,
  wpId: computed(() => props.wpId) as unknown as Ref<string>,
  projectId: computed(() => props.projectId) as unknown as Ref<string>,
  saveImmediate: props.saveImmediate,
  debouncedSave: props.debouncedSave,
  isReadonly: computed(() => props.isReadonly) as unknown as Ref<boolean>,
  periodEnd: computed(() => props.periodEnd) as unknown as Ref<string>,
  defaultDiscountRate: computed(() => props.defaultDiscountRate) as unknown as Ref<number>,
})

const { generateAndConfirm, aiAvailable, loading: aiLoading } = useD5AiGenerate(toRef(props, 'wpId'))

const aiTip = computed(() => aiAvailable.value ? 'AI 辅助生成' : 'AI 服务暂不可用')

async function genFairValueNote() {
  if (props.isReadonly) return
  const text = await generateAndConfirm('fv-rate-analysis', auditNotes.value.explanation, {
    task: '公允价值测算审计说明（贴现利率合理性+层次判定）',
    rowCount: rows.value.length,
    ociDiffMessage: ociDiffMessage.value || '',
  }, 'AI · 公允价值说明')
  if (text) auditNotes.value.explanation = text
}

// ─── Rate References ─────────────────────────────────────────────────────────

interface RateRefs {
  lpr1y: number
  shibor3m: number
  interbank: number
  cityBank: number
  nationalBill: number
  entityRate: number
}

const rateRefs = ref<RateRefs>({
  lpr1y: 0, shibor3m: 0, interbank: 0, cityBank: 0, nationalBill: 0, entityRate: 0,
})

// Load from allResponses
watch(
  () => allResponsesRef.value.get('D5-4-rate-references')?.remark,
  (val) => {
    if (val) {
      try {
        const parsed = JSON.parse(val)
        if (parsed && typeof parsed === 'object') {
          rateRefs.value = { ...rateRefs.value, ...parsed }
        }
      } catch { /* ignore */ }
    }
  },
  { immediate: true },
)

// Save on change
watch(
  rateRefs,
  (val) => {
    props.debouncedSave('D5-4-rate-references', { remark: JSON.stringify(val) })
  },
  { deep: true },
)

// ─── 到期预警统计 ─────────────────────────────────────────────────────────────

const maturityStats = computed(() => {
  const dataRows = rows.value.filter(r => r.maturityDate)
  const expired = dataRows.filter(r => r.remainingDays <= 0)
  const nearExpiry = dataRows.filter(r => r.remainingDays > 0 && r.remainingDays <= 30)
  const normal = dataRows.filter(r => r.remainingDays > 30)
  return {
    expired: { count: expired.length, amount: expired.reduce((s, r) => s + (r.faceValue || 0), 0) },
    nearExpiry: { count: nearExpiry.length, amount: nearExpiry.reduce((s, r) => s + (r.faceValue || 0), 0) },
    normal: { count: normal.length, amount: normal.reduce((s, r) => s + (r.faceValue || 0), 0) },
  }
})

const showMaturityStats = computed(() => rows.value.some(r => r.maturityDate))

// ─── Formatting Helpers ──────────────────────────────────────────────────────

function fmtAmount(val: number | null | undefined): string {
  if (val == null || val === 0) return '-'
  if (val < 0) return `(${Math.abs(val).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })})`
  return val.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function onCellContextMenu(row: any, _col: any, _cell: any, event: MouseEvent) {
  event.preventDefault()
  // 贴现利率列右键复核入口
  openReviewDialog('D5-4-discount-rate')
}
</script>

<style scoped>
.d5-fair-value {
  padding: 12px;
}
.d5-fair-value :deep(.el-table) {
  --el-table-font-size: var(--wp-font-size, 13px);
  font-size: var(--wp-font-size, 13px);
}
.d5-fair-value :deep(.el-table .cell) {
  font-size: var(--wp-font-size, 13px) !important;
}

/* 编制提示 */
.guidance-details {
  margin-bottom: 12px;
  border-left: 3px solid #409eff;
  background: #ecf5ff;
  border-radius: 4px;
  padding: 8px 12px;
}
.guidance-details summary {
  cursor: pointer;
  font-weight: 500;
  color: #409eff;
}
.guidance-content {
  margin-top: 8px;
  font-size: var(--wp-font-size, 13px);
  color: #606266;
  line-height: 1.6;
}
.guidance-content p {
  margin: 2px 0;
}
.objective-alert {
  margin-bottom: 12px;
}

/* 工具栏 */
.tab-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  flex-wrap: wrap;
  gap: 8px;
}
.toolbar-left {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}
.toolbar-right {
  display: flex;
  gap: 6px;
  align-items: center;
}
.chip-wrap { display: inline-flex; align-items: center; }

.default-rate-config {
  display: flex;
  align-items: center;
  gap: 6px;
}
.rate-label {
  font-size: var(--wp-font-size, 13px);
  color: #606266;
}
.rate-pct {
  font-size: 12px;
  color: #909399;
}

/* 自动计算列灰底 */
:deep(.auto-calc-col) {
  background-color: #f5f7fa !important;
}
.auto-calc {
  background: #f5f7fa;
  padding: 2px 6px;
  border-radius: 2px;
  color: #909399;
}
.warning-cell {
  color: #f56c6c;
  font-weight: 600;
}

.total-row {
  display: flex;
  gap: 24px;
  padding: 10px 12px;
  background: #f5f7fa;
  border-radius: 4px;
  margin: 12px 0;
  font-size: var(--wp-font-size, 13px);
  font-weight: 600;
}
.fv-total {
  color: #409eff;
}

/* 审计意见卡片 */
.opinion-card {
  margin-top: 16px;
  border-radius: 8px;
}
.opinion-card :deep(.el-card__header) {
  padding: 12px 16px;
  background: #fafafa;
  border-bottom: 1px solid #ebeef5;
}
.opinion-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.opinion-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}
.opinion-chips {
  display: flex;
  gap: 6px;
}
.opinion-section {
  margin-bottom: 16px;
}
.opinion-section:last-child {
  margin-bottom: 0;
}
.opinion-section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.opinion-section-label {
  font-size: 14px;
  font-weight: 500;
  color: #303133;
}
.opinion-actions {
  display: flex;
  gap: 6px;
}
/* 利率参考 grid */
.rate-reference-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 24px;
  margin-top: 8px;
}
.rate-item {
  display: flex;
  align-items: center;
  gap: 8px;
}
.rate-item-label {
  font-size: 12px;
  color: #606266;
  min-width: 100px;
}
.rate-item-pct {
  font-size: 12px;
  color: #909399;
}
/* 到期预警统计 */
.maturity-stats {
  display: flex;
  gap: 16px;
  margin-bottom: 12px;
}
.stat-card {
  flex: 1;
  padding: 12px 16px;
  border-radius: 6px;
  border: 1px solid #ebeef5;
  text-align: center;
}
.stat-expired { border-left: 3px solid #f56c6c; background: #fef0f0; }
.stat-near { border-left: 3px solid #e6a23c; background: #fdf6ec; }
.stat-normal { border-left: 3px solid #67c23a; background: #f0f9eb; }
.stat-value { font-size: 20px; font-weight: 700; color: #303133; }
.stat-label { font-size: 12px; color: #909399; margin: 4px 0; }
.stat-amount { font-size: 12px; color: #606266; }

/* 方法论琥珀块 */
.amber-context {
  margin-bottom: 12px;
  border-left: 3px solid #e6a23c;
  background: #fdf6ec;
  border-radius: 4px;
  padding: 8px 12px;
}
.amber-context summary {
  cursor: pointer;
  font-weight: 500;
  color: #e6a23c;
}
.amber-content {
  margin-top: 8px;
  font-size: var(--wp-font-size, 13px);
  color: #606266;
  line-height: 1.7;
}
.amber-content p {
  margin: 4px 0;
}
</style>
