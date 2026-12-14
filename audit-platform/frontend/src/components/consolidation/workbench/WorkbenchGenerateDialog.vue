<template>
  <el-dialog :model-value="true" width="640px" append-to-body :close-on-click-modal="false"
    :title="`按来源生成目标行 · ${targetTitle}`" class="gt-wb-gen" @update:model-value="$emit('close')">
    <div v-loading="loading" class="gt-wb-gen__body">
      <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />
      <template v-else-if="preview">
        <el-alert v-if="preview.status !== 'ok'" type="warning" :closable="false" show-icon :title="preview.reason || '不能生成'" />
        <template v-else>
          <p class="gt-wb-gen__note">
            {{ preview.mode === 'skeleton' ? '合并模板已有该表骨架，按「骨架 + 下属企业来源行」生成明细模板：'
              : '合并模板没有该表骨架，按下属企业来源表结构生成明细模板：' }}
            共 {{ preview.entity_count }} 家企业提供来源行。生成后在右栏即可拖行做行对应（汇总时同名行自动对下属企业求和）。
          </p>
          <el-radio-group v-if="(preview.group_count || 0) > 1" v-model="pickedHash" class="gt-wb-gen__groups">
            <div v-for="g in preview.groups" :key="g.hash" class="gt-wb-gen__group">
              <el-radio :value="g.hash">
                {{ g.entity_count }} 家企业 · {{ g.companies.slice(0, 3).join('、') }}{{ g.companies.length > 3 ? ' 等' : '' }}
                <el-tag v-if="g.is_default" size="small" type="success">默认（家数最多）</el-tag>
              </el-radio>
              <div class="gt-wb-gen__rows">{{ groupRowsText(g) }}</div>
            </div>
          </el-radio-group>
          <p v-else class="gt-wb-gen__note">各企业来源结构一致（同构），将按这一种结构生成。</p>
          <div class="gt-wb-gen__rows-title">将生成的模板行（{{ suggestedForPicked.length }} 行）：</div>
          <el-table :data="suggestedForPicked" size="small" max-height="260" border>
            <el-table-column prop="canonical_name" label="行名" min-width="180" />
            <el-table-column label="类型" width="80">
              <template #default="{ row }">{{ ROW_TYPES[row.row_type] || row.row_type }}</template>
            </el-table-column>
            <el-table-column label="别名 / 并入" min-width="160">
              <template #default="{ row }">{{ (row.aliases || []).join('、') || '—' }}</template>
            </el-table-column>
            <el-table-column prop="frequency" label="来源出现次数" width="100" align="right" />
          </el-table>
        </template>
      </template>
    </div>
    <template #footer>
      <el-button @click="$emit('close')">取消</el-button>
      <el-button type="primary" :loading="applying" :disabled="!preview || preview.status !== 'ok' || readonly"
        @click="onApply">采用生成</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/**
 * 「按来源生成目标行」预览弹窗（spec consol-note-mapping-workbench 任务 13 / R1.6）。
 * 打开即拉预览（非阻断）：结构组清单 + 默认组建议行；多结构组时先选目标结构（默认家数最多）；
 * 点「采用生成」才落库建模板并绑定。全中文。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { generateTargetRows, type WbGenPreview } from '@/services/consolNoteWorkbenchApi'
import { errorMessage } from './useWorkbenchDraft'

const props = defineProps<{
  projectId: string
  year: number
  consolSectionId: string
  targetTitle: string
  readonly?: boolean
}>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'generated'): void }>()

const ROW_TYPES: Record<string, string> = { data: '明细', total: '合计', subtotal: '小计' }

const preview = ref<WbGenPreview | null>(null)
const loading = ref(false)
const applying = ref(false)
const error = ref('')
const pickedHash = ref('')

const suggestedForPicked = computed(() => preview.value?.suggested_rows || [])

/** 结构组预览行文本（模板里不能内联带类型的箭头函数——vue-tsc 解析不了，复盘 scoped typecheck 抓到） */
function groupRowsText(g: NonNullable<WbGenPreview['groups']>[number]): string {
  return g.rows.map((r) => r.label).join('、').slice(0, 120)
}

async function load() {
  loading.value = true
  error.value = ''
  preview.value = null
  try {
    preview.value = await generateTargetRows(props.projectId, { year: props.year, consol_section_id: props.consolSectionId })
    pickedHash.value = preview.value?.default_group_hash || preview.value?.groups?.[0]?.hash || ''
  } catch (err) {
    error.value = errorMessage(err, '获取生成预览失败')
  } finally {
    loading.value = false
  }
}
watch(() => props.consolSectionId, load, { immediate: true })

async function onApply() {
  applying.value = true
  try {
    await generateTargetRows(props.projectId, {
      year: props.year, consol_section_id: props.consolSectionId,
      structure_hash: pickedHash.value || null, apply: true,
    })
    ElMessage.success('已按来源生成明细模板并绑定，请核对右栏模板行后继续行对应')
    emit('generated')
  } catch (err) {
    ElMessage.error(errorMessage(err, '生成失败'))
  } finally {
    applying.value = false
  }
}
</script>

<style scoped>
.gt-wb-gen__body { min-height: 120px; }
.gt-wb-gen__note { font-size: 12px; color: var(--gt-color-text-secondary, #606266); margin: 4px 0 8px; }
.gt-wb-gen__groups { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
.gt-wb-gen__group { display: flex; flex-direction: column; }
.gt-wb-gen__rows { font-size: 11px; color: var(--gt-color-text-tertiary, #909399); margin: 2px 0 4px 22px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gt-wb-gen__rows-title { font-size: 12px; font-weight: 600; margin: 8px 0 4px; }
</style>