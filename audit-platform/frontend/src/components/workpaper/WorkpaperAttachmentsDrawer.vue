<script setup lang="ts">
/**
 * WorkpaperAttachmentsDrawer — 底稿「本底稿关联附件」面板（双向可见）
 *
 * 复用反查端点 GET /api/working-papers/{wpId}/attachments（见 attachments.py），
 * 列出关联到本底稿的证据附件：名称/类型/关联类型/来源/大小/时间 + 预览/下载 +
 * 「在附件管理中查看」+ 可编辑时「解除关联」。
 *
 * Wave 2：来源 tag；Wave 3：解除关联（canEdit 门控）；Wave 4：证据类型声明 / 缺证据提示。
 */
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/services/apiProxy'
import { attachments as P_att } from '@/services/apiPaths'
import { downloadFile } from '@/utils/http'
import { handleApiError } from '@/utils/errorHandler'
import { View, Download, TopRight, Link } from '@element-plus/icons-vue'
import AttachmentPreview from '@/components/extension/AttachmentPreview.vue'
import EvidenceWaiverDialog from './EvidenceWaiverDialog.vue'
import { SOURCE_LABEL, resolveSourceKeys, canUnlinkSources } from './workpaperAttachmentSources'
import {
  isBlockingRequirement, isRequiredLevel, providedElsewhereText, requirementSummary,
  revokeEvidenceWaiver, waiverText, type EvidenceRequirementBase,
} from './evidenceRequirementView'
import {
  EVIDENCE_TYPE_LABEL,
  EVIDENCE_TYPE_OPTIONS,
  evidencePositionLabel,
  uploadWorkpaperEvidence,
} from '@/components/attachment/workpaperEvidence'

/** 函证声明的逐笔判定（spec attachment-confirmation-evidence-loop 需求 6）：按工作簿登记的函证统计 */
type ConfirmationBreakdown = {
  total: number
  replied: number
  alternative: number
  missing: number
  missing_items?: Array<{ confirmation_id: string; counterparty: string | null; confirm_type?: string; reason: string }>
}
/** 「凭证」类声明的抽凭样本逐笔统计（spec attachment-voucher-evidence-binding 需求 5.2；只展示，不改是否满足） */
type VoucherSamples = {
  total: number
  with_evidence: number
  missing: number
  truncated?: boolean
  missing_items?: Array<{ voucher_key: string; label: string; phase?: string | null; source?: string; reason?: string }>
}
/** 级别 / 提供方 / 放行等公共字段见 evidenceRequirementView（spec attachment-evidence-policy-closure design §2.3） */
type EvidenceRequirement = EvidenceRequirementBase & {
  breakdown?: ConfirmationBreakdown | null; samples?: VoucherSamples | null
}
type EvidencePosition = {
  link_id: string; sheet_name: string | null; cell_ref: string | null; page_ref: string | null; voucher_key?: string | null
}

type StaleInfo = {
  has_stale: boolean
  level?: 'definite' | 'conservative' | null
  items?: Array<{ kind?: string; id?: string; reason?: string; label?: string }>
  project_id?: string | null
}

const props = defineProps<{
  modelValue: boolean
  wpId: string
  projectId: string
  wpCode?: string
  /** 有底稿编辑权时显示解除关联；默认 false（只读） */
  canEdit?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()

const router = useRouter()
type AttachmentLoadStatus = 'idle' | 'loading' | 'ready' | 'empty' | 'forbidden' | 'error'
const loading = ref(false)
const loadStatus = ref<AttachmentLoadStatus>('idle')
const loadError = ref('')
let loadSeq = 0
let loadAbort: AbortController | null = null
const unlinkingId = ref<string | null>(null)
const uploading = ref(false)
const fileInputRef = ref<HTMLInputElement | null>(null)
const rows = ref<any[]>([])
const evidenceRequirements = ref<EvidenceRequirement[]>([])
const staleInfo = ref<StaleInfo | null>(null)

/** 顶部说明：必传缺几类（签字 / 导出 / 归档前阻断）、建议补充几类（只提示） */
const evidenceSummary = computed(() => requirementSummary(evidenceRequirements.value))

/**
 * 放行 / 撤销入口只认附件视图响应顶层的 `can_waive_evidence`：后端与放行写路径同一实现（项目编辑权限含归档 423
 * + 合伙人级）。前端角色上下文是跨项目最高角色、换账号不重置，判不准；没有该字段或加载失败一律按 false。
 */
const canWaive = ref(false)
const waiverVisible = ref(false)
const waiverTarget = ref<EvidenceRequirement | null>(null)
const revokingType = ref<string | null>(null)

const showStaleTip = computed(() => !!staleInfo.value?.has_stale)

const hasConfirmationOnly = computed(() =>
  rows.value.some((row) => {
    const keys = resolveSourceKeys(row)
    return keys.includes('confirmation') && !canUnlinkSources(keys)
  }),
)

const previewVisible = ref(false)
const previewUrl = ref('')
const previewName = ref('')
const previewType = ref('')
const previewId = ref('')
const previewDownloadUrl = ref('')
let previewOpener: HTMLElement | null = null

function rememberPreviewOpener(source: Event | EventTarget | null | undefined) {
  const eventLike = source && typeof source === 'object'
    && ('currentTarget' in source || 'target' in source)
  const candidate = eventLike
    ? ((source as Event).currentTarget || (source as Event).target)
    : source
  const element = candidate instanceof Element
    ? ((candidate.closest('button') as HTMLElement | null) || (candidate instanceof HTMLElement ? candidate : null))
    : null
  previewOpener = element
}

function restorePreviewFocus() {
  const opener = previewOpener
  previewOpener = null
  if (!opener?.isConnected) return
  void nextTick(() => {
    if (opener.isConnected) opener.focus()
  })
}

watch(previewVisible, (open) => {
  if (!open) restorePreviewFocus()
})

const ASSOC_LABEL = EVIDENCE_TYPE_LABEL

/** 上传时的证据类型：缺省预选第一类尚未满足的声明类型；用户改过就不再自动改。空 = 交给后端按底稿缺省。 */
const uploadType = ref('')
const uploadTypeTouched = ref(false)
/** 「上传此类证据」点击时指定的类型（只用于这一次选择文件） */
const pendingUploadType = ref<string | null>(null)
const KNOWN_TYPES = new Set<string>(EVIDENCE_TYPE_OPTIONS.map((opt) => opt.value))

/** 缺证据的补救提示：律师函（A12-1）没有替代程序页，回函在本底稿的函证中心卡片上传 */
function breakdownHint(b: ConfirmationBreakdown): string {
  const items = b.missing_items ?? []
  return items.length && items.every((i) => i.confirm_type === 'legal')
    ? '请在本底稿「函证中心」卡片上传律师回函'
    : '请在函证中心上传回函，或在替代程序页对应行上传单据'
}

/** 逐笔判定的声明不能靠整稿上传补齐（缺口在具体哪几笔函证上），不给「上传此类证据」、也不作缺省上传类型；已放行的算已处理 */
function canQuickUpload(req: EvidenceRequirement): boolean {
  return !req.satisfied && !req.waiver && KNOWN_TYPES.has(req.type) && !req.breakdown
}

function syncDefaultUploadType() {
  if (uploadTypeTouched.value) return
  const pending = evidenceRequirements.value.filter(canQuickUpload)
  uploadType.value = (pending.find(isBlockingRequirement) ?? pending[0])?.type ?? ''
}

function onUploadTypeChange(value: string) {
  uploadType.value = value || ''
  uploadTypeTouched.value = true
}

/** 行级证据位置（统一视图 evidence_positions），最多列 3 处。 */
function positionsText(row: any): string {
  const list: EvidencePosition[] = Array.isArray(row?.evidence_positions) ? row.evidence_positions : []
  if (!list.length) return ''
  const shown = list.slice(0, 3).map((pos) => evidencePositionLabel(pos)).join('、')
  return list.length > 3 ? `${shown} 等 ${list.length} 处` : shown
}

async function load() {
  const mine = ++loadSeq
  loadAbort?.abort()
  if (!props.wpId) {
    rows.value = []
    evidenceRequirements.value = []
    staleInfo.value = null
    canWaive.value = false
    loadStatus.value = 'empty'
    loadError.value = ''
    loadAbort = null
    return
  }
  const controller = new AbortController()
  loadAbort = controller
  loading.value = true
  loadStatus.value = 'loading'
  loadError.value = ''
  try {
    const data: any = await api.get(P_att.wpView(props.wpId), {
      _silent: true,
      _dedupe: false,
      signal: controller.signal,
    } as any)
    if (mine !== loadSeq) return
    const envelope = Array.isArray(data) ? { items: data } : (data || {})
    if (!Array.isArray(envelope.items)) throw new Error('关联附件响应格式不正确')
    rows.value = envelope.items
    evidenceRequirements.value = Array.isArray(envelope.evidence_requirements)
      ? envelope.evidence_requirements
      : []
    staleInfo.value = envelope.stale_info && typeof envelope.stale_info === 'object'
      ? envelope.stale_info
      : null
    canWaive.value = envelope.can_waive_evidence === true
    loadStatus.value = rows.value.length ? 'ready' : 'empty'
  } catch (error: any) {
    if (mine !== loadSeq || controller.signal.aborted) return
    canWaive.value = false
    const status = Number(error?.response?.status || error?.status || 0)
    loadStatus.value = status === 403 ? 'forbidden' : 'error'
    loadError.value = status === 403 ? '你没有查看本底稿附件的权限' : '请检查网络或稍后重试'
  } finally {
    if (mine === loadSeq) {
      loading.value = false
      if (loadAbort === controller) loadAbort = null
      syncDefaultUploadType()
    }
  }
}

function cancelLoad() {
  loadSeq += 1
  loadAbort?.abort()
  loadAbort = null
}

watch(
  [() => props.modelValue, () => props.wpId, () => props.projectId],
  ([open]) => {
    if (open) void load()
    else cancelLoad()
  },
  { immediate: true },
)

onUnmounted(() => {
  cancelLoad()
  previewOpener = null
})

function preview(row: any, opener?: Event | EventTarget | null) {
  rememberPreviewOpener(opener)
  previewUrl.value = P_att.preview(row.id)
  previewName.value = row.file_name
  previewType.value = row.file_type || ''
  previewId.value = row.id
  previewDownloadUrl.value = P_att.download(row.id)
  previewVisible.value = true
}

async function download(row: any) {
  try { await downloadFile(P_att.download(row.id)) }
  catch (e: any) { handleApiError(e, '下载') }
}

/** 跳到附件管理页并高亮定位该附件（消费 AttachmentManagement 的 ?id=） */
function viewInHub(row: any) {
  emit('update:modelValue', false)
  router.push({ path: `/projects/${props.projectId}/attachments`, query: { id: row.id } })
}

function goHub() {
  emit('update:modelValue', false)
  router.push({ path: `/projects/${props.projectId}/attachments` })
}

function goGovernance() {
  const pid = staleInfo.value?.project_id || props.projectId
  if (!pid) return
  emit('update:modelValue', false)
  router.push({ name: 'EvidenceGovernanceCenter', params: { projectId: pid } })
}

function showUnlink(row: any): boolean {
  return !!props.canEdit && canUnlinkSources(resolveSourceKeys(row))
}

async function unlink(row: any) {
  if (!props.canEdit || !props.wpId || !row?.id) return
  try {
    await ElMessageBox.confirm(
      `确定解除「${row.file_name || '该附件'}」与本底稿的关联？整稿关联与本底稿各行上的证据链接一并解除，不会删除附件文件本身。`,
      '解除关联',
      { type: 'warning', confirmButtonText: '解除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  unlinkingId.value = row.id
  try {
    await api.delete(`/api/working-papers/${props.wpId}/attachments/${row.id}/link`)
    ElMessage.success('已解除关联')
    await load()
  } catch (e: any) {
    handleApiError(e, '解除关联')
  } finally {
    unlinkingId.value = null
  }
}

/** 未满足、未放行、且不是函证逐笔判定的行，合伙人可以标线下留存 / 不适用 */
function showWaive(req: EvidenceRequirement): boolean {
  return canWaive.value && req.waivable === true && !req.satisfied && !req.waiver
}

function openWaiver(req: EvidenceRequirement) {
  waiverTarget.value = req
  waiverVisible.value = true
}

async function revokeWaiver(req: EvidenceRequirement) {
  if (!canWaive.value || !req.waiver || revokingType.value) return
  revokingType.value = req.type
  try {
    if (await revokeEvidenceWaiver(props.projectId, props.wpId, req)) await load()
  } finally {
    revokingType.value = null
  }
}

function pickUploadFile(evidenceType: string | null = null) {
  if (uploading.value || loading.value) return
  pendingUploadType.value = evidenceType
  fileInputRef.value?.click()
}

async function onUploadSelected(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  const evidenceType = pendingUploadType.value ?? uploadType.value
  pendingUploadType.value = null
  if (!file || !props.canEdit || !props.wpId || !props.projectId || uploading.value) return
  uploading.value = true
  try {
    await uploadWorkpaperEvidence({
      projectId: props.projectId,
      wpId: props.wpId,
      file,
      evidenceType: evidenceType || null,
    })
    ElMessage.success('已上传并关联到本底稿')
    await load()
  } catch (e: any) {
    handleApiError(e, '上传并关联')
  } finally {
    uploading.value = false
  }
}

function fileEmoji(type: string): string {
  const t = (type || '').toLowerCase()
  if (t.includes('pdf')) return '📕'
  if (t.includes('doc') || t.includes('word')) return '📘'
  if (t.includes('xls') || t.includes('excel')) return '📗'
  if (t.includes('ppt')) return '📙'
  if (/png|jpg|jpeg|gif|bmp|webp|tif|heic|image/.test(t)) return '🖼️'
  if (/zip|rar|7z|archive/.test(t)) return '📦'
  if (/eml|msg|email/.test(t)) return '✉️'
  if (/ofd|dwg/.test(t)) return '📐'
  return '📄'
}
function formatSize(bytes: number): string {
  if (!bytes) return '-'
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / 1024 / 1024).toFixed(1) + ' MB'
}
function formatDate(d: string): string {
  if (!d) return '-'
  const date = new Date(d)
  return `${date.getMonth() + 1}月${date.getDate()}日`
}
</script>

<template>
  <el-drawer
    :model-value="modelValue"
    :title="`本底稿关联附件${wpCode ? '（' + wpCode + '）' : ''}`"
    size="480px"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="wp-att-drawer" :aria-busy="loading ? 'true' : 'false'">
      <div v-if="loading" class="wp-att-load-state" role="status" aria-live="polite">正在加载本底稿附件…</div>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        class="wp-att-tip"
        :title="canEdit
          ? '可查看本底稿关联证据（含各行上传的行级证据）。行级证据请在对应行移除；在此解除会同时移除本底稿的整稿关联与全部行级链接（不删文件）。'
          : '此处展示已关联到本底稿的证据附件（含各行上传的行级证据）。'"
      />
      <div v-if="canEdit" class="wp-att-actions-bar">
        <el-select
          :model-value="uploadType"
          size="small"
          clearable
          placeholder="证据类型（缺省按底稿）"
          class="wp-att-type-select"
          data-testid="evidence-type-select"
          aria-label="上传证据类型"
          @update:model-value="onUploadTypeChange"
        >
          <el-option
            v-for="opt in EVIDENCE_TYPE_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
        <el-button
          type="primary"
          size="small"
          :loading="uploading"
          :disabled="uploading || loading"
          data-testid="wp-att-upload"
          @click="pickUploadFile()"
        >
          上传并关联到本底稿
        </el-button>
        <el-button size="small" @click="goHub">打开附件管理</el-button>
        <input
          ref="fileInputRef"
          type="file"
          class="wp-att-file-input"
          @change="onUploadSelected"
        >
      </div>

      <el-alert
        v-if="hasConfirmationOnly"
        type="warning"
        :closable="false"
        show-icon
        class="wp-att-tip"
        data-testid="confirmation-unlink-tip"
        title="纯函证来源的附件请在函证模块调整关联；本面板不提供解除（不改函证编制链路）。"
      />

      <el-alert
        v-if="showStaleTip"
        :type="staleInfo?.level === 'definite' ? 'error' : 'warning'"
        :closable="false"
        show-icon
        class="wp-att-stale"
        data-testid="stale-info"
      >
        <template #title>
          <span v-if="staleInfo?.level === 'definite'">
            存在明确失效或已有新版本的关联证据（{{ staleInfo?.items?.length || 0 }} 条）
          </span>
          <span v-else>关联证据/依赖可能已过期（保守提示）</span>
        </template>
        <div class="wp-att-stale__body">
          <p v-if="staleInfo?.level === 'definite' && staleInfo?.items?.length">
            {{ staleInfo.items[0].label || '证据引用已失效' }}
            <span v-if="(staleInfo.items?.length || 0) > 1">
              等 {{ staleInfo.items.length }} 项
            </span>
          </p>
          <p v-else>底稿预填或上游依赖已标脏，请在治理中心核对后再采信关联证据。</p>
          <el-button type="primary" link size="small" @click="goGovernance">
            前往证据链治理中心查看详情
          </el-button>
        </div>
      </el-alert>

      <div
        v-if="evidenceRequirements.length"
        class="wp-att-evidence-req"
        data-testid="evidence-requirements"
      >
        <div class="wp-att-evidence-req__title">应收集证据</div>
        <ul class="wp-att-evidence-req__list">
          <li
            v-for="req in evidenceRequirements"
            :key="req.type"
            class="wp-att-evidence-req__item"
            :class="{ 'is-blocking': isBlockingRequirement(req) }"
            :data-type="req.type"
            :data-satisfied="req.satisfied ? '1' : '0'"
          >
            <el-tag size="small" effect="plain" :type="isRequiredLevel(req) ? 'danger' : 'info'" class="wp-att-evidence-req__level">{{ isRequiredLevel(req) ? '必传' : '建议' }}</el-tag>
            <span v-if="req.satisfied" class="wp-att-evidence-req__ok">✓ {{ req.label }}</span>
            <span v-else-if="req.waiver" class="wp-att-evidence-req__ok">{{ req.label }}（已放行）</span>
            <span v-else-if="isBlockingRequirement(req)" class="wp-att-evidence-req__miss">⚠ 缺「{{ req.label }}」证据</span>
            <span v-else class="wp-att-evidence-req__weak">建议补充「{{ req.label }}」</span>
            <span v-if="providedElsewhereText(req, wpCode)" class="wp-att-evidence-req__from" data-testid="evidence-provided-by">{{ providedElsewhereText(req, wpCode) }}</span>
            <div v-if="req.waiver" class="wp-att-evidence-req__waiver" data-testid="evidence-waiver">{{ waiverText(req.waiver) }}</div>
            <div v-if="req.breakdown" class="wp-att-breakdown" data-testid="confirmation-breakdown">
              <div class="wp-att-breakdown__summary">
                共 {{ req.breakdown.total }} 笔：已回函 {{ req.breakdown.replied }}、替代程序 {{ req.breakdown.alternative }}、缺证据 {{ req.breakdown.missing }}
              </div>
              <ul v-if="req.breakdown.missing_items?.length" class="wp-att-breakdown__missing">
                <li v-for="item in req.breakdown.missing_items" :key="item.confirmation_id">
                  {{ item.counterparty || '（未填函证对象）' }}：{{ item.reason }}
                </li>
              </ul>
              <div v-if="req.breakdown.missing" class="wp-att-breakdown__hint">{{ breakdownHint(req.breakdown) }}</div>
            </div>
            <div v-if="req.samples" class="wp-att-breakdown" data-testid="voucher-samples">
              <div class="wp-att-breakdown__summary">
                登记抽凭样本 {{ req.samples.total }} 笔：已取得凭证证据 {{ req.samples.with_evidence }}、缺 {{ req.samples.missing }}
              </div>
              <ul v-if="req.samples.missing_items?.length" class="wp-att-breakdown__missing">
                <li v-for="item in req.samples.missing_items" :key="item.voucher_key">
                  {{ item.label }}{{ item.reason ? `（${item.reason}）` : '' }}
                </li>
                <li v-if="req.samples.truncated">……共 {{ req.samples.missing }} 笔</li>
              </ul>
              <div v-if="req.samples.missing" class="wp-att-breakdown__hint">在凭证检查表该行「来源」列的 📎 上传或引用其他底稿已有的原件</div>
            </div>
            <el-button
              v-if="canEdit && canQuickUpload(req)"
              type="primary"
              link
              size="small"
              class="wp-att-evidence-req__upload"
              :data-type="req.type"
              :disabled="uploading"
              @click="pickUploadFile(req.type)"
            >上传此类证据</el-button>
            <el-button
              v-if="showWaive(req)" type="primary" link size="small" class="wp-att-evidence-req__waive"
              :data-type="req.type" @click="openWaiver(req)"
            >标记线下留存或不适用</el-button>
            <el-button
              v-else-if="canWaive && req.waiver" type="danger" link size="small" class="wp-att-evidence-req__revoke"
              :data-type="req.type" :loading="revokingType === req.type" :disabled="!!revokingType" @click="revokeWaiver(req)"
            >撤销放行</el-button>
          </li>
        </ul>
        <el-alert
          v-if="evidenceSummary.text"
          :type="evidenceSummary.blocking ? 'warning' : 'info'"
          :closable="false"
          show-icon
          class="wp-att-evidence-req__alert"
          data-testid="evidence-summary"
          :title="evidenceSummary.text"
        />
      </div>

      <div v-if="loadStatus === 'error' || loadStatus === 'forbidden'" class="wp-att-load-error" role="alert" data-testid="wp-att-load-error">
        <div>{{ loadStatus === 'forbidden' ? '无权查看本底稿附件' : '本底稿附件加载失败' }}</div>
        <div class="wp-att-load-error__detail">{{ loadError || '请检查网络后重试' }}</div>
        <button type="button" class="wp-att-retry" data-testid="wp-att-retry" aria-label="重试本底稿附件加载" title="重试本底稿附件加载" @click="load">重试</button>
      </div>

      <el-empty
        v-else-if="loadStatus === 'empty'"
        :description="canEdit ? '本底稿暂无关联附件，可在上方选择证据类型后上传' : '本底稿暂无关联附件'"
      >
        <!-- 抽屉内已能直接上传；这里只引导去关联项目里已有的附件 -->
        <el-button @click="goHub">前往附件管理关联已有附件</el-button>
      </el-empty>

      <div v-else-if="loadStatus === 'ready'" class="wp-att-list">
        <div v-for="row in rows" :key="row.id" class="wp-att-item">
          <div class="wp-att-item__icon">{{ fileEmoji(row.file_type) }}</div>
          <div class="wp-att-item__info">
            <button type="button" class="wp-att-item__name" :title="`预览 ${row.file_name || ''}`" @click="preview(row, $event)">{{ row.file_name }}</button>
            <div class="wp-att-item__meta">
              <el-tag
                v-for="src in resolveSourceKeys(row)"
                :key="src"
                size="small"
                effect="plain"
                round
                class="wp-att-source-tag"
                :type="SOURCE_LABEL[src]?.type || 'info'"
                :data-source="src"
              >{{ SOURCE_LABEL[src]?.label || src }}</el-tag>
              <el-tag v-if="row.association_type" size="small" effect="plain" round>
                {{ ASSOC_LABEL[row.association_type] || row.association_type }}
              </el-tag>
              <span>{{ row.file_type || '-' }}</span>
              <span>{{ formatSize(row.file_size) }}</span>
              <span>{{ formatDate(row.created_at) }}</span>
            </div>
            <div
              v-if="positionsText(row)"
              class="wp-att-item__positions"
              data-testid="evidence-positions"
            >行级位置：{{ positionsText(row) }}</div>
          </div>
          <div class="wp-att-item__actions">
            <!-- 图标按钮只有悬浮提示，读屏读不到 ⇒ 补 aria-label（带文件名，区分多行） -->
            <el-tooltip content="预览" placement="top">
              <el-button circle size="small" :aria-label="`预览 ${row.file_name || ''}`" @click="preview(row, $event)">
                <el-icon><View /></el-icon>
              </el-button>
            </el-tooltip>
            <el-tooltip content="下载" placement="top">
              <el-button circle size="small" :aria-label="`下载 ${row.file_name || ''}`" @click="download(row)">
                <el-icon><Download /></el-icon>
              </el-button>
            </el-tooltip>
            <el-tooltip v-if="showUnlink(row)" content="解除关联" placement="top">
              <el-button
                circle
                size="small"
                type="danger"
                class="wp-att-unlink-btn"
                :aria-label="`解除关联 ${row.file_name || ''}`"
                :loading="unlinkingId === row.id"
                @click="unlink(row)"
              >
                <el-icon><Link /></el-icon>
              </el-button>
            </el-tooltip>
            <el-tooltip content="在附件管理中查看" placement="top">
              <el-button
                circle
                size="small"
                :aria-label="`在附件管理中查看 ${row.file_name || ''}`"
                @click="viewInHub(row)"
              >
                <el-icon><TopRight /></el-icon>
              </el-button>
            </el-tooltip>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <el-button @click="goHub">前往附件管理</el-button>
      <el-button type="primary" @click="emit('update:modelValue', false)">关闭</el-button>
    </template>

    <AttachmentPreview
      v-model="previewVisible"
      :file-url="previewUrl"
      :file-name="previewName"
      :file-type="previewType"
      :attachment-id="previewId"
      :download-url="previewDownloadUrl"
      :type-hint="previewType"
      @close="previewVisible = false"
    />
    <EvidenceWaiverDialog
      v-model="waiverVisible" :project-id="projectId" :wp-id="wpId" :evidence-type="waiverTarget?.type || ''"
      :label="waiverTarget?.label || ''" :requirement-key="waiverTarget?.requirement_key" :level="waiverTarget?.level"
      @waived="load"
    />
  </el-drawer>
</template>

<style scoped>
.wp-att-tip { margin-bottom: 12px; }
.wp-att-actions-bar { margin-bottom: 12px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.wp-att-type-select { width: 170px; }
.wp-att-evidence-req__upload, .wp-att-evidence-req__waive, .wp-att-evidence-req__revoke { margin-left: 6px; }
.wp-att-item__positions { margin-top: 2px; font-size: 12px; color: var(--gt-color-text-secondary, #606266); }
.wp-att-file-input { display: none; }
.wp-att-stale { margin-bottom: 12px; }
.wp-att-stale__body { font-size: 12px; line-height: 1.6; }
.wp-att-stale__body p { margin: 0 0 4px; }
.wp-att-evidence-req {
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid var(--gt-color-border-light, #ebeef5);
  border-radius: 8px;
  background: var(--gt-color-fill-blank, #fafafa);
}
.wp-att-evidence-req__title {
  font-size: 13px;
  font-weight: 600;
  color: var(--gt-color-text-primary, #303133);
  margin-bottom: 6px;
}
.wp-att-evidence-req__list {
  margin: 0;
  padding-left: 1.1em;
  font-size: 12px;
  line-height: 1.7;
  color: var(--gt-color-text-regular, #606266);
}
.wp-att-evidence-req__ok { color: var(--el-color-success, #67c23a); }
.wp-att-evidence-req__miss { color: var(--el-color-danger, #f56c6c); font-weight: 600; }
.wp-att-evidence-req__weak, .wp-att-evidence-req__from, .wp-att-evidence-req__waiver { color: var(--gt-color-text-tertiary, #909399); }
.wp-att-evidence-req__level { margin-right: 4px; }
.wp-att-evidence-req__from { margin-left: 4px; }
.wp-att-evidence-req__alert { margin-top: 8px; }
.wp-att-breakdown { margin: 2px 0 4px; color: var(--gt-color-text-regular, #606266); }
.wp-att-breakdown__missing {
  margin: 2px 0;
  padding-left: 1.1em;
  max-height: 160px;
  overflow-y: auto;
  color: var(--el-color-warning, #e6a23c);
}
.wp-att-breakdown__hint { color: var(--gt-color-text-tertiary, #909399); }
.wp-att-list { display: flex; flex-direction: column; gap: 8px; }
.wp-att-item {
  display: flex; align-items: center; gap: 12px;
  padding: 10px 12px; border: 1px solid var(--gt-color-border-light, #eee); border-radius: 8px;
  transition: all 0.2s;
}
.wp-att-item:hover { border-color: var(--gt-purple-light, #d8b8ee); box-shadow: 0 2px 10px rgba(75,45,119,0.08); }
.wp-att-item__icon { font-size: 24px; flex-shrink: 0; }
.wp-att-item__info { flex: 1; min-width: 0; }
.wp-att-item__name {
  display: block;
  width: 100%;
  margin: 0;
  border: 0;
  padding: 0;
  background: transparent;
  text-align: left;
  font-size: var(--gt-font-size-sm);
  font-weight: 600;
  color: var(--gt-color-primary, #4b2d77);
  cursor: pointer;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.wp-att-item__name:hover { text-decoration: underline; }
.wp-att-item__meta { display: flex; align-items: center; gap: 8px; margin-top: 4px; font-size: 12px; color: var(--gt-color-text-tertiary, #909399); flex-wrap: wrap; }
.wp-att-load-state {
  min-height: 64px;
  padding: 24px 12px;
  text-align: center;
  color: var(--gt-color-text-secondary, #606266);
  font-size: 12px;
}
.wp-att-load-error {
  padding: 24px 12px;
  text-align: center;
  color: var(--gt-color-text-secondary, #606266);
}
.wp-att-load-error__detail { margin-top: 4px; font-size: 12px; }
.wp-att-retry {
  margin-top: 10px;
  padding: 4px 10px;
  border: 0;
  background: transparent;
  color: var(--el-color-primary, #409eff);
  cursor: pointer;
  text-decoration: underline;
}
.wp-att-item__name:focus-visible,
.wp-att-retry:focus-visible,
.wp-att-item__actions :deep(.el-button):focus-visible {
  outline: 2px solid var(--el-color-primary, #409eff);
  outline-offset: 2px;
}

@media (max-width: 768px) {
  .wp-att-item { align-items: flex-start; flex-wrap: wrap; }
  .wp-att-item__info { min-width: calc(100% - 42px); }
  .wp-att-item__actions { width: 100%; justify-content: flex-end; }
  .wp-att-actions-bar { align-items: stretch; }
  .wp-att-type-select { width: 100%; }
}

@media (max-width: 390px) {
  .wp-att-item { padding: 8px; gap: 8px; }
  .wp-att-item__meta { gap: 5px; }
  .wp-att-item__actions { flex-wrap: wrap; }
  .wp-att-actions-bar :deep(.el-button) { width: 100%; margin-left: 0; }
}
</style>
