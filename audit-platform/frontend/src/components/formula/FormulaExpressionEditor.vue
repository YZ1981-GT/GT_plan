<!--
  公式表达式编辑器（spec formula-ux-improvement-batch R2 / D2 共享内核）。

  从 FormulaEditDialog 的「公式输入区」抽出：FormulaInput + 快捷按钮组（取数/比较/函数/审计）
  + 可选 FormulaSyntaxHelp。宿主通过 onQuickInsert 回调承接需要弹窗选源的函数（TB/ROW/…），
  其余按钮由本组件直接拼模板插入表达式；showQuickButtons=false 时只剩输入框（GtFormulaEditDialog 等）。
-->
<template>
  <div class="gt-fee-wrap">
    <FormulaInput
      ref="inputEl"
      :model-value="modelValue"
      :project-id="projectId"
      :report-rows="reportRows"
      :wp-codes="wpCodes"
      :year="year ?? undefined"
      :placeholder="placeholder"
      @update:model-value="(v: string) => emit('update:modelValue', v)"
    />
    <template v-if="showQuickButtons && !compact">
      <div v-if="hasGroup('fetch')" class="gt-fe-quick-btns">
        <span class="gt-fe-btn-label">取数:</span>
        <el-button size="small" title="从试算表取某科目金额，如 TB('1001','期末余额')" @click="onQuick('TB', 'fetch')">TB</el-button>
        <el-button size="small" title="引用同报表某一行金额，如 ROW('BS-002')" @click="onQuick('ROW', 'fetch')">ROW</el-button>
        <el-button size="small" title="连续行范围求和，如 SUM_ROW('BS-002','BS-010')" @click="onQuick('SUM_ROW', 'fetch')">SUM_ROW</el-button>
        <el-button size="small" title="按科目前缀汇总，如 SUM_TB('10','审定数') 汇总10开头科目" @click="onQuick('SUM_TB', 'fetch')">SUM_TB</el-button>
        <el-button size="small" title="引用附注表格数据（第一参是附注章节编号），如 NOTE('五、1','合计','期末')" @click="onQuick('NOTE', 'fetch')">NOTE</el-button>
        <el-button size="small" title="引用底稿审定表数据，如 WP('E1-1','审定数')" @click="onQuick('WP', 'fetch')">WP</el-button>
        <el-button size="small" title="跨表引用其他报表行金额，如 REPORT('BS-002','期末')" @click="onQuick('REPORT', 'fetch')">REPORT</el-button>
        <el-button size="small" title="从辅助余额表按维度取数，如 AUX('1122','客户A','期末')" @click="onQuick('AUX', 'fetch')">AUX</el-button>
        <el-button size="small" title="取上年同期数据，如 PREV('BS-002','期末') 取上年期末" @click="onQuick('PREV', 'fetch')">PREV</el-button>
        <el-button size="small" title="取调整分录净额，如 ADJ('6001','aje_net') 取审计调整净额" @click="onQuick('ADJ', 'fetch')">ADJ</el-button>
      </div>
      <div v-if="hasGroup('compare')" class="gt-fe-quick-btns">
        <span class="gt-fe-btn-label">比较:</span>
        <el-button size="small" title="等于：左侧值应等于右侧值" @click="onQuick('EQ', 'compare')">=</el-button>
        <el-button size="small" title="不等于：左侧值不应等于右侧值" @click="onQuick('NEQ', 'compare')">≠</el-button>
        <el-button size="small" title="大于" @click="onQuick('GT', 'compare')">&gt;</el-button>
        <el-button size="small" title="大于等于" @click="onQuick('GTE', 'compare')">&ge;</el-button>
        <el-button size="small" title="小于" @click="onQuick('LT', 'compare')">&lt;</el-button>
        <el-button size="small" title="小于等于" @click="onQuick('LTE', 'compare')">&le;</el-button>
      </div>
      <div v-if="hasGroup('function')" class="gt-fe-quick-btns">
        <span class="gt-fe-btn-label">函数:</span>
        <el-button size="small" title="条件判断：IF(条件, 真值, 假值)，条件成立返回真值否则假值" @click="onQuick('IF', 'function')">IF</el-button>
        <el-button size="small" title="取绝对值：ABS(值)，用于差异金额取绝对值比较" @click="onQuick('ABS', 'function')">ABS</el-button>
        <el-button size="small" title="四舍五入：ROUND(值, 小数位)，允许尾差场景" @click="onQuick('ROUND', 'function')">ROUND</el-button>
        <el-button size="small" title="最大值：MAX(值1, 值2)，取两个值中较大的" @click="onQuick('MAX', 'function')">MAX</el-button>
        <el-button size="small" title="最小值：MIN(值1, 值2)，取两个值中较小的" @click="onQuick('MIN', 'function')">MIN</el-button>
      </div>
      <div v-if="hasGroup('audit')" class="gt-fe-quick-btns">
        <span class="gt-fe-btn-label">审计:</span>
        <el-button size="small" title="非空检查：该行不能为空值" @click="onQuick('NOT_EMPTY', 'audit')">非空</el-button>
        <el-button size="small" title="非零检查：该行金额不能为零" @click="onQuick('NOT_ZERO', 'audit')">非零</el-button>
        <el-button size="small" title="变动率检查：CHANGE_RATE('行次') < 阈值，超过阈值需说明" @click="onQuick('CHANGE_RATE', 'audit')">变动率</el-button>
        <el-button size="small" title="区间判断：BETWEEN(值, 下限, 上限)，值应在区间内" @click="onQuick('BETWEEN', 'audit')">区间</el-button>
        <el-button size="small" title="变动超阈值必须填写原因：REQUIRE_REASON('行次', 0.3)" @click="onQuick('REQUIRE_REASON', 'audit')">必填原因</el-button>
        <el-button size="small" title="差异容差：TOLERANCE(值1, 值2, 容差)，差异在容差内视为一致（如允许1元尾差）" @click="onQuick('TOLERANCE', 'audit')">容差</el-button>
        <el-button size="small" title="同比增长率：YOY_RATE('行次')，(本期-上期)/上期" @click="onQuick('YOY_RATE', 'audit')">同比</el-button>
        <el-button size="small" title="占比计算：RATIO(分子行, 分母行)，计算某项占总额比例" @click="onQuick('RATIO', 'audit')">占比</el-button>
      </div>
    </template>
    <FormulaSyntaxHelp v-if="showSyntaxHelp && !compact" />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import FormulaInput from './FormulaInput.vue'
import FormulaSyntaxHelp from './FormulaSyntaxHelp.vue'

defineOptions({ name: 'FormulaExpressionEditor' })

const props = withDefaults(defineProps<{
  modelValue: string
  projectId?: string
  year?: number | null
  reportRows?: any[]
  wpCodes?: string[]
  scope?: string
  placeholder?: string
  showQuickButtons?: boolean
  /** 紧凑模式：表格单元格内使用（NoteFormulaDialog 等）——只留输入框（语法高亮 + 补全 + 校验），
   *  隐藏快捷按钮组与语法帮助；引用选择等能力由宿主的「引用」按钮承接。 */
  compact?: boolean
  /** 可选裁剪按钮组；缺省显示全部四组 */
  quickButtonGroups?: string[]
  /** 语法帮助面板（FormulaEditDialog 主布局已有常驻帮助时传 false） */
  showSyntaxHelp?: boolean
}>(), {
  projectId: '',
  year: null,
  reportRows: () => [],
  wpCodes: () => [],
  scope: 'report',
  placeholder: "输入公式，如 TB('1001','期末余额') 或 ROW('BS-001')+ROW('BS-002')",
  showQuickButtons: true,
  compact: false,
  quickButtonGroups: undefined,
  showSyntaxHelp: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  /** 快捷按钮点击：fn 是按钮标识，group 是所属组；宿主承接弹窗选源或自行拼接 */
  quick: [fn: string, group: string]
}>()

// 需要弹窗选数据源的函数（原 FormulaEditDialog PICKER_FUNCTIONS；ADJ 无选择器直接插模板）
const PICKER_FUNCTIONS = ['TB', 'SUM_TB', 'ROW', 'SUM_ROW', 'NOTE', 'WP', 'REPORT', 'AUX', 'PREV']

const TEMPLATES: Record<string, string> = {
  'EQ': " = ",
  'NEQ': " != ",
  'GT': " > ",
  'GTE': " >= ",
  'LT': " < ",
  'LTE': " <= ",
  'IF': "IF(条件, 真值, 假值)",
  'ABS': "ABS()",
  'ROUND': "ROUND(, 2)",
  'MAX': "MAX(, )",
  'MIN': "MIN(, )",
  'BETWEEN': "BETWEEN(, 下限, 上限)",
  'NOT_EMPTY': "NOT_EMPTY('')",
  'NOT_ZERO': "NOT_ZERO('')",
  'CHANGE_RATE': "CHANGE_RATE('') < 0.5",
  'REQUIRE_REASON': "REQUIRE_REASON('', 0.3)",
  'TOLERANCE': "TOLERANCE(, , 1)",
  'YOY_RATE': "YOY_RATE('')",
  'RATIO': "RATIO('', '')",
  'ADJ': "ADJ('','aje_net')",
}
const COMPARE_FNS = ['EQ', 'NEQ', 'GT', 'GTE', 'LT', 'LTE']

function onQuick(fn: string, group: string) {
  // 弹窗选源类按钮：完全交给宿主（FormulaEditDialog 的 openPickerForFunction）
  if (PICKER_FUNCTIONS.includes(fn)) {
    emit('quick', fn, group)
    return
  }
  const tpl = TEMPLATES[fn] || fn + '()'
  const cur = props.modelValue || ''
  const next = COMPARE_FNS.includes(fn) ? cur + tpl : cur + (cur ? ' + ' : '') + tpl
  emit('update:modelValue', next)
  emit('quick', fn, group)
}

function hasGroup(group: string): boolean {
  if (props.quickButtonGroups == null) return true
  return props.quickButtonGroups.includes(group)
}

// 暴露 FormulaInput 的 focus 供宿主调用
const inputEl = ref<InstanceType<typeof FormulaInput>>()
defineExpose({ focus: () => inputEl.value?.focus() })
</script>

<style scoped>
.gt-fee-wrap {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.gt-fe-quick-btns {
  display: flex;
  gap: 3px;
  flex-wrap: wrap;
  align-items: center;
  margin-top: 3px;
}
.gt-fe-quick-btns .el-button {
  font-size: var(--gt-font-size-xs);
  padding: 2px 6px;
  font-family: 'Cascadia Code', 'Fira Code', monospace;
  height: 22px;
  line-height: 1;
}
.gt-fe-btn-label {
  font-size: 9px /* allow-px: special */;
  color: var(--gt-color-text-tertiary);
  margin-right: 2px;
  white-space: nowrap;
  min-width: 28px;
}
</style>