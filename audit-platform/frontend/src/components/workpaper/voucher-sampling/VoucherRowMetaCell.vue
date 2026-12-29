<script setup lang="ts">
/**
 * 宿主凭证检查表的「来源」列（spec voucher-identity-writeback-and-audit-phase 需求 4.8，任务 10~13）
 *
 * 一列放下：阶段 / 来源 / 配对状态 / 存续核对标签（VoucherRowMetaTag），配不上的行再给「多科目」入口看整张凭证
 * （VoucherPairingCell）。宿主的对方科目列多半是可编辑输入框，不替换它，入口放在这一列。
 */
import { computed } from 'vue'
import VoucherRowMetaTag from './VoucherRowMetaTag.vue'
import VoucherPairingCell from './VoucherPairingCell.vue'
import VoucherEvidenceTag from './VoucherEvidenceTag.vue'
import VoucherConclusionTag from './VoucherConclusionTag.vue'
import VoucherDispositionButton from './VoucherDispositionButton.vue'
import VoucherRowDrop from './VoucherRowDrop.vue'
import { metaOf, MULTI_ACCOUNT, adoptCheckSuggestion } from '../composables/shared/voucherCheckFill'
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
const VERDICT_TYPE: Record<string, 'success' | 'danger' | 'info'> = { yes: 'success', no: 'danger', unknown: 'info' }

/** 识别写入的核对建议。只展示；点「采纳」才写入对应核对列 */
const aiItems = computed(() => {
  const meta = metaOf(props.row)
  const ai = meta?.ai
  if (!ai) return []
  return Object.entries(ai).map(([key, item]) => ({
    key,
    label: VERDICT_LABEL[item.v] || '无法判断',
    type: VERDICT_TYPE[item.v] || 'info',
    why: item.why,
    adopted: !!meta?.ai_adopt?.[key]?.by,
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

function adopt(key: string): void {
  if (props.locked) return
  const row = props.row as Record<string, unknown>
  let by = ''
  try {
    const cached = sessionStorage.getItem('user')
    if (cached) {
      const user = JSON.parse(cached) as { full_name?: string; username?: string }
      by = (user.full_name || user.username || '').trim()
    }
  } catch { /* 没有登录缓存时下面留空，不记一笔没有人的采纳 */ }
  if (!by) return
  adoptCheckSuggestion(row, key, { by, at: new Date().toISOString() })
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
      <el-tag size="small" effect="plain" :type="item.type">AI建议：{{ item.label }}</el-tag>
      <span class="gt-voucher-ai-why">{{ item.why }}</span>
      <el-button
        v-if="!item.adopted && !locked"
        link
        size="small"
        type="primary"
        data-testid="voucher-row-ai-adopt"
        @click.stop="adopt(item.key)"
      >采纳</el-button>
      <span v-else-if="item.adopted" data-testid="voucher-row-ai-adopted">已采纳</span>
    </span>
    <span v-if="unopenedAdopt" class="gt-voucher-ai-why" data-testid="voucher-row-ai-unopened">未打开附件</span>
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
