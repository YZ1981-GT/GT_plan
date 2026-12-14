<template>
  <el-dialog :model-value="true" width="640px" append-to-body :close-on-click-modal="false"
    :title="`汇总设置 · ${title}`" class="gt-wb-agg" @update:model-value="$emit('close')">
    <div class="gt-wb-agg__body">
      <el-alert type="info" :closable="false" show-icon class="gt-wb-agg__kind"
        :title="`该表档位：${kindLabel}${aggKind === 'fixed' ? '（范围选择对固定行求和生效）' : '（固定行求和 + 浮动行平汇 / 归并）'}`" />

      <!-- ① 汇总范围三选（R4.1 / R7.2） -->
      <div class="gt-wb-agg__section">
        <div class="gt-wb-agg__section-title">① 汇总范围</div>
        <el-radio-group v-model="scopeKind" data-testid="agg-scope-kind">
          <el-radio value="direct">直接下属</el-radio>
          <el-radio value="all">全级次</el-radio>
          <el-radio value="picked">选择节点</el-radio>
        </el-radio-group>
        <div v-if="scopeKind === 'picked'" class="gt-wb-agg__picked">
          <el-tree v-if="entityNodes.length" ref="treeRef" :data="entityNodes" show-checkbox node-key="node_key"
            :props="{ label: 'label', children: 'children' }" :default-checked-keys="initialCheckedKeys"
            default-expand-all data-testid="agg-entity-tree" />
          <p v-else class="gt-wb-agg__note">暂无可勾选的企业节点（工作台载荷里没有企业清单）。</p>
          <div class="gt-wb-agg__picked-count" data-testid="agg-picked-count">
            已选 {{ pickedCount }} 个节点{{ pickedNamesText }}
          </div>
        </div>
      </div>

      <!-- ② 浮动行归并方式（R3.2~R3.4；fixed 表不适用，禁用并注明） -->
      <div class="gt-wb-agg__section">
        <div class="gt-wb-agg__section-title">② 浮动行归并方式</div>
        <el-radio-group v-if="aggKind !== 'fixed'" v-model="floatingMode" data-testid="agg-floating-mode">
          <el-radio value="flatten">不平汇（逐行铺开，金额照抄）</el-radio>
          <el-radio value="by_unit" :disabled="suggestedUnit == null">按单位</el-radio>
          <el-radio value="by_type" :disabled="suggestedType == null">按类型</el-radio>
          <el-radio value="by_column" :disabled="noMergeColumn">自定义列</el-radio>
        </el-radio-group>
        <el-radio-group v-else :model-value="'flatten'" disabled data-testid="agg-floating-mode">
          <el-radio value="flatten">不平汇（逐行铺开，金额照抄）</el-radio>
        </el-radio-group>
        <p v-if="aggKind === 'fixed'" class="gt-wb-agg__note">固定表没有浮动行，归并方式不适用；范围选择对固定行求和生效。</p>
        <template v-else>
          <p v-if="noMergeColumn" class="gt-wb-agg__note" data-testid="agg-no-merge-column">
            该表无可归并列，只能平汇。</p>
          <div v-if="floatingMode === 'by_column'" class="gt-wb-agg__merge">
            <span class="gt-wb-agg__merge-label">归并列：</span>
            <el-select v-model="mergeIndex" data-testid="agg-merge-select" style="width: 260px">
              <el-option v-for="(h, i) in headers" :key="`${i}:${h}`" :value="i"
                :label="h ? `${h}${isAutoColumn(i) ? '（自动识别）' : ''}` : `第 ${i + 1} 列`" />
            </el-select>
            <el-tag v-if="isAutoColumn(mergeIndex)" size="small" type="success"
              data-testid="agg-merge-auto">自动识别</el-tag>
          </div>
          <p v-else-if="floatingMode === 'by_unit' || floatingMode === 'by_type'" class="gt-wb-agg__note"
            data-testid="agg-merge-auto-note">
            将按{{ floatingMode === 'by_unit' ? '「单位」列' : '「类型 / 性质 / 种类」列' }}
            {{ floatingMode === 'by_unit' ? suggestedUnitHeader : suggestedTypeHeader }}归并（自动识别）。
          </p>
        </template>
      </div>
    </div>
    <template #footer>
      <el-button @click="$emit('close')">取消</el-button>
      <el-button type="primary" @click="onOk">应用</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/**
 * 每张合并表的「汇总设置」弹层（spec consol-note-agg-rules-three-tiers 任务 4 / R7.2）：
 * ① 范围三选（直接下属 / 全级次 / 选择节点 + 企业勾选树，多节点取并集由后端处理）；
 * ② 浮动行归并方式：不平汇（默认）/ 按单位 / 按类型 / 自定义列——「按单位」「按类型」是把
 * merge_column 预选为启发式建议列（与后端 suggest_merge_column 同规则：含「单位」→ 单位列，
 * 含「类型/性质/种类」→ 类型列），自动选中时标「自动识别」（merge_column_auto=true）；
 * 表无可归并列（headers 无候选且用户没选列）⇒ 明示「该表无可归并列，只能平汇」。
 * 点「应用」emit('apply', WbAggOption)，外壳写回 agg_options[consol_section_id]。
 */
import { computed, ref } from 'vue'
import type { ElTree } from 'element-plus'
import type { WbAggOption } from '@/services/consolNoteWorkbenchApi'

interface AggEntityNode { node_key: string; label: string; children?: AggEntityNode[] }

const props = defineProps<{
  consolSectionId: string
  title: string
  headers: string[]
  /** 三档档位；缺省 fixed（与后端判定缺省一致） */
  aggKind?: 'fixed' | 'floating' | 'mixed'
  /** 已存选项（打开时的初值） */
  initial?: WbAggOption
  /** 企业树数据（外壳从工作台载荷 entities 归并；picked 勾选树用） */
  entities?: AggEntityNode[]
}>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'apply', option: WbAggOption): void }>()

type ScopeKind = 'direct' | 'all' | 'picked'
type FloatingMode = 'flatten' | 'by_unit' | 'by_type' | 'by_column'

const headers = computed(() => props.headers || [])
const aggKind = props.aggKind || 'fixed'
const kindLabel = { fixed: '固定', floating: '浮动', mixed: '混合' }[aggKind]

// ── 范围 ──────────────────────────────────────────────────────────────
const scopeKind = ref<ScopeKind>((props.initial?.scope?.kind as ScopeKind) || 'all')
const initialCheckedKeys = ref<string[]>((props.initial?.scope?.node_keys || []).filter(Boolean))
const treeRef = ref<InstanceType<typeof ElTree> | null>(null)

const entityNodes = computed(() => props.entities || [])
const entityName = (key: string) => {
  const found = entityNodes.value.find((n) => n.node_key === key)
  return found?.label || key
}
const pickedCount = computed(() =>
  scopeKind.value === 'picked' && treeRef.value
    ? (treeRef.value.getCheckedKeys(false) as string[]).length
    : initialCheckedKeys.value.length)
const pickedNamesText = computed(() => {
  if (scopeKind.value !== 'picked' || !treeRef.value) return ''
  const keys = treeRef.value.getCheckedKeys(false) as string[]
  return keys.length ? `：${keys.slice(0, 3).map(entityName).join('、')}${keys.length > 3 ? ' 等' : ''}` : ''
})

// ── 归并方式 ──────────────────────────────────────────────────────────
const suggestedUnit = computed(() =>
  headers.value.findIndex((h) => String(h || '').includes('单位')))
const suggestedType = computed(() =>
  headers.value.findIndex((h) => /类型|性质|种类/.test(String(h || ''))))
const suggestedUnitHeader = computed(() =>
  suggestedUnit.value >= 0 ? `「${headers.value[suggestedUnit.value]}」` : '')
const suggestedTypeHeader = computed(() =>
  suggestedType.value >= 0 ? `「${headers.value[suggestedType.value]}」` : '')

/** 初始档位判定：已存选项的 merge_column 落在单位 / 类型启发式列上时分别回到「按单位」「按类型」。 */
function initialMode(): FloatingMode {
  if (props.initial?.floating_mode !== 'by_column' || props.initial?.merge_column == null) return 'flatten'
  const idx = Number(props.initial.merge_column.index)
  if (idx === suggestedUnit.value && suggestedUnit.value >= 0) return 'by_unit'
  if (idx === suggestedType.value && suggestedType.value >= 0) return 'by_type'
  return 'by_column'
}
const floatingMode = ref<FloatingMode>(initialMode())
const mergeIndex = ref<number | null>(
  floatingMode.value === 'by_column' && props.initial?.merge_column != null
    ? Number(props.initial.merge_column.index)
    : null)

/** 表无可归并列（无启发式候选且用户没选过列）⇒ 只能平汇（R3.4 明示）。 */
const noMergeColumn = computed(() =>
  suggestedUnit.value < 0 && suggestedType.value < 0 && mergeIndex.value == null)

/** 当前自定义列是否仍是启发式自动候选（用户改选非候选列后不再标「自动识别」）。 */
function isAutoColumn(index: number | null): boolean {
  return index != null && (index === suggestedUnit.value || index === suggestedType.value)
}

function onOk() {
  const option: WbAggOption = {
    scope: scopeKind.value === 'picked'
      ? { kind: 'picked', node_keys: pickedKeys() }
      : { kind: scopeKind.value },
  }
  const mode = aggKind.value === 'fixed' ? 'flatten' : floatingMode.value
  if (mode === 'by_unit' && suggestedUnit.value >= 0) {
    option.floating_mode = 'by_column'
    option.merge_column = { header: String(headers.value[suggestedUnit.value] ?? ''), index: suggestedUnit.value }
    option.merge_column_auto = true
  } else if (mode === 'by_type' && suggestedType.value >= 0) {
    option.floating_mode = 'by_column'
    option.merge_column = { header: String(headers.value[suggestedType.value] ?? ''), index: suggestedType.value }
    option.merge_column_auto = true
  } else if (mode === 'by_column') {
    const idx = mergeIndex.value ?? 0
    option.floating_mode = 'by_column'
    option.merge_column = { header: String(headers.value[idx] ?? ''), index: idx }
    option.merge_column_auto = isAutoColumn(idx)
  } else {
    option.floating_mode = 'flatten'
  }
  emit('apply', option)
}

function pickedKeys(): string[] {
  const fromTree = treeRef.value ? (treeRef.value.getCheckedKeys(false) as string[]) : []
  return [...new Set([...fromTree, ...initialCheckedKeys.value])]
}
</script>

<style scoped>
.gt-wb-agg__body { display: flex; flex-direction: column; gap: 12px; }
.gt-wb-agg__kind { flex-shrink: 0; }
.gt-wb-agg__section-title { font-weight: 600; font-size: 13px; margin-bottom: 6px; }
.gt-wb-agg__picked { margin-top: 8px; padding: 8px; border: 1px solid var(--gt-color-border, #dcdfe6); border-radius: 4px; max-height: 220px; overflow: auto; }
.gt-wb-agg__picked-count { margin-top: 6px; font-size: 12px; color: var(--gt-color-text-secondary, #606266); }
.gt-wb-agg__merge { margin-top: 8px; display: flex; align-items: center; gap: 8px; }
.gt-wb-agg__merge-label { font-size: 12px; color: var(--gt-color-text-secondary, #606266); }
.gt-wb-agg__note { margin: 6px 0 0; font-size: 12px; color: var(--gt-color-text-tertiary, #909399); }
</style>