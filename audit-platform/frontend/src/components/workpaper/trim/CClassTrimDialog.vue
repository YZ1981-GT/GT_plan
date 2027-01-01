<template>
  <el-dialog v-model="visible" title="C 类一键裁剪" width="1160px" top="5vh" append-to-body destroy-on-close
             class="gt-cct-dialog">
    <div v-loading="loading" class="gt-cct">
      <el-alert v-if="loadError" type="error" :closable="false" :title="loadError" show-icon />
      <template v-else-if="plan">
        <el-alert :type="eligibilityType" :closable="false" show-icon class="gt-cct__alert"
                  :title="plan.classification.message">
          <template #default>
            <span class="gt-cct__muted">保留审定表、披露表、调整表、明细表、抽凭表、截止测试表和与披露表关联的表，其余按下表裁剪。
              程序表、底稿目录、审定表、披露表固定保留。</span>
          </template>
        </el-alert>
        <el-alert v-if="plan.classification.parent_warning" type="warning" :closable="false" show-icon
                  class="gt-cct__alert" :title="plan.classification.parent_warning" data-testid="cct-parent-warning" />
        <el-alert v-for="(note, i) in plan.hints?.notes ?? []" :key="`note-${i}`" type="info" :closable="false"
                  show-icon class="gt-cct__alert" :title="note" data-testid="cct-hint-note" />
        <el-alert v-if="hintItems.length" type="warning" :closable="false" show-icon class="gt-cct__alert"
                  :title="`按本项目数据建议保留、当前勾选为裁剪的表 ${hintItems.length} 张`" data-testid="cct-hint-alert">
          <template #default>
            <ul class="gt-cct__hint-list">
              <li v-for="s in hintItems.slice(0, 10)" :key="s.key">{{ s.key }} {{ s.names[0] }}：{{ s.keep_hint }}</li>
              <li v-if="hintItems.length > 10">另有 {{ hintItems.length - 10 }} 张</li>
            </ul>
            <el-button size="small" type="primary" plain :disabled="busy" data-testid="cct-hint-restore"
                       @click="onRestoreByHints">按建议恢复</el-button>
          </template>
        </el-alert>
        <p v-if="zeroAccounts.length" class="gt-cct__muted gt-cct__zero-line" data-testid="cct-all-zero">
          期初期末余额与本期发生额全为 0 的科目 {{ zeroAccounts.length }} 个，可在程序裁剪页整科目裁剪：{{ zeroText }}
        </p>
        <p v-if="plan.applied.count" class="gt-cct__applied" data-testid="cct-applied">
          已执行 C 类裁剪：底稿表 {{ plan.applied.sheet_count }} 张、专项程序行 {{ plan.applied.program_row_count }} 条<template
            v-if="plan.applied.c_class_rows.length">，整行裁剪程序行 {{ plan.applied.c_class_rows.length }} 条</template><template
            v-if="appliedAt">（{{ appliedAt }}）</template>
        </p>

        <div class="gt-cct__body">
          <aside class="gt-cct__accounts">
            <el-input v-model="keyword" size="small" clearable placeholder="搜索科目或表的编号 / 名称"
                      class="gt-cct__search" data-testid="cct-search" />
            <div v-if="generatedCount" class="gt-cct__filter">
              <el-checkbox v-model="onlyGenerated" size="small" data-testid="cct-only-generated">
                只看已生成底稿的科目（{{ generatedCount }}）
              </el-checkbox>
              <p v-if="onlyGenerated && generatedCount < accounts.length" class="gt-cct__muted gt-cct__hint"
                 data-testid="cct-hidden-accounts">
                另有 {{ accounts.length - generatedCount }} 个科目未生成底稿，执行时同样按勾选处理
              </p>
            </div>
            <p v-if="!cycles.length" class="gt-cct__muted gt-cct__empty">没有匹配的科目或表</p>
            <div v-for="cycle in cycles" :key="cycle.code" class="gt-cct__cycle">
              <div class="gt-cct__cycle-title">{{ CYCLE_LABELS[cycle.code] || cycle.code }}</div>
              <button v-for="acc in cycle.accounts" :key="acc.code" type="button" class="gt-cct__account"
                      :class="{ 'is-active': acc.code === activeCode }" :data-testid="`cct-account-${acc.code}`"
                      @click="activeCode = acc.code">
                <span class="gt-cct__account-name">{{ acc.code }} {{ acc.name }}<em v-if="!isDefault(acc, selected)"
                      class="gt-cct__changed" title="与默认处理不同">已改</em><em v-if="acc.all_zero"
                      class="gt-cct__zero" title="期初期末余额与本期发生额全为 0">全为 0</em></span>
                <span class="gt-cct__account-count">裁 {{ counts[acc.code]?.trimmed ?? 0 }} / 共 {{ counts[acc.code]?.total ?? 0 }}</span>
              </button>
            </div>
          </aside>

          <section v-if="active" class="gt-cct__sheets">
            <div class="gt-cct__sheets-head">
              <strong>{{ active.code }} {{ active.name }}</strong>
              <el-button size="small" link type="primary" :disabled="activeIsDefault" @click="onResetAccount">
                恢复本科目默认
              </el-button>
            </div>
            <el-table :data="activeSheets" size="small" border row-key="key" :row-class-name="rowClass">
              <el-table-column label="编号" prop="key" width="110" />
              <el-table-column label="名称" min-width="190">
                <template #default="{ row }">{{ row.names.join(' / ') }}</template>
              </el-table-column>
              <el-table-column label="类型" prop="category_label" width="112" />
              <el-table-column label="说明" min-width="170" show-overflow-tooltip>
                <template #default="{ row }">
                  <span v-if="row.keep_hint" class="gt-cct__keep-hint" :data-testid="`cct-keep-hint-${row.key}`">
                    建议保留：{{ row.keep_hint }}</span><span v-if="row.keep_hint && row.note">；</span>{{ row.note }}
                </template>
              </el-table-column>
              <el-table-column label="当前状态" width="112">
                <template #default="{ row }">
                  <el-tooltip v-if="trimmedElsewhere(row)" :content="row.lock_reason || ''" placement="top">
                    <el-tag size="small" type="info">{{ statusText(row) }}</el-tag>
                  </el-tooltip>
                  <el-tag v-else size="small" :type="row.trimmed ? 'warning' : 'success'" effect="plain">
                    {{ statusText(row) }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="处理" width="190">
                <template #default="{ row }">
                  <div v-if="row.locked" class="gt-cct__locked">
                    <span :class="willTrim(row, selected) ? 'gt-cct__trim' : 'gt-cct__keep'">
                      {{ willTrim(row, selected) ? '裁剪' : '保留' }}
                    </span>
                    <span class="gt-cct__muted">{{ row.lock_reason }}</span>
                  </div>
                  <div v-else class="gt-cct__switch">
                    <el-switch :model-value="selected.has(row.key)" inline-prompt active-text="裁剪" inactive-text="保留"
                               :disabled="busy" :data-testid="`cct-switch-${row.key}`"
                               @update:model-value="(on: string | number | boolean) => onToggle(row, Boolean(on))" />
                    <span v-if="selected.has(row.key) !== row.default_trim" class="gt-cct__muted">
                      已改（默认{{ row.default_trim ? '裁剪' : '保留' }}）
                    </span>
                  </div>
                </template>
              </el-table-column>
            </el-table>

            <template v-if="active.program_rows.length">
              <div class="gt-cct__sheets-head gt-cct__rows-head">
                <strong>程序表专项程序行</strong>
                <span class="gt-cct__muted">裁掉后程序表里这一行显示「随 C 类一键裁剪」</span>
              </div>
              <el-table :data="active.program_rows" size="small" border row-key="key">
                <el-table-column label="程序行" width="110">
                  <template #default="{ row }">{{ row.table }} 第 {{ row.seq }} 行</template>
                </el-table-column>
                <el-table-column label="程序内容" prop="content" min-width="260" show-overflow-tooltip />
                <el-table-column label="说明" prop="note" min-width="150" show-overflow-tooltip />
                <el-table-column label="当前状态" width="112">
                  <template #default="{ row }">
                    <el-tag size="small" :type="row.trimmed ? 'warning' : 'success'" effect="plain">{{ statusText(row) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="处理" width="120">
                  <template #default="{ row }">
                    <el-switch :model-value="selected.has(row.key)" inline-prompt active-text="裁剪" inactive-text="保留"
                               :disabled="busy" :data-testid="`cct-switch-${row.key}`"
                               @update:model-value="(on: string | number | boolean) => onToggle(row, Boolean(on))" />
                  </template>
                </el-table-column>
              </el-table>
            </template>
          </section>
        </div>

        <div class="gt-cct__reason">
          <span class="gt-cct__reason-label">裁剪理由</span>
          <el-input v-model="reason" type="textarea" :rows="2" maxlength="500" show-word-limit
                    placeholder="裁剪理由（必填，记入程序裁剪留痕）" data-testid="cct-reason" />
        </div>
        <p class="gt-cct__muted" data-testid="cct-changes">
          相对当前：将新裁 {{ changes.trim }} 项、恢复 {{ changes.restore }} 项（执行前会先预览）
        </p>
        <p class="gt-cct__muted" data-testid="cct-impact">
          执行后预计：{{ impact.accountsTotal - impact.accountsTrimmed }} 个科目需做（裁掉 {{ impact.accountsTrimmed }} 个），共保留 {{ impact.sheetsTotal - impact.sheetsTrimmed }} 张表
        </p>
      </template>
    </div>

    <template #footer>
      <el-button :disabled="!plan || busy" @click="onResetAll">全部恢复默认</el-button>
      <el-button type="danger" plain :disabled="!plan?.applied.count || busy" :loading="busy && mode === 'revert'"
                 data-testid="cct-revert" @click="run('revert')">撤销 C 类裁剪</el-button>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :disabled="!canApply" :loading="busy && mode === 'apply'" data-testid="cct-apply"
                 @click="run('apply')">预览并执行</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/**
 * C 类一键裁剪弹窗（spec c-class-one-click-trim R2）：按循环 / 科目逐张列出底稿表与专项程序行，确认后执行或撤销。
 * 执行：预览 → 汇总确认 → 有编制内容的底稿二次确认 → 执行；409「数据已变化」时重新读取清单（保留当前勾选）。
 */
import { computed, h, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  C_CLASS_ERRORS, applyCClassTrim, cClassTrimError, fetchCClassTrimPlan, previewCClassTrim,
  type CClassTrimApplyResult, type CClassTrimPlan,
} from '@/services/cClassTrimApi'
import { CYCLE_LABELS } from '@/components/workpaper/generation/generationPlanModel'
import {
  accountCounts, accountsOf, applyResultText, changeCounts, initialSelection, isDefault, previewSummaryLines,
  requestKeys, resetToDefault, riskyTrimLines, setTrim, statusText, trimmedElsewhere, willTrim, type CClassTrimItem,
  filterCycles, sheetsMatching, allZeroAccounts, hintRestoreItems, restoreByHints, trimImpactSummary,
} from '@/components/workpaper/composables/cClassTrimSelection'
import {
  confirmTrimRecycle, describeRecycleResult, trimApplyConflictMessage,
} from '@/components/workpaper/composables/trimRecycleConfirm'
import { newUuid } from '@/utils/uuid'

const props = defineProps<{ modelValue: boolean; projectId: string }>()
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'applied', result: CClassTrimApplyResult): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})
const plan = ref<CClassTrimPlan | null>(null)
const selected = ref<Set<string>>(new Set())
const reason = ref('')
const activeCode = ref('')
const loading = ref(false)
const loadError = ref('')
const busy = ref(false)
const mode = ref<'apply' | 'revert'>('apply')
let loadSeq = 0

const keyword = ref('')
const onlyGenerated = ref(false) // 有科目生成了底稿时打开弹窗默认只看这些科目
const accounts = computed(() => accountsOf(plan.value))
const generatedCount = computed(() => accounts.value.filter((a) => a.generated === true).length)
const cycles = computed(() => filterCycles(plan.value, keyword.value, onlyGenerated.value))
const active = computed(() => accounts.value.find((a) => a.code === activeCode.value) ?? null)
const activeSheets = computed(() => (active.value ? sheetsMatching(active.value, keyword.value) : []))
// 搜索后当前科目不在结果里 ⇒ 切到第一个命中的科目
watch(cycles, (list) => {
  const codes = list.flatMap((c) => c.accounts.map((a) => a.code))
  if (codes.length && !codes.includes(activeCode.value)) activeCode.value = codes[0]
})
const counts = computed(() => Object.fromEntries(accounts.value.map((a) => [a.code, accountCounts(a, selected.value)])))
const changes = computed(() => (plan.value ? changeCounts(plan.value, selected.value) : { trim: 0, restore: 0 }))
const activeIsDefault = computed(() => !active.value || isDefault(active.value, selected.value))
const eligibilityType = computed(() => {
  const c = plan.value?.classification
  if (!c?.eligible) return 'error'
  return c.defaulted ? 'warning' : 'info'
})
const canApply = computed(() => !!plan.value?.classification.eligible && !!reason.value.trim() && !busy.value)
// 按项目数据给的建议（R4）：建议保留但勾选为裁剪的表、全为 0 的科目
const hintItems = computed(() => hintRestoreItems(plan.value, selected.value))
const zeroAccounts = computed(() => allZeroAccounts(plan.value))
const zeroText = computed(() => {
  const codes = zeroAccounts.value.map((a) => `${a.code} ${a.name}`)
  return codes.length > 12 ? `${codes.slice(0, 12).join('、')} 等` : codes.join('、')
})
const appliedAt = computed(() => {
  const at = plan.value?.applied.last_applied_at
  return at ? new Date(at).toLocaleString('zh-CN', { hour12: false }) : ''
})
const impact = computed(() => trimImpactSummary(plan.value, selected.value))

async function load(keepSelection = false): Promise<void> {
  const mine = ++loadSeq
  loading.value = true
  loadError.value = ''
  try {
    const data = await fetchCClassTrimPlan(props.projectId)
    if (mine !== loadSeq) return
    plan.value = data
    if (!keepSelection) {
      selected.value = initialSelection(data)
      reason.value = data.default_reason || ''
      onlyGenerated.value = accountsOf(data).some((a) => a.generated === true)
    }
    if (!accountsOf(data).some((a) => a.code === activeCode.value)) activeCode.value = accountsOf(data)[0]?.code ?? ''
  } catch (e) {
    if (mine !== loadSeq) return
    plan.value = null
    loadError.value = cClassTrimError(e)?.message || 'C 类裁剪清单读取失败，请稍后重试'
  } finally {
    if (mine === loadSeq) loading.value = false
  }
}

watch(() => props.modelValue, (open) => { if (open && props.projectId) void load() }, { immediate: true })

function onToggle(item: CClassTrimItem, on: boolean): void {
  selected.value = setTrim(selected.value, item, on)
}

function onResetAccount(): void {
  if (active.value) selected.value = resetToDefault(selected.value, [active.value])
}

function onResetAll(): void {
  selected.value = resetToDefault(selected.value, accounts.value)
}

function onRestoreByHints(): void {
  selected.value = restoreByHints(plan.value, selected.value)
}

function rowClass({ row }: { row: CClassTrimItem }): string {
  return willTrim(row, selected.value) ? 'gt-cct-row--trim' : ''
}

async function confirmSummary(lines: string[], revert: boolean): Promise<boolean> {
  // h() 在渲染上下文外生成：scoped 样式匹配不到，只用内联样式
  const body = h('div', { style: 'max-height:360px;overflow:auto;line-height:1.7' },
    lines.map((line) => h('p', { style: 'margin:0 0 4px' }, line)))
  try {
    await ElMessageBox.confirm(body, revert ? '确认撤销 C 类裁剪' : '确认 C 类一键裁剪', {
      type: 'warning', confirmButtonText: revert ? '确认撤销' : '确认执行', cancelButtonText: '取消',
    })
    return true
  } catch {
    return false
  }
}

async function run(next: 'apply' | 'revert'): Promise<void> {
  if (!plan.value || busy.value) return
  const revert = next === 'revert'
  const keys = revert ? [] : requestKeys(selected.value)
  const text = revert ? '' : reason.value.trim()
  if (!revert && !text) {
    ElMessage.warning('请填写裁剪理由')
    return
  }
  mode.value = next
  busy.value = true
  try {
    const preview = await previewCClassTrim(props.projectId, { trim_keys: keys, reason: text })
    if (preview.unchanged) {
      ElMessage.info(revert ? '没有可撤销的 C 类裁剪' : '与当前状态一致，没有需要变更的表或程序行')
      return
    }
    const risky = revert ? [] : riskyTrimLines(plan.value, selected.value)
    if (!(await confirmSummary([...risky, ...previewSummaryLines(preview)], revert))) return
    const decision = await confirmTrimRecycle(preview, { onlySubstantive: true })
    if (decision === 'cancel') return
    const result = await applyCClassTrim(props.projectId, {
      trim_keys: keys, reason: text, plan_digest: preview.plan_digest, preview_id: preview.preview_id,
      request_id: newUuid(), confirm_substantive_recycle: decision === 'confirmed',
    })
    ElMessage.success(applyResultText(result) + describeRecycleResult(result))
    emit('applied', result)
    visible.value = false
  } catch (e) {
    const substantive = trimApplyConflictMessage(e)
    const err = cClassTrimError(e)
    if (substantive) {
      ElMessage.warning(substantive)
    } else if (err?.error === C_CLASS_ERRORS.planChanged) {
      ElMessage.warning(err.message || '勾选或项目数据已变化，请重新预览')
      await load(true)
    } else {
      ElMessage.error(err?.message || (revert ? '撤销失败，请稍后重试' : '执行失败，请稍后重试'))
    }
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.gt-cct { min-height: 240px; font-size: 13px; }
.gt-cct__alert { margin-bottom: 8px; }
.gt-cct__applied { margin: 0 0 8px; color: var(--gt-color-text-secondary); }
.gt-cct__muted { font-size: 12px; color: var(--gt-color-text-tertiary); }
/* 主体高度随窗口收缩，底部按钮不出屏（弹窗 top 5vh，主体以外约 390px）；左右两栏各自滚动 */
.gt-cct__body { display: flex; gap: 12px; height: clamp(240px, calc(95vh - 390px), 470px); }
.gt-cct__accounts {
  flex: 0 0 236px; overflow-y: auto;
  border: 1px solid var(--el-border-color-lighter); border-radius: 4px; padding: 4px 0;
}
.gt-cct__search { padding: 4px 8px; }
.gt-cct__filter { padding: 0 10px 4px; }
.gt-cct__hint { margin: 0; line-height: 1.5; }
.gt-cct__empty { padding: 8px 10px; margin: 0; }
.gt-cct__changed {
  margin-left: 4px; font-style: normal; font-size: 11px; color: var(--el-color-warning);
}
.gt-cct__zero { margin-left: 4px; font-style: normal; font-size: 11px; color: var(--gt-color-text-tertiary); }
.gt-cct__keep-hint { color: var(--el-color-warning-dark-2); }
.gt-cct__hint-list { margin: 2px 0 6px; padding-left: 18px; line-height: 1.6; }
.gt-cct__zero-line { margin: 0 0 8px; }
.gt-cct__cycle-title {
  padding: 6px 10px 2px; font-size: 12px; font-weight: 700; color: var(--gt-color-text-secondary);
}
.gt-cct__account {
  display: flex; width: 100%; justify-content: space-between; gap: 6px; padding: 5px 10px;
  border: none; background: transparent; cursor: pointer; text-align: left; font-size: 13px;
  color: var(--gt-color-text-primary);
}
.gt-cct__account:hover { background: var(--el-fill-color-light); }
.gt-cct__account.is-active { background: var(--el-color-primary-light-9); color: var(--gt-color-primary); }
.gt-cct__account-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gt-cct__account-count { flex-shrink: 0; font-size: 12px; color: var(--gt-color-text-tertiary); }
.gt-cct__sheets { flex: 1; min-width: 0; overflow-y: auto; }
.gt-cct__sheets-head { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.gt-cct__rows-head { margin-top: 12px; }
.gt-cct__locked, .gt-cct__switch { display: flex; flex-direction: column; gap: 2px; line-height: 1.5; }
.gt-cct__trim { color: var(--gt-color-coral); font-weight: 600; }
.gt-cct__keep { color: var(--gt-color-primary); font-weight: 600; }
.gt-cct__reason { display: flex; gap: 8px; align-items: flex-start; margin-top: 12px; }
.gt-cct__reason-label { flex-shrink: 0; padding-top: 6px; color: var(--gt-color-text-secondary); }
.gt-cct :deep(.gt-cct-row--trim) { background: var(--el-fill-color-lighter); }
</style>
