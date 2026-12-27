<template>
<div class="d7-analysis">
    <!-- 编制提示 -->
    <details class="guidance-details">
      <summary>📋 编制提示</summary>
      <div class="guidance-content">
        <p>1. 本表对合同负债（科目2205）本期借贷方发生额构成及期末债务人集中度进行分析性复核，依据 CAS14 收入准则。</p>
        <p>2. 借方发生额通常对应履约义务完成后结转至主营业务收入；贷方发生额对应本期新增预收/收取的合同对价。</p>
        <p>3. 借方/贷方发生额合计应与试算平衡表对应科目发生额核对一致（差异应为0）。</p>
        <p>4. 前十大债务人集中度较高时应关注客户集中度风险，并结合 D7-2 明细表分析变动合理性。</p>
      </div>
    </details>

    <!-- 审计目标 -->
    <el-alert type="info" :closable="false" show-icon class="audit-objective">
      <template #title>
        <span class="ao-title">一、审计目标</span>
      </template>
      <template #default>
        <ol class="ao-list">
          <li>资产负债表中记录的合同负债是存在的，且已经记录在恰当的账户中；</li>
          <li>所有应当记录的合同负债均已记录，所有应当包括在财务报表中的相关披露均已包括；</li>
          <li>合同负债以恰当的金额包括在财务报表中，与之相关的计价或分摊调整已恰当记录，相关披露已得到恰当计量和描述。</li>
        </ol>
      </template>
    </el-alert>

    <!-- 工具栏 -->
    <div class="tab-toolbar">
      <div class="toolbar-left">
        <el-button v-if="!isReadonly" size="small" type="primary" @click="importFromLedger">从序时账导入</el-button>
      </div>
      <div class="toolbar-right">
        <el-dropdown size="small" trigger="click">
          <el-button size="small">导入导出 ▾</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item @click="exportTemplate">导出模板</el-dropdown-item>
              <el-dropdown-item @click="exportData">导出数据</el-dropdown-item>
              <el-dropdown-item>
                <el-upload :show-file-list="false" accept=".xlsx" :before-upload="onImportFile" :disabled="isReadonly">
                  <span>导入数据</span>
                </el-upload>
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <span class="chip-wrap"><GtIndexChip value="wp:D7-2" :context-project-id="projectId" /></span>
        <el-tag size="small" type="info">共 {{ debitRows.length + creditRows.length }} 行</el-tag>
      </div>
    </div>

    <!-- TB 勾稽校验 -->
    <el-alert v-if="tbCrossCheck" :type="tbCrossCheck.type" :title="tbCrossCheck.message" :closable="false" show-icon style="margin-bottom: 8px" />

    <!-- D7↔D4 收入确认勾稽 -->
    <div class="analysis-card reconcile-card">
      <h4 class="card-title">D7 合同负债减少 ↔ D4 收入确认勾稽</h4>
      <p class="reconcile-hint">CAS14：合同负债借方减少通常对应履约义务完成后确认的收入，两者应大体匹配（差异需说明退款/取消或直接收入确认等原因）。</p>
      <div class="reconcile-grid">
        <div class="reconcile-item">
          <span class="reconcile-label">D7 本期借方减少合计</span>
          <span class="reconcile-value">{{ fmtAmt(reconcileResult.d7DebitTotal) }}</span>
        </div>
        <div class="reconcile-item">
          <span class="reconcile-label">D4 收入审定数</span>
          <el-input-number
            v-if="!isReadonly"
            :model-value="reconcileResult.d4RevenueAudited"
            :controls="false"
            size="small"
            style="width:160px"
            @change="(v: number | undefined) => onSetD4Revenue(v ?? 0)"
          />
          <span v-else class="reconcile-value">{{ fmtAmt(reconcileResult.d4RevenueAudited) }}</span>
          <GtIndexChip value="wp:D4-1" :context-project-id="projectId" style="margin-left:6px" />
        </div>
        <div class="reconcile-item">
          <span class="reconcile-label">差异</span>
          <span class="reconcile-value" :class="{ 'diff-red': !reconcileResult.isConsistent }">{{ fmtAmt(reconcileResult.difference) }}</span>
          <el-tag v-if="reconcileResult.isConsistent" type="success" size="small">勾稽一致</el-tag>
          <el-tag v-else type="warning" size="small">存在差异</el-tag>
        </div>
      </div>
      <el-alert
        v-if="!reconcileResult.isConsistent && reconcileResult.warningMessage"
        type="warning"
        :closable="false"
        show-icon
        :title="reconcileResult.warningMessage"
        style="margin-top:8px"
      />
    </div>

    <!-- (一) 借方发生额分析 -->
    <div class="analysis-card">
      <h4 class="card-title">(一) 借方发生额分析</h4>
      <el-table :data="debitRows" size="small" border>
        <el-table-column label="对方科目/项目" min-width="180">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" :model-value="row.item" size="small" @change="(v: string) => updateDebitCell(row.rowId, 'item', v)" />
            <span v-else>{{ row.item }}</span>
          </template>
        </el-table-column>
        <el-table-column label="金额" width="140" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" :model-value="row.amount" size="small" style="width:100%" @change="(v: number) => updateDebitCell(row.rowId, 'amount', v ?? 0)" />
            <span v-else>{{ fmtAmt(row.amount) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="数据来源" width="140">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" :model-value="row.dataSource" size="small" @change="(v: string) => updateDebitCell(row.rowId, 'dataSource', v)" />
            <span v-else>{{ row.dataSource }}</span>
          </template>
        </el-table-column>
        <!-- 模板 D 列「备注」 -->
        <el-table-column label="备注" min-width="140">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" :model-value="row.remark" size="small" @change="(v: string) => updateDebitCell(row.rowId, 'remark', v)" />
            <span v-else>{{ row.remark }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="!isReadonly" label="操作" width="60" align="center">
          <template #default="{ row }">
            <el-button type="danger" text size="small" @click="removeDebitRow(row.rowId)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="card-footer">
        <el-button v-if="!isReadonly" size="small" @click="addDebitRow">添加行</el-button>
        <div class="diff-line">
          <span>TB借方合计：{{ fmtAmt(debitTotal) }}</span>
          <el-tag v-if="debitDiff === 0" type="success" size="small">核对一致</el-tag>
          <el-tag v-else type="danger" size="small">差异 {{ fmtAmt(debitDiff) }}</el-tag>
        </div>
      </div>
    </div>

    <!-- (三) 贷方发生额分析 -->
    <div class="analysis-card">
      <h4 class="card-title">(三) 贷方发生额分析</h4>
      <el-table :data="creditRows" size="small" border>
        <el-table-column label="对方科目/项目" min-width="180">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" :model-value="row.item" size="small" @change="(v: string) => updateCreditCell(row.rowId, 'item', v)" />
            <span v-else>{{ row.item }}</span>
          </template>
        </el-table-column>
        <el-table-column label="金额" width="140" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" :model-value="row.amount" size="small" style="width:100%" @change="(v: number) => updateCreditCell(row.rowId, 'amount', v ?? 0)" />
            <span v-else>{{ fmtAmt(row.amount) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="数据来源" width="140">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" :model-value="row.dataSource" size="small" @change="(v: string) => updateCreditCell(row.rowId, 'dataSource', v)" />
            <span v-else>{{ row.dataSource }}</span>
          </template>
        </el-table-column>
        <!-- 模板 D / E 列「与对方科目核对」「说明」 -->
        <el-table-column label="与对方科目核对" min-width="140">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" :model-value="row.counterCheck" size="small" @change="(v: string) => updateCreditCell(row.rowId, 'counterCheck', v)" />
            <span v-else>{{ row.counterCheck }}</span>
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="140">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" :model-value="row.remark" size="small" @change="(v: string) => updateCreditCell(row.rowId, 'remark', v)" />
            <span v-else>{{ row.remark }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="!isReadonly" label="操作" width="60" align="center">
          <template #default="{ row }">
            <el-button type="danger" text size="small" @click="removeCreditRow(row.rowId)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="card-footer">
        <el-button v-if="!isReadonly" size="small" @click="addCreditRow">添加行</el-button>
        <div class="diff-line">
          <span>TB贷方合计：{{ fmtAmt(creditTotal) }}</span>
          <el-tag v-if="creditDiff === 0" type="success" size="small">核对一致</el-tag>
          <el-tag v-else type="danger" size="small">差异 {{ fmtAmt(creditDiff) }}</el-tag>
        </div>
      </div>
    </div>

    <!-- (四) Top10 债务人 -->
    <div class="analysis-card">
      <h4 class="card-title">(四) 期末Top10债务人</h4>
      <el-alert
        v-if="isHighConcentration"
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom:8px"
      >
        前十大客户集中度较高（{{ (top10Concentration * 100).toFixed(1) }}%），请关注客户集中度风险
      </el-alert>
      <el-table :data="top10Rows" size="small" border>
        <el-table-column label="债务人名称" min-width="160">
          <template #default="{ row }">
            <span>{{ row.customerName }}</span>
            <GtIndexChip value="wp:D7-2" :context-project-id="projectId" style="margin-left:4px" />
          </template>
        </el-table-column>
        <el-table-column label="期末余额" width="120" align="right">
          <template #default="{ row }"><span>{{ fmtAmt(row.endBalance) }}</span></template>
        </el-table-column>
        <el-table-column label="期初余额" width="120" align="right">
          <template #default="{ row }"><span>{{ fmtAmt(row.priorBalance) }}</span></template>
        </el-table-column>
        <el-table-column label="变动金额" width="120" align="right">
          <template #default="{ row }"><span :class="{ 'diff-red': row.changeAmount !== 0 }">{{ fmtAmt(row.changeAmount) }}</span></template>
        </el-table-column>
        <el-table-column label="变动比例" width="90" align="center">
          <template #default="{ row }"><span :class="{ 'rate-exceed': isRateExceed(row.changeRate) }">{{ fmtPercent(row.changeRate) }}</span></template>
        </el-table-column>
        <el-table-column label="账龄" width="120">
          <template #default="{ row }"><span>{{ row.aging }}</span></template>
        </el-table-column>
        <el-table-column label="期后结转" width="110" align="right">
          <template #default="{ row }"><span>{{ fmtAmt(row.postTransfer) }}</span></template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 审计意见区（卡片式） -->
    <el-card class="opinion-card" shadow="never">
      <template #header>
        <div class="opinion-header">
          <span class="opinion-title">审计说明与结论</span>
          <div class="opinion-chips">
            <GtIndexChip value="wp:D7-2" :context-project-id="projectId" />
          </div>
        </div>
      </template>

      <div class="opinion-section">
        <div class="opinion-section-header">
          <span class="opinion-section-label">1. 审计说明</span>
          <div class="opinion-actions">
            <el-tooltip :content="aiTip" placement="top">
              <el-button size="small" type="primary" plain :loading="aiLoading"
                :disabled="isReadonly || !aiAvailable" @click="genAnalysisNote">🤖 AI辅助</el-button>
            </el-tooltip>
          </div>
        </div>
        <el-input
          v-model="auditNotes.explanation"
          type="textarea"
          :autosize="{ minRows: 3, maxRows: 8 }"
          :disabled="isReadonly"
          placeholder="对借贷方发生额构成及Top10客户的分析..."
        />
      </div>

      <div class="opinion-section">
        <div class="opinion-section-header">
          <span class="opinion-section-label">2. 审计结论</span>
          <div class="opinion-actions">
            <el-tooltip :content="aiTip" placement="top">
              <el-button size="small" type="primary" plain :loading="aiLoading"
                :disabled="isReadonly || !aiAvailable" @click="genAnalysisConclusion">🤖 AI辅助</el-button>
            </el-tooltip>
          </div>
        </div>
        <el-input
          v-model="auditNotes.conclusion"
          type="textarea"
          :autosize="{ minRows: 2, maxRows: 6 }"
          :disabled="isReadonly"
          placeholder="分析程序结论..."
        />
      </div>
    </el-card>
</div>
</template>

<script setup lang="ts">
import WpAmountInput from '../shared/WpAmountInput.vue'
/**
 * D7TabAnalysis.vue — 分析表 D7-4 (~350行)
 * 4区块卡片：借方+贷方+Top10+审计说明
 * Task: 19.1
 * Requirements: 9.1-9.10, 19.2, 20.1
 */
import { computed, inject, toRef, onBeforeUnmount, type Ref } from 'vue'
import { useD7Analysis } from '../composables/useD7Analysis'
import { useD7D4Reconcile } from '../composables/useD7D4Reconcile'
import { useD7ImportExport } from '../composables/useD7ImportExport'
import { useD7AiGenerate } from '../composables/useD7AiGenerate'
import { isChangeRateExceeding } from '../composables/useD7FormulaEngine'
import type { ChecklistResponse } from '../composables/useD7FormData'
import { useAuditContext } from '@/composables/useAuditContext'

// @ts-ignore
import GtIndexChip from '../GtIndexChip.vue'

const props = defineProps<{
  wpId: string
  projectId: string
  isReadonly: boolean
  allResponses: Map<string, ChecklistResponse>
  saveImmediate: (itemId: string, data: Partial<ChecklistResponse>) => Promise<void>
  debouncedSave: (itemId: string, data: Partial<ChecklistResponse>) => void
  crossSheet: any
}>()

const allResponsesRef = toRef(props, 'allResponses') as unknown as Ref<Map<string, ChecklistResponse>>
// 项目审计年度（「从序时账导入」用；原先取页面上没有写入方的 D7-4-audit-year ⇒ 恒提示未设年度）
const { year: auditYear } = useAuditContext()

const {
  debitRows, debitTotal, debitDiff,
  creditRows, creditTotal, creditDiff,
  top10Rows, top10Concentration, isHighConcentration,
  auditNotes,
  importFromLedger,
  addDebitRow, addCreditRow,
  removeDebitRow, removeCreditRow,
  updateDebitCell, updateCreditCell,
} = useD7Analysis({
  allResponses: allResponsesRef,
  wpId: computed(() => props.wpId) as unknown as Ref<string>,
  projectId: computed(() => props.projectId) as unknown as Ref<string>,
  saveImmediate: props.saveImmediate,
  debouncedSave: props.debouncedSave,
  auditYear,
})

// D7↔D4 收入确认勾稽
const { reconcileResult, setD4RevenueAudited, dispose: disposeReconcile } = useD7D4Reconcile({
  allResponses: allResponsesRef,
  projectId: computed(() => props.projectId) as unknown as Ref<string>,
})

function onSetD4Revenue(amount: number): void {
  setD4RevenueAudited(amount)
  // 持久化手工填入的 D4 收入审定数
  props.debouncedSave('D7-d4-revenue-audited', { remark: String(amount) })
}

onBeforeUnmount(() => {
  disposeReconcile()
})

const tbCrossCheck = computed<{ type: 'info' | 'success' | 'warning'; message: string } | null>(() => {
  const responses = allResponsesRef.value
  if (!responses || responses.size === 0) return null

  const tbDebitRaw = responses.get('D7-4-tb-debit-total')?.remark
  const tbCreditRaw = responses.get('D7-4-tb-credit-total')?.remark

  const tbDebit = parseFloat(tbDebitRaw || '') || 0
  const tbCredit = parseFloat(tbCreditRaw || '') || 0

  if (!tbDebitRaw && !tbCreditRaw) {
    return { type: 'info', message: '勾稽校验：试算平衡表2205科目发生额数据尚未加载' }
  }

  const debitDiffAmt = Math.abs(debitTotal.value - tbDebit)
  const creditDiffAmt = Math.abs(creditTotal.value - tbCredit)

  if (debitDiffAmt < 0.01 && creditDiffAmt < 0.01) {
    return { type: 'success', message: `勾稽校验通过：借方 ${fmtAmt(debitTotal.value)} = TB ${fmtAmt(tbDebit)}，贷方 ${fmtAmt(creditTotal.value)} = TB ${fmtAmt(tbCredit)}` }
  }

  const parts: string[] = []
  if (debitDiffAmt >= 0.01) parts.push(`借方差异 ${fmtAmt(debitTotal.value - tbDebit)}`)
  if (creditDiffAmt >= 0.01) parts.push(`贷方差异 ${fmtAmt(creditTotal.value - tbCredit)}`)
  return { type: 'warning', message: `勾稽校验：${parts.join('；')}` }
})

const reloadWorkpaperData = inject<(() => Promise<void>) | null>('reloadWorkpaperData', null)
const wpIdRef = computed(() => props.wpId) as unknown as Ref<string>
const { importing, exportTemplate, exportData, importData } = useD7ImportExport({
  wpId: wpIdRef,
  sheetCode: 'D7-4',
  onImported: () => reloadWorkpaperData?.() ?? Promise.resolve(),
})

async function onImportFile(file: File) {
  await importData(file)
  return false
}

const { generateAndConfirm, aiAvailable, loading: aiLoading } = useD7AiGenerate(toRef(props, 'wpId'))

const aiTip = computed(() => aiAvailable.value ? 'AI 辅助生成' : 'AI 服务暂不可用')

async function genAnalysisNote() {
  if (props.isReadonly) return
  const text = await generateAndConfirm('analysis-explanation', auditNotes.value.explanation, {
    task: '合同负债分析性复核说明',
    debitTotal: debitTotal.value,
    creditTotal: creditTotal.value,
    debitDiff: debitDiff.value,
    creditDiff: creditDiff.value,
    top10Concentration: top10Concentration.value,
    isHighConcentration: isHighConcentration.value,
  }, 'AI · 分析性复核说明')
  if (text) auditNotes.value.explanation = text
}

async function genAnalysisConclusion() {
  if (props.isReadonly) return
  const text = await generateAndConfirm('analysis-conclusion', auditNotes.value.conclusion, {
    task: '合同负债分析程序结论',
    debitDiff: debitDiff.value,
    creditDiff: creditDiff.value,
    top10Concentration: top10Concentration.value,
  }, 'AI · 分析程序结论')
  if (text) auditNotes.value.conclusion = text
}

function fmtAmt(val: number | null | undefined): string {
  if (val == null || val === 0) return '-'
  if (val < 0) return `(${Math.abs(val).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })})`
  return val.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function fmtPercent(rate: number | '' | 'N/A'): string {
  if (rate === '' || rate === 'N/A') return String(rate)
  return `${(rate * 100).toFixed(1)}%`
}

function isRateExceed(rate: number | '' | 'N/A'): boolean {
  return isChangeRateExceeding(rate, 0.3)
}
</script>

<style scoped>
.d7-analysis { padding: 12px; }
.d7-analysis :deep(.el-table) {
  --el-table-font-size: var(--wp-font-size, 13px);
  font-size: var(--wp-font-size, 13px);
}
.d7-analysis :deep(.el-table .cell) {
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
.guidance-content p { margin: 2px 0; }

/* 审计目标 */
.audit-objective { margin-bottom: 14px; }
.audit-objective :deep(.el-alert__content) { padding: 2px 0; }
.ao-title { font-weight: 600; }
.ao-list { padding-left: 18px; line-height: 1.55; font-size: 12px; margin: 4px 0 0; }
.ao-text { font-size: 12px; line-height: 1.5; margin-top: 2px; }

/* 工具栏 */
.tab-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.toolbar-left { display: flex; gap: 8px; align-items: center; }
.toolbar-right { display: flex; gap: 6px; align-items: center; }
.chip-wrap { display: inline-flex; align-items: center; }

.analysis-card { margin-bottom: 20px; padding: 16px; border: 1px solid #ebeef5; border-radius: 8px; }
.card-title { font-size: 14px; font-weight: 600; margin: 0 0 12px; color: #303133; }

.reconcile-card { background: #fcfdff; }
.reconcile-hint { font-size: 12px; color: #909399; margin: 0 0 12px; line-height: 1.5; }
.reconcile-grid { display: flex; gap: 32px; flex-wrap: wrap; align-items: center; }
.reconcile-item { display: flex; align-items: center; gap: 8px; }
.reconcile-label { font-size: var(--wp-font-size, 13px); color: #606266; }
.reconcile-value { font-size: var(--wp-font-size, 13px); font-weight: 600; color: #303133; }
.card-footer { display: flex; justify-content: space-between; align-items: center; margin-top: 8px; }
.diff-line { display: flex; gap: 12px; align-items: center; font-size: var(--wp-font-size, 13px); }
.diff-red { color: #f56c6c; font-weight: 600; }
.rate-exceed { color: #f56c6c; font-weight: 600; }

/* 审计意见卡片 */
.opinion-card { margin-top: 16px; border-radius: 8px; }
.opinion-card :deep(.el-card__header) {
  padding: 12px 16px;
  background: #fafafa;
  border-bottom: 1px solid #ebeef5;
}
.opinion-header { display: flex; align-items: center; justify-content: space-between; }
.opinion-title { font-size: 14px; font-weight: 600; color: #303133; }
.opinion-chips { display: flex; gap: 6px; }
.opinion-section { margin-bottom: 16px; }
.opinion-section:last-child { margin-bottom: 0; }
.opinion-section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.opinion-section-label { font-size: 14px; font-weight: 500; color: #303133; }
.opinion-actions { display: flex; gap: 6px; align-items: center; }
</style>
