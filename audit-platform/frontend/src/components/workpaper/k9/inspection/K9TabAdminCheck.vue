<!--
  K9TabAdminCheck.vue — K9-8 管理费用检查表（凭证级测试）

  致同源模板 K9-8：
    一、测试目标（发生/完整性准确性/截止）
    二、样本选取标准与规模（排除结转/薪酬计提/折旧摊销等）
    三、测试（凭证检查：费用明细/日期/凭证号/内容/对方科目/对方明细/借方金额/核对1-5/索引/异常/备注）
    四、审计说明（检查比例：仅"本期借方发生额"一行 — 损益科目特点）
    五、审计结论

  复用 useK1VoucherCheck。科目 6602 管理费用（借方/损益类/发生额）。
  参照 D4 收入底稿规格：引导区+方法论+样本选取+凭证表+检查比例+结论+列设置。
-->
<template>
  <div class="k9-admin-check">
    <div class="guide-banner">
      <div class="guide-step"><span class="gs-no">1</span>确认测试目标</div>
      <div class="guide-step"><span class="gs-no">2</span>样本选取（排除结转/计提）</div>
      <div class="guide-step"><span class="gs-no">3</span>抽凭凭证级测试</div>
      <div class="guide-step"><span class="gs-no">4</span>核对检查比例+结论</div>
    </div>

    <div class="section-head">
      <h3 class="sheet-title">K9-8 管理费用检查表</h3>
      <div class="head-actions">
        <el-popover placement="bottom-end" :width="260" trigger="click">
          <template #reference>
            <el-button size="small">⚙ 列设置</el-button>
          </template>
          <div class="col-prefs">
            <div class="col-prefs-title">显示/隐藏列</div>
            <el-checkbox v-for="col in columnDefs" :key="col.key" v-model="col.visible" size="small" @change="persistColumnPrefs">
              {{ col.label }}
            </el-checkbox>
            <el-divider style="margin:8px 0" />
            <el-button size="small" link @click="resetColumnPrefs">重置默认</el-button>
          </div>
        </el-popover>
        <el-button size="small" type="primary" link :loading="aiLoading" @click="handleAiGenerate">
          <el-icon><MagicStick /></el-icon> AI辅助
        </el-button>
        <el-button size="small" @click="handleReview">💬 复核</el-button>
      </div>
    </div>

    <!-- 一、测试目标 -->
    <el-alert type="info" :closable="false" class="audit-objective">
      <template #title><span class="ao-title">一、测试目标（认定）</span></template>
      <ol class="ao-list">
        <li><b>发生：</b>利润表中记录的管理费用已发生且与被审计单位有关；</li>
        <li><b>完整性与准确性：</b>所有应记录的管理费用均已记录，金额恰当；</li>
        <li><b>截止：</b>管理费用已记录于正确的会计期间。</li>
      </ol>
    </el-alert>

    <!-- 方法论（参照 D4 收入底稿风格） -->
    <div class="methodology-context">
      <p>管理费用（6602）为<strong>借方/损益类</strong>科目，取本期发生额（借方累计）。测试总体一般<strong>排除</strong>：结转损益、职工薪酬/折旧计提、无形资产及长期费用摊销、各项税费计提等凭证。检查要点：①原始凭证齐全（付款审批单/费用报销单/支出凭单/银行回单/合同）②记账凭证与原始凭证相符 ③账务处理正确 ④记录于恰当会计期间 ⑤费用分类正确。</p>
    </div>

    <!-- 二、样本选取 -->
    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header-row">
          <span class="card-title">二、样本选取标准与规模</span>
          <el-button v-if="!isReadonly" size="small" type="warning" plain @click="pullBookAmount">从 K9-1 带入发生额</el-button>
        </div>
      </template>
      <el-alert type="warning" :closable="false" style="margin-bottom:10px;font-size:12px" show-icon>
        <template #title>测试总体一般不包括：结转损益、职工薪酬/折旧计提、无形资产及长期费用摊销、各项税费计提等凭证</template>
      </el-alert>
      <div class="criteria-grid">
        <div class="cg-item">
          <label>测试总体（借方发生额）</label>
          <div class="cg-inline">
            <el-input-number v-model="criteria.populationDebitCount" :controls="false" :disabled="isReadonly" size="small" placeholder="笔数" class="num-sm" @change="persist" />
            <span class="cg-unit">笔</span>
            <el-input-number v-model="criteria.populationDebitAmount" :controls="false" :disabled="isReadonly" size="small" placeholder="金额" class="num-md" @change="persist" />
            <span class="cg-unit">元</span>
          </div>
        </div>
        <div class="cg-item cg-full">
          <label>特定样本</label>
          <el-input v-model="criteria.specificSample" :disabled="isReadonly" size="small"
            placeholder="大额（XX金额以上）、关联方交易、异常支出全部测试" @change="persist" />
        </div>
        <div class="cg-item">
          <label>抽样总体</label>
          <div class="cg-inline">
            <el-input-number v-model="criteria.samplingPopulationCount" :controls="false" :disabled="isReadonly" size="small" placeholder="笔数" class="num-sm" @change="persist" />
            <span class="cg-unit">笔</span>
            <el-input-number v-model="criteria.samplingPopulationAmount" :controls="false" :disabled="isReadonly" size="small" placeholder="金额" class="num-md" @change="persist" />
            <span class="cg-unit">元</span>
          </div>
        </div>
        <div class="cg-item">
          <label>抽样样本量</label>
          <div class="cg-inline">
            <el-input-number v-model="criteria.sampleSize" :controls="false" :disabled="isReadonly" size="small" placeholder="样本量" class="num-sm" @change="persist" />
            <span class="cg-unit">笔</span>
          </div>
        </div>
        <div class="cg-item">
          <label>抽样方法</label>
          <el-select v-model="criteria.samplingMethod" :disabled="isReadonly" size="small" @change="persist">
            <el-option label="随机选样" value="随机选样" />
            <el-option label="系统选样" value="系统选样" />
            <el-option label="货币单元抽样" value="货币单元抽样" />
            <el-option label="随意选样（非统计抽样）" value="随意选样" />
          </el-select>
        </div>
        <div class="cg-item cg-full">
          <label>抽样过程</label>
          <el-input v-model="criteria.samplingProcess" type="textarea" :autosize="{ minRows: 2 }" :disabled="isReadonly" size="small"
            placeholder="使用IDEA（XX抽样工具）选择XX数量、金额XX的样本进行测试" @change="persist" />
        </div>
      </div>
    </el-card>

    <!-- 三、测试 — 凭证检查 -->
    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header-row">
          <span class="card-title">三、测试 — 管理费用凭证检查</span>
          <div>
            <el-button v-if="!isReadonly" size="small" type="primary" plain @click="openSampling"><el-icon><MagicStick /></el-icon> 抽凭</el-button>
            <el-badge :value="attachedCount" :hidden="attachedCount === 0" type="warning">
              <el-button size="small" :disabled="isReadonly" :loading="importingAttached" title="导入在「账簿查询」右键挂凭到本底稿的序时账凭证" @click="importFromAttached">📎 从序时账挂入导入</el-button>
            </el-badge>
            <el-button v-if="!isReadonly" size="small" @click="addOccurrenceRow(); persist()">＋ 手工新增</el-button>
          </div>
        </div>
      </template>
      <el-table :data="occurrenceRows" border size="small" :max-height="460" class="voucher-table" :row-class-name="voucherRowClassName">
        <el-table-column label="#" type="index" width="42" align="center" />
        <!-- 阶段 / 来源 / 配对（共享回填函数写的行元数据） -->
        <el-table-column label="来源" width="150">
          <template #default="{ row }">
            <VoucherRowMetaCell :row="row" :locked="isVoucherRowLocked(row)" :project-id="props.projectId" :year="year" />
          </template>
        </el-table-column>
        <el-table-column v-if="isColVisible('debtorName')" label="费用明细项目" min-width="130">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.debtorName" size="small" @change="persist" /><span v-else>{{ row.debtorName || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('date')" label="日期" width="120">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.date" size="small" placeholder="YYYY-MM-DD" @change="persist" /><span v-else>{{ row.date || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('voucherNo')" label="凭证编号" width="110">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.voucherNo" size="small" @change="persist" /><span v-else>{{ row.voucherNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('businessContent')" label="业务内容" min-width="150">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.businessContent" size="small" @change="persist" /><span v-else>{{ row.businessContent || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('offsetAccount')" label="对方科目" min-width="110">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.offsetAccount" size="small" @change="persist" /><span v-else>{{ row.offsetAccount || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('offsetSubAccount')" label="对方明细科目" min-width="110">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.offsetSubAccount" size="small" @change="persist" /><span v-else>{{ row.offsetSubAccount || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('debitAmount')" label="借方金额" min-width="110" align="right">
          <template #default="{ row }"><el-input-number v-if="!isReadonly" v-model="row.debitAmount" :controls="false" size="small" class="amount-input" @change="persist" /><span v-else class="amount-cell">{{ fmtAmt(row.debitAmount) }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('supportingDoc')" label="支持性文件" min-width="140">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" v-model="row.supportingDoc" size="small" placeholder="付款审批单/报销单/银行回单/合同等" @change="persist" />
            <span v-else>{{ row.supportingDoc || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="附件OCR" width="84" align="center">
          <template #default="{ row }">
            <el-upload
              v-if="!isReadonly"
              :show-file-list="false"
              :before-upload="(f: File) => handleVoucherOcr(row, f)"
              accept=".pdf,.jpg,.jpeg,.png"
              style="display:inline-block"
            >
              <el-button link size="small" type="primary" :loading="ocrLoadingId === row.id">📎</el-button>
            </el-upload>
            <RowEvidenceEye :project-id="projectId" :wp-id="wpId" :sheet-key="EVIDENCE_SHEET" :cell-ref="rowEvidenceCell(row.id)" />
          </template>
        </el-table-column>
        <el-table-column v-if="isColVisible('checks')" label="核对内容" width="180" align="center">
          <template #header>
            <el-tooltip placement="top">
              <template #content><div v-for="(lbl, i) in checkLabels" :key="i">{{ i + 1 }}. {{ lbl }}</div></template>
              <span class="col-help">核对内容 ⓘ</span>
            </el-tooltip>
          </template>
          <template #default="{ row }">
            <el-checkbox-group :model-value="checkedValues(row)" :disabled="isReadonly" class="check-group" @update:model-value="(v: any) => setChecks(row, v as number[])">
              <el-checkbox v-for="(lbl, i) in checkLabels" :key="i" :value="i" :label="i + 1" />
            </el-checkbox-group>
          </template>
        </el-table-column>
        <el-table-column v-if="isColVisible('abnormal')" label="是否异常" width="80" align="center">
          <template #default="{ row }"><el-switch v-model="row.abnormal" :disabled="isReadonly" size="small" @change="persist" /></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('indexNo')" label="索引号" width="90">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.indexNo" size="small" @change="persist" /><span v-else>{{ row.indexNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="isColVisible('remark')" label="备注说明" min-width="120">
          <template #default="{ row }"><el-input v-if="!isReadonly" v-model="row.remark" size="small" @change="persist" /><span v-else>{{ row.remark || '-' }}</span></template>
        </el-table-column>
        <el-table-column v-if="!isReadonly" label="操作" width="56" align="center" fixed="right">
          <template #default="{ row }"><el-button size="small" type="danger" link @click="removeOccurrenceRow(row.id); persist()">删除</el-button></template>
        </el-table-column>
        <template #append><div class="table-total">合计　借方：{{ fmtAmt(occurrenceDebitChecked) }}</div></template>
      </el-table>
    </el-card>

    <!-- 四、审计说明（检查比例：仅借方 — 损益科目）-->
    <el-card shadow="never" class="section-card">
      <template #header><span class="card-title">四、审计说明 — 检查比例</span></template>
      <el-table :data="k8CheckRatios" border size="small" class="ratio-table">
        <el-table-column label="方向" prop="direction" width="140" />
        <el-table-column label="本期发生额" align="right"><template #default="{ row }"><span class="amount-cell">{{ fmtAmt(row.bookAmount) }}</span></template></el-table-column>
        <el-table-column label="检查金额" align="right"><template #default="{ row }"><span class="amount-cell">{{ fmtAmt(row.checkedAmount) }}</span></template></el-table-column>
        <el-table-column label="检查比例" width="130" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.ratio != null" :type="row.ratio < 0.3 ? 'danger' : row.ratio < 0.6 ? 'warning' : 'success'" size="small" effect="plain">{{ (row.ratio * 100).toFixed(1) }}%</el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
      </el-table>
      <el-alert v-if="lowRatioWarnings.length > 0" type="warning" :closable="false" show-icon class="ratio-warn">
        <template #title>检查比例偏低（&lt;30%），应扩大检查样本量或说明原因</template>
      </el-alert>
      <div class="note-block">
        <label>审计说明</label>
        <el-input v-model="auditNote" type="textarea" :autosize="{ minRows: 3 }" :disabled="isReadonly" placeholder="如果检查比例较低应扩大检查样本量或说明原因" @change="persist" />
      </div>
    </el-card>

    <div v-if="abnormalRows.length > 0" class="abnormal-summary">
      <div class="as-header">
        <span>⚠️ 异常凭证摘要（{{ abnormalRows.length }} 笔）</span>
        <el-button v-if="!isReadonly" size="small" type="danger" plain @click="pushAbnormalToA13">推送异常至 A13 错报</el-button>
      </div>
      <ul class="as-list">
        <li v-for="r in abnormalRows" :key="r.id"><b>{{ r.debtorName || '（未填）' }}</b> — 凭证 {{ r.voucherNo || '-' }}：{{ r.remark || '未说明' }}</li>
      </ul>
    </div>

    <el-card shadow="never" class="conclusion-card">
      <template #header><span class="card-title">五、审计结论</span></template>
      <el-select v-model="conclusionOption" :disabled="isReadonly" size="small" class="concl-select" placeholder="选择结论模板" @change="onConclusionOption">
        <el-option label="A、未见异常" value="A" />
        <el-option label="B、除上述重大不符事项作为调整事项予以调整外，其余未见异常" value="B" />
        <el-option label="C、由于存在重大未调整事项（或审计范围受限），不可确认" value="C" />
      </el-select>
      <el-input v-model="conclusion" type="textarea" :autosize="{ minRows: 2 }" :disabled="isReadonly" placeholder="基于上述检查情况，形成综合审计结论..." @change="persist" />
    </el-card>

    <details class="compile-hint">
      <summary>编制提示（参照 D4 收入底稿）</summary>
      <ul>
        <li>损益科目取发生额（借方累计），非余额；检查比例=检查金额/本期借方发生额</li>
        <li>测试总体排除结转损益、薪酬/折旧/摊销计提等程序性凭证</li>
        <li>核对内容：①原始凭证齐全 ②与记账凭证相符 ③账务处理正确 ④会计期间正确 ⑤费用分类正确</li>
        <li>重点关注：咨询费/中介机构费/差旅费等易虚列项目+关联方代付费用+期末突击入账</li>
        <li>支持性文件：付款审批单、费用报销单、支出凭单、银行回单、合同等</li>
        <li>抽凭引擎：科目 6602 管理费用（借方/损益类/发生额）</li>
      </ul>
    </details>

    <el-dialog v-model="samplingVisible" :title="`抽凭引擎 — 管理费用(${samplingAccountCode})`" width="90%" top="5vh" destroy-on-close>
      <GtVoucherSamplingEngine v-if="samplingVisible" :account-code="samplingAccountCode" :workpaper-id="props.wpId" :project-id="props.projectId" :year="year" @filled="onSamplesFilled" @undo-request="onUndoRequest" />
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
/**
 * K9TabAdminCheck.vue — K9-8 管理费用检查表（凭证级测试 + 列设置）
 * 科目 6602 管理费用（借方/损益类/发生额）。仅借方检查比例。
 * 参照 D4 收入底稿规格。
 */
import { MISSING_AUDIT_YEAR_MESSAGE } from '@/composables/useProjectAuditYear'
import { ref, reactive, computed, inject, onMounted, defineAsyncComponent, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { MagicStick } from '@element-plus/icons-vue'
import http from '@/utils/http'
import { eventBus } from '@/utils/eventBus'
import { useK1VoucherCheck, type K1VoucherRow } from '../../composables/useK1VoucherCheck'
import VoucherRowMetaCell from '../../voucher-sampling/VoucherRowMetaCell.vue'
import { combineRowClass, type EngineFilledPayload } from '../../composables/shared/voucherCheckFill'
import { generateK9AiText } from '../../composables/useK9AiText'
import RowEvidenceEye from '@/components/attachment/RowEvidenceEye.vue'
import { rowEvidenceCell, useRowEvidence } from '@/components/attachment/rowEvidence'

/**
 * 抽凭科目码取自单一真源 `k9AccountScope`（K9 管理费用）。原为模板内字面量；
 * 接真源后与该循环的取数/回写共用同一科目定义，避免各处硬编码漂移。
 * 本组件无 `tbSourceCodes` prop ⇒ 走兜底码。
 * spec: voucher-sampling-account-scope-and-attach-closure R1.1/R1.2/R1.5
 */
import { k9QueryCodes } from '../../composables/k9AccountScope'
import type { TbSourceCodes } from '../../composables/shared/tbSourceCodes'
import {
  pullSamplesForWorkpaper,
  listAttachedVouchers,
} from '../../composables/useAttachedVouchers'

// 科目映射码：优先从上层 provide 注入的 tb_source_codes 取映射后的真实码，未注入时退兜底码
// spec: voucher-attach-account-mapping-closure（批次 6，任务 20）
const _injectedTbSrc = inject<Ref<TbSourceCodes | null> | null>('tbSourceCodes', null)

/** 抽凭 account-code（逗号拼接，引擎侧会 split(',')） */
const samplingAccountCode = computed(() => k9QueryCodes(_injectedTbSrc?.value ?? null).join(','))

/**
 * K9 管理费用凭证检查 5 项核对（第⑤项为「费用分类正确」，非 K1「债务人核对」）
 *
 * @formula ①原始凭证完整②账记相符③会计处理正确④会计期间正确⑤费用分类正确 全勾
 * @name 凭证五项核对
 * @category logic_check
 * @sheet K9-8
 * @id k9-8.k9-check-labels
 * @order 20
 * @source 逐笔核对完备（ 第⑤项=费用分类正确）（K9_CHECK_LABELS）
 */
const K9_CHECK_LABELS = [
  '原始凭证内容完整（付款审批单/报销单/银行回单/合同等）',
  '记账凭证与原始凭证相符',
  '账务处理正确',
  '记录于恰当会计期间',
  '费用分类正确',
] as const

const GtVoucherSamplingEngine = defineAsyncComponent(() => import('../../voucher-sampling/GtVoucherSamplingEngine.vue'))

const props = defineProps<{
  wpId: string
  projectId: string
  allResponses: Map<string, any>
  isReadonly: boolean
  year?: number
}>()
/** 行内识别附件挂到本行（行级证据），📎 旁的小眼睛按同一位置读取（只读也能看）（spec attachment-inline-preview） */
const EVIDENCE_SHEET = 'K9-8'
const rowEv = useRowEvidence(() => props.wpId, () => props.projectId)
const emit = defineEmits<{
  (e: 'save', itemId: string, value: any): void
  (e: 'navigate-sheet', sheetName: string): void
}>()
const openReviewDialog = inject<(id: string) => void>('openReviewDialog', () => {})

const year = computed<number | null>(() => props.year ?? null)
const allResponsesRef = computed(() => props.allResponses)

const {
  itemId, checkLabels,
  criteria, occurrenceRows, auditNote, conclusion, conclusionOption,
  checkRatios, lowRatioWarnings, abnormalRows,
  occurrenceDebitChecked,
  load, addOccurrenceRow, removeOccurrenceRow,
  serialize,
  onEngineFilled, onAttachImported, onUndoRequest, voucherRowClass: lockedRowClass, isVoucherRowLocked,
  voucherFillReady,
} = useK1VoucherCheck({
  projectId: () => props.projectId, readonly: () => props.isReadonly, persist: () => persist(),
  allResponses: allResponsesRef as any, itemId: 'K9-8-voucher-check', checkLabels: K9_CHECK_LABELS })
onMounted(() => { void voucherFillReady() })

// K9-8 检查比例仅借方（损益科目发生额=借方）
const k8CheckRatios = computed(() => checkRatios.value.filter(r => r.direction === '本期借方'))

onMounted(() => load())

// ─── 列设置（宽表功能，参照 D4）─────────────────────────────────────────────
const COLUMN_PREFS_KEY = 'K9-8-column-prefs'
interface ColDef { key: string; label: string; visible: boolean }
const columnDefs = reactive<ColDef[]>([
  { key: 'debtorName', label: '费用明细项目', visible: true },
  { key: 'date', label: '日期', visible: true },
  { key: 'voucherNo', label: '凭证编号', visible: true },
  { key: 'businessContent', label: '业务内容', visible: true },
  { key: 'offsetAccount', label: '对方科目', visible: true },
  { key: 'offsetSubAccount', label: '对方明细科目', visible: false },
  { key: 'debitAmount', label: '借方金额', visible: true },
  { key: 'supportingDoc', label: '支持性文件', visible: true },
  { key: 'checks', label: '核对内容', visible: true },
  { key: 'abnormal', label: '是否异常', visible: true },
  { key: 'indexNo', label: '索引号', visible: true },
  { key: 'remark', label: '备注说明', visible: true },
])
function isColVisible(key: string): boolean { return columnDefs.find(c => c.key === key)?.visible ?? true }
function persistColumnPrefs(): void {
  try { localStorage.setItem(COLUMN_PREFS_KEY, JSON.stringify(columnDefs.map(c => ({ key: c.key, visible: c.visible })))) } catch { /* */ }
}
function loadColumnPrefs(): void {
  try {
    const saved = localStorage.getItem(COLUMN_PREFS_KEY)
    if (!saved) return
    const prefs: Array<{ key: string; visible: boolean }> = JSON.parse(saved)
    for (const p of prefs) { const col = columnDefs.find(c => c.key === p.key); if (col) col.visible = p.visible }
  } catch { /* */ }
}
function resetColumnPrefs(): void {
  for (const col of columnDefs) col.visible = col.key !== 'offsetSubAccount'
  persistColumnPrefs()
}
loadColumnPrefs()

// ─── Handlers ────────────────────────────────────────────────────────────────
function checkedValues(row: K1VoucherRow): number[] {
  return row.checks.map((c, i) => (c ? i : -1)).filter(i => i >= 0)
}
function setChecks(row: K1VoucherRow, vals: number[]): void {
  row.checks = checkLabels.map((_, i) => vals.includes(i))
  persist()
}

const samplingVisible = ref(false)
function openSampling() { samplingVisible.value = true }
// ─── 从序时账挂入导入（挂凭到底稿联动）─────────────────────────────────────
const attachedCount = ref(0)
const importingAttached = ref(false)
const K9_ACCOUNT_PREFIXES = computed(() => k9QueryCodes(_injectedTbSrc?.value ?? null))

async function refreshAttachedCount(): Promise<void> {
  if (!props.projectId || !props.wpId) return
  try {
    const recs = await listAttachedVouchers(props.projectId, year.value, props.wpId, true)
    attachedCount.value = recs.length
  } catch { attachedCount.value = 0 }
}
void refreshAttachedCount()

async function importFromAttached(): Promise<void> {
  if (props.isReadonly) return
  if (year.value == null) {
    ElMessage.warning(MISSING_AUDIT_YEAR_MESSAGE)
    return
  }
  importingAttached.value = true
  try {
    const { samples, misattached } = await pullSamplesForWorkpaper(
      props.projectId, year.value, props.wpId, K9_ACCOUNT_PREFIXES.value,
    )
    if (samples.length > 0) await onAttachImported(samples)
    if (misattached.length > 0) ElMessage.warning(`${misattached.length} 张凭证不属于本底稿科目范围，已跳过`)
    if (samples.length === 0 && misattached.length === 0) ElMessage.info('暂无挂入本底稿的序时账凭证')
  } finally { importingAttached.value = false }
}

/** 抽凭引擎回填（共享回填函数：一个对方科目一行，按分录指纹去重，填完由它保存并提示填入几行） */
async function onSamplesFilled(payload: EngineFilledPayload) {
  const out = await onEngineFilled(payload)
  if (!out.cancelled) samplingVisible.value = false
}

function persist() {
  const data = serialize()
  props.allResponses.set(itemId, { item_id: itemId, conclusion: null, remark: data })
  emit('save', itemId, { remark: data })
}
function onConclusionOption(val: string) {
  const map: Record<string, string> = {
    A: '未见异常。',
    B: '除上述重大不符事项应当作为调整事项予以调整外，其余未见异常。',
    C: '由于存在重大未调整事项（或审计范围受到限制无法获取充分、适当证据），不可确认。',
  }
  if (map[val] && !conclusion.value) conclusion.value = map[val]
  persist()
}
function fmtAmt(val: number | null | undefined): string {
  if (val == null) return '-'
  return Number(val).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
function abnormalRowClass({ row }: { row: K1VoucherRow }): string { return row.abnormal ? 'abnormal-row' : '' }
/** 异常行样式 + 年审阶段预审行只读样式 */
const voucherRowClassName = combineRowClass(abnormalRowClass, lockedRowClass)

const aiLoading = ref(false)
async function handleAiGenerate() {
  if (aiLoading.value) return
  aiLoading.value = true
  try {
    const ratio = k8CheckRatios.value[0]
    const content = await generateK9AiText(props.wpId, {
      prompt: '请根据管理费用凭证检查表的测试结果，生成审计说明：概述测试总体与样本选取、凭证核对情况、异常事项及检查比例是否充分的结论建议。',
      section: 'K9-8-audit-note',
      context: {
        科目: '6602 管理费用（借方/损益类/发生额）',
        抽样方法: criteria.value.samplingMethod || '未填',
        样本量: criteria.value.sampleSize ?? 0,
        检查比例: ratio && ratio.ratio != null ? `${(ratio.ratio * 100).toFixed(1)}%` : '未计算',
        异常笔数: abnormalRows.value.length,
      },
      existingContent: auditNote.value || '',
    })
    if (content) {
      auditNote.value = auditNote.value ? `${auditNote.value}\n\n${content}` : content
      persist()
    }
  } finally {
    aiLoading.value = false
  }
}
function handleReview() { openReviewDialog('K9-8-check') }

// ─── A. 从 K9-1 带入本期借方发生额（检查比例分母，原全手填） ───────────────────
/**
 * @formula K9-1 审定合计(K9-1-audited-total) → 检查比例分母 bookDebitOccurrence
 * @name 从K9-1带入本期发生额
 * @category 取数
 * @sheet K9-8
 * @id k9-8.import-from-k91
 * @order 50
 * @source 从 K9-1 审定合计带入本期借方发生额（检查比例分母）
 * @symbol importFromK91
 */
function pullBookAmount(): void {
  if (props.isReadonly) return
  const item = props.allResponses.get('K9-1-audited-total')
  const v = Number(item?.remark ?? item?.conclusion ?? 0)
  if (v > 0) {
    criteria.value.bookDebitOccurrence = v
    if (!criteria.value.populationDebitAmount) criteria.value.populationDebitAmount = v
    persist()
    ElMessage.success(`已带入本期发生额 ${fmtAmt(v)}（来自 K9-1 审定合计）`)
  } else {
    ElMessage.warning('未取到 K9-1 审定发生额，请先在 K9-1 完成审定并回写')
  }
}

// ─── B. 异常凭证 → A13 错报汇总（风险导向：测试发现流转错报） ──────────────────
function pushAbnormalToA13(): void {
  const items = abnormalRows.value
  if (items.length === 0) { ElMessage.info('无异常凭证'); return }
  const payload = {
    wpCode: 'K9',
    accountCode: '6602',
    projectId: props.projectId,
    source: 'K9-8',
    items: items.map((r: K1VoucherRow) => ({
      voucherNo: r.voucherNo || '',
      amount: Number(r.debitAmount || 0),
      description: `${r.debtorName || ''} ${r.businessContent || ''} ${r.remark || ''}`.trim() || '管理费用凭证异常',
      indexRef: r.indexNo || 'K9-8',
    })),
    timestamp: Date.now(),
  }
  try {
    eventBus.emit('a13:push-misstatement' as any, payload)
    ElMessage.success(`已推送 ${items.length} 笔异常凭证至 A13 错报汇总`)
  } catch {
    ElMessage.warning('推送失败，请稍后重试')
  }
}

// ─── C. 行级合同/单据 OCR（复用 /d4/contract-ocr，仅填空字段） ────────────────
const ocrLoadingId = ref<string | null>(null)
async function handleVoucherOcr(row: K1VoucherRow, file: File): Promise<boolean> {
  if (props.isReadonly) return false
  ocrLoadingId.value = row.id
  try {
    const fd = new FormData()
    fd.append('file', file)
    rowEv.append(fd, EVIDENCE_SHEET, rowEvidenceCell(row.id), row)
    const res = await http.post(`/api/workpapers/${props.wpId}/d4/contract-ocr`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' }, _silent: true,
    } as any)
    rowEv.refresh()
    const data = res.data?.data ?? res.data
    const fields: Record<string, any> = data?.extracted_fields || {}
    const doc = String(fields.serviceContent ?? fields.full_text ?? '').trim()
    const amount = Number(fields.contractAmount ?? fields.amount ?? 0)
    const dateStr = String(fields.date ?? fields.signDate ?? '').trim()
    const preview = [
      doc && `内容：${doc.slice(0, 60)}`,
      amount ? `金额：${amount}` : '',
      dateStr && `日期：${dateStr}`,
    ].filter(Boolean).join('\n') || '未识别到结构化字段'
    await ElMessageBox.confirm(`OCR 识别结果（仅回填空字段，请人工复核）：\n${preview}`, '确认回填', {
      confirmButtonText: '回填', cancelButtonText: '取消',
    })
    if (doc && !row.supportingDoc) row.supportingDoc = doc.slice(0, 200)
    if (doc && !row.businessContent) row.businessContent = doc.slice(0, 60)
    if (amount && !row.debitAmount) row.debitAmount = amount
    if (dateStr && !row.date) row.date = dateStr
    row.ocrAttachment = file.name
    persist()
    ElMessage.success('已回填（请人工复核）')
  } catch {
    // 用户取消或识别失败，静默
  } finally {
    ocrLoadingId.value = null
  }
  return false // 阻止 el-upload 默认上传
}
</script>

<style scoped>
.k9-admin-check { padding: 12px 14px; font-size: var(--wp-font-size, 13px); }
.guide-banner { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; background: linear-gradient(135deg, #eef4ff 0%, #e0ecff 100%); border: 1px solid #c6dbff; border-radius: 6px; padding: 7px 12px; margin-bottom: 10px; }
.guide-step { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #1e40af; }
.gs-no { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border-radius: 50%; background: #2563eb; color: #fff; font-size: 11px; font-weight: 600; flex-shrink: 0; }
.section-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.sheet-title { font-size: 15px; font-weight: 600; margin: 0; }
.head-actions { display: flex; gap: 8px; align-items: center; }
.col-prefs { max-height: 320px; overflow-y: auto; }
.col-prefs-title { font-weight: 600; margin-bottom: 8px; font-size: 13px; }
.col-prefs :deep(.el-checkbox) { display: block; margin-bottom: 4px; }
.audit-objective { margin-bottom: 10px; }
.audit-objective :deep(.el-alert__content) { padding: 2px 0; }
.ao-title { font-weight: 600; }
.ao-list { margin: 4px 0 0; padding-left: 18px; line-height: 1.55; font-size: 12px; }
.methodology-context { background: #fffbeb; border-left: 4px solid #f59e0b; padding: 10px 14px; margin-bottom: 12px; border-radius: 4px; font-size: var(--wp-font-size, 13px); color: #78350f; line-height: 1.6; }
.section-card { margin-bottom: 10px; }
.section-card :deep(.el-card__header) { padding: 8px 14px; }
.section-card :deep(.el-card__body) { padding: 12px 14px; }
.card-title { font-weight: 600; }
.card-header-row { display: flex; align-items: center; justify-content: space-between; }
.criteria-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px 18px; }
.cg-item { display: flex; flex-direction: column; gap: 4px; }
.cg-item.cg-full { grid-column: 1 / -1; }
.cg-item label { font-size: 12px; color: var(--el-text-color-secondary); }
.cg-inline { display: flex; align-items: center; gap: 5px; }
.cg-unit { font-size: 12px; color: var(--el-text-color-secondary); }
.num-sm { width: 78px; }
.num-md { width: 130px; }
.voucher-table { font-size: var(--wp-font-size, 13px); }
.amount-cell { font-variant-numeric: tabular-nums; }
.amount-input { width: 100%; }
.col-help { cursor: help; border-bottom: 1px dashed var(--el-border-color); }
.check-group { display: flex; flex-wrap: wrap; gap: 0 4px; }
.check-group :deep(.el-checkbox) { margin-right: 4px; }
.table-total { padding: 6px 12px; text-align: right; font-size: 12px; color: var(--el-text-color-regular); font-weight: 600; }
.voucher-table :deep(.abnormal-row td) { background-color: #fef2f2 !important; }
.ratio-table { max-width: 640px; }
.ratio-warn { margin-top: 12px; }
.muted { color: var(--el-text-color-placeholder); }
.note-block { margin-top: 14px; display: flex; flex-direction: column; gap: 6px; }
.note-block label { font-size: 12px; color: var(--el-text-color-secondary); }
.abnormal-summary { margin-bottom: 10px; padding: 10px 12px; border-radius: 6px; background: #fef2f2; border: 1px solid #fecaca; }
.as-header { display: flex; align-items: center; justify-content: space-between; font-weight: 600; color: var(--el-color-danger); margin-bottom: 6px; }
.as-list { padding-left: 18px; margin: 0; line-height: 1.7; color: var(--el-color-danger-dark-2); }
.conclusion-card { margin-bottom: 10px; }
.conclusion-card :deep(.el-card__header) { padding: 8px 14px; }
.conclusion-card :deep(.el-card__body) { padding: 12px 14px; }
.concl-select { width: 100%; margin-bottom: 8px; }
.compile-hint { margin-top: 6px; font-size: 12px; color: var(--el-text-color-secondary); }
.compile-hint summary { cursor: pointer; font-weight: 500; }
.compile-hint ul { padding-left: 18px; margin-top: 8px; line-height: 1.7; }
</style>
