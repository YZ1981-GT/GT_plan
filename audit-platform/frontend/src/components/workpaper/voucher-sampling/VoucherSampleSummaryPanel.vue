<template>
  <div class="summary-panel" data-testid="ledger-summary-panel">
    <p class="summary-panel__note">
      AI 小结按抽凭表汇总样本笔数、金额覆盖、异常与错报上限，单独保存，不写进底稿结论栏；状态始终是待复核。
    </p>
    <el-table :data="items" size="small" max-height="420" data-testid="ledger-summary-table">
      <el-table-column prop="wp_code" label="底稿" width="64" />
      <el-table-column prop="sheet_name" label="抽凭表" min-width="140" />
      <el-table-column label="状态" width="150">
        <template #default="{ row }">
          <span v-if="row.loading" class="summary-panel__muted">读取中…</span>
          <span v-else-if="!row.summary" class="summary-panel__muted" data-testid="ledger-summary-status">未生成</span>
          <span v-else data-testid="ledger-summary-status">
            <el-tag size="small" type="warning">{{ row.summary.review_status || '待复核' }}</el-tag>
            <el-tag v-if="isDraft(row)" size="small" effect="plain">草稿</el-tag>
          </span>
        </template>
      </el-table-column>
      <el-table-column label="小结" min-width="320" show-overflow-tooltip>
        <template #default="{ row }">
          <span data-testid="ledger-summary-text">{{ row.summary?.conclusion_message || '' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="170" fixed="right">
        <template #default="{ row }">
          <el-button
            link type="primary" size="small" :loading="row.busy" :disabled="anyBusy && !row.busy"
            data-testid="ledger-summary-generate" @click="generate(row)"
          >{{ row.summary ? '重新生成' : '生成' }}</el-button>
          <el-button
            v-if="row.summary" link size="small" data-testid="ledger-summary-view" @click="view(row)"
          >查看</el-button>
          <el-button
            v-if="isDraft(row)" link type="success" size="small" :disabled="anyBusy"
            data-testid="ledger-summary-confirm" @click="confirm(row)"
          >确认</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '@/utils/http'
import { handleApiError } from '@/utils/errorHandler'

interface SummarySheet {
  wp_id: string
  wp_code: string
  sheet_name: string
  item_id: string
}

interface SummaryRecord {
  conclusion_message?: string
  review_status?: string
  conclusion_confirmed?: boolean
  generated_at?: string
  by?: string
}

interface Item extends SummarySheet {
  summary: SummaryRecord | null
  loading: boolean
  busy: boolean
}

const AI_DRAFT_PREFIX = '【AI 草稿】'
const props = defineProps<{ projectId: string; sheets: SummarySheet[]; batchIds?: string[] }>()
const items = ref<Item[]>([])
const base = computed(() => `/api/projects/${props.projectId}/sampling/ledger/drafts/sample-summary`)
const anyBusy = computed(() => items.value.some((item) => item.busy))

function isDraft(item: Item): boolean {
  return !!item.summary?.conclusion_message?.startsWith(AI_DRAFT_PREFIX)
}

async function readOne(item: Item) {
  item.loading = true
  try {
    const res = await http.get(base.value, {
      params: { wp_id: item.wp_id, item_id: item.item_id }, _silent: true, _dedupe: false,
    } as any)
    item.summary = (res.data?.summary ?? null) as SummaryRecord | null
  } catch {
    item.summary = null
  } finally {
    item.loading = false
  }
}

async function loadAll() {
  items.value = props.sheets.map((sheet) => ({ ...sheet, summary: null, loading: true, busy: false }))
  const queue = [...items.value]
  // 一次最多 4 个请求，抽凭表多时不一次打满
  await Promise.all(Array.from({ length: Math.min(4, queue.length) }, async () => {
    for (let item = queue.shift(); item; item = queue.shift()) await readOne(item)
  }))
}

watch(() => props.sheets.map((s) => `${s.wp_id}:${s.item_id}`).join('|'), () => { void loadAll() }, { immediate: true })

async function generate(item: Item) {
  item.busy = true
  try {
    const res = await http.post(base.value, {
      wp_id: item.wp_id, item_id: item.item_id, batch_ids: props.batchIds ?? [],
    }, { _silent: true, timeout: 180000 } as any)
    const data = res.data || {}
    if (!data.written) {
      ElMessage.warning(data.reason || '小结未写入')
      return
    }
    item.summary = data.summary ?? null
    ElMessage.success(data.disposition?.available
      ? '已生成小结草稿，发现异常：可在底稿行上用「异常处置」记入未更正错报或去调整分录'
      : '已生成小结草稿，状态待复核')
  } catch (e) {
    handleApiError(e, '生成抽凭小结')
  } finally {
    item.busy = false
  }
}

async function confirm(item: Item) {
  item.busy = true
  try {
    const res = await http.post(`${base.value}/confirm`, { wp_id: item.wp_id, item_id: item.item_id }, { _silent: true } as any)
    const data = res.data || {}
    if (!data.written) {
      ElMessage.warning(data.reason || '没有可确认的草稿')
      return
    }
    item.summary = data.summary ?? item.summary
    ElMessage.success('已确认，状态仍为待复核')
  } catch (e) {
    handleApiError(e, '确认抽凭小结')
  } finally {
    item.busy = false
  }
}

function view(item: Item) {
  const s = item.summary
  if (!s) return
  const who = [s.by, s.generated_at].filter(Boolean).join(' ')
  void ElMessageBox.alert(`${s.conclusion_message || ''}${who ? `\n\n生成：${who}` : ''}`, `${item.wp_code} ${item.sheet_name} 抽凭小结`, {
    confirmButtonText: '关闭', customStyle: { whiteSpace: 'pre-wrap' },
  }).catch(() => {})
}
</script>

<style scoped>
.summary-panel__note {
  margin: 0 0 6px;
  font-size: 12px;
  color: var(--gt-color-text-secondary, #606266);
}
.summary-panel__muted {
  color: var(--gt-color-text-tertiary, #909399);
}
</style>
