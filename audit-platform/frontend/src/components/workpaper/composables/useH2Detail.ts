/**
 * useH2Detail — H2-2 在建工程明细表
 *
 * 对齐致同源模板 + H1-2 编制逻辑：
 * - 基本信息（进度/权属风险标志）
 * - 账面原值未审 roll-forward（期初+增−转固−其他减=期末；利息资本化子列）
 * - 期初调整 / 账项调整 → 审定自动勾稽
 * - 减值准备未审→调整→审定；净值=原值−减值；是否抵押
 *
 * 后向兼容：保留 cipBegin / decrease / transferAmount / cipEnd / endAudited 等字段名，
 * 供 H2-4/H2-5/H2-6 等下游取数。
 */
import { ref, computed, watch, type Ref, type ComputedRef } from 'vue'
import {
  calcCipEndBalance,
  calcSubtotal,
  calcBudgetInputRatio,
} from './useH2FormulaEngine'

// ─── Types ───────────────────────────────────────────────────────────────────

export interface H2DetailRow {
  rowId: string

  // ── 基本信息 ──
  name: string
  projectCode: string
  budget: number
  startDate: string
  plannedEndDate: string
  actualEndDate: string
  /** 工程累计投入占预算比例（比值，展示为百分数）= 审定期末余额 / 预算，模板 H2-2 D 列 =IF(B=0,0,AG/B) */
  completionRate: number | null
  accumulatedInput: number
  fundSource: string
  /** 利息资本化率(%) */
  capRate: number | null
  category: string
  /** 工程状态：在建/停工/缓建/已完工待转固/已转固 */
  projectStatus: string
  approvalDocNo: string
  contractNo: string
  contractor: string
  supervisor: string
  area: number | null
  unitCost: number | null
  progressNote: string
  /** 是否抵押/受限 Y/N */
  isMortgaged: string
  auditFlag: string
  indexRef: string
  remark: string

  // ── 账面原值·未审（对齐致同 J–R）──
  cipBegin: number
  /** 期初累计资本化利息 */
  interestBegin: number
  increaseMaterial: number
  increaseLabor: number
  increaseMachinery: number
  increaseInterest: number
  increaseOther: number
  /** 增加合计（公式） */
  increaseTotal: number
  /** 本期转入固定资产 */
  transferAmount: number
  /** 其他减少（报废/转让等，非转固） */
  decrease: number
  /**
   * @deprecated 已在 `_normalizeRow` 载入期**一次性并进 `decrease`**，此后恒 0。
   *
   * 🔴 不要再往它写值，也不要在任何口径里累加它 —— 「其他减少」的唯一真源是
   * `decrease`（见 `_otherDecrease`）。字段本身保留（恒 0）并继续落库，只为不破坏
   * 可能存在的旧读取方；它与模板 `O 其他减少` 的双向回写无关。
   */
  transferOut: number
  /** 转出累计资本化利息 */
  interestDec: number
  /** 未审期末原值（公式） */
  cipEnd: number
  /** 未审期末累计资本化利息（公式） */
  interestEnd: number

  // ── 调整 → 审定原值（对齐致同 S–AH / H1 原值区）──
  adjustBegin: number
  increaseAdj: number
  transferAdj: number
  decreaseAdj: number
  interestOpenAdj: number
  interestIncAdj: number
  interestDecAdj: number
  /** @deprecated 保留兼容；审定公式不再单独使用 */
  adjustEnd: number
  aje: number
  rje: number
  unadjustedEnd: number

  beginAudited: number
  increaseAudited: number
  transferAudited: number
  decreaseAudited: number
  endAudited: number
  interestBeginAud: number
  interestIncAud: number
  interestDecAud: number
  interestEndAud: number

  // ── 竣工结转辅助 ──
  transferDate: string
  transferToH1: string
  /** 兼容旧字段名 */
  transferTo: string
  remainingCip: number

  // ── 减值准备（对齐致同 AI–AS / H1 减值区）──
  impairmentBegin: number
  impairmentIncrease: number
  impairmentDecrease: number
  /** 减值未审期末（公式） */
  impairmentEnd: number
  impairOpenAdj: number
  impairIncAdj: number
  impairDecAdj: number
  impairBeginAud: number
  impairIncAud: number
  impairDecAud: number
  impairEndAud: number

  // ── 净值 ──
  netBeginUnadj: number
  netBeginAud: number
  netEndUnadj: number
  netEndAud: number
  /** @deprecated 等同 netEndAud，下游兼容 */
  netValue: number
}

export interface SegmentColumn {
  field: keyof H2DetailRow
  label: string
  width?: number
  formula?: boolean
  isAmount?: boolean
  isDate?: boolean
}

export const SEGMENT_CONFIGS = {
  basic: [
    { field: 'name', label: '工程名称', width: 180 },
    { field: 'budget', label: '预算金额', isAmount: true, width: 130 },
    { field: 'category', label: '工程类别', width: 100 },
    { field: 'projectStatus', label: '工程状态', width: 110 },
    { field: 'startDate', label: '开工日期', isDate: true, width: 110 },
    { field: 'plannedEndDate', label: '预计竣工', isDate: true, width: 110 },
    { field: 'actualEndDate', label: '实际竣工', isDate: true, width: 110 },
    { field: 'completionRate', label: '完工进度(%)', formula: true, width: 110 },
    { field: 'accumulatedInput', label: '累计投入', isAmount: true, width: 120 },
    { field: 'fundSource', label: '资金来源', width: 100 },
    { field: 'capRate', label: '资本化率(%)', width: 100 },
    { field: 'isMortgaged', label: '是否抵押', width: 90 },
  ] as SegmentColumn[],
  costUnadj: [
    { field: 'name', label: '工程名称', width: 160 },
    { field: 'cipBegin', label: '期初余额', isAmount: true, width: 120 },
    { field: 'interestBegin', label: '其中:累计资本化', isAmount: true, width: 120 },
    { field: 'increaseTotal', label: '本期增加', isAmount: true, formula: true, width: 110 },
    { field: 'increaseInterest', label: '其中:本期利息资本化', isAmount: true, width: 130 },
    { field: 'transferAmount', label: '转入固定资产', isAmount: true, width: 120 },
    { field: 'decrease', label: '其他减少', isAmount: true, width: 110 },
    { field: 'interestDec', label: '其中:资本化转出', isAmount: true, width: 120 },
    { field: 'cipEnd', label: '期末余额', isAmount: true, formula: true, width: 120 },
    { field: 'interestEnd', label: '其中:累计资本化', isAmount: true, formula: true, width: 120 },
  ] as SegmentColumn[],
  costAud: [
    { field: 'name', label: '工程名称', width: 160 },
    { field: 'adjustBegin', label: '期初调整', isAmount: true, width: 100 },
    { field: 'increaseAdj', label: '增加调整', isAmount: true, width: 100 },
    { field: 'transferAdj', label: '转固调整', isAmount: true, width: 100 },
    { field: 'decreaseAdj', label: '其他减少调整', isAmount: true, width: 110 },
    { field: 'beginAudited', label: '审定期初', isAmount: true, formula: true, width: 110 },
    { field: 'increaseAudited', label: '审定增加', isAmount: true, formula: true, width: 110 },
    { field: 'transferAudited', label: '审定转固', isAmount: true, formula: true, width: 110 },
    { field: 'decreaseAudited', label: '审定其他减少', isAmount: true, formula: true, width: 120 },
    { field: 'endAudited', label: '审定期末', isAmount: true, formula: true, width: 110 },
    { field: 'interestEndAud', label: '审定累计资本化', isAmount: true, formula: true, width: 120 },
  ] as SegmentColumn[],
  impair: [
    { field: 'name', label: '工程名称', width: 160 },
    { field: 'impairmentBegin', label: '减值期初', isAmount: true, width: 100 },
    { field: 'impairmentIncrease', label: '减值增加', isAmount: true, width: 100 },
    { field: 'impairmentDecrease', label: '减值减少', isAmount: true, width: 100 },
    { field: 'impairmentEnd', label: '减值未审期末', isAmount: true, formula: true, width: 110 },
    { field: 'impairEndAud', label: '减值审定期末', isAmount: true, formula: true, width: 110 },
    { field: 'netBeginAud', label: '期初净值(审定)', isAmount: true, formula: true, width: 120 },
    { field: 'netEndAud', label: '期末净值(审定)', isAmount: true, formula: true, width: 120 },
    { field: 'isMortgaged', label: '是否抵押', width: 90 },
  ] as SegmentColumn[],
} as const

export const H2_2_CONCLUSION_TEMPLATES = {
  A: '未见异常。',
  B: '除上述重大不符事项应当作为调整事项予以调整外，其余未见异常。',
  C: '由于存在以下重大未调整事项（或审计范围受到限制无法获取充分、适当证据），不可确认。',
} as const

export const H2_2_PROJECT_STATUS_OPTIONS = [
  '在建', '停工', '缓建', '已完工待转固', '已转固',
] as const

const ROWS_KEY = 'H2-2-rows'
const NOTE_KEY = 'H2-2-audit-note'
const CONCLUSION_KEY = 'H2-2-audit-conclusion'

const FORMULA_FIELDS = new Set<string>([
  'completionRate', 'increaseTotal', 'cipEnd', 'interestEnd',
  'beginAudited', 'increaseAudited', 'transferAudited', 'decreaseAudited', 'endAudited',
  'interestBeginAud', 'interestIncAud', 'interestDecAud', 'interestEndAud',
  'impairmentEnd', 'impairBeginAud', 'impairIncAud', 'impairDecAud', 'impairEndAud',
  'netBeginUnadj', 'netBeginAud', 'netEndUnadj', 'netEndAud', 'netValue', 'unitCost',
  'remainingCip', 'unadjustedEnd',
])

const TEXT_FIELDS = new Set<string>([
  'name', 'projectCode', 'startDate', 'plannedEndDate', 'actualEndDate',
  'fundSource', 'category', 'projectStatus', 'approvalDocNo',
  'transferDate', 'transferToH1', 'transferTo',
  'contractNo', 'contractor', 'supervisor', 'progressNote',
  'isMortgaged', 'auditFlag', 'indexRef', 'remark',
])

const NUMERIC_FIELDS: (keyof H2DetailRow)[] = [
  'budget', 'accumulatedInput', 'cipBegin', 'interestBegin',
  'increaseMaterial', 'increaseLabor', 'increaseMachinery',
  'increaseInterest', 'increaseOther', 'increaseTotal',
  'transferAmount', 'decrease', 'transferOut', 'interestDec',
  'cipEnd', 'interestEnd',
  'adjustBegin', 'increaseAdj', 'transferAdj', 'decreaseAdj',
  'interestOpenAdj', 'interestIncAdj', 'interestDecAdj',
  'adjustEnd', 'aje', 'rje', 'unadjustedEnd',
  'beginAudited', 'increaseAudited', 'transferAudited', 'decreaseAudited', 'endAudited',
  'interestBeginAud', 'interestIncAud', 'interestDecAud', 'interestEndAud',
  'remainingCip',
  'impairmentBegin', 'impairmentIncrease', 'impairmentDecrease', 'impairmentEnd',
  'impairOpenAdj', 'impairIncAdj', 'impairDecAdj',
  'impairBeginAud', 'impairIncAud', 'impairDecAud', 'impairEndAud',
  'netBeginUnadj', 'netBeginAud', 'netEndUnadj', 'netEndAud', 'netValue',
]

function _getNum(val: any): number {
  if (val == null) return 0
  const n = Number(val)
  return Number.isFinite(n) ? n : 0
}

function _str(val: any): string {
  return val == null ? '' : String(val)
}

/**
 * 其他减少口径 —— **单一字段** `decrease`。
 *
 * 🔴 原实现是 `decrease + transferOut`。`transferOut` 已在 `_normalizeRow` 的载入期
 * 一次性并进 `decrease`（见那里的三条依据），此后恒 0 ⇒ 这里不再累加。
 *
 * 保留本函数而不内联，是因为「其他减少」是审计口径名词：模板 `O 其他减少` 与双向回写
 * 契约都按这个口径取值，留一个命名入口让口径只有一处定义。
 */
function _otherDecrease(row: Pick<H2DetailRow, 'decrease'>): number {
  return _getNum(row.decrease)
}

function _createEmptyRow(name: string): H2DetailRow {
  const row: H2DetailRow = {
    rowId: `row-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
    name,
    projectCode: '',
    budget: 0,
    startDate: '',
    plannedEndDate: '',
    actualEndDate: '',
    completionRate: null,
    accumulatedInput: 0,
    fundSource: '',
    capRate: null,
    category: '',
    projectStatus: '在建',
    approvalDocNo: '',
    contractNo: '',
    contractor: '',
    supervisor: '',
    area: null,
    unitCost: null,
    progressNote: '',
    isMortgaged: '',
    auditFlag: '',
    indexRef: '',
    remark: '',
    cipBegin: 0,
    interestBegin: 0,
    increaseMaterial: 0,
    increaseLabor: 0,
    increaseMachinery: 0,
    increaseInterest: 0,
    increaseOther: 0,
    increaseTotal: 0,
    transferAmount: 0,
    decrease: 0,
    transferOut: 0,
    interestDec: 0,
    cipEnd: 0,
    interestEnd: 0,
    adjustBegin: 0,
    increaseAdj: 0,
    transferAdj: 0,
    decreaseAdj: 0,
    interestOpenAdj: 0,
    interestIncAdj: 0,
    interestDecAdj: 0,
    adjustEnd: 0,
    aje: 0,
    rje: 0,
    unadjustedEnd: 0,
    beginAudited: 0,
    increaseAudited: 0,
    transferAudited: 0,
    decreaseAudited: 0,
    endAudited: 0,
    interestBeginAud: 0,
    interestIncAud: 0,
    interestDecAud: 0,
    interestEndAud: 0,
    transferDate: '',
    transferToH1: '',
    transferTo: '',
    remainingCip: 0,
    impairmentBegin: 0,
    impairmentIncrease: 0,
    impairmentDecrease: 0,
    impairmentEnd: 0,
    impairOpenAdj: 0,
    impairIncAdj: 0,
    impairDecAdj: 0,
    impairBeginAud: 0,
    impairIncAud: 0,
    impairDecAud: 0,
    impairEndAud: 0,
    netBeginUnadj: 0,
    netBeginAud: 0,
    netEndUnadj: 0,
    netEndAud: 0,
    netValue: 0,
  }
  _recalcFormulas(row)
  return row
}

/**
 * 致同公式对齐：
 * Q = J+L−N−O；R = K+M−P
 * Z = J+S … AG = Z+AB−AD−AE；AH = AA+AC−AF
 * AL = AI+AJ−AK；AS = AP+AQ−AR
 * AT/AU/AV/AW 净值
 *
 * @formula 期末未审 + 账项调整
 * @name 期末审定
 * @category 计算
 * @sheet H2-2
 * @id h2-2.end-audited
 * @order 20
 * @source 明细审定滚动：期初审定 + 审定增加 − 审定减少（含转固），逐行重算（_recalcFormulas、endAudited）
 *
 * @formula 期初资本化利息 + 本期资本化利息
 * @name 资本化利息期末
 * @category 计算
 * @sheet H2-2
 * @id h2-2.capitalized-interest-end
 * @order 30
 * @source 累计资本化利息 = 期初 + 本期资本化 − 转出，随明细行重算并入在建工程成本（_recalcFormulas、interestEnd）
 */
function _recalcFormulas(row: H2DetailRow): void {
  row.increaseTotal =
    _getNum(row.increaseMaterial) +
    _getNum(row.increaseLabor) +
    _getNum(row.increaseMachinery) +
    _getNum(row.increaseInterest) +
    _getNum(row.increaseOther)

  const otherDec = _otherDecrease(row)

  // 未审期末原值 = 期初 + 增加 − 转固 − 其他减少
  row.cipEnd = calcCipEndBalance(
    _getNum(row.cipBegin),
    row.increaseTotal,
    otherDec,
    _getNum(row.transferAmount),
  )
  row.unadjustedEnd = row.cipEnd
  row.remainingCip = row.cipEnd

  row.interestEnd =
    _getNum(row.interestBegin) +
    _getNum(row.increaseInterest) -
    _getNum(row.interestDec)

  // 审定原值
  row.beginAudited = _getNum(row.cipBegin) + _getNum(row.adjustBegin)
  row.increaseAudited = row.increaseTotal + _getNum(row.increaseAdj)
  row.transferAudited = _getNum(row.transferAmount) + _getNum(row.transferAdj)
  row.decreaseAudited = otherDec + _getNum(row.decreaseAdj)
  row.endAudited = calcCipEndBalance(
    row.beginAudited,
    row.increaseAudited,
    row.decreaseAudited,
    row.transferAudited,
  )

  row.interestBeginAud = _getNum(row.interestBegin) + _getNum(row.interestOpenAdj)
  row.interestIncAud = _getNum(row.increaseInterest) + _getNum(row.interestIncAdj)
  row.interestDecAud = _getNum(row.interestDec) + _getNum(row.interestDecAdj)
  row.interestEndAud = row.interestBeginAud + row.interestIncAud - row.interestDecAud

  // 减值
  row.impairmentEnd =
    _getNum(row.impairmentBegin) +
    _getNum(row.impairmentIncrease) -
    _getNum(row.impairmentDecrease)
  row.impairBeginAud = _getNum(row.impairmentBegin) + _getNum(row.impairOpenAdj)
  row.impairIncAud = _getNum(row.impairmentIncrease) + _getNum(row.impairIncAdj)
  row.impairDecAud = _getNum(row.impairmentDecrease) + _getNum(row.impairDecAdj)
  row.impairEndAud = row.impairBeginAud + row.impairIncAud - row.impairDecAud

  // 净值
  row.netBeginUnadj = _getNum(row.cipBegin) - _getNum(row.impairmentBegin)
  row.netBeginAud = row.beginAudited - row.impairBeginAud
  row.netEndUnadj = row.cipEnd - row.impairmentEnd
  row.netEndAud = row.endAudited - row.impairEndAud
  row.netValue = row.netEndAud

  // D 列与模板同口径（比值）：审定期末余额 / 预算；「累计投入」只用于单位造价
  row.completionRate = calcBudgetInputRatio(row.endAudited, _getNum(row.budget))

  const area = _getNum(row.area)
  row.unitCost = area > 0 ? _getNum(row.accumulatedInput) / area : null

  // 同步旧字段 transferTo
  if (row.transferToH1 && !row.transferTo) row.transferTo = row.transferToH1
  if (row.transferTo && !row.transferToH1) row.transferToH1 = row.transferTo
}

function _normalizeRow(raw: any): H2DetailRow {
  const row = _createEmptyRow(_str(raw.name))
  row.rowId = raw.rowId ?? row.rowId
  row.projectCode = _str(raw.projectCode)
  row.budget = _getNum(raw.budget)
  row.startDate = _str(raw.startDate)
  row.plannedEndDate = _str(raw.plannedEndDate)
  row.actualEndDate = _str(raw.actualEndDate)
  row.accumulatedInput = _getNum(raw.accumulatedInput)
  row.fundSource = _str(raw.fundSource)
  row.capRate = raw.capRate != null && raw.capRate !== '' ? Number(raw.capRate) : null
  row.category = _str(raw.category)
  row.projectStatus = _str(raw.projectStatus) || '在建'
  row.approvalDocNo = _str(raw.approvalDocNo)
  row.contractNo = _str(raw.contractNo)
  row.contractor = _str(raw.contractor)
  row.supervisor = _str(raw.supervisor)
  row.area = raw.area != null && raw.area !== '' ? Number(raw.area) || null : null
  row.progressNote = _str(raw.progressNote)
  row.isMortgaged = _str(raw.isMortgaged)
  row.auditFlag = _str(raw.auditFlag)
  row.indexRef = _str(raw.indexRef)
  row.remark = _str(raw.remark)

  row.cipBegin = _getNum(raw.cipBegin)
  row.interestBegin = _getNum(raw.interestBegin)
  row.increaseMaterial = _getNum(raw.increaseMaterial)
  row.increaseLabor = _getNum(raw.increaseLabor)
  row.increaseMachinery = _getNum(raw.increaseMachinery ?? raw.increaseExpense)
  row.increaseInterest = _getNum(raw.increaseInterest)
  row.increaseOther = _getNum(raw.increaseOther)
  row.transferAmount = _getNum(raw.transferAmount ?? raw.decreaseTransfer)
  // 🔴 载入期把 @deprecated 的 `transferOut` **一次性并进** `decrease`（幂等）。
  //
  // 为什么在这里做而不是「读取时累加」：`transferOut` 原本靠 `_otherDecrease()` 在
  // 每次读取时与 `decrease` 相加，于是「其他减少」这个口径同时存在两个字段 ——
  // 双向回写时模板只有 `O 其他减少` 一格，投影只能落一个字段，另一个字段的金额会
  // 静默消失在两侧差额里（H2-GAP-2）。
  //
  // 归并的三条依据（不是猜）：
  //   ① 该字段自带 `@deprecated 并入 decrease`，代码自己已宣布要合并；
  //   ② 全仓按值 grep：**零 UI 写入点** —— 只在 `_normalizeRow` 读回、`_persist` 原样写出，
  //      没有任何 v-model / 导入 / 预填会给它赋值；
  //   ③ 真库现算：`H2-2-rows` **0 行**，且全表 `remark LIKE '%transferOut%'` 只命中
  //      G1 与 H3 披露两处同名字段（均为 0 / 空串），H2 上下文零数据。
  //
  // ⇒ 归并后 `transferOut` 恒 0，`其他减少 == decrease` 单一口径，
  //   模板 `O` 与 `decrease` 变成 1:1，H2-GAP-2 从根上消失（不是被文档绕开）。
  //   仍保留字段本身（恒 0）并继续落库，是为了不破坏可能存在的旧读取方；
  //   若某个环境真有历史非零值，这里会把它**加进** `decrease` 而不是丢掉。
  row.decrease =
    _getNum(raw.decrease ?? raw.decreaseOther ?? raw.decreaseDisposal)
    + _getNum(raw.transferOut)
  row.transferOut = 0
  row.interestDec = _getNum(raw.interestDec)

  row.adjustBegin = _getNum(raw.adjustBegin)
  row.increaseAdj = _getNum(raw.increaseAdj)
  row.transferAdj = _getNum(raw.transferAdj)
  row.decreaseAdj = _getNum(raw.decreaseAdj)
  row.interestOpenAdj = _getNum(raw.interestOpenAdj)
  row.interestIncAdj = _getNum(raw.interestIncAdj)
  row.interestDecAdj = _getNum(raw.interestDecAdj)
  row.adjustEnd = _getNum(raw.adjustEnd)
  row.aje = _getNum(raw.aje)
  row.rje = _getNum(raw.rje)

  row.transferDate = _str(raw.transferDate)
  row.transferToH1 = _str(raw.transferToH1 || raw.transferTo)
  row.transferTo = _str(raw.transferTo || raw.transferToH1)

  row.impairmentBegin = _getNum(raw.impairmentBegin)
  row.impairmentIncrease = _getNum(raw.impairmentIncrease)
  row.impairmentDecrease = _getNum(raw.impairmentDecrease)
  row.impairOpenAdj = _getNum(raw.impairOpenAdj)
  row.impairIncAdj = _getNum(raw.impairIncAdj)
  row.impairDecAdj = _getNum(raw.impairDecAdj)

  // 旧数据若只存了 beginAudited、根本没有 adjustBegin 键，反推期初调整额。
  // 🔴 只认「键不存在」：调整为 0 是合法录入（OO 侧清空调整、而存库的 beginAudited 是上一版
  //    公式缓存值时，原先的「为 0 就反推」会把用户清掉的调整算回来，表单与模板 Z=J+S 不同）。
  if (raw.adjustBegin === undefined && raw.beginAudited != null) {
    const implied = _getNum(raw.beginAudited) - row.cipBegin
    if (Math.abs(implied) > 0.005) row.adjustBegin = implied
  }

  _recalcFormulas(row)
  return row
}

/**
 * 纯归一化入口（供判据调用）—— 把 store 里的原始行数组归一成 `H2DetailRow[]`。
 *
 * 🔴 导出它的唯一理由是让 **H2-GAP-2 的根治不变量可被单测钉住**：
 * `transferOut` 载入期并进 `decrease` 且置 0、幂等、期末余额只吃并好的 `decrease`。
 * 这三件事都发生在 `_normalizeRow` 内，不导出就只能靠构造整个 composable + mock
 * `allResponses` 去间接验证 —— 那样判据会被 store 读写细节稀释。
 * 同循环 `useH6Detail` 也以同样方式导出纯函数 `applyH62BalanceFormulas`。
 *
 * 本函数**不碰 store、不发请求**，是 `_normalizeRow` 的薄封装。
 */
export function normalizeH2DetailRows(raws: readonly unknown[]): H2DetailRow[] {
  return raws.map((r) => _normalizeRow(r))
}

function _emptySubtotal(): H2DetailRow {
  const row = _createEmptyRow('合计')
  row.rowId = 'row-subtotal'
  row.projectStatus = ''
  return row
}

// ─── Composable ──────────────────────────────────────────────────────────────

export function useH2Detail(options: {
  wpId: Ref<string>
  projectId: Ref<string>
  allResponses: Ref<Map<string, any>>
  isReadonly: Ref<boolean>
  onSave?: (itemId: string, value: any) => void
}) {
  const rows = ref<H2DetailRow[]>([])
  const auditNote = ref('')
  const auditConclusion = ref('')
  const selectedRowId = ref<string | null>(null)

  function _getJson(itemId: string): any {
    const item = options.allResponses.value.get(itemId)
    if (!item) return null
    const raw = item.remark ?? item.conclusion
    if (!raw) return null
    try { return JSON.parse(raw) } catch { return null }
  }

  function _getString(itemId: string): string {
    const item = options.allResponses.value.get(itemId)
    return (item?.remark ?? item?.conclusion ?? '') as string
  }

  function initFromAllResponses(): void {
    const data = _getJson(ROWS_KEY)
    if (Array.isArray(data) && data.length > 0) {
      rows.value = data.map(_normalizeRow)
    } else {
      rows.value = []
    }
    auditNote.value = _getString(NOTE_KEY)
    auditConclusion.value = _getString(CONCLUSION_KEY)
  }

  watch(options.allResponses, () => initFromAllResponses(), { immediate: true })

  const subtotalRow: ComputedRef<H2DetailRow> = computed(() => {
    const subtotal = _emptySubtotal()
    for (const field of NUMERIC_FIELDS) {
      ;(subtotal as any)[field] = calcSubtotal(rows.value.map(r => _getNum(r[field])))
    }
    subtotal.name = '合计'
    // 进度/单位造价不按 SUM 展示
    subtotal.completionRate = null
    subtotal.unitCost = null
    subtotal.capRate = null
    return subtotal
  })

  /**
   * 与 H2-1 交叉验证：优先用审定期末
   *
   * @formula H2-2 期末合计 − H2-1 审定合计
   * @name H2-2 ↔ H2-1 交叉验证
   * @category logic_check
   * @sheet H2-2
   * @id h2-2.cross-validation-h1
   * @order 60
   * @source 明细↔审定勾稽（crossValidationH1）
   */
  const crossValidationH1: ComputedRef<{
    diff: number
    isMatch: boolean
    detailTotal: number
    h1Total: number
  }> = computed(() => {
    const resp = options.allResponses.value.get('H2-1-rows')
    const raw = resp?.remark ?? resp?.conclusion
    let h1AuditedTotal = 0
    if (raw) {
      try {
        const h1Rows = JSON.parse(raw)
        if (Array.isArray(h1Rows)) {
          for (const r of h1Rows) {
            h1AuditedTotal += _getNum(r.endAudited) || (_getNum(r.endUnadjusted) + _getNum(r.endAdjustment))
          }
        }
      } catch { /* ignore */ }
    }
    const detailTotal = subtotalRow.value.endAudited
    const diff = detailTotal - h1AuditedTotal
    return {
      diff,
      isMatch: Math.abs(diff) < 0.01,
      detailTotal,
      h1Total: h1AuditedTotal,
    }
  })

  const overBudgetRowIds: ComputedRef<Set<string>> = computed(() => {
    const ids = new Set<string>()
    for (const row of rows.value) {
      if (row.completionRate != null && row.completionRate > 1) ids.add(row.rowId)
    }
    return ids
  })

  function addRow(name: string): void {
    if (options.isReadonly.value) return
    if (!name || !name.trim()) return
    rows.value.push(_createEmptyRow(name.trim()))
    _persist()
  }

  function removeRow(rowId: string): void {
    if (options.isReadonly.value) return
    const idx = rows.value.findIndex(r => r.rowId === rowId)
    if (idx === -1) return
    rows.value.splice(idx, 1)
    if (selectedRowId.value === rowId) selectedRowId.value = null
    _persist()
  }

  function updateCell(rowId: string, field: string, value: any): void {
    if (options.isReadonly.value) return
    const row = rows.value.find(r => r.rowId === rowId)
    if (!row) return
    if (FORMULA_FIELDS.has(field)) return

    if (TEXT_FIELDS.has(field)) {
      ;(row as any)[field] = String(value ?? '')
      if (field === 'transferTo') row.transferToH1 = row.transferTo
      if (field === 'transferToH1') row.transferTo = row.transferToH1
    } else {
      ;(row as any)[field] = _getNum(value)
    }
    _recalcFormulas(row)
    _persist()
  }

  function selectRow(rowId: string | null): void {
    selectedRowId.value = rowId
  }

  function saveNote(note: string): void {
    auditNote.value = note
    options.onSave?.(NOTE_KEY, note)
  }

  function saveConclusion(conclusion: string): void {
    auditConclusion.value = conclusion
    options.onSave?.(CONCLUSION_KEY, conclusion)
  }

  function applyConclusionTemplate(key: 'A' | 'B' | 'C'): void {
    if (options.isReadonly.value) return
    saveConclusion(H2_2_CONCLUSION_TEMPLATES[key])
  }

  function _persist(): void {
    if (!options.onSave) return
    const toPersist = rows.value.map(r => ({
      rowId: r.rowId,
      name: r.name,
      projectCode: r.projectCode,
      budget: r.budget,
      startDate: r.startDate,
      plannedEndDate: r.plannedEndDate,
      actualEndDate: r.actualEndDate,
      accumulatedInput: r.accumulatedInput,
      fundSource: r.fundSource,
      capRate: r.capRate,
      category: r.category,
      projectStatus: r.projectStatus,
      approvalDocNo: r.approvalDocNo,
      contractNo: r.contractNo,
      contractor: r.contractor,
      supervisor: r.supervisor,
      area: r.area,
      progressNote: r.progressNote,
      isMortgaged: r.isMortgaged,
      auditFlag: r.auditFlag,
      indexRef: r.indexRef,
      remark: r.remark,
      cipBegin: r.cipBegin,
      interestBegin: r.interestBegin,
      increaseMaterial: r.increaseMaterial,
      increaseLabor: r.increaseLabor,
      increaseMachinery: r.increaseMachinery,
      increaseInterest: r.increaseInterest,
      increaseOther: r.increaseOther,
      transferAmount: r.transferAmount,
      decrease: r.decrease,
      transferOut: r.transferOut,
      interestDec: r.interestDec,
      adjustBegin: r.adjustBegin,
      increaseAdj: r.increaseAdj,
      transferAdj: r.transferAdj,
      decreaseAdj: r.decreaseAdj,
      interestOpenAdj: r.interestOpenAdj,
      interestIncAdj: r.interestIncAdj,
      interestDecAdj: r.interestDecAdj,
      adjustEnd: r.adjustEnd,
      aje: r.aje,
      rje: r.rje,
      // 持久化审定结果，便于下游直接读取
      beginAudited: r.beginAudited,
      endAudited: r.endAudited,
      transferDate: r.transferDate,
      transferToH1: r.transferToH1,
      transferTo: r.transferTo || r.transferToH1,
      impairmentBegin: r.impairmentBegin,
      impairmentIncrease: r.impairmentIncrease,
      impairmentDecrease: r.impairmentDecrease,
      impairOpenAdj: r.impairOpenAdj,
      impairIncAdj: r.impairIncAdj,
      impairDecAdj: r.impairDecAdj,
      impairEndAud: r.impairEndAud,
      netEndAud: r.netEndAud,
    }))
    options.onSave(ROWS_KEY, toPersist)
  }

  return {
    rows,
    auditNote,
    auditConclusion,
    selectedRowId,
    subtotalRow,
    crossValidationH1,
    overBudgetRowIds,
    addRow,
    removeRow,
    updateCell,
    selectRow,
    saveNote,
    saveConclusion,
    applyConclusionTemplate,
    initFromAllResponses,
  }
}

export default useH2Detail
