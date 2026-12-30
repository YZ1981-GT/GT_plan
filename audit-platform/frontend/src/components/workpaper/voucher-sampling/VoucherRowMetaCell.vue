<script setup lang="ts">
/**
 * 宿主凭证检查表的「来源」列（spec voucher-identity-writeback-and-audit-phase 需求 4.8，任务 10~13）
 *
 * 一列放下：阶段 / 来源 / 配对状态 / 存续核对标签（VoucherRowMetaTag），配不上的行再给「多科目」入口看整张凭证
 * （VoucherPairingCell）。宿主的对方科目列多半是可编辑输入框，不替换它，入口放在这一列。
 */
import { computed, inject, ref } from 'vue'
import { ElMessage } from 'element-plus'
import http from '@/utils/http'
import { handleApiError } from '@/utils/errorHandler'
import { WorkpaperRuntimeContextKey } from '../composables/useWorkpaperScaffold'
import VoucherRowMetaTag from './VoucherRowMetaTag.vue'
import VoucherPairingCell from './VoucherPairingCell.vue'
import VoucherEvidenceTag from './VoucherEvidenceTag.vue'
import VoucherConclusionTag from './VoucherConclusionTag.vue'
import VoucherDispositionButton from './VoucherDispositionButton.vue'
import VoucherRowDrop from './VoucherRowDrop.vue'
import { metaOf, MULTI_ACCOUNT, adoptCheckSuggestion } from '../composables/shared/voucherCheckFill'
import { rebaseChecklistVersions, type ChecklistVersionChange } from '@/composables/workpaper/checklistCas'
import { sampleReasonLabel } from './samplingReasons'

const props = defineProps<{
  row: unknown
  /** 年审阶段的预审行（只读） */
  locked?: boolean
  projectId: string
  /** 审计年度（看整张凭证时兜底；行上凭证键带年度时以键为准）；项目没填审计年度为 null */
  year?: number | null
  /** 本行科目：分录过多的凭证跳序时账时定位用 */
  accountCode?: string | null
}>()

const multi = computed(() => {
  const pr = metaOf(props.row)?.pr
  return pr === 'multi' || pr === 'large'
})

/** 一键抽凭写入的选取原因（关键项目 / MUS 命中 / 随机 / 截止窗口 / 全查 / 穿行）；旧行没有就不显示 */
const reason = computed(() => sampleReasonLabel(metaOf(props.row)?.why))

const VERDICT_LABEL: Record<string, string> = { yes: '是', no: '否', unknown: '无法判断' }
const VERDICT_TYPE: Record<string, 'success' | 'danger' | 'info' | 'primary'> = {
  yes: 'success', no: 'danger', unknown: 'info', fill: 'primary',
}

const emit = defineEmits<{
  /** 「填入」写库成功后通知宿主：截止表据此重算跨期（K8 表格的行是计算副本，宿主自己改源数据） */
  (e: 'filled', field: string, value: unknown): void
}>()

function blank(value: unknown): boolean {
  return value === undefined || value === null || value === '' || value === 0
}

/** 识别写入的核对建议。只展示；点「采纳」才写入对应核对列。「填入」建议只在该字段为空时给按钮 */
const aiItems = computed(() => {
  const meta = metaOf(props.row)
  const ai = meta?.ai
  if (!ai) return []
  const row = (props.row || {}) as Record<string, unknown>
  return Object.entries(ai).map(([key, item]) => ({
    key,
    fill: item.v === 'fill',
    label: item.v === 'fill' ? `AI识别：${item.value}` : `AI建议：${VERDICT_LABEL[item.v] || '无法判断'}`,
    type: VERDICT_TYPE[item.v] || 'info',
    why: item.why,
    adopted: !!meta?.ai_adopt?.[key]?.by,
    filledAlready: item.v === 'fill' && !blank(row[key]),
  }))
})

const unopenedAdopt = computed(() => {
  const adopt = metaOf(props.row)?.ai_adopt
  if (!adopt) return false
  const items = Object.values(adopt)
  const adopted = items.some((item) => !!item.by)
  const opened = items.some((item) => item.opened === true)
  return adopted && !opened
})

const runtime = inject(WorkpaperRuntimeContextKey, null)
const adopting = ref(false)
const drafting = ref(false)

/** 与后端 voucher_evidence_drafts 的异常说明栏 + 支持性文件栏同一组字段 */
const DRAFT_FIELDS = [
  'abnormalDesc', 'abnormalNote', 'supportingDoc', 'supportDoc', 'supportingDocs', 'supportDocs',
  'supportingDocDesc', 'otherSupportDocs', 'otherEvidence',
]
const AI_DRAFT_PREFIX = '【AI 草稿】'
const hasDraft = computed(() => {
  const row = props.row as Record<string, unknown> | null
  return !!row && DRAFT_FIELDS.some((k) => typeof row[k] === 'string' && (row[k] as string).includes(AI_DRAFT_PREFIX))
})

/** 本行在服务端的定位：底稿 + 分录指纹或行号（与后端 voucher_sampling_ledger_rows.ROW_ID_KEYS 同序） */
function rowTarget(row: Record<string, unknown>): { wp_id: string; line_fp: string; row_id: string } | null {
  const wpId = runtime?.wpId.value
  const lfp = metaOf(row)?.lfp || ''
  const rowId = ['rowId', 'id', 'rowKey'].map((k) => row[k]).find((v): v is string => typeof v === 'string' && !!v) ?? ''
  if (!wpId || (!lfp && !rowId)) return null
  return { wp_id: wpId, line_fp: lfp, row_id: rowId }
}

interface DraftResult {
  written?: boolean
  field?: string | null
  text?: string | null
  reason?: string | null
  disposition?: { available?: boolean } | null
  changes?: Record<string, unknown>
  /** 写后版本号：本页保存基线据此前移，否则下一次保存 409 */
  versions?: ChecklistVersionChange[]
}

/**
 * 生成 / 确认检查记录草稿：服务端事实校验通过并写库后，才按返回的 changes（或 field/text）改本地行。
 * 有异常时只提示用本行已有的「异常处置」按钮，不另做一套。
 */
async function runDraft(action: 'generate' | 'confirm'): Promise<void> {
  if (props.locked || drafting.value) return
  const row = props.row as Record<string, unknown>
  const target = rowTarget(row)
  if (!target) {
    ElMessage.warning('这一行缺少分录标识，请先保存底稿再生成')
    return
  }
  drafting.value = true
  const path = action === 'generate' ? 'check-note' : 'check-note/confirm'
  try {
    const res = await http.post(`/api/projects/${props.projectId}/sampling/ledger/drafts/${path}`, target, {
      _silent: true, timeout: 180000,
    } as any)
    const data = (res.data || {}) as DraftResult
    rebaseChecklistVersions(data.versions)
    if (!data.written) {
      ElMessage.warning(data.reason || (action === 'generate' ? '检查记录未写入' : '没有可确认的草稿'))
      return
    }
    const changes = data.changes && Object.keys(data.changes).length
      ? data.changes
      : (data.field ? { [data.field]: data.text ?? '' } : {})
    Object.assign(row, changes)
    if (action === 'confirm') ElMessage.success('已确认草稿')
    else if (data.disposition?.available) {
      ElMessage.warning('已写入检查记录草稿，发现异常：可用本行「异常处置」记入未更正错报或去调整分录')
    } else ElMessage.success('已写入检查记录草稿，请核对后确认')
  } catch (error) {
    handleApiError(error, action === 'generate' ? '生成检查记录' : '确认草稿')
  } finally {
    drafting.value = false
  }
}

/**
 * 先由服务端写核对列并记采纳人（与批量同一套写入），成功后再改本地行。
 * 只改本地行不调后端时，宿主不保存就丢；之后宿主用旧值保存还会盖掉。
 */
async function adopt(key: string): Promise<void> {
  if (props.locked || adopting.value) return
  const row = props.row as Record<string, unknown>
  const meta = metaOf(row)
  const wpId = runtime?.wpId.value
  // 与后端 voucher_sampling_ledger_rows.ROW_ID_KEYS 同序
  const rowId = ['rowId', 'id', 'rowKey'].map((k) => row[k]).find((v): v is string => typeof v === 'string' && !!v) ?? ''
  if (!wpId || (!meta?.lfp && !rowId)) {
    ElMessage.warning('这一行缺少分录标识，请先保存底稿再采纳')
    return
  }
  adopting.value = true
  try {
    const res = await http.post(`/api/projects/${props.projectId}/sampling/ledger/adopt`, {
      mode: 'one',
      rows: [{ wp_id: wpId, line_fp: meta?.lfp || '', row_id: rowId, keys: [key] }],
    }, { _silent: true } as any)
    const data = (res.data || {}) as {
      adopted?: number, by?: string, at?: string, written?: Record<string, unknown>, skipped?: Array<{ reason?: string }>
    }
    rebaseChecklistVersions((res.data as { versions?: ChecklistVersionChange[] } | undefined)?.versions)
    const value = data.written?.[key]
    if (!data.adopted || !data.by || !data.at || value === undefined) {
      ElMessage.warning(data.skipped?.[0]?.reason || '没有采纳：底稿里这一行已变化')
      return
    }
    const isFill = metaOf(row)?.ai?.[key]?.v === 'fill'
    adoptCheckSuggestion(row, key, { by: data.by, at: data.at, value })
    if (isFill) emit('filled', key, value)
    ElMessage.success(isFill ? '已填入' : '已采纳')
  } catch (error) {
    handleApiError(error, '采纳核对建议')
  } finally {
    adopting.value = false
  }
}
</script>

<template>
  <span class="gt-voucher-row-meta-cell">
    <VoucherRowMetaTag :row="row" :locked="locked" />
    <el-tag v-if="reason" size="small" effect="plain" type="success" title="选取原因" data-testid="voucher-row-reason">{{ reason }}</el-tag>
    <span
      v-for="item in aiItems"
      :key="item.key"
      class="gt-voucher-ai"
      data-testid="voucher-row-ai"
    >
      <el-tag size="small" effect="plain" :type="item.type">{{ item.label }}</el-tag>
      <span class="gt-voucher-ai-why">{{ item.why }}</span>
      <el-button
        v-if="!item.adopted && !locked && !item.filledAlready"
        link
        size="small"
        type="primary"
        :data-testid="item.fill ? 'voucher-row-ai-fill' : 'voucher-row-ai-adopt'"
        :loading="adopting"
        @click.stop="() => adopt(item.key)"
      >{{ item.fill ? '填入' : '采纳' }}</el-button>
      <span v-else-if="item.adopted" data-testid="voucher-row-ai-adopted">{{ item.fill ? '已填入' : '已采纳' }}</span>
    </span>
    <span v-if="unopenedAdopt" class="gt-voucher-ai-why" data-testid="voucher-row-ai-unopened">未打开附件</span>
    <template v-if="!locked">
      <el-button
        link
        size="small"
        type="primary"
        title="按本行凭证、附件识别结果和账面生成检查记录草稿，写进异常说明或支持性文件栏"
        data-testid="voucher-row-draft-note"
        :loading="drafting"
        @click.stop="() => runDraft('generate')"
      >生成检查记录</el-button>
      <el-button
        v-if="hasDraft"
        link
        size="small"
        type="success"
        data-testid="voucher-row-draft-confirm"
        :loading="drafting"
        @click.stop="() => runDraft('confirm')"
      >确认草稿</el-button>
    </template>
    <VoucherPairingCell
      v-if="multi"
      :row="row"
      :account="MULTI_ACCOUNT"
      :project-id="projectId"
      :year="year"
      :account-code="accountCode"
    />
    <!-- 凭证证据：本底稿份数、他稿提示与引用（spec attachment-voucher-evidence-binding 需求 3） -->
    <VoucherEvidenceTag :row="row" :project-id="projectId" :locked="locked" />
    <!-- 他稿结论：同一凭证在其他可见底稿的检查结论（spec voucher-workflow-linkage-lineage-closure R6） -->
    <VoucherConclusionTag :row="row" :project-id="projectId" />
    <!-- 异常行处置：记入未更正错报 / 去调整分录（R7） -->
    <VoucherDispositionButton :row="row" :project-id="projectId" :locked="locked" />
    <VoucherRowDrop :row="row" :locked="locked" />
  </span>
</template>

<style scoped>
.gt-voucher-row-meta-cell {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}
.gt-voucher-ai {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
}
.gt-voucher-ai-why {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
