<template>
  <div class="preview-samples" data-testid="batch-preview-samples">
    <ul class="preview-basis">
      <li v-if="row.seed != null">随机种子 {{ row.seed }}（填入本表参数的「随机种子」可重现同一批样本）</li>
      <template v-if="resolved">
        <li v-if="resolved.population_count != null">
          总体 {{ resolved.population_count }} 笔，金额 {{ money(resolved.population_amount) }}
        </li>
        <li v-if="thresholdText">{{ thresholdText }}</li>
        <li v-if="resolved.key_hits">
          命中关键项目 {{ resolved.key_hits }} 笔，已取 {{ resolved.key_taken ?? 0 }} 笔<template
            v-if="resolved.key_unchecked">，另有 {{ resolved.key_unchecked }} 笔超过原阈值未全查</template>
        </li>
        <li v-if="basis">
          剩余总体 {{ basis.rest_rows }} 笔、金额 {{ money(basis.rest_amount) }}；样本量表档
          {{ basis.bucket == null ? '最高档' : `≤ ${basis.bucket} 笔` }}，风险{{ riskText }}，代表性样本
          {{ resolved.sample_size_used ?? 0 }} 笔
        </li>
        <li v-if="cutoffText">{{ cutoffText }}</li>
        <li v-for="(note, i) in notes" :key="i" class="preview-note">{{ note }}</li>
        <li v-if="resolved.rule_version" class="preview-muted">规则版本 {{ resolved.rule_version }}</li>
      </template>
    </ul>
    <table v-if="samples.length" class="preview-table">
      <thead>
        <tr>
          <th>凭证日期</th><th>凭证号</th><th>科目</th><th>借贷</th><th class="num">金额</th>
          <th>选取原因</th><th>他稿已抽</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(s, i) in samples" :key="i">
          <td>{{ s.voucher_date || '—' }}</td>
          <td>{{ s.voucher_no || '—' }}</td>
          <td>{{ s.account_code || '—' }}</td>
          <td>{{ s.side === 'credit' ? '贷' : '借' }}</td>
          <td class="num">{{ money(s.amount) }}</td>
          <td>{{ sampleReasonLabel(s.reason) || '—' }}</td>
          <td>{{ (s.other_wp_codes || []).join('、') || '—' }}</td>
        </tr>
      </tbody>
    </table>
    <p v-else class="preview-muted">本表没有抽中样本。</p>
    <p v-if="row.samples_truncated" class="preview-muted">样本超过 200 笔，这里只列前 200 笔；确认写入按全部样本写。</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { formatAmount } from '@/utils/formatAmount'
import { sampleReasonLabel } from './samplingReasons'
import { RISK_LABELS, SIDE_LABELS, type Risk, type WindowSide } from './batchPlanModel'

export interface PreviewSample {
  voucher_date?: string | null
  voucher_no?: string | null
  account_code?: string | null
  side?: string | null
  amount?: string | number | null
  reason?: string | null
  other_wp_codes?: string[] | null
}
export interface PreviewRow {
  seed?: number | null
  samples?: PreviewSample[] | null
  samples_truncated?: boolean
  plan_resolved?: Record<string, any> | null
}

const props = defineProps<{ row: PreviewRow }>()

const resolved = computed(() => props.row.plan_resolved || null)
const samples = computed(() => props.row.samples || [])
const basis = computed(() => resolved.value?.size_basis || null)
const riskText = computed(() => RISK_LABELS[resolved.value?.risk as Risk] || '—')
const notes = computed<string[]>(() => {
  const own = resolved.value?.notes || []
  const post = (resolved.value?.post_pass?.notes || []).map((n: string) => `期后段：${n}`)
  return [...own, ...post]
})
const money = (v: unknown) => formatAmount(v as string | number | null | undefined) || '—'

const thresholdText = computed(() => {
  const r = resolved.value
  if (!r || r.threshold == null) return ''
  const source = r.threshold_source === 'pm' ? '实际执行的重要性 × 阈值系数'
    : r.threshold_source === 'top_n' ? '金额最大的 N 笔（项目未录重要性）' : '未设阈值'
  const raised = r.threshold_raised_from != null ? `，因超过上限由 ${money(r.threshold_raised_from)} 抬高` : ''
  return `关键项目阈值 ${money(r.threshold)}（${source}${raised}）`
})
const cutoffText = computed(() => {
  const c = resolved.value?.cutoff
  if (!c) return ''
  const window = Array.isArray(c.window) ? `${c.window[0]} 至 ${c.window[1]}` : ''
  const side = SIDE_LABELS[c.side as WindowSide] || ''
  const closing = c.closing_excluded ? `，已排除结转凭证 ${c.closing_excluded} 笔` : ''
  return `截止日 ${c.date}，取${side}窗口 ${window}${closing}`
})
</script>

<style scoped>
.preview-samples {
  margin: 6px 0 10px;
  padding: 8px 10px;
  font-size: 12px;
  background: var(--gt-color-fill-lighter, #fafafa);
  border-radius: 4px;
}
.preview-basis {
  margin: 0 0 6px;
  padding-left: 16px;
  color: var(--gt-color-text-secondary, #606266);
}
.preview-note { color: var(--gt-color-warning-dark-2, #b88230); }
.preview-muted { margin: 4px 0 0; color: var(--gt-color-text-tertiary, #909399); }
.preview-table {
  width: 100%;
  border-collapse: collapse;
}
.preview-table th,
.preview-table td {
  padding: 2px 6px;
  border-bottom: 1px solid var(--gt-color-border-lighter, #ebeef5);
  text-align: left;
  white-space: nowrap;
}
.preview-table th { background: var(--gt-bg-info, #f4f4f5); font-weight: normal; }
.preview-table .num { text-align: right; }
</style>
