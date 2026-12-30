<template>
  <el-dialog
    :model-value="modelValue"
    title="抽凭台账"
    width="1240px"
    append-to-body
    :close-on-click-modal="!busy"
    @update:model-value="(v: boolean) => emit('update:modelValue', v)"
  >
    <div class="ledger-bar">
      <el-radio-group v-model="scope" size="small" :disabled="busy" @change="load">
        <el-radio-button value="batches" :disabled="!batchIds?.length" data-testid="ledger-scope-batches">本次一键抽凭</el-radio-button>
        <el-radio-button value="all" data-testid="ledger-scope-all">全部抽凭底稿</el-radio-button>
      </el-radio-group>
      <el-button size="small" :disabled="busy" data-testid="ledger-summarize" @click="summarizeAll">刷新全部抽凭</el-button>
      <el-button v-if="jobId" size="small" type="danger" plain :disabled="busy" data-testid="ledger-undo" @click="undoBatch">
        撤销本次一键抽凭
      </el-button>
      <el-button size="small" :disabled="busy || !vouchers.length" data-testid="ledger-export" @click="exportLedger">导出 Excel</el-button>
      <el-button size="small" :disabled="busy || !vouchers.length" data-testid="ledger-upload" @click="pickFiles">上传电子凭证</el-button>
      <el-button size="small" type="primary" :disabled="busy || !recognizable.length" data-testid="ledger-recognize" @click="recognizeAll">
        一键识别填充
      </el-button>
      <el-button size="small" :disabled="busy || !vouchers.length" data-testid="ledger-adopt" @click="adoptYes">
        采纳「是」的建议
      </el-button>
      <el-checkbox v-model="onlyPending" size="small" :disabled="busy">只识别还没识别的</el-checkbox>
      <el-button size="small" type="danger" plain :disabled="busy || !selectedPlaces.length" data-testid="ledger-delete-selected" @click="deleteSelected">
        删除所选（{{ selectedPlaces.length }} 笔）
      </el-button>
      <el-input v-model="keyword" size="small" clearable placeholder="按凭证号、摘要、底稿筛选" class="ledger-search" />
      <input ref="fileInput" type="file" multiple hidden :accept="ACCEPT" data-testid="ledger-file-input" @change="onFiles" />
    </div>
    <p class="ledger-summary" data-testid="ledger-summary">{{ summaryText }}</p>
    <p v-if="recognizeProgress" class="ledger-summary" data-testid="ledger-recognize-progress">{{ recognizeProgress }}</p>

    <div v-if="fileRows.length" class="ledger-files" data-testid="ledger-files">
      <p>{{ filesText }}</p>
      <!-- 用普通表格：el-table 单元格里的下拉框会被表格编辑适配器换成纯文本格子，空着时看不出能选 -->
      <div class="ledger-files__scroll">
        <table class="ledger-file-table">
          <thead>
            <tr><th>文件</th><th>匹配</th><th>挂到凭证</th><th>说明</th></tr>
          </thead>
          <tbody>
            <tr v-for="(row, i) in fileRows" :key="i" data-testid="ledger-file-row">
              <td>{{ row.file.name }}</td>
              <td>
                <el-tag :type="row.status === 'matched' ? 'success' : row.status === 'unmatched' || row.status === 'duplicate' ? 'info' : 'warning'" size="small">
                  {{ MATCH_STATUS_LABELS[row.status] }}
                </el-tag>
              </td>
              <td>
                <el-select
                  v-if="row.status !== 'duplicate' && !(row.plan && row.plan.length > 1)"
                  v-model="row.voucherKey"
                  size="small"
                  filterable
                  clearable
                  placeholder="选择凭证（不选则跳过）"
                  :disabled="busy"
                  data-testid="ledger-file-voucher"
                  style="width: 100%"
                >
                  <el-option v-for="opt in optionsFor(row, voucherOptions)" :key="opt.key" :label="opt.label" :value="opt.key" />
                </el-select>
              </td>
              <td>
                <div>{{ row.result || row.reason }}</div>
                <div v-if="row.plan && row.plan.length > 1">
                  <div v-for="(group, gi) in row.plan" :key="gi" class="ledger-plan">
                    第 {{ group.pages.join('、') }} 页
                    <el-select
                      v-model="group.voucherKey"
                      size="small"
                      filterable
                      clearable
                      placeholder="按页选择凭证"
                      :disabled="busy"
                      data-testid="ledger-plan-voucher"
                    >
                      <el-option v-for="opt in optionsFor(row, voucherOptions)" :key="opt.key" :label="opt.label" :value="opt.key" />
                    </el-select>
                  </div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="ledger-files__actions">
        <el-button size="small" :disabled="busy" @click="fileRows = []">取消</el-button>
        <el-button size="small" type="primary" :loading="uploading" :disabled="!uploadableRows(fileRows).length || busy && !uploading" data-testid="ledger-upload-confirm" @click="uploadAll">
          确认挂载 {{ uploadableRows(fileRows).length }} 个
        </el-button>
      </div>
    </div>

    <el-tabs v-model="tab">
      <el-tab-pane :label="`待调取凭证清单（${filteredVouchers.length}）`" name="vouchers">
        <el-table
          v-loading="loading" :data="filteredVouchers" size="small" max-height="420" row-key="group_key" data-testid="ledger-vouchers"
          @selection-change="(rows: LedgerVoucher[]) => (selectedVouchers = rows)"
        >
          <el-table-column type="selection" width="36" :selectable="(row: LedgerVoucher) => deletable(row.places).length > 0" />
          <el-table-column type="expand">
            <template #default="{ row }">
              <el-table :data="row.places" size="small" class="ledger-places">
                <el-table-column prop="wp_code" label="底稿" width="64" />
                <el-table-column prop="sheet_name" label="抽凭表" min-width="130" />
                <el-table-column label="科目" min-width="140">
                  <template #default="{ row: p }">{{ p.account_code }} {{ p.account_name }}</template>
                </el-table-column>
                <el-table-column prop="side_label" label="借贷" width="52" />
                <el-table-column label="金额" width="130" align="right">
                  <template #default="{ row: p }">{{ fmtAmount(p.amount, 2, true) }}</template>
                </el-table-column>
                <el-table-column prop="source_label" label="来源" width="80" />
                <el-table-column prop="phase_label" label="阶段" width="56" />
                <el-table-column label="操作" width="176">
                  <template #default="{ row: p }">
                    <el-button link type="primary" size="small" data-testid="ledger-open-wp" @click="openWorkpaper(p)">打开底稿</el-button>
                    <el-button
                      link type="primary" size="small" :disabled="busy || !deletable([p]).length"
                      data-testid="ledger-draft-note" @click="draftNote(p)"
                    >生成检查记录</el-button>
                  </template>
                </el-table-column>
                <el-table-column label="核对" width="64">
                  <template #default="{ row: p }">{{ p.checked ? '已核对' : '未测' }}</template>
                </el-table-column>
                <el-table-column prop="status_label" label="备注" min-width="110" />
              </el-table>
            </template>
          </el-table-column>
          <el-table-column prop="voucher_date" label="凭证日期" width="108" class-name="ledger-nowrap" />
          <el-table-column label="凭证字号" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.voucher_type ? `${row.voucher_type}-${row.voucher_no}` : row.voucher_no }}</template>
          </el-table-column>
          <el-table-column prop="summary" label="摘要" min-width="200" show-overflow-tooltip />
          <el-table-column label="借方合计" width="150" align="right">
            <template #default="{ row }">{{ fmtAmount(row.debit_total, 2, true) }}</template>
          </el-table-column>
          <el-table-column label="涉及底稿" min-width="110" class-name="ledger-nowrap" show-overflow-tooltip>
            <template #default="{ row }">{{ row.wp_codes.join('、') }}</template>
          </el-table-column>
          <el-table-column label="抽中笔数" width="84" align="center">
            <template #default="{ row }">{{ row.places.length }}</template>
          </el-table-column>
          <el-table-column label="附件" width="90">
            <template #default="{ row }">
              <span v-if="!row.attachments.length" class="ledger-muted">未上传</span>
              <span v-else :title="row.attachments.map((a: any) => a.file_name).join('\n')">{{ row.attachments.length }} 份</span>
            </template>
          </el-table-column>
          <el-table-column label="识别" width="90">
            <template #default="{ row }">
              <el-tag v-if="row.recognition" size="small" :type="VERDICT_TAG[row.recognition.verdict]">{{ row.recognition.label }}</el-tag>
              <span v-else-if="row.attachments.length" class="ledger-muted">未识别</span>
            </template>
          </el-table-column>
          <el-table-column prop="status_label" label="备注" min-width="140" show-overflow-tooltip />
          <el-table-column label="操作" width="150" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.key" link type="primary" size="small" data-testid="ledger-ask-ai"
                @click="askVoucher(row)"
              >问 AI</el-button>
              <el-button
                v-if="voucherRoute(row)" link type="primary" size="small" data-testid="ledger-view-voucher"
                @click="router.push(voucherRoute(row)!)"
              >查看凭证</el-button>
              <el-button
                link type="danger" size="small" :disabled="busy || !deletable(row.places).length" data-testid="ledger-delete-voucher"
                @click="() => deleteRows(row.places, `凭证 ${row.label}`)"
              >删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane :label="`抽凭明细（${lines.length}）`" name="lines">
        <el-table
          v-loading="loading" :data="lines" size="small" max-height="420" data-testid="ledger-lines"
          @selection-change="(rows: LedgerPlace[]) => (selectedLines = rows)"
        >
          <el-table-column type="selection" width="36" :selectable="(row: LedgerPlace) => deletable([row]).length > 0" />
          <el-table-column prop="wp_code" label="底稿" width="64" />
          <el-table-column prop="sheet_name" label="抽凭表" min-width="130" />
          <el-table-column prop="voucher_date" label="凭证日期" width="108" class-name="ledger-nowrap" />
          <el-table-column prop="voucher_label" label="凭证字号" min-width="140" show-overflow-tooltip />
          <el-table-column label="科目" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.account_code }} {{ row.account_name }}</template>
          </el-table-column>
          <el-table-column prop="side_label" label="借贷" width="56" />
          <el-table-column label="金额" width="150" align="right">
            <template #default="{ row }">{{ fmtAmount(row.amount, 2, true) }}</template>
          </el-table-column>
          <el-table-column prop="summary" label="摘要" min-width="160" show-overflow-tooltip />
          <el-table-column prop="source_label" label="来源" width="80" />
          <el-table-column label="核对" width="64">
            <template #default="{ row }">{{ row.checked ? '已核对' : '未测' }}</template>
          </el-table-column>
          <el-table-column prop="status_label" label="备注" min-width="110" />
          <el-table-column label="操作" width="64" fixed="right">
            <template #default="{ row }">
              <el-button
                link type="danger" size="small" :disabled="busy || !deletable([row]).length" data-testid="ledger-delete-line"
                @click="() => deleteRows([row], `${row.wp_code} ${row.voucher_label}`)"
              >删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
      <el-tab-pane :label="`抽凭小结（${summarySheets.length}）`" name="summary" lazy>
        <VoucherSampleSummaryPanel :project-id="projectId" :sheets="summarySheets" :batch-ids="activeBatchIds" />
      </el-tab-pane>
    </el-tabs>

    <ul v-if="log.length" class="ledger-log" data-testid="ledger-log">
      <li v-for="(line, i) in log" :key="i">{{ line }}</li>
    </ul>
    <div v-if="askHost" class="ledger-ask" data-testid="ledger-ask-panel">
      <PlatformAiChatPanel :host="askHost" :visible="true" />
    </div>
    <template #footer>
      <span class="ledger-note">识别只把电子凭证说明写进抽凭表的支持性文件栏，不勾核对项、不下结论；删除会把行从底稿抽凭表里去掉。写入前请先关闭正在编辑的相关底稿。</span>
      <el-button :disabled="busy" @click="emit('update:modelValue', false)">关闭</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import PlatformAiChatPanel from '@/components/ai/PlatformAiChatPanel.vue'
import VoucherSampleSummaryPanel from './VoucherSampleSummaryPanel.vue'
import { buildVoucherHost } from '@/composables/useAiHostContext'
import { voucherViewRoute, workpaperSheetRoute } from './ledgerNavigation'
import { ElMessage, ElMessageBox } from 'element-plus'
import http, { downloadFile } from '@/utils/http'
import { newUuid } from '@/utils/uuid'
import { handleApiError } from '@/utils/errorHandler'
import { fmtAmount } from '@/utils/formatters'
import {
  MATCH_STATUS_LABELS,
  matchSummary,
  optionsFor,
  rowsFromStage,
  uploadableRows,
  type FileRow,
  type VoucherOption,
} from './voucherLedgerFiles'

interface LedgerPlace {
  wp_id: string
  item_id: string
  entry_id: string
  container: string
  index: number
  line_fp: string
  row_id: string
  status: string
  wp_code: string
  sheet_name: string
  account_code: string
  account_name: string
  side_label: string
  amount: string
  summary: string
  source_label: string
  phase_label: string
  checked: boolean
  status_label: string
}

interface LedgerVoucher {
  key: string | null
  group_key: string
  label: string
  voucher_date: string
  voucher_type: string
  voucher_no: string
  summary: string
  debit_total: string | null
  wp_codes: string[]
  places: LedgerPlace[]
  attachments: Array<{ id: string; file_name: string }>
  recognition: { verdict: string; label: string } | null
  status_label: string
}

interface Ledger {
  scope: string
  summary: {
    voucher_count: number
    line_count: number
    workpaper_count: number
    with_attachment: number
    recognized: Record<string, number>
    unresolved: number
    skipped_rows: number
    adopted_without_open?: number
    adopted_without_open_text?: string
  }
  vouchers: LedgerVoucher[]
}

const ACCEPT = '.pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp,.ofd,.xml,.zip'
const MAX_FILES = 500
const VERDICT_TAG: Record<string, 'success' | 'danger' | 'info'> = {
  consistent: 'success',
  inconsistent: 'danger',
  undetermined: 'info',
}

const props = defineProps<{ modelValue: boolean; projectId: string; batchIds?: string[]; jobId?: string }>()
const emit = defineEmits<{ (e: 'update:modelValue', value: boolean): void; (e: 'changed'): void }>()

const router = useRouter()
function openWorkpaper(place: LedgerPlace) {
  void router.push(workpaperSheetRoute(props.projectId, place.wp_id, place.sheet_name))
}
function voucherRoute(row: LedgerVoucher) {
  const account = row.places.find(place => place.account_code)?.account_code
  return voucherViewRoute(props.projectId, row.key, account)
}
const askKey = ref('')
function askVoucher(row: LedgerVoucher) {
  if (!row.key) return
  askKey.value = row.key
}
const askHost = computed(() => (
  askKey.value ? buildVoucherHost({ voucherKey: askKey.value, projectId: props.projectId }) : null
))
async function undoBatch() {
  if (!props.jobId || busy.value) return
  const accepted = await ElMessageBox.confirm(
    '只撤销本次写入、还没核对的行。已核对的行会保留。',
    '撤销本次一键抽凭',
    { type: 'warning', confirmButtonText: '撤销', cancelButtonText: '取消' },
  ).then(() => true, () => false)
  if (!accepted) return
  deleting.value = true
  try {
    const { data } = await http.post(`/api/projects/${props.projectId}/sampling/batch-jobs/${props.jobId}/undo`)
    const tables = (data?.tables ?? []) as Array<{ status: string; reason?: string; kept?: unknown[] }>
    const undone = tables.filter(row => row.status === 'undone').length
    const skipped = tables.filter(row => row.status !== 'undone')
    const kept = tables.reduce((n, row) => n + (row.kept?.length ?? 0), 0)
    let text = `已撤销 ${undone} 张表`
    if (kept) text += `，保留已核对 ${kept} 行`
    if (skipped.length) text += `，跳过 ${skipped.length} 张：` + skipped.map(row => row.reason || '').filter(Boolean).join('；')
    ElMessage.success(text)
    emit('changed')
    await load()
  } catch (e) {
    handleApiError(e, '撤销失败')
  } finally {
    deleting.value = false
  }
}

const scope = ref<'batches' | 'all'>('all')
const ledger = ref<Ledger | null>(null)
const loading = ref(false)
const uploading = ref(false)
const recognizing = ref(false)
const recognizeProgress = ref('')
const matching = ref(false)
const keyword = ref('')
const tab = ref('vouchers')
const onlyPending = ref(true)
const log = ref<string[]>([])
const fileRows = ref<FileRow[]>([])
const voucherOptions = ref<VoucherOption[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const deleting = ref(false)
const adopting = ref(false)
const drafting = ref(false)
const selectedVouchers = ref<LedgerVoucher[]>([])
const selectedLines = ref<LedgerPlace[]>([])

const base = computed(() => `/api/projects/${props.projectId}/sampling/ledger`)
const busy = computed(() => loading.value || uploading.value || recognizing.value || matching.value || deleting.value
  || adopting.value || drafting.value)
/** 当前页签勾选的抽凭表行（凭证清单页勾凭证 = 该凭证的全部行）。 */
const selectedPlaces = computed(() => deletable(
  tab.value === 'vouchers' ? selectedVouchers.value.flatMap((v) => v.places) : selectedLines.value,
))
const activeBatchIds = computed(() => (scope.value === 'batches' ? props.batchIds ?? [] : []))
const vouchers = computed(() => ledger.value?.vouchers ?? [])
const filteredVouchers = computed(() => {
  const k = keyword.value.trim()
  if (!k) return vouchers.value
  return vouchers.value.filter((v) =>
    [v.label, v.summary, v.voucher_no, ...v.wp_codes, ...v.places.flatMap((p) => [p.summary, p.sheet_name])]
      .some((s) => String(s || '').includes(k)))
})
const lines = computed(() => filteredVouchers.value.flatMap((v) =>
  v.places.map((p) => ({ ...p, voucher_date: v.voucher_date, voucher_label: v.voucher_type ? `${v.voucher_type}-${v.voucher_no}` : v.voucher_no }))))
const recognizable = computed(() => vouchers.value.filter((v) => v.key && v.attachments.length))
/** 台账里出现过的抽凭表（底稿 + 条目），抽凭小结按表生成 */
const summarySheets = computed(() => {
  const seen = new Map<string, { wp_id: string; wp_code: string; sheet_name: string; item_id: string }>()
  for (const p of vouchers.value.flatMap((v) => v.places)) {
    if (!p.item_id || p.status === 'row_missing') continue
    const key = `${p.wp_id}:${p.item_id}`
    if (!seen.has(key)) seen.set(key, { wp_id: p.wp_id, wp_code: p.wp_code, sheet_name: p.sheet_name, item_id: p.item_id })
  }
  return [...seen.values()].sort((a, b) => a.wp_code.localeCompare(b.wp_code) || a.sheet_name.localeCompare(b.sheet_name))
})

/** 台账行上生成检查记录草稿：按精确位置定位，服务端校验通过才写进底稿行。 */
async function draftNote(place: LedgerPlace) {
  if (busy.value) return
  drafting.value = true
  try {
    const res = await http.post(`${base.value}/drafts/check-note`, {
      wp_id: place.wp_id, entry_id: place.entry_id, container: place.container, index: place.index,
      line_fp: place.line_fp || '', row_id: place.row_id || '',
    }, { _silent: true, timeout: 180000 } as any)
    const data = res.data || {}
    if (!data.written) ElMessage.warning(data.reason || '检查记录未写入')
    else if (data.disposition?.available) {
      ElMessage.warning(`已写入 ${place.wp_code} 检查记录草稿，发现异常：打开底稿后可用本行「异常处置」记入未更正错报或去调整分录`)
    } else ElMessage.success(`已写入 ${place.wp_code} 检查记录草稿（带「【AI 草稿】」前缀），请打开底稿核对后确认`)
  } catch (e) {
    handleApiError(e, '生成检查记录')
  } finally {
    drafting.value = false
  }
}
const filesText = computed(() => matchSummary(fileRows.value))
const summaryText = computed(() => {
  const s = ledger.value?.summary
  if (!s) return loading.value ? '正在读取…' : ''
  const r = s.recognized || {}
  const parts = [
    `${s.voucher_count} 张凭证、${s.line_count} 笔，涉及 ${s.workpaper_count} 张底稿`,
    `已挂电子凭证 ${s.with_attachment} 张`,
    `识别：一致 ${r.consistent ?? 0}、不一致 ${r.inconsistent ?? 0}、无法判定 ${r.undetermined ?? 0}`,
  ]
  if (s.unresolved) parts.push(`${s.unresolved} 张没认出是哪张凭证`)
  if (s.skipped_rows) parts.push(`${s.skipped_rows} 行缺日期或凭证号未列入`)
  parts.push(s.adopted_without_open_text || `没打开过附件就采纳 ${s.adopted_without_open ?? 0} 笔`)
  return parts.join('；')
})

// 看板 ?open=ledger 挂载时弹窗已经打开。watch 默认不跑，台账会停在 0 张。
watch(() => props.modelValue, (open) => {
  if (!open) {
    askKey.value = ''
    return
  }
  scope.value = props.batchIds?.length ? 'batches' : 'all'
  fileRows.value = []
  log.value = []
  void load().then(() => { void resumeRecognizeJob() })
}, { immediate: true })

function params() {
  return activeBatchIds.value.length ? { batch_ids: activeBatchIds.value.join(',') } : {}
}

function failureText(error: unknown): string {
  const data = (error as { response?: { data?: { detail?: unknown; message?: unknown } } })?.response?.data
  const detail = data?.detail ?? data?.message
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message?: string }).message || '失败')
  return '失败'
}

async function load() {
  loading.value = true
  try {
    const res = await http.get(base.value, { params: params(), timeout: 180000 })
    ledger.value = res.data as Ledger
  } catch (e) {
    handleApiError(e, '读取抽凭台账')
  } finally {
    loading.value = false
  }
}

/** 底稿里还在的行才能删（「底稿中已无此行」只是日志记录）。 */
function deletable(places: LedgerPlace[]): LedgerPlace[] {
  return places.filter((p) => p.entry_id && p.status !== 'row_missing')
}

async function deleteSelected() {
  await deleteRows(selectedPlaces.value, `所选 ${selectedPlaces.value.length} 笔`)
}

async function deleteRows(places: LedgerPlace[], what: string) {
  const rows = deletable(places)
  if (!rows.length) return
  const checked = rows.filter((p) => p.checked).length
  const codes = [...new Set(rows.map((p) => p.wp_code))].join('、')
  const warn = checked ? `其中 ${checked} 笔已经核对过（有勾选、核对栏或结论），删除后这些核对内容一并丢失。` : ''
  try {
    await ElMessageBox.confirm(
      `将从底稿 ${codes} 的抽凭表里删除${what}（共 ${rows.length} 笔），台账同时去掉。${warn}请先关闭正在编辑的相关底稿。`,
      '删除抽凭凭证',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  deleting.value = true
  try {
    const res = await http.post(`${base.value}/rows/delete`, {
      rows: rows.map((p) => ({
        wp_id: p.wp_id, entry_id: p.entry_id, container: p.container, index: p.index,
        line_fp: p.line_fp || '', row_id: p.row_id || '',
      })),
      force: checked > 0,
    }, { timeout: 180000 })
    const data = res.data || {}
    const denied = data.denied?.length ? `；无编辑权限：${data.denied.join('、')}` : ''
    if (data.deleted) ElMessage.success(`${data.message}${denied}`)
    else ElMessage.warning(`${data.message}${denied}`)
    emit('changed')
  } catch (e) {
    handleApiError(e, '删除抽凭凭证')
  } finally {
    deleting.value = false
  }
  await load()
}

async function summarizeAll() {
  scope.value = 'all'
  await load()
}

async function exportLedger() {
  try {
    await downloadFile(`${base.value}/export`, { params: params(), fileName: '抽凭台账.xlsx' })
  } catch (e) {
    handleApiError(e, '导出抽凭台账')
  }
}

function pickFiles() {
  fileInput.value?.click()
}

async function onFiles(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  if (!files.length) return
  if (files.length > MAX_FILES) {
    ElMessage.warning(`一次最多 ${MAX_FILES} 个文件`)
    return
  }
  matching.value = true
  try {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    if (activeBatchIds.value.length) form.append('batch_ids', activeBatchIds.value.join(','))
    const res = await http.post(`${base.value}/attachments/stage`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 180000,
    })
    const data = res.data || {}
    voucherOptions.value = data.vouchers || []
    fileRows.value = rowsFromStage(data.items || [])
  } catch (e) {
    handleApiError(e, '暂存并识别电子凭证')
  } finally {
    matching.value = false
  }
}

async function uploadAll() {
  const rows = uploadableRows(fileRows.value)
  uploading.value = true
  let ok = 0
  try {
    for (const row of rows) {
      try {
        if (row.attachmentId && row.plan && row.plan.length > 1) {
          const res = await http.post(`${base.value}/attachments/stage/confirm`, {
            attachment_id: row.attachmentId,
            groups: row.plan.map((group) => ({ pages: group.pages, voucher_key: group.voucherKey })),
          }, { _silent: true } as any)
          const data = res.data || {}
          ok += data.items?.length || 1
          row.result = '已按页挂上'
        } else if (row.attachmentId) {
          const res = await http.post(`${base.value}/attachments/stage/confirm`, {
            attachment_id: row.attachmentId,
            voucher_key: row.voucherKey,
          }, { _silent: true } as any)
          const data = res.data || {}
          const mounted = data.items?.[0] || {}
          if (mounted.status === 'skipped') row.result = `跳过：${mounted.reason}`
          else {
            ok += 1
            row.result = `已挂到 ${(mounted.linked || []).join('、')}` + (mounted.denied?.length ? `；无编辑权限未挂：${mounted.denied.join('、')}` : '')
          }
        } else {
          const form = new FormData()
          form.append('file', row.file)
          form.append('voucher_key', row.voucherKey)
          const res = await http.post(`${base.value}/attachments`, form, {
            headers: { 'Content-Type': 'multipart/form-data' },
            timeout: 180000,
            _silent: true,
          } as any)
          const data = res.data || {}
          if (data.status === 'skipped') {
            row.result = `跳过：${data.reason}`
          } else {
            ok += 1
            row.result = `已挂到 ${(data.linked || []).join('、')}` + (data.denied?.length ? `；无编辑权限未挂：${data.denied.join('、')}` : '')
          }
        }
      } catch (e) {
        row.result = `失败：${failureText(e)}`
      }
    }
    ElMessage.success(`确认挂载 ${ok} 个电子凭证`)
  } finally {
    uploading.value = false
  }
  await load()
}

async function adoptYes() {
  adopting.value = true
  try {
    const res = await http.post(`${base.value}/adopt`, {
      mode: 'batch',
      batch_ids: activeBatchIds.value,
      rows: [],
    }, { timeout: 180000 })
    const data = res.data || {}
    const skipped = (data.skipped || []) as Array<{ reason?: string; voucher_no?: string }>
    const head = skipped.slice(0, 5).map((item) => {
      const who = item.voucher_no ? `${item.voucher_no}：` : ''
      return `${who}${item.reason || '跳过'}`
    })
    const extra = head.length ? `。跳过：${head.join('；')}` : ''
    if (data.adopted) ElMessage.success(`${data.message || '已采纳'}${extra}`)
    else ElMessage.warning(`${data.message || '没有可采纳的建议'}${extra}`)
    emit('changed')
  } catch (e) {
    handleApiError(e, '采纳核对建议')
  } finally {
    adopting.value = false
  }
  await load()
}

async function recognizeAll() {
  const targets = recognizable.value.filter((v) => !onlyPending.value || !v.recognition)
  if (!targets.length) {
    ElMessage.info('没有需要识别的凭证')
    return
  }
  try {
    await ElMessageBox.confirm(
      `将识别 ${targets.length} 张凭证的电子凭证，并把说明写进抽中它们的抽凭表行（支持性文件栏），不勾核对项。请先关闭正在编辑的相关底稿。`,
      '一键识别填充',
      { confirmButtonText: '开始识别', cancelButtonText: '取消', type: 'info' },
    )
  } catch {
    return
  }
  recognizing.value = true
  recognizeProgress.value = '正在提交识别任务…'
  log.value = []
  try {
    const res = await http.post(`${base.value}/recognize-job`, {
      voucher_keys: targets.map((v) => v.key),
      operation_id: newUuid(),
    }, { _silent: true } as any)
    const job = res.data as { job_id: string }
    await watchRecognizeJob(job.job_id)
  } catch (e) {
    recognizeProgress.value = ''
    handleApiError(e, '提交识别任务')
    recognizing.value = false
  }
}

async function resumeRecognizeJob() {
  try {
    const res = await http.get(`${base.value}/recognize-job`, { _silent: true, _background: true } as any)
    const job = (res.data as { job?: { job_id: string, status: string } | null }).job
    if (!job || ['succeeded', 'failed', 'cancelled'].includes(job.status) || recognizing.value) return
    recognizing.value = true
    await watchRecognizeJob(job.job_id)
  } catch {
    // 接不上进度不影响台账本身
  }
}

async function watchRecognizeJob(jobId: string) {
  const terminal = new Set(['succeeded', 'failed', 'cancelled'])
  try {
    for (;;) {
      const res = await http.get(`/api/projects/${props.projectId}/platform-jobs/${jobId}`, { _silent: true, _background: true } as any)
      const job = res.data as { status: string, progress_current: number, progress_total: number, progress_message: string | null, error_message: string | null }
      recognizeProgress.value = `${job.progress_current || 0}/${job.progress_total || 0} ${job.progress_message || job.status}`
      if (terminal.has(job.status)) {
        if (job.error_message) recognizeProgress.value += `。${job.error_message}`
        break
      }
      await new Promise((resolve) => setTimeout(resolve, 1500))
    }
  } catch (e) {
    handleApiError(e, '读取识别进度')
  } finally {
    recognizing.value = false
    await load()
  }
}
</script>

<style scoped>
.ledger-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.ledger-search {
  width: 220px;
  margin-left: auto;
}
.ledger-summary {
  margin: 10px 0 6px;
  font-size: 13px;
  color: var(--gt-color-text-secondary, #606266);
}
.ledger-files {
  margin-bottom: 10px;
  padding: 8px;
  border: 1px solid var(--gt-color-border, #dcdfe6);
  border-radius: 4px;
  font-size: 13px;
}
.ledger-files p {
  margin: 0 0 6px;
}
.ledger-files__scroll {
  max-height: 220px;
  overflow: auto;
}
.ledger-file-table {
  width: 100%;
  border-collapse: collapse;
}
.ledger-file-table th,
.ledger-file-table td {
  padding: 4px 8px;
  border-bottom: 1px solid var(--gt-color-border-lighter, #ebeef5);
  text-align: left;
}
.ledger-file-table th {
  font-weight: 600;
  background: var(--gt-color-fill-light, #f5f7fa);
}
.ledger-file-table td:nth-child(3) {
  width: 300px;
}
:deep(.ledger-nowrap .cell) {
  white-space: nowrap;
}
.ledger-files__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 6px;
}
.ledger-places {
  margin: 0 12px;
}
.ledger-muted {
  color: var(--gt-color-text-tertiary, #909399);
}
.ledger-ask {
  margin-top: 8px;
  max-height: 360px;
  overflow: auto;
}
.ledger-log {
  margin: 10px 0 0;
  padding-left: 18px;
  font-size: 13px;
  max-height: 140px;
  overflow: auto;
}
.ledger-note {
  float: left;
  font-size: 12px;
  color: var(--gt-color-text-tertiary, #909399);
  line-height: 32px;
}
.ledger-plan {
  margin-top: 4px;
  display: flex;
  align-items: center;
  gap: 6px;
}
</style>
