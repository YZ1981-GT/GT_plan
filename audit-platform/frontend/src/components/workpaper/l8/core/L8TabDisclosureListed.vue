<template>
  <div class="l8-tab-disclosure-listed">
    <!-- ═══ 标题 + AI/复核 ═══ -->
    <div class="section-header">
      <div class="section-header-left">
        <el-button text size="small" @click="$emit('navigate', '底稿目录')">← 返回目录</el-button>
        <h3 class="section-title">L8 附注披露（上市公司）</h3>
        <el-tag size="small">从L8-1/L8-2自动取数</el-tag>
      </div>
      <div class="section-header-right">
        <el-button size="small" @click="handleAI('disclosure')">
          <el-icon><MagicStick /></el-icon> AI辅助
        </el-button>
        <el-button size="small" @click="handleReview">
          <el-icon><Check /></el-icon> 复核
        </el-button>
        <el-button
          type="primary"
          plain
          size="small"
          :loading="isSyncing"
          :disabled="isReadonly || !projectId"
          data-testid="l8-disclosure-listed-sync"
          @click="syncToDisclosureNotes"
        >同步到附注</el-button>
        <el-button size="small" plain @click="jumpToNote">↩ 附注（五、67）</el-button>
      </div>
    </div>

    <!-- ═══ 方法论上下文 ═══ -->
    <div class="methodology-context">
      <div class="methodology-text">
        <strong>上市公司附注披露（财务费用）：</strong>
        按CAS30列示本期/上期金额。数据从L8-1审定表/L8-2明细表自动取得（EventBus订阅substantive:adjudicated刷新）。
        项目包括：利息费用/利息收入/汇兑损益/手续费/其他，与审定表结构对应。
      </div>
    </div>

    <!-- ═══ 附注表格（3列：项目/本期发生额/上期发生额，源模板 12 行） ═══ -->
    <el-table :data="displayRows" border size="small" style="width: 100%">
      <el-table-column prop="label" label="项目" min-width="200">
        <template #default="{ row }">
          <span :class="{ 'formula-value': row.derived, 'total-value': row.key === 'total' }">
            {{ row.label }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="本期发生额" width="180" align="right">
        <template #default="{ row }">
          <WpAmountInput
            v-if="!row.derived && !isReadonly"
            :model-value="row.current"
            :aria-label="`本期发生额 ${row.label}`"
            @change="(val: number) => updateInput('current', row.key, val)"
          />
          <span
            v-else
            :class="{ 'formula-value': row.derived, 'total-value': row.key === 'total' }"
            :title="row.derived ? L8_DERIVE_HINT[row.key] : undefined"
          >{{ fmtAmt(row.current) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="上期发生额" width="180" align="right">
        <template #default="{ row }">
          <WpAmountInput
            v-if="!row.derived && !isReadonly"
            :model-value="row.prior"
            :aria-label="`上期发生额 ${row.label}`"
            @change="(val: number) => updateInput('prior', row.key, val)"
          />
          <span
            v-else
            :class="{ 'formula-value': row.derived, 'total-value': row.key === 'total' }"
            :title="row.derived ? L8_DERIVE_HINT[row.key] : undefined"
          >{{ fmtAmt(row.prior) }}</span>
        </template>
      </el-table-column>
    </el-table>

    <!-- ═══ 利息资本化说明（源 xlsx r19/r20，仅上市侧） ═══ -->
    <el-card shadow="never" class="note-text-card">
      <template #header>
        <div class="section-header">
          <span class="card-title">利息资本化说明</span>
          <el-button size="small" @click="handleAI('capitalization')">
            <el-icon><MagicStick /></el-icon> AI辅助
          </el-button>
        </div>
      </template>
      <el-input
        v-model="capitalizationNote"
        type="textarea"
        :autosize="{ minRows: 2, maxRows: 6 }"
        placeholder="利息资本化金额已计入存货和在建工程。本期用于计算确定借款费用资本化金额的资本化率为XX%（上期：XX%）"
        :disabled="isReadonly"
        @change="saveCapitalizationNote"
      /></el-card>

    <!-- ═══ 附注文本说明 ═══ -->
    <el-card shadow="never" class="note-text-card">
      <template #header>
        <div class="section-header">
          <span class="card-title">附注文本说明</span>
          <el-button size="small" @click="handleAI('noteText')">
            <el-icon><MagicStick /></el-icon> AI辅助
          </el-button>
        </div>
      </template>
      <el-input
        v-model="noteText"
        type="textarea"
        :autosize="{ minRows: 3, maxRows: 8 }"
        placeholder="附注文本补充说明（如有特殊事项需披露）..."
        :disabled="isReadonly"
        @change="saveNoteText"
      />
    </el-card>

    <!-- ═══ 核对结论 ═══ -->
    <el-card shadow="never" class="conclusion-card">
      <template #header>
        <div class="section-header">
          <span class="card-title">核对结论</span>
          <el-button size="small" @click="handleAI('conclusion')">
            <el-icon><MagicStick /></el-icon> AI辅助
          </el-button>
        </div>
      </template>
      <el-input v-model="conclusion" type="textarea" :autosize="{ minRows: 2, maxRows: 6 }" placeholder="请填写附注核对结论..." :disabled="isReadonly" @change="saveConclusion" />
    </el-card>

    <!-- ═══ 编制提示 ═══ -->
    <details class="l8-details-tip">
      <summary>编制提示</summary>
      <ul>
        <li>数据自动从L8-1审定表取得（EventBus联动）</li>
        <li>合计行=利息费用−利息收入+汇兑损益+手续费+其他</li>
        <li>上市公司按CAS30第七十三条披露</li>
        <li>如有利息资本化需单独披露资本化金额及利率</li>
      </ul>
    </details>
  </div>
</template>

<script setup lang="ts">
/**
 * L8TabDisclosureListed — L8 附注披露（上市公司）
 *
 * Requirements: 7.4
 * - 3列结构：项目/本期金额/上期金额
 * - 从L8-1/L8-2自动取数（EventBus订阅刷新）
 * - AI辅助按钮per section
 */
import { computed, inject, onMounted, onUnmounted, onBeforeUnmount, ref } from 'vue'
import { MagicStick, Check } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'
import http from '@/utils/http'
import { eventBus } from '@/utils/eventBus'
import { fmtAmount } from '@/utils/formatters'
import WpAmountInput from '../../shared/WpAmountInput.vue'
import { useL8FormData } from '../../composables/useL8FormData'
import { useDisclosureAutoSync } from '../../composables/useDisclosureAutoSync'
import { buildNoteJumpRoute } from '@/views/composables/noteDisclosureReverseJump'
import {
  L8_NOTE_SECTION,
  buildL8DisplayRows,
  buildL8SyncPayload,
  createEmptyL8Period,
  type L8InputKey,
  type L8PeriodValues,
} from '../../composables/l8NoteSectionMap'
import {
  L8_DISCLOSURE_DATA_ITEM_ID,
  buildL8DisclosureSnapshot,
  restoreL8Disclosure,
} from '../../composables/l8DisclosureTabState'
import { handleDisclosureSyncError } from '../../composables/disclosureSyncError'

const props = defineProps<{
  wpId: string
  projectId: string
  isReadonly: boolean
  applicableStandards?: string[]
}>()

const emit = defineEmits<{
  (e: 'navigate', sheetName: string): void
}>()

const openReviewDialog = inject<(sectionId: string, sectionLabel?: string) => void>('openReviewDialog', () => {})
const autoSync = useDisclosureAutoSync({ isReadonly: () => props.isReadonly })
const router = useRouter()

// ─── FormData ────────────────────────────────────────────────────────────────

const formData = useL8FormData({
  wpId: computed(() => props.wpId),
  projectId: computed(() => props.projectId),
})

// ─── 附注行数据（源 xlsx 五、67 r7~r18 共 12 行，3 个派生小计 + 合计） ───────
//
// 🔴 只持久化 8 个**录入行**，派生行由 `buildL8DisplayRows` 读时推导
//    （派生值持久化会在编辑后错位）。
const DATA_ITEM_ID = L8_DISCLOSURE_DATA_ITEM_ID.listed

const current = ref<L8PeriodValues>(createEmptyL8Period())
const prior = ref<L8PeriodValues>(createEmptyL8Period())

const displayRows = computed(() => buildL8DisplayRows(current.value, prior.value))

/** 派生行公式提示（tooltip；源模板计算关系） */
const L8_DERIVE_HINT: Record<string, string> = {
  interestExpense: '利息费用 = 利息费用总额 − 利息资本化',
  interestNet: '利息净支出 = 利息费用 − 利息收入',
  exchangeNet: '汇兑净损失 = 汇兑损失 − 汇兑收益 − 汇兑损益资本化',
  total: '合计 = 利息净支出 + 承兑汇票贴息 + 汇兑净损失 + 手续费及其他',
}

function updateInput(period: 'current' | 'prior', key: L8InputKey, value: number) {
  const target = period === 'current' ? current : prior
  target.value = { ...target.value, [key]: value }
  _triggerSave()
}

// ─── State ───────────────────────────────────────────────────────────────────

const noteText = ref('')
const capitalizationNote = ref('')
const isSyncing = ref(false)

// ─── Handlers ────────────────────────────────────────────────────────────────

function _triggerSave() {
  formData.debouncedSave(DATA_ITEM_ID, {
    remark: JSON.stringify({ current: current.value, prior: prior.value }),
  })
  autoSync.scheduleAutoSync(syncToDisclosureNotes)
}

function saveNoteText() {
  formData.debouncedSave('L8-disclosure-listed-note', { remark: noteText.value || null })
}

function saveCapitalizationNote() {
  formData.debouncedSave('L8-disclosure-listed-capitalization', {
    remark: capitalizationNote.value || null,
  })
  autoSync.scheduleAutoSync(syncToDisclosureNotes)
}

// ─── 同步到附注 ──────────────────────────────────────────────────────────────

async function syncToDisclosureNotes(): Promise<void> {
  if (isSyncing.value || !props.projectId || props.isReadonly) return
  const payload = buildL8SyncPayload(props.wpId, buildL8DisclosureSnapshot('listed', {
    current: current.value,
    prior: prior.value,
    capitalizationNote: capitalizationNote.value,
  }))
  if (!payload) {
    ElMessage.warning('当前项目准则不适用上市附注同步')
    return
  }
  isSyncing.value = true
  try {
    await http.post(`/api/projects/${props.projectId}/disclosure-notes/sync-from-workpaper`, payload)
    ElMessage.success('已同步到附注（五、67 财务费用）')
    eventBus.emit('disclosure:note-text-updated' as any, {
      wpCode: 'L8',
      projectId: props.projectId,
      sectionIds: [L8_NOTE_SECTION.listed],
    })
  } catch (err) {
    handleDisclosureSyncError(err)
  } finally {
    isSyncing.value = false
  }
}

function jumpToNote() {
  const route = buildNoteJumpRoute(props.projectId, 'L8', 'listed')
  if (route) {
    router.push(route)
  } else {
    ElMessage.warning('缺少项目上下文，无法跳转附注')
  }
}

// ─── Conclusion ──────────────────────────────────────────────────────────────

const conclusion = ref('')

function saveConclusion() {
  formData.debouncedSave('L8-disc-listed-conclusion', { remark: conclusion.value || null })
}

function handleAI(section: string) {
  import('@/utils/http').then(({ default: h }) => {
    h.post(`/api/workpapers/${props.wpId}/ai/generate-text`, {
      section: `l8-disclosure-listed-${section}`,
      prompt: `请基于财务费用底稿"${section}"区段数据，给出审计分析建议`,
      context: { section, wpId: props.wpId },
    }).catch(() => {})
  })
}
function handleReview() { openReviewDialog?.('L8-disclosure-listed', '附注(上市)') }

// ─── Format ──────────────────────────────────────────────────────────────────

/** 只读金额走平台单一真源 */
const fmtAmt = (val: number) => fmtAmount(val)

// ─── EventBus: subscribe adjudicated 刷新 ────────────────────────────────────

function handleAdjudicated() {
  formData.loadData().then(() => _restoreData())
}

// ─── Lifecycle ───────────────────────────────────────────────────────────────

onMounted(async () => {
  await formData.loadData()
  _restoreData()
  eventBus.on('substantive:adjudicated' as any, handleAdjudicated)
})

onUnmounted(() => {
  eventBus.off('substantive:adjudicated' as any, handleAdjudicated)
})

onBeforeUnmount(() => { autoSync.cancelPending() })

/**
 * 反序列化（restoreL8Disclosure，离屏同步共用）。
 *
 * 新格式 `{current:{...}, prior:{...}}`（按录入键）；
 * 旧格式是 7 行数组 `[{item,currentAmount,priorAmount}...]`（自造行名），
 * 按行名映射到源模板录入键，映射不到的丢弃。
 */
function _restoreData() {
  const saved = restoreL8Disclosure('listed', formData.allResponses.value)
  if (saved.periods) {
    current.value = saved.periods.current
    prior.value = saved.periods.prior
  }
  if (saved.noteText) noteText.value = saved.noteText
  if (saved.capitalizationNote) capitalizationNote.value = saved.capitalizationNote
  if (saved.conclusion) conclusion.value = saved.conclusion
}
</script>

<style scoped>
.l8-tab-disclosure-listed { padding: 12px; font-size: var(--wp-font-size, 13px); }
.section-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; flex-wrap: wrap; gap: 8px; }
.section-header-left { display: flex; align-items: center; gap: 8px; }
.section-header-right { display: flex; align-items: center; gap: 8px; }
.section-title { margin: 0; font-size: 15px; font-weight: 600; color: #303133; }
.methodology-context { border-left: 4px solid #e6a23c; background: #fdf6ec; padding: 12px 16px; border-radius: 0 6px 6px 0; margin-bottom: 16px; }
.methodology-text { font-size: var(--wp-font-size, 13px); color: #6b5900; line-height: 1.6; }
.formula-value { color: #409eff; font-weight: 500; }
.total-value { font-weight: 700; color: #303133; }
:deep(.el-table) { font-size: var(--wp-font-size, 13px); }
.note-text-card { margin-top: 16px; }
.card-title { font-size: 14px; font-weight: 600; color: #303133; }
.conclusion-card { margin-top: 16px; }
.l8-details-tip { margin-top: 16px; padding: 12px 16px; background: #fafafa; border: 1px solid #ebeef5; border-radius: 6px; font-size: var(--wp-font-size, 13px); color: #606266; }
.l8-details-tip summary { cursor: pointer; font-weight: 500; color: #303133; }
.l8-details-tip ul { padding-left: 20px; margin: 8px 0 0; line-height: 1.8; }
</style>
