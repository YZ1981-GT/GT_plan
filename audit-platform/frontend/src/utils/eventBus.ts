/**
 * eventBus — 全局事件总线（mitt）
 *
 * 替代 CustomEvent + document/window.dispatchEvent，提供：
 * - 类型安全（Events 映射表 → IDE 自动补全）
 * - 自动清理（onUnmounted 中 off 即可，无需 removeEventListener）
 * - 零 _redispatched 补丁
 *
 * @see design.md D1
 */
import mitt from 'mitt'
import type { SSEEventType } from '@/types/sse'
import type { CanonicalWorkpaperLocation } from '@/shared/contracts/gc0'
import type { WorkpaperCapabilitySnapshot } from '@/shell/formula/workpaperCapabilitySnapshot'
import type { FormulaManagerSession } from '@/shell/formula/openFormulaManagerCommand'
import type { QueryEntryRequest } from '@/components/query/queryEntryContext'
import type { ConfirmationCompletedPayload } from '@/components/workpaper/confirmation/coordination/emitConfirmationCompleted'

// Re-export SSEEventType for convenience
export type { SSEEventType } from '@/types/sse'

// ─── 事件载荷类型 ─────────────────────────────────────────────────────────────

/** 公式保存/应用 */
export interface FormulaChangedPayload {
  action: 'saved' | 'applied' | 'refreshed'
}

/** 准则切换 */
export interface StandardChangePayload {
  standard: 'soe' | 'listed'
}

/** 四栏切换 */
export interface FourColSwitchPayload {
  tab?: string
  /**
   * 布局延迟转发给目录的那一次（目录可能刚随四栏模式挂载，第一次没收到）。
   * 布局自己不再处理带此标记的事件 —— 否则它收到自己转发的事件又转发一次，每 150 ms 重发、永不停止。
   */
  _relayed?: boolean
}

/** 打开公式管理器 */
export interface OpenFormulaManagerPayload {
  nodeKey?: string
  wpId?: string
  projectId?: string
  year?: number
  wpCode?: string
  sheetName?: string
  /**
   * 宿主工作簿实际拥有的 sheet 编码（来自 render-config，运行时权威）。
   *
   * 🔴 跨循环共享 sheet（D2 页里的 D0-1~D0-8 函证表、E1 里的 E26A 等）在 ACNR
   * 目录中的 `parent_wp_code` 是它的原生工作簿（D0），不等于宿主 wp_code（D2）。
   * 只靠 wp_code 前缀推断归属会把这些页判成「不属于本底稿」⇒ 定位失败后静默退成
   * 全册视图。故由入口下发真实 sheet 集，公式中心不再猜。
   */
  sheetCodes?: string[]
  /**
   * 公式中心作用域。合并工作底稿等无 wpId 的入口必须显式声明，
   * 否则全局挂载层会把它误判为报表域。
   */
  scope?: 'note' | 'consol_note' | 'consol_worksheet' | 'consol_report' | 'report' | 'tb' | 'workpaper'
  /** 合并/单体公式所用模板版别；公式中心只归一为 soe / listed。 */
  templateType?: 'soe' | 'listed' | string
  /** 附注公式入口的当前章节编号与标题。 */
  noteSection?: string
  noteSectionTitle?: string
  /** 报表/试算入口当前选中的报表类型，用于公式中心定位对应节点。 */
  initialReportType?: string
  /** 统一公式管理入口的上下文类型与 canonical session。 */
  contextKind?: 'workpaper' | 'scope'
  canonicalLocation?: CanonicalWorkpaperLocation
  capabilitySnapshot?: WorkpaperCapabilitySnapshot
  formulaSession?: FormulaManagerSession
  readOnly?: boolean
  /** 模板详情深链：打开项目公式管理器并自动进入指定模板订阅弹窗。 */
  templateId?: string
  templateAction?: 'subscribe'
  templateDomain?: string
}

/**
 * 打开行名对齐确认弹窗（formula-row-name-alignment-confirmation Task 9/11）。
 * 由底稿级刷新入口在检测到 unmatched/ambiguous 行时 emit，携带定位上下文与逐行 wire。
 */
export interface OpenRowNameAlignmentPayload {
  wpId: string
  projectId: string
  year: number
  wpCode: string
  sheetCode: string
  datasetId?: string | null
  /** 后端 /row-name-alignment 返回的逐行 wire（含 match_state / candidates）。 */
  rows: RowNameAlignmentRowWire[]
}

/** 单行名称对齐 wire（与后端 build_alignment_wire 固定字段一致）。 */
export interface RowNameAlignmentRowWire {
  row_key: string
  match_state: 'auto_matched' | 'ambiguous' | 'unmatched' | 'user_confirmed'
  candidates: RowNameAlignmentCandidateWire[]
  target_identity: RowNameAlignmentTargetWire[]
  amount: string | null
  similarity: number | null
  source_kind: string | null
  confirmed_by: string | null
  confirmed_at: string | null
  mapping_version: number | null
  stale_reason: string | null
  /** 前端补充：行的展示标签（后端 wire 不含，入口收集时带上供弹窗显示）。 */
  row_label?: string
}

export interface RowNameAlignmentTargetWire {
  source_kind: string
  account_code: string
  aux_type: string | null
  aux_name: string
  dimension_key: string
  dataset_id: string | null
}

export interface RowNameAlignmentCandidateWire {
  target_identity: RowNameAlignmentTargetWire
  display_name: string
  amount: string
  similarity: number
  source_kind: string
}

/** 合并树节点选择（节点来自后端三码推导的企业树） */
export interface ConsolTreeSelectPayload {
  companyCode?: string
  label?: string
  /** 树内唯一键 {企业代码}:{角色}；差额节点据此打开差额分录面板 */
  nodeKey?: string
  /** consol / consol_elim / parent / hq / branch_elim / subsidiary / branch */
  role?: string
  /** aggregate / elim / data */
  kind?: string
  isReport?: boolean
  reportType?: string
  switchTab?: string
}

/** 四栏 catalog 选择 */
export interface ConsolCatalogSelectPayload {
  type: string
  reportType?: string
  sectionId?: string
  title?: string
  standard?: string
  label?: string
}

/** 合并主体刷新 */
export interface ConsolRefreshEntityPayload {
  companyCode: string
  companyName: string
  /** 树内稳定节点身份；同一企业不同角色不可混用缓存 */
  nodeKey: string
  types: string[]
}

/** 合并一键刷新完成 / 企业树变化（通知各 tab 刷新缓存）；中栏重读企业树不依赖年度 ⇒ 年度未就绪时为 null */
export interface ConsolRefreshDonePayload {
  projectId: string
  year: number | null
}

/**
 * 合并页当前节点（spec consol-autotree-linkage-closure R7.1）：合并页只保留布局中栏一棵企业树，
 * 组织图 / 树形列表 / 试算页 / 差额表切换节点后由合并页广播，中栏据此同步高亮。
 */
export interface ConsolCurrentNodePayload {
  projectId: string
  nodeKey: string | null
}

/** 合并树汇总 */
export interface ConsolTreeAggregatePayload {
  mode: 'direct' | 'custom'
  companyCode: string
  companyName: string
  /** 右键的节点；与附注页当前单位不同时不汇总（表格显示的是当前单位的附注） */
  nodeKey?: string
}

/** 附注全审 */
export interface ConsolNoteAuditAllPayload {
  standard: string
}

/** 模板应用（新增表样后触发地址注册表刷新） */
export interface TemplateAppliedPayload {
  configType: string
  projectId?: string
}

/** SSE 同步状态事件 */
export interface SyncEventPayload {
  event_type: SSEEventType
  project_id?: string
  year?: number
  account_codes?: string[]
  /** 编辑锁强抢事件常带字段 */
  wp_id?: string
  new_holder_id?: string
  new_holder_name?: string
  previous_holder_id?: string
  extra?: {
    source_event?: string
    handler?: string
    error?: string
    [key: string]: any
  }
  /** 允许其他事件类型携带自有顶层字段（弱约束 escape hatch） */
  [key: string]: any
}

/** 底稿解析完成（上传→解析→试算表联动） */
export interface WorkpaperParsedPayload {
  projectId: string
  wpId: string
}

/** 底稿保存完成（触发附注自动同步） */
export interface WorkpaperSavedPayload {
  projectId: string
  wpId: string
  year?: number
}

/** 重要性水平变更（触发试算表 exceeds_materiality 刷新） */
export interface MaterialityChangedPayload {
  projectId: string
  year?: number
}

/** 年度切换（R8-S1-04：全局年度上下文） */
export interface YearChangedPayload {
  projectId: string
  year: number
  previousYear?: number
}

/** 底稿单元格定位（R8-S2-02：自检失败项 → Univer 定位 / wp-locate-foundation: 穿透定位） */
export interface WorkpaperLocateCellPayload {
  wpId: string
  sheetName?: string
  cellRef: string
  /** wp-locate-foundation 扩展字段：componentType 辅助定位策略选择 */
  componentType?: string
  /** 目标值（辅助定位） */
  value?: string
  /** 人类可读标签 */
  label?: string
  /** 底稿编码（如 D2-1） */
  wpCode?: string
}

/** 复核标记变更（Foundation Task 2.9：触发循环徽章刷新） */
export interface ReviewMarkChangedPayload {
  projectId: string
  wpId: string
}

// ─── E1 Sprint 2 新增事件类型 ───────────────────────────────────────────────

/** 试算表变更（E1 Sprint 2 Task 2.33: 触发 prefill 重取） */
export interface TrialBalanceUpdatedPayload {
  projectId: string
  year?: number
}

/** 调整分录变更（触发 AJE/RJE 重取） */
export interface AdjustmentSavedPayload {
  projectId: string
  year?: number
  adjustmentId?: string
}

/** 项目信息变更（触发表头重填） */
export interface ProjectUpdatedPayload {
  projectId: string
  changedFields?: string[]
}

/** 函证回函（E1-3 标记已函证） */
export interface ConfirmationReceivedPayload {
  projectId: string
  confirmationId?: string
  accountCode?: string
}

/** 函证底稿更新（H0/D0/F0 等函证 sheet 保存后通知兄弟 sheet 刷新） */
export interface ConfirmationUpdatedPayload {
  projectId: string
  wpCode: string
  /** 源底稿 ID */
  wpId?: string
  /** 触发时间戳 */
  timestamp: number
}

/** 上年数据导入（PREV 公式重取） */
export interface PriorYearImportedPayload {
  projectId: string
  year: number
}

/** 复核记录已解决（E1 Sprint 2 Task 2.13） */
export interface ReviewRecordResolvedPayload {
  projectId?: string
  reviewRecordId: string
  wpId?: string
}

/** 签字已创建（E1 Sprint 2 Task 2.29） */
export interface SignatureCreatedPayload {
  projectId?: string
  objectType: string
  objectId: string
  signerId: string
}

/** 程序状态变更（E1 Sprint 2 Task 2.13） */
export interface ProcedureStatusChangedPayload {
  projectId: string
  wpId: string
  sheetKey: string
  row: string
  status: string
}

/** 跨底稿引用更新（D 销售循环 F6: D0→D2 反向回填 / H-F8: H9→H8 租赁回填） */
export interface CrossRefUpdatedPayload {
  projectId: string
  targetWpCode?: string
  sourceWpCode?: string
  refId?: string
}

// ─── 四栏附注联动事件 ──────────────────────────────────────────────────────────

/** 四栏目录附注章节点击（FourColumnCatalog → DisclosureEditor） */
export interface CatalogNoteSelectPayload {
  noteSection: string
}

/** 附注编辑器章节变更反向通知（DisclosureEditor → FourColumnCatalog） */
export interface NoteSectionChangedPayload {
  noteSection: string
}

// ─── C2~C15 控制测试结论联动（c-control-test-refresh Task 5.1） ──────────────

/**
 * C2~C15 控制测试循环结论变更（GtCControlTest → B50 风险评估订阅）。
 * 铁律：仅在结论实际变更（新旧值不同）时发布（Requirement 7.2/7.3）。
 */
export interface ControlTestConcludedPayload {
  /** 底稿编码 C2~C15 */
  wpCode: string
  /** 循环名称（如"销售与收款循环"） */
  cycleName: string
  /** 新结论值 */
  conclusion: string
  /** 缺陷摘要（有缺陷时为描述，否则为空） */
  defectSummary: string
}

// ─── 事件映射表 ───────────────────────────────────────────────────────────────

export type Events = {
  // 布局 & 公式
  'formula-changed': FormulaChangedPayload
  'standard-change': StandardChangePayload
  'four-col-switch': FourColSwitchPayload
  'open-formula-manager': OpenFormulaManagerPayload
  'open-row-name-alignment': OpenRowNameAlignmentPayload
  'row-name-alignment:confirmed': { wpId: string; sheetCode: string }

  // 合并模块通信
  'consol-tree-select': ConsolTreeSelectPayload
  'consol-catalog-select': ConsolCatalogSelectPayload
  'consol-refresh-entity': ConsolRefreshEntityPayload
  'consol-refresh-done': ConsolRefreshDonePayload
  'consol-tree-aggregate': ConsolTreeAggregatePayload
  'consol-note-audit-all': ConsolNoteAuditAllPayload
  /** 他人确认了合并附注明细映射 / 提升了映射模板（ConsolidationIndex 收 SSE 后转发，ConsolNoteTab 显示横幅） */
  'consol-note-mapping-changed': void
  /** 合并页当前节点变化（中栏企业树同步高亮）；中栏挂载时发 request，合并页回一次当前值 */
  'consol-current-node': ConsolCurrentNodePayload
  'consol-current-node-request': void
  /** 打开差额户的差额分录面板（中栏右键 / 上下文条「📝 差额分录」，差额户点击不再自动弹出） */
  'consol-open-elim-panel': { nodeKey: string }
  /** 中栏「重新推送」：由合并页统一排队推送（与过期横幅同一入口） */
  'consol-request-push': void
  /** 打开「企业树版本」弹窗 */
  'consol-open-scope-confirm': void

  // 模板 & 地址注册表
  'template-applied': TemplateAppliedPayload

  // SSE 同步状态
  'sse:sync-event': SyncEventPayload
  'sse:sync-failed': SyncEventPayload
  'sse:disconnected': void
  /** 项目切换时清理项目级状态。 */
  'project:reset': { reason: string; projectId: string }
  /** 账表导入已提交：导入进度轮询立即查一次（没有任务时轮询降到 30 秒，见 useAdaptivePoll） */
  'ledger-import:submitted': { projectId: string }

  // 底稿生命周期
  'workpaper:parsed': WorkpaperParsedPayload
  'workpaper:saved': WorkpaperSavedPayload
  'workpaper:locate-cell': WorkpaperLocateCellPayload

  // 复核标记变更（Foundation Task 2.9）
  'review-mark:changed': ReviewMarkChangedPayload

  // 附件上传完成（c-control-test-popup-enhance Task 12.1：通知 OCR 附件缓存刷新列表）
  'attachment:uploaded': { wpId?: string; projectId?: string } | void

  // 重要性水平
  'materiality:changed': MaterialityChangedPayload

  // 联动总线 stale 事件（Sprint 4 Task 4.7）
  'linkage:stale-changed': { project_id: string; affected_modules: string[]; total_affected: number }

  // D~N 实质性程序审定数变更（Adjudication → TB回写 + 附注刷新）
  'substantive:adjudicated': {
    accountCode?: string
    auditedAmount?: number
    wpCode?: string
    timestamp?: number
    /** H2 兼容 / CIP 桥接扩展字段 */
    wp_code?: string
    account_codes?: string[]
    audited_amount?: number
    begin_audited?: number
    end_audited?: number
    impair_audited?: number
    begin_impair_audited?: number
    net_audited?: number
    projectId?: string
    cip?: {
      endBook?: number
      endImpairment?: number
      beginBook?: number
      beginImpairment?: number
    }
    [key: string]: any
  }

  /** G3-3 确认回写 → G3-1 账项调整汇总 */
  'g3:adjustment-confirmed': {
    accountCode: string
    netAJE: number
    netRJE: number
    rowCount: number
  }

  // 附注文本更新（Disclosure → Adjudication 双向同步）
  'disclosure:note-text-updated': {
    wpCode: string
    section?: string
    timestamp: number
    accountCode?: string
    text?: string
    projectId?: string
    wpId?: string
    sectionId?: string
    sectionIds?: string[]
    variant?: 'listed' | 'soe'
  }

  // D4 价格分析异常回标上游（D4-10 客户价格 / D4-11 产品价格 → D4-2 主营明细行标记）
  // spec: d4-price-analysis-writeback-linkage / Req 4。幂等：items 为该表当前全部异常项，
  // 接收端按 targetKey 覆盖标记集合（非追加），空数组 = 清除该来源全部标记。
  'd4:price-abnormal': {
    /** 来源底稿：D4-10（客户价格）/ D4-11（产品价格） */
    wpCode: 'D4-10' | 'D4-11'
    /** 回标目标维度：客户名 / 产品品种 */
    targetKey: 'customer' | 'product'
    /** 当前全部异常项（name = 客户名/品种，diffPct = 最大差异率） */
    items: Array<{ name: string; diffPct: number }>
    timestamp?: number
  }

  // H5 折耗分配 → D5 营业成本
  'depletion:allocated': {
    wp_code: string
    totalDepletion: number
    allocations: Array<{ costCenter: string; amount: number }>
    timestamp: number
  }

  // 减值计提 → K11 资产减值损失（经 crossWpEventBridge 双通道；各源底稿金额字段名不一，桥接时互填）
  'impairment:calculated': {
    wpCode?: string
    wp_code?: string
    totalRequiredProvision?: number
    amount?: number
    supplement?: number
    accountCode?: string
    timestamp?: number
    [key: string]: unknown
  }

  // H8 宿主订阅的刷新信号（目前全仓无 eventBus 发布方）
  'tb:updated': void
  'h9:liability-updated': void
  'h9:lease-payment-updated': void

  // useStaleSummaryFull 订阅的细粒度事件（payload 不强约束，由 SSE bridge / 业务方按需 emit）
  'adjustment:created': {
    wpCode: string
    timestamp: number
    [key: string]: any
  } | void
  'a13:push-misstatement': {
    wpCode?: string
    timestamp?: number
    items?: unknown[]
    [key: string]: any
  } | void
  'adjustment:updated': void
  'adjustment:deleted': void
  /** SSE bridge: 后端 broadcast_raw 复核状态变更 → 前端 mitt（大厅/底稿刷新） */
  'adjustment:review-changed': { projectId: string; year?: number; entry_group_id?: string; new_status?: string }
  /** SSE bridge: 客户已入账状态变更 → 大厅/底稿刷新 */
  'adjustment:client-booking-changed': { projectId: string; year?: number; entry_group_id?: string; action?: string }
  /** SSE bridge: 最终财务处理变更 → 大厅/底稿刷新 */
  'adjustment:treatment-changed': { projectId: string; year?: number; entry_group_id?: string; action?: string }
  /** SSE bridge: 后端 broadcast_raw 底稿同步到达 → 前端 mitt（大厅刷新） */
  'adjustment:sync-arrived': { projectId: string; year?: number; wp_code?: string }
  'dataset:activated': void

  // 全局打开自定义查询（Dashboard 快捷操作 / 侧栏 / 模板页 → ThreeColumnLayout 打开弹窗）
  // entry：业务页行级「按此查询明细」的上下文（W6，ADR-AQL-20；由 queryEntryContext.buildQueryEntry 生成）
  'open-custom-query': {
    tab?: 'basic' | 'advanced'; source?: string; project_id?: string; entry?: QueryEntryRequest
  } | undefined

  // 年度切换（R8-S1-04）
  'year:changed': YearChangedPayload

  // E1 Sprint 2 Task 2.33: 数据刷新 6 种事件
  'trial-balance:updated': TrialBalanceUpdatedPayload
  'adjustment:saved': AdjustmentSavedPayload
  'project:updated': ProjectUpdatedPayload
  'confirmation:received': ConfirmationReceivedPayload
  'confirmation:updated': ConfirmationUpdatedPayload
  /** 函证完成回写科目底稿（emitConfirmationCompleted 同时发 window CustomEvent，见其文件头） */
  'confirmation:completed': ConfirmationCompletedPayload
  'prior-year:imported': PriorYearImportedPayload
  'manual-refresh': { projectId?: string; wpId?: string }

  // E1 Sprint 2 Task 2.13/2.29: 程序状态联动
  'review-record:resolved': ReviewRecordResolvedPayload
  'signature:created': SignatureCreatedPayload
  'procedure-status:changed': ProcedureStatusChangedPayload

  // D 销售循环 F6: 跨底稿引用更新（D0→D2 反向回填）
  'cross-ref:updated': CrossRefUpdatedPayload

  // 四栏附注联动（four-panel-note-linkage）
  'catalog:note-select': CatalogNoteSelectPayload
  'note:section-changed': NoteSectionChangedPayload

  // C2~C15 控制测试结论联动（c-control-test-refresh Task 5.1）
  'control:test-concluded': ControlTestConcludedPayload

  // L1 短期借款利息测算联动 L2/L8（l1-short-term-loans Task 3.2）
  'l1:interest-calculated': {
    wpCode: string
    totalInterest: number
    financialExpenseInterest: number
    byContract: Array<{ contractNo: string; interest: number }>
    timestamp: number
  }

  // L3 长期借款利息测算联动 L2/L8（l2-interest-payable Task 6.1）
  'l3:interest-calculated': {
    wpCode: string
    totalInterest: number
    financialExpenseInterest: number
    /** L3-5 利息测算表（useL3InterestCalc）额外带出：测算与账载差异合计 */
    totalDiff?: number
    byContract: Array<{ contractNo: string; interest: number; principal?: number; diff?: number }>
    cross_wp_ref?: string[]
    timestamp: number
  }

  // L4 应付债券实际利率法利息 → L2/L8
  'l4:interest-calculated': {
    wpCode: string
    totalInterest: number
    /** L8 订阅优先取本期利息费用 */
    periodInterest?: number
    timestamp: number
  }

  // L5 未确认融资费用本期摊销 → L8
  'l5:amortization-calculated': {
    wpCode: string
    periodAmortization: number
    timestamp: number
  }

  // M2 外币出资折算差异 → M4 资本公积
  'm2:fx-diff-to-m4': {
    wpCode: string
    totalFxDiff: number
    byInvestor: Array<{ investor: string; fxDiff: number }>
    timestamp: number
  }

  // M5 盈余公积计提 → M6 可供分配利润
  'm5:surplus-accrual': {
    wpCode: string
    statutoryAccrual: number
    discretionaryAccrual: number
    totalAccrual: number
    timestamp: number
  }

  // M6 本年净利润/计提基数 → M5
  'm6:net-profit': {
    wpCode?: string
    netProfit?: number
    /** 弥补以前年度亏损后的计提基数（订阅方优先） */
    accrualBase?: number
    /** 兼容旧载荷 */
    amount?: number
    priorLossOffset?: number
    timestamp?: number
  }

  // M6 分配股利 → M1 应付股利
  'm6:profit-distributed': {
    wpCode: string
    dividendAmount: number
    cashDividend?: number
    stockDividend?: number
    /** 兼容订阅方旧字段名 */
    distributedDividend?: number
    amount?: number
    timestamp: number
  }

  // J3 权益结算股份支付 → M4 资本公积（订阅侧已用）
  'j3:equity-settled': {
    wpCode?: string
    equitySettledAmount?: number
    waitingPeriodAmount?: number
    amount?: number
    timestamp?: number
  }

  // M1 实际宣告股利确认 → M6 核对（订阅侧已用）
  'm1:declared-confirmed': {
    wpCode?: string
    declaredAmount?: number
    amount?: number
    timestamp?: number
  }

  // N2 应交税费计提 → N4 税金及附加
  'tax-accrual:updated': {
    wpCode: string
    accruals: Array<{ tax: string; amount: number }>
    totalAccrual: number
    timestamp: number
  }

  // N1-5 可确认递延税资产合计回填
  'loss-check:recognizable-updated': {
    wpCode: string
    recognizableTotal?: number
    /** 兼容测试/旧载荷 */
    totalRecognizable?: number
    source?: string
    timestamp: number
  }

  // consol-phase1-arch-lock 需求 4.3: 后端返回 423 合并锁定 → 刷新前端锁定态
  'consol-lock:detected': { projectId?: string }

  // disclosure-note-doc-upload-and-batch-fill Task 50：附注正文批量写入成功 → 编辑器来源标记刷新
  'note-text-batch:applied': { projectId: string; year: number }

  // ai-content-pending-target-label：AI 面板采纳成功（新增一条待确认 AI 内容）→ 同项目的待确认横幅重拉
  'ai-content:adopted': { projectId: string }

  // A1 Dashboard 子底稿依赖联动
  'a17-audit-summary-completed': { projectId?: string }
  'a1-11-signing-completed': { projectId?: string }

  // N 税费循环递延所得税联动（n1-deferred-tax-assets / n3-deferred-tax-liabilities Task 6.1）
  'deferred-tax:asset-updated': {
    wpCode: string
    accountCode: string
    auditedAmount: number
    /** 本期变动额 = 期末 - 期初（供N5核对递延所得税费用） */
    periodChange?: number
    change?: number
    source?: string
    timestamp: number
  }
  'deferred-tax:liability-updated': {
    wpCode: string
    accountCode: string
    auditedAmount: number
    periodChange?: number
    change?: number
    source?: string
    timestamp: number
  }

  // N2 出口退税栏6「不予免征和抵扣税额」→ N2-6 进项转出参考值（发布方 useN2ExportRefund；N2TabVatCalc 订阅，
  // 未同时打开时 N2-6 恢复数据读持久化键 N2-6-non-deductible-from-export）
  'export-refund:non-deductible-updated': {
    total: number
    wpCode: string
    timestamp: number
  }

  // D~N 附注刷新通知（主入口订阅 → selfLoad 重新加载数据）
  'disclosure:refresh': {
    wpCode?: string
    /** 触发来源（如 N3 调整分录页发 `adjustment`） */
    source?: string
    timestamp?: number
  } | void

  // 快捷键（shortcuts.ts 发出）
  'shortcut:save': void
  'shortcut:undo': void
  'shortcut:redo': void
  'shortcut:search': void
  'shortcut:help': void
}

// ─── 导出单例 ─────────────────────────────────────────────────────────────────

export const eventBus = mitt<Events>()
