<script setup lang="ts">
/**
 * D2TabDetail — 明细表D2-2 (39列宽表)
 * 横向滚动, 固定前2列, 关联方橙色背景, 搜索过滤, 虚拟滚动>30行
 */
import { computed, h, inject, ref, toRef, watch, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useD2Detail, type DetailRow } from '../composables/useD2Detail'
import { useD2AiGenerate } from '../composables/useD2AiGenerate'
import { useD2TabImportExport } from '../composables/useD2TabImportExport'
import { useVirtualTable, type VirtualColumn } from '@/composables/useVirtualTable'
import { useAutoColumnWidth } from '@/composables/useAutoColumnWidth'
import { useContainerWidth } from '@/composables/useContainerWidth'
import type { AgingBand, AgingPreset } from '@/composables/useAgingConfig'
import GtReviewDot from '../GtReviewDot.vue'
import AgingConfigDialog from '../AgingConfigDialog.vue'
import { DisplayPrefs_Key } from '../composables/displayPrefsKey'
import { useDisplayPrefsStore } from '@/stores/displayPrefs'

const props = defineProps<{
  wpId: string
  projectId: string
  allResponses: Map<string, any>
  isReadonly: boolean
  relatedParties: string[]
  bsDate?: string
}>()

const { onExportTemplate, onExportData, onImportFile } = useD2TabImportExport(
  toRef(props, 'wpId') as Ref<string>,
  toRef(props, 'projectId') as Ref<string>,
  'D2-2',
)

const displayPrefs = inject(DisplayPrefs_Key, null) ?? useDisplayPrefsStore()

// 账龄段配置
const agingPreset = inject<Ref<AgingPreset>>('d2AgingPreset', ref('FIVE_YEAR') as Ref<AgingPreset>)
const agingDialogVisible = ref(false)

const AGING_PRESET_LABELS: Record<AgingPreset, string> = {
  THREE_YEAR: '3年段',
  FIVE_YEAR: '5年段',
  CUSTOM: '自定义',
}
const agingPresetLabel = computed(() => AGING_PRESET_LABELS[agingPreset.value] ?? agingPreset.value)

function onAgingConfigSaved(): void {
  agingDialogVisible.value = false
  // EventBus 会自动触发 useAgingConfig refresh，无需手动处理
}

// 复核对话集成 (Task 47.1)
const openReviewDialog = inject<((sectionId: string) => void) | null>('openReviewDialog', null)

function handleCellContextMenu(row: any, column: any, event: MouseEvent): void {
  if (!openReviewDialog) return
  event.preventDefault()
  const field = column?.property || 'unknown'
  const rowKey = row?.rowId || row?.seq || 'unknown'
  openReviewDialog(`D2-detail-${rowKey}-${field}`)
}

const {
  rows,
  filteredRows,
  totalRow,
  searchQuery,
  addRow,
  removeRow,
  updateCell,
  fillBlankClassification,
  blankClassificationCount,
  useVirtualScroll,
  importFromAuxBalance,
  importPostPaymentFromLedger,
  bands,
} = useD2Detail({
  wpId: toRef(props, 'wpId') as Ref<string>,
  projectId: toRef(props, 'projectId') as Ref<string>,
  allResponses: toRef(props, 'allResponses') as Ref<Map<string, any>>,
  isReadonly: toRef(props, 'isReadonly') as Ref<boolean>,
  relatedParties: toRef(props, 'relatedParties') as Ref<string[]>,
  bsDate: toRef(props, 'bsDate') as Ref<string>,
})

const browseMode = ref(true)
/** 速览表容器：宽度实测，替代原先写死的 1200（窄屏溢出、宽屏右侧留白） */
const tableWrapRef = ref<HTMLElement | null>(null)
const { width: tableWidth } = useContainerWidth(tableWrapRef, { fallback: 1200 })
const editPageSize = 50
const editCurrentPage = ref(1)
const pagedRows = computed(() => {
  if (!useVirtualScroll.value || browseMode.value) return filteredRows.value
  const start = (editCurrentPage.value - 1) * editPageSize
  return filteredRows.value.slice(start, start + editPageSize)
})

/**
 * 速览（el-table-v2）列宽按真实内容测算。
 *
 * 为什么必须算而不能写死：el-table-v2 的
 * `.el-table-v2:not(.is-dynamic) .el-table-v2__cell-text` 是
 * `white-space:nowrap + text-overflow:ellipsis`，列宽给不够就直接截断成
 * 「安徽省毕嘉医药有…」。改走 is-dynamic 动态行高能折行，但每行要实测高度，
 * 1000+ 行的虚拟滚动会明显掉帧，所以这里靠「列宽给足」解决。
 * 客户名称给到 260（全称基本装得下），仍超长的由 title 悬浮兜住。
 */
const AUTO_COLS = [
  { field: 'seq', header: '序号', type: 'text' as const, minWidth: 56, maxWidth: 56, noGrow: true },
  { field: 'customerName', header: '客户名称', type: 'text' as const, minWidth: 120, maxWidth: 260 },
  { field: 'companyCode', header: '公司代码', type: 'text' as const, maxWidth: 120 },
  { field: 'relationType', header: '关联方类型', type: 'text' as const, maxWidth: 130 },
  { field: 'priorAudited', header: '期初审定' },
  { field: 'currentUnadjusted', header: '期末未审' },
  { field: 'currentAudited', header: '期末审定' },
  { field: 'creditRiskClassification', header: '信用风险组合', type: 'text' as const, maxWidth: 140 },
  { field: 'isConfirmation', header: '函证', type: 'text' as const, minWidth: 56, maxWidth: 70, noGrow: true },
]

const { colWidth: autoW, totalWidth: autoTotalWidth } = useAutoColumnWidth({
  rows: filteredRows,
  columns: AUTO_COLS,
  formatter: (v) => displayPrefs.fmtAmount(Number(v) || 0),
  containerWidth: tableWidth,
})

const virtualColumns = computed<VirtualColumn[]>(() => {
  const fmt = (v: unknown) => displayPrefs.fmtAmount(Number(v) || 0)
  const numCol = (key: keyof DetailRow, title: string): VirtualColumn => ({
    key: String(key),
    dataKey: String(key),
    title,
    width: autoW(String(key)),
    align: 'right',
    cellRenderer: ({ cellData }) => h('span', { class: 'gt-amt' }, fmt(cellData)),
  })
  return [
    { key: 'seq', dataKey: 'seq', title: '序号', width: autoW('seq'), align: 'center' },
    {
      key: 'customerName',
      dataKey: 'customerName',
      title: '客户名称',
      width: autoW('customerName'),
      // 超出 maxWidth 的全称靠原生 title 兜住，避免只看到省略号
      cellRenderer: ({ cellData }) =>
        h('span', { title: cellData ? String(cellData) : undefined }, cellData ?? '-'),
    },
    { key: 'companyCode', dataKey: 'companyCode', title: '公司代码', width: autoW('companyCode') },
    { key: 'relationType', dataKey: 'relationType', title: '关联方类型', width: autoW('relationType') },
    numCol('priorAudited', '期初审定'),
    numCol('currentUnadjusted', '期末未审'),
    numCol('currentAudited', '期末审定'),
    {
      key: 'creditRiskClassification',
      dataKey: 'creditRiskClassification',
      title: '信用风险组合',
      width: autoW('creditRiskClassification'),
    },
    {
      key: 'isConfirmation',
      dataKey: 'isConfirmation',
      title: '函证',
      width: autoW('isConfirmation'),
      align: 'center',
      cellRenderer: ({ cellData }) => h('span', {}, cellData ? '是' : '-'),
    },
  ]
})

const { rowEventHandlers } = useVirtualTable({
  rows: filteredRows,
  columns: virtualColumns,
  width: tableWidth,
  height: 560,
  onRowDblclick: () => { browseMode.value = false },
})

const RELATION_OPTIONS = ['非关联方', '控股股东', '实际控制人', '其他关联方']
const CREDIT_RISK_OPTIONS = ['单项计提', '账龄组合', '客户类型组合']

const { generateAndConfirm, aiAvailable } = useD2AiGenerate(toRef(props, 'wpId'))
const importing = ref(false)
const detailNote = ref('')
const detailConclusion = ref('')

function loadDetailNote(): void {
  detailNote.value = props.allResponses.get('D2-detail-audit-note')?.remark || ''
  detailConclusion.value = props.allResponses.get('D2-detail-audit-conclusion')?.remark || ''
}
loadDetailNote()

// 从 Excel 侧回写（pull）后 allResponses 会被整体替换 —— 必须跟着刷新，
// 否则用户在 OO 里改了审计说明、切回结构化视图仍看到旧值（改了没生效的假象）。
watch(
  () => [
    props.allResponses.get('D2-detail-audit-note')?.remark,
    props.allResponses.get('D2-detail-audit-conclusion')?.remark,
  ],
  ([note, conclusion]) => {
    if ((note || '') !== detailNote.value) detailNote.value = note || ''
    if ((conclusion || '') !== detailConclusion.value) detailConclusion.value = conclusion || ''
  },
)

async function handleImportFromAux(): Promise<void> {
  if (props.isReadonly) return
  importing.value = true
  try {
    const result = await importFromAuxBalance(props.projectId, {
      // 与余额表不一致的行（手工改过 / 四表重新导入过）：问一次是否覆盖；覆盖后统一刷新按四表跟随
      confirmOverwrite: (names) => ElMessageBox.confirm(
        `${names.length} 户的期初未审 / 借方 / 贷方发生额与余额表不一致（如 ${names.slice(0, 3).join('、')}${names.length > 3 ? ' 等' : ''}）。`
          + '用余额表覆盖这三列？（分类、账龄、调整不动；选「保留」则只补空着的格）',
        '从余额表导入', { confirmButtonText: '用余额表覆盖', cancelButtonText: '保留', distinguishCancelAndClose: true, type: 'warning' },
      ).then(() => true, () => false),
    })
    // 截断时导入函数已弹出常驻警告，这里不再叠一条「导入完成」把它盖掉
    if (!result.truncated) ElMessage.success(`导入完成：新增 ${result.added} 行，更新 ${result.updated} 行`)
  } catch {
    ElMessage.error('从余额表导入失败')
  } finally {
    importing.value = false
  }
}

// 「信用风险组合方式」未填的行不进 D2-1 审定表任何分类（1260 行逐行下拉不现实）：选定后一次设置
const bulkClassification = ref('')
async function handleFillBlankClassification(): Promise<void> {
  const value = bulkClassification.value
  const count = blankClassificationCount.value
  if (!value || count === 0) return
  try {
    await ElMessageBox.confirm(
      `将「信用风险组合方式」未填的 ${count} 行全部设为「${value}」，D2-1 审定表与附注随之更新。已填的行不变。`,
      '批量设置信用风险组合方式', { confirmButtonText: '设置', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  ElMessage.success(`已设置 ${fillBlankClassification(value)} 行`)
  bulkClassification.value = ''
}

const fetchingPostPayment = ref(false)
async function handleImportPostPayment(): Promise<void> {
  if (props.isReadonly) return
  fetchingPostPayment.value = true
  try {
    await importPostPaymentFromLedger()
  } finally {
    fetchingPostPayment.value = false
  }
}

function saveDetailNote(): void {
  props.allResponses.set('D2-detail-audit-note', { item_id: 'D2-detail-audit-note', conclusion: null, remark: detailNote.value })
  window.dispatchEvent(new CustomEvent('d2:save-items', {
    detail: { items: [{ item_id: 'D2-detail-audit-note', conclusion: null, remark: detailNote.value }] },
  }))
}

function saveDetailConclusion(): void {
  props.allResponses.set('D2-detail-audit-conclusion', { item_id: 'D2-detail-audit-conclusion', conclusion: null, remark: detailConclusion.value })
  window.dispatchEvent(new CustomEvent('d2:save-items', {
    detail: { items: [{ item_id: 'D2-detail-audit-conclusion', conclusion: null, remark: detailConclusion.value }] },
  }))
}

async function onAiDetailNote(): Promise<void> {
  const content = await generateAndConfirm('detail-note', detailNote.value, {
    rowCount: rows.value.length,
    totalAudited: totalRow.value.currentAudited,
  }, 'AI 生成明细表说明')
  if (content) {
    detailNote.value = content
    saveDetailNote()
  }
}

async function onAiDetailConclusion(): Promise<void> {
  const content = await generateAndConfirm('detail-conclusion', detailConclusion.value, {
    rowCount: rows.value.length,
    totalAudited: totalRow.value.currentAudited,
  }, 'AI 生成明细表结论')
  if (content) {
    detailConclusion.value = content
    saveDetailConclusion()
  }
}

function getRowClassName({ row }: { row: DetailRow }): string {
  if (row.relationType && row.relationType !== '非关联方') return 'related-party-row'
  return ''
}

function handleEdit(row: DetailRow, field: string, value: any) {
  if (props.isReadonly) return
  updateCell(row.rowId, field, value)
}
</script>

<template>
  <div class="d2-tab-detail">
    <!-- 工具栏 -->
    <div class="tab-toolbar">
      <div class="toolbar-left">
        <!-- 账龄段配置 -->
        <el-tag
          :type="agingPreset === 'CUSTOM' ? 'warning' : 'info'"
          size="small"
          class="aging-preset-tag"
        >
          {{ agingPresetLabel }}
        </el-tag>
        <el-button size="small" @click="agingDialogVisible = true">
          账龄段设置
        </el-button>
        <el-divider direction="vertical" />
        <el-button size="small" type="success" :disabled="isReadonly" :loading="importing" @click="handleImportFromAux">
          从余额表导入
        </el-button>
        <el-tooltip content="从次年序时账取基准日后 1122 贷方收款，按客户归集填入期后回款（函证替代程序）" placement="top">
          <el-button size="small" type="warning" plain :disabled="isReadonly" :loading="fetchingPostPayment" @click="handleImportPostPayment">
            取期后回款
          </el-button>
        </el-tooltip>
        <el-button size="small" type="primary" :disabled="isReadonly" @click="addRow">
          添加客户
        </el-button>
        <template v-if="!isReadonly && blankClassificationCount > 0">
          <el-divider direction="vertical" />
          <el-select v-model="bulkClassification" size="small" placeholder="信用风险组合方式" style="width: 150px">
            <el-option v-for="opt in CREDIT_RISK_OPTIONS" :key="opt" :label="opt" :value="opt" />
          </el-select>
          <el-button size="small" :disabled="!bulkClassification" @click="handleFillBlankClassification">
            设置未填的 {{ blankClassificationCount }} 行
          </el-button>
        </template>
      </div>
      <div class="toolbar-right">
        <el-input
          v-model="searchQuery"
          placeholder="搜索客户名称..."
          size="small"
          clearable
          style="width: 200px"
        />
      </div>
    </div>

    <!-- 账龄段配置弹窗 -->
    <AgingConfigDialog
      v-model:visible="agingDialogVisible"
      :project-id="projectId"
      @config-saved="onAgingConfigSaved"
    />

    <!-- 虚拟滚动：速览 / 编辑切换 -->
    <div v-if="useVirtualScroll" class="virtual-toolbar">
      <el-alert type="info" :closable="false" class="virtual-hint">
        行数较多（{{ filteredRows.length }} 行）· {{ browseMode ? '虚拟滚动速览' : '表格编辑' }}模式 · 双击行可切换编辑
      </el-alert>
      <el-button size="small" @click="browseMode = !browseMode">
        {{ browseMode ? '切换表格编辑' : '切换虚拟速览' }}
      </el-button>
    </div>

    <!-- 速览表：容器宽度实测（ref），列宽按内容测算并铺满容器。
         v-if 必须留在这层 div 上 —— 下面的 el-table 靠 v-else 接力，
         若把 v-if 写在内层 el-table-v2 上会切断相邻关系导致模板编译失败。 -->
    <div
      v-if="useVirtualScroll && browseMode"
      ref="tableWrapRef"
      class="virtual-table-wrap"
    >
      <el-table-v2
        :columns="virtualColumns"
        :data="filteredRows"
        :width="autoTotalWidth"
        :height="560"
        :row-height="36"
        :header-height="40"
        :row-event-handlers="rowEventHandlers"
        fixed
        class="virtual-table"
      />
    </div>

    <!-- 主表（编辑模式或 ≤30 行） -->
    <el-table
      v-else
      :data="pagedRows"
      border
      stripe
      size="small"
      :row-class-name="getRowClassName"
      :max-height="600"
      style="width: 100%"
    >
      <el-table-column label="序号" width="68" fixed>
        <template #default="{ $index, row }">
          {{ $index + 1 }}<GtReviewDot row-prefix="D2-detail" :row-key="row.rowId" />
        </template>
      </el-table-column>
      <!-- 文本列统一用 min-width：el-table 只让 min-width 列参与剩余空间分配，
           写死 width 会锁死列宽，内容再长也不给（客户全称就被挤成省略号）。
           不用 table-layout="auto"：上游 issue #19737 未修，叠加 fixed 列会错位。 -->
      <el-table-column prop="customerName" label="客户名称" min-width="180" fixed>
        <template #default="{ row }">
          <el-input
            v-if="!isReadonly"
            :model-value="row.customerName"
            size="small"
            @update:model-value="(v: string) => handleEdit(row, 'customerName', v)"
          />
          <span v-else :title="row.customerName || undefined">{{ row.customerName }}</span>
        </template>
      </el-table-column>
      <el-table-column label="公司代码" min-width="96" fixed>
        <template #default="{ row }">
          <!-- 受控 el-input 必须接 update:model-value（同表「客户名称」列同款）：只接 @change 时
               Element Plus 每次按键后都把原生值拉回 prop ⇒ 根本输入不进去（真栈实测）。 -->
          <el-input
            v-if="!isReadonly"
            :model-value="row.companyCode"
            size="small"
            @update:model-value="(v: string) => handleEdit(row, 'companyCode', v)"
          />
          <span v-else>{{ row.companyCode || '-' }}</span>
        </template>
      </el-table-column>

      <!-- 关联方类型 -->
      <el-table-column label="关联方类型" min-width="120">
        <template #default="{ row }">
          <el-select
            v-if="!isReadonly"
            :model-value="row.relationType"
            size="small"
            @change="(v: string) => handleEdit(row, 'relationType', v)"
          >
            <el-option v-for="opt in RELATION_OPTIONS" :key="opt" :label="opt" :value="opt" />
          </el-select>
          <span v-else>{{ row.relationType }}</span>
        </template>
      </el-table-column>

      <!-- 期初 -->
      <el-table-column label="期初未审" min-width="110" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.priorUnadjusted ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'priorUnadjusted', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.priorUnadjusted) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="期初AJE" min-width="100" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.priorAje ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'priorAje', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.priorAje) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="期初RJE" min-width="100" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.priorRje ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'priorRje', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.priorRje) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="期初审定" min-width="110" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.priorAudited ?? 0" :controls="false" size="small" class="aging-input" style="font-weight: 600" @change="(v: number | undefined) => handleEdit(row, 'priorAudited', v ?? 0)" />
          <span v-else style="font-weight: 600">{{ displayPrefs.fmtAmount(row.priorAudited) }}</span>
        </template>
      </el-table-column>

      <!-- 期初审定账龄 -->
      <el-table-column label="期初审定账龄" align="center">
        <el-table-column v-for="band in bands" :key="'p-' + band.key" :label="band.label" min-width="95" align="right">
          <template #default="{ row }">
            <el-input-number v-if="!isReadonly" :model-value="row.agingPrior?.[band.key] ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, `agingPrior.${band.key}`, v ?? 0)" />
            <span v-else>{{ displayPrefs.fmtAmount(row.agingPrior?.[band.key] ?? 0) }}</span>
          </template>
        </el-table-column>
      </el-table-column>

      <!-- 本期发生 -->
      <el-table-column label="借方发生" min-width="110" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.debitOccurrence ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'debitOccurrence', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.debitOccurrence) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="贷方发生" min-width="110" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.creditOccurrence ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'creditOccurrence', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.creditOccurrence) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="期末余额" min-width="110" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.endBalance ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'endBalance', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.endBalance) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="重分类" min-width="100" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.reclassification ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'reclassification', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.reclassification) }}</span>
        </template>
      </el-table-column>

      <!-- 期末未审 -->
      <el-table-column label="期末未审" min-width="110" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.currentUnadjusted ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'currentUnadjusted', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.currentUnadjusted) }}</span>
        </template>
      </el-table-column>

      <!-- 期末未审账龄 -->
      <el-table-column label="期末未审账龄" align="center">
        <el-table-column v-for="band in bands" :key="'c-' + band.key" :label="band.label" min-width="95" align="right">
          <template #default="{ row }">
            <el-input-number v-if="!isReadonly" :model-value="row.agingCurrent?.[band.key] ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, `agingCurrent.${band.key}`, v ?? 0)" />
            <span v-else>{{ displayPrefs.fmtAmount(row.agingCurrent?.[band.key] ?? 0) }}</span>
          </template>
        </el-table-column>
      </el-table-column>

      <el-table-column label="期末AJE" min-width="100" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.currentAje ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'currentAje', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.currentAje) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="期末RJE" min-width="100" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.currentRje ?? 0" :controls="false" size="small" class="aging-input" @change="(v: number | undefined) => handleEdit(row, 'currentRje', v ?? 0)" />
          <span v-else>{{ displayPrefs.fmtAmount(row.currentRje) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="期末审定" min-width="110" align="right">
        <template #default="{ row }">
          <el-input-number v-if="!isReadonly" :model-value="row.currentAudited ?? 0" :controls="false" size="small" class="aging-input" style="font-weight: 600" @change="(v: number | undefined) => handleEdit(row, 'currentAudited', v ?? 0)" />
          <span v-else style="font-weight: 600">{{ displayPrefs.fmtAmount(row.currentAudited) }}</span>
        </template>
      </el-table-column>

      <!-- 期末审定账龄 -->
      <el-table-column label="期末审定账龄" align="center">
        <el-table-column v-for="band in bands" :key="'a-' + band.key" :label="band.label" min-width="95" align="right">
          <template #default="{ row }">
            <el-input-number
              v-if="!isReadonly"
              :model-value="row.agingAudited?.[band.key] ?? 0"
              :controls="false"
              size="small"
              class="aging-input"
              @change="(v: number | undefined) => handleEdit(row, `agingAudited.${band.key}`, v ?? 0)"
            />
            <span v-else class="audited-aging">{{ displayPrefs.fmtAmount(row.agingAudited?.[band.key] ?? 0) }}</span>
          </template>
        </el-table-column>
      </el-table-column>

      <!-- 信用风险组合方式 -->
      <el-table-column label="信用风险组合方式" min-width="160">
        <template #default="{ row }">
          <el-select
            v-if="!isReadonly"
            :model-value="row.creditRiskClassification"
            size="small"
            @change="(v: string) => handleEdit(row, 'creditRiskClassification', v)"
          >
            <el-option v-for="opt in CREDIT_RISK_OPTIONS" :key="opt" :label="opt" :value="opt" />
          </el-select>
          <span v-else>{{ row.creditRiskClassification }}</span>
        </template>
      </el-table-column>

      <el-table-column label="组合名称" min-width="110">
        <template #default="{ row }">{{ row.groupName || '-' }}</template>
      </el-table-column>
      <el-table-column label="函证" width="60" align="center">
        <template #default="{ row }">
          <el-tag
            v-if="row.isConfirmation"
            :class="{ 'confirmation-auto': (row as any)._confirmationAutoMarked }"
            type="success"
            size="small"
          >是</el-tag>
          <span v-else>-</span>
        </template>
      </el-table-column>

      <!-- 期后回款（可编辑 / 一键取数） -->
      <el-table-column label="期后回款" min-width="130" align="right">
        <template #default="{ row }">
          <el-input-number
            v-if="!isReadonly"
            :model-value="row.postPayment"
            :controls="false"
            :precision="2"
            size="small"
            style="width: 118px"
            @change="(v: number | undefined) => handleEdit(row, 'postPayment', v ?? 0)"
          />
          <span v-else>{{ displayPrefs.fmtAmount(row.postPayment) }}</span>
        </template>
      </el-table-column>

      <!-- 备注 -->
      <el-table-column label="备注" min-width="120">
        <template #default="{ row }">{{ row.remark || '-' }}</template>
      </el-table-column>

      <!-- 操作列 -->
      <el-table-column label="操作" width="70" fixed="right" v-if="!isReadonly">
        <template #default="{ row }">
          <el-button type="danger" link size="small" @click="removeRow(row.rowId)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 编辑模式分页 -->
    <div v-if="useVirtualScroll && !browseMode && filteredRows.length > editPageSize" class="edit-pagination">
      <el-pagination
        v-model:current-page="editCurrentPage"
        :page-size="editPageSize"
        :total="filteredRows.length"
        layout="prev, pager, next, jumper, ->, total"
        small
      />
    </div>

    <!-- 合计行 -->
    <div class="total-bar">
      <span class="total-label">合计</span>
      <span class="total-value">期初审定: {{ displayPrefs.fmtAmount(totalRow.priorAudited as number) }}</span>
      <span class="total-value">期末审定: {{ displayPrefs.fmtAmount(totalRow.currentAudited as number) }}</span>
      <span class="total-value">期后回款: {{ displayPrefs.fmtAmount(totalRow.postPayment as number) }}</span>
    </div>
    <!-- 审计说明（源模板 A29「三、审计说明：」，正文 30..32） -->
    <div class="audit-note-block">
      <div class="audit-note-header">
        <span>三、审计说明</span>
        <el-button v-if="aiAvailable && !isReadonly" size="small" type="primary" plain @click="onAiDetailNote">🤖 AI生成</el-button>
      </div>
      <el-input
        v-model="detailNote"
        type="textarea"
        :autosize="{ minRows: 3 }"
        :disabled="isReadonly"
        placeholder="明细表编制说明..."
        @change="saveDetailNote"
      />
    </div>

    <!-- 审计结论（源模板 A33「四、审计结论：」，正文 34..35） -->
    <div class="audit-note-block">
      <div class="audit-note-header">
        <span>四、审计结论</span>
        <el-button v-if="aiAvailable && !isReadonly" size="small" type="primary" plain @click="onAiDetailConclusion">🤖 AI生成</el-button>
      </div>
      <el-input
        v-model="detailConclusion"
        type="textarea"
        :autosize="{ minRows: 2 }"
        :disabled="isReadonly"
        placeholder="基于上述审计程序，对应收账款明细的审计结论..."
        @change="saveDetailConclusion"
      />
    </div>
  </div>
</template>

<style scoped>
.d2-tab-detail { padding: 12px; }
.d2-tab-detail :deep(.el-table) { font-size: 12px; }
.d2-tab-detail :deep(.el-table .cell) { font-size: 12px; }
.tab-header { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.tab-header h4 { margin: 0; font-size: 15px; }
.audit-objective { margin-bottom: 12px; }
.audit-objective :deep(p) { margin: 0; font-size: var(--wp-font-size, 13px); line-height: 1.6; }
.tab-toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
.toolbar-left { display: flex; gap: 8px; }
.toolbar-right { display: flex; align-items: center; }
.virtual-toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
.virtual-hint { margin-bottom: 0; flex: 1; }
/* 宽度由 ResizeObserver 实测，这里只提供测量基准（100%）与溢出兜底 */
.virtual-table-wrap { width: 100%; overflow-x: auto; }
.virtual-table { margin-bottom: 8px; }
/* 速览表金额列：与 el-table 侧一致的 Arial Narrow 等宽数字 */
.virtual-table :deep(.gt-amt) { font-variant-numeric: tabular-nums; }
.edit-pagination { margin: 8px 0; display: flex; justify-content: center; }
:deep(.related-party-row) { background-color: #fff7e6 !important; }
.aging-input { width: 100%; }
.total-bar {
  display: flex; gap: 24px; align-items: center;
  padding: 8px 12px; margin-top: 8px;
  background: #fafafa; border: 1px solid #ebeef5; border-radius: 4px;
  font-size: var(--wp-font-size, 13px);
}
.total-label { font-weight: 600; }
.total-value { color: #606266; }
.audited-aging { background: #e6f7ff; padding: 1px 4px; border-radius: 2px; }
.confirmation-auto { background: #b7eb8f !important; border-color: #52c41a !important; color: #135200 !important; }
.audit-note-block { margin-top: 16px; }
.audit-note-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; font-weight: 600; font-size: var(--wp-font-size, 13px); }
</style>
