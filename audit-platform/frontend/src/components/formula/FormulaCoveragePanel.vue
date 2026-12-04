<!--
  底稿公式覆盖率看板 — 按审计循环展示公式填充 vs 手工录入比例。

  spec: formula-management-enhancements · P2-9
  嵌入 FormulaHealthDashboard 或独立弹窗使用。
-->
<template>
  <el-dialog v-model="visible" title="📊 底稿公式覆盖率" width="800px" top="4vh" append-to-body destroy-on-close>
    <div v-loading="loading" class="gt-fcv">
      <!-- 总览卡片 -->
      <div v-if="data" class="gt-fcv-overview">
        <div class="gt-fcv-big">
          <div class="gt-fcv-big-value" :style="{ color: data.auto_percent >= 80 ? '#67c23a' : data.auto_percent >= 50 ? '#e6a23c' : '#f56c6c' }">
            {{ data.auto_percent }}%
          </div>
          <div class="gt-fcv-big-label">自动化率</div>
        </div>
        <div class="gt-fcv-stats">
          <div class="gt-fcv-stat"><span class="gt-fcv-num">{{ data.total }}</span> 总地址点</div>
          <div class="gt-fcv-stat"><el-tag type="success" size="small" effect="plain">✅ 自动 {{ data.auto }}</el-tag></div>
          <div class="gt-fcv-stat"><el-tag type="info" size="small" effect="plain">✋ 人工 {{ data.manual }}</el-tag></div>
          <div class="gt-fcv-stat" v-if="data.conflict"><el-tag type="danger" size="small" effect="plain">⚠️ 冲突 {{ data.conflict }}</el-tag></div>
        </div>
      </div>

      <!-- 域分布 -->
      <div v-if="data?.by_domain" class="gt-fcv-section">
        <div class="gt-fcv-h">按域分布</div>
        <div class="gt-fcv-domain-row">
          <div class="gt-fcv-domain-card">
            <span class="gt-fcv-domain-name">📄 底稿域</span>
            <el-progress :percentage="data.by_domain.workpaper?.percent || 0" :stroke-width="10"
              :color="data.by_domain.workpaper?.percent >= 80 ? '#67c23a' : '#e6a23c'" />
            <span class="gt-fcv-domain-num">{{ data.by_domain.workpaper?.auto || 0 }}/{{ data.by_domain.workpaper?.total || 0 }}</span>
          </div>
          <div class="gt-fcv-domain-card">
            <span class="gt-fcv-domain-name">📝 附注域</span>
            <el-progress :percentage="data.by_domain.note?.percent || 0" :stroke-width="10"
              :color="data.by_domain.note?.percent >= 80 ? '#67c23a' : '#e6a23c'" />
            <span class="gt-fcv-domain-num">{{ data.by_domain.note?.auto || 0 }}/{{ data.by_domain.note?.total || 0 }}</span>
          </div>
        </div>
      </div>

      <!-- 按循环明细 -->
      <div v-if="cycleEntries.length" class="gt-fcv-section">
        <div class="gt-fcv-h">按审计循环</div>
        <el-table :data="cycleEntries" size="small" border max-height="400">
          <el-table-column prop="cycle" label="循环" width="80" align="center">
            <template #default="{ row }">
              <span style="font-weight: 700;">{{ row.cycle }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="cycleName" label="名称" width="140" />
          <el-table-column label="自动化率" min-width="200">
            <template #default="{ row }">
              <el-progress :percentage="row.percent" :stroke-width="10"
                :color="row.percent >= 80 ? '#67c23a' : row.percent >= 50 ? '#e6a23c' : '#f56c6c'" />
            </template>
          </el-table-column>
          <el-table-column label="自动" width="70" align="right">
            <template #default="{ row }"><span style="color: #67c23a; font-weight: 600;">{{ row.auto }}</span></template>
          </el-table-column>
          <el-table-column label="人工" width="70" align="right">
            <template #default="{ row }"><span style="color: var(--gt-color-text-tertiary);">{{ row.manual }}</span></template>
          </el-table-column>
          <el-table-column label="冲突" width="70" align="right">
            <template #default="{ row }">
              <span v-if="row.conflict" style="color: #f56c6c; font-weight: 600;">{{ row.conflict }}</span>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="total" label="合计" width="70" align="right" />
        </el-table>
      </div>

      <el-empty v-else-if="!loading" description="暂无公式推送数据（请先执行公式推送）" />
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { api } from '@/services/apiProxy'
import { projectFormulaSettings as P_pfs } from '@/services/apiPaths/formulaSettings'

defineOptions({ name: 'FormulaCoveragePanel' })

const props = defineProps<{
  modelValue: boolean
  projectId?: string
  year?: number
}>()
const emit = defineEmits<{ 'update:modelValue': [val: boolean] }>()

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const loading = ref(false)
const data = ref<any>(null)

const CYCLE_NAMES: Record<string, string> = {
  A: '报表/调整', B: '控制了解', C: '控制测试', D: '销售收入',
  E: '货币资金', F: '采购存货', G: '投资', H: '固定资产',
  I: '无形资产', J: '职工薪酬', K: '管理', L: '筹资',
  M: '股东权益', N: '税费', S: '专项',
}

const cycleEntries = computed(() => {
  const raw = data.value?.by_cycle
  if (!raw) return []
  return Object.entries(raw).map(([cycle, stats]: [string, any]) => ({
    cycle,
    cycleName: CYCLE_NAMES[cycle] || cycle,
    total: stats.total || 0,
    auto: stats.auto || 0,
    manual: stats.manual || 0,
    conflict: stats.conflict || 0,
    percent: stats.total ? Math.round((stats.auto / stats.total) * 100) : 0,
  })).sort((a, b) => a.cycle.localeCompare(b.cycle))
})

async function loadData() {
  if (!props.projectId || !props.year) return
  loading.value = true
  try {
    data.value = await api.get(P_pfs.formulaCoverage(props.projectId), { params: { year: props.year } })
  } catch { data.value = null } finally { loading.value = false }
}

watch(visible, (v) => { if (v) loadData() })
</script>

<style scoped>
.gt-fcv { min-height: 200px; }
.gt-fcv-overview {
  display: flex; align-items: center; gap: 32px; justify-content: center;
  padding: 16px 0; margin-bottom: 16px;
  border-bottom: 1px solid var(--gt-color-border-extra-light);
}
.gt-fcv-big { text-align: center; }
.gt-fcv-big-value { font-size: 36px; font-weight: 700; line-height: 1.1; }
.gt-fcv-big-label { font-size: 12px; color: var(--gt-color-text-tertiary); margin-top: 4px; }
.gt-fcv-stats { display: flex; flex-direction: column; gap: 4px; }
.gt-fcv-stat { font-size: 13px; }
.gt-fcv-num { font-weight: 700; color: var(--gt-color-text-primary); font-size: 16px; }
.gt-fcv-section { margin-bottom: 16px; }
.gt-fcv-h { font-size: 13px; font-weight: 600; margin-bottom: 8px; }
.gt-fcv-domain-row { display: flex; gap: 16px; }
.gt-fcv-domain-card {
  flex: 1; padding: 10px 14px; border-radius: 6px;
  border: 1px solid var(--gt-color-border-lighter);
  display: flex; align-items: center; gap: 10px;
}
.gt-fcv-domain-name { font-size: 13px; font-weight: 600; min-width: 70px; }
.gt-fcv-domain-num { font-size: 12px; color: var(--gt-color-text-tertiary); white-space: nowrap; }
</style>
