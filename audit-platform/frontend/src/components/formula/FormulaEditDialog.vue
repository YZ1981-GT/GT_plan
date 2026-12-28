<template>
  <el-dialog
    v-model="visible"
    :title="`编辑公式 — ${row?.row_code} ${row?.row_name}`"
    width="95%"
    top="2vh"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
  >
    <div class="gt-fe-container">
      <!-- 公式列表 -->
      <div class="gt-fe-formulas">
        <div class="gt-fe-section-title">
          <span>公式配置</span>
          <div style="display: flex; gap: 6px;">
            <!-- spec formula-ux-improvement-batch R4：公式片段库（localStorage 项目级） -->
            <el-dropdown size="small" trigger="click" @command="onSnippetCommand">
              <el-button size="small">片段</el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item v-for="s in snippetLibrary.snippets.value" :key="s.id" :command="{ action: 'insert', id: s.id }">
                    {{ s.name }}
                  </el-dropdown-item>
                  <el-dropdown-item v-if="!snippetLibrary.snippets.value.length" disabled>暂无片段</el-dropdown-item>
                  <el-dropdown-item command="examples">载入常用示例</el-dropdown-item>
                  <el-dropdown-item divided command="save">保存当前表达式为片段</el-dropdown-item>
                  <el-dropdown-item command="clear" :disabled="!snippetLibrary.snippets.value.length">清空</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <el-button size="small" @click="copyFormula">复制{{ checkedCount ? `(${checkedCount})` : '' }}</el-button>
            <el-button size="small" @click="addFormula">+ 添加公式</el-button>
          </div>
        </div>
        <div v-for="(f, idx) in formulas" :key="idx" class="gt-fe-formula-item"
          :class="{ 'gt-fe-formula-active': activeFormulaIdx === idx }"
          @click="activeFormulaIdx = idx"
          draggable="true"
          @dragstart="onDragStart(idx)"
          @dragover.prevent
          @drop="onDrop(idx)">
          <div class="gt-fe-formula-header">
            <el-checkbox v-model="f._checked" size="small" @click.stop style="margin-right: 2px;" />
            <span class="gt-fe-drag-handle" title="拖拽排序">⠿</span>
            <span style="font-size: var(--gt-font-size-xs); color: var(--gt-color-text-placeholder); min-width: 20px;">{{ idx + 1 }}.</span>
            <el-select v-model="f.category" size="small" style="width: 120px;">
              <el-option label="自动运算" value="auto_calc" />
              <el-option label="逻辑审核" value="logic_check" />
              <el-option label="合理性" value="reasonability" />
            </el-select>
            <el-input v-model="f.description" size="small" placeholder="公式说明（如：流动资产合计）" style="flex: 1;" />
            <el-button size="small" link style="color: var(--gt-color-text-tertiary);" @click="removeFormula(idx)" v-if="formulas.length > 1">删除</el-button>
          </div>
          <!-- 目标定位 -->
          <div class="gt-fe-target-bar">
            <span style="font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); white-space: nowrap;">写入目标：</span>
            <el-button size="small" @click="openTargetPicker(idx)">点击定位</el-button>
            <el-input
              v-model="f.target_cell"
              size="small"
              :placeholder="row?.row_code ? `${row.row_code} ${row.row_name}` : '目标地址（如 BS-002·期末）'"
              style="flex: 1; margin-left: 4px;"
              clearable
            />
          </div>
          <div class="gt-fe-formula-input">
            <FormulaExpressionEditor
              :model-value="f.expression"
              :project-id="projectId"
              :report-rows="formulaInputReportRows"
              :wp-codes="formulaInputWpCodes"
              :year="props.year"
              :scope="props.scope || 'report'"
              @update:model-value="(v: string) => { f.expression = v; activeFormulaIdx = idx }"
              @quick="(fn: string) => onEditorQuick(idx, fn)"
            />
          </div>
        </div>
      </div>

      <!-- 中栏：数据源一览（复用公式管理中心左侧五域树结构） -->
      <div class="gt-fe-sources">
        <div class="gt-fe-section-title">数据源一览</div>
        <div class="gt-fe-ref-panel">
          <el-tree
            :data="sourceTreeData"
            :props="{ label: 'label', children: 'children' }"
            node-key="key"
            :expand-on-click-node="true"
            :default-expanded-keys="[]"
            highlight-current
            class="gt-fe-source-tree"
            @node-click="onSourceNodeClick"
          >
            <template #default="{ node, data }">
              <span class="gt-fe-tree-node">
                <span>{{ data.icon || '' }} {{ node.label }}</span>
                <span v-if="data._leafCount" class="gt-fe-ref-count">{{ data._leafCount }}</span>
              </span>
            </template>
          </el-tree>
        </div>
      </div>

      <!-- 右栏：语法说明（抽为独立组件） -->
      <FormulaSyntaxHelp />
      <!-- 自定义函数管理入口（全局能力，admin 可写；只读列表所有登录用户可见） -->
      <div style="margin-top: 12px; border-top: 1px solid var(--gt-color-border, #ebeef5); padding-top: 8px;">
        <el-button size="small" link type="primary" @click="cfmVisible = true">自定义函数管理</el-button>
      </div>
    </div>

    <!-- spec: formula-ux-improvement-batch R1 — 调试面板常驻，公式变化防抖自动试算 -->
    <div style="padding: 0 16px 8px;">
      <FormulaDebugPanel :original-formula="formulas.length === 1 && !props.row?.formula?.includes('\n') ? props.row?.formula : undefined" :formula="currentEditFormula" :project-id="resolveProjectId()" :year="resolveYear()" :scope="props.scope || 'report'" :auto-run="true" />
    </div>
    <div v-if="props.impactAddr && impactText" style="padding: 0 16px 8px;">
      <el-alert type="info" :closable="false" show-icon data-testid="formula-impact-preview" :title="impactText" />
    </div>

    <!-- P0-2：关联的表间审核规则（拆分为独立组件，避免主弹窗膨胀） -->
    <FormulaCrossCheckBadges :row-code="props.row?.row_code" :cross-check-by-row="crossCheckByRow" />

    <!-- 自定义函数管理对话框（v-model:visible 控制显隐） -->
    <CustomFunctionManager v-model:visible="cfmVisible" />

    <template #footer>
      <div style="display: flex; justify-content: flex-end; width: 100%;">
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :disabled="hasFormulaValidationError" @click="onSave">保存公式</el-button>
      </div>
    </template>
  </el-dialog>

  <!-- 源表浏览弹窗 -->
  <el-dialog
    v-model="showSourceBrowser"
    :title="`选择 — ${sourceBrowserTitle}`"
    width="70%"
    top="5vh"
    append-to-body
    destroy-on-close
  >
    <div style="margin-bottom: 10px;">
      <el-input v-model="sourceBrowserSearch" size="small" placeholder="搜索编码或名称..." clearable style="width: 300px;" />
    </div>
    <el-table
      :data="filteredBrowserRows"
      v-loading="sourceBrowserLoading"
      max-height="60vh"
      border
      highlight-current-row
      size="small"
      style="width: 100%;"
      @row-click="onBrowserRowClick"
    >
      <el-table-column prop="row_code" label="编码" width="120" />
      <el-table-column prop="row_name" label="项目名称" min-width="260">
        <template #default="{ row }">
          <span :style="{ paddingLeft: (row.indent_level || 0) * 16 + 'px' }">{{ row.row_name }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="formula" label="公式" min-width="200" show-overflow-tooltip />
      <el-table-column label="将插入引用" width="240">
        <template #default="{ row }">
          <code style="font-size: var(--gt-font-size-xs); color: var(--gt-color-primary); background: var(--gt-color-primary-bg); padding: 1px 6px; border-radius: 4px;">{{ row._ref }}</code>
        </template>
      </el-table-column>
    </el-table>
    <div style="margin-top: 8px; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary);">
      点击任意行即可将引用插入到当前公式中
    </div>
  </el-dialog>

  <!-- 报表类型选择弹窗（ROW/REPORT 先选哪张表） -->
  <el-dialog
    v-model="showReportTypePicker"
    title="选择报表"
    width="400px"
    append-to-body
    destroy-on-close
  >
    <div style="display: flex; flex-direction: column; gap: 8px;">
      <div
        v-for="opt in reportTypeOptions"
        :key="opt.type"
        class="gt-fe-report-type-item"
        @click="onPickReportType(opt)"
      >
        {{ opt.label }}
      </div>
    </div>
  </el-dialog>

  <!-- 目标单元格定位弹窗 -->
  <el-dialog
    v-model="showTargetPicker"
    :title="`定位写入目标 — ${targetPickerTitle}`"
    width="80%"
    top="3vh"
    append-to-body
    destroy-on-close
  >
    <div v-if="targetPickerLoading" style="text-align: center; padding: 40px;">
      <el-icon class="is-loading" :size="24"><Loading /></el-icon>
      <div style="margin-top: 8px; color: var(--gt-color-text-tertiary); font-size: var(--gt-font-size-xs);">加载表格数据...</div>
    </div>
    <div v-else>
      <div style="margin-bottom: 8px; font-size: var(--gt-font-size-xs); color: var(--gt-color-text-secondary);">
        点击表格中的单元格，将其设为公式的写入目标位置
      </div>
      <!-- 自定义底稿：单元格 + 说明，整行可点选 -->
      <el-table
        v-if="targetPickerMode === 'wp'"
        :data="targetPickerRows"
        border
        size="small"
        max-height="55vh"
        highlight-current-row
        :header-cell-style="{ background: '#f0edf5', whiteSpace: 'nowrap', fontSize: '12px' }"
        style="width: 100%; cursor: pointer;"
        @row-click="handleWpTargetRowClick"
      >
        <el-table-column label="#" width="50" align="center">
          <template #default="{ $index }">
            <span style="color: var(--gt-color-text-placeholder); font-size: var(--gt-font-size-xs);">{{ $index + 1 }}</span>
          </template>
        </el-table-column>
        <el-table-column label="单元格" width="120">
          <template #default="{ row }">
            <span
              class="gt-fe-target-cell"
              :class="{ 'gt-fe-target-cell-selected': targetSelectedCell === String(row[0]) }"
            >{{ row[0] }}</span>
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="200">
          <template #default="{ row }">
            <span style="font-size: var(--gt-font-size-xs);">{{ row[1] }}</span>
          </template>
        </el-table-column>
      </el-table>
      <!-- 报表行：行次 + 期末/期初列点选 -->
      <el-table
        v-else
        :data="targetPickerRows"
        border
        size="small"
        max-height="55vh"
        :header-cell-style="{ background: '#f0edf5', whiteSpace: 'nowrap', fontSize: '12px' }"
        style="width: 100%;"
      >
        <el-table-column label="#" width="50" align="center">
          <template #default="{ $index }">
            <span style="color: var(--gt-color-text-placeholder); font-size: var(--gt-font-size-xs);">{{ $index + 1 }}</span>
          </template>
        </el-table-column>
        <el-table-column label="行次" width="100">
          <template #default="{ row }">
            <span style="font-size: var(--gt-font-size-xs); color: var(--gt-color-text-tertiary); white-space: nowrap;">{{ row[0] }}</span>
          </template>
        </el-table-column>
        <el-table-column label="项目名称" min-width="200">
          <template #default="{ row }">
            <span style="font-size: var(--gt-font-size-xs);">{{ row[1] }}</span>
          </template>
        </el-table-column>
        <el-table-column label="期末金额" width="120" align="center">
          <template #default="{ row, $index }">
            <div
              class="gt-fe-target-cell"
              :class="{ 'gt-fe-target-cell-selected': targetSelectedCell === `R${$index}C2` }"
              @click="onTargetCellClick($index, 2, row[2])"
            >
              <span v-if="targetSelectedCell === `R${$index}C2`" style="color: var(--gt-color-primary);">✓ 期末</span>
              <span v-else style="color: var(--gt-color-text-placeholder); font-size: var(--gt-font-size-xs);">点击选择</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="期初金额" width="120" align="center">
          <template #default="{ row, $index }">
            <div
              class="gt-fe-target-cell"
              :class="{ 'gt-fe-target-cell-selected': targetSelectedCell === `R${$index}C3` }"
              @click="onTargetCellClick($index, 3, row[3])"
            >
              <span v-if="targetSelectedCell === `R${$index}C3`" style="color: var(--gt-color-primary);">✓ 期初</span>
              <span v-else style="color: var(--gt-color-text-placeholder); font-size: var(--gt-font-size-xs);">点击选择</span>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="targetSelectedCell" style="margin-top: 8px; font-size: var(--gt-font-size-xs);">
        已选中：<code style="color: var(--gt-color-primary); background: var(--gt-color-primary-bg); padding: 2px 8px; border-radius: 4px;">{{ targetSelectedLabel }}</code>
      </div>
    </div>
    <template #footer>
      <el-button @click="showTargetPicker = false">取消</el-button>
      <el-button type="primary" :disabled="!targetSelectedCell" @click="confirmTargetCell">确认定位</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { cycleLabel } from '@/components/workpaper/generation/generationPlanModel'
import { ref, shallowRef, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Loading } from '@element-plus/icons-vue'
import { api } from '@/services/apiProxy'
import { formatImpactPreview } from './formulaImpact'
import { fetchTrialBalanceRows } from '@/services/trialBalanceRows'
import * as P from '@/services/apiPaths'
import type { WpFormulaContext } from '@/components/workpaper/GtCustomWpEditor.vue'
import {
  filterWpBrowserRows, mapRegistryToPickerRows, mapAcnrCellsToPickerRows, mapNoteTreeToPickerRows, noteSectionRef,
} from '@/utils/wpFormulaPicker'
import { useAcnr, type AcnrSheetEntry } from '@/services/acnr/useAcnr'
import { ADDRESS_REGISTRY_FULL_LOAD_LIMIT } from '@/stores/addressRegistry'
import FormulaDebugPanel from './FormulaDebugPanel.vue'
import FormulaCrossCheckBadges from './FormulaCrossCheckBadges.vue'
import FormulaSyntaxHelp from './FormulaSyntaxHelp.vue'
import FormulaExpressionEditor from './FormulaExpressionEditor.vue'
import CustomFunctionManager from './panels/CustomFunctionManager.vue'
import { useFormulaSnippetLibrary } from './composables/useFormulaSnippetLibrary'
import { validate } from '@/composables/formula/formulaSyntaxParser'

const route = useRoute()

/** 自定义函数管理对话框显隐（右栏「自定义函数管理」按钮触发） */
const cfmVisible = ref(false)

interface FormulaItem {
  expression: string
  category: string
  description: string
  target_cell?: string
  _checked?: boolean
}

const props = defineProps<{
  modelValue: boolean
  row: any
  /** 打开时预填（公式管理「建议公式」：该行还没有公式，带入上游公式与分类，确认后才保存）；行已有公式时不用 */
  prefill?: { formula: string; category?: string; description?: string } | null
  sourceRows?: any[]
  applicableStandard?: string
  projectId?: string
  year?: number
  /** 当前底稿编码，供 WP 参数补全；报表编辑场景可不传。 */
  wpCode?: string
  wpContext?: WpFormulaContext
  /** formula-hub-release-blockers R10.1：公式域（默认 report），传给调试面板使其按正确域求值。 */
  scope?: string
  /** P0-2：按行次聚合的校验结果（来自 FormulaManagerDialog 传入） */
  crossCheckByRow?: Record<string, { rules: any[]; has_failure: boolean }>
  /** 保存前影响范围查询地址（如 report:balance_sheet:BS-003） */
  impactAddr?: string
}>()
// ACNR 前端 SDK（acnr-consumer-wiring Req 14.3/14.5, task 18.3）。
// D9（需求 11.1）：按当前项目订阅 SSE 失效（props 优先、其次路由项目）。放 defineProps 之后——
// useAcnr 内部 watch immediate 在 setup 期同步读 props，props 须先初始化（否则 TDZ）。
const acnr = useAcnr(() => props.projectId || (route.params.projectId as string))

const emit = defineEmits<{
  'update:modelValue': [val: boolean]
  'save': [data: { formula: string; category: string; description: string; target_cell?: string }]
  'dirty-change': [dirty: boolean]
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const formulas = ref<FormulaItem[]>([])
const impactText = ref('')

async function loadImpact() {
  impactText.value = ''
  if (!props.modelValue || !props.impactAddr || !props.projectId) return
  try {
    const data: any = await api.get(P.formulaPanels.dependencies(props.projectId), {
      params: { addr_id: props.impactAddr }, _silent: true,
    } as any)
    impactText.value = formatImpactPreview(data)
  } catch {
    impactText.value = '影响范围：依赖查询失败，请人工核对'
  }
}
watch([() => props.modelValue, () => props.impactAddr], () => { void loadImpact() })

/** 增强输入器候选：当前报表行次和底稿编码均从本次弹窗上下文派生。 */
const formulaInputReportRows = computed(() => {
  const seen = new Set<string>()
  const rows: Array<{ row_code: string; row_name?: string }> = []
  for (const source of props.sourceRows || []) {
    const code = String(source?.row_code || '').trim()
    if (!code || seen.has(code)) continue
    seen.add(code)
    rows.push({ row_code: code, row_name: String(source?.row_name || '') })
  }
  return rows
})

const formulaInputWpCodes = computed(() => {
  const candidates = [props.wpCode, props.wpContext?.wpCode, props.row?.wp_code,
    ...(props.sourceRows || []).map((source: any) => source?.wp_code)]
  return [...new Set(candidates.map((code) => String(code || '').trim()).filter(Boolean))]
})

const formulaValidationErrors = computed(() => formulas.value.flatMap((formula) => validate(formula.expression).errors))
const hasFormulaValidationError = computed(() => formulaValidationErrors.value.length > 0)

const initialDraftFingerprint = ref('')
const currentEditFormula = computed(() => {
  try {
    const idx = activeFormulaIdx?.value ?? 0
    if (idx >= 0 && idx < formulas.value.length) return formulas.value[idx]?.expression || ''
  } catch { /* */ }
  return formulas.value[0]?.expression || ''
})

function formulaDraftFingerprint(items: FormulaItem[]): string {
  return JSON.stringify(items.map(({ expression, category, description, target_cell }) => ({
    expression, category, description, target_cell: target_cell || '',
  })))
}

watch(visible, (v) => {
  if (v && props.row) {
    activeFormulaIdx.value = 0
    // 加载 ACNR 数据源一览（项目级动态）
    loadAcnrSources()
    if (props.row.formula) {
      // 多条公式用换行分隔存储，加载时拆分
      const lines = props.row.formula.split('\n').filter((l: string) => l.trim())
      const descs = (props.row.formula_description || '').split('；')
      if (lines.length > 1) {
        formulas.value = lines.map((expr: string, i: number) => ({
          expression: expr.trim(),
          category: props.row.formula_category || 'auto_calc',
          description: descs[i]?.trim() || '',
          target_cell: props.row.target_cell || '',
          _checked: false,
        }))
      } else {
        formulas.value = [{
          expression: props.row.formula,
          category: props.row.formula_category || 'auto_calc',
          description: props.row.formula_description || '',
          target_cell: props.row.target_cell || '',
          _checked: false,
        }]
      }
    } else {
      formulas.value = [{
        expression: props.prefill?.formula || '',
        category: props.prefill?.category || 'auto_calc',
        description: props.prefill?.description || '',
        target_cell: props.row.target_cell || '',
        _checked: false,
      }]
    }
    initialDraftFingerprint.value = formulaDraftFingerprint(formulas.value)
    emit('dirty-change', false)
  } else if (!v) {
    initialDraftFingerprint.value = ''
    emit('dirty-change', false)
  }
})

watch(formulas, (items) => {
  if (!visible.value || !initialDraftFingerprint.value) return
  emit('dirty-change', formulaDraftFingerprint(items) !== initialDraftFingerprint.value)
}, { deep: true })

function addFormula() {
  formulas.value.push({ expression: '', category: 'auto_calc', description: '', _checked: false })
}

const checkedCount = computed(() => formulas.value.filter((f: any) => f._checked).length)

// ── 公式片段库（spec formula-ux-improvement-batch R4）：projectId 为空时 composable 内部不读不写 ──
const snippetLibrary = useFormulaSnippetLibrary(computed(() => props.projectId || (route.params.projectId as string) || ''))

function insertSnippet(expression: string) {
  const idx = activeFormulaIdx.value
  if (idx < 0 || idx >= formulas.value.length) return
  const f = formulas.value[idx]
  f.expression = f.expression ? `${f.expression}${expression}` : expression
}

async function onSnippetCommand(command: any) {
  if (typeof command === 'object' && command?.action === 'insert') {
    const s = snippetLibrary.snippets.value.find((x) => x.id === command.id)
    if (s) insertSnippet(s.expression)
    return
  }
  if (command === 'save') {
    const idx = activeFormulaIdx.value
    const expr = (idx >= 0 ? formulas.value[idx]?.expression : '') || ''
    if (!expr.trim()) {
      ElMessage.info('当前公式为空，无需保存为片段')
      return
    }
    try {
      const { value } = await ElMessageBox.prompt('输入片段名称', '保存公式片段', {
        confirmButtonText: '保存', cancelButtonText: '取消', inputValue: '',
      })
      const name = String(value || '').trim()
      if (!name) return
      const ok = await snippetLibrary.save(name, expr)
      if (ok) ElMessage.success(`片段「${name}」已保存`)
    } catch { /* 取消 */ }
    return
  }
  if (command === 'examples') {
    const examples = [
      { name: '期末-年初变动', expression: "TB('1001','期末余额') - TB('1001','年初余额')" },
      { name: '两个科目合计', expression: "TB('1001','期末余额') + TB('1002','期末余额')" },
      { name: '资产总计勾稽', expression: "ROW('BS-053') = ROW('BS-129')" },
    ]
    let added = 0
    for (const ex of examples) {
      if (snippetLibrary.snippets.value.some((s: any) => s.name === ex.name)) continue
      if (await snippetLibrary.save(ex.name, ex.expression)) added++
    }
    ElMessage.success(added ? `已载入 ${added} 个示例片段` : '示例片段已存在')
    return
  }
  if (command === 'clear') {
    await snippetLibrary.clear()
  }
}

function copyFormula() {
  // 优先复制勾选的公式，无勾选则复制当前选中的
  const checked = formulas.value.filter((f: any) => f._checked)
  if (checked.length > 0) {
    const insertAt = formulas.value.length
    checked.forEach((src: any) => {
      formulas.value.push({
        expression: src.expression,
        category: src.category,
        description: src.description ? src.description + '（副本）' : '',
        target_cell: '',
        _checked: false,
      })
    })
    // 取消原来的勾选
    formulas.value.forEach((f: any) => { f._checked = false })
    activeFormulaIdx.value = insertAt
    return
  }
  const idx = activeFormulaIdx.value
  if (idx < 0 || idx >= formulas.value.length) return
  const src = formulas.value[idx]
  formulas.value.splice(idx + 1, 0, {
    expression: src.expression,
    category: src.category,
    description: src.description ? src.description + '（副本）' : '',
    target_cell: '',
    _checked: false,
  })
  activeFormulaIdx.value = idx + 1
}

function removeFormula(idx: number) {
  formulas.value.splice(idx, 1)
}

// 拖拽排序
const dragIdx = ref(-1)
function onDragStart(idx: number) { dragIdx.value = idx }
function onDrop(idx: number) {
  if (dragIdx.value < 0 || dragIdx.value === idx) return
  const item = formulas.value.splice(dragIdx.value, 1)[0]
  formulas.value.splice(idx, 0, item)
  dragIdx.value = -1
}

// 需要弹窗选择的函数类型
const PICKER_FUNCTIONS = ['TB', 'SUM_TB', 'ROW', 'SUM_ROW', 'NOTE', 'WP', 'REPORT', 'AUX', 'PREV']

/** 编辑器快捷按钮回调：仅承接需要弹窗选源的函数（模板拼接已由共享编辑器组件处理） */
function onEditorQuick(idx: number, fn: string) {
  activeFormulaIdx.value = idx
  if (PICKER_FUNCTIONS.includes(fn)) {
    openPickerForFunction(fn)
  }
}

// 根据函数类型打开对应的数据源选择弹窗
const pickerFnType = ref('')  // 当前选择器对应的函数类型

function openPickerForFunction(fn: string) {
  pickerFnType.value = fn
  if (fn === 'ROW' || fn === 'REPORT' || fn === 'SUM_ROW') {
    showReportTypePicker.value = true
  } else if (fn === 'TB' || fn === 'SUM_TB') {
    openSourceBrowserForTB(fn)
  } else if (fn === 'NOTE') {
    openSourceBrowserForNote()
  } else if (fn === 'WP') {
    openSourceBrowserForWP()
  } else if (fn === 'AUX') {
    openSourceBrowserForTB('AUX')  // 复用试算表选择，生成 AUX 引用
  } else if (fn === 'PREV') {
    openSourceBrowserForTB('PREV')  // 复用试算表选择，生成 PREV 引用
  }
}

// ── 数据源一览跳转 ──
function jumpToSource(type: string, key: string) {
  if (type === 'report') {
    // _code 是短名(BS/IS/CFS...)，需映射为后端 report_type(balance_sheet/income_statement/...)
    const codeToType: Record<string, string> = {
      BS: 'balance_sheet', IS: 'income_statement',
      CFS: 'cash_flow_statement', EQ: 'equity_statement',
      CFSS: 'cash_flow_supplement', IMP: 'impairment_provision',
    }
    const codeToLabel: Record<string, string> = {
      BS: '资产负债表', IS: '利润表',
      CFS: '现金流量表', EQ: '权益变动表',
      CFSS: '现金流附表', IMP: '资产减值准备表',
    }
    const reportType = codeToType[key] || key
    const label = codeToLabel[key] || key
    pickerFnType.value = 'ROW'
    openSourceBrowserForReport(reportType, label)
  } else if (type === 'note') {
    pickerFnType.value = 'NOTE'
    // 直接插入引用：key 是附注章节编号（数据源一览的附注节点只带编号，标题拼出的引用取不到数）
    const idx = activeFormulaIdx.value
    if (key && idx >= 0 && idx < formulas.value.length) {
      const f = formulas.value[idx]
      f.expression += (f.expression ? ' + ' : '') + noteSectionRef(key)
    }
  } else if (type === 'wp') {
    pickerFnType.value = 'WP'
    const idx = activeFormulaIdx.value
    if (idx >= 0 && idx < formulas.value.length) {
      const f = formulas.value[idx]
      f.expression += (f.expression ? ' + ' : '') + `WP('${key}-1','审定数')`
    }
  } else if (type === 'tb') {
    pickerFnType.value = 'TB'
    openSourceBrowserForTB('TB')
  }
}

// ── 报表类型选择弹窗（ROW/REPORT 先选哪张表） ──
const showReportTypePicker = ref(false)
const reportTypeOptions = [
  { type: 'balance_sheet', label: '资产负债表' },
  { type: 'income_statement', label: '利润表' },
  { type: 'cash_flow_statement', label: '现金流量表' },
  { type: 'equity_statement', label: '所有者权益变动表' },
  { type: 'cash_flow_supplement', label: '现金流附表' },
  { type: 'impairment_provision', label: '资产减值准备表' },
]

function onPickReportType(opt: { type: string; label: string }) {
  showReportTypePicker.value = false
  openSourceBrowserForReport(opt.type, opt.label)
}

// ── 报表行次浏览 ──
const sumRowStart = ref('')  // SUM_ROW 起始行

async function openSourceBrowserForReport(reportType: string, label: string) {
  const fn = pickerFnType.value
  sourceBrowserTitle.value = fn === 'SUM_ROW' ? `${label} — 选择起始行` : label
  sourceBrowserSearch.value = ''
  showSourceBrowser.value = true
  sourceBrowserLoading.value = true
  sumRowStart.value = ''
  sourceBrowserRefBuilder.value = (r: any) => {
    if (fn === 'REPORT') return `REPORT('${r.row_code}','期末')`
    if (fn === 'SUM_ROW') return `（点击选择起始行）`
    return `ROW('${r.row_code}')`
  }
  try {
    const standard = props.applicableStandard || 'soe_consolidated'
    const pid = resolveProjectId()
    const resp = await api.get(P.reportConfig.list, {
      params: { report_type: reportType, applicable_standard: standard, ...(pid ? { project_id: pid } : {}) },
      validateStatus: (s: number) => s < 600,
    })
    const rows = resp?.data ?? resp ?? []
    sourceBrowserRows.value = rows.map((r: any) => ({
      ...r,
      _ref: sourceBrowserRefBuilder.value(r),
    }))
  } catch {
    sourceBrowserRows.value = []
  } finally {
    sourceBrowserLoading.value = false
  }
}

// ── 试算表科目浏览 ──
async function openSourceBrowserForTB(fn: string) {
  sourceBrowserTitle.value = '试算表科目'
  sourceBrowserSearch.value = ''
  showSourceBrowser.value = true
  sourceBrowserLoading.value = true
  sourceBrowserRefBuilder.value = (r: any) => {
    const code = r.standard_account_code || r.account_code || r.row_code || ''
    if (fn === 'SUM_TB') return `SUM_TB('${code.substring(0, 2)}','审定数')`
    if (fn === 'AUX') return `AUX('${code}','','期末')`
    if (fn === 'PREV') return `PREV('${code}','期末')`
    return `TB('${code}','期末余额')`
  }
  try {
    const pid = resolveProjectId()
    const yr = resolveYear()
    if (!pid) throw new Error('缺少项目ID')
    const { rows } = await fetchTrialBalanceRows(pid, { year: yr })
    sourceBrowserRows.value = rows.map((r) => ({
      row_code: r.standard_account_code || '',
      row_name: r.account_name || '',
      // 试算表行没有层级字段（原先读不存在的 level 恒 0）：按标准科目码位数缩进（4 位一级、每多 2 位深一级）
      indent_level: Math.max(0, Math.floor((r.standard_account_code.replace(/[^0-9]/g, '').length - 4) / 2)),
      formula: '',
      _ref: sourceBrowserRefBuilder.value(r),
    }))
  } catch {
    sourceBrowserRows.value = []
  } finally {
    sourceBrowserLoading.value = false
  }
}

// ── 附注章节浏览 ──
// 本项目附注目录：GET /api/disclosure-notes/{project_id}/{year}（原写的 /api/projects/{pid}/disclosure-notes/{yr}/tree
// 不存在，恒 404、列表恒空）；引用用章节编号拼（原先拿原始节点上不存在的 row_name / title 拼，得到 NOTE('',…)）。
async function openSourceBrowserForNote() {
  sourceBrowserTitle.value = '附注章节'
  sourceBrowserSearch.value = ''
  showSourceBrowser.value = true
  sourceBrowserLoading.value = true
  sourceBrowserRefBuilder.value = (r: any) => r._ref || noteSectionRef(r.row_code || '')
  try {
    const pid = resolveProjectId()
    if (!pid) throw new Error('缺少项目ID')
    const { getDisclosureNoteTree } = await import('@/services/auditPlatformApi')
    const year = resolveYear()
    if (year == null) {
      ElMessage.info('未设置审计年度，暂无可引用的附注章节')
      return
    }
    const items = await getDisclosureNoteTree(pid, year, { _silent: true } as any)
    sourceBrowserRows.value = mapNoteTreeToPickerRows(Array.isArray(items) ? items : [])
  } catch (e: any) {
    sourceBrowserRows.value = []
    // 附注未生成（404）是正常空态，说明原因而不是给一个空列表
    if ((e?.response?.status ?? e?.status) === 404) ElMessage.info('本项目本年度附注尚未生成，暂无可引用的附注章节')
  } finally {
    sourceBrowserLoading.value = false
  }
}

function resolveProjectId(): string {
  return props.projectId || (route.params.projectId as string) || ''
}

function resolveYear(): number | null {
  return props.year ?? null
}

async function loadWorkingPapersFallback() {
  sourceBrowserTitle.value = '底稿列表'
  sourceBrowserRefBuilder.value = (r: any) => {
    const code = r.wp_code || r.row_code || ''
    return `WP('${code}','审定数')`
  }
  try {
    const pid = resolveProjectId()
    const url = pid ? `/api/projects/${pid}/working-papers` : '/api/working-papers'
    const resp = await api.get(url, { _silent: true, validateStatus: (s: number) => s < 600 } as any)
    const items = (resp as any)?.items ?? (Array.isArray(resp) ? resp : [])
    sourceBrowserRows.value = items.map((r: any) => ({
      row_code: r.wp_code || '',
      row_name: r.wp_name || r.name || '',
      indent_level: 0,
      formula: '',
      _ref: sourceBrowserRefBuilder.value(r),
    }))
    if (!sourceBrowserRows.value.length) {
      ElMessage.info('当前项目暂无已生成的底稿')
    }
  } catch {
    sourceBrowserRows.value = []
  }
}

// ── 底稿浏览（legacy 地址注册表 WP 域，作为 ACNR 回退） ──
async function loadWpFromLegacyRegistry() {
  const pid = resolveProjectId()
  if (!pid) {
    await loadWorkingPapersFallback()
    return
  }
  try {
    const resp = await api.get<{ items?: any[]; total?: number }>('/api/address-registry', {
      params: { project_id: pid, year: resolveYear(), domain: 'wp', limit: ADDRESS_REGISTRY_FULL_LOAD_LIMIT },
    })
    const items = resp?.items ?? (Array.isArray(resp) ? resp : [])
    sourceBrowserRows.value = mapRegistryToPickerRows(items, (e) =>
      sourceBrowserRefBuilder.value({ row_code: e.wp_code, cell: e.cell }),
    )
    if (!sourceBrowserRows.value.length) {
      await loadWorkingPapersFallback()
    }
  } catch {
    await loadWorkingPapersFallback()
  }
}

// ── 底稿单元格浏览（ACNR listCells 优先，空/失败则降级 legacy）──
// acnr-consumer-wiring Req 14.3/14.5：WP 源浏览改用 ACNR listCells，
// pickerRowsSubsetOfRegistry 语义变为 subset-of-ACNR-listCells。
async function openSourceBrowserForWP() {
  sourceBrowserTitle.value = '底稿列表'
  sourceBrowserSearch.value = ''
  showSourceBrowser.value = true
  sourceBrowserLoading.value = true
  sourceBrowserRefBuilder.value = (r: any) =>
    r._ref || `WP('${r.row_code || ''}','审定数')`
  try {
    // 优先从 ACNR catalog 构建底稿列表（sheet 级），带科目名显示
    const sheets = await acnr.listSheets()
    const wpSheets = sheets.filter(
      (s) => s.domain === 'wp' && s.sheet_code !== s.parent_wp_code,
    )
    if (wpSheets.length) {
      sourceBrowserRows.value = wpSheets
        .sort((a, b) => (a.sheet_code || '').localeCompare(b.sheet_code || ''))
        .map((s) => ({
          row_code: s.sheet_code || s.parent_wp_code || '',
          row_name: s.display_label || s.sheet_code || '',
          indent_level: 0,
          formula: '',
          _ref: `WP('${s.parent_wp_code || ''}','${s.sheet_code || ''}','审定数')`,
        }))
      return
    }
    // ACNR 空 → 回退项目底稿列表
    await loadWorkingPapersFallback()
  } catch {
    await loadWorkingPapersFallback()
  } finally {
    sourceBrowserLoading.value = false
  }
}

function onSave() {
  if (hasFormulaValidationError.value) {
    ElMessage.warning(`请先修正公式语法错误：${formulaValidationErrors.value[0]?.message || '公式不合法'}`)
    return
  }
  const validFormulas = formulas.value.filter(f => f.expression.trim())
  if (!validFormulas.length) {
    const first = formulas.value[0]
    emit('save', {
      formula: '',
      category: first?.category || 'auto_calc',
      description: first?.description || '',
      target_cell: first?.target_cell,
    })
  } else if (validFormulas.length === 1) {
    emit('save', {
      formula: validFormulas[0].expression,
      category: validFormulas[0].category,
      description: validFormulas[0].description,
      target_cell: validFormulas[0].target_cell,
    })
  } else {
    emit('save', {
      formula: validFormulas.map(f => f.expression).join('\n'),
      category: validFormulas[0].category,
      description: validFormulas.map(f => f.description || f.expression.substring(0, 30)).join('；'),
      target_cell: validFormulas[0].target_cell,
    })
  }
  // 保存结果由父组件确认；父组件只在服务端成功后关闭，403/409 时保留草稿。
}

// ── 数据源一览折叠状态 ──
const refGroupOpen = ref<Record<string, boolean>>({ report: false, note: false, wp: false, tb: false })
function toggleRefGroup(key: string) {
  refGroupOpen.value[key] = !refGroupOpen.value[key]
}

// ── 数据源一览树形数据（与公式管理中心左侧树同结构） ──
// useAcnr / AcnrSheetEntry 已在文件顶部统一 import（此处勿重复，否则 TS2300 重复标识符）。
import { wpCodeNaturalCompare, sortSheetsForGroup, groupHeaderLabel } from '@/services/acnr/sheetDisplayName'

const acnrSourceSheets = shallowRef<AcnrSheetEntry[]>([])
const acnrSourceLoaded = ref(false)
const noteSourceChildren = ref<any[]>([])
/** 本项目附注目录请求已结束（成功 / 未生成 / 失败）：附注节点据此显示「尚未生成」而不是一直「加载中…」 */
const noteSourceLoaded = ref(false)

async function loadAcnrSources() {
  if (acnrSourceLoaded.value) return
  try {
    const acnr = useAcnr(() => props.projectId || (route.params.projectId as string))
    acnrSourceSheets.value = await acnr.listSheets()
    acnrSourceLoaded.value = true
  } catch { /* 降级用静态 */ }
  // 加载项目实际附注章节（带编号）
  try {
    const pid = props.projectId || resolveProjectId()
    const yr = props.year || resolveYear()
    if (pid && yr) {
      const { getDisclosureNoteTree } = await import('@/services/auditPlatformApi')
      // 附注未生成（404）是正常空态：静默（原先每次打开都弹「附注数据不存在」）
      const notes = await getDisclosureNoteTree(pid, Number(yr), { _silent: true } as any)
      if (Array.isArray(notes) && notes.length) {
        noteSourceChildren.value = buildNoteSourceTree(notes)
      }
    }
  } catch (e: any) {
    if ((e?.response?.status ?? e?.status) !== 404) ElMessage.warning('本项目附注目录加载失败')
  } finally {
    noteSourceLoaded.value = true
  }
}

/** 从项目附注章节数据构建按大章分组的树（带编号如「五、1 货币资金」） */
function buildNoteSourceTree(notes: any[]): any[] {
  const chapterMap: Record<string, { label: string; children: any[] }> = {}
  const chapterOrder = ['一', '二', '三', '四', '五', '六', '七', '八', '九', '十']
  const chapterLabels: Record<string, string> = {
    '一': '一、公司概况', '二': '二、编制基础', '三': '三、重要会计政策',
    '四': '四、税项', '五': '五、报表科目注释', '六': '六、其他重要事项',
    '七': '七、关联方', '八': '八、附注（国企版）', '九': '九、补充资料',
    '十': '十、其他',
  }
  for (const sec of notes) {
    const title = sec.section_title || sec.title || sec.note_section || ''
    const sectionId = (sec.note_section || '').trim()
    // 点击叶子插入 NOTE 引用，第一参必须是章节编号；没有编号的节点拼不出能取到数的引用，不列出
    if (!sectionId) continue
    const chapterMatch = sectionId.match(/^([一二三四五六七八九十]+)/)
    const chapter = chapterMatch ? chapterMatch[1] : '其他'
    if (!chapterMap[chapter]) {
      chapterMap[chapter] = { label: chapterLabels[chapter] || `${chapter}、其他`, children: [] }
    }
    // 显示「五、1 货币资金」格式
    const displayLabel = sectionId && title ? `${sectionId} ${title}` : title || sectionId
    chapterMap[chapter].children.push({
      key: `n_${sectionId.replace(/[、，。\s]/g, '_')}`,
      label: displayLabel.length > 24 ? displayLabel.slice(0, 24) + '…' : displayLabel,
      icon: '',
      _type: 'note',
      _code: sectionId,
    })
  }
  const result: any[] = []
  for (const ch of chapterOrder) {
    if (chapterMap[ch]) {
      result.push({
        key: `n_ch_${ch}`,
        label: chapterMap[ch].label,
        icon: '',
        children: chapterMap[ch].children,
      })
    }
  }
  if (chapterMap['其他']?.children.length) {
    result.push({ key: 'n_ch_other', label: '其他', icon: '', children: chapterMap['其他'].children })
  }
  return result
}

// WP 域循环中文标签：与程序裁剪页页签同一来源（原先各写一份，公式管理写成「G 生产循环 / J 投资循环 / L 人力循环」）

/** 构建与公式管理中心左侧一致的五域树 */
const sourceTreeData = computed(() => {
  const tree: any[] = []

  // 1. 试算平衡表域（对齐公式管理中心）
  tree.push({
    key: 'trial_balance', label: '试算平衡表', icon: '', children: [
      { key: 'tb_detail', label: '科目明细', icon: '', _type: 'tb', _code: 'detail' },
      { key: 'tb_summary', label: '试算平衡表', icon: '', _type: 'tb', _code: 'summary' },
    ],
  })

  // 2. 报表域
  tree.push({
    key: 'report', label: '报表', icon: '', _leafCount: 6, children: [
      { key: 'r_bs', label: '资产负债表', icon: '', _type: 'report', _code: 'BS' },
      { key: 'r_is', label: '利润表', icon: '', _type: 'report', _code: 'IS' },
      { key: 'r_cfs', label: '现金流量表', icon: '', _type: 'report', _code: 'CFS' },
      { key: 'r_eq', label: '权益变动表', icon: '', _type: 'report', _code: 'EQ' },
      { key: 'r_cfss', label: '现金流附表', icon: '', _type: 'report', _code: 'CFSS' },
      { key: 'r_imp', label: '资产减值准备表', icon: '', _type: 'report', _code: 'IMP' },
    ],
  })

  // 3. 附注域（从项目实际附注章节加载，带编号如「五、1 货币资金」）
  // 原先拿不到本项目附注时降级到 ACNR 的附注条目，用条目名（标题）拼 NOTE 第一参 —— 取不到数；而且 ACNR 目录
  // 实际没有附注域条目，降级结果恒为「加载中…」，附注未生成时也一直这样显示。现在如实显示空态。
  if (noteSourceChildren.value.length) {
    tree.push({ key: 'note', label: '附注', icon: '', _leafCount: noteSourceChildren.value.reduce((n, ch) => n + (ch.children?.length || 0), 0), children: noteSourceChildren.value })
  } else {
    const placeholder = noteSourceLoaded.value
      ? { key: 'n_empty', label: '本项目本年度附注尚未生成', icon: '' }
      : { key: 'n_loading', label: '加载中…', icon: '' }
    tree.push({ key: 'note', label: '附注', icon: '', _leafCount: 0, children: [placeholder] })
  }

  // 4. 底稿域（按 cycle → parent → sheet 三级，与公式管理中心一致）
  const wpSheets = acnrSourceSheets.value.filter(s => s.domain === 'wp')
  if (wpSheets.length) {
    const byCycle = new Map<string, AcnrSheetEntry[]>()
    for (const s of wpSheets) {
      const c = s.cycle || s.parent_wp_code?.charAt(0) || '?'
      if (!byCycle.has(c)) byCycle.set(c, [])
      byCycle.get(c)!.push(s)
    }
    const cycleNodes: any[] = []
    let totalLeaves = 0
    for (const [cycle, cycleSheets] of [...byCycle.entries()].sort((a, b) => wpCodeNaturalCompare(a[0], b[0]))) {
      // 按 parent 分组
      const byParent = new Map<string, AcnrSheetEntry[]>()
      for (const s of cycleSheets) {
        const p = s.parent_wp_code
        if (!byParent.has(p)) byParent.set(p, [])
        byParent.get(p)!.push(s)
      }
      const parentNodes = [...byParent.entries()]
        .sort((a, b) => wpCodeNaturalCompare(a[0], b[0]))
        .map(([parentCode, parentSheets]) => {
          const children = sortSheetsForGroup(parentSheets).map(({ entry, label }) => {
            totalLeaves++
            return {
              key: `wp_${entry.sheet_code?.replace(/-/g, '_')?.toLowerCase() || entry.addr_id}`,
              label,
              icon: '',
              _type: 'wp',
              _code: parentCode,
              _sheetCode: entry.sheet_code || '',
            }
          })
          return {
            key: `wp_p_${parentCode.toLowerCase()}`,
            label: groupHeaderLabel(parentCode, parentSheets),
            icon: '',
            children,
          }
        })
      cycleNodes.push({
        key: `wp_c_${cycle.toLowerCase()}`,
        label: cycleLabel(cycle.toUpperCase()),
        icon: '',
        children: parentNodes,
      })
    }
    tree.push({ key: 'wp', label: '底稿', _leafCount: totalLeaves, children: cycleNodes })
  } else {
    tree.push({ key: 'wp', label: '底稿', _leafCount: 0, children: [{ key: 'wp_loading', label: '加载中…', icon: '' }] })
  }

  // 5. 合并报表
  tree.push({
    key: 'consol_report', label: '合并报表', icon: '', children: [
      { key: 'consol_report_bs', label: '合并资产负债表', icon: '', _type: 'consol_report', _code: 'BS' },
      { key: 'consol_report_is', label: '合并利润表', icon: '', _type: 'consol_report', _code: 'IS' },
    ],
  })

  // 6. 合并工作底稿
  tree.push({
    key: 'consolidation', label: '合并工作底稿', icon: '', children: [
      { key: 'consol_info', label: '基本信息表', icon: '', _type: 'consol', _code: 'info' },
      { key: 'consol_cost', label: '投资明细-成本法和公允值', icon: '', _type: 'consol', _code: 'cost' },
      { key: 'consol_equity_inv', label: '投资明细-权益法', icon: '', _type: 'consol', _code: 'equity_inv' },
      { key: 'consol_net_asset', label: '净资产表', icon: '', _type: 'consol', _code: 'net_asset' },
      { key: 'consol_equity_sim', label: '模拟权益法', icon: '', _type: 'consol', _code: 'equity_sim' },
      { key: 'consol_elimination', label: '合并抵消分录', icon: '', _type: 'consol', _code: 'elimination' },
      { key: 'consol_capital', label: '资本公积变动', icon: '', _type: 'consol', _code: 'capital' },
    ],
  })

  // 7. 去同年报
  tree.push({
    key: 'cross_check', label: '去同年报', icon: '', children: [
      { key: 'cross_report_note', label: '报表 ↔ 附注', _type: 'cross_check', _code: 'report_note' },
      { key: 'cross_report_wp', label: '报表 ↔ 底稿', _type: 'cross_check', _code: 'report_wp' },
      { key: 'cross_note_wp', label: '附注 ↔ 底稿', _type: 'cross_check', _code: 'note_wp' },
    ],
  })

  // 8. 数据质量超期！
  tree.push({
    key: 'data_quality', label: '数据质量超期！', icon: '', children: [
      { key: 'dq_l1', label: 'L1 基础格式校验', _type: 'data_quality', _code: 'l1' },
      { key: 'dq_l2', label: 'L2 逻辑一致性', _type: 'data_quality', _code: 'l2' },
      { key: 'dq_l3', label: 'L3 跨表核对', _type: 'data_quality', _code: 'l3' },
    ],
  })

  return tree
})

/** 点击数据源树叶子节点 → 插入对应公式引用 */
function onSourceNodeClick(data: any) {
  if (data.children?.length) return // 非叶子节点不处理
  const type = data._type
  if (type) {
    jumpToSource(type, data._code || data.key)
  }
}

// (旧数据源列表已移除，改用 sourceTreeData computed + el-tree 渲染)

// ── 源表浏览弹窗 ──
const activeFormulaIdx = ref(0)
const showSourceBrowser = ref(false)
const sourceBrowserTitle = ref('')
const sourceBrowserRows = ref<any[]>([])
const sourceBrowserLoading = ref(false)
const sourceBrowserSearch = ref('')
const sourceBrowserRefBuilder = ref<(r: any) => string>(() => '')

const filteredBrowserRows = computed(() =>
  filterWpBrowserRows(sourceBrowserRows.value, sourceBrowserSearch.value),
)

function onBrowserRowClick(row: any) {
  const idx = activeFormulaIdx.value
  if (idx < 0 || idx >= formulas.value.length) return
  const f = formulas.value[idx]

  // SUM_ROW 需要选两次（起始行 + 结束行）
  if (pickerFnType.value === 'SUM_ROW') {
    if (!sumRowStart.value) {
      // 第一次点击：记录起始行，提示选结束行
      sumRowStart.value = row.row_code
      sourceBrowserTitle.value = sourceBrowserTitle.value.replace('选择起始行', `起始 ${row.row_code}，再选结束行`)
      // 更新引用列显示
      sourceBrowserRows.value = sourceBrowserRows.value.map((r: any) => ({
        ...r,
        _ref: `SUM_ROW('${sumRowStart.value}','${r.row_code}')`,
      }))
      return
    } else {
      // 第二次点击：生成完整公式
      const ref = `SUM_ROW('${sumRowStart.value}','${row.row_code}')`
      f.expression += (f.expression ? ' + ' : '') + ref
      sumRowStart.value = ''
      showSourceBrowser.value = false
      return
    }
  }

  f.expression += (f.expression ? ' + ' : '') + row._ref
  showSourceBrowser.value = false
}

// ── 目标单元格定位弹窗 ──
const showTargetPicker = ref(false)
const targetPickerTitle = ref('')
const targetPickerHeaders = ref<string[]>([])
const targetPickerRows = ref<any[][]>([])
const targetPickerLoading = ref(false)
const targetSelectedCell = ref('')
const targetSelectedLabel = ref('')
const targetFormulaIdx = ref(0)
const targetPickerRawRows = ref<any[]>([])
const targetPickerMode = ref<'wp' | 'report'>('report')

function handleWpTargetRowClick(row: unknown) {
  const cells = row as unknown[]
  const idx = targetPickerRows.value.findIndex((r) => r[0] === cells[0])
  if (idx >= 0) onTargetCellClick(idx, 0, null)
}

function openTargetPicker(idx: number) {
  targetFormulaIdx.value = idx
  const r = props.row
  if (r?.row_code && !r.row_code.startsWith('CUSTOM')) {
    const f = formulas.value[idx]
    f.target_cell = `${r.row_code} ${r.row_name}`
    return
  }
  if (props.wpContext?.cells?.length) {
    targetPickerTitle.value = '选择公式写入的目标单元格'
    targetSelectedCell.value = ''
    targetSelectedLabel.value = ''
    loadWpCellTargetRows()
    return
  }
  targetPickerTitle.value = '选择公式写入的目标行'
  targetSelectedCell.value = ''
  targetSelectedLabel.value = ''
  loadTargetRows()
}

function loadWpCellTargetRows() {
  targetPickerMode.value = 'wp'
  showTargetPicker.value = true
  targetPickerLoading.value = false
  const ctx = props.wpContext!
  targetPickerHeaders.value = ['单元格', '说明']
  targetPickerRows.value = ctx.cells.map((c) => [c.cell, c.label])
  targetPickerRawRows.value = ctx.cells.map((c) => ({
    row_code: c.cell,
    row_name: c.label,
    sheet_name: ctx.sheetName,
  }))
}

async function loadTargetRows() {
  targetPickerMode.value = 'report'
  showTargetPicker.value = true
  targetPickerLoading.value = true
  try {
    const standard = props.applicableStandard || 'soe_consolidated'
    const resp = await api.get(P.reportConfig.list, {
      params: { report_type: 'balance_sheet', applicable_standard: standard },
      validateStatus: (s: number) => s < 600,
    })
    const rows = resp?.data ?? resp ?? []
    targetPickerHeaders.value = ['行次', '项目名称', '期末金额', '期初金额']
    targetPickerRows.value = rows.map((r: any) => [
      r.row_code || '',
      r.row_name || '',
      '',  // 期末金额列（可点击选择）
      '',  // 期初金额列（可点击选择）
    ])
    targetPickerRawRows.value = rows
  } catch {
    targetPickerHeaders.value = []
    targetPickerRows.value = []
  } finally {
    targetPickerLoading.value = false
  }
}

const periodLabels: Record<number, string> = { 2: '期末', 3: '期初' }

function onTargetCellClick(ri: number, ci: number, _cell: any) {
  if (props.wpContext?.cells?.length) {
    const raw = targetPickerRawRows.value[ri]
    if (!raw) return
    targetSelectedCell.value = raw.row_code || ''
    targetSelectedLabel.value = `${raw.row_code} ${raw.row_name || ''}`.trim()
    return
  }
  if (ci < 2) return
  targetSelectedCell.value = `R${ri}C${ci}`
  const raw = targetPickerRawRows.value[ri]
  const period = periodLabels[ci] || '期末'
  if (raw) {
    targetSelectedLabel.value = `${raw.row_code || ''} ${raw.row_name || ''} · ${period}`
  } else {
    targetSelectedLabel.value = `第${ri + 1}行 · ${period}`
  }
}

function confirmTargetCell() {
  const idx = targetFormulaIdx.value
  if (idx >= 0 && idx < formulas.value.length && targetSelectedLabel.value) {
    formulas.value[idx].target_cell = targetSelectedLabel.value
  }
  showTargetPicker.value = false
}

</script>

<style scoped>
.gt-fe-container {
  --gt-font-size-xs: 13px;
  display: flex;
  gap: 12px;
  height: calc(100vh - 200px);
  min-height: 400px;
  font-size: 13px;
}
.gt-fe-formulas {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
}
.gt-fe-sources {
  width: 280px;
  flex-shrink: 0;
  border-left: 1px solid var(--gt-color-border-purple);
  border-right: 1px solid var(--gt-color-border-purple);
  padding: 0 12px;
  overflow-y: auto;
  font-size: 13px;
}
.gt-fe-source-tree {
  font-size: 13px;
}
.gt-fe-source-tree :deep(.el-tree-node__content) {
  height: 26px;
  font-size: 13px;
}
.gt-fe-source-tree :deep(.el-tree-node__label) {
  font-size: 13px;
}
.gt-fe-help {
  width: 280px;
  flex-shrink: 0;
  padding-left: 4px;
  overflow-y: auto;
  max-height: 100%;
}
.gt-fe-ref-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.gt-fe-ref-group-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: var(--gt-font-size-xs);
  font-weight: 600;
  color: var(--gt-color-text-regular);
  padding: 6px 8px;
  border-radius: 4px;
  cursor: pointer;
  user-select: none;
  transition: background 0.12s;
}
.gt-fe-ref-group-title:hover {
  background: var(--gt-color-primary-bg);
}
.gt-fe-ref-count {
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-text-tertiary);
  background: var(--gt-color-primary-bg);
  padding: 1px 6px;
  border-radius: 8px;
}
.gt-fe-ref-list {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.gt-fe-ref-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--gt-font-size-xs);
  padding: 4px 8px;
  border-radius: 4px;
  cursor: pointer;
  color: var(--gt-color-text-regular);
  transition: all 0.12s;
}
.gt-fe-ref-row:hover {
  background: var(--gt-color-primary-bg);
  color: var(--gt-color-primary);
}
.gt-fe-ref-code {
  display: inline-block;
  min-width: 32px;
  font-size: var(--gt-font-size-xs);
  font-weight: 700;
  color: var(--gt-color-primary);
  background: var(--gt-color-primary-bg);
  padding: 1px 5px;
  border-radius: 3px;
  text-align: center;
  font-family: 'Cascadia Code', 'Fira Code', monospace;
}
.gt-fe-section-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: var(--gt-font-size-sm);
  font-weight: 600;
  color: var(--gt-color-text-primary);
  margin-bottom: 10px;
}
.gt-fe-formula-item {
  border: 1px solid var(--gt-color-border-purple);
  border-radius: 6px;
  padding: 6px 8px;
  margin-bottom: 6px;
  background: var(--gt-color-primary-bg);
  cursor: pointer;
  transition: border-color 0.15s;
}
.gt-fe-formula-active {
  border-color: var(--gt-color-primary);
  box-shadow: 0 0 0 1px rgba(75, 45, 119, 0.1);
}
.gt-fe-drag-handle {
  cursor: grab;
  color: var(--gt-color-text-placeholder);
  font-size: var(--gt-font-size-sm);
  user-select: none;
  padding: 0 2px;
}
.gt-fe-drag-handle:hover { color: var(--gt-color-text-tertiary); }
.gt-fe-formula-header {
  display: flex;
  gap: 4px;
  align-items: center;
  margin-bottom: 4px;
  font-size: var(--gt-font-size-xs);
}
.gt-fe-formula-input {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.gt-fe-help-content {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.gt-fe-help-item {
  font-size: var(--gt-font-size-xs);
  line-height: 1.5;
}
.gt-fe-help-item code {
  display: inline-block;
  background: var(--gt-color-primary-bg);
  padding: 1px 6px;
  border-radius: 4px;
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-primary);
  margin-bottom: 2px;
}
.gt-fe-help-item span {
  display: block;
  color: var(--gt-color-text-secondary);
  font-size: var(--gt-font-size-xs);
}
.gt-fe-help-group {
  font-size: var(--gt-font-size-xs);
  font-weight: 600;
  color: var(--gt-color-text-regular);
  margin-top: 8px;
  margin-bottom: 4px;
  padding-bottom: 2px;
  border-bottom: 1px solid var(--gt-color-border-purple);
}
.gt-fe-help-tip {
  font-size: var(--gt-font-size-xs);
  color: var(--gt-color-primary);
  background: var(--gt-color-primary-bg);
  border: 1px solid var(--gt-color-border-purple-light);
  border-radius: 6px;
  padding: 6px 10px;
  margin-bottom: 8px;
  line-height: 1.6;
}
.gt-fe-help-link {
  cursor: pointer;
}
.gt-fe-help-link:hover {
  background: var(--gt-color-primary-lighter) !important;
}
.gt-fe-link {
  color: var(--gt-color-primary);
  cursor: pointer;
  text-decoration: none;
  font-size: var(--gt-font-size-xs);
}
.gt-fe-link:hover {
  text-decoration: underline;
}
.gt-fe-report-type-item {
  padding: 10px 16px;
  border: 1px solid var(--gt-color-border-purple);
  border-radius: 8px;
  cursor: pointer;
  font-size: var(--gt-font-size-sm);
  transition: all 0.15s;
}
.gt-fe-report-type-item:hover {
  background: var(--gt-color-primary-bg);
  border-color: var(--gt-color-primary);
  transform: translateX(4px);
}
.gt-fe-target-bar {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 0;
  margin-bottom: 4px;
}
.gt-fe-target-cell {
  cursor: pointer;
  transition: background 0.1s;
}
.gt-fe-target-cell:hover {
  background: var(--gt-color-primary-bg);
}
.gt-fe-target-cell-selected {
  background: var(--gt-color-primary-bg, #f4f0fa) !important;
  outline: 1.5px solid var(--gt-color-primary, #4b2d77);
  outline-offset: -1.5px;
}
</style>
