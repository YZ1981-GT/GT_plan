<template>
  <!-- 报表行穿透（合并试算 / 合并报表右键共用）：金额为空（取不到数）显示「空」，为 0 显示 0.00，两者分开（R10.3） -->
  <el-dialog v-model="drill.visible" :title="drill.title" width="920px" append-to-body destroy-on-close data-testid="ctb-drill">
    <div v-loading="drill.loading">
      <p v-if="drill.note" class="gt-ctb-drill-note" data-testid="ctb-drill-note">{{ drill.note }}</p>
      <p v-if="drill.composition" class="gt-ctb-drill-note gt-ctb-drill-composition" data-testid="ctb-drill-composition">
        合并审定数 {{ drill.composition.consolidated ?? '空' }} = 审定汇总 {{ drill.composition.individual ?? '空' }}
        + 已审批分录 {{ drill.composition.entries ?? '空' }}
      </p>
      <el-table v-if="drill.mode === 'entries'" :data="drill.lines" border size="small" max-height="420"
        empty-text="没有已审批分录取到该行" data-testid="ctb-drill-entries">
        <el-table-column prop="entry_no" label="分录编号" width="100" />
        <el-table-column label="类型" width="110" show-overflow-tooltip>
          <template #default="{ row }"><span data-testid="ctb-drill-type">{{ row.entry_type_label || row.entry_type }}</span></template>
        </el-table-column>
        <el-table-column prop="node_label" label="归属节点" min-width="140" show-overflow-tooltip />
        <el-table-column label="科目" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.account_code }} {{ row.account_name || '' }}</template>
        </el-table-column>
        <el-table-column label="借方" width="110" align="right">
          <template #default="{ row }">
            <span v-if="amountKind(row.debit) === 'blank'" class="gt-ctb-null">空</span>
            <span v-else-if="amountKind(row.debit) === 'zero'" class="gt-ctb-zero">0.00</span>
            <GtAmountCell v-else :value="row.debit" />
          </template>
        </el-table-column>
        <el-table-column label="贷方" width="110" align="right">
          <template #default="{ row }">
            <span v-if="amountKind(row.credit) === 'blank'" class="gt-ctb-null">空</span>
            <span v-else-if="amountKind(row.credit) === 'zero'" class="gt-ctb-zero">0.00</span>
            <GtAmountCell v-else :value="row.credit" />
          </template>
        </el-table-column>
        <el-table-column label="对该行贡献" width="120" align="right">
          <template #default="{ row }">
            <span v-if="amountKind(row.contribution) === 'blank'" class="gt-ctb-null" title="该行公式不能展开到科目">空</span>
            <span v-else-if="amountKind(row.contribution) === 'zero'" class="gt-ctb-zero">0.00</span>
            <GtAmountCell v-else :value="row.contribution" />
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="140" show-overflow-tooltip>
          <template #default="{ row }"><span data-testid="ctb-drill-desc">{{ row.description || '' }}</span></template>
        </el-table-column>
      </el-table>
      <el-table v-else :data="drill.individual" border size="small" max-height="420"
        empty-text="没有数据节点" data-testid="ctb-drill-individual">
        <el-table-column prop="node_label" label="数据节点" min-width="180" show-overflow-tooltip />
        <el-table-column label="所属上级" min-width="150" show-overflow-tooltip>
          <template #default="{ row }"><span data-testid="ctb-drill-parent">{{ row.parent_label || '' }}</span></template>
        </el-table-column>
        <el-table-column label="个别数" width="140" align="right">
          <template #default="{ row }">
            <span v-if="amountKind(row.amount) === 'blank'" class="gt-ctb-null" :data-testid="`ctb-drill-amount-${row.node_key}`">空</span>
            <span v-else-if="amountKind(row.amount) === 'zero'" class="gt-ctb-zero" :data-testid="`ctb-drill-amount-${row.node_key}`">0.00</span>
            <span v-else :data-testid="`ctb-drill-amount-${row.node_key}`"><GtAmountCell :value="row.amount" /></span>
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ row.reason || '' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="260" align="center">
          <template #default="{ row }">
            <template v-if="row.project_id">
              <el-button size="small" link type="primary" :data-testid="`ctb-drill-enter-${row.node_key}`"
                @click="emit('enter-project', { projectId: row.project_id, label: row.node_label })">进入项目</el-button>
              <!-- 跳到该企业单体报表并定位本行（单体报表页读 ?tab=&highlight=，spec consol-five-feature-closure R5） -->
              <el-button size="small" link type="primary" :data-testid="`ctb-drill-standalone-${row.node_key}`"
                @click="emit('open-standalone', { projectId: row.project_id, reportType: drill.reportType, rowCode: drill.rowCode })">单体报表</el-button>
              <!-- 高级查询（按该企业，target.project_id 覆盖路由项目，R5.1） -->
              <QueryDetailEntry variant="button" kind="report_row" label="高级查询" :year="year"
                :target="{ report_type: drill.reportType, row_code: drill.rowCode, project_id: row.project_id }"
                @opened="drill.visible = false" />
            </template>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="drill.total !== null" class="gt-ctb-drill-total" data-testid="ctb-drill-total">
        合计 <GtAmountCell :value="drill.total" />
        <span v-if="drill.cell !== null">（本表该格 <GtAmountCell :value="drill.cell" />）</span>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive } from 'vue'
import GtAmountCell from '@/components/common/GtAmountCell.vue'
import QueryDetailEntry from '@/components/query/QueryDetailEntry.vue'
import {
  drillConsolRowEntries,
  drillConsolRowIndividual,
  type ConsolDrillMeasure,
  type ConsolEntryDrillLine,
  type ConsolIndividualDrillRow,
} from '@/services/consolidationApi'
import { amountKind, sumAmounts } from '@/components/consolidation/composables/consolTrialView'

defineOptions({ name: 'ConsolRowDrillDialog' })

const props = defineProps<{ projectId: string; year: number | null }>()
const emit = defineEmits<{
  (e: 'enter-project', target: { projectId: string; label: string }): void
  (e: 'open-standalone', target: { projectId: string; reportType: string; rowCode: string }): void
}>()

export interface ConsolRowDrillRequest {
  rowCode: string
  rowName: string
  /** 行公式可线性展开（非线性行各数据节点之和不一定等于本格） */
  linear?: boolean
  /** individual = 各企业个别数；其余度量 = 分录穿透 */
  measure: string
  label: string
  nodeKey: string | null
  reportType: string
  /** 本表该格的值（显示「本表该格」用） */
  cell?: string | null
}

const drill = reactive({
  visible: false,
  loading: false,
  title: '',
  mode: 'entries' as 'entries' | 'individual',
  note: '',
  lines: [] as ConsolEntryDrillLine[],
  individual: [] as ConsolIndividualDrillRow[],
  total: null as string | null,
  cell: null as string | null,
  rowCode: '',
  reportType: '',
  /** 合并审定数列的完整构成（审定汇总 + 已审批分录 = 合并数） */
  composition: null as { individual: string | null; entries: string | null; consolidated: string | null } | null,
})

async function open(req: ConsolRowDrillRequest): Promise<void> {
  Object.assign(drill, {
    visible: true, loading: true, title: `${req.rowName} — ${req.label}`, note: '', composition: null,
    lines: [], individual: [], total: null, cell: req.cell ?? null, rowCode: req.rowCode, reportType: req.reportType,
    mode: req.measure === 'individual' ? 'individual' : 'entries',
  })
  try {
    if (req.measure === 'individual') {
      const res = await drillConsolRowIndividual(props.projectId, {
        rowCode: req.rowCode, nodeKey: req.nodeKey, year: props.year,
      })
      drill.individual = res?.rows || []
      drill.total = drill.individual.length ? sumAmounts(drill.individual.map((r) => r.amount)) : null
      if (req.linear === false) drill.note = '该行公式非线性，各数据节点的值之和不一定等于本表该格'
    } else {
      const res = await drillConsolRowEntries(props.projectId, {
        rowCode: req.rowCode, measure: req.measure as ConsolDrillMeasure, nodeKey: req.nodeKey, year: props.year,
      })
      drill.lines = res?.lines || []
      drill.total = res?.decomposable ? res.total : null
      drill.note = res?.note || ''
      if (req.measure === 'consolidated' && res?.decomposable) {
        drill.composition = {
          individual: res.individual_total ?? null, entries: res.total, consolidated: res.consolidated_total ?? null,
        }
      }
    }
  } catch {
    drill.visible = false
  } finally {
    drill.loading = false
  }
}

defineExpose({ open, drill })
</script>

<style scoped>
.gt-ctb-null { font-size: var(--gt-font-size-xs); color: var(--gt-color-wheat); }
.gt-ctb-zero { color: var(--gt-color-text-secondary); }
.gt-ctb-drill-note { margin: 0 0 8px; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); }
.gt-ctb-drill-composition { color: var(--gt-color-primary); }
.gt-ctb-drill-total { margin-top: 8px; text-align: right; font-size: var(--gt-font-size-sm); font-weight: 600; }
</style>
