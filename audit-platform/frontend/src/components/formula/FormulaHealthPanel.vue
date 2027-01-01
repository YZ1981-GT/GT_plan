<!--
  项目公式运行健康面板（六维度 + 一致性门禁执行统计）。
  六维度卡片 + 门禁执行统计。嵌入 FormulaDashboardDialog 的「项目公式运行健康（六维度）」折叠区。

  🔴 2026-12-06（spec 收口 P0-2）：本面板数据源 = ``GET /api/formula-health/{pid}/{y}``
  （``formula_health_service.compute_health``），六维度 = 推送覆盖率 / 推送成功率 /
  报表公式配置率 / 冲突待确认 / 表间审核通过率 / 报表过期率。
  **不要**与工具栏「📈 公式健康度」的 ``overall_health``（= 报表公式覆盖率，
  ``/api/projects/{pid}/formula-settings/health``）混为一谈 —— 两个接口两套分母。
-->
<template>
  <div v-loading="loading" class="gt-fh-panel">
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <div class="gt-fh-scope-note" data-testid="fh-scope-note">
      六维度综合口径（推送覆盖率 / 推送成功率 / 报表公式配置率 / 冲突待确认 / 报表表间审核通过率 / 报表过期率）；报表配置完整度见工具栏「报表配置覆盖」。
    </div>

    <!-- 健康度总分（六维度综合，非报表覆盖率） -->
    <div class="gt-fh-score">
      <span class="gt-fh-score-value" :style="{ color: scoreColor }">{{ overallScore == null ? '—' : `${overallScore}%` }}</span>
      <span class="gt-fh-score-label">项目公式运行健康（六维度）</span>
    </div>

    <!-- 六维度卡片 -->
    <div class="gt-fh-cards">
      <!-- 1. 推送覆盖率 -->
      <div class="gt-fh-card">
        <div class="gt-fh-card-title">推送覆盖率</div>
        <div class="gt-fh-card-value" :style="{ color: pctColor(pushCovPct) }">{{ pushCovPct }}%</div>
        <div class="gt-fh-card-desc">{{ pushCovDesc }}</div>
      </div>

      <!-- 2. 推送成功率 -->
      <div class="gt-fh-card">
        <div class="gt-fh-card-title">推送成功率</div>
        <div class="gt-fh-card-value" :style="{ color: pctColor(pushSuccPct) }">
          {{ data?.push_success_rate?.has_run ? pushSuccPct + '%' : '—' }}
        </div>
        <div class="gt-fh-card-desc">{{ pushSuccDesc }}</div>
      </div>

      <!-- 3. 公式配置率 -->
      <div class="gt-fh-card">
        <div class="gt-fh-card-title">报表公式配置率</div>
        <div class="gt-fh-card-value" :style="{ color: configPct == null ? 'var(--gt-color-text-tertiary)' : pctColor(configPct) }">
          {{ configPct == null ? '—' : `${configPct}%` }}
        </div>
        <div class="gt-fh-card-desc">{{ configDesc }}</div>
      </div>

      <!-- 4. 冲突待确认 -->
      <div class="gt-fh-card">
        <div class="gt-fh-card-title">冲突待确认</div>
        <div class="gt-fh-card-value" :style="{ color: pendingCount > 0 ? 'var(--gt-color-danger)' : 'var(--gt-color-success)' }">
          {{ pendingCount }}
        </div>
        <div class="gt-fh-card-desc">{{ pendingCount > 0 ? '需要处理' : '暂无冲突' }}</div>
      </div>

      <!-- 5. 表间审核通过率 -->
      <div class="gt-fh-card">
        <div class="gt-fh-card-title">报表表间审核通过率</div>
        <div class="gt-fh-card-value" :style="{ color: pctColor(crossCheckPct) }">
          {{ data?.cross_check_pass_rate?.has_results ? crossCheckPct + '%' : '—' }}
        </div>
        <div class="gt-fh-card-desc">{{ crossCheckDesc }}</div>
      </div>

      <!-- 6. 过期占比 -->
      <div class="gt-fh-card">
        <div class="gt-fh-card-title">报表过期率</div>
        <div class="gt-fh-card-value" :style="{ color: stalePct > 20 ? 'var(--gt-color-danger)' : stalePct > 5 ? 'var(--gt-color-wheat)' : 'var(--gt-color-success)' }">
          {{ stalePct }}%
        </div>
        <div class="gt-fh-card-desc">{{ staleDesc }}</div>
      </div>
    </div>

    <div class="gt-fh-gate" data-testid="formula-gate-execution">
      <div class="gt-fh-drill-title">一致性门禁执行情况</div>
      <el-alert v-if="gate && gate.available === false" type="error" :closable="false" show-icon title="门禁结果不可用" />
      <div v-else class="gt-fh-tags">
        <el-tag type="primary" effect="plain">已执行 {{ gate?.executed ?? 0 }}</el-tag>
        <el-tag type="warning" effect="plain">未执行 {{ gate?.not_executed ?? 0 }}</el-tag>
        <el-tag type="danger" effect="plain">不可用 {{ gate?.unavailable ?? 0 }}</el-tag>
        <el-tag type="info" effect="plain">不适用 {{ gate?.not_applicable ?? 0 }}</el-tag>
        <span class="gt-fh-card-desc">通过率 {{ gate?.pass_rate == null ? '—' : `${gate.pass_rate}%` }}</span>
      </div>
    </div>

    <!-- 推送覆盖率按循环下钻 -->
    <div v-if="cycles.length" class="gt-fh-drill">
      <div class="gt-fh-drill-title">推送覆盖率（按循环）</div>
      <el-table :data="cycles" size="small" border max-height="300">
        <el-table-column prop="label" label="循环" width="160" />
        <el-table-column label="接入率" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.not_needed ? 'info' : row.percentage >= 80 ? 'success' : row.percentage >= 50 ? 'warning' : 'danger'" size="small">
              {{ row.not_needed ? '不需推送' : row.percentage + '%' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="已接入/总数" width="120" align="center">
          <template #default="{ row }">
            {{ row.not_needed ? '—' : `${row.connected}/${row.total}` }}
          </template>
        </el-table-column>
        <el-table-column label="未接入编码" min-width="200">
          <template #default="{ row }">
            <span v-if="row.missing?.length" style="color: var(--gt-color-text-tertiary); font-size: var(--gt-font-size-xs);">
              {{ row.missing.join('、') }}
            </span>
            <span v-else-if="!row.not_needed" style="color: var(--gt-color-success);">全部接入</span>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '@/services/apiProxy'
import { formulaHealth } from '@/services/apiPaths/formula'
import { formulaErrorText } from '@/composables/formula/useFormulaSettings'

const props = defineProps<{
  projectId: string
  year: number
}>()

const data = ref<any>(null)
const loading = ref(false)
const error = ref('')

async function load() {
  if (!props.projectId || !props.year) return
  loading.value = true
  error.value = ''
  try {
    // 错误由本面板自己显示：请求带 _silent；原先 handleApiError(e, { silent: true }) 把对象当操作名、返回 void ⇒
    // 弹「[object Object]：…」且面板只剩「加载失败」（同 FormulaPushVerifyPanel 已修的写法，spec formula-fetch-followup 7.2）
    data.value = await api.get(formulaHealth.get(props.projectId, props.year), { _silent: true } as any)
  } catch (e: any) {
    error.value = formulaErrorText(e, '加载失败')
  } finally {
    loading.value = false
  }
}

watch(() => [props.projectId, props.year], load, { immediate: true })

// ── 计算属性 ──

const pushCovPct = computed(() => data.value?.push_coverage?.percentage ?? 0)
const pushCovDesc = computed(() => {
  const c = data.value?.push_coverage
  return c ? `${c.total_registered}/${c.total_codes} 个编码已接入` : ''
})

const pushSuccPct = computed(() => data.value?.push_success_rate?.success_rate ?? 0)
const pushSuccDesc = computed(() => {
  const r = data.value?.push_success_rate
  if (!r?.has_run) return '尚未推送'
  return `写入 ${r.written} / 跳过 ${r.skipped} / 保留 ${r.kept}`
})

const configPct = computed<number | null>(() => {
  const c = data.value?.formula_config_rate
  if (c?.available === false) return null
  return c?.coverage_rate ?? null
})
const configDesc = computed(() => {
  const c = data.value?.formula_config_rate
  if (c?.available === false) return c.message || '公式配置率无法读取'
  if (!c || c.coverage_rate == null) return '暂无配置数据'
  return `${c.with_formula}/${c.total_rows} 行已配置公式`
})

const pendingCount = computed(() => data.value?.pending_conflicts?.pending ?? 0)
const gate = computed(() => data.value?.consistency_gate_summary ?? null)

const crossCheckPct = computed(() => data.value?.cross_check_pass_rate?.pass_rate ?? 0)
const crossCheckDesc = computed(() => {
  const c = data.value?.cross_check_pass_rate
  if (!c?.has_results) return '尚未执行审核'
  return `通过 ${c.passed} / 失败 ${c.failed}`
})

const stalePct = computed(() => data.value?.stale_ratio?.report_stale_rate ?? 0)
const staleDesc = computed(() => {
  const s = data.value?.stale_ratio
  return s ? `${s.report_stale}/${s.report_total} 个报表行过期` : ''
})

const cycles = computed(() => data.value?.push_coverage?.cycles ?? [])

const overallScore = computed<number | null>(() => {
  // 任一核心口径不可用或门禁尚未形成结论时不打健康分，避免把未知按 100 分。
  if (configPct.value == null || !data.value?.cross_check_pass_rate?.has_results
    || gate.value?.available === false || !gate.value?.executed || (gate.value?.unavailable ?? 0) > 0) return null
  // 综合评分 = 六维度加权平均
  const w = [
    { v: pushCovPct.value, w: 0.2 },
    { v: pushSuccPct.value, w: 0.2 },
    { v: configPct.value, w: 0.2 },
    { v: pendingCount.value === 0 ? 100 : Math.max(0, 100 - pendingCount.value * 10), w: 0.1 },
    { v: data.value.cross_check_pass_rate.pass_rate ?? 0, w: 0.15 },
    { v: 100 - stalePct.value, w: 0.15 },
  ]
  return Math.round(w.reduce((sum, i) => sum + i.v * i.w, 0))
})

const scoreColor = computed(() => {
  const s = overallScore.value
  if (s == null) return 'var(--gt-color-text-tertiary)'
  if (s >= 80) return 'var(--gt-color-success)'
  if (s >= 50) return 'var(--gt-color-wheat)'
  return 'var(--gt-color-danger)'
})

function pctColor(pct: number) {
  if (pct >= 80) return 'var(--gt-color-success)'
  if (pct >= 50) return 'var(--gt-color-wheat)'
  return 'var(--gt-color-danger)'
}
</script>

<style scoped>
.gt-fh-gate { margin-bottom: 16px; padding: 12px; border: 1px solid var(--gt-color-border-light); border-radius: 8px; }
.gt-fh-tags { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.gt-fh-panel { padding: 12px 0; }
.gt-fh-score { text-align: center; margin-bottom: 16px; }
.gt-fh-score-value { font-size: 48px; font-weight: 700; }
.gt-fh-score-label { display: block; font-size: var(--gt-font-size-sm); color: var(--gt-color-text-tertiary); }
.gt-fh-cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-bottom: 16px; }
.gt-fh-card { background: var(--gt-bg-overlay); border: 1px solid var(--gt-color-border-light); border-radius: 8px; padding: 12px; text-align: center; }
.gt-fh-card-title { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); margin-bottom: 4px; }
.gt-fh-card-value { font-size: 24px; font-weight: 600; }
.gt-fh-card-desc { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); margin-top: 2px; }
.gt-fh-drill { margin-top: 8px; }
.gt-fh-drill-title { font-size: var(--gt-font-size-sm); font-weight: 600; margin-bottom: 8px; }
.gt-fh-scope-note { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); margin-bottom: 8px; line-height: 1.6; }
</style>
