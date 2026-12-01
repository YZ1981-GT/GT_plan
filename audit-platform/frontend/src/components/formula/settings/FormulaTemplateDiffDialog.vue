<!--
  模板版本 Diff 可视化 — 展示两个版本之间公式位的新增/修改/删除。

  spec: formula-management-enhancements · P1-6
  调用方传入 templateId + fromVersion + toVersion，组件自行加载 diff 数据。
-->
<template>
  <el-dialog v-model="visible" :title="`模板版本对比：v${fromVersion} → v${toVersion}`" width="820px"
    top="4vh" append-to-body destroy-on-close>
    <div v-loading="loading" class="gt-ftd">
      <!-- 汇总统计 -->
      <div v-if="changes.length" class="gt-ftd-summary">
        <el-tag v-if="addedCount" type="success" size="small" effect="plain">+ 新增 {{ addedCount }}</el-tag>
        <el-tag v-if="changedCount" type="warning" size="small" effect="plain">~ 修改 {{ changedCount }}</el-tag>
        <el-tag v-if="removedCount" type="danger" size="small" effect="plain">- 删除 {{ removedCount }}</el-tag>
        <span class="gt-ftd-muted">共 {{ changes.length }} 处变更</span>
      </div>

      <!-- Diff 表格 -->
      <el-table v-if="changes.length" :data="changes" size="small" border max-height="calc(100vh - 300px)"
        :row-class-name="diffRowClass">
        <el-table-column label="变更" width="68" align="center">
          <template #default="{ row }">
            <el-tag :type="kindTagType(row.kind)" size="small" effect="dark">{{ kindLabel(row.kind) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="domain" label="域" width="100">
          <template #default="{ row }">
            <span style="font-size: 12px;">{{ domainLabels[row.domain] || row.domain }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="label" label="公式位" min-width="180" show-overflow-tooltip />
        <el-table-column label="旧定义" min-width="200">
          <template #default="{ row }">
            <code v-if="row.old" class="gt-ftd-code gt-ftd-old">{{ formatDef(row.old) }}</code>
            <span v-else class="gt-ftd-muted">（无）</span>
          </template>
        </el-table-column>
        <el-table-column label="新定义" min-width="200">
          <template #default="{ row }">
            <code v-if="row.new" class="gt-ftd-code gt-ftd-new">{{ formatDef(row.new) }}</code>
            <span v-else class="gt-ftd-muted">（已删除）</span>
          </template>
        </el-table-column>
      </el-table>

      <el-empty v-else-if="!loading" description="两个版本之间没有差异" />
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { api } from '@/services/apiProxy'
import { formulaTemplates as P } from '@/services/apiPaths/formulaSettings'

defineOptions({ name: 'FormulaTemplateDiffDialog' })

const props = defineProps<{
  modelValue: boolean
  templateId: string
  fromVersion: number
  toVersion: number
}>()

const emit = defineEmits<{ 'update:modelValue': [val: boolean] }>()

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const loading = ref(false)
const changes = ref<any[]>([])

const domainLabels: Record<string, string> = {
  report: '报表', tb_detail: '试算表', cross_check: '表间审核',
  wp: '底稿', note: '附注', consol_note: '合并附注', push: '推送',
}

const addedCount = computed(() => changes.value.filter(c => c.kind === 'added').length)
const changedCount = computed(() => changes.value.filter(c => c.kind === 'changed').length)
const removedCount = computed(() => changes.value.filter(c => c.kind === 'removed').length)

function kindTagType(kind: string) {
  if (kind === 'added') return 'success'
  if (kind === 'removed') return 'danger'
  return 'warning'
}
function kindLabel(kind: string) {
  if (kind === 'added') return '新增'
  if (kind === 'removed') return '删除'
  return '修改'
}
function diffRowClass({ row }: { row: any }) {
  if (row.kind === 'added') return 'gt-ftd-row-added'
  if (row.kind === 'removed') return 'gt-ftd-row-removed'
  return ''
}
function formatDef(def: any): string {
  if (!def) return ''
  if (typeof def === 'string') return def
  // 公式定义是对象：取 formula / expression / left_ref 等
  return def.formula || def.expression || def.left_ref
    ? [def.formula, def.expression, def.left_ref && `${def.left_ref} ${def.operator || '='} ${def.right_ref || ''}`]
        .filter(Boolean).join(' | ')
    : JSON.stringify(def)
}

async function loadDiff() {
  if (!props.templateId) return
  loading.value = true
  try {
    const res = await api.get(P.diff(props.templateId), {
      params: { from: props.fromVersion, to: props.toVersion },
    })
    changes.value = res.changes || []
  } catch { changes.value = [] } finally { loading.value = false }
}

watch(visible, (v) => { if (v) loadDiff() })
</script>

<style scoped>
.gt-ftd { min-height: 150px; }
.gt-ftd-summary { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.gt-ftd-muted { font-size: 12px; color: var(--gt-color-text-placeholder); }
.gt-ftd-code { font-size: 11px; word-break: break-all; white-space: normal; }
.gt-ftd-old { color: var(--gt-color-danger); text-decoration: line-through; opacity: 0.7; }
.gt-ftd-new { color: var(--gt-color-success); font-weight: 600; }
:deep(.gt-ftd-row-added) { background-color: var(--el-color-success-light-9, #f0f9eb) !important; }
:deep(.gt-ftd-row-removed) { background-color: var(--el-color-danger-light-9, #fef0f0) !important; }
</style>
