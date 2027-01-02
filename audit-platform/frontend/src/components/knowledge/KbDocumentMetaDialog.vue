<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="min(520px, calc(100vw - 24px))"
    :append-to-body="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <p v-if="loading" role="status">正在读取属性…</p>
    <p v-if="errorText" class="gt-kb-meta-error" role="alert">{{ errorText }}</p>
    <p v-if="statusText" role="status">{{ statusText }}</p>
    <form v-if="ready" class="gt-kb-meta-form" @submit.prevent="save">
      <p v-if="!canManage" class="gt-kb-meta-hint">只读。只有能管理这篇文档的人可以修改。</p>
      <label>
        来源链接
        <input v-model="form.source_url" type="url" aria-label="来源链接" :disabled="readOnly" />
      </label>
      <label>
        作者 / 发布机构
        <input v-model="form.author" type="text" aria-label="作者或发布机构" :disabled="readOnly" />
      </label>
      <label>
        发布日期
        <input v-model="form.published_on" type="date" aria-label="发布日期" :disabled="readOnly" />
      </label>
      <label>
        生效日期
        <input v-model="form.effective_on" type="date" aria-label="生效日期" :disabled="readOnly" />
      </label>
      <label>
        失效日期
        <input v-model="form.expired_on" type="date" aria-label="失效日期" :disabled="readOnly" />
      </label>
      <label>
        权威级别
        <select v-model="form.authority_level" aria-label="权威级别" :disabled="readOnly">
          <option value="">未设置</option>
          <option v-for="item in AUTHORITY_OPTIONS" :key="item.value" :value="item.value">{{ item.label }}</option>
        </select>
      </label>
    </form>
    <template #footer>
      <button type="button" @click="close">关闭</button>
      <button v-if="canManage" type="button" :disabled="saving || loading || !ready" @click="save">保存</button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api } from '@/services/apiProxy'
import { knowledgeLibrary as P_kl } from '@/services/apiPaths'

const AUTHORITY_OPTIONS = [
  { value: 'law', label: '法律法规' },
  { value: 'standard', label: '准则' },
  { value: 'regulation', label: '监管规定' },
  { value: 'guidance', label: '指引' },
  { value: 'internal', label: '所内资料' },
  { value: 'external', label: '外部观点' },
] as const

const props = defineProps<{
  modelValue: boolean
  docId: string
  docName?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const loading = ref(false)
const saving = ref(false)
const ready = ref(false)
const canManage = ref(false)
const errorText = ref('')
const statusText = ref('')
const form = reactive({
  source_url: '',
  author: '',
  published_on: '',
  effective_on: '',
  expired_on: '',
  authority_level: '',
})

const title = computed(() => (props.docName ? `文档属性：${props.docName}` : '文档属性'))
const readOnly = computed(() => !canManage.value)

function textOrEmpty(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function emptyToNull(value: string): string | null {
  const text = value.trim()
  return text ? text : null
}

function readErrorDetail(error: unknown, fallback: string): string {
  const body = error as { response?: { data?: { detail?: unknown } }; data?: { detail?: unknown } }
  const detail = body?.response?.data?.detail ?? body?.data?.detail
  return typeof detail === 'string' && detail.trim() ? detail.trim() : fallback
}

function applyView(data: Record<string, unknown> | null | undefined) {
  form.source_url = textOrEmpty(data?.source_url)
  form.author = textOrEmpty(data?.author)
  form.published_on = textOrEmpty(data?.published_on)
  form.effective_on = textOrEmpty(data?.effective_on)
  form.expired_on = textOrEmpty(data?.expired_on)
  form.authority_level = textOrEmpty(data?.authority_level)
  canManage.value = data?.can_manage === true
}

async function load() {
  if (!props.docId) {
    ready.value = false
    errorText.value = '没有要查看的文档'
    return
  }
  loading.value = true
  errorText.value = ''
  try {
    const data = await api.get(P_kl.documentMetadata(props.docId), { _silent: true } as any)
    applyView(data)
    ready.value = true
  } catch (error) {
    ready.value = false
    canManage.value = false
    errorText.value = readErrorDetail(error, '读取属性失败')
  } finally {
    loading.value = false
  }
}

function payload() {
  return {
    source_url: emptyToNull(form.source_url),
    author: emptyToNull(form.author),
    published_on: emptyToNull(form.published_on),
    effective_on: emptyToNull(form.effective_on),
    expired_on: emptyToNull(form.expired_on),
    authority_level: emptyToNull(form.authority_level),
  }
}

async function save() {
  if (!canManage.value || saving.value || !props.docId) return
  saving.value = true
  errorText.value = ''
  statusText.value = ''
  try {
    await api.put(P_kl.documentMetadata(props.docId), payload())
    await load()
    if (ready.value) statusText.value = '已保存'
  } catch (error) {
    errorText.value = readErrorDetail(error, '保存失败，请稍后重试')
  } finally {
    saving.value = false
  }
}

function close() {
  emit('update:modelValue', false)
}

watch(
  () => [props.modelValue, props.docId] as const,
  ([open]) => {
    statusText.value = ''
    if (open) void load()
  },
  { immediate: true },
)
</script>

<style scoped>
.gt-kb-meta-form {
  display: grid;
  gap: 10px;
}
.gt-kb-meta-form label {
  display: grid;
  gap: 4px;
  font-size: var(--gt-font-size-sm, 13px);
}
.gt-kb-meta-form input,
.gt-kb-meta-form select {
  width: 100%;
  box-sizing: border-box;
}
.gt-kb-meta-hint,
.gt-kb-meta-error {
  margin: 0 0 8px;
  font-size: var(--gt-font-size-xs, 12px);
}
.gt-kb-meta-error {
  color: var(--gt-color-danger, #c45656);
}
</style>
