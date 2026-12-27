<script setup lang="ts">
/**
 * J2TabAdjudication — J2-1 长期应付职工薪酬/设定受益计划净资产审定表（专项组件）
 *
 * 对齐源模板「审定表J2-1」全结构：
 *  ① 主审定表（设定受益计划/其中离职后福利·其他长期/辞退福利/减一年内/合计）
 *  ② 未终止设定受益福利期后支付账龄分析
 *  ③ (1) 设定受益计划情况（DBO 现值六要素分解 + 计划资产公允价值 + 净负债）
 *  ④ (2) 计划资产公允价值构成
 *  ⑤ (3) 精算假设（折现率/死亡率/工资增长率/离职率）
 *  ⑥ (4) 敏感性分析
 *  ⑦ 试算平衡表勾稽 + 审计说明 + 审计结论
 *
 * 未审数默认从 TB(2705) seed；各区块 JSON 持久化到 checklist_responses.remark。
 * Spec: .kiro/specs/j2-defined-benefit-plan/
 */
import { ref, reactive, computed, inject, onMounted, watch } from 'vue'
import { useEntrySyncReadiness } from '../sync/useEntrySyncReadiness'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Download } from '@element-plus/icons-vue'
import type { GenerateWorkpaperAiText } from '../composables/useWorkpaperScaffold'
import GtIndexChip from '../GtIndexChip.vue'
import AdjudicationBringInDialog from '@/components/adjustment/AdjudicationBringInDialog.vue'
import { useAdjudicationBringIn } from '../composables/useAdjudicationBringIn'
import { useAuditContext } from '@/composables/useAuditContext'
import WpFourTableSourcePanel from '../shared/WpFourTableSourcePanel.vue'
import WpAmountInput from '../shared/WpAmountInput.vue'
import type { TbSourceCodes } from '../composables/shared/tbSourceCodes'
import { j2AccountCode, j2GrossQueryCodes } from '../composables/jAccountScope'
import { roundCents } from '@/utils/decimal'

interface RespItem { item_id: string; conclusion: string | null; remark: string | null }

const props = defineProps<{
  wpId: string
  projectId: string
  htmlData?: Record<string, unknown> | null
  allResponses?: Map<string, RespItem>
  isReadonly?: boolean
  saveImmediate?: (items: RespItem[]) => Promise<void> | void
}>()

const isReadonly = computed(() => props.isReadonly ?? false)
const generateAiText = inject<GenerateWorkpaperAiText>('generateAiText', async () => '')
const mode = ref<'html' | 'oo'>('html')

// ─── 持久化 item_id ────────────────────────────────────────────────────────
const KEY = {
  main: 'J2-1-main',
  post: 'J2-1-postperiod',
  dbo: 'J2-1-dbo',
  assets: 'J2-1-plan-assets',
  assume: 'J2-1-assumptions',
  sens: 'J2-1-sensitivity',
  note: 'J2-1-note',
  concl: 'J2-1-conclusion',
}

// ─── 数值工具 ────────────────────────────────────────────────────────────────
function n(v: unknown): number {
  const x = typeof v === 'number' ? v : parseFloat(String(v ?? ''))
  return Number.isFinite(x) ? x : 0
}
function fmt(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return '-'
  return v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
function fmtPct(v: number | null | undefined): string {
  if (v === null || v === undefined) return '-'
  return (v * 100).toFixed(2) + '%'
}

// ─── ① 主审定表 ──────────────────────────────────────────────────────────────
interface MainRow {
  key: string; label: string; indent: number
  beginUnadj: number; beginAje: number
  endUnadj: number; endAje: number
  reason: string
}
function emptyMain(key: string, label: string, indent = 0): MainRow {
  return { key, label, indent, beginUnadj: 0, beginAje: 0, endUnadj: 0, endAje: 0, reason: '' }
}
const mainRows = reactive<MainRow[]>([
  emptyMain('dbp', '设定受益计划', 0),
  emptyMain('post_emp', '其中：离职后福利', 1),
  emptyMain('other_lt', '其中：其他长期职工福利', 1),
  emptyMain('termination', '辞退福利', 0),
  emptyMain('less_within1y', '减：一年内支付的长期应付职工薪酬', 0),
])
/**
 * @formula 未审数 + 账项调整(AJE)
 * @name 审定数
 * @category 计算
 * @sheet J2-1
 * @id j2-1.audited-amount
 * @order 20
 * @source 各区块期初/期末审定金额（calcAuditedAmount）
 */
function auditedOf(r: MainRow, period: 'begin' | 'end'): number {
  return period === 'begin' ? n(r.beginUnadj) + n(r.beginAje) : n(r.endUnadj) + n(r.endAje)
}
/**
 * 合计 = 设定受益计划 + 辞退福利 − 一年内（顶层项，不含"其中"子项）
 *
 * @formula 设定受益计划 + 其他长期职工福利 + 辞退福利（期初/期末 审定）
 * @name 合计
 * @category 计算
 * @sheet J2-1
 * @id j2-1.total
 * @order 30
 * @source 合计 = 设定受益计划 + 辞退福利 − 一年内支付（期初期末审定，顶层项不含其中子项）
 *
 * @formula 合计期末审定 − 减:一年内支付的长期应付职工薪酬
 * @name 列报金额
 * @category 计算
 * @sheet J2-1
 * @id j2-1.reporting-amount
 * @order 40
 * @source 列报金额 = 合计期末审定 − 减一年内支付的长期应付职工薪酬
 * @symbol endAudited
 */
const mainTotal = computed(() => {
  const dbp = mainRows.find(r => r.key === 'dbp')!
  const term = mainRows.find(r => r.key === 'termination')!
  const less = mainRows.find(r => r.key === 'less_within1y')!
  const beginUnadj = n(dbp.beginUnadj) + n(term.beginUnadj) - n(less.beginUnadj)
  const beginAudited = auditedOf(dbp, 'begin') + auditedOf(term, 'begin') - auditedOf(less, 'begin')
  const endUnadj = n(dbp.endUnadj) + n(term.endUnadj) - n(less.endUnadj)
  const endAudited = auditedOf(dbp, 'end') + auditedOf(term, 'end') - auditedOf(less, 'end')
  return { beginUnadj, beginAudited, endUnadj, endAudited }
})
/**
 * @formula 本期审定 − 上期审定
 * @name 变动额
 * @category 计算
 * @sheet J2-1
 * @id j2-1.change-amount
 * @order 50
 * @source 本期审定较上期变动额（calcChangeAmount）
 */
function changeAmt(r: MainRow): number { return auditedOf(r, 'end') - auditedOf(r, 'begin') }
/**
 * @formula IF(上期=0∧本期=0→0; 上期=0→100%; 其他→变动额÷上期审定)
 * @name 变动率
 * @category 计算
 * @sheet J2-1
 * @id j2-1.change-rate
 * @order 60
 * @source 变动率（期初审定为 0 时返回 0）
 */
function changeRate(r: MainRow): number {
  const b = auditedOf(r, 'begin'); return b === 0 ? 0 : (auditedOf(r, 'end') - b) / b
}

// ─── ② 期后账龄分析 ──────────────────────────────────────────────────────────
const postRows = reactive([
  { key: 'y1', label: '一年以内（含一年）', amount: 0 },
  { key: 'y1_2', label: '一至二年', amount: 0 },
  { key: 'y2_5', label: '二至五年', amount: 0 },
  { key: 'y5', label: '五年以上', amount: 0 },
])
const postTotal = computed(() => postRows.reduce((s, r) => s + n(r.amount), 0))

// ─── ③ (1) 设定受益计划情况（DBO 六要素） ────────────────────────────────────
interface DboRow { key: string; label: string; indent: number; group?: boolean; dboUnadj: number; dboAje: number; planAsset: number }
function emptyDbo(key: string, label: string, indent = 0, group = false): DboRow {
  return { key, label, indent, group, dboUnadj: 0, dboAje: 0, planAsset: 0 }
}
const dboRows = reactive<DboRow[]>([
  emptyDbo('begin', '一、期初余额', 0),
  emptyDbo('pl_group', '二、计入当期损益的设定受益成本', 0, true),
  emptyDbo('pl_service', '1. 当期服务成本', 1),
  emptyDbo('pl_past', '2. 过去服务成本', 1),
  emptyDbo('pl_settle', '3. 结算利得和损失（损失以"-"号填列）', 1),
  emptyDbo('pl_interest', '4. 利息费用/利息收入', 1),
  emptyDbo('oci_group', '三、计入其他综合收益的设定受益成本', 0, true),
  emptyDbo('oci_actuarial', '1. 精算利得（损失以"-"号填列）', 1),
  emptyDbo('oci_return', '2. 计划资产的回报（计入利息费用净额的除外）', 1),
  emptyDbo('oci_ceiling', '3. 资产上限影响的变动（计入利息费用净额的除外）', 1),
  emptyDbo('other_group', '四、其他变动', 0, true),
  emptyDbo('other_settle', '结算对应付款的负债', 1),
  emptyDbo('other_paid', '已支付的福利', 1),
  emptyDbo('end', '五、期末余额', 0),
])
function dboAudited(r: DboRow): number { return n(r.dboUnadj) + n(r.dboAje) }
/**
 * @formula DBO 期末现值 − 计划资产公允价值
 * @name 净负债
 * @category 计算
 * @sheet J2-2
 * @id j2-2.net-liability
 * @order 20
 * @source 净负债 = 设定受益义务审定数 − 计划资产公允价值（正为净负债负为净资产）
 */
function dboNet(r: DboRow): number { return dboAudited(r) - n(r.planAsset) }

// ─── ④ (2) 计划资产公允价值 ───────────────────────────────────────────────────
interface AssetRow { key: string; label: string; indent: number; unadj: number; aje: number; begin: number }
function emptyAsset(key: string, label: string, indent = 0): AssetRow {
  return { key, label, indent, unadj: 0, aje: 0, begin: 0 }
}
const assetRows = reactive<AssetRow[]>([
  emptyAsset('cash', '现金和现金等价物', 0),
  emptyAsset('equity', '权益工具投资', 0),
  emptyAsset('debt', '债务工具投资', 0),
  emptyAsset('other', '其他', 0),
])
function assetEnd(r: AssetRow): number { return n(r.unadj) + n(r.aje) }
const assetTotal = computed(() => ({
  unadj: assetRows.reduce((s, r) => s + n(r.unadj), 0),
  aje: assetRows.reduce((s, r) => s + n(r.aje), 0),
  end: assetRows.reduce((s, r) => s + assetEnd(r), 0),
  begin: assetRows.reduce((s, r) => s + n(r.begin), 0),
}))

// ─── ⑤ (3) 精算假设 ──────────────────────────────────────────────────────────
const assumeRows = reactive([
  { key: 'discount', label: '折现率', end: 0, begin: 0 },
  { key: 'mortality', label: '死亡率', end: 0, begin: 0 },
  { key: 'salary', label: '预计工资增长率', end: 0, begin: 0 },
  { key: 'turnover', label: '职工的离职率', end: 0, begin: 0 },
  { key: 'medical', label: '医疗费用增长率', end: 0, begin: 0 },
])

// ─── ⑥ (4) 敏感性分析 ────────────────────────────────────────────────────────
const sensRows = reactive([
  { key: 'discount', label: '折现率', delta: 0, up: 0, down: 0 },
  { key: 'mortality', label: '死亡率', delta: 0, up: 0, down: 0 },
  { key: 'salary', label: '工资增长率', delta: 0, up: 0, down: 0 },
  { key: 'turnover', label: '离职率', delta: 0, up: 0, down: 0 },
])

// ─── 审计说明/结论 ────────────────────────────────────────────────────────────
const auditNote = ref('')
const auditConclusion = ref('')
const aiLoadingNote = ref(false)
const aiLoadingConclusion = ref(false)

/** AI 辅助生成审计说明/结论（统一 Runtime AI provider，附审定表关键数据上下文） */
async function aiGenerate(kind: 'note' | 'conclusion') {
  if (isReadonly.value) return
  const loadingRef = kind === 'note' ? aiLoadingNote : aiLoadingConclusion
  loadingRef.value = true
  try {
    // 端点要求 context 为 dict[str,str]，所有值转字符串
    const context: Record<string, string> = {
      科目: '2705 长期应付职工薪酬 / 设定受益计划净资产',
      期初审定合计: fmt(mainTotal.value.beginAudited),
      期末审定合计: fmt(mainTotal.value.endAudited),
      试算平衡表数: fmt(tbAmount.value),
      勾稽差异: fmt(tbDiff.value),
      设定受益计划期末未审: fmt(n(mainRows.find(r => r.key === 'dbp')?.endUnadj)),
      辞退福利期末未审: fmt(n(mainRows.find(r => r.key === 'termination')?.endUnadj)),
      折现率: fmtPct(assumeRows.find(r => r.key === 'discount')?.end ?? 0),
      工资增长率: fmtPct(assumeRows.find(r => r.key === 'salary')?.end ?? 0),
    }
    const existing = kind === 'note' ? auditNote.value : auditConclusion.value
    const text = await generateAiText({
      section: `j2-adjudication-${kind}`,
      context,
      existingContent: existing,
    })
    if (!text) {
      ElMessage.warning('AI 未生成内容，请稍后重试')
    } else {
      if (kind === 'note') auditNote.value = text
      else auditConclusion.value = text
      scheduleSave()
    }
  } catch { ElMessage.warning('AI 生成失败，请稍后重试') } finally {
    loadingRef.value = false
  }
}

// ─── 试算平衡表勾稽 ───────────────────────────────────────────────────────────
const tbAmount = ref(0)
/**
 * @formula 审定合计 − 试算平衡表数(2705)
 * @name 试算平衡表数核对
 * @category logic_check
 * @sheet J2-1
 * @id j2-1.tb-check
 * @order 80
 * @source 审定合计与试算平衡表 2705 核对（差额 = 合计期末审定 − 试算表数）
 */
const tbDiff = computed(() => mainTotal.value.endAudited - tbAmount.value)

// ─── 四表库溯源 ───────────────────────────────────────────────────────────────
const tbSourceCodes = computed<TbSourceCodes | null>(() => {
  const src = props.htmlData?.tb_source_codes
  return src && typeof src === 'object' ? (src as TbSourceCodes) : null
})
/** 本项目口径的长期应付职工薪酬科目码（render 溯源优先，缺省 2705）——带入 / 提示统一取此 */
const j2Code = computed(() => j2AccountCode(tbSourceCodes.value))

// ─── 从四表库带入未审数 ───────────────────────────────────────────────────────
const fourTableApplying = ref(false)
const hasFourTablePrefill = computed(() => {
  const pf = props.htmlData?.adjudication_prefill
  return Array.isArray(pf) && pf.length > 0
})

async function handlePullFromFourTable() {
  if (isReadonly.value) return
  const pf = props.htmlData?.adjudication_prefill as Array<Record<string, unknown>> | undefined
  if (!pf || pf.length === 0) return
  try {
    await ElMessageBox.confirm(
      `四表库已解析出 ${pf.length} 个子科目叶子行，是否带入未审数？\n仅覆盖空值行，手工录入不受影响。`,
      '从四表库带入未审数',
      { confirmButtonText: '带入', cancelButtonText: '取消', type: 'info' },
    )
  } catch { return }
  fourTableApplying.value = true
  try {
    let inserted = 0
    // Group prefill items by top_row_key and sum into corresponding mainRow
    const grouped = new Map<string, { opening: number; closing: number }>()
    for (const item of pf) {
      const topKey = String(item.top_row_key || 'dbp')
      const cur = grouped.get(topKey) || { opening: 0, closing: 0 }
      cur.opening += Number(item.opening_balance) || 0
      cur.closing += Number(item.closing_balance) || 0
      grouped.set(topKey, cur)
    }
    for (const [topKey, vals] of grouped) {
      const row = mainRows.find(r => r.key === topKey)
      if (!row) continue
      // Only fill if both unadj are 0 (never overwrite hand-entered/history)
      if (Math.abs(n(row.endUnadj)) < 0.005 && Math.abs(n(row.beginUnadj)) < 0.005) {
        row.endUnadj = Math.abs(vals.closing)
        row.beginUnadj = Math.abs(vals.opening)
        inserted++
      }
    }
    if (inserted > 0) scheduleSave()
    ElMessage.success(`已从四表库带入 ${inserted} 行未审数`)
  } finally {
    fourTableApplying.value = false
  }
}

// ─── 加载 ─────────────────────────────────────────────────────────────────────
function parseJson<T>(itemId: string, fallback: T): T {
  const raw = props.allResponses?.get(itemId)?.remark
  if (!raw) return fallback
  try { const p = JSON.parse(raw); return (p ?? fallback) as T } catch { return fallback }
}
// 固定展示字段（label/indent/group/seq 等）以组件权威默认值为准，禁止被持久化值覆盖，
// 避免历史 remark 中的编码损坏或结构漂移随保存链持续放大。
const PRESENTATION_FIELDS = new Set(['label', 'indent', 'group', 'seq'])
function assignRows<T extends object>(target: T[], saved: unknown) {
  if (!Array.isArray(saved)) return
  for (const s of saved as Record<string, unknown>[]) {
    const row = target.find(r => (r as Record<string, unknown>).key === s.key)
    if (!row) continue
    for (const [field, value] of Object.entries(s)) {
      if (PRESENTATION_FIELDS.has(field)) continue
      ;(row as Record<string, unknown>)[field] = value
    }
  }
}
function load() {
  assignRows(mainRows, parseJson(KEY.main, null))
  assignRows(postRows, parseJson(KEY.post, null))
  assignRows(dboRows, parseJson(KEY.dbo, null))
  assignRows(assetRows, parseJson(KEY.assets, null))
  assignRows(assumeRows, parseJson(KEY.assume, null))
  assignRows(sensRows, parseJson(KEY.sens, null))
  auditNote.value = props.allResponses?.get(KEY.note)?.remark || ''
  auditConclusion.value = props.allResponses?.get(KEY.concl)?.remark || ''
  // TB seed（未审数默认取本科目审定/未审额，仅在主表未审全为 0 时 seed 到设定受益计划行）
  const tb = (props.htmlData?.tb_data || {}) as Record<string, number>
  tbAmount.value = n(tb.audited_amount)
  const anyMain = mainRows.some(r => n(r.endUnadj) !== 0 || n(r.beginUnadj) !== 0)
  if (!anyMain && n(tb.audited_amount) !== 0) {
    const dbp = mainRows.find(r => r.key === 'dbp')!
    dbp.endUnadj = n(tb.unadjusted_amount) || n(tb.audited_amount)
  }
  // Prefill seed（从 tb_balance 2705 叶子按 top_row_key 分组 seed 到对应行）
  if (!anyMain) {
    const pf = Array.isArray(props.htmlData?.adjudication_prefill) ? props.htmlData.adjudication_prefill as Array<Record<string, unknown>> : []
    if (pf.length > 0) {
      const grouped = new Map<string, { opening: number; closing: number }>()
      for (const item of pf) {
        const topKey = String(item.top_row_key || 'dbp')
        const cur = grouped.get(topKey) || { opening: 0, closing: 0 }
        cur.opening += Number(item.opening_balance) || 0
        cur.closing += Number(item.closing_balance) || 0
        grouped.set(topKey, cur)
      }
      for (const [topKey, vals] of grouped) {
        const row = mainRows.find(r => r.key === topKey)
        if (!row) continue
        if (n(row.endUnadj) === 0) row.endUnadj = Math.abs(vals.closing)
        if (n(row.beginUnadj) === 0) row.beginUnadj = Math.abs(vals.opening)
      }
    }
  }
}

// ─── 保存（防抖） ─────────────────────────────────────────────────────────────
function scheduleSave() {
  if (isReadonly.value || !props.saveImmediate) return
  const items: RespItem[] = [
    { item_id: KEY.main, conclusion: null, remark: JSON.stringify(mainRows) },
    { item_id: KEY.post, conclusion: null, remark: JSON.stringify(postRows) },
    { item_id: KEY.dbo, conclusion: null, remark: JSON.stringify(dboRows) },
    { item_id: KEY.assets, conclusion: null, remark: JSON.stringify(assetRows) },
    { item_id: KEY.assume, conclusion: null, remark: JSON.stringify(assumeRows) },
    { item_id: KEY.sens, conclusion: null, remark: JSON.stringify(sensRows) },
    { item_id: KEY.note, conclusion: null, remark: auditNote.value },
    { item_id: KEY.concl, conclusion: null, remark: auditConclusion.value },
  ]
  props.saveImmediate(items)
}

// ─── 从集中登记带入调整（长期应付职工薪酬，负债贷方；带入期末调整 endAje，单一调整列） ───
// 🔴 原写死 `2221` —— 那是应交税费（见 jAccountScope.J2_WRONG_LEGACY_ACCOUNTS），
//    带入的是税费调整。改按本项目口径（j2GrossQueryCodes，缺省 2705）。
const bringInRows = computed(() =>
  mainRows.map((r) => ({ rowKey: r.key, name: r.label, aje: 0, rje: 0 })),
)
const {
  adjPull,
  visible: bringInVisible,
  rowOptions: bringInRowOptions,
  open: openBringInAdjustment,
  apply: onBringInApply,
} = useAdjudicationBringIn({
  projectId: computed(() => props.projectId) as any,
  year: useAuditContext().year as any,
  subjectPrefix: () => j2GrossQueryCodes(tbSourceCodes.value),
  direction: 'credit',
  subjectCode: () => j2Code.value,
  wpCode: 'J2',
  subjectLabel: () => `长期应付职工薪酬(${j2Code.value})`,
  rows: bringInRows,
  // 单一「账项调整」列：净额累加至期末调整 endAje（mutate reactive + scheduleSave）
  updateCell: (rowKey: string, _field: any, value: number) => {
    const row = mainRows.find((r) => r.key === rowKey)
    if (!row) return
    row.endAje = roundCents(n(row.endAje) + value)
    scheduleSave()
  },
  totalAudited: () => mainTotal.value.endAudited,
})

onMounted(load)
watch(() => props.allResponses, load, { deep: false })
/**
 * 同步能力单源（spec workpaper-html-onlyoffice-bidirectional-writeback-closure
 * · task 3.5 / AC 1.4）：模式开关可见性来自 entry 级三层事实，不由本宿主判断。
 * 声明位置在 setup 末尾是有意的（`watch(immediate)` 会立即读 props，放前面会撞 TDZ）。
 */
const SYNC_ENTRY_ID = 'xlsx/j2/gt-j2-defined-benefit-plan'
const j2AdjEntrySync = useEntrySyncReadiness({
  projectId: () => String(props.projectId ?? ''),
  wpId: () => String(props.wpId ?? ''),
  entryId: () => SYNC_ENTRY_ID,
})

</script>

<template>
  <div class="j2-tab-adjudication">
    <!-- 双模式切换 -->
    <div class="mode-bar">
      <el-segmented v-if="j2AdjEntrySync.presentation.value.showModeSwitch" v-model="mode" :options="[{ label: 'HTML', value: 'html' }, { label: 'OnlyOffice', value: 'oo' }]" size="small" />
      <!-- 能力披露（AC 1.5）：开关被单源藏起来时必须讲清原因 + 下一步；entry 与门同一条 -->
      <GtEntrySyncCapabilityNotice :entry-id="SYNC_ENTRY_ID" />
      <el-button size="small" type="primary" plain :loading="adjPull.loading.value" @click="openBringInAdjustment">
        <el-icon><Download /></el-icon>带入调整
      </el-button>
      <el-button size="small" type="primary" plain
        :disabled="isReadonly || !hasFourTablePrefill"
        :loading="fourTableApplying"
        @click="handlePullFromFourTable">
        从四表库带入未审数
      </el-button>
      <span class="chip-wrap"><GtIndexChip value="wp:J2-2" :context-project-id="projectId" /></span>
    </div>

    <!-- 四表库溯源面板 -->
    <WpFourTableSourcePanel
      :source-codes="tbSourceCodes"
      gross-label="长期应付职工薪酬原值"
      fallback-row-code="BS-093"
      :hints="['科目 2705，报表行 BS-093（国企）/ BS-067（上市），无备抵科目。']"
    />

    <!-- 审计目标 -->
    <el-alert type="info" :closable="false" show-icon class="audit-objective">
      <template #title>
        审计目标：确认设定受益计划净负债/净资产、其他长期职工福利及辞退福利的期初、期末审定数的准确性，分析变动合理性，形成审定结论并回写试算平衡表（科目 2705）。
      </template>
    </el-alert>

    <template v-if="mode === 'html'">
      <h3 class="doc-title">长期应付职工薪酬/设定受益计划净资产审定表</h3>

      <!-- ① 主审定表 -->
      <el-table :data="mainRows" border size="small" class="wp-table">
        <el-table-column label="项目名称" min-width="200" fixed>
          <template #default="{ row }">
            <span :style="{ paddingLeft: row.indent * 16 + 'px' }">{{ row.label }}</span>
          </template>
        </el-table-column>
        <el-table-column label="期初数" align="center">
          <el-table-column label="未审数" width="110" align="right">
            <template #default="{ row }">
              <WpAmountInput v-if="!isReadonly" v-model="row.beginUnadj" @change="scheduleSave" />
              <span v-else>{{ fmt(row.beginUnadj) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="账项调整" width="100" align="right">
            <template #default="{ row }">
              <WpAmountInput v-if="!isReadonly" v-model="row.beginAje" @change="scheduleSave" />
              <span v-else>{{ fmt(row.beginAje) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="审定数" width="110" align="right" class-name="auto-calc-col">
            <template #default="{ row }"><span class="formula-cell" title="未审+调整">{{ fmt(auditedOf(row, 'begin')) }}</span></template>
          </el-table-column>
        </el-table-column>
        <el-table-column label="期末数" align="center">
          <el-table-column label="未审数" width="110" align="right">
            <template #default="{ row }">
              <WpAmountInput v-if="!isReadonly" v-model="row.endUnadj" @change="scheduleSave" />
              <span v-else>{{ fmt(row.endUnadj) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="账项调整" width="100" align="right">
            <template #default="{ row }">
              <WpAmountInput v-if="!isReadonly" v-model="row.endAje" @change="scheduleSave" />
              <span v-else>{{ fmt(row.endAje) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="审定数" width="110" align="right" class-name="auto-calc-col">
            <template #default="{ row }"><span class="formula-cell" title="未审+调整">{{ fmt(auditedOf(row, 'end')) }}</span></template>
          </el-table-column>
        </el-table-column>
        <el-table-column label="本期审定与上期审定比较" align="center">
          <el-table-column label="变动额" width="100" align="right" class-name="auto-calc-col">
            <template #default="{ row }">{{ fmt(changeAmt(row)) }}</template>
          </el-table-column>
          <el-table-column label="变动率" width="80" align="right" class-name="auto-calc-col">
            <template #default="{ row }">
              <span :class="{ 'text-danger': Math.abs(changeRate(row)) > 0.3 }">{{ fmtPct(changeRate(row)) }}</span>
            </template>
          </el-table-column>
        </el-table-column>
        <el-table-column label="原因分析" min-width="160">
          <template #default="{ row }">
            <el-input v-if="!isReadonly" v-model="row.reason" type="textarea" :autosize="{ minRows: 1, maxRows: 3 }" size="small" @change="scheduleSave" />
            <span v-else>{{ row.reason }}</span>
          </template>
        </el-table-column>
      </el-table>
      <div class="total-row">
        <span>合计（设定受益计划 + 辞退福利 − 一年内）</span>
        <span>期初审定：{{ fmt(mainTotal.beginAudited) }}</span>
        <span>期末审定：{{ fmt(mainTotal.endAudited) }}</span>
      </div>

      <!-- 试算平衡表勾稽 -->
      <div class="tb-reconcile">
        <span class="tb-label">试算平衡表数（{{ j2Code }}）</span><span class="tb-val">{{ fmt(tbAmount) }}</span>
        <span class="tb-label">期末审定合计</span><span class="tb-val">{{ fmt(mainTotal.endAudited) }}</span>
        <span class="tb-label">差异</span>
        <span class="tb-val" :class="{ 'text-danger': Math.abs(tbDiff) > 0.01 }">{{ fmt(tbDiff) }}</span>
        <el-tag :type="Math.abs(tbDiff) < 0.01 ? 'success' : 'danger'" size="small">
          {{ Math.abs(tbDiff) < 0.01 ? '✓ 勾稽一致' : '✕ 存在差异' }}
        </el-tag>
      </div>

      <!-- ② 期后账龄 -->
      <h4 class="sec-title">未终止设定受益福利和辞退福利的期后支付分析</h4>
      <el-table :data="postRows" border size="small" class="wp-table" style="max-width: 460px">
        <el-table-column prop="label" label="项目" min-width="200" />
        <el-table-column label="金额" width="160" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.amount" @change="scheduleSave" />
            <span v-else>{{ fmt(row.amount) }}</span>
          </template>
        </el-table-column>
      </el-table>
      <div class="mini-total">合计：{{ fmt(postTotal) }}</div>

      <!-- ③ (1) 设定受益计划情况 -->
      <h4 class="sec-title">（1）设定受益计划情况（DBO 现值分解与净负债计量）</h4>
      <el-table :data="dboRows" border size="small" class="wp-table"
        :row-class-name="({ row }) => row.group ? 'group-row' : ''">
        <el-table-column label="项目" min-width="260" fixed>
          <template #default="{ row }"><span :style="{ paddingLeft: row.indent * 16 + 'px', fontWeight: row.group ? 600 : 400 }">{{ row.label }}</span></template>
        </el-table-column>
        <el-table-column label="设定受益计划义务现值" align="center">
          <el-table-column label="未审数" width="110" align="right">
            <template #default="{ row }">
              <WpAmountInput v-if="!isReadonly && !row.group" v-model="row.dboUnadj" @change="scheduleSave" />
              <span v-else>{{ fmt(row.dboUnadj) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="账项调整" width="100" align="right">
            <template #default="{ row }">
              <WpAmountInput v-if="!isReadonly && !row.group" v-model="row.dboAje" @change="scheduleSave" />
              <span v-else>{{ fmt(row.dboAje) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="审定数" width="110" align="right" class-name="auto-calc-col">
            <template #default="{ row }">{{ fmt(dboAudited(row)) }}</template>
          </el-table-column>
        </el-table-column>
        <el-table-column label="计划资产公允价值" width="120" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly && !row.group" v-model="row.planAsset" @change="scheduleSave" />
            <span v-else>{{ fmt(row.planAsset) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="设定受益计划净负债" width="130" align="right" class-name="auto-calc-col">
          <template #default="{ row }"><span class="formula-cell" title="DBO审定 − 计划资产">{{ fmt(dboNet(row)) }}</span></template>
        </el-table-column>
      </el-table>

      <!-- ④ (2) 计划资产 -->
      <h4 class="sec-title">（2）计划资产公允价值构成</h4>
      <el-table :data="assetRows" border size="small" class="wp-table" style="max-width: 760px">
        <el-table-column prop="label" label="项目" min-width="200" />
        <el-table-column label="期末未审数" width="120" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.unadj" @change="scheduleSave" />
            <span v-else>{{ fmt(row.unadj) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="账项调整" width="110" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.aje" @change="scheduleSave" />
            <span v-else>{{ fmt(row.aje) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="期末审定数" width="120" align="right" class-name="auto-calc-col">
          <template #default="{ row }">{{ fmt(assetEnd(row)) }}</template>
        </el-table-column>
        <el-table-column label="期初数" width="120" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.begin" @change="scheduleSave" />
            <span v-else>{{ fmt(row.begin) }}</span>
          </template>
        </el-table-column>
      </el-table>
      <div class="mini-total">合计（期末审定）：{{ fmt(assetTotal.end) }} ｜ 期初：{{ fmt(assetTotal.begin) }}</div>

      <!-- ⑤ (3) 精算假设 -->
      <h4 class="sec-title">（3）精算假设</h4>
      <el-table :data="assumeRows" border size="small" class="wp-table" style="max-width: 460px">
        <el-table-column prop="label" label="假设项目" min-width="180" />
        <el-table-column label="期末数(%)" width="130" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.end" :step="0.001" size="small" @change="scheduleSave" />
            <span v-else>{{ fmtPct(row.end) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="期初数(%)" width="130" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.begin" :step="0.001" size="small" @change="scheduleSave" />
            <span v-else>{{ fmtPct(row.begin) }}</span>
          </template>
        </el-table-column>
      </el-table>
      <div class="sec-hint">提示：折现率、死亡率等假设录入小数（如折现率 4% 录入 0.04）；系统按百分比展示。</div>

      <!-- ⑥ (4) 敏感性分析 -->
      <h4 class="sec-title">（4）敏感性分析</h4>
      <el-table :data="sensRows" border size="small" class="wp-table" style="max-width: 640px">
        <el-table-column prop="label" label="假设项目" min-width="160" />
        <el-table-column label="假设变动幅度(%)" width="150" align="right">
          <template #default="{ row }">
            <el-input-number v-if="!isReadonly" v-model="row.delta" :controls="false" :precision="4" :step="0.001" size="small" @change="scheduleSave" />
            <span v-else>{{ fmtPct(row.delta) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="对DBO影响·负债增加" width="150" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.up" @change="scheduleSave" />
            <span v-else>{{ fmt(row.up) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="对DBO影响·负债减少" width="150" align="right">
          <template #default="{ row }">
            <WpAmountInput v-if="!isReadonly" v-model="row.down" @change="scheduleSave" />
            <span v-else>{{ fmt(row.down) }}</span>
          </template>
        </el-table-column>
      </el-table>

      <!-- ⑦ 审计说明/结论 -->
      <el-card shadow="never" class="note-card">
        <template #header>
          <div class="card-hd">
            <span>1、审计说明</span>
            <el-button size="small" type="primary" plain :loading="aiLoadingNote" :disabled="isReadonly" @click="aiGenerate('note')">🤖 AI辅助</el-button>
          </div>
        </template>
        <el-input v-model="auditNote" type="textarea" :autosize="{ minRows: 4 }" :disabled="isReadonly" placeholder="填写审计说明..." @change="scheduleSave" />
      </el-card>
      <el-card shadow="never" class="note-card">
        <template #header>
          <div class="card-hd">
            <span>2、审计结论</span>
            <el-button size="small" type="primary" plain :loading="aiLoadingConclusion" :disabled="isReadonly" @click="aiGenerate('conclusion')">🤖 AI辅助</el-button>
          </div>
        </template>
        <el-input v-model="auditConclusion" type="textarea" :autosize="{ minRows: 3 }" :disabled="isReadonly" placeholder="填写审计结论..." @change="scheduleSave" />
      </el-card>
    </template>

    <div v-else class="oo-placeholder">
      <el-empty description="OnlyOffice 模式（审定表J2-1）" />
    </div>

    <!-- 编制提示 -->
    <details class="guidance-details">
      <summary>📋 编制提示</summary>
      <div class="guidance-content">
        <p>1. 依据 CAS 9《职工薪酬》，设定受益计划净负债 = 设定受益义务现值(DBO) − 计划资产公允价值。</p>
        <p>2. DBO 期末余额 = 期初 + 当期服务成本 + 利息费用 ± 精算利得损失 − 已支付福利（分解见"(1)设定受益计划情况"）。</p>
        <p>3. 灰底"审定数/净负债"列为自动计算列，不可手动编辑。</p>
        <p>4. 精算假设与敏感性分析须利用管理层的精算专家工作（ISA 620），关注折现率、死亡率、工资增长率的合理性。</p>
        <p>5. 审定期末合计回写试算平衡表科目 2705，并与明细表(J2-2)、计提检查表(J2-4)勾稽一致。</p>
        <p>6.「带入调整」：可从集中登记按科目 2705 拉取调整分录，逐笔分配到各行期末账项调整，带入后审定数自动更新并联动附注。</p>
      </div>
    </details>

    <AdjudicationBringInDialog
      v-model="bringInVisible"
      :matches="adjPull.matches.value"
      :row-options="bringInRowOptions"
      :subject-label="`${j2Code} 长期应付职工薪酬`"
      :loading="adjPull.loading.value"
      @apply="onBringInApply"
    />
  </div>
</template>

<style scoped>
.j2-tab-adjudication { padding: 16px; }
.mode-bar { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.chip-wrap { display: inline-flex; align-items: center; }
.audit-objective { margin-bottom: 12px; }
.doc-title { font-size: 15px; font-weight: 600; text-align: center; margin: 8px 0 12px; }
.sec-title { font-size: 14px; font-weight: 600; color: #303133; margin: 20px 0 8px; }
.sec-hint { font-size: 12px; color: #909399; margin: 6px 0; }
.wp-table { width: 100%; font-size: 13px; }
.wp-table :deep(.el-table__cell) { padding: 3px 4px; font-size: 13px; }
.wp-table :deep(.el-input-number) { width: 100%; }
.wp-table :deep(.el-input-number .el-input__inner) { text-align: right; font-size: 13px; }
.wp-table :deep(.group-row) { background: #f5f7fa !important; }
:deep(.auto-calc-col) { background-color: #f5f7fa !important; }
.formula-cell { border-bottom: 1px dashed #909399; cursor: help; }
.total-row { display: flex; gap: 24px; padding: 8px 12px; margin-top: 4px; background: #ecf5ff; font-weight: 600; font-size: 13px; border-radius: 4px; }
.mini-total { padding: 4px 12px; font-weight: 600; font-size: 13px; color: #303133; }
.tb-reconcile { display: flex; align-items: center; gap: 10px; margin: 10px 0; padding: 8px 12px; background: #f8f9fa; border: 1px solid #e8e8e8; border-radius: 6px; font-size: 13px; }
.tb-label { color: #606266; }
.tb-val { font-family: 'Courier New', monospace; font-weight: 600; color: #303133; margin-right: 8px; }
.text-danger { color: #f56c6c; }
.note-card { margin-top: 14px; }
.note-card :deep(.el-card__header) { padding: 8px 16px; font-weight: 600; font-size: 13px; }
.card-hd { display: flex; justify-content: space-between; align-items: center; }
.note-card :deep(.el-textarea__inner) { font-size: 13px; }
.oo-placeholder { min-height: 300px; display: flex; align-items: center; justify-content: center; }
.guidance-details { margin-top: 16px; border-left: 3px solid #409eff; background: #ecf5ff; border-radius: 4px; padding: 8px 12px; }
.guidance-details summary { cursor: pointer; font-weight: 500; color: #409eff; }
.guidance-content { margin-top: 8px; font-size: 13px; color: #606266; line-height: 1.6; }
.guidance-content p { margin: 2px 0; }
</style>
