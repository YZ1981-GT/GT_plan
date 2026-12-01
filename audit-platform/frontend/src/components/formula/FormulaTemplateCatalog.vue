<!--
  公式模板目录 / 模板市场 — 面向全事务所的模板发现与选用。

  spec: formula-management-enhancements · P0-1
  职责：按域/准则筛选、关键词搜索、热度排序，展示可用模板并支持一键订阅。
-->
<template>
  <el-dialog
    v-model="visible"
    title="📚 公式模板目录"
    width="900px"
    top="4vh"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
  >
    <!-- 顶部筛选栏 -->
    <div class="gt-tc-filters">
      <el-input
        v-model="keyword"
        placeholder="搜索模板名称或说明..."
        clearable
        size="default"
        style="width: 260px;"
        @input="debouncedLoad"
      >
        <template #prefix><span>🔍</span></template>
      </el-input>
      <el-select v-model="filterDomain" placeholder="全部域" clearable size="default" style="width: 150px;" @change="loadCatalog">
        <el-option label="全部域" value="" />
        <el-option v-for="d in domainOptions" :key="d.value" :label="d.label" :value="d.value" />
      </el-select>
      <el-select v-model="filterScope" placeholder="全部准则" clearable size="default" style="width: 150px;" @change="loadCatalog">
        <el-option label="全部准则" value="" />
        <el-option v-for="s in scopeOptions" :key="s" :label="s" :value="s" />
      </el-select>
      <el-select v-model="sortBy" size="default" style="width: 130px;" @change="loadCatalog">
        <el-option label="🔥 热度排序" value="subscribers" />
        <el-option label="🕐 最近更新" value="updated" />
        <el-option label="🔤 名称排序" value="name" />
      </el-select>
    </div>

    <!-- 域分布统计卡片 -->
    <div v-if="domainSummary && Object.keys(domainSummary).length" class="gt-tc-summary">
      <div
        v-for="(count, domain) in domainSummary" :key="domain"
        class="gt-tc-summary-chip"
        :class="{ 'is-active': filterDomain === domain }"
        @click="filterDomain = filterDomain === domain ? '' : domain; loadCatalog()"
      >
        {{ domainLabels[domain] || domain }} <span class="gt-tc-chip-count">{{ count }}</span>
      </div>
    </div>

    <!-- 模板列表 -->
    <div v-loading="loading" class="gt-tc-list">
      <div v-if="!loading && !templates.length" class="gt-tc-empty">
        <p>暂无可用的公式模板</p>
        <p style="font-size: 12px; color: var(--gt-color-text-placeholder);">管理员可在公式管理中心创建并分享模板</p>
      </div>
      <div v-for="tpl in templates" :key="tpl.id" class="gt-tc-card">
        <div class="gt-tc-card-header">
          <span class="gt-tc-card-name">{{ tpl.name }}</span>
          <el-tag size="small" effect="plain" :type="shareTagType(tpl.share_scope)">{{ tpl.share_scope_label }}</el-tag>
          <el-tag v-for="d in tpl.domains" :key="d" size="small" type="info" effect="plain" style="margin-left: 4px;">
            {{ domainLabels[d] || d }}
          </el-tag>
        </div>
        <div class="gt-tc-card-desc">{{ tpl.description || '暂无说明' }}</div>
        <div class="gt-tc-card-footer">
          <span class="gt-tc-stat" title="订阅项目数">👥 {{ tpl.subscriber_count || 0 }} 个项目在用</span>
          <span class="gt-tc-stat" title="版本数">📦 v{{ tpl.version }}（{{ tpl.version_count || 0 }} 个历史版本）</span>
          <span class="gt-tc-stat" title="最近更新">🕐 {{ formatDate(tpl.updated_at) }}</span>
          <span style="flex: 1;" />
          <el-button v-if="tpl.can_manage" size="small" link type="info" @click="$emit('view-detail', tpl.id)">查看详情</el-button>
          <el-button
            v-if="projectId"
            size="small"
            type="primary"
            :disabled="isSubscribed(tpl.id)"
            @click="$emit('subscribe', tpl)"
          >
            {{ isSubscribed(tpl.id) ? '✓ 已订阅' : '📌 订阅' }}
          </el-button>
        </div>
      </div>
    </div>

    <!-- 底部统计 -->
    <div v-if="total > 0" class="gt-tc-footer">
      共 {{ total }} 个可用模板
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { api } from '@/services/apiProxy'
import { formulaTemplates as P } from '@/services/apiPaths/formulaSettings'

defineOptions({ name: 'FormulaTemplateCatalog' })

const props = defineProps<{
  modelValue: boolean
  /** 当前项目 ID（有值时显示订阅按钮） */
  projectId?: string
  /** 当前项目已订阅的模板 ID 集合 */
  subscribedIds?: string[]
}>()

const emit = defineEmits<{
  'update:modelValue': [val: boolean]
  'subscribe': [tpl: any]
  'view-detail': [id: string]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const keyword = ref('')
const filterDomain = ref('')
const filterScope = ref('')
const sortBy = ref('subscribers')
const loading = ref(false)
const templates = ref<any[]>([])
const total = ref(0)
const domainSummary = ref<Record<string, number>>({})
const scopeOptions = ref<string[]>([])

const domainLabels: Record<string, string> = {
  report: '报表公式',
  tb_detail: '试算表明细',
  cross_check: '表间审核',
  wp: '底稿公式',
  note: '附注公式',
  consol_note: '合并附注',
  push: '推送规则',
}

const domainOptions = computed(() =>
  Object.entries(domainLabels).map(([value, label]) => ({ value, label })),
)

function shareTagType(scope: string) {
  if (scope === 'firm') return 'danger'
  if (scope === 'group') return 'warning'
  if (scope === 'team') return 'success'
  return 'info'
}

function isSubscribed(templateId: string) {
  return (props.subscribedIds || []).includes(templateId)
}

function formatDate(iso: string | null) {
  if (!iso) return '—'
  const d = new Date(iso)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

let debounceTimer: ReturnType<typeof setTimeout> | null = null
function debouncedLoad() {
  if (debounceTimer) clearTimeout(debounceTimer)
  debounceTimer = setTimeout(loadCatalog, 400)
}

async function loadCatalog() {
  loading.value = true
  try {
    const params: Record<string, string> = { sort: sortBy.value }
    if (keyword.value) params.keyword = keyword.value
    if (filterDomain.value) params.domain = filterDomain.value
    if (filterScope.value) params.scope = filterScope.value
    const res = await api.get(P.catalog, { params })
    templates.value = res.items || []
    total.value = res.total || 0
    domainSummary.value = res.domain_summary || {}
    const scopes = res.scope_summary ? Object.keys(res.scope_summary) : []
    scopeOptions.value = scopes.filter((s: string) => s !== '*')
  } catch {
    templates.value = []
  } finally {
    loading.value = false
  }
}

watch(visible, (v) => {
  if (v) loadCatalog()
})
</script>

<style scoped>
.gt-tc-filters {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.gt-tc-summary {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.gt-tc-summary-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border-radius: 12px;
  font-size: 12px;
  color: var(--gt-color-text-secondary);
  background: var(--gt-bg-info, #f4f4f5);
  cursor: pointer;
  transition: all 0.2s;
}
.gt-tc-summary-chip.is-active {
  background: var(--gt-color-primary-light-9, #ecf5ff);
  color: var(--gt-color-primary);
  font-weight: 600;
}
.gt-tc-chip-count {
  font-weight: 600;
  color: var(--gt-color-primary);
}
.gt-tc-list {
  min-height: 200px;
  max-height: calc(100vh - 320px);
  overflow-y: auto;
}
.gt-tc-empty {
  text-align: center;
  padding: 40px 0;
  color: var(--gt-color-text-placeholder);
}
.gt-tc-card {
  border: 1px solid var(--gt-color-border-lighter, #ebeef5);
  border-radius: 8px;
  padding: 12px 16px;
  margin-bottom: 10px;
  transition: box-shadow 0.2s;
}
.gt-tc-card:hover {
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
}
.gt-tc-card-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.gt-tc-card-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--gt-color-text-primary);
}
.gt-tc-card-desc {
  font-size: 12px;
  color: var(--gt-color-text-secondary);
  margin-bottom: 8px;
  line-height: 1.6;
}
.gt-tc-card-footer {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12px;
}
.gt-tc-stat {
  color: var(--gt-color-text-tertiary);
  white-space: nowrap;
}
.gt-tc-footer {
  text-align: center;
  padding: 8px 0 0;
  font-size: 12px;
  color: var(--gt-color-text-placeholder);
}
</style>
