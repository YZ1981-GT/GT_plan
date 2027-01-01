<template>
  <div class="gt-proj-dash gt-fade-in">
    <!-- 项目信息头：项目名、客户、年度、口径、准则、状态 -->
    <div class="gt-pd-hero">
      <div class="gt-pd-hero__main">
        <el-button text size="small" class="gt-pd-hero__back" @click="backToProjects">← 返回项目列表</el-button>
        <h2 class="gt-pd-hero__title">{{ project?.name || '项目看板' }}</h2>
        <div class="gt-pd-hero__meta">
          <span>客户：{{ project?.client_name || '-' }}</span>
          <span>审计年度：{{ projectYear ?? '未设置' }}</span>
          <span>企业代码：{{ project?.company_code || '-' }}</span>
          <el-tag size="small" effect="plain">{{ project?.report_scope === 'consolidated' ? '合并报表' : '单体报表' }}</el-tag>
          <el-tag size="small" effect="plain" type="warning">
            {{ project?.template_type === 'listed' ? '上市版' : project?.template_type === 'soe' ? '国企版' : '准则未设置' }}
          </el-tag>
          <GtStatusTag v-if="project?.status" dict-key="project_status" :value="project.status" />
        </div>
      </div>
      <el-button size="small" :loading="loading" @click="refresh">刷新数据</el-button>
    </div>

    <!-- 关键指标 -->
    <div class="gt-pd-stats">
      <div class="gt-pd-stat gt-pd-stat--link" @click="goWorkpapers()">
        <span class="gt-pd-stat__value">{{ wpProgress?.total ?? '-' }}</span>
        <span class="gt-pd-stat__label">底稿总数（裁剪后）· 进入底稿 →</span>
        <span v-if="wpProgress?.trimmed" class="gt-pd-stat__sub">裁剪前 {{ wpProgress.total_before_trim }}，已裁 {{ wpProgress.trimmed }}</span>
        <span v-if="wpProgress?.trim_unavailable" class="gt-pd-stat__sub gt-pd-stat__sub--warn">裁剪结果读取失败，暂按未裁剪统计</span>
      </div>
      <div class="gt-pd-stat"><span class="gt-pd-stat__value">{{ wpProgress ? `${wpProgress.accounts_with_data ?? 0} / ${wpProgress.accounts ?? 0}` : '-' }}</span>
        <span class="gt-pd-stat__label" title="按科目统计：科目底稿里已有内容（编制保存、导入、公式推送、统一刷新、一键抽凭写入都算）。一个科目的审定表、明细等页签数据都记在科目底稿名下">已有数据的科目</span></div>
      <div class="gt-pd-stat"><span class="gt-pd-stat__value">{{ wpProgress?.done ?? '-' }}</span><span class="gt-pd-stat__label" title="编制人在底稿上标记「编制完成」才计入；一键刷新只更新数据，不改底稿状态">已标记编制完成</span></div>
      <div class="gt-pd-stat"><span class="gt-pd-stat__value">{{ wpProgress ? `${wpProgress.rate}%` : '-' }}</span><span class="gt-pd-stat__label">整体完成率</span></div>
      <div class="gt-pd-stat gt-pd-stat--link" :class="{ 'gt-pd-stat--warn': overdue.length }" data-testid="pd-overdue" @click="goOverdue">
        <span class="gt-pd-stat__value">{{ overdue.length }}</span>
        <span class="gt-pd-stat__label" title="未开始且建立满 7 天的底稿，不含已裁剪底稿">逾期底稿 · 查看 →</span>
      </div>
      <div class="gt-pd-stat" :class="{ 'gt-pd-stat--warn': failedChecks }">
        <span class="gt-pd-stat__value">{{ consistency ? failedChecks : '-' }}</span><span class="gt-pd-stat__label">一致性未通过</span>
      </div>
    </div>

    <!-- 工作流进度条 + 一键刷新按钮 -->
    <div class="gt-pd-workflow-bar">
      <WorkflowProgress :project-id="projectId" :year="projectYear ?? undefined" @step-action="onStepAction" />
      <el-button
        type="primary"
        :loading="chainExec.executing.value"
        :disabled="!projectStore.auditScopeReady || chainExec.executing.value"
        @click="onRefreshAll"
        class="gt-pd-refresh-all-btn"
      >
        <template v-if="!projectStore.auditScopeReady">待确认项目口径</template>
        <template v-else-if="projectStore.auditScope === 'consolidated'">前往合并全量刷新</template>
        <template v-else-if="chainExec.executing.value">执行中...</template>
        <template v-else>统一刷新</template>
      </el-button>
      <el-button data-testid="pd-c-class-trim" :disabled="chainExec.executing.value" @click="openCClassTrim">C 类一键裁剪</el-button>
      <el-button :disabled="chainExec.executing.value" @click="showBatchSampling = true">一键抽凭</el-button>
      <el-button data-testid="pd-sampling-ledger" @click="showSamplingLedger = true">抽凭台账</el-button>
    </div>

    <!-- 全链路执行进度面板 -->
    <RefreshReceipt v-if="receipt" :summary="receipt.summary" :details="receipt.details" :warning="receipt.warning">
      <div v-if="receipt.retryable && chainExec.executionId.value" class="gt-receipt-actions">
        <el-button size="small" type="primary" :loading="chainExec.executing.value" @click="chainExec.retryFailed()">重试失败步骤</el-button>
      </div>
      <section v-if="receipt.review" class="gt-formula-review" aria-label="公式待核对">
        <p v-if="!receipt.review.length">本次回执未记录逐项原因，下次刷新后可查看。</p>
        <div v-for="item in receipt.review" :key="item.reason" class="gt-formula-review-row">
          <strong>{{ item.category === 'data' ? '数据缺口' : '配置缺口' }} {{ item.count }} 项</strong>
          <span>{{ item.reason }}<small v-if="item.rules.length">规则：{{ item.rules.join('、') }}</small></span>
          <router-link v-if="reviewTarget(item)" :to="reviewTarget(item)!.to" target="_blank" rel="noopener">
            {{ reviewTarget(item)!.label }}
          </router-link>
        </div>
      </section>
    </RefreshReceipt>
    <div v-else-if="chainExec.executing.value" class="gt-pd-chain-progress">
      <div class="gt-chain-steps">
        <div
          v-for="step in chainExec.stepStates.value"
          :key="step.key"
          class="gt-chain-step"
          :class="`gt-chain-step--${step.status}`"
        >
          <span class="gt-chain-step__icon">
            <template v-if="step.status === 'pending'">○</template>
            <template v-else-if="step.status === 'running'">
              <i class="el-icon-loading" style="animation: spin 1s linear infinite;">⟳</i>
            </template>
            <template v-else-if="step.status === 'completed'">✓</template>
            <template v-else-if="step.status === 'failed'">✗</template>
            <template v-else-if="step.status === 'skipped'">⊘</template>
          </span>
          <span class="gt-chain-step__label">{{ step.label }}</span>
          <span v-if="step.key !== 'push_formulas' && summarizeRefreshStep(step.key, step.summary)" class="gt-chain-step__receipt">{{ summarizeRefreshStep(step.key, step.summary) }}</span>
          <el-tooltip
            v-if="step.status === 'failed' && step.error"
            :content="step.error"
            placement="top"
          >
            <span class="gt-chain-step__error-hint">⚠</span>
          </el-tooltip>
          <el-tooltip
            v-else-if="step.status === 'skipped' && step.reason"
            :content="step.reason"
            placement="top"
          >
            <span class="gt-chain-step__skip-hint">原因</span>
          </el-tooltip>
          <span v-if="step.durationMs" class="gt-chain-step__duration">
            {{ (step.durationMs / 1000).toFixed(1) }}s
          </span>
        </div>
      </div>
    </div>

    <el-row :gutter="16">
      <el-col :span="8">
        <div class="gt-pd-card">
          <h4>项目进度</h4>
          <v-chart v-if="progressOption" :option="progressOption" autoresize style="height: 200px" />
          <el-empty v-else :image-size="60" description="暂无数据" />
        </div>
      </el-col>
      <el-col :span="8">
        <div class="gt-pd-card">
          <h4>底稿完成度</h4>
          <div v-if="cycleRows.length" class="gt-pd-cycles">
            <div class="gt-pd-cycle gt-pd-cycle--head">
              <span>循环</span><span>浅色 = 科目已有数据，深色 = 底稿已标记编制完成</span><span>有数科目 · 完成底稿</span>
            </div>
            <div v-for="c in cycleRows" :key="c.code" class="gt-pd-cycle gt-pd-cycle--link"
                 :title="`进入 ${c.label} 底稿`" @click="goWorkpapers(c.code)">
              <span class="gt-pd-cycle__name">{{ c.label }}</span>
              <div class="gt-pd-cycle__track">
                <div class="gt-pd-cycle__data" :style="{ width: `${c.dataRate}%` }" />
                <div class="gt-pd-cycle__done" :style="{ width: `${c.rate}%` }" />
              </div>
              <span class="gt-pd-cycle__count">{{ c.accounts ? `${c.accountsWithData}/${c.accounts}` : '—' }} · {{ c.done }}/{{ c.total }}</span>
            </div>
          </div>
          <el-empty v-else :image-size="60" description="暂无底稿数据" />
        </div>
      </el-col>
      <el-col :span="8">
        <div class="gt-pd-card">
          <h4>团队工作量</h4>
          <v-chart v-if="teamOption" :option="teamOption" autoresize style="height: 200px" />
          <el-empty v-else :image-size="60" description="暂无工时数据" />
        </div>
      </el-col>
    </el-row>
    <el-row :gutter="16" style="margin-top: 16px">
      <el-col :span="12">
        <div class="gt-pd-card">
          <h4>关键待办 Top10</h4>
          <el-table :data="overdue" border size="small" max-height="250" empty-text="无逾期底稿">
            <el-table-column prop="wp_code" label="编号" width="100" />
            <el-table-column prop="wp_name" label="名称" min-width="180" />
            <el-table-column prop="overdue_days" label="逾期天数" width="90" align="right" />
            <el-table-column label="操作" width="180" align="center">
              <template #default="{ row }">
                <el-button
                  size="small"
                  type="warning"
                  :disabled="isRemindDisabled(row)"
                  :loading="row._reminding"
                  @click="onRemind(row)"
                  v-permission="'workpaper:escalate'"
                >
                  催办
                </el-button>
                <el-button
                  size="small"
                  type="primary"
                  @click="onReassign(row)"
                >
                  重新分配
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="remindLimitTip" class="gt-pd-remind-tip">
            <el-alert :title="remindLimitTip" type="warning" :closable="true" @close="remindLimitTip = ''" show-icon>
              <template #default>
                <el-button size="small" type="danger" plain style="margin-top: 4px" @click="onEscalateToPartner">
                  升级到合伙人
                </el-button>
              </template>
            </el-alert>
          </div>
        </div>
      </el-col>
      <el-col :span="12">
        <div class="gt-pd-card">
          <div style="display:flex;align-items:center;justify-content:space-between">
            <h4 style="margin:0">数据一致性</h4>
            <el-button size="small" text type="primary" @click="goConsistencyDashboard">查看全部</el-button>
          </div>
          <ProjectConsistencyCard :consistency="consistency" :project-year="projectYear" :loading="loading" @retry="refresh" />
        </div>
      </el-col>
    </el-row>

    <!-- 重新分配对话框 -->
    <StaffSelectDialog
      v-model="showReassignDialog"
      :project-id="projectId"
      title="重新分配底稿"
      @confirm="onReassignConfirm"
    />
    <!-- 首次点开才挂载（弹窗打开即拉裁剪计划）；执行后刷新看板统计 -->
    <CClassTrimDialog v-if="cClassTrimMounted" v-model="showCClassTrim" :project-id="projectId" @applied="refresh" />
    <BatchVoucherSamplingDialog v-model="showBatchSampling" :project-id="projectId" @changed="refresh" />
    <VoucherSamplingLedgerDialog v-model="showSamplingLedger" :project-id="projectId" @changed="refresh" />
  </div>
</template>
<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import * as P from '@/services/apiPaths'
import { useRoute, useRouter } from 'vue-router'
import { use } from 'echarts/core'
import { PieChart, BarChart } from 'echarts/charts'
import { TitleComponent, TooltipComponent, GridComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import VChart from 'vue-echarts'
import { ElMessage, ElMessageBox } from 'element-plus'
import { confirmEscalate } from '@/utils/confirm'
import {
  getWorkpaperProgress, getOverdueWorkpapers,
  runConsistencyCheck as apiRunConsistencyCheck, getProjectWorkHours,
} from '@/services/commonApi'
import http from '@/utils/http'
import StaffSelectDialog from '@/components/assignment/StaffSelectDialog.vue'
import { handleApiError } from '@/utils/errorHandler'
import WorkflowProgress from '@/components/common/WorkflowProgress.vue'
import BatchVoucherSamplingDialog from '@/components/workpaper/voucher-sampling/BatchVoucherSamplingDialog.vue'
import VoucherSamplingLedgerDialog from '@/components/workpaper/voucher-sampling/VoucherSamplingLedgerDialog.vue'
import { useChainExecution, summarizeRefreshStep, type FormulaReview } from '@/composables/useChainExecution'
import { useProjectStore } from '@/stores/project'
import RefreshReceipt from '@/components/common/RefreshReceipt.vue'
import GtStatusTag from '@/components/common/GtStatusTag.vue'
import CClassTrimDialog from '@/components/workpaper/trim/CClassTrimDialog.vue'
import { getProject, type ProjectListItem } from '@/services/auditPlatformApi'
import { CYCLE_ORDER, cycleLabel } from '@/components/workpaper/generation/generationPlanModel'
import ProjectConsistencyCard from './composables/ProjectConsistencyCard.vue'

use([PieChart, BarChart, TitleComponent, TooltipComponent, GridComponent, CanvasRenderer])

const route = useRoute()
const router = useRouter()
const projectId = computed(() => route.params.projectId as string)
const projectStore = useProjectStore()
const projectYear = computed<number | null>(() => projectStore.year ?? null)

// ── 全链路执行 ──
const chainExec = useChainExecution(projectId, { inlineReceipt: true, year: projectYear })
const receipt = chainExec.receipt

function reviewTarget(item: FormulaReview) {
  const params = { projectId: projectId.value }
  const query = projectYear.value == null ? {} : { year: String(projectYear.value) }
  const reason = item.reason
  const wp = item.wp_codes?.[0]
  const section = item.targets?.flatMap(t => t.sections || [])[0]
  if (item.missing_year || /试算表|没有上年项目/.test(reason)) {
    const year = item.missing_year
    return { label: year ? `核对 ${year} 年试算表` : '核对试算表', to: { name: 'TrialBalance', params, query: year ? { ...query, year: String(year) } : query } }
  }
  if (item.category === 'config' && /K3|披露明细|子表未同步/.test(reason)) {
    return { label: '去 K3 披露页重同步', to: { name: 'DisclosureNotes', params, query: section ? { ...query, section } : query } }
  }
  if (/附注|章节|表中没有/.test(reason)) {
    return { label: '核对附注', to: { name: 'DisclosureNotes', params, query: section ? { ...query, section } : query } }
  }
  if (/科目映射/.test(reason)) return { label: '核对科目映射', to: { name: 'AccountMapping', params, query } }
  if (wp || /底稿|明细/.test(reason)) {
    return { label: wp ? `核对 ${wp} 底稿` : '核对底稿', to: { name: 'WorkpaperList', params, query: wp ? { ...query, wp_code: wp } : query } }
  }
}
// 从项目概览面板带 ?open=sampling / ?open=ledger 进来时直接打开对应弹窗
const showBatchSampling = ref(route.query.open === 'sampling')
const showSamplingLedger = ref(route.query.open === 'ledger')

const showCClassTrim = ref(false)
const cClassTrimMounted = ref(false)
function openCClassTrim() {
  cClassTrimMounted.value = true
  showCClassTrim.value = true
}

const project = ref<(ProjectListItem & Record<string, any>) | null>(null)

/** 循环完成度：按循环固定顺序，只列有底稿的循环，带中文名与件数 */
const cycleRows = computed(() => {
  const byCycle: Record<string, any> = wpProgress.value?.by_cycle || {}
  const order = (code: string) => {
    const i = (CYCLE_ORDER as readonly string[]).indexOf(code)
    return i < 0 ? CYCLE_ORDER.length : i
  }
  return Object.entries(byCycle)
    .filter(([, v]) => (v?.total || 0) > 0)
    .map(([code, v]) => {
      const done = (v.prepared || 0) + (v.reviewed || 0) + (v.archived || 0)
      const accounts = v.accounts || 0
      const accountsWithData = v.accounts_with_data || 0
      return {
        code, label: code === 'OTHER' ? '其他' : cycleLabel(code), done, total: v.total, accounts, accountsWithData,
        rate: Math.round(done / v.total * 100),
        dataRate: accounts ? Math.round(accountsWithData / accounts * 100) : 0,
      }
    })
    .sort((a, b) => order(a.code) - order(b.code))
})

/** 一致性五态计数（后端 counts；老形状兜底为空对象）——供指标卡计数 */
const counts = computed<Record<string, number>>(() => consistency.value?.counts ?? {})
/** 指标卡「一致性未通过」：失败 + 出错（error 不再冒充通过） */
const failedChecks = computed(() => (counts.value.failed || 0) + (counts.value.error || 0))

/** 「查看全部」→ 全链路一致性校验页 */
function goConsistencyDashboard() {
  router.push({ name: 'ConsistencyDashboard', params: { projectId: projectId.value } })
}

/** 跳底稿列表；带循环时按循环筛选（与概览面板「底稿」入口同一页面） */
function goWorkpapers(cycle?: string) {
  const query: Record<string, string> = { view: 'lifecycle' }
  if (projectYear.value != null) query.year = String(projectYear.value)
  if (cycle && cycle !== 'OTHER') query.cycle = cycle
  router.push({ name: 'WorkpaperList', params: { projectId: projectId.value }, query })
}

/** 跳底稿列表只看逾期底稿（与本卡片同一个逾期接口，spec page-load-recovery-overdue-new-window R3.2） */
function goOverdue() {
  const query: Record<string, string> = { view: 'list', filter: 'overdue' }
  if (projectYear.value != null) query.year = String(projectYear.value)
  router.push({ name: 'WorkpaperList', params: { projectId: projectId.value }, query })
}

function backToProjects() {
  // 从项目概览面板进来时返回原位置（列表里仍选中该项目）；直接打开链接时回项目列表
  if (window.history.state?.back) router.back()
  else router.push('/projects')
}

async function loadProject() {
  try {
    project.value = await getProject(projectId.value) as any
  } catch {
    project.value = null
  }
}

/** 统一刷新（与底部「统一刷新」同一条刷新任务、缺省五步） */
async function onRefreshAll() {
  if (!projectStore.auditScopeReady) return
  const pid = projectId.value
  const year = projectYear.value
  if (projectStore.auditScope === 'consolidated') {
    try {
      await ElMessageBox.confirm(
        '合并项目的试算表、报表和附注由合并模块维护。将前往合并工作台并开始全量刷新（通常需要数分钟，可在后台执行）。',
        '合并全量刷新',
        { confirmButtonText: '前往并开始刷新', cancelButtonText: '取消', type: 'info' },
      )
    } catch {
      return
    }
    if (pid !== projectId.value || year !== projectYear.value || !projectStore.auditScopeReady || projectStore.auditScope !== 'consolidated') return
    await router.push({
      name: 'Consolidation',
      params: { projectId: pid },
      query: { ...(year == null ? {} : { year: String(year) }), autoRefresh: '1' },
    })
    return
  }
  if (year == null) {
    ElMessage.warning('未设置审计年度，请先在项目基本信息中填写')
    return
  }
  try {
    await ElMessageBox.confirm(
      '将依次执行：\n1. 重算试算表\n2. 生成报表\n3. 底稿表间关联\n4. 公式推送\n5. 附注从底稿刷新\n\n不会重新生成底稿，也不会新建附注章节。',
      '统一刷新',
      {
        confirmButtonText: '确认执行',
        cancelButtonText: '取消',
        type: 'info',
      },
    )
  } catch {
    return // 用户取消
  }

  if (pid !== projectId.value || year !== projectYear.value || !projectStore.auditScopeReady || projectStore.auditScope !== 'standalone') return
  await chainExec.executeFullChain(year)
}

/** 工作流步骤动作回调 */
function onStepAction(action: string) {
  // 由 WorkflowProgress 组件 emit，可扩展处理
}

// 清理 SSE 连接
onUnmounted(() => {
  chainExec.cleanup()
})
const loading = ref(false)
const wpProgress = ref<any>(null)
const overdue = ref<any[]>([])
const consistency = ref<any>(null)
const progressOption = ref<any>(null)
const teamOption = ref<any>(null)

// ── 催办相关状态 ──
const remindLimitTip = ref('')
// 记录每个底稿的催办次数（wp_id → count）
// NOTE: remindCounts 是前端 UI 优化缓存，刷新后丢失。
// 后端 429 响应是权威数据源（Redis 7 天窗口计数），前端仅用于即时禁用按钮。
// 无需从后端持久化加载——用户刷新页面后点催办，后端会再次返回 429 并同步计数。
const remindCounts = ref<Record<string, number>>({})

// ── 重新分配相关状态 ──
const showReassignDialog = ref(false)
const reassignTarget = ref<any>(null)

/** 判断催办按钮是否置灰 */
function isRemindDisabled(row: any): boolean {
  if (!row.wp_id) return true
  const count = remindCounts.value[row.wp_id] || 0
  return count >= 3
}

/** 催办按钮点击 */
async function onRemind(row: any) {
  if (!row.wp_id) {
    ElMessage.warning('该底稿暂无文件记录，无法催办')
    return
  }
  row._reminding = true
  try {
    // 写请求按状态码判成败（spec formula-writer-ownership-and-stale R4）：成功只走 2xx；
    // 催办超限 429 与其它错误都抛出，由 catch 分流。`_silent` 让全局拦截器不弹通用 toast
    //（催办超限有专门的「重新分配」提示）。
    const { data } = await http.post(
      P.workpapers.remind(projectId.value, row.wp_id),
      {},
      { _silent: true } as any,
    )
    if (data?.remind_count !== undefined) {
      remindCounts.value[row.wp_id] = data.remind_count
      ElMessage.success(`催办成功（第 ${data.remind_count} 次）`)
    } else {
      ElMessage.success('催办成功')
    }
  } catch (err: any) {
    // 催办超限（429）是业务信号：标记达到上限 + 给重新分配提示，不当系统错误
    if (err?.response?.status === 429) {
      const d = err.response?.data?.detail ?? err.response?.data?.message
      const msg = (d && typeof d === 'object' ? d.message : d) || '已连续催办 3 次，请考虑重新分配'
      remindLimitTip.value = msg
      remindCounts.value[row.wp_id] = 3
      ElMessage.warning(msg)
      return
    }
    handleApiError(err, '催办')
  } finally {
    row._reminding = false
  }
}

/** 催办 3 次后升级到合伙人 */
async function onEscalateToPartner() {
  const overdueItems = overdue.value.filter((r: any) => (remindCounts.value[r.wp_id] || 0) >= 3)
  if (!overdueItems.length) {
    ElMessage.info('没有需要升级的底稿')
    return
  }
  try {
    await confirmEscalate('合伙人')
  } catch { return }
  try {
    await http.post(P.workpapers.escalateToPartner(projectId.value), {
      wp_ids: overdueItems.map((r: any) => r.wp_id),
      reason: '催办 3 次未响应',
    }, { _silent: true } as any)
    ElMessage.success('已通知合伙人关注')
    remindLimitTip.value = ''
  } catch (e: any) {
    handleApiError(e, '升级')
  }
}

/** 重新分配按钮点击 */
function onReassign(row: any) {
  reassignTarget.value = row
  showReassignDialog.value = true
}

/** 重新分配确认回调 */
async function onReassignConfirm(staff: { user_id: string; staff_name: string }) {
  const row = reassignTarget.value
  if (!row) return

  // 使用 wp_id 或 wp_index_id 调用分配端点
  const wpId = row.wp_id || row.wp_index_id
  if (!wpId) {
    ElMessage.warning('该底稿暂无文件记录，无法重新分配')
    return
  }

  try {
    await http.put(
      P.workpapers.assign(projectId.value, wpId),
      { assigned_to: staff.user_id },
    )
    ElMessage.success(`已重新分配给 ${staff.staff_name}`)
    // 刷新列表
    refresh()
  } catch (err: any) {
    const detail = err?.response?.data?.detail
    const msg = typeof detail === 'string' ? detail : '重新分配失败，请重试'
    handleApiError(err, '操作')
  }
}

async function refresh() {
  loading.value = true
  try {
    const [wp, od, con, wh] = await Promise.all([
      getWorkpaperProgress(projectId.value).catch(() => null),
      getOverdueWorkpapers(projectId.value).catch(() => []),
      // 原先不传年度 ⇒ 服务层缺省 2025：任何项目的看板都按 2025 年度跑一致性校验；项目没填年度时不跑
      projectYear.value == null ? Promise.resolve(null) : apiRunConsistencyCheck(projectId.value, projectYear.value).catch(() => null),
      getProjectWorkHours(projectId.value).catch(() => []),
    ])
    wpProgress.value = wp
    overdue.value = Array.isArray(od) ? od.map((item: any) => ({ ...item, _reminding: false })) : []
    consistency.value = con
    if (wp) {
      const done = wp.done || 0, total = wp.total || 1
      progressOption.value = {
        series: [{ type: 'pie', radius: ['50%', '70%'], data: [
          { value: done, name: '已完成', itemStyle: { color: '#4b2d77' } },
          { value: total - done, name: '未完成', itemStyle: { color: '#e8e0f0' } },
        ]}],
      }
    }
    if (Array.isArray(wh) && wh.length) {
      teamOption.value = {
        xAxis: { type: 'category', data: wh.map((w: any) => w.staff_name) },
        yAxis: { type: 'value' },
        series: [{ type: 'bar', data: wh.map((w: any) => w.total_hours), itemStyle: { color: '#4b2d77' } }],
      }
    }
  } finally { loading.value = false }
}
onMounted(() => { loadProject(); refresh() })
</script>
<style scoped>
.gt-proj-dash { padding: var(--gt-space-4); }
.gt-pd-hero {
  display: flex; justify-content: space-between; align-items: flex-start; gap: 16px;
  padding: 14px 20px; margin-bottom: 12px; background: white;
  border-radius: var(--gt-radius-md); box-shadow: var(--gt-shadow-sm);
  border-left: 4px solid var(--gt-color-primary);
}
.gt-pd-hero__back { padding: 0; margin-bottom: 4px; color: var(--gt-color-text-secondary); }
.gt-pd-hero__title { margin: 0 0 8px; font-size: var(--gt-font-size-lg, 18px); color: var(--gt-color-text-primary); }
.gt-pd-hero__meta { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; font-size: var(--gt-font-size-sm); color: var(--gt-color-text-secondary); }
.gt-pd-stats { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }
.gt-pd-stat--link, .gt-pd-cycle--link { cursor: pointer; }
.gt-pd-stat--link:hover { box-shadow: var(--gt-shadow-md, 0 2px 8px rgba(75, 45, 119, .18)); }
.gt-pd-cycle--link:hover .gt-pd-cycle__name { color: var(--gt-color-primary); text-decoration: underline; }
.gt-pd-cycle--head { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary, #999); margin-bottom: 4px; }
.gt-pd-cycle__track { position: relative; height: 10px; border-radius: 5px; background: var(--el-border-color-lighter, #ebeef5); overflow: hidden; }
.gt-pd-cycle__data { position: absolute; inset: 0 auto 0 0; background: var(--gt-color-primary-light-7, #d9cdea); }
.gt-pd-cycle__done { position: absolute; inset: 0 auto 0 0; background: var(--gt-color-primary, #4b2d77); }
.gt-pd-stat {
  display: flex; flex-direction: column; gap: 2px; padding: 12px 16px; background: white;
  border-radius: var(--gt-radius-md); box-shadow: var(--gt-shadow-sm);
}
.gt-pd-stat__value { font-size: 22px; font-weight: 600; color: var(--gt-color-primary); }
.gt-pd-stat__label { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); }
.gt-pd-stat--warn .gt-pd-stat__value { color: var(--gt-color-coral); }
.gt-pd-stat__sub { font-size: 11px; color: var(--gt-color-text-tertiary, #999); }
.gt-pd-stat__sub--warn { color: var(--gt-color-coral); }
.gt-pd-cycles { max-height: 260px; overflow-y: auto; padding-right: 4px; }
.gt-pd-cycle { display: grid; grid-template-columns: 92px minmax(0, 1fr) 112px; align-items: center; gap: 8px; margin-bottom: 8px; }
.gt-pd-cycle__name { font-size: var(--gt-font-size-sm); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.gt-pd-cycle__count { font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary); text-align: right; }
.gt-pd-cycle__bar :deep(.el-progress__text) { min-width: 36px; font-size: var(--gt-font-size-xs) !important; }
@media (max-width: 1200px) { .gt-pd-stats { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
.gt-pd-card { background: white; border-radius: var(--gt-radius-md); padding: 16px; box-shadow: var(--gt-shadow-sm); min-height: 240px; }
.gt-pd-card h4 { margin: 0 0 12px; font-size: var(--gt-font-size-sm); color: var(--gt-color-text-primary); }
.gt-pd-remind-tip { margin-top: 8px; }

/* ── 工作流进度条 + 一键刷新按钮 ── */
.gt-pd-workflow-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}
.gt-pd-workflow-bar > :first-child {
  flex: 1;
}
.gt-receipt-actions { margin-block: 6px; }
.gt-formula-review { max-height: 28vh; overflow: auto; margin-block: 6px; }
.gt-formula-review-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 12px;
  padding: 5px 0;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.gt-formula-review-row small { display: block; color: var(--el-text-color-regular); }
.gt-formula-review-row a { color: var(--el-color-primary); }
@media (max-width: 700px) {
  .gt-refresh-receipt { margin-inline: 24px; }
  .gt-formula-review-row { grid-template-columns: 1fr; gap: 2px; }
}
.gt-pd-refresh-all-btn {
  flex-shrink: 0;
  font-weight: 600;
}

/* ── 全链路执行进度面板 ── */
.gt-pd-chain-progress {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 20px;
  background: var(--gt-color-bg);
  border: 1px solid var(--gt-color-border-light);
  border-radius: 8px;
  margin-bottom: 12px;
}
.gt-chain-steps {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
.gt-chain-step {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--gt-font-size-sm);
  padding: 4px 10px;
  border-radius: 12px;
  transition: all 0.2s;
}
.gt-chain-step__icon {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: var(--gt-font-size-xs);
  font-weight: 600;
  flex-shrink: 0;
}
.gt-chain-step__label {
  font-size: var(--gt-font-size-sm);
}
.gt-chain-step__duration {
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-text-tertiary);
  margin-left: 4px;
}
.gt-chain-step__receipt {
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-text-secondary);
  max-width: 280px;
}
.gt-chain-step__skip-hint {
  margin-left: 4px;
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-wheat);
  text-decoration: underline dotted;
  cursor: help;
}
.gt-chain-step__error-hint {
  color: var(--gt-color-coral);
  cursor: pointer;
  font-size: var(--gt-font-size-sm);
}

/* 步骤状态样式 */
.gt-chain-step--pending .gt-chain-step__icon { color: var(--gt-color-text-placeholder); }
.gt-chain-step--pending .gt-chain-step__label { color: var(--gt-color-info); }

.gt-chain-step--running {
  background: rgba(64, 158, 255, 0.08);
}
.gt-chain-step--running .gt-chain-step__icon { color: var(--gt-color-teal); }
.gt-chain-step--running .gt-chain-step__label { color: var(--gt-color-teal); font-weight: 500; }

.gt-chain-step--completed {
  background: rgba(103, 194, 58, 0.08);
}
.gt-chain-step--completed .gt-chain-step__icon { color: var(--gt-color-success); }
.gt-chain-step--completed .gt-chain-step__label { color: var(--gt-color-success); font-weight: 500; }

.gt-chain-step--failed {
  background: rgba(245, 108, 108, 0.08);
}
.gt-chain-step--failed .gt-chain-step__icon { color: var(--gt-color-coral); }
.gt-chain-step--failed .gt-chain-step__label { color: var(--gt-color-coral); font-weight: 500; }

.gt-chain-step--skipped .gt-chain-step__icon { color: var(--gt-color-wheat); }
.gt-chain-step--skipped .gt-chain-step__label { color: var(--gt-color-wheat); }

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
</style>
