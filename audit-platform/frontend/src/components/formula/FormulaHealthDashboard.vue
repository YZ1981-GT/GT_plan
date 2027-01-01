<!--
  报表公式配置概览 — 只表示配置完整度，不代表公式已执行或结果正确。

  spec: formula-management-enhancements · P1-4
  从 FormulaManagerDialog 的「📈 公式健康度」按钮打开（替代/增强 FormulaDashboardDialog）。

  🔴 2026-12-06（spec 收口 P0-2）：本面板的数据源是
  ``GET /api/projects/{pid}/formula-settings/health``，主指标 ``overall_health``
  就是**报表公式覆盖率**（标题行/叶子取数行不计入分母，合计行算分母）——
  与 ``FormulaHealthPanel`` 的六维度口径（``/api/formula-health/{pid}/{y}``）**不是同一套统计**。
  两个面板曾都叫「健康度」，同一个项目会显示两个不同的百分比。现分别命名：
  本面板 = 「报表公式配置概览」，公式看板内嵌的那个 = 「项目公式运行健康（六维度）」。
-->
<template>
  <el-dialog v-model="visible" title="报表公式配置概览" width="780px" top="4vh" append-to-body destroy-on-close>
    <div v-loading="loading" class="gt-fhd">
      <el-alert type="info" :closable="false" show-icon style="margin-bottom: 10px"
        title="口径：报表公式配置覆盖率（标题行 / 叶子取数行不计入分母）"
        description="本页只表示配置完整度，不代表公式已执行或结果正确。运行情况请打开「公式看板 → 项目公式运行健康（六维度）」。" />
      <!-- 顶部总览卡片 -->
      <div class="gt-fhd-overview">
        <div class="gt-fhd-metric">
          <div class="gt-fhd-metric-value" :style="{ color: overallColor }">{{ stats?.overall_health ?? '—' }}%</div>
          <div class="gt-fhd-metric-label">报表公式配置覆盖率</div>
        </div>
        <div class="gt-fhd-metric">
          <div class="gt-fhd-metric-value" style="color: var(--gt-color-primary);">{{ stats?.total_formulas ?? '—' }}</div>
          <div class="gt-fhd-metric-label">总公式数</div>
        </div>
        <div class="gt-fhd-metric" v-if="stats?.cross_check">
          <div class="gt-fhd-metric-value" :style="{ color: stats.cross_check.failed ? '#f56c6c' : '#67c23a' }">
            {{ stats.cross_check.pass_rate }}%
          </div>
          <div class="gt-fhd-metric-label">校验通过率</div>
        </div>
        <div class="gt-fhd-metric" v-if="stats?.push">
          <div class="gt-fhd-metric-value" :style="{ color: stats.push.conflict ? '#e6a23c' : '#67c23a' }">
            {{ stats.push.total }}
          </div>
          <div class="gt-fhd-metric-label">推送状态点</div>
        </div>
      </div>

      <!-- 报表域详情 -->
      <div v-if="stats?.report" class="gt-fhd-section">
        <div class="gt-fhd-section-title">报表公式</div>
        <div class="gt-fhd-bar-row">
          <span class="gt-fhd-bar-label">配置覆盖率</span>
          <el-progress :percentage="stats.report.coverage_percent" :color="overallColor" :stroke-width="12" style="flex: 1;" />
          <span class="gt-fhd-bar-num">{{ stats.report.with_formula }}/{{ stats.report.total }}</span>
        </div>
        <div class="gt-fhd-tags">
          <el-tag size="small" effect="plain">自动运算 {{ stats.report.by_category.auto_calc }}</el-tag>
          <el-tag size="small" type="warning" effect="plain">逻辑审核 {{ stats.report.by_category.logic_check }}</el-tag>
          <el-tag size="small" type="success" effect="plain">合理性 {{ stats.report.by_category.reasonability }}</el-tag>
          <el-tag size="small" type="info" effect="plain">未配置 {{ stats.report.without_formula }}</el-tag>
        </div>
      </div>

      <!-- 表间审核详情 -->
      <div v-if="stats?.cross_check" class="gt-fhd-section">
        <div class="gt-fhd-section-title">报表表间审核（历史结果）</div>
        <div class="gt-fhd-bar-row">
          <span class="gt-fhd-bar-label">通过率</span>
          <el-progress :percentage="stats.cross_check.pass_rate"
            :color="stats.cross_check.failed ? '#f56c6c' : '#67c23a'" :stroke-width="12" style="flex: 1;" />
          <span class="gt-fhd-bar-num">{{ stats.cross_check.passed }}/{{ stats.cross_check.total }}</span>
        </div>
        <div v-if="stats.cross_check.failed_rules.length" class="gt-fhd-failed">
          <div class="gt-fhd-failed-title">失败规则（{{ stats.cross_check.failed }}）</div>
          <el-tag v-for="r in stats.cross_check.failed_rules" :key="r.rule_id" size="small" type="danger" effect="plain" class="gt-fhd-failed-tag">
            {{ r.rule_id }}
          </el-tag>
        </div>
      </div>

      <!-- 推送状态 -->
      <div v-if="stats?.push" class="gt-fhd-section">
        <div class="gt-fhd-section-title">公式推送</div>
        <div class="gt-fhd-tags">
          <el-tag size="small" type="success" effect="plain">自动 {{ stats.push.auto }}</el-tag>
          <el-tag size="small" type="info" effect="plain">人工 {{ stats.push.manual }}</el-tag>
          <el-tag v-if="stats.push.conflict" size="small" type="danger" effect="plain">冲突 {{ stats.push.conflict }}</el-tag>
        </div>
      </div>

      <!-- 各域公式位统计 -->
      <div v-if="domainEntries.length" class="gt-fhd-section">
        <div class="gt-fhd-section-title">各域公式位分布</div>
        <div class="gt-fhd-domain-grid">
          <div v-for="[domain, layers] in domainEntries" :key="domain" class="gt-fhd-domain-card">
            <div class="gt-fhd-domain-name">{{ domainLabels[domain] || domain }}</div>
            <div class="gt-fhd-domain-layers">
              <span v-for="(count, layer) in layers" :key="layer" class="gt-fhd-layer">
                <el-tag size="small" effect="plain" :type="layer === 'project' ? 'success' : layer === 'global' ? 'primary' : 'info'">
                  {{ layerLabels[layer] || layer }} {{ count }}
                </el-tag>
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { api } from '@/services/apiProxy'
import { projectFormulaSettings as P_pfs } from '@/services/apiPaths/formulaSettings'

defineOptions({ name: 'FormulaHealthDashboard' })

const props = defineProps<{
  modelValue: boolean
  projectId?: string
  year?: number
}>()

const emit = defineEmits<{
  'update:modelValue': [val: boolean]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const loading = ref(false)
const stats = ref<any>(null)

const domainLabels: Record<string, string> = {
  report: '报表公式', tb_detail: '试算表明细', cross_check: '表间审核',
  wp: '底稿公式', note: '附注公式', consol_note: '合并附注', push: '推送规则',
}
const layerLabels: Record<string, string> = {
  project: '项目级', global: '全局', template: '模板', preset: '预设',
}

const overallColor = computed(() => {
  const h = stats.value?.overall_health ?? 0
  if (h >= 80) return '#67c23a'
  if (h >= 50) return '#e6a23c'
  return '#f56c6c'
})

const domainEntries = computed(() => {
  const raw = stats.value?.settings_by_domain
  if (!raw) return []
  return Object.entries(raw) as [string, Record<string, number>][]
})

async function loadStats() {
  if (!props.projectId) return
  loading.value = true
  try {
    const params: Record<string, any> = {}
    if (props.year) params.year = props.year
    stats.value = await api.get(P_pfs.health(props.projectId), { params })
  } catch { stats.value = null } finally { loading.value = false }
}

watch(visible, (v) => { if (v) loadStats() })
</script>

<style scoped>
.gt-fhd { min-height: 200px; }
.gt-fhd-overview {
  display: flex; gap: 24px; justify-content: center;
  padding: 16px 0; margin-bottom: 16px;
  border-bottom: 1px solid var(--gt-color-border-extra-light);
}
.gt-fhd-metric { text-align: center; }
.gt-fhd-metric-value { font-size: 28px; font-weight: 700; line-height: 1.2; }
.gt-fhd-metric-label { font-size: 12px; color: var(--gt-color-text-tertiary); margin-top: 4px; }
.gt-fhd-section { margin-bottom: 16px; }
.gt-fhd-section-title { font-size: 13px; font-weight: 600; margin-bottom: 8px; color: var(--gt-color-text-primary); }
.gt-fhd-bar-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.gt-fhd-bar-label { font-size: 12px; color: var(--gt-color-text-secondary); min-width: 50px; }
.gt-fhd-bar-num { font-size: 12px; color: var(--gt-color-text-tertiary); min-width: 60px; text-align: right; }
.gt-fhd-tags { display: flex; gap: 6px; flex-wrap: wrap; }
.gt-fhd-failed { margin-top: 6px; }
.gt-fhd-failed-title { font-size: 12px; color: var(--gt-color-danger); margin-bottom: 4px; }
.gt-fhd-failed-tag { margin: 2px; }
.gt-fhd-domain-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; }
.gt-fhd-domain-card {
  padding: 8px 12px; border-radius: 6px;
  border: 1px solid var(--gt-color-border-lighter);
  background: var(--gt-bg-info, #fafafa);
}
.gt-fhd-domain-name { font-size: 12px; font-weight: 600; margin-bottom: 4px; }
.gt-fhd-domain-layers { display: flex; gap: 4px; flex-wrap: wrap; }
</style>
