<template>
  <el-dialog
    :model-value="modelValue"
    title="一键抽凭"
    width="760px"
    class="batch-sampling-dialog"
    :close-on-click-modal="!running"
    :close-on-press-escape="!running"
    :show-close="!running"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <p class="batch-note">{{ note }}</p>
    <div class="batch-bar">
      <span>抽样方法</span>
      <el-select v-model="method" size="small" style="width: 160px" :disabled="running">
        <el-option label="随机" value="random" />
        <el-option label="货币单元（MUS）" value="mus" />
      </el-select>
      <span>每个科目抽</span>
      <el-input-number v-model="sampleSize" :min="1" :max="30" size="small" :disabled="running" />
      <span>笔</span>
    </div>
    <div class="batch-bar">
      <span>写入方式</span>
      <el-radio-group v-model="writeMode" :disabled="running">
        <el-radio value="append">追加，保留原样本</el-radio>
        <el-radio value="replace">重抽，替换未核对样本</el-radio>
      </el-radio-group>
    </div>
    <div v-if="targets.length" class="batch-note" data-testid="batch-target-summary">{{ summaryText }}</div>
    <div v-if="targets.length" class="batch-bar batch-filter-bar">
      <el-checkbox v-model="onlyReady" size="small" :disabled="running" data-testid="batch-only-ready">
        只看可抽取（{{ readyCount }}）
      </el-checkbox>
      <el-button size="small" :disabled="running || !readyCount" data-testid="batch-select-all-ready" @click="selectAllReady">
        全选可抽取（{{ readyCount }}）
      </el-button>
      <span v-if="selected.length" class="batch-selected-count">已选 {{ selected.length }} 张</span>
    </div>
    <div v-if="population.required" class="batch-mode" data-testid="batch-population-mode">
      <p>
        {{ population.workpaper_count }} 张底稿已有预审抽凭。年审请选择抽样范围，避免再覆盖预审期间。
      </p>
      <el-radio-group v-model="populationMode" :disabled="running">
        <el-radio value="remaining" :disabled="!population.remaining_available" data-testid="batch-population-remaining">
          只抽剩余期间
        </el-radio>
        <el-radio value="full_minus_interim" data-testid="batch-population-full">
          全年扣除预审已检样本
        </el-radio>
      </el-radio-group>
      <p v-if="!population.remaining_available" class="batch-empty">
        项目没有预审截止日，预审批次也没有期间信息，不能只抽剩余期间。
      </p>
    </div>
    <el-table
      ref="tableRef"
      v-loading="loading"
      :data="filteredTargets"
      row-key="item_id"
      size="small"
      max-height="360"
      class="batch-target-table"
      :header-cell-style="{ whiteSpace: 'nowrap', background: 'var(--gt-bg-info)', fontSize: 'var(--gt-font-size-xs)' }"
      @selection-change="onSelect"
    >
      <el-table-column type="selection" width="42" :selectable="canSelect" :reserve-selection="true" />
      <el-table-column prop="wp_code" label="底稿" width="84" />
      <el-table-column prop="sheet_name" label="抽凭表" min-width="120" />
      <el-table-column label="科目" min-width="180">
        <template #default="{ row }">
          {{ row.account_codes.join('、') || '未配置科目' }}
          <span v-if="row.account_name"> {{ row.account_name }}</span>
        </template>
      </el-table-column>
      <el-table-column label="抽凭条件" min-width="260">
        <template #default="{ row }">
          <span class="batch-tag">{{ row.population_status_label || (row.ready ? '待预检' : '未映射科目') }}</span>
          <span class="batch-reason">{{ row.population_reason || row.message }}</span>
          <el-button
            v-for="action in (row.actions || [])"
            :key="action.kind"
            link
            type="primary"
            size="small"
            @click="goFix(action)"
          >{{ action.label }}</el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="!loading && targets.length === 0" class="batch-empty">这个项目还没有可一键抽凭的底稿。</div>
    <div v-else-if="!loading && targets.length > 0 && readyCount === 0" class="batch-empty" data-testid="batch-no-ready">
      当前没有可预检的抽凭表，请先按上方提示处理未就绪原因（如导入明细账、补科目映射）。
    </div>
    <div v-else-if="!loading && onlyReady && filteredTargets.length === 0" class="batch-empty">没有可抽取的抽凭表。</div>
    <p v-if="canConfirm && previewFromLatest" class="batch-note batch-preview-time" data-testid="batch-preview-latest">
      这是上次预检结果<template v-if="previewAt">（{{ previewAtText }}）</template>；如抽样设置已变化，请重新预检。
    </p>
    <p v-if="receipt" class="batch-note" role="status">{{ receipt }}</p>
    <el-progress v-if="active && job" :percentage="Math.floor(100 * job.progress_current / Math.max(1, job.progress_total))" />
    <ul v-if="progress.length" class="batch-log">
      <li v-for="line in progress" :key="line.item_id">{{ line.wp_code }} {{ line.sheet_name }}：{{ line.message }}</li>
    </ul>
    <el-button v-if="canConfirm" type="primary" :disabled="running" @click="confirmPreview">
      按以上预检结果{{ previewAction }}（{{ progress.filter(row => row.ok && row.sample_count > 0).length }} 张出样表）
    </el-button>
    <!-- 本次抽凭台账（spec voucher-sampling-ledger-evidence R1.2）：跑完自动打开 -->
    <VoucherSamplingLedgerDialog v-model="ledgerOpen" :project-id="projectId" :batch-ids="runBatchIds" />
    <template #footer>
      <el-button :disabled="busy" @click="emit('update:modelValue', false)">{{ active ? '后台运行并关闭' : '关闭' }}</el-button>
      <el-button v-if="active" :disabled="busy || job?.cancel_requested" @click="cancelJob">取消任务</el-button>
      <el-button v-if="canRetry" :disabled="running" @click="retryJob">重试未完成表</el-button>
      <el-button :disabled="running || runBatchIds.length === 0" data-testid="batch-open-ledger" @click="ledgerOpen = true">
        查看本次抽凭台账
      </el-button>
      <el-button type="primary" :loading="running" :disabled="running || !selected.length" @click="run()">{{ writeMode === 'replace' ? '预检重抽' : '预检追加' }}（{{ selected.length }} 张表）</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { cancelPlatformJob, isPlatformJobFailed, isPlatformJobTerminal, retryPlatformJob, subscribePlatformJob,
  type PlatformJobSnapshot, type PlatformJobSubscription } from '@/services/platformJobs'
import { newUuid } from '@/utils/uuid'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '@/utils/http'
import { handleApiError } from '@/utils/errorHandler'
import VoucherSamplingLedgerDialog from './VoucherSamplingLedgerDialog.vue'

interface PopulationAction {
  kind: string
  label: string
  href: string
}
interface Target {
  wp_id: string
  wp_code: string
  item_id: string
  sheet_name: string
  wp_name: string
  account_name: string
  account_codes: string[]
  ready: boolean
  population_status?: string
  population_status_label?: string
  reason_code?: string
  message?: string
  population_reason?: string
  actions?: PopulationAction[]
  requires_final_population_mode?: boolean
}

interface PopulationMode {
  required: boolean
  default_mode: 'remaining' | 'full_minus_interim' | null
  workpaper_count: number
  remaining_available: boolean
}

const props = defineProps<{ modelValue: boolean; projectId: string }>()
const emit = defineEmits<{ (e: 'update:modelValue', value: boolean): void }>()
const router = useRouter()

function goFix(action: PopulationAction) {
  if (router) void router.push(action.href)
  else if (typeof window !== 'undefined') window.location.assign(action.href)
}

const loading = ref(false)
const busy = ref(false)
const job = ref<PlatformJobSnapshot | null>(null)
const active = computed(() => !!job.value && !isPlatformJobTerminal(job.value.status))
const running = computed(() => loading.value || busy.value || active.value)
const canRetry = computed(() => job.value && isPlatformJobFailed(job.value.status)
  && resultRows(job.value).filter(r => r.ok).length < job.value.progress_total)
let subscription: PlatformJobSubscription | undefined
let generation = 0
const note = ref('写入凭证检查表，核对项保持未测，不自动下审计结论。')
const targets = ref<Target[]>([])
const selected = ref<Target[]>([])
const tableRef = ref<any>(null)
const onlyReady = ref(false)
const previewAt = ref('')
const previewFromLatest = ref(false)
const readyCount = computed(() => targets.value.filter(t => t.ready).length)
const filteredTargets = computed(() => onlyReady.value ? targets.value.filter(t => t.ready) : targets.value)
const previewAtText = computed(() => {
  const raw = previewAt.value
  if (!raw) return ''
  const d = new Date(raw)
  return Number.isNaN(d.getTime()) ? raw : d.toLocaleString('zh-CN', { hour12: false })
})
const method = ref<'random' | 'mus'>('random')
const sampleSize = ref(5)
const writeMode = ref<'append' | 'replace'>('append')
const receipt = ref('')
const population = ref<PopulationMode>({
  required: false, default_mode: null, workpaper_count: 0, remaining_available: false,
})
const populationMode = ref<'remaining' | 'full_minus_interim'>('full_minus_interim')
const progress = ref<SampleResult[]>([])
/** 本次跑出的批次号：抽凭台账「本次一键抽凭」按它筛 */
const runBatchIds = ref<string[]>([])
const ledgerOpen = ref(false)
const targetStatusCounts = computed(() => {
  const counts: Record<string, number> = {}
  for (const target of targets.value) {
    const key = target.population_status || (target.ready ? 'pending_precheck' : 'unmapped')
    counts[key] = (counts[key] ?? 0) + 1
  }
  return counts
})
const summaryText = computed(() => {
  if (!targets.value.length) return ''
  const c = targetStatusCounts.value
  const parts = [`共 ${targets.value.length} 张抽凭表`]
  if (c.pending_precheck) parts.push(`待预检 ${c.pending_precheck} 张`)
  if (c.unmapped) parts.push(`未映射科目 ${c.unmapped} 张`)
  if (c.no_ledger) parts.push(`无项目本级明细账 ${c.no_ledger} 张`)
  if (c.no_ledger_rows) parts.push(`明细账无该科目分录 ${c.no_ledger_rows} 张`)
  if (c.no_balance) parts.push(`科目无余额/无分录 ${c.no_balance} 张`)
  if (c.filtered_zero) parts.push(`筛选后总体为零 ${c.filtered_zero} 张`)
  if (c.extractable) parts.push(`可抽取 ${c.extractable} 张`)
  return `${parts.join('，')}。未预检不代表可抽取；空抽表不替换原表。`
})
const EMPTY_STATUS_LABELS: Record<string, string> = {
  unmapped: '未映射科目',
  no_ledger: '无本级明细账',
  no_ledger_rows: '明细账无该科目分录',
  no_balance: '科目无余额/无分录',
  filtered_zero: '筛选后总体为零',
}
function emptyReasonSummary(rows: SampleResult[]): string {
  const counts: Record<string, number> = {}
  for (const row of rows) {
    if (row.sample_count) continue
    const key = row.population_status
    if (key && EMPTY_STATUS_LABELS[key]) counts[key] = (counts[key] ?? 0) + 1
  }
  const parts = Object.entries(EMPTY_STATUS_LABELS)
    .filter(([key]) => counts[key])
    .map(([key, label]) => `${label} ${counts[key]}`)
  return parts.length ? `（空抽原因：${parts.join('、')}）` : ''
}

async function selectAllReady() {
  await nextTick()
  for (const row of filteredTargets.value.filter(t => t.ready)) tableRef.value?.toggleRowSelection(row, true)
}

function invalidatePreview() {
  if (job.value?.operation !== 'voucher_sampling_preview' || active.value) return
  subscription?.close()
  subscription = undefined
  job.value = null
  progress.value = []
  previewAt.value = ''
  previewFromLatest.value = false
  receipt.value = '抽凭设置已变更，请重新预检'
}

watch([method, sampleSize, writeMode, populationMode], () => {
  if (props.modelValue) invalidatePreview()
})

function detach() {
  generation++
  subscription?.close()
  subscription = undefined
  job.value = null
  busy.value = false
  loading.value = false
  ledgerOpen.value = false
  previewAt.value = ''
  previewFromLatest.value = false
}
onBeforeUnmount(detach)
watch(() => [props.modelValue, props.projectId], () => {
  detach()
  if (props.modelValue) void load()
}, { immediate: true })

interface SampleResult {
  item_id: string; wp_code: string; sheet_name: string; message: string; ok: boolean
  sample_count: number; batch_id?: string; added?: number; kept?: number; replaced?: number
  preview?: boolean; write_mode?: 'append' | 'replace'; population_count?: number; amount_coverage_rate?: string
  sampling_method?: string; sample_size?: number; final_population_mode?: string
  population_status?: string; population_status_label?: string; reason_code?: string
  population_reason?: string; actions?: PopulationAction[]
}
function resultRows(snapshot: PlatformJobSnapshot): SampleResult[] {
  return Array.isArray(snapshot.result_ref?.rows) ? snapshot.result_ref.rows : []
}
function display(snapshot: PlatformJobSnapshot, notify: boolean) {
  if (snapshot.project_id !== props.projectId) return
  if (job.value?.job_id === snapshot.job_id && job.value.version > snapshot.version) return
  job.value = snapshot
  const rows = resultRows(snapshot)
  const preview = snapshot.operation === 'voucher_sampling_preview'
  progress.value = preview ? rows.map(r => {
    if (!r.ok) return r
    const coverage = r.amount_coverage_rate != null ? `，金额覆盖率 ${r.amount_coverage_rate}%` : ''
    const scope = r.final_population_mode === 'remaining' ? '剩余期间，' : r.final_population_mode === 'full_minus_interim' ? '全年扣除预审，' : ''
    const plan = r.sample_size == null ? '' : `${scope}${r.sampling_method === 'mus' ? 'MUS' : '随机'} ${r.sample_size} 笔，`
    const emptyReason = r.sample_count === 0 ? (r.population_reason || r.message) : ''
    const detail = emptyReason
      ? emptyReason
      : r.population_count === 0 && r.sample_count === 0
        ? '当前口径下总体为零，无符合条件的分录，原表不变'
        : r.message || `总体 ${r.population_count ?? '—'}，预计抽中 ${r.sample_count} 条，新增 ${r.added}、保留 ${r.kept}、替换 ${r.replaced}${coverage}`
    return { ...r, message: `${plan}${detail}` }
  }) : rows
  const ok = rows.filter(r => r.ok && Number.isInteger(r.sample_count) && r.sample_count >= 0)
  if (!preview) runBatchIds.value = ok.flatMap(r => r.sample_count && r.batch_id ? [r.batch_id] : [])
  const sheetCount = snapshot.progress_total
  if (active.value) {
    const label = snapshot.cancel_requested ? '正在取消，已完成表保留' : snapshot.progress_message || '等待后台执行'
    receipt.value = `${preview ? '后台预检，不写入底稿：' : ''}${label}（${snapshot.progress_current}/${sheetCount}）`
    return
  }
  subscription?.close()
  const failed = rows.length - ok.length
  const empty = ok.filter(r => !r.sample_count).length
  const emptyReasons = emptyReasonSummary(ok)
  const sum = (key: 'sample_count' | 'added' | 'kept' | 'replaced') => ok.reduce((n, r) => n + (r[key] ?? 0), 0)
  const status = snapshot.status === 'cancelled' ? '已取消' : isPlatformJobFailed(snapshot.status) ? '任务失败' : '已完成'
  receipt.value = `${status}：抽中 ${ok.length - empty}/${sheetCount} 张抽凭表，${sum('sample_count')} 条分录；新增 ${sum('added')}、保留 ${sum('kept')}、替换 ${sum('replaced')}；空抽 ${empty} 张${emptyReasons}、失败 ${failed} 张、未执行 ${sheetCount - rows.length} 张。核对项未测。${snapshot.error_message || ''}`
  if (preview) {
    if (snapshot.finished_at || snapshot.started_at) previewAt.value = snapshot.finished_at || snapshot.started_at || ''
    const atPrefix = previewFromLatest.value && previewAtText.value ? `上次预检（${previewAtText.value}）：` : ''
    receipt.value = `${atPrefix}${previewAction.value}预检${status}：${ok.length}/${sheetCount} 张表，预计新增 ${sum('added')} 条、保留 ${sum('kept')} 条、替换 ${sum('replaced')} 条，空抽 ${empty} 张${emptyReasons}、失败 ${failed} 张，未写入。${snapshot.error_message || ''}`
  }
  if (!notify) return
  if (snapshot.status !== 'succeeded' || failed || empty || rows.length !== sheetCount) ElMessage.warning(receipt.value)
  else ElMessage.success(receipt.value)
  if (!preview && runBatchIds.value.length) ledgerOpen.value = true
}
function track(snapshot: PlatformJobSnapshot, notify = true) {
  subscription?.close()
  const token = generation
  display(snapshot, notify)
  if (!active.value) return
  const current = () => token === generation && job.value?.job_id === snapshot.job_id && active.value
  subscription = subscribePlatformJob(props.projectId, snapshot, next => {
    if (current()) display(next, true)
  }, () => {
    if (current()) receipt.value = '进度连接中断，正在重连，请勿重复提交。'
  })
}
async function changeJob(retry: boolean) {
  if (!job.value || busy.value) return
  const token = generation
  const id = job.value.job_id
  busy.value = true
  try {
    const next = await (retry ? retryPlatformJob : cancelPlatformJob)(props.projectId, id)
    if (token === generation && job.value?.job_id === id) track(next)
  } catch (e) {
    if (token === generation) handleApiError(e, retry ? '重试未完成表' : '取消抽凭任务')
  } finally {
    if (token === generation) busy.value = false
  }
}
const cancelJob = () => changeJob(false)
const retryJob = () => changeJob(true)

function canSelect(row: Target) {
  return row.ready && !running.value
}

function onSelect(rows: Target[]) {
  selected.value = rows
}

async function load() {
  const token = generation
  targets.value = []
  loading.value = true
  receipt.value = ''
  writeMode.value = 'append'
  runBatchIds.value = []
  ledgerOpen.value = false
  progress.value = []
  selected.value = []
  previewAt.value = ''
  previewFromLatest.value = false
  try {
    const res = await http.get(`/api/projects/${props.projectId}/sampling/batch-targets`)
    if (token !== generation) return
    const data = res.data || {}
    previewFromLatest.value = data.latest_job?.operation === 'voucher_sampling_preview'
    if (data.latest_job) track(data.latest_job, false)
    targets.value = data.targets || []
    population.value = data.population_mode || {
      required: false, default_mode: null, workpaper_count: 0, remaining_available: false,
    }
    populationMode.value = population.value.default_mode === 'remaining' && population.value.remaining_available
      ? 'remaining'
      : 'full_minus_interim'
    if (data.note) note.value = data.note
  } catch (e) {
    if (token === generation) handleApiError(e, '读取可抽凭科目')
  } finally {
    if (token === generation) loading.value = false
  }
}

/** 后端错误可能是字符串，也可能是 {error_code, message}（如年审口径缺失的 422），放在 detail 或 message 里 */
function failureText(error: unknown): string {
  const data = (error as { response?: { data?: { detail?: unknown; message?: unknown } } })?.response?.data
  for (const value of [data?.detail, data?.message]) {
    if (typeof value === 'string' && value) return value
    if (value && typeof value === 'object' && 'message' in value) {
      const message = (value as { message?: unknown }).message
      if (typeof message === 'string' && message) return message
    }
  }
  return '失败'
}

const previewAction = computed(() => {
  const rows = job.value ? resultRows(job.value).filter(r => r.ok) : []
  if (!rows.length) return ''
  return rows.some(r => r.write_mode === 'replace') ? '重抽' : '追加'
})
const canConfirm = computed(() => {
  const current = job.value
  if (current?.operation !== 'voucher_sampling_preview' || current.status !== 'succeeded') return false
  const rows = resultRows(current)
  return rows.some(r => r.sample_count > 0) && rows.length === current.progress_total && new Set(rows.map(r => r.item_id)).size === rows.length
    && rows.every(r => r.ok && r.preview && r.item_id && ['append', 'replace'].includes(r.write_mode ?? '')
      && [r.sample_count, r.added, r.kept, r.replaced].every(n => n != null && Number.isInteger(n) && n >= 0))
})

async function confirmPreview() {
  if (running.value || !canConfirm.value || !job.value) return
  const token = generation
  const id = job.value.job_id
  const action = previewAction.value
  busy.value = true
  try {
    const accepted = await ElMessageBox.confirm(
      `${receipt.value}仅处理以上有出样的表，空抽表保持原样。不使用当前勾选或修改后的设置。${action === '重抽' ? '仅替换同阶段未核对样本。' : ''}`,
      action === '重抽' ? '确认重新抽凭' : '确认追加抽凭', { type: 'warning', confirmButtonText: `确认${action}`, cancelButtonText: '取消' },
    ).then(() => true, () => false)
    if (!accepted || token !== generation || job.value?.job_id !== id) return
    const { data } = await http.post(`/api/projects/${props.projectId}/sampling/batch-jobs/${id}/confirm`)
    if (token === generation) track(data)
  } catch (e) {
    if (token !== generation) return
    ElMessage.warning(`确认抽凭${failureText(e)}`)
    await load()
  } finally {
    if (token === generation) busy.value = false
  }
}

async function run() {
  if (running.value || !selected.value.length) return
  const projectId = props.projectId
  const mode = writeMode.value
  const batch = selected.value.map(target => ({
    write_mode: mode, wp_id: target.wp_id, item_id: target.item_id,
    sampling_method: method.value, sample_size: sampleSize.value,
    random_seed: Math.floor(Math.random() * 2147483647),
    ...(target.requires_final_population_mode ? { final_population_mode: populationMode.value } : {}),
  }))
  const token = generation
  busy.value = true
  try {
    const { data } = await http.post(`/api/projects/${projectId}/sampling/batch-jobs`, {
      operation_id: newUuid(), preview: true, targets: batch,
    })
    if (token === generation) { previewFromLatest.value = false; track(data) }
  } catch (e) {
    if (token !== generation) return
    handleApiError(e, '提交后台抽凭任务，请核对最新任务状态')
    await load()
  } finally {
    if (token === generation) busy.value = false
  }
}
</script>

<style scoped>
.batch-note {
  margin: 0 0 10px;
  font-size: 13px;
  color: var(--gt-color-text-secondary, #606266);
}
.batch-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  font-size: 13px;
}
.batch-mode {
  margin-bottom: 10px;
  font-size: 13px;
}
.batch-mode p {
  margin: 0 0 6px;
}
.batch-empty {
  margin-top: 8px;
  font-size: 13px;
  color: var(--gt-color-text-tertiary, #909399);
}
.batch-filter-bar { gap: 12px; }
.batch-selected-count { font-size: 12px; color: var(--gt-color-text-tertiary, #909399); }
.batch-preview-time { color: var(--gt-color-warning-dark-2, #b88230); }
.batch-target-table :deep(th .cell) { white-space: nowrap; }
:global(.batch-sampling-dialog) { max-width: 96vw; }
.batch-tag {
  display: inline-block;
  margin-right: 6px;
  padding: 0 6px;
  border-radius: 3px;
  font-size: 12px;
  line-height: 20px;
  color: var(--gt-color-text-secondary, #606266);
  background: var(--gt-color-fill-light, #f4f4f5);
}
.batch-reason {
  display: block;
  margin: 2px 0;
  font-size: 12px;
  color: var(--gt-color-text-secondary, #606266);
  white-space: normal;
  word-break: break-all;
}
.batch-log {
  margin: 10px 0 0;
  padding-left: 18px;
  font-size: 13px;
  max-height: 140px;
  overflow: auto;
}
</style>
