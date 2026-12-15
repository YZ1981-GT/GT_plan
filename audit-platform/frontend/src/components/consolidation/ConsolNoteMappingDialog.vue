<template>
  <el-dialog :model-value="visible" @update:model-value="$emit('update:visible', $event)"
    title="合并附注明细映射" width="92%" top="3vh" append-to-body destroy-on-close>

    <!-- 顶部信息 -->
    <div style="display:flex;gap:16px;align-items:center;margin-bottom:12px">
      <span style="font-size:14px;font-weight:600">{{ sectionTitle }}</span>
      <el-tag v-if="preview" size="small" type="info">{{ preview.entity_count }} 家企业 · {{ preview.group_count }} 组结构</el-tag>
      <!-- R11：进来先看到「这一章能自动搞定多少」，决定是否值得现在逐行看 -->
      <el-tooltip v-if="autoConfirmStat.total" placement="bottom"
        :content="`可自动确认 ${autoConfirmStat.auto} 行（下推行 / 精确 / 别名 / 账龄区间 / 合计行 / 历史），`
          + `需人工确认 ${autoConfirmStat.review} 行（模糊 / 上年 / 按位置 / 无建议目标）`">
        <el-tag size="small" :type="autoConfirmStat.review === 0 ? 'success' : 'warning'"
          data-testid="mapping-auto-ratio">
          可自动确认 {{ autoConfirmStat.auto }}/{{ autoConfirmStat.total }}（{{ autoConfirmStat.percent }}%）
        </el-tag>
      </el-tooltip>
      <el-tag v-if="preview?.stale_count" size="small" type="warning">{{ preview.stale_count }} 家来源已变化</el-tag>
      <span style="flex:1" />
      <el-button size="small" @click="handleEditTemplate">📝 编辑模板</el-button>
      <el-button size="small" @click="loadPreview" :loading="loading">🔄 刷新预览</el-button>
    </div>

    <el-alert v-if="errorMsg" type="error" :title="errorMsg" :closable="false" show-icon style="margin-bottom:10px" />

    <!-- 口径漂移：前后端对同一批建议算出的「可自动确认」行数不等（正常不出现） -->
    <el-alert v-if="backendMismatch" type="warning" :title="backendMismatch" :closable="false" show-icon
      data-testid="mapping-ratio-mismatch" style="margin-bottom:10px">
      表格状态以本页统计为准；请把该提示反馈给开发（前后端自动确认判定已不一致）。
    </el-alert>

    <!-- 子企业单体附注读取情况：没读到的企业不参与映射，部分列没对上的企业该列为空 -->
    <el-alert v-if="sourceIssues.length" type="warning" :closable="false" show-icon style="margin-bottom:10px"
      :title="`${sourceIssues.length} 家企业的单体附注未完整读取`">
      <div v-for="s in sourceIssues.slice(0, 6)" :key="s.node_key" style="font-size:12px;line-height:1.7">
        {{ s.company_name || s.node_key }}：{{ s.status === 'found'
          ? (s.reason || `未对上的列 ${(s.unmatched_columns || []).join('、')}`)
          : (s.reason || '未读到来源') }}
      </div>
      <div v-if="sourceIssues.length > 6" style="font-size:12px">……共 {{ sourceIssues.length }} 家</div>
    </el-alert>

    <!-- 来源分组映射表 -->
    <el-table v-loading="loading" :data="mappingRows" border size="small" max-height="50vh"
      :row-class-name="rowClassName" empty-text="请先点击「刷新预览」扫描来源数据">
      <el-table-column type="expand" width="44">
        <template #default="{ row }">
          <div style="padding:8px 16px">
            <p style="font-size:12px;color:var(--gt-color-text-secondary);margin:0 0 6px">涉及企业：</p>
            <el-tag v-for="e in row._entities" :key="e.node_key" size="small" style="margin:0 4px 4px 0">
              {{ e.company_name || e.node_key }}
            </el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="来源名称" min-width="180" show-overflow-tooltip>
        <template #default="{ row }">
          {{ row.source_label }}<span v-if="sourceRowPlace(row)" class="gt-mapping-occurrence">（{{ sourceRowPlace(row) }}）</span>
        </template>
      </el-table-column>
      <el-table-column label="涉及企业" width="90" align="center">
        <template #default="{ row }">{{ row._entity_count }}</template>
      </el-table-column>
      <el-table-column label="建议目标" min-width="200">
        <template #default="{ row }">
          <div style="display:flex;align-items:center;gap:4px">
            <el-select v-model="row.target_row_id" size="small" style="flex:1" filterable clearable placeholder="请选择目标行"
              @change="onTargetChange(row)">
              <el-option v-for="tr in templateRows" :key="tr.target_row_id" :label="tr.canonical_name" :value="tr.target_row_id" />
            </el-select>
            <el-tooltip v-if="targetMergeCount(row) > 1"
              :content="`${targetMergeCount(row)} 条来源行合并到此目标`" placement="top">
              <el-badge :value="targetMergeCount(row)" type="warning" style="margin-left:2px" />
            </el-tooltip>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="130">
        <template #default="{ row }">
          <el-select v-model="row.mapping_action" size="small" style="width:110px">
            <el-option label="映射" value="map" />
            <el-option label="合并映射" value="map_merge" />
            <el-option label="浮动保留" value="float" :disabled="row.mapping_action !== 'float'" />
            <el-option label="忽略" value="ignore" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90" align="center">
        <template #default="{ row }">
          <el-tag :type="row._status === 'ready' ? 'success' : row._status === 'stale' ? 'warning' : 'info'" size="small">
            {{ row._status === 'ready' ? '就绪' : row._status === 'stale' ? '已变化' : '待确认' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="置信度" width="100" align="center">
        <template #default="{ row }">
          <el-progress
            :percentage="Math.round(row._confidence * 100)"
            :stroke-width="14"
            :text-inside="true"
            :color="row._confidence >= 0.9 ? '#67c23a' : row._confidence >= 0.75 ? '#e6a23c' : '#f56c6c'"
            style="width:80px;display:inline-block"
          />
        </template>
      </el-table-column>
      <el-table-column label="匹配方式" width="100" align="center">
        <template #default="{ row }">
          <el-tag size="small" :type="matchTypeTagType(row._match_type)">{{ matchTypeLabel(row._match_type) }}</el-tag>
        </template>
      </el-table-column>
    </el-table>

    <!-- 忽略原因（当有 ignore 行时显示） -->
    <div v-if="hasIgnoredRows" style="margin-top:10px">
      <el-input v-model="ignoreReason" size="small" placeholder="忽略原因（所有忽略行共用）" style="width:360px" />
    </div>

    <template #footer>
      <div style="display:flex;justify-content:space-between;width:100%">
        <span style="font-size:12px;color:var(--gt-color-text-tertiary);line-height:32px">
          就绪 {{ readyCount }} / 待确认 {{ pendingCount }} / 忽略 {{ ignoredCount }}
        </span>
        <div>
          <el-button @click="$emit('update:visible', false)">取消</el-button>
          <el-button type="warning" @click="handleConfirmOnly" :loading="confirming"
            :disabled="pendingCount > 0 && !allMapped">确认映射</el-button>
          <el-button type="primary" @click="handleConfirmAndApply" :loading="applying"
            :disabled="pendingCount > 0 && !allMapped">确认并写入</el-button>
        </div>
      </div>
    </template>
  </el-dialog>

  <!-- 模板编辑器 -->
  <ConsolNoteDetailTemplateEditor
    v-model:visible="showTemplateEditor"
    :project-id="projectId" :section-id="sectionId" :year="year"
    :template-type="templateType" :template="currentTemplate"
    @saved="onTemplateSaved"
  />
</template>

<script setup lang="ts">
import { ref, computed, watch, h } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ConsolNoteDetailTemplateEditor from './ConsolNoteDetailTemplateEditor.vue'
import { matchTypeLabel, matchTypeTagType, sourceRowPlace, suggestionStatus } from './composables/consolNoteMappingLabels'
import type {
  DetailTemplate, DetailTemplateRow, DetailRefreshPreview,
  MappingRuleItem, MappingSuggestion,
} from '@/services/consolidationApi'
import {
  previewDetailRefresh,
  confirmDetailMappings,
  applyDetailRefresh,
  getDetailTemplate,
  getDetailTemplateBinding,
  bindDetailTemplate,
  listDetailTemplates,
} from '@/services/consolidationApi'

interface MappingRow {
  source_structure_hash?: string
  source_label: string
  /** 同名行的第几次出现（R11：同一来源表里行名重复时逐行映射；只出现一次的行名没有） */
  source_occurrence?: number
  /** 同名行所在分组与组内第几行（R3：按分组取行，组序不同的企业也取对；顶层分组为空串） */
  source_group?: string
  source_group_label?: string
  source_group_occurrence?: number
  target_row_id: string
  mapping_action: 'map' | 'map_merge' | 'ignore' | 'float'
  /** 后端建议忽略时带的原因（模板没有的合计 / 小计行）；用户手动改成忽略的用下方共用原因 */
  _ignore_reason?: string
  _entities: Array<{ node_key: string; company_name: string }>
  _entity_count: number
  _status: 'ready' | 'pending' | 'stale'
  _confidence: number
  _match_type: string
}

const props = defineProps<{
  visible: boolean
  projectId: string
  sectionId: string
  sectionTitle: string
  year: number
  templateType: 'soe' | 'listed'
  nodeKey?: string
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'applied'): void
}>()

const loading = ref(false)
const confirming = ref(false)
const applying = ref(false)
const errorMsg = ref('')
const preview = ref<DetailRefreshPreview | null>(null)
const mappingRows = ref<MappingRow[]>([])
const templateRows = ref<DetailTemplateRow[]>([])
const ignoreReason = ref('不适用')
const showTemplateEditor = ref(false)
const currentTemplate = ref<DetailTemplate | null>(null)

const sourceIssues = computed(() => (preview.value?.entity_sources || []).filter(
  s => s.status !== 'found' || !!s.reason || (s.unmatched_columns || []).length > 0,
))
const hasIgnoredRows = computed(() => mappingRows.value.some(r => r.mapping_action === 'ignore'))

/**
 * 可自动确认比例（R11）。
 *
 * 🔴 分子用**前端 `mappingRows` 自己的 `_status`** 而不是直接显示后端 `auto_confirmable_count`：
 * 两者本应恒等（`suggestionStatus` 就是读后端的 `auto_confirmable`），但一旦口径漂移，直接显示
 * 后端数字会和表格里的「就绪 / 待确认」以及底部统计互相矛盾——用户看到两个打架的数字比看不到更糟。
 * 漂移由 `backendMismatch` 暴露（守卫断言它恒为 null）。
 */
const autoConfirmStat = computed(() => {
  const total = mappingRows.value.length
  const auto = mappingRows.value.filter(r => r._status === 'ready').length
  return {
    total,
    auto,
    review: total - auto,
    percent: total > 0 ? Math.round((auto / total) * 100) : 0,
  }
})

/** 前端统计与后端 `auto_confirmable_count` 不一致 ⇒ 口径漂移（正常恒为 null）。 */
const backendMismatch = computed<string | null>(() => {
  const backend = preview.value?.auto_confirmable_count
  if (backend == null || !mappingRows.value.length) return null
  return backend === autoConfirmStat.value.auto
    ? null
    : `可自动确认行数口径不一致：前端 ${autoConfirmStat.value.auto} / 后端 ${backend}`
})

const readyCount = computed(() => mappingRows.value.filter(r => r._status === 'ready' && r.mapping_action !== 'ignore').length)
const pendingCount = computed(() => mappingRows.value.filter(r => r._status === 'pending').length)
const ignoredCount = computed(() => mappingRows.value.filter(r => r.mapping_action === 'ignore').length)
const allMapped = computed(() => mappingRows.value.every(r =>
  r.mapping_action === 'ignore' || r.mapping_action === 'float' || (r.target_row_id && r.mapping_action),
))

/** 统计某个目标行被多少条非忽略的来源行映射（>1 表示多条来源合并到同一目标） */
function targetMergeCount(row: MappingRow): number {
  if (!row.target_row_id) return 0
  return mappingRows.value.filter(r => r.source_structure_hash === row.source_structure_hash
    && r.target_row_id === row.target_row_id && r.mapping_action !== 'ignore').length
}

watch(() => props.visible, (v) => { if (v) loadPreview() })

async function loadPreview() {
  loading.value = true
  errorMsg.value = ''
  try {
    const result = await previewDetailRefresh(props.projectId, props.sectionId, props.year)
    preview.value = result
    templateRows.value = result.template_rows || []

    // 构建映射行（从建议中构建）
    const staleKeys = new Set((result.stale_entities || []).map(e => e.node_key))
    const groups = result.groups || []

    // 按来源标签（同名行再按分组）→ 所属 group 的企业列表建索引（一个 label 可能出现在多个 group 中）
    const labelToEntities = new Map<string, Array<{ node_key: string; company_name: string }>>()
    const placeKey = (label: string, group?: string | null) => (group == null ? `${label}\u0001` : `${label}\u0000${group}`)
    for (const group of groups) {
      for (const sr of group.source_rows || []) {
        const label = (sr.label || '').trim()
        if (!label) continue
        for (const key of [placeKey(label), placeKey(label, sr.group)]) {
          const existing = labelToEntities.get(key) || []
          for (const ent of group.entities || []) {
            if (!existing.some(e => e.node_key === ent.node_key)) {
              existing.push({ node_key: ent.node_key, company_name: ent.company_name })
            }
          }
          labelToEntities.set(key, existing)
        }
      }
    }

    const allEntities = groups.flatMap(g => g.entities)
    const rows: MappingRow[] = []

    for (const suggestion of result.suggestions || []) {
      // v2 建议按 canonical hash 隔离；旧后端没有 hash 时才按标签索引兼容。
      const structureGroup = suggestion.source_structure_hash
        ? groups.find(group => group.hash === suggestion.source_structure_hash)
        : undefined
      const matched = structureGroup?.entities
        || labelToEntities.get(placeKey(suggestion.source_label, suggestion.source_group))
      const entities = (matched || allEntities).filter(e => !staleKeys.has(e.node_key))
      rows.push({
        source_structure_hash: suggestion.source_structure_hash,
        source_label: suggestion.source_label,
        source_occurrence: suggestion.source_occurrence ?? undefined,
        source_group: suggestion.source_group ?? undefined,
        source_group_label: suggestion.source_group_label ?? undefined,
        source_group_occurrence: suggestion.source_group_occurrence ?? undefined,
        target_row_id: suggestion.suggested_target?.target_row_id || '',
        mapping_action: suggestion.mapping_action === 'ignore' || suggestion.mapping_action === 'float' ? suggestion.mapping_action : 'map',
        _ignore_reason: suggestion.mapping_action === 'ignore' ? suggestion.ignore_reason : undefined,
        _entities: entities,
        _entity_count: entities.length,
        _status: suggestionStatus(suggestion),
        _confidence: suggestion.confidence,
        _match_type: suggestion.match_type,
      })
    }
    mappingRows.value = rows
    normalizeMergeActions()
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.detail?.message || err?.message || '预览失败'
  } finally {
    loading.value = false
  }
}

function rowClassName({ row }: { row: MappingRow }) {
  if (row._status === 'stale') return 'gt-mapping-row-stale'
  if (row._status === 'pending' && !row.target_row_id) return 'gt-mapping-row-pending'
  if (row._confidence > 0 && row._confidence < 0.75) return 'gt-mapping-row-low-confidence'
  return ''
}

/** 用户改选目标行 = 已人工确认这一行（清空则回到待确认） */
function onTargetChange(row: MappingRow) {
  if (row.mapping_action === 'float' && row.target_row_id) row.mapping_action = 'map'
  row._status = row.target_row_id ? 'ready' : 'pending'
  normalizeMergeActions()
}

/** 多条来源落到同一目标时，规则必须显式声明合并；目标恢复唯一时退回普通映射。 */
function normalizeMergeActions() {
  const counts = new Map<string, number>()
  const keyOf = (row: MappingRow) => `${row.source_structure_hash || ''}\u0000${row.target_row_id}`
  // 仅固定映射依目标行计数。
  for (const row of mappingRows.value) {
    if ((row.mapping_action === 'map' || row.mapping_action === 'map_merge') && row.target_row_id) {
      const key = keyOf(row)
      counts.set(key, (counts.get(key) || 0) + 1)
    }
  }
  for (const row of mappingRows.value) {
    if (row.mapping_action === 'ignore' || row.mapping_action === 'float' || !row.target_row_id) continue
    row.mapping_action = (counts.get(keyOf(row)) || 0) > 1 ? 'map_merge' : 'map'
  }
}

function rowBelongsToGroup(row: MappingRow, group: DetailRefreshPreview['groups'][number]): boolean {
  if (row.source_structure_hash && row.source_structure_hash !== group.hash) return false
  return (group.source_rows || []).some((source) => {
    if (String(source.label || '').trim() !== row.source_label.trim()) return false
    if (row.source_group != null) {
      return String(source.group ?? '') === row.source_group
        && Number(source.group_occurrence ?? 0) === Number(row.source_group_occurrence ?? 0)
    }
    if (row.source_occurrence != null) {
      return Number(source.occurrence ?? 0) === row.source_occurrence
    }
    return true
  })
}

function buildMappings(group: DetailRefreshPreview['groups'][number]): MappingRuleItem[] {
  const rows = mappingRows.value.filter(row => rowBelongsToGroup(row, group))
  const targets = new Map<string, number>()
  for (const row of rows) {
    if (row.mapping_action !== 'ignore' && row.target_row_id) {
      targets.set(row.target_row_id, (targets.get(row.target_row_id) || 0) + 1)
    }
  }
  return rows.map(r => ({
    source_label: r.source_label,
    // 同名行按分组取行（R3）；旧规则按第几次出现
    ...(r.source_group != null
      ? { source_group: r.source_group, source_group_occurrence: r.source_group_occurrence ?? 0 }
      : (r.source_occurrence != null ? { source_occurrence: r.source_occurrence } : {})),
    target_row_id: r.mapping_action === 'float' ? '' : r.target_row_id,
    mapping_action: r.mapping_action === 'ignore' || r.mapping_action === 'float'
      ? r.mapping_action
      : (targets.get(r.target_row_id) || 0) > 1 ? 'map_merge' : 'map',
    ignore_reason: r.mapping_action === 'ignore' ? (r._ignore_reason || ignoreReason.value || '不适用') : undefined,
  }))
}

/**
 * 按模糊 / 上年 / 位置等建议对应、还没人工确认的行：确认前列出来过目（spec note-table-structure-formula-pull-closure R6.7）。
 * 原先这些行只要有建议目标，「确认映射」就直接按建议写进规则，用户不一定看过。返回 false = 用户选择返回检查。
 */
async function confirmUnreviewed(): Promise<boolean> {
  const rows = mappingRows.value.filter(r => r._status === 'pending' && r.mapping_action !== 'ignore' && r.target_row_id)
  if (!rows.length) return true
  const name = (id: string) => templateRows.value.find(t => t.target_row_id === id)?.canonical_name || id
  const text = rows.slice(0, 8).map(r => `「${r.source_label}」→「${name(r.target_row_id)}」（${matchTypeLabel(r._match_type)}）`)
  if (rows.length > 8) text.push(`……共 ${rows.length} 行`)
  try {
    await ElMessageBox.confirm(
      // 弹窗挂在 body 下、不带本组件 scopeId：样式只能内联
      h('div', { style: 'white-space: pre-line; font-size: var(--gt-display-font-size); line-height: 1.7' },
        `${text.join('\n')}\n\n这些行按建议对应，还没有人工确认。按建议映射？`),
      `${rows.length} 行待确认`,
      { confirmButtonText: '按建议映射', cancelButtonText: '返回检查', type: 'warning' },
    )
    return true
  } catch {
    return false
  }
}

async function handleConfirmOnlyInternal() {
  if (!preview.value) throw new Error('no preview')
  const groups = preview.value.groups || []
  await confirmDetailMappings(props.projectId, {
    section_id: props.sectionId,
    year: props.year,
    preview_token: preview.value.preview_token,
    groups: groups.map(group => ({
      template_version_id: preview.value!.template_version_id || '',
      source_structure_hash: group.hash,
      mappings: buildMappings(group),
      entity_node_keys: group.entities.map(e => ({ ...e, hash: group.hash })),
    })),
  })
}

async function handleConfirmOnly() {
  if (!preview.value || !(await confirmUnreviewed())) return
  confirming.value = true
  try {
    await handleConfirmOnlyInternal()
    ElMessage.success('映射规则已确认')
  } catch (err: any) {
    const detail = err?.response?.data?.detail
    if (err?.response?.status === 409) {
      ElMessage.warning(detail?.message || '来源数据已变化，请重新预览')
      await loadPreview()
    } else {
      ElMessage.error(detail?.message || '确认失败')
    }
  } finally {
    confirming.value = false
  }
}

async function handleConfirmAndApply() {
  if (!preview.value || !(await confirmUnreviewed())) return
  let confirmOk = false
  confirming.value = true
  try {
    await handleConfirmOnlyInternal()
    confirmOk = true
  } catch (err: any) {
    // R18：确认失败必须可见——与「确认映射」按钮共用同一错误处理
    const detail = err?.response?.data?.detail
    if (err?.response?.status === 409) {
      ElMessage.warning(detail?.message || '来源数据已变化，请重新预览')
      await loadPreview()
    } else {
      ElMessage.error(detail?.message || '确认映射失败')
    }
  } finally {
    confirming.value = false
  }
  if (!confirmOk) return
  applying.value = true
  try {
    const result = await applyDetailRefresh(props.projectId, {
      section_id: props.sectionId,
      year: props.year,
      node_key: props.nodeKey,
    })
    if (result.status === 'applied') {
      const msg = `已写入：${result.filled_count || 0} 格填入，${result.kept_manual_count || 0} 格保留手工`
      if (result.incomplete_entities?.length) {
        const reasons = result.incomplete_entities.slice(0, 3).map(item => `${item.node_key}：${item.reason}`).join('；')
        ElMessage.warning(`${msg}；${result.incomplete_entities.length} 家企业未计入，结果保持待更新${reasons ? `（${reasons}）` : ''}`)
        emit('applied')
        await loadPreview()
        return
      }
      const notes: string[] = []
      if (result.unbound_entities?.length) notes.push(`${result.unbound_entities.length} 家企业尚未确认映射，未计入`)
      if (result.skipped_entities?.length) notes.push(`${result.skipped_entities.length} 家企业未读到来源，未计入`)
      if (notes.length) ElMessage.warning(`${msg}；${notes.join('；')}`)
      else ElMessage.success(msg)
      emit('applied')
      emit('update:visible', false)
    } else if (result.status === 'skipped_locked') {
      ElMessage.warning(result.reason || '该章节已锁定，未写入')
    }
  } catch (err: any) {
    const detail = err?.response?.data?.detail
    ElMessage.error(detail?.message || '写入失败')
  } finally {
    applying.value = false
  }
}

async function handleEditTemplate() {
  // 加载当前绑定的模板——先查绑定，再从模板列表中匹配
  try {
    const binding = await getDetailTemplateBinding(props.projectId, props.sectionId)
    if (binding?.template_version_id) {
      // 列出该章节的模板，找到包含已绑定版本的那个
      const templates = await listDetailTemplates({
        template_type: props.templateType,
        section_id: props.sectionId,
      })
      const matched = templates.find(t =>
        t.latest_version?.id === binding.template_version_id
        || t.id === (t.latest_version as any)?.template_id,
      )
      currentTemplate.value = matched ?? null
    } else {
      currentTemplate.value = null
    }
  } catch {
    currentTemplate.value = null
  }
  showTemplateEditor.value = true
}

async function onTemplateSaved(tmpl: DetailTemplate) {
  // 自动绑定新版本
  if (tmpl.latest_version) {
    try {
      await bindDetailTemplate(props.projectId, props.sectionId, {
        template_version_id: tmpl.latest_version.id,
        confirm: true,
      })
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      showTemplateEditor.value = true
      ElMessage.error(detail?.message || detail || '模板版本已保存，但绑定失败；请处理后重试')
      return
    }
  }
  // 刷新预览
  await loadPreview()
}
</script>

<style scoped>
:deep(.gt-mapping-row-stale) { background-color: #fef0e0 !important; }
:deep(.gt-mapping-row-pending) { background-color: #fafafa !important; }
:deep(.gt-mapping-row-low-confidence) { background-color: #fef0f0 !important; }
.gt-mapping-occurrence { color: var(--gt-color-text-secondary); font-size: 12px; }
</style>
