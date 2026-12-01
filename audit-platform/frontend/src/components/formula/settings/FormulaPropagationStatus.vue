<!--
  公式变更联动状态（spec formula-management-repair-closure R1.4）：本项目最近公式变更推到报表 / 底稿 / 附注等下游的结果。
  数据源 `GET /api/projects/{pid}/formula-settings/propagation`（公式域耐久事件 + 死信）。
  处理中自动轮询（间隔 3 秒、最多 20 次）；有失败时点开看每条的类别、尝试次数、原因、是否已停止自动重试。
  读取失败如实显示「联动状态未知」，不隐藏、不当作正常。

  spec formula-explainability-and-operability-closure R5：
  - 🔴 续轮询判据原先只看 `state === 'running'`，而后端一有失败就把 state 置成 `failed`
    ⇒ 后台**仍在自动重试**（`retrying > 0`）期间界面已停止轮询，重试成功后还停在旧失败态。
    改为 `state === 'running' || retrying > 0`。
  - 新增人工「重试失败项」与「重新入队死信」入口（原先只能重新保存一遍公式或等后台）。
  - `expandable` 补 `dead_letter > 0`：死信行已搬出 outbox，窗口里可能一条失败都没有，
    原判据下弹层打不开 ⇒ 死信入口根本点不到。
-->
<template>
  <el-popover v-if="projectId" placement="bottom-end" :width="520" trigger="click" :disabled="!expandable">
    <template #reference>
      <el-tag size="small" effect="plain" :type="view.type" data-testid="fm-propagation-status"
        :class="['gt-fps-tag', { 'gt-fps-tag--clickable': expandable }]" :title="view.title">
        {{ view.label }}
      </el-tag>
    </template>
    <div class="gt-fps-panel" data-testid="fm-propagation-detail">
      <div class="gt-fps-summary">{{ summaryText }}</div>
      <el-table :data="status?.recent_failures || []" size="small" max-height="280" border>
        <el-table-column prop="domain_label" label="类别" width="90" />
        <el-table-column label="尝试" width="96">
          <template #default="{ row }">{{ row.attempt_count }} 次{{ row.gave_up ? '·已停止' : '' }}</template>
        </el-table-column>
        <el-table-column prop="last_error" label="原因" min-width="220" show-overflow-tooltip />
        <el-table-column label="时间" width="96">
          <template #default="{ row }">{{ shortTime(row.created_at) }}</template>
        </el-table-column>
      </el-table>
      <div v-if="actionNote" class="gt-fps-note" data-testid="fm-propagation-action-note">{{ actionNote }}</div>
      <div class="gt-fps-actions">
        <span v-if="!canEdit" class="gt-fps-readonly" data-testid="fm-propagation-readonly">
          只读权限不能重投，请联系项目编辑人
        </span>
        <el-button v-if="canEdit" size="small" type="primary" plain data-testid="fm-propagation-retry"
          :loading="acting === 'retry'" :disabled="!!acting || failedCount === 0" @click="retryFailed">
          重试失败项{{ failedCount ? `（${failedCount}）` : '' }}
        </el-button>
        <el-button v-if="canEdit" size="small" data-testid="fm-propagation-requeue"
          :loading="acting === 'requeue'" :disabled="!!acting || deadLetterCount === 0" @click="requeueDeadLetters">
          重新入队死信{{ deadLetterCount ? `（${deadLetterCount}）` : '' }}
        </el-button>
        <el-button size="small" :loading="loading" :disabled="!!acting" @click="refresh">刷新</el-button>
      </div>
    </div>
  </el-popover>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { formulaSettingsApi } from '@/services/formulaSettingsApi'
import { formulaErrorText, type PropagationStatus } from '@/composables/formula/useFormulaSettings'
import { parseServerTime } from '@/utils/formatters'

defineOptions({ name: 'FormulaPropagationStatus' })

/**
 * 🔴 `canEdit` 缺省 **false**：Vue 的 Boolean prop 没传会被转成 `false` 而不是 `undefined`，
 * 所以缺省值就是宿主忘记传时的真实行为。重投是写动作，宁可按钮不出现（宿主显式传），
 * 也不要显示一个点下去必然 403 的按钮。
 */
const props = withDefaults(defineProps<{ projectId?: string; canEdit?: boolean }>(),
  { projectId: '', canEdit: false })

/** 处理中时的轮询间隔与上限：后台投递通常几秒内完成，上限防止停在「处理中」时无限请求 */
const POLL_MS = 3000
const POLL_MAX = 20

const status = ref<PropagationStatus | null>(null)
const loadError = ref('')
const loading = ref(false)
/** 正在执行的人工动作：'' | 'retry' | 'requeue'（同时只允许一个） */
const acting = ref<'' | 'retry' | 'requeue'>('')
/** 最近一次人工动作的结果（成功条数 / 仍失败条数 / 错误原因），如实显示不弹窗 */
const actionNote = ref('')
let timer: ReturnType<typeof setTimeout> | null = null
let polls = 0
/** 每次请求的序号：切项目 / 连续刷新时丢弃晚到的旧响应 */
let seq = 0

const failedCount = computed(() => status.value?.counts.failed ?? 0)
const deadLetterCount = computed(() => status.value?.dead_letter ?? 0)
/**
 * 能否点开弹层。三种情况都要能开：
 * - 窗口内有失败明细（原判据）
 * - 有未处理死信（死信行已搬出 outbox，窗口里可能一条失败都没有）
 * - 刚做过人工动作（🔴 重试成功后失败数归零，只按前两条判会让弹层当场收起，
 *   用户看不到「已重投 N 条」的结果）
 */
const expandable = computed(() => !!actionNote.value
  || (!!status.value && (status.value.recent_failures.length > 0 || deadLetterCount.value > 0)))

/** 服务端时间（UTC，可能不带时区后缀）→ 本地「MM-DD HH:mm」 */
function shortTime(ts: string | null | undefined): string {
  if (!ts) return '—'
  const d = parseServerTime(ts)
  if (Number.isNaN(d.getTime())) return '—'
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const view = computed<{ label: string; type: 'success' | 'warning' | 'danger' | 'info'; title: string }>(() => {
  if (loadError.value) return { label: '联动状态未知', type: 'info', title: loadError.value }
  const s = status.value
  if (!s) return { label: '联动状态读取中', type: 'info', title: '' }
  if (s.state === 'failed') {
    const tail = s.dead_letter ? `，${s.dead_letter} 条需人工处理` : ''
    return { label: `联动失败 ${s.counts.failed}${tail}`, type: 'danger', title: '点击查看失败原因' }
  }
  if (s.state === 'running') return { label: `联动处理中 ${s.counts.pending}`, type: 'warning', title: '公式变更正在推到下游' }
  return { label: '联动已完成', type: 'success', title: s.last_published_at ? `最近一次完成：${shortTime(s.last_published_at)}` : '' }
})

const summaryText = computed(() => {
  const s = status.value
  if (!s) return ''
  const parts = [`处理中 ${s.counts.pending}`, `失败 ${s.counts.failed}（自动重试中 ${s.retrying}、已停止 ${s.gave_up}）`]
  if (s.dead_letter) parts.push(`死信 ${s.dead_letter}`)
  const tail = props.canEdit
    ? '已停止自动重试的可点下方「重试失败项」再试一次；仍失败请按原因处理后再重试。'
    : '已停止自动重试的需由项目编辑人重投或按原因处理。'
  return `最近 ${s.window} 条公式变更：${parts.join('，')}。${tail}`
})

function stopPolling() {
  if (timer) clearTimeout(timer)
  timer = null
}

async function refresh(): Promise<void> {
  const pid = props.projectId
  if (!pid) return
  stopPolling()
  const mine = ++seq
  loading.value = true
  try {
    const data = await formulaSettingsApi.propagation(pid)
    if (mine !== seq) return
    status.value = data
    loadError.value = ''
  } catch (e: any) {
    if (mine !== seq) return
    loadError.value = formulaErrorText(e, '联动状态读取失败')
  } finally {
    if (mine === seq) loading.value = false
  }
  if (mine === seq && shouldKeepPolling(status.value) && polls < POLL_MAX) {
    polls += 1
    timer = setTimeout(() => { void refresh() }, POLL_MS)
  }
}

/**
 * 还要不要排下一轮：处理中，**或者**有失败但后台仍在自动重试。
 *
 * 🔴 只看 `state === 'running'` 是不够的：后端 `propagation_status` 一见 failed 就把 state
 * 置成 `'failed'`（哪怕这些条目的 `attempt_count` 还没到上限、worker 还会再试），
 * 于是界面在后台重试期间就停了，重试成功后仍显示「联动失败 N」直到用户手动刷新。
 */
function shouldKeepPolling(s: PropagationStatus | null): boolean {
  if (!s) return false
  return s.state === 'running' || (s.retrying ?? 0) > 0
}

/**
 * 人工动作共用：执行 → 记结果 → 重新开始一轮轮询（动作可能让后台重新忙起来）。
 *
 * 并发只由模板上的 `:disabled="!!acting || …"` 把关（禁用的 el-button 不触发 @click），
 * 这里**不再复查** `acting` —— 变异证明那条复查没有可达路径，而「两套机制互相兜底」
 * 会让变异只改一处时守卫照绿。权限类检查（`canEdit`）仍保留纵深防御。
 */
async function runAction(kind: 'retry' | 'requeue', run: () => Promise<string>): Promise<void> {
  if (!props.projectId || !props.canEdit) return
  acting.value = kind
  actionNote.value = ''
  try {
    actionNote.value = await run()
  } catch (e: any) {
    actionNote.value = formulaErrorText(e, kind === 'retry' ? '重投失败' : '死信重新入队失败')
  } finally {
    acting.value = ''
  }
  await restart()
}

function retryFailed(): Promise<void> {
  return runAction('retry', async () => {
    const r = await formulaSettingsApi.retryPropagation(props.projectId)
    if (!r.requested) return '没有可重投的失败条目（可能已被后台重试成功）。'
    const tail = r.failed ? `，仍失败 ${r.failed} 条（见上方原因）` : ''
    return `已重投 ${r.requested} 条：成功 ${r.succeeded} 条${tail}。`
  })
}

function requeueDeadLetters(): Promise<void> {
  return runAction('requeue', async () => {
    const r = await formulaSettingsApi.requeueDeadLetters(props.projectId)
    if (!r.requeued) return '没有未处理的死信。'
    return `已把 ${r.requeued} 条死信重新入队，稍后自动投递。`
  })
}

/** 宿主保存 / 订阅 / 应用后调用：重新开始一轮轮询 */
function restart(): Promise<void> {
  polls = 0
  return refresh()
}

watch(() => props.projectId, () => {
  status.value = null
  loadError.value = ''
  actionNote.value = ''
  void restart()
}, { immediate: true })

onBeforeUnmount(() => {
  seq += 1
  stopPolling()
})

defineExpose({ refresh: restart, status, loadError })
</script>

<style scoped>
.gt-fps-tag { margin-left: 6px; }
.gt-fps-tag--clickable { cursor: pointer; }
.gt-fps-panel { display: flex; flex-direction: column; gap: 8px; }
.gt-fps-summary { font-size: 12px; color: var(--gt-color-text-secondary); line-height: 1.6; }
.gt-fps-note { font-size: 12px; color: var(--gt-color-text-primary); line-height: 1.6; }
.gt-fps-actions { display: flex; justify-content: flex-end; align-items: center; gap: 8px; }
.gt-fps-readonly { margin-right: auto; font-size: 12px; color: var(--gt-color-text-secondary); }
</style>
