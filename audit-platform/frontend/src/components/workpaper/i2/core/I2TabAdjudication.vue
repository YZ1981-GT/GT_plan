<template>
  <div class="i2-adjudication" data-testid="i2-adjudication">
    <div class="section-header">
      <span class="section-title">I2-1 开发支出审定表</span>
      <div class="section-actions">
        <el-button size="small" type="default" text @click="handleReview">复核</el-button>
      </div>
    </div>

    <el-alert type="info" :closable="false" show-icon class="objective-alert">
      <template #title>审计目标</template>
      核查{{ i2SubjectLabel }}期初/期末余额的真实性与完整性；审定数＝未审数＋账项调整；与 TB 勾稽一致后回写试算并驱动附注披露。
    </el-alert>

    <div class="methodology-context">
      <p>
        <b>编制逻辑（对齐源表）：</b>
        期初/期末各列「未审数 → 账项调整 → 审定数」；变动额＝期末审定−期初审定；变动率分母为 0 时显示 N/A。
        合计与 TB 数据差异须为 0。项目明细优先自 I2-2 带入，期末调整可自 I2-3 分摊。
        保存后发布 substantive:adjudicated，供附注自动刷新。
      </p>
    </div>

    <div class="tab-toolbar">
      <el-tooltip :content="fourTableHint" placement="top">
        <el-button
          size="small"
          :disabled="Boolean(props.isReadonly) || !hasFourTablePrefill"
          :loading="fourTableSeeding"
          data-testid="i2-pull-four-table"
          @click="pullFromFourTable"
        >
          从四表库带入未审数
        </el-button>
      </el-tooltip>
      <GtIndexChip value="wp:I2-1" :context-project-id="props.projectId" />
      <GtIndexChip value="wp:I2-2" :context-project-id="props.projectId" />
      <GtIndexChip value="wp:I2-3" :context-project-id="props.projectId" />
      <el-tag size="small" type="info">项目 {{ rows.length }}</el-tag>
      <el-tag size="small" type="success">期末审定 {{ fmtAmount(summary.endAudited) }}</el-tag>
      <el-tag v-if="hasTbDiff" size="small" type="danger">与TB差异 {{ fmtAmount(tbDiff) }}</el-tag>
      <el-tag v-else size="small" type="success">✓ TB一致</el-tag>
      <el-button size="small" @click="emit('navigate-sheet', 'I2-2')">I2-2 →</el-button>
      <el-button size="small" @click="emit('navigate-sheet', '附注上市')">附注 →</el-button>
    </div>

    <WpFourTableSourcePanel
      :source-codes="tbSourceCodes"
      :gross-label="sourceConfig.grossLabel"
      :provision-label="sourceConfig.provisionLabel"
      :fallback-row-code="sourceConfig.fallbackRowCode"
      :hints="sourceConfig.hints"
    />

    <div class="tb-display">
      <el-descriptions :column="4" border size="small">
        <el-descriptions-item :label="`TB未审(${i2CodesText})`">{{ fmtAmount(tbData.unadjusted1717) }}</el-descriptions-item>
        <el-descriptions-item :label="`TB审定(${i2CodesText})`">{{ fmtAmount(tbData.audited1717) }}</el-descriptions-item>
        <el-descriptions-item label="AJE">{{ fmtAmount(tbData.aje1717) }}</el-descriptions-item>
        <el-descriptions-item label="RJE">{{ fmtAmount(tbData.rje1717) }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <div class="action-bar">
      <el-button size="small" type="primary" plain :loading="adjPull.loading.value" @click="openBringInAdjustment">
        <el-icon><Download /></el-icon>带入调整
      </el-button>
      <el-button size="small" plain :disabled="isReadonly" :loading="isLoadingTb" data-testid="i2-1-load-tb" @click="handleLoadTb()">从 TB 带入</el-button>
      <el-button size="small" type="primary" plain :disabled="isReadonly" data-testid="i2-1-seed-i22" @click="handleSeedI22">从 I2-2 带入</el-button>
      <el-button size="small" plain :disabled="isReadonly" @click="handleSyncI23">从 I2-3 同步调整</el-button>
      <el-button size="small" plain :disabled="isReadonly" @click="handleApplyTb">TB写入汇总行</el-button>
      <el-button size="small" type="primary" plain :disabled="isReadonly" @click="handleAddRow">+ 新增项目</el-button>
      <el-button size="small" type="success" :disabled="isReadonly" data-testid="i2-1-save" @click="handleSave">保存</el-button>
      <el-tooltip
        :disabled="i2QueryCodes.length === 1"
        :content="i2QueryCodes.length ? '报表取数口径有多个科目，审定表合计数不能自动拆分发布' : '本项目报表取数口径中没有开发支出科目'"
        placement="top"
      >
        <span>
          <el-button
            size="small"
            type="warning"
            :disabled="isReadonly || i2QueryCodes.length !== 1"
            :loading="publishing"
            data-testid="i2-publish-tb"
            @click="publishToTb"
          >发布到试算表{{ i2QueryCodes.length === 1 ? `(${i2QueryCodes[0]})` : '' }}</el-button>
        </span>
      </el-tooltip>
      <el-dropdown v-if="!isReadonly" size="small" :disabled="ieBusy" @command="handleIeCommand">
        <el-button size="small" :loading="ieBusy">导入导出 ▾</el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="export-template">导出模板</el-dropdown-item>
            <el-dropdown-item command="export-data">导出数据</el-dropdown-item>
            <el-dropdown-item command="import-data" divided>导入数据</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
      <input ref="fileInputRef" type="file" accept=".xlsx,.xls" style="display:none" @change="onFileSelected" />
    </div>

    <el-alert
      v-if="hasAjeApprox"
      type="warning"
      :closable="false"
      show-icon
      class="aje-approx-alert"
      title="系统近似分摊：部分期末调整按期末未审占比分摊自 I2-3，请按项目人工复核后改数（改后自动清除「近似」标记）"
    />

    <el-table :data="displayRows" border size="small" class="adjudication-table" :row-class-name="rowClassName" max-height="520">
      <el-table-column prop="projectName" label="项目" min-width="130" fixed>
        <template #default="{ row }">
          <el-input
            v-if="!row._footer && !isReadonly"
            :model-value="row.projectName"
            size="small"
            @change="(v: string) => updateRow(row.rowId, 'projectName', v)"
          />
          <span v-else :class="{ 'footer-text': row._footer }">{{ row.projectName }}</span>
        </template>
      </el-table-column>

      <el-table-column label="期初数" align="center">
        <el-table-column label="未审数" width="110" align="right">
          <template #default="{ row }">
            <WpAmountInput
              v-if="!row._footer && !isReadonly"
              :model-value="row.beginUnadj"
              :disabled="isReadonly"
              @change="(v: number) => updateRow(row.rowId, 'beginUnadj', v ?? 0)"
            />
            <span v-else :class="{ 'footer-text': row._footer }">{{ fmtAmount(row.beginUnadj) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="账项调整" width="110" align="right">
          <template #default="{ row }">
            <WpAmountInput
              v-if="!row._footer && !isReadonly"
              :model-value="row.beginAdj"
              :disabled="isReadonly"
              @change="(v: number) => updateRow(row.rowId, 'beginAdj', v ?? 0)"
            />
            <span v-else :class="{ 'footer-text': row._footer }">{{ fmtAmount(row.beginAdj) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="审定数" width="110" align="right">
          <template #default="{ row }">
            <span class="formula-value">{{ fmtAmount(row.beginAudited) }}</span>
          </template>
        </el-table-column>
      </el-table-column>

      <el-table-column label="期末数" align="center">
        <el-table-column label="未审数" width="110" align="right">
          <template #default="{ row }">
            <WpAmountInput
              v-if="!row._footer && !isReadonly"
              :model-value="row.endUnadj"
              :disabled="isReadonly"
              @change="(v: number) => updateRow(row.rowId, 'endUnadj', v ?? 0)"
            />
            <span v-else :class="{ 'footer-text': row._footer, 'warn-diff': row.projectName === '差异' && hasTbDiff }">
              {{ row.projectName === '差异' ? fmtAmount(summary.endUnadj - (tbData.unadjusted1717 || 0)) : fmtAmount(row.endUnadj) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="账项调整" width="130" align="right">
          <template #default="{ row }">
            <div v-if="!row._footer && !isReadonly" class="adj-cell">
              <WpAmountInput
                :model-value="row.endAdj"
                :disabled="isReadonly"
                @change="(v: number) => updateRow(row.rowId, 'endAdj', v ?? 0)"
              />
              <el-tag v-if="row.ajeApprox" size="small" type="warning" effect="plain">近似</el-tag>
            </div>
            <template v-else>
              <span :class="{ 'footer-text': row._footer }">{{ fmtAmount(row.endAdj) }}</span>
              <el-tag v-if="row.ajeApprox" size="small" type="warning" effect="plain">近似</el-tag>
            </template>
          </template>
        </el-table-column>
        <el-table-column label="审定数" width="110" align="right">
          <template #default="{ row }">
            <span
              class="formula-value"
              :class="{ 'warn-diff': row.projectName === '差异' && hasTbDiff }"
            >
              {{ row.projectName === '差异' ? fmtAmount(tbDiff) : fmtAmount(row.endAudited) }}
            </span>
          </template>
        </el-table-column>
      </el-table-column>

      <el-table-column label="本期审定与上期比较" align="center">
        <el-table-column label="变动额" width="110" align="right">
          <template #header>
            <el-tooltip content="变动额 = 期末审定 − 期初审定" placement="top">
              <span class="formula-col-header">变动额</span>
            </el-tooltip>
          </template>
          <template #default="{ row }">
            <span class="formula-value">{{ fmtAmount(row.changeAmount) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="变动率" width="90" align="right">
          <template #header>
            <el-tooltip content="变动率 = 变动额 ÷ 期初审定（期初为0时 N/A）" placement="top">
              <span class="formula-col-header">变动率</span>
            </el-tooltip>
          </template>
          <template #default="{ row }">
            <span class="formula-value">{{ formatChangeRate(row.changeRate) }}</span>
          </template>
        </el-table-column>
      </el-table-column>

      <el-table-column label="原因分析" min-width="140">
        <template #default="{ row }">
          <el-input
            v-if="!row._footer && !isReadonly"
            :model-value="row.reasonAnalysis"
            size="small"
            placeholder="重大变动原因…"
            @change="(v: string) => updateRow(row.rowId, 'reasonAnalysis', v)"
          />
          <span v-else>{{ row.reasonAnalysis || '' }}</span>
        </template>
      </el-table-column>

      <el-table-column v-if="!isReadonly" label="" width="52" fixed="right" align="center">
        <template #default="{ row }">
          <el-button v-if="!row._footer" size="small" type="danger" text @click="removeRow(row.rowId)">删</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-card shadow="never" class="audit-note-card">
      <template #header><span>1、审计说明</span></template>
      <el-input
        type="textarea"
        :model-value="auditNote"
        :disabled="isReadonly"
        :autosize="{ minRows: 4 }"
        placeholder="记录重大事项、特别风险、调整分录索引（CAS 1131）…"
        @change="(v: string) => saveAuditField('note', v)"
      />
      <details class="tips">
        <summary>提示（编制审计说明时可参考）</summary>
        <ul>
          <li>记录识别的特别风险、重大异常交易、关联方及会计估计相关事项；</li>
          <li>逐项列示审计调整并交叉索引至 I2-3 / 支持性底稿；</li>
          <li>说明与 TB、明细表、附注披露的勾稽结果。</li>
          <li>「带入调整」：从集中登记按报表取数口径的开发支出科目（{{ i2CodesText }}）拉取调整分录，逐笔分配到各项目的账项调整列，带入后审定数自动更新并联动附注。</li>
        </ul>
      </details>
    </el-card>

    <el-card shadow="never" class="audit-conclusion-card">
      <template #header><span>2、审计结论</span></template>
      <el-input
        type="textarea"
        :model-value="auditConclusion"
        :disabled="isReadonly"
        :autosize="{ minRows: 3 }"
        placeholder="开发支出在重大方面是否公允反映…"
        @change="(v: string) => saveAuditField('conclusion', v)"
      />
    </el-card>

    <AdjudicationBringInDialog
      v-model="bringInVisible"
      :matches="adjPull.matches.value"
      :row-options="bringInRowOptions"
      :subject-label="i2SubjectLabel"
      :loading="adjPull.loading.value"
      @apply="onBringInApply"
    />
  </div>
</template>

<script setup lang="ts">
import { tbErrorText } from '@/services/trialBalanceRows'
import { computed, inject, onMounted, ref, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import GtIndexChip from '../../GtIndexChip.vue'
import { useI2Adjudication, formatChangeRate } from '../../composables/useI2Adjudication'
import {
  fetchI2TbData,
  isI2TbDataCurrent,
  persistI2TbData,
  type I2TbData,
} from '../../composables/useI2FormData'
import { useI2ImportExport } from '../../composables/useI2ImportExport'
import { useAdjudicationBringIn } from '../../composables/useAdjudicationBringIn'
import { useAuditContext } from '@/composables/useAuditContext'
import { Download } from '@element-plus/icons-vue'
import AdjudicationBringInDialog from '@/components/adjustment/AdjudicationBringInDialog.vue'
import WpFourTableSourcePanel from '../../shared/WpFourTableSourcePanel.vue'
import { getICycleSourceConfig, extractTbSourceCodes } from '../../composables/useICycleFourTableSource'
import {
  iCycleAccountAbsent,
  iCycleQueryCodes,
  iCycleSpec,
} from '../../composables/iCycleAccountScope'
import type { TbSourceCodes } from '../../composables/shared/tbSourceCodes'
import { useICycleAdjudicationSeeding } from '../../composables/useICycleAdjudicationSeeding'
import { iCycleSeedSpec } from '../../composables/iCycleAdjudicationSeed'
import { DisplayPrefs_Key } from '../../composables/displayPrefsKey'
import { useDisplayPrefsStore } from '@/stores/displayPrefs'
import { roundCents } from '@/utils/decimal'

// 🔴 金额展示走 displayPrefs 单一真源（千分符 / 2 位小数 / 单位「元」/ showZero 偏好）。
//    必须 setup **顶层** inject —— 写进函数体会静默失效（平台铁律）。
//    DisplayPrefs_Key 只能从 composables/displayPrefsKey 引入，
//    从 @/stores/displayPrefs 连带引会让整页崩（该 store 没有这个导出）。
const displayPrefs = inject(DisplayPrefs_Key, null) ?? useDisplayPrefsStore()

const props = defineProps<{
  sheetName: string
  wpId: string
  projectId: string
  allResponses: Map<string, any>
  saveResponse: (sheetCode: string, data: Record<string, any>) => Promise<void>
  isReadonly?: boolean
  htmlData?: Record<string, unknown> | null
}>()

const emit = defineEmits<{ save: []; 'navigate-sheet': [sheetName: string]; imported: [] }>()
const openReviewDialog = inject<(section: string) => void>('openReviewDialog', () => {})

const sourceConfig = getICycleSourceConfig('I2')
// 父级 htmlData 优先；宿主自载（htmlData 为空）时用宿主 provide 的 render 溯源
const _injectedTbSrc = inject<Ref<TbSourceCodes | null> | null>('tbSourceCodes', null)
const tbSourceCodes = computed(() => extractTbSourceCodes(props.htmlData) ?? _injectedTbSrc?.value ?? null)

// ─── 科目口径单一真源（render 下发的 tb_source_codes 优先，常量只作兜底 + 展示） ───
// 🔴 改造前本文件写死 `1717` —— 全库两张科目表都无此码（标准码 1704，account_chart 实证），
//    既让「带入调整」拉不到任何分录，又把审定数回写到不存在的科目。
//    现按本项目报表取数口径取码；render 未下发时退回标准码 1704；
//    render 明确下发「本项目没有该科目」时为空（不带入、不发布，不往不存在的科目写数）。
const i2QueryCodes = computed(() => (
  iCycleAccountAbsent(tbSourceCodes.value, 'I2') ? [] : iCycleQueryCodes(tbSourceCodes.value, 'I2')
))
const i2AccountCode = computed(() => i2QueryCodes.value[0] || '')
const i2CodesText = computed(() => (i2QueryCodes.value.length ? i2QueryCodes.value.join('、') : '无对应科目'))
const i2SubjectLabel = computed(() => {
  const name = iCycleSpec('I2')?.accountName || '开发支出'
  return i2QueryCodes.value.length ? `${name}(${i2QueryCodes.value.join('、')})` : name
})

const storedTbData = computed<I2TbData>(() => {
  const raw = props.allResponses.get('I2-tb-data')
  if (raw && typeof raw === 'object') {
    const o = typeof (raw as any).remark === 'string'
      ? (() => { try { return JSON.parse((raw as any).remark) } catch { return raw } })()
      : raw
    return {
      unadjusted1717: Number((o as any).unadjusted1717) || 0,
      audited1717: Number((o as any).audited1717) || 0,
      aje1717: Number((o as any).aje1717) || 0,
      rje1717: Number((o as any).rje1717) || 0,
      accountCodes: Array.isArray((o as any).accountCodes) ? (o as any).accountCodes.map(String) : undefined,
    }
  }
  return { unadjusted1717: 0, audited1717: 0, aje1717: 0, rje1717: 0 }
})
/** 只读打开时按当前科目口径取到的数只放在本页，不写回 `I2-tb-data` */
const liveTbData = ref<I2TbData | null>(null)
const tbData = computed<I2TbData>(() => liveTbData.value ?? storedTbData.value)

const allResponsesRef = computed(() => props.allResponses)
const tbDataRef = computed(() => tbData.value)

// ─── TB 带入（I2-tb-data）：开发支出未审/审定/AJE/RJE，供上方 el-descriptions 展示与差异校验 ──
const isLoadingTb = ref(false)
async function handleLoadTb(silent = false): Promise<void> {
  if (!props.projectId) return
  const codes = i2QueryCodes.value
  if (!codes.length) {
    if (!silent) ElMessage.warning('本项目报表取数口径中没有开发支出科目，无法从试算表带入')
    return
  }
  isLoadingTb.value = true
  try {
    const tb: I2TbData = await fetchI2TbData(props.projectId, codes)
    if (props.isReadonly) {
      liveTbData.value = tb
      return
    }
    liveTbData.value = null
    await persistI2TbData(props.saveResponse, tb)
    if (!silent) ElMessage.success(`已从 TB 带入开发支出（${codes.join('、')}）数据`)
  } catch (err) {
    // 取不到不落库（原先失败也写全零并提示「已带入」）
    if (!silent) ElMessage.warning(`未能从 TB 带入：${tbErrorText(err)}`)
  } finally {
    isLoadingTb.value = false
  }
}

// ─── 显式发布门（publishToTb，复刻 D2/D4-1 范式） ──────────────────────────────
//
// spec: tb-writeback-explicit-publish-gate Task 13 / Req 1,2。
// 【I2 特例裁定】改造前 I2 靠 useI2Adjudication.onAfterSave **每次保存自动**回写 TB
// （走 per-wp 端点 `POST /api/workpapers/{wpId}/writeback-trial-balance`）。该处理：
//   (a) 不合规：普通保存即写 TB → 违反 Req 1；且 per-wp 端点后端无路由定义
//       （grep backend app 目录零命中），catch 吞 404 ⇒ 运行时实为 no-op（假回写）。
//   (b) 应并入统一显式发布门：现移除 onAfterSave 自动回写，改为用户显式二次确认 →
//       走统一 `POST /workpapers/{wpId}/audit-determination/publish-to-tb`（与其余 I 循环一致）。
// 开发支出为资产类科目（render 下发优先 → 兜底 1704），口径 balance。

const {
  rows, auditNote, auditConclusion, summary,
  totalRow, tbRow, diffRow, tbDiff, hasTbDiff, hasAjeApprox,
  publishing, publishToTb,
  addRow, removeRow, updateRow,
  seedFromDetail, syncAjeFromI23, applyTbToUnadj,
  save, saveAuditField,
} = useI2Adjudication({
  allResponses: allResponsesRef,
  tbData: tbDataRef,
  wpId: computed(() => props.wpId),
  accountCode: i2AccountCode,
  // 发布到试算表只在恰好映射一个科目时可用（审定表只有合计数，不能自动拆分）
  accountCodes: i2QueryCodes,
  saveResponses: props.saveResponse,
  // 普通保存不再自动回写 TB（Req 1）；TB 回写走显式发布门 publishToTb
})

// publishToTb 由 useI2Adjudication composable 提供（含确认弹窗 + 保存 + 发布到 TB），
// 不在此处重复定义 —— 重复声明会导致 SFC 编译器报 "has already been declared"。

const displayRows = computed(() => [
  ...rows.value.map((r) => ({ ...r, _footer: false })),
  { ...totalRow.value, _footer: true },
  { ...tbRow.value, _footer: true },
  { ...diffRow.value, _footer: true },
])

// ─── 从四表库带入未审数（消费 render 的 adjudication_prefill，按项目名匹配行） ───
//
// 🔴 改造前后端每次 render 都算并下发 `adjudication_prefill`，前端**零消费方**
//    （与 H 循环踩过的 dead output 同型）。I2 是六循环里唯一的**双期**结构：
//    同一行产 `beginUnadj` + `endUnadj` 两格。
const i2SeedLabelField = iCycleSeedSpec('I2')?.labelField ?? 'projectName'
const i2SeedRows = computed(() =>
  rows.value.map((r) => ({
    rowId: r.rowId,
    label: String((r as unknown as Record<string, unknown>)[i2SeedLabelField] ?? ''),
  })),
)
const {
  seeding: fourTableSeeding,
  hasPrefill: hasFourTablePrefill,
  hint: fourTableHint,
  pullFromFourTable,
} = useICycleAdjudicationSeeding({
  wpCode: 'I2',
  htmlData: computed(() => props.htmlData),
  rows: i2SeedRows,
  isReadonly: computed(() => Boolean(props.isReadonly)),
  readCell: (cell) => {
    const row = rows.value.find((r) => r.rowId === cell.rowKey)
    if (!row) return null
    const v = (row as unknown as Record<string, unknown>)[cell.field]
    return v == null || v === 0 ? null : Number(v)
  },
  // I2 用 `updateRow`（三参），非 `updateCell`
  applyCell: (cell) => updateRow(cell.rowKey, cell.field as never, cell.amount),
})

// ─── 从集中登记带入调整（开发支出，资产借方；单一「账项调整」列 endAdj，读实时值增量累加） ───
const bringInRows = computed(() =>
  rows.value.map((r) => ({ rowKey: r.rowId, name: r.projectName, aje: 0, rje: 0 })),
)
const {
  adjPull,
  visible: bringInVisible,
  rowOptions: bringInRowOptions,
  open: openBringInAdjustment,
  apply: onBringInApply,
} = useAdjudicationBringIn({
  projectId: computed(() => props.projectId) as any,
  year: useAuditContext().year as any,
  subjectPrefix: i2QueryCodes as any,
  direction: 'debit',
  subjectCode: i2AccountCode as any,
  wpCode: 'I2',
  subjectLabel: i2SubjectLabel as any,
  rows: bringInRows,
  // 单一「账项调整」列：aje/rje 净额均累加至 endAdj（读取实时值做增量累加）
  updateCell: (rowKey: string, _field: any, value: number) => {
    const row = rows.value.find((r) => r.rowId === rowKey)
    const live = Number(row?.endAdj) || 0
    updateRow(rowKey, 'endAdj', roundCents(live + value))
  },
  totalAudited: () => summary.value.endAudited,
})

function rowClassName({ row }: { row: any }) {
  if (row.projectName === '合计') return 'total-row'
  if (row.projectName === 'TB数据') return 'tb-row'
  if (row.projectName === '差异') return hasTbDiff.value ? 'diff-row-error' : 'diff-row'
  return ''
}

async function handleAddRow() {
  try {
    const { value } = await ElMessageBox.prompt('请输入研发项目名称', '新增项目', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      inputPlaceholder: '例如：课题1 / 数据资源',
    })
    if (value?.trim()) {
      addRow(value.trim())
      ElMessage.success('已添加项目')
    }
  } catch { /* cancelled */ }
}

function handleSeedI22() {
  const r = seedFromDetail()
  if (r.ok) ElMessage.success(r.message)
  else ElMessage.info(r.message)
}

function handleSyncI23() {
  const r = syncAjeFromI23()
  if (r.ok) {
    if (r.approx) ElMessage.warning(r.message)
    else ElMessage.success(r.message)
  } else {
    ElMessage.info(r.message)
  }
}

function handleApplyTb() {
  const r = applyTbToUnadj()
  if (r.ok) ElMessage.success(r.message)
  else ElMessage.info(r.message)
}

async function handleSave() {
  // 普通保存不写 TB（Req 1）；TB 回写走「发布到试算表」显式确认门
  await save()
  emit('save')
  ElMessage.success('审定表已保存，已通知附注刷新')
}

function handleReview() { openReviewDialog('I2-1-审定表') }

// ─── 导入导出（I2-1 审定表） ────────────────────────────────────────────────
const fileInputRef = ref<HTMLInputElement | null>(null)
const { isImporting, isExporting, exportTemplate, exportData, importData } = useI2ImportExport({
  wpId: computed(() => props.wpId),
  projectId: computed(() => props.projectId),
  onImported: () => emit('imported'),
})
const ieBusy = computed(() => isImporting.value || isExporting.value)

async function handleIeCommand(cmd: string) {
  if (cmd === 'export-template') await exportTemplate('I2-1')
  else if (cmd === 'export-data') await exportData('I2-1')
  else if (cmd === 'import-data') fileInputRef.value?.click()
}

async function onFileSelected(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (file) await importData(file, 'I2-1')
}

onMounted(() => {
  // 没有快照，或快照不是按当前科目口径取的（旧版按 1717 取、或报表取数口径改了）⇒ 重新带入
  if (!props.allResponses.get('I2-tb-data') || !isI2TbDataCurrent(storedTbData.value, i2QueryCodes.value)) {
    void handleLoadTb(true)
  }
})

function fmtAmount(value: number | null | undefined): string {
  return displayPrefs.fmtAmount(value)
}
</script>

<style scoped>
.i2-adjudication { font-size: var(--wp-font-size, 13px); padding: 16px; }
.section-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.section-title { font-size: 15px; font-weight: 600; color: #1f2937; }
.objective-alert { margin-bottom: 10px; }
.methodology-context {
  border-left: 4px solid #d97706; background: #fffbeb; padding: 10px 14px;
  margin-bottom: 12px; border-radius: 4px; font-size: 12px; color: #92400e; line-height: 1.7;
}
.tab-toolbar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 10px; }
.tb-display { margin-bottom: 10px; }
.action-bar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.aje-approx-alert { margin-bottom: 10px; }
.adj-cell { display: flex; flex-direction: column; gap: 2px; align-items: stretch; }
.adjudication-table { margin-bottom: 12px; }
.formula-col-header { border-bottom: 1px dashed #909399; cursor: help; }
.formula-value { color: #409eff; border-bottom: 1px dashed #c0c4cc; }
.footer-text { font-weight: 600; }
.warn-diff { color: #dc2626; font-weight: 700; }
.audit-note-card, .audit-conclusion-card { margin-top: 14px; }
.tips { margin-top: 8px; font-size: 12px; color: #1d4ed8; }
.tips ul { margin: 4px 0 0; padding-left: 18px; }
:deep(.total-row) { background: #f5f7fa !important; }
:deep(.tb-row) { background: #eff6ff !important; }
:deep(.diff-row) { background: #f0fdf4 !important; }
:deep(.diff-row-error) { background: #fef2f2 !important; }
</style>
