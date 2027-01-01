<template>
  <div class="gt-consistency gt-fade-in">
    <div class="gt-cons-header">
      <GtPageHeader title="全链路一致性校验" :show-back="false">
        <template #actions>
          <el-button v-if="activeTab === 'consistency'" type="primary" @click="runCheck" :loading="loading">运行校验</el-button>
          <el-button v-if="activeTab === 'breakage'" type="primary" @click="fetchBreakage" :loading="breakageLoading">刷新断裂清单</el-button>
        </template>
      </GtPageHeader>
    </div>

    <el-tabs v-model="activeTab" style="margin-bottom: 16px">
      <el-tab-pane label="一致性校验" name="consistency" />
      <el-tab-pane label="跨循环断裂清单" name="breakage" />
    </el-tabs>

    <!-- ═══ Tab 1: 一致性校验 ═══ -->
    <template v-if="activeTab === 'consistency'">
      <!-- 顶部汇总提示（R4.3：全部一致 ⇒ 成功；否则失败/未执行计数） -->
      <el-alert v-if="result && allChecksPassed" type="success" title="全部已执行校验通过" show-icon
        style="margin-bottom: 16px" />
      <el-alert v-else-if="result" type="warning" show-icon style="margin-bottom: 16px">
        <template #title>
          {{ summaryText(result.counts) }}（共 {{ result.total }} 项）
        </template>
      </el-alert>
      <el-alert v-else type="info" :closable="false" show-icon style="margin-bottom: 16px" title="尚未运行校验，点右上「运行校验」" />

      <!-- 全部项按状态排序的表格（失败 / 异常排最前） -->
      <el-table :data="sortedChecks" v-loading="loading" stripe size="small" style="width: 100%" empty-text="暂无检查结果">
        <el-table-column label="状态" width="150">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="严重程度" width="100">
          <template #default="{ row }">
            <el-tag :type="row.severity === 'blocking' ? 'danger' : 'info'" size="small" effect="plain">
              {{ severityLabel(row.severity) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="check_name" label="检查项" min-width="220" />
        <el-table-column label="原因 / 详情" min-width="360">
          <template #default="{ row }">
            <template v-if="statusLabel(row.status) === '通过'">
              {{ typeof row.details === 'string' && row.details ? row.details : '—' }}
            </template>
            <el-popover v-else placement="top-start" :width="480" trigger="hover">
              <template #reference>
                <span class="gt-cons-reason">{{ checkReasonOf(row) }}</span>
              </template>
              <div style="max-height:320px;overflow:auto;white-space:pre-wrap">{{ checkReasonOf(row) }}</div>
            </el-popover>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="result" class="gt-cons-footer">
        校验时间：{{ result.checked_at }}
      </div>
    </template>

    <!-- ═══ Tab 2: 跨循环断裂清单 ═══ -->
    <template v-if="activeTab === 'breakage'">
      <!-- 统计摘要 -->
      <div v-if="breakageSummary" class="gt-breakage-summary">
        <el-tag type="danger" size="default" effect="dark">blocking {{ breakageSummary.blocking }}</el-tag>
        <el-tag type="warning" size="default" effect="dark">warning {{ breakageSummary.warning }}</el-tag>
        <el-tag type="info" size="default">info {{ breakageSummary.info }}</el-tag>
      </div>

      <!-- 断裂列表 -->
      <el-table
        :data="breakageItems"
        v-loading="breakageLoading"
        stripe
        size="small"
        style="width: 100%"
        @row-click="onBreakageRowClick"
      >
        <el-table-column prop="ref_id" label="引用编号" width="100" />
        <el-table-column prop="source_wp_code" label="来源" width="140" />
        <el-table-column prop="target_wp_code" label="目标" width="140" />
        <el-table-column label="严重程度" width="120">
          <template #default="{ row }">
            <el-tag :type="severityTagType(row.severity)" size="small">
              {{ row.severity }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="reason" label="断裂原因" width="140">
          <template #default="{ row }">
            {{ breakageReasonLabel(row.reason) }}
          </template>
        </el-table-column>
        <el-table-column label="最后检查时间" min-width="160">
          <template #default="{ row }">
            {{ row.last_checked_at ? new Date(row.last_checked_at).toLocaleString('zh-CN') : '-' }}
          </template>
        </el-table-column>
      </el-table>

      <el-empty v-if="!breakageLoading && !breakageItems.length" description="暂无断裂记录" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { runConsistencyCheck, getConsistencyCheck } from '@/services/commonApi'
import { api } from '@/services/apiProxy'
import { useProjectAuditYear } from '@/composables/useProjectAuditYear'
import {
  checkReasonOf, executionSummary, severityLabel, statusLabel, statusRank, statusTagType, summaryText,
} from '@/utils/consistencyStatus'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => route.params.projectId as string)
const loading = ref(false)
const result = ref<any>(null)
const activeTab = ref('consistency')
const allChecksPassed = computed(() => {
  const summary = executionSummary(result.value?.counts)
  return summary.executed > 0 && summary.counts.failed === 0
    && summary.not_executed === 0 && summary.unavailable === 0
})
// 审计年度按项目取（原先不传 ⇒ 服务层缺省 2025）；取不到时执行提示去填，进页只读不发请求
const { ensureAuditYear, requireAuditYear } = useProjectAuditYear(projectId)

/** 全部检查项按状态排序：失败 → 出错 → 未执行 → 通过 → 不适用（spec dashboard-consistency-gate-source R4.3） */
const sortedChecks = computed<any[]>(() => {
  const checks: any[] = result.value?.checks || []
  return [...checks].sort((a, b) => statusRank(a.status) - statusRank(b.status))
})

// ── 一致性校验 ──
async function runCheck() {
  const year = await requireAuditYear('一致性校验')
  if (year == null) return
  loading.value = true
  try {
    result.value = await runConsistencyCheck(projectId.value, year)
  } finally { loading.value = false }
}

// ── 跨循环断裂清单 ──
interface BreakageRecord {
  ref_id: string
  source_wp_code: string
  target_wp_code: string
  severity: string
  reason: string
  last_checked_at: string
}

interface BreakageSummary {
  blocking: number
  required: number
  warning: number
  recommended: number
  info: number
}

const breakageLoading = ref(false)
const breakageItems = ref<BreakageRecord[]>([])
const breakageSummary = ref<BreakageSummary | null>(null)

/** 断裂原因中文文案（后端 reason 枚举；未知值回退显示原值，UI 不接 i18n 框架） */
const BREAKAGE_REASON_LABELS: Record<string, string> = {
  target_missing: '目标缺失',
  target_stale: '目标过期',
  target_sheet_missing: '目标表缺失',
}

function breakageReasonLabel(reason: string): string {
  return BREAKAGE_REASON_LABELS[reason] || reason
}

function severityTagType(severity: string): 'danger' | 'warning' | 'info' | 'success' {
  switch (severity) {
    case 'blocking': return 'danger'
    case 'required': return 'warning'
    case 'warning': return 'warning'
    case 'recommended': return 'info'
    case 'info': return 'info'
    default: return 'info'
  }
}

async function fetchBreakage() {
  breakageLoading.value = true
  try {
    const data = await api.get<{ items: BreakageRecord[]; summary: BreakageSummary }>(
      `/api/projects/${projectId.value}/cross-cycle-breakage`
    )
    breakageItems.value = data.items || []
    breakageSummary.value = data.summary || null
  } catch {
    breakageItems.value = []
    breakageSummary.value = null
  } finally {
    breakageLoading.value = false
  }
}

function onBreakageRowClick(row: BreakageRecord) {
  // 跳转到 source 底稿
  router.push({
    name: 'WorkpaperEditor',
    params: { projectId: projectId.value, wpId: row.source_wp_code },
  })
}

// 切换到断裂 Tab 时自动加载
watch(activeTab, (tab) => {
  if (tab === 'breakage' && !breakageItems.value.length && !breakageLoading.value) {
    fetchBreakage()
  }
})

onMounted(async () => {
  loading.value = true
  try {
    const year = await ensureAuditYear()
    if (year != null) result.value = await getConsistencyCheck(projectId.value, year)
  } catch { /* first time, no data */ }
  finally { loading.value = false }
})
</script>

<style scoped>
.gt-consistency { padding: var(--gt-space-4); }
.gt-cons-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--gt-space-4); }
.gt-cons-footer { margin-top: 16px; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); text-align: right; }
.gt-cons-reason {
  display: inline-block; max-width: 100%;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  cursor: help;
}

/* 断裂清单样式 */
.gt-breakage-summary {
  display: flex;
  gap: 12px;
  margin-bottom: 16px;
}
</style>
