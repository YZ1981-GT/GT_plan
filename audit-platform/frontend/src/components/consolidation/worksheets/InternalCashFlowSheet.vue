<template>
  <div class="ws-sheet">
    <GtEditableTable
      ref="editableTableRef"
      v-model="rows"
      :columns="columns"
      :editable="true"
      :show-selection="true"
      :lazy-edit="false"
      :show-toolbar="true"
      :show-selection-bar="false"
      :show-summary="true"
      :summary-method="getSummary"
      :max-height="'calc(100vh - 280px)'"
      :default-row="mkEmpty"
    >
      <!-- 工具栏左侧：标题 -->
      <template #toolbar-left>
        <h3 class="ws-sheet-title">内部现金流抵消表</h3>
      </template>

      <!-- 工具栏右侧：导入导出+公式+保存 -->
      <template #toolbar-right>
        <el-button size="small" @click="$emit('open-formula', 'consol_internal_cashflow')">ƒx 公式</el-button>
        <el-button size="small" @click="exportCf">📥 导出模板</el-button>
        <el-button size="small" @click="exportCfData">📤 导出数据</el-button>
        <el-button size="small" @click="cfFileRef?.click()">📤 导入Excel</el-button>
        <el-button size="small" @click="$emit('save', rows)">💾 保存</el-button>
      </template>

      <!-- 自定义列：付款方（下拉选择） -->
      <template #col-payerCompany="{ row, editing }">
        <template v-if="editing">
          <div @click.stop @mousedown.stop>
            <el-select v-model="row.payerCompany" size="small" style="width:100%" placeholder="付款方" filterable>
              <el-option v-for="c in allCompanyOptions" :key="c.code" :label="c.name" :value="c.name" />
            </el-select>
          </div>
        </template>
        <span v-else>{{ row.payerCompany || '-' }}</span>
      </template>

      <!-- 自定义列：收款方（下拉选择） -->
      <template #col-receiverCompany="{ row, editing }">
        <template v-if="editing">
          <div @click.stop @mousedown.stop>
            <el-select v-model="row.receiverCompany" size="small" style="width:100%" placeholder="收款方" filterable>
              <el-option v-for="c in allCompanyOptions" :key="c.code" :label="c.name" :value="c.name" />
            </el-select>
          </div>
        </template>
        <span v-else>{{ row.receiverCompany || '-' }}</span>
      </template>

      <!-- 自定义列：付款方现金流项目（本项目合并现金流量表流出明细行，存行次编码） -->
      <template #col-payerItem="{ row, editing }">
        <template v-if="editing">
          <div @click.stop @mousedown.stop>
            <el-select :model-value="row.payerItemCode || ''" size="small" style="width:100%" placeholder="选择项目" filterable
              @update:model-value="(code: string) => pickItem(row, 'payer', code)">
              <el-option v-for="i in payerOptions" :key="i.row_code" :label="i.row_name" :value="i.row_code" />
            </el-select>
          </div>
        </template>
        <span v-else-if="row.payerItem && !row.payerItemCode && itemsLoaded" class="ws-diff-warn"
          :title="`「${row.payerItem}」不是本项目现金流量表的明细行`">{{ row.payerItem }}（请重新选择项目）</span>
        <span v-else>{{ row.payerItem || '-' }}</span>
      </template>

      <!-- 自定义列：收款方现金流项目（本项目合并现金流量表流入明细行，存行次编码） -->
      <template #col-receiverItem="{ row, editing }">
        <template v-if="editing">
          <div @click.stop @mousedown.stop>
            <el-select :model-value="row.receiverItemCode || ''" size="small" style="width:100%" placeholder="选择项目" filterable
              @update:model-value="(code: string) => pickItem(row, 'receiver', code)">
              <el-option v-for="i in receiverOptions" :key="i.row_code" :label="i.row_name" :value="i.row_code" />
            </el-select>
          </div>
        </template>
        <span v-else-if="row.receiverItem && !row.receiverItemCode && itemsLoaded" class="ws-diff-warn"
          :title="`「${row.receiverItem}」不是本项目现金流量表的明细行`">{{ row.receiverItem }}（请重新选择项目）</span>
        <span v-else>{{ row.receiverItem || '-' }}</span>
      </template>

      <!-- 自定义列：差异（计算列） -->
      <template #col-_diff="{ row }">
        <span :class="n(row.payerAmount) - n(row.receiverAmount) !== 0 ? 'ws-diff-warn' : 'ws-computed'">
          {{ fmt(n(row.payerAmount) - n(row.receiverAmount)) }}
        </span>
      </template>

      <!-- 底部左侧 -->
      <template #footer-left>
        <div class="ws-tip">
          <span>📋 <b>内部现金流抵消</b>：付款方选现金流出项目、收款方选流入项目。保存后在「合并抵消分录」页签生成「内部现金流量抵销」草稿，审批后同时冲减两行并进入合并现金流量表；付款与收款不一致时按较小金额抵销，生成前会让你确认。</span>
        </div>
      </template>
    </GtEditableTable>

    <input ref="cfFileRef" type="file" accept=".xlsx,.xls" style="display:none" @change="onCfFileSelected" />

  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useDisplayPrefsStore } from '@/stores/displayPrefs'
import { useExcelIO, type ExcelColumn } from '@/composables/useExcelIO'
import GtEditableTable, { type GtColumn } from '@/components/common/GtEditableTable.vue'
import { useDecimalCalc } from '@/composables/useDecimalCalc'
import { getCashFlowItems, type CashFlowItem } from '@/services/consolidationApi'

interface CompanyCol { name: string; code?: string; ratio: number }
interface CashFlowRow {
  payerCompany: string; receiverCompany: string
  payerItem: string; payerAmount: number|null
  receiverItem: string; receiverAmount: number|null
  /** 现金流量表行次编码（后端生成分录按它记行；旧数据只有名称时按名称补上） */
  payerItemCode?: string; receiverItemCode?: string
}

const props = defineProps<{
  companies: CompanyCol[]
  initialRows?: CashFlowRow[] | null
  projectId?: string
}>()
const emitCf = defineEmits<{
  (e: 'save', data: CashFlowRow[]): void
  (e: 'draft-change', data: CashFlowRow[]): void
  (e: 'open-formula', key: string): void
}>()

const displayPrefs = useDisplayPrefsStore()
const fmt = (v: any) => displayPrefs.fmt(v)
const n = (v: any) => Number(v) || 0
const { sub: decSub, sum: decSum } = useDecimalCalc()
const cfFileRef = ref<HTMLInputElement|null>(null)
const editableTableRef = ref<InstanceType<typeof GtEditableTable> | null>(null)

const allCompanyOptions = computed(() => [
  { name: '母公司', code: 'parent' },
  ...props.companies.map(c => ({ name: c.name, code: c.code || '' })),
])
// 项目 = 本项目合并现金流量表明细行（后端按「…流入 / 流出小计」公式给方向），与生成器同一来源
const cashFlowItems = ref<CashFlowItem[]>([])
const itemsLoaded = ref(false)
const payerOptions = computed(() => cashFlowItems.value.filter(i => i.direction === 'out'))
const receiverOptions = computed(() => cashFlowItems.value.filter(i => i.direction === 'in'))

function pickItem(row: CashFlowRow, side: 'payer' | 'receiver', code: string) {
  const item = cashFlowItems.value.find(i => i.row_code === code)
  if (side === 'payer') { row.payerItemCode = code; row.payerItem = item?.row_name || '' }
  else { row.receiverItemCode = code; row.receiverItem = item?.row_name || '' }
}

/** 旧数据 / 导入只有名称：按名称补编码（方向不对或对不上的留空，界面标红请重选） */
function withCodes(row: CashFlowRow): CashFlowRow {
  if (!itemsLoaded.value) return row
  const find = (name: string, dir: 'in' | 'out') => cashFlowItems.value.find(i => i.row_name === name && i.direction === dir)?.row_code
  return {
    ...row,
    payerItemCode: row.payerItemCode || (row.payerItem ? find(row.payerItem, 'out') : undefined),
    receiverItemCode: row.receiverItemCode || (row.receiverItem ? find(row.receiverItem, 'in') : undefined),
  }
}

async function loadItems() {
  if (!props.projectId) return
  try {
    cashFlowItems.value = await getCashFlowItems(props.projectId)
    itemsLoaded.value = true
    // 只有真补上了编码才回写（否则会把刚读回的已保存数据误报成「有未保存修改」）
    const coded = rows.value.map(withCodes)
    const changed = coded.some((row, i) => (
      row.payerItemCode !== rows.value[i].payerItemCode || row.receiverItemCode !== rows.value[i].receiverItemCode
    ))
    if (changed) rows.value = coded
  } catch {
    itemsLoaded.value = false
  }
}

const rows = ref<CashFlowRow[]>(
  props.initialRows?.map((row) => ({ ...row })) || [mkEmpty(), mkEmpty()],
)

watch(() => props.initialRows, (saved) => {
  rows.value = saved?.map((row) => withCodes({ ...row })) || [mkEmpty(), mkEmpty()]
}, { deep: true })
watch(() => props.projectId, () => { void loadItems() }, { immediate: true })
watch(rows, (value) => {
  emitCf('draft-change', value)
}, { deep: true })

function mkEmpty(): CashFlowRow {
  return {
    payerCompany: '', receiverCompany: '',
    payerItem: '', payerAmount: null,
    receiverItem: '', receiverAmount: null,
  }
}

// ── 列配置（声明式） ──────────────────────────────────────────────────────────
const columns: GtColumn[] = [
  { prop: 'payerCompany', label: '付款方', width: 130, fixed: 'left' },
  { prop: 'receiverCompany', label: '收款方', width: 130 },
  { prop: 'payerItem', label: '付款方现金流项目', width: 180 },
  { prop: 'payerAmount', label: '付款方金额', width: 130, align: 'right', editType: 'number' },
  { prop: 'receiverItem', label: '收款方现金流项目', width: 180 },
  { prop: 'receiverAmount', label: '收款方金额', width: 130, align: 'right', editType: 'number' },
  { prop: '_diff', label: '差异', width: 100, align: 'right', editable: false },
]

// ── Excel 导入导出 ────────────────────────────────────────────────────────────
const { exportTemplate: _exportTemplate, exportData: _exportData, onFileSelected: _onFileSelected } = useExcelIO()

const CF_COLS: ExcelColumn[] = [
  { key: 'payerCompany', header: '付款方', width: 22 },
  { key: 'receiverCompany', header: '收款方', width: 22 },
  { key: 'payerItem', header: '付款方现金流项目', width: 22 },
  { key: 'payerAmount', header: '付款方金额', width: 22 },
  { key: 'receiverItem', header: '收款方现金流项目', width: 22 },
  { key: 'receiverAmount', header: '收款方金额', width: 22 },
]

async function exportCf() {
  await _exportTemplate({
    columns: CF_COLS,
    fileName: '内部现金流抵消_模板.xlsx',
    includeNoteRow: false,
    existingData: rows.value.map(r => [
      r.payerCompany, r.receiverCompany, r.payerItem,
      r.payerAmount ?? '', r.receiverItem, r.receiverAmount ?? '',
    ]),
  })
}

async function exportCfData() {
  await _exportData({
    data: rows.value.filter(r => r.payerCompany || r.receiverCompany),
    columns: CF_COLS,
    sheetName: '内部现金流抵消',
    fileName: '内部现金流抵消_数据.xlsx',
    extraHeaders: ['差异'],
    extraDataFn: (r) => [n(r.payerAmount) - n(r.receiverAmount)],
  })
}

async function onCfFileSelected(e: Event) {
  await _onFileSelected(e, (result) => {
    let cnt = 0
    for (const r of result.rows) {
      if (!r['付款方']) continue
      rows.value.push(withCodes({
        payerCompany: String(r['付款方'] || ''),
        receiverCompany: String(r['收款方'] || ''),
        payerItem: String(r['付款方现金流项目'] || ''),
        payerAmount: r['付款方金额'] != null ? Number(r['付款方金额']) : null,
        receiverItem: String(r['收款方现金流项目'] || ''),
        receiverAmount: r['收款方金额'] != null ? Number(r['收款方金额']) : null,
      }))
      cnt++
    }
    ElMessage.success(`已导入 ${cnt} 条`)
  }, { skipRows: 1 })
}

// ── 合计行 ────────────────────────────────────────────────────────────────────

function getSummary({ columns: cols, data }: any) {
  const sums: string[] = []
  const sumFields = new Set(['payerAmount', 'receiverAmount'])
  cols.forEach((col: any, idx: number) => {
    if (idx === 0) { sums[idx] = '合计'; return }
    const prop = col.property
    if (prop && sumFields.has(prop)) {
      sums[idx] = fmt(Number(decSum(...data.map((r: any) => String(n(r[prop]))))))
    } else if (col.label === '差异') {
      sums[idx] = fmt(Number(decSum(...data.map((r: any) => decSub(String(n(r.payerAmount)), String(n(r.receiverAmount)))))))
    } else {
      sums[idx] = ''
    }
  })
  return sums
}
</script>

<style scoped>
.ws-sheet { padding: 0; position: relative; }
.ws-sheet-title { margin: 0; font-size: var(--gt-font-size-base); color: var(--gt-color-text-primary); }
.ws-tip { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); line-height: 1.5; }
.ws-section { margin-bottom: 16px; }
.ws-section-title { font-size: var(--gt-font-size-sm); font-weight: 600; color: var(--gt-color-primary); margin-bottom: 6px; padding: 6px 10px; background: var(--gt-color-primary-bg); border-radius: 4px; }
.ws-computed { color: var(--gt-color-primary); font-weight: 500; }
.ws-bold { font-weight: 700; }
.ws-diff-warn { color: var(--gt-color-wheat) !important; font-weight: 700 !important; }
.ws-table :deep(.el-input__inner) { text-align: right; font-size: var(--gt-font-size-xs); }
.ws-table :deep(.el-table__footer-wrapper td) { background: var(--gt-color-primary-bg) !important; font-weight: 700; color: var(--gt-color-primary); }
</style>
