<template>
  <el-dialog
    :model-value="modelValue"
    title="标记线下留存或不适用"
    width="min(520px, calc(100vw - 24px))"
    append-to-body
    :close-on-click-modal="false"
    :before-close="beforeClose"
    data-testid="evidence-waiver-dialog"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <p class="ewd-desc" data-testid="evidence-waiver-desc">
      标记后，本组底稿{{ requirementKey ? `（${requirementKey}）` : '' }}的「{{ label }}」按已处理计，{{ effectText }}；放行可以撤销。
    </p>
    <div class="ewd-field">
      <div :id="kindLabelId" class="ewd-field__label">放行方式</div>
      <el-radio-group v-model="kind" :aria-labelledby="kindLabelId" data-testid="evidence-waiver-kind">
        <el-radio v-for="opt in WAIVER_KIND_OPTIONS" :key="opt.value" :value="opt.value" :data-kind="opt.value">
          {{ opt.label }}
        </el-radio>
      </el-radio-group>
    </div>
    <div class="ewd-field">
      <label :for="reasonId" class="ewd-field__label">放行理由</label>
      <el-input
        :id="reasonId"
        v-model="reason"
        type="textarea"
        :rows="4"
        maxlength="1000"
        placeholder="写明证据在哪里留存或为什么不适用，例如：盘点记录原件存放于客户仓库档案室，已现场查验并记入底稿"
        data-testid="evidence-waiver-reason"
      />
      <div class="ewd-count" :class="{ 'is-short': !reasonOk }" data-testid="evidence-waiver-count">
        {{ reasonOk ? `已填 ${reasonLength} 字` : `已填 ${reasonLength} 字，去掉首尾空白后至少 ${WAIVER_REASON_MIN_CHARS} 字` }}
      </div>
    </div>
    <template #footer>
      <el-button :disabled="submitting" @click="emit('update:modelValue', false)">取消</el-button>
      <el-button
        type="primary"
        :loading="submitting"
        :disabled="!canSubmit"
        data-testid="evidence-waiver-submit"
        @click="submit"
      >确认标记</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/**
 * 证据放行弹窗（spec attachment-evidence-policy-closure R3，design §3.2 / §5）
 *
 * 合伙人把本组底稿的某类证据标为「线下留存」或「不适用」：选方式、写理由（去空白后至少 10 字），
 * 提交 `POST /api/projects/{projectId}/evidence-waivers`；成功 emit `waived` 并关闭，失败显示后端中文原因、弹窗不关。
 */
import { computed, ref, useId, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '@/services/apiProxy'
import { attachments as P_att } from '@/services/apiPaths'
import {
  WAIVER_KIND_OPTIONS,
  WAIVER_REASON_MIN_CHARS,
  isRequiredLevel,
  notifyWaiverError,
  waiverReasonLength,
  type EvidenceLevel,
  type EvidenceWaiverResult,
} from './evidenceRequirementView'

const props = defineProps<{
  modelValue: boolean
  projectId: string
  wpId: string
  evidenceType: string
  label: string
  requirementKey?: string
  /** 要求行级别；建议项本来就不阻断，说明里不写「不再被阻断」（与撤销确认的两种说法一致） */
  level?: EvidenceLevel
}>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  waived: [result: EvidenceWaiverResult]
}>()

const kindLabelId = `ewd-kind-${useId()}`
const reasonId = `ewd-reason-${useId()}`
const kind = ref('')
const reason = ref('')
const submitting = ref(false)

const effectText = computed(() => (isRequiredLevel({ level: props.level })
  ? '签字、导出和归档不再因缺这类证据被阻断' : '不再提示建议补充'))
const reasonLength = computed(() => waiverReasonLength(reason.value))
const reasonOk = computed(() => reasonLength.value >= WAIVER_REASON_MIN_CHARS)
const canSubmit = computed(() =>
  !!kind.value && reasonOk.value && !submitting.value && !!props.projectId && !!props.wpId && !!props.evidenceType,
)

// 每次打开都从空表单开始（不沿用上一类证据的方式与理由）
watch(() => props.modelValue, (open) => {
  if (!open) return
  kind.value = ''
  reason.value = ''
})

/** 提交中不让关：关掉就看不到失败原因 */
function beforeClose(done: () => void) {
  if (!submitting.value) done()
}

async function submit() {
  if (!canSubmit.value) return
  submitting.value = true
  try {
    const result = await api.post<EvidenceWaiverResult>(P_att.evidenceWaivers(props.projectId), {
      wp_id: props.wpId,
      evidence_type: props.evidenceType,
      kind: kind.value,
      reason: reason.value.trim(),
    }, { _silent: true } as any)
    const kindLabel = WAIVER_KIND_OPTIONS.find((opt) => opt.value === kind.value)?.label ?? ''
    ElMessage.success(`已把「${props.label}」标记为${kindLabel}`)
    emit('waived', result)
    emit('update:modelValue', false)
  } catch (error) {
    notifyWaiverError(error, '标记')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.ewd-desc {
  margin: 0 0 12px;
  color: var(--gt-color-text-regular, #606266);
  font-size: var(--gt-font-size-sm);
  line-height: 1.6;
}
.ewd-field { margin-bottom: 12px; }
.ewd-field__label {
  display: block;
  margin-bottom: 6px;
  font-size: var(--gt-font-size-sm);
  font-weight: 600;
  color: var(--gt-color-text-primary, #303133);
}
.ewd-count {
  margin-top: 4px;
  font-size: 12px;
  color: var(--gt-color-text-tertiary, #909399);
}
.ewd-count.is-short { color: var(--el-color-warning, #e6a23c); }
</style>
