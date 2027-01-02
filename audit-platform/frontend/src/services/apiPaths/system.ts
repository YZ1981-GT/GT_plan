/**
 * API 路径 — 认证、用户、系统设置、健康检查、知识库、AI、管理、治理
 */

// ─── 认证 ───────────────────────────────────────────────────────────────────

export const auth = {
  login: '/api/auth/login',
  refresh: '/api/auth/refresh',
  logout: '/api/auth/logout',
  me: '/api/auth/me',
  register: '/api/auth/register',
} as const

// ─── 用户 ───────────────────────────────────────────────────────────────────

export const users = {
  list: '/api/users/',
  me: '/api/users/me',
  detail: (id: string) => `/api/users/${id}`,
  projectCreationGrants: {
    list: '/api/users/project-creation-grants',
    grant: (managerId: string) => `/api/users/project-creation-grants/${managerId}`,
    revoke: (grantId: string) => `/api/users/project-creation-grants/${grantId}/revoke`,
  },
  /** 人员档案与登录账号绑定（仅 admin） */
  staffBindings: {
    list: '/api/users/staff-bindings',
    bind: (userId: string) => `/api/users/${userId}/staff-binding`,
    unbind: (userId: string) => `/api/users/${userId}/staff-binding/unbind`,
  },
  privateStorage: {
    list: (uid: string) => `/api/users/${uid}/private-storage`,
    quota: (uid: string) => `/api/users/${uid}/private-storage/quota`,
    upload: (uid: string) => `/api/users/${uid}/private-storage/upload`,
    download: (uid: string, name: string) => `/api/users/${uid}/private-storage/${name}/download`,
    delete: (uid: string, name: string) => `/api/users/${uid}/private-storage/${name}`,
  },
} as const

// ─── 部门 ───────────────────────────────────────────────────────────────────

export const departments = {
  list: '/api/departments',
  detail: (id: string) => `/api/departments/${id}`,
} as const

// ─── 角色与数据权限（dept-role-data-permission） ─────────────────────────────

export const sysRoles = {
  list: '/api/system/roles',
  create: '/api/system/roles',
  detail: (id: number) => `/api/system/roles/${id}`,
  projects: (id: number) => `/api/system/roles/${id}/projects`,
} as const

export const sysUserRoles = {
  ofUser: (userId: string) => `/api/system/user-roles/${userId}`,
  assign: (userId: string) => `/api/system/user-roles/${userId}/roles`,
} as const

// ─── 用户→项目→角色 三层树（project-data-permission-isolation，只读） ────────

/**
 * ⚠️ 两个端点都是 **GET only** —— 本 spec 是纯读展示（Req 6.1/6.4）。
 *    要变更项目角色分配走既有的 project_users 分配 API，不在此新建写路径。
 */
export const userProjectRoleTree = {
  users: '/api/system/user-project-role-tree/users',
  subtree: (userId: string) =>
    `/api/system/user-project-role-tree/users/${userId}/subtree`,
} as const

// ─── 系统设置 ───────────────────────────────────────────────────────────────

export const system = {
  settings: '/api/settings',
  health: '/api/settings/health',
  featureFlags: {
    check: (flag: string) => `/api/feature-flags/check/${flag}`,
    maturity: '/api/feature-flags/maturity',
  },
} as const

// ─── 回收站 ─────────────────────────────────────────────────────────────────

export const recycleBin = {
  list: '/api/recycle-bin',
  stats: '/api/recycle-bin/stats',
  restore: (id: string) => `/api/recycle-bin/${id}/restore`,
  delete: (id: string) => `/api/recycle-bin/${id}`,
  empty: '/api/recycle-bin/empty',
} as const

// ─── 知识库 ─────────────────────────────────────────────────────────────────
// 🔴 2026-09-30 删除 search / category / upload / doc 四个路径（spec
// knowledge-upload-robustness-and-consumer-wiring R7.2）：后端**从未有过**这些路由，
// 附注 / 审计报告编辑器的「📚 知识库」选择器因此恒空。知识库读写一律走下方 `knowledgeLibrary`。
// 守卫：backend/tests/test_frontend_knowledge_paths_exist.py（前端每个知识库路径都须命中后端路由）。

export const knowledge = {
  libraries: '/api/knowledge/libraries',
} as const

// ─── 知识库文件管理 ─────────────────────────────────────────────────────────

export const knowledgeLibrary = {
  tree: '/api/knowledge-library/tree',
  search: '/api/knowledge-library/search',
  folders: '/api/knowledge-library/folders',
  folderDocuments: (folderId: string) => `/api/knowledge-library/folders/${folderId}/documents`,
  folderUpload: (folderId: string) => `/api/knowledge-library/folders/${folderId}/upload`,
  initPresets: '/api/knowledge-library/init-presets',
  folderRename: (folderId: string) => `/api/knowledge-library/folders/${folderId}/rename`,
  folderDelete: (folderId: string) => `/api/knowledge-library/folders/${folderId}`,
  documentDetail: (docId: string) => `/api/knowledge-library/documents/${docId}`,
  documentDownload: (docId: string) => `/api/knowledge-library/documents/${docId}/download`,
  documentPreview: (docId: string) => `/api/knowledge-library/documents/${docId}/preview`,
  documentMetadata: (docId: string) => `/api/knowledge-library/documents/${docId}/metadata`,
  documentMove: (docId: string) => `/api/knowledge-library/documents/${docId}/move`,
  /** 扫描件重新识别（后台 OCR 重新排队；与删除同一管理权限） */
  documentOcrRetry: (docId: string) => `/api/knowledge-library/documents/${docId}/ocr-retry`,
  /** 上传到项目知识文件夹（「{项目名}（项目资料）/ A17-3 咨询附件」，项目组可见） */
  projectUpload: (projectId: string) => `/api/knowledge-library/projects/${projectId}/upload`,
  /** 将当前可读的知识文档版本显式快照为项目证据 */
  documentPromoteEvidence: (projectId: string, docId: string) =>
    `/api/knowledge-library/projects/${projectId}/evidence/from-document/${docId}`,
} as const

// ─── 看板 ───────────────────────────────────────────────────────────────────

export const dashboard = {
  overview: '/api/dashboard/overview',
  projectProgress: '/api/dashboard/project-progress',
  staffWorkload: '/api/dashboard/staff-workload',
  riskAlerts: '/api/dashboard/risk-alerts',
  groupProgress: '/api/dashboard/group-progress',
  hoursHeatmap: '/api/dashboard/hours-heatmap',
  projectStaffHours: '/api/dashboard/project-staff-hours',
  staffDetail: '/api/dashboard/staff-detail',
  availableStaff: '/api/dashboard/available-staff',
  qualityMetrics: '/api/dashboard/quality-metrics',
  statsTrend: '/api/dashboard/stats/trend',
  statsCompare: '/api/dashboard/stats/compare',
  manager: {
    overview: '/api/dashboard/manager/overview',
    assignmentStatus: '/api/dashboard/manager/assignment-status',
    projectsOverview: '/api/dashboard/manager/projects-overview',
  },
} as const

// ─── 审计日志 ───────────────────────────────────────────────────────────────

export const auditLogs = {
  list: '/api/audit-logs',
} as const

// ─── 操作日志（V274，operation-log-and-last-login；仅 admin） ───────────────

export const operationLogs = {
  list: '/api/system/operation-logs',
} as const

// ─── AI ─────────────────────────────────────────────────────────────────────

export const ai = {
  health: '/api/ai/health',
  models: {
    list: '/api/ai/models',
    activate: (id: string) => `/api/ai/models/${id}/activate`,
  },
  evaluate: '/api/ai/evaluate',
  analyticalReview: '/api/ai/analytical-review',
  noteDraft: '/api/ai/note-draft',
  workpaperReview: '/api/ai/workpaper-review',
  ocr: {
    batchUpload: '/api/ai/ocr/batch-upload',
    taskStatus: (taskId: string) => `/api/ai/ocr/task/${taskId}`,
  },
  chat: {
    message: '/api/ai/chat/message',
    messageStream: '/api/ai/chat/message/stream',
    sessions: '/api/ai/chat/sessions',
    deleteSession: (id: string) => `/api/ai/chat/sessions/${id}`,
    fileAnalysis: '/api/ai/chat/file-analysis',
    folderAnalysis: '/api/ai/chat/folder-analysis',
    knowledge: {
      search: '/api/ai/chat/knowledge/search',
      list: '/api/ai/chat/knowledge',
      delete: (id: string) => `/api/ai/chat/knowledge/${id}`,
    },
  },
  nl: {
    parse: '/api/ai/nl/parse',
    execute: '/api/ai/nl/execute',
    analyzeFile: '/api/ai/nl/analyze-file',
    analyzeFolder: '/api/ai/nl/analyze-folder',
    analyzeFolderStatus: (taskId: string) => `/api/ai/nl/analyze-folder/${taskId}`,
    comparePbc: '/api/ai/nl/compare-pbc',
  },
} as const

// ─── AI 模型配置 ────────────────────────────────────────────────────────────

export const aiModels = {
  list: '/api/ai-models',
  detail: (id: string) => `/api/ai-models/${id}`,
  activate: (id: string) => `/api/ai-models/${id}/activate`,
  deactivate: (id: string) => `/api/ai-models/${id}/deactivate`,
  test: (id: string) => `/api/ai-models/${id}/test`,
  providers: '/api/ai-models/providers',
  health: '/api/ai-models/health',
  /** 各类「本机 → 服务器」调用路由的候选、状态与当前生效（V197） */
  routes: '/api/ai-models/routes',
  seed: '/api/ai-models/seed',
} as const

// ─── AI 项目级 ──────────────────────────────────────────────────────────────

export const aiProject = {
  documents: {
    upload: (pid: string) => `/api/projects/${pid}/documents/upload`,
    list: (pid: string) => `/api/projects/${pid}/documents`,
    extracted: (pid: string, docId: string) => `/api/projects/${pid}/documents/${docId}/extracted`,
    extractedField: (pid: string, docId: string, fieldId: string) =>
      `/api/projects/${pid}/documents/${docId}/extracted/${fieldId}`,
    match: (pid: string, docId: string) => `/api/projects/${pid}/documents/${docId}/match`,
  },
  contracts: {
    upload: (pid: string) => `/api/projects/${pid}/contracts/upload`,
    list: (pid: string) => `/api/projects/${pid}/contracts`,
    analyze: (pid: string, cId: string) => `/api/projects/${pid}/contracts/${cId}/analyze`,
    crossReference: (pid: string, cId: string) => `/api/projects/${pid}/contracts/${cId}/cross-reference`,
    summary: (pid: string) => `/api/projects/${pid}/contracts/summary`,
    batchUpload: '/api/projects/upload-contracts/batch',
    extracted: (cId: string) => `/api/projects/contracts/${cId}/extracted`,
    confirmClause: (cId: string, clauseId: string) => `/api/projects/contracts/${cId}/extracted/${clauseId}/confirm`,
    linkWorkpaper: (cId: string) => `/api/projects/contracts/${cId}/link-workpaper`,
    links: (cId: string) => `/api/projects/contracts/${cId}/links`,
    unlinkWorkpaper: (linkId: string) => `/api/projects/contracts/links/${linkId}`,
    taskStatus: (taskId: string) => `/api/projects/contracts/task/${taskId}`,
  },
  evidenceChain: {
    verify: (pid: string, chainType: string) => `/api/projects/${pid}/evidence-chain/${chainType}`,
    bankAnalysis: (pid: string) => `/api/projects/${pid}/evidence-chain/bank-analysis`,
    get: (pid: string) => `/api/projects/${pid}/evidence-chain`,
    summary: (pid: string, chainType: string) => `/api/projects/${pid}/evidence-chain/summary/${chainType}`,
  },
  aiContent: {
    list: (pid: string) => `/api/projects/${pid}/ai-content`,
    confirm: (pid: string, contentId: string) => `/api/projects/${pid}/ai-content/${contentId}/confirm`,
    summary: (pid: string) => `/api/projects/${pid}/ai-content/summary`,
    pendingCount: (pid: string) => `/api/projects/${pid}/ai-content/pending-count`,
  },
  confirmationAI: {
    addressVerify: (pid: string) => `/api/projects/${pid}/confirmations/ai/address-verify`,
    ocrReply: (pid: string, confId: string) => `/api/projects/${pid}/confirmations/${confId}/ai/ocr-reply`,
    mismatchAnalysis: (pid: string) => `/api/projects/${pid}/confirmations/ai/mismatch-analysis`,
    checks: (pid: string) => `/api/projects/${pid}/confirmations/ai/checks`,
    confirmCheck: (pid: string, checkId: string) => `/api/projects/${pid}/confirmations/ai/checks/${checkId}/confirm`,
    run: (pid: string, confId: string) => `/api/projects/${pid}/confirmations/${confId}/ai/run`,
    confirmAddress: (pid: string, addressId: string) => `/api/projects/${pid}/confirmations/ai/address/${addressId}/confirm`,
  },
  chatHistory: (pid: string) => `/api/projects/${pid}/chat/history`,
  knowledgeIndex: {
    build: (pid: string) => `/api/projects/${pid}/knowledge/index/build`,
    status: (pid: string) => `/api/projects/${pid}/knowledge/index/status`,
  },
} as const

// ─── 性能监控 ───────────────────────────────────────────────────────────────

export const admin = {
  performanceStats: '/api/admin/performance-stats',
  slowQueries: '/api/admin/slow-queries',
  performanceMetrics: '/api/admin/performance-metrics',
  importEventHealth: '/api/admin/import-event-health',
  importEventReplay: '/api/admin/import-event-replay',
  llmMetrics: '/api/admin/llm-metrics',
} as const

// ─── 其他 ───────────────────────────────────────────────────────────────────

export const aiPlugins = { list: '/api/ai-plugins' } as const
export const gtCoding = { list: '/api/gt-coding' } as const

// ─── 监管备案 ───────────────────────────────────────────────────────────────

export const regulatory = {
  filings: '/api/regulatory/filings',
  retry: (id: string) => `/api/regulatory/filings/${id}/retry`,
  archivalStandard: '/api/regulatory/archival-standard',
  cicpaReport: '/api/regulatory/cicpa-report',
} as const

// ─── 过程记录 ───────────────────────────────────────────────────────────────

export const processRecord = {
  editHistory: (pid: string, wpId: string) => `/api/process-record/projects/${pid}/workpapers/${wpId}/edit-history`,
  attachments: (pid: string, wpId: string) => `/api/process-record/projects/${pid}/workpapers/${wpId}/attachments`,
  attachmentWorkpapers: (attachmentId: string) => `/api/process-record/attachments/${attachmentId}/workpapers`,
  pendingAIContent: (pid: string) => `/api/process-record/projects/${pid}/ai-content/pending`,
  confirmAIContent: (contentId: string) => `/api/process-record/ai-content/${contentId}/confirm`,
  aiCheck: (pid: string, wpId: string) => `/api/process-record/projects/${pid}/workpapers/${wpId}/ai-check`,
} as const

// ─── 附件 ───────────────────────────────────────────────────────────────────

export const attachments = {
  list: (pid: string) => `/api/projects/${pid}/attachments`,
  search: '/api/attachments/search',
  upload: (pid: string) => `/api/projects/${pid}/attachments/upload`,
  classify: (pid: string) => `/api/projects/${pid}/attachments/classify`,
  /** 附件详情（文件名 / 类型 / 识别状态；项目门 + 底稿可见性门，不存在或无权 ⇒ 404 / 403） */
  detail: (id: string) => `/api/attachments/${id}`,
  preview: (id: string) => `/api/attachments/${id}/preview`,
  /** Office 文件高保真预览：后端 LibreOffice 转 PDF（503 时前端降级到下载提示） */
  previewPdf: (id: string) => `/api/attachments/${id}/preview-pdf`,
  download: (id: string) => `/api/attachments/${id}/download`,
  associate: (id: string) => `/api/attachments/${id}/associate`,
  ocrStatus: (id: string) => `/api/attachments/${id}/ocr-status`,
  /** 识别全文 + sha256 + 确认状态（列表里的 ocr_text 只是 200 字预览） */
  ocrText: (id: string) => `/api/attachments/${id}/ocr-text`,
  /** 核对后确认识别结果（带打开核对时全文的 sha256，不一致 409） */
  ocrConfirm: (id: string) => `/api/attachments/${id}/ocr-confirm`,
  /** 重新识别（重置状态并调度识别任务） */
  retryOcr: (id: string) => `/api/attachments/${id}/retry-ocr`,
  /** 本项目附件的证据属性与完整状态（关联正式证据前须完整） */
  evidenceMetadataList: (pid: string) => `/api/projects/${pid}/attachment-evidence-metadata`,
  /** 补齐 / 修改附件证据属性（来源 / 取得日期 / 提供方 / 关键证据） */
  evidenceMetadata: (id: string) => `/api/attachments/${id}/evidence-metadata`,
  /** 合伙人证据放行：POST 体 {wp_id, evidence_type, kind, reason} 标线下留存 / 不适用；DELETE（query wp_id、evidence_type）撤销 */
  evidenceWaivers: (pid: string) => `/api/projects/${pid}/evidence-waivers`,
  /** 附件版本列表（AttachmentVersionsDialog 加载用） */
  versions: (id: string) => `/api/attachments/${id}/versions`,
  /** 回滚附件到指定版本（创建新版本复制旧版本内容） */
  rollback: (id: string, versionId: string) => `/api/attachments/${id}/versions/${versionId}/rollback`,
  /** 本底稿附件统一视图：整稿关联 ∪ reference ∪ 函证挂载 ∪ 行级证据链接 */
  wpView: (wpId: string) => `/api/working-papers/${wpId}/attachments`,
  /** 底稿内上传证据（唯一写法）：不带表页 / 单元格 ⇒ 整稿关联；带 ⇒ 只写行级证据链接 */
  evidenceUpload: (pid: string, wpId: string) => `/api/projects/${pid}/workpapers/${wpId}/evidence/upload`,
  /** 本底稿证据链接（可按 sheet_name / cell_ref 过滤，带附件元数据） */
  evidenceLinks: (pid: string, wpId: string) => `/api/projects/${pid}/workpapers/${wpId}/evidence`,
  /** 把本底稿已有附件链接到表页 / 单元格 */
  evidenceLinkCreate: (pid: string, wpId: string) => `/api/projects/${pid}/workpapers/${wpId}/evidence/link`,
  /** 删除一条证据链接（不删附件） */
  evidenceLink: (pid: string, wpId: string, linkId: string) =>
    `/api/projects/${pid}/workpapers/${wpId}/evidence/${linkId}`,
  /** 把别的可见底稿上同一凭证的证据引用到本底稿（spec attachment-voucher-evidence-binding） */
  evidenceVoucherReuse: (pid: string, wpId: string) => `/api/projects/${pid}/workpapers/${wpId}/evidence/voucher-reuse`,
  /** 批量查询本项目可见底稿上的合同证据 */
  evidenceContractQuery: (pid: string, wpId: string) => `/api/projects/${pid}/workpapers/${wpId}/evidence/contract-query`,
  /** 给本底稿附件位置绑定或改绑合同身份 */
  evidenceContractLink: (pid: string, wpId: string) => `/api/projects/${pid}/workpapers/${wpId}/evidence/contract-link`,
  /** 把他稿同一合同的证据引用到本底稿 */
  evidenceContractReuse: (pid: string, wpId: string) => `/api/projects/${pid}/workpapers/${wpId}/evidence/contract-reuse`,
} as const

/** Office 在线预览健康探测（决定是否展示 iframe） */
export const officePreview = {
  health: '/api/office-preview/health',
} as const

// ─── 合伙人 ─────────────────────────────────────────────────────────────────

export const partner = {
  overview: '/api/partner/overview',
  teamEfficiency: '/api/partner/team-efficiency',
  workpaperReadiness: (pid: string) => `/api/projects/${pid}/partner/workpaper-readiness`,
  dashboardSummary: (pid: string) => `/api/projects/${pid}/dashboard/summary`,
} as const

// ─── 质控看板 ───────────────────────────────────────────────────────────────

export const qcDashboard = {
  overview: (pid: string) => `/api/projects/${pid}/qc-dashboard/overview`,
  staffProgress: (pid: string) => `/api/projects/${pid}/qc-dashboard/staff-progress`,
  projectRating: (pid: string, year: number) => `/api/qc/projects/${pid}/rating/${year}`,
  openIssues: (pid: string) => `/api/projects/${pid}/qc-dashboard/open-issues`,
  archiveReadiness: (pid: string) => `/api/projects/${pid}/qc-dashboard/archive-readiness`,
  reviewerMetrics: '/api/qc/reviewer-metrics',
  clientQualityTrend: (clientName: string) => `/api/qc/clients/${encodeURIComponent(clientName)}/quality-trend`,
} as const

// ─── 质控规则管理 ───────────────────────────────────────────────────────────

export const qcRules = {
  list: '/api/qc/rules',
  detail: (ruleId: string) => `/api/qc/rules/${ruleId}`,
  dryRun: (ruleId: string) => `/api/qc/rules/${ruleId}/dry-run`,
  versions: (ruleId: string) => `/api/qc/rules/${ruleId}/versions`,
} as const

// ─── 质控抽查 ───────────────────────────────────────────────────────────────

export const qcInspections = {
  list: '/api/qc/inspections',
  detail: (id: string) => `/api/qc/inspections/${id}`,
  verdict: (inspId: string, itemId: string) => `/api/qc/inspections/${inspId}/items/${itemId}/verdict`,
  report: (inspId: string) => `/api/qc/inspections/${inspId}/report`,
  publishAsCase: (inspId: string, itemId: string) => `/api/qc/inspections/${inspId}/items/${itemId}/publish-as-case`,
} as const

// ─── 质控案例库 ─────────────────────────────────────────────────────────────

export const qcCases = {
  list: '/api/qc/cases',
  detail: (caseId: string) => `/api/qc/cases/${caseId}`,
} as const

// ─── 质控年报 ───────────────────────────────────────────────────────────────

export const qcAnnualReports = {
  list: '/api/qc/annual-reports',
  generate: '/api/qc/annual-reports',
  download: (reportId: string) => `/api/qc/annual-reports/${reportId}/download`,
} as const

// ─── 质控日志合规 ───────────────────────────────────────────────────────────

export const qcAuditLogCompliance = {
  findings: '/api/qc/audit-log-compliance/findings',
  run: '/api/qc/audit-log-compliance/run',
  findingStatus: (findingId: string) => `/api/qc/audit-log-compliance/findings/${findingId}/status`,
  summary: '/api/qc/audit-log-compliance/summary',
} as const

// ─── 归档就绪 ───────────────────────────────────────────────────────────────

export const qcArchiveReadiness = {
  check: '/api/qc/archive-readiness',
} as const

// ─── 门禁引擎 + 任务树 + 取证版本链 ────────────────────────────────────────

export const governance = {
  gate: { evaluate: '/api/gate/evaluate' },
  sod: { check: '/api/sod/check' },
  trace: {
    replay: (traceId: string) => `/api/trace/${traceId}/replay`,
    query: '/api/trace',
  },
  taskTree: {
    list: '/api/task-tree',
    stats: '/api/task-tree/stats',
    status: (nodeId: string) => `/api/task-tree/${nodeId}/status`,
    reassign: '/api/task-tree/reassign',
  },
  taskEvents: {
    list: '/api/task-events',
    replay: '/api/task-events/replay',
  },
  issues: {
    list: '/api/issues',
    fromConversation: '/api/issues/from-conversation',
    status: (issueId: string) => `/api/issues/${issueId}/status`,
    escalate: (issueId: string) => `/api/issues/${issueId}/escalate`,
  },
  versionLine: (pid: string) => `/api/version-line/${pid}`,
  exportIntegrity: (exportId: string) => `/api/exports/${exportId}/integrity`,
  offline: {
    detectConflicts: '/api/offline/conflicts/detect',
    resolveConflict: '/api/offline/conflicts/resolve',
    listConflicts: '/api/offline/conflicts',
  },
  consistency: {
    replay: '/api/consistency/replay',
    report: (pid: string) => `/api/consistency/report/${pid}`,
  },
} as const

// ─── EQCR 独立复核（Round 5） ───────────────────────────────────────────────

export const eqcr = {
  projects: '/api/eqcr/projects',
  projectOverview: (pid: string) => `/api/eqcr/projects/${pid}/overview`,
  materiality: (pid: string) => `/api/eqcr/projects/${pid}/materiality`,
  estimates: (pid: string) => `/api/eqcr/projects/${pid}/estimates`,
  relatedParties: (pid: string) => `/api/eqcr/projects/${pid}/related-parties`,
  goingConcern: (pid: string) => `/api/eqcr/projects/${pid}/going-concern`,
  opinionType: (pid: string) => `/api/eqcr/projects/${pid}/opinion-type`,
  opinions: '/api/eqcr/opinions',
  opinionDetail: (opinionId: string) => `/api/eqcr/opinions/${opinionId}`,
  relatedPartyDetail: (pid: string, partyId: string) =>
    `/api/eqcr/projects/${pid}/related-parties/${partyId}`,
  relatedPartyTransactions: (pid: string) =>
    `/api/eqcr/projects/${pid}/related-party-transactions`,
  relatedPartyTransactionDetail: (pid: string, txnId: string) =>
    `/api/eqcr/projects/${pid}/related-party-transactions/${txnId}`,
  shadowCompute: '/api/eqcr/shadow-compute',
  shadowComputations: (pid: string) => `/api/eqcr/projects/${pid}/shadow-computations`,
  notes: (pid: string) => `/api/eqcr/projects/${pid}/notes`,
  noteDetail: (pid: string, noteId: string) => `/api/eqcr/projects/${pid}/notes/${noteId}`,
  noteShare: (noteId: string) => `/api/eqcr/notes/${noteId}/share-to-team`,
  memoPreview: (pid: string) => `/api/eqcr/projects/${pid}/memo/preview`,
  memoGenerate: (pid: string) => `/api/eqcr/projects/${pid}/memo`,
  memoSave: (pid: string) => `/api/eqcr/projects/${pid}/memo`,
  memoFinalize: (pid: string) => `/api/eqcr/projects/${pid}/memo/finalize`,
  memoExport: (pid: string, format = 'docx') => `/api/eqcr/projects/${pid}/memo/export?format=${format}`,
  memoVersions: (pid: string) => `/api/eqcr/projects/${pid}/memo/versions`,
  timeSummary: (pid: string) => `/api/eqcr/projects/${pid}/time-summary`,
  approve: (pid: string) => `/api/eqcr/projects/${pid}/approve`,
  unlockOpinion: (pid: string) => `/api/eqcr/projects/${pid}/unlock-opinion`,
  independence: {
    check: '/api/eqcr/independence/annual/check',
    questions: '/api/eqcr/independence/annual/questions',
    submit: '/api/eqcr/independence/annual/submit',
  },
  componentAuditors: (pid: string) => `/api/eqcr/projects/${pid}/component-auditors`,
  priorYearComparison: (pid: string) => `/api/eqcr/projects/${pid}/prior-year-comparison`,
  linkPriorYear: (pid: string) => `/api/eqcr/projects/${pid}/link-prior-year`,
  metrics: '/api/eqcr/metrics',
  snapshot: (pid: string) => `/api/projects/${pid}/eqcr/snapshot`,
  snapshotRefresh: (pid: string) => `/api/projects/${pid}/eqcr/snapshot/refresh`,
} as const

// ─── 签字流水线 ─────────────────────────────────────────────────────────────

export const signatures = {
  sign: '/api/signatures/sign',
  workflow: (pid: string) => `/api/projects/${pid}/signature-workflow`,
  list: (objectType: string, objectId: string) => `/api/signatures/${objectType}/${objectId}`,
  verify: (sigId: string) => `/api/signatures/${sigId}/verify`,
  revoke: (sigId: string) => `/api/signatures/${sigId}/revoke`,
} as const

// ─── 合伙人轮换检查 ────────────────────────────────────────────────────────

export const rotation = {
  check: '/api/rotation/check',
  overrides: '/api/rotation/overrides',
} as const

// ─── 归档 ───────────────────────────────────────────────────────────────────

export const archive = {
  checklist: {
    init: (pid: string) => `/api/projects/${pid}/archive/checklist/init`,
    get: (pid: string) => `/api/projects/${pid}/archive/checklist`,
    complete: (pid: string, itemId: string) => `/api/projects/${pid}/archive/checklist/${itemId}/complete`,
  },
  orchestrate: (pid: string) => `/api/projects/${pid}/archive/orchestrate`,
  job: (pid: string, jobId: string) => `/api/projects/${pid}/archive/jobs/${jobId}`,
  retry: (pid: string, jobId: string) => `/api/projects/${pid}/archive/jobs/${jobId}/retry`,
  /** 解除归档（admin / 合伙人）：项目与底稿恢复归档前状态 */
  unarchive: (pid: string) => `/api/projects/${pid}/unarchive`,
  exportPdf: (pid: string) => `/api/projects/${pid}/archive/export-pdf`,
  modifications: {
    request: (pid: string) => `/api/projects/${pid}/archive/modifications`,
    approve: (pid: string, modId: string) => `/api/projects/${pid}/archive/modifications/${modId}/approve`,
    reject: (pid: string, modId: string) => `/api/projects/${pid}/archive/modifications/${modId}/reject`,
  },
} as const

// ─── 期后事项 ───────────────────────────────────────────────────────────────

export const subsequentEvents = {
  events: (pid: string) => `/api/subsequent-events/${pid}/events`,
  checklist: {
    init: (pid: string) => `/api/subsequent-events/${pid}/checklist/init`,
    get: (pid: string) => `/api/subsequent-events/${pid}/checklist`,
    complete: (pid: string, itemId: string) => `/api/subsequent-events/${pid}/checklist/${itemId}/complete`,
  },
} as const

// ─── 持续经营 ───────────────────────────────────────────────────────────────

export const goingConcern = {
  init: (pid: string) => `/api/going-concern/${pid}/init`,
  evaluation: (pid: string) => `/api/going-concern/${pid}/evaluation`,
  evaluationDetail: (pid: string, gcId: string) => `/api/going-concern/${pid}/evaluation/${gcId}`,
  indicators: (pid: string, gcId: string) => `/api/going-concern/${pid}/evaluation/${gcId}/indicators`,
  indicatorDetail: (pid: string, gcId: string, indId: string) =>
    `/api/going-concern/${pid}/evaluation/${gcId}/indicators/${indId}`,
} as const

// ─── 风险评估 ───────────────────────────────────────────────────────────────

export const riskAssessments = {
  list: (pid: string) => `/api/risk-assessments/projects/${pid}/risk-assessments`,
  detail: (pid: string, aId: string) => `/api/risk-assessments/projects/${pid}/risk-assessments/${aId}`,
  response: (pid: string, aId: string) => `/api/risk-assessments/projects/${pid}/risk-assessments/${aId}/response`,
  verifyCoverage: (pid: string, aId: string) => `/api/risk-assessments/projects/${pid}/risk-assessments/${aId}/verify-coverage`,
  riskMatrix: (pid: string) => `/api/risk-assessments/projects/${pid}/risk-matrix`,
  overallRisk: (pid: string) => `/api/risk-assessments/projects/${pid}/overall-risk`,
  // B50 认定层次风险结构化行（只读）。project_id 走 axios params（本文件惯例：路径不内嵌 query）。
  // 🔴 真源是 checklist_responses 的 `B50-T3-*`，不是 `risk_assessments` / `risk_matrix_records`
  // 两张表（后两者全库 0 行 —— B50 专属组件从不写它们）。
  // 该端点挂在 /api/b60 前缀下是历史原因（最初为 B60 章节导入而建），但返回的就是
  // `load_b50_accounts()` 输出，故程序裁剪的风险维度直接复用它，不新建第二个端点。
  b50RiskRows: () => `/api/b60/b50-risk-rows`,
} as const

// ─── 审计方案 ───────────────────────────────────────────────────────────────

export const auditPrograms = {
  list: (pid: string) => `/api/audit-programs/projects/${pid}/audit-programs`,
  procedures: (pid: string) => `/api/audit-programs/projects/${pid}/procedures`,
  procedureStatus: (pid: string, procId: string) => `/api/audit-programs/programs/${pid}/procedures/${procId}`,
  linkWorkpaper: (pid: string, procId: string) => `/api/audit-programs/programs/${pid}/procedures/${procId}/link-workpaper`,
  coverageReport: (programId: string) => `/api/audit-programs/programs/${programId}/coverage-report`,
} as const

// ─── 审计发现 ───────────────────────────────────────────────────────────────

export const findings = {
  list: (pid: string) => `/api/findings/projects/${pid}/findings`,
  detail: (id: string) => `/api/findings/${id}`,
  linkAdjustment: (id: string) => `/api/findings/${id}/link-adjustment`,
} as const

// ─── 管理建议书 ─────────────────────────────────────────────────────────────

export const managementLetter = {
  list: (pid: string) => `/api/management-letter/projects/${pid}/management-letter-items`,
  detail: (itemId: string) => `/api/management-letter/items/${itemId}`,
  followUp: (itemId: string) => `/api/management-letter/items/${itemId}/follow-up`,
  carryForward: (pid: string) => `/api/management-letter/projects/${pid}/carry-forward`,
} as const

// ─── Linkage（联动指示器 + 影响预判） ────────────────────────────────────────

export const linkage = {
  tbRowAdjustments: (pid: string, rowCode: string) => `/api/projects/${pid}/linkage/tb-row/${encodeURIComponent(rowCode)}/adjustments`,
  tbRowWorkpapers: (pid: string, rowCode: string) => `/api/projects/${pid}/linkage/tb-row/${encodeURIComponent(rowCode)}/workpapers`,
  impactPreview: (pid: string) => `/api/projects/${pid}/linkage/impact-preview`,
  changeHistory: (pid: string, rowCode: string) => `/api/projects/${pid}/linkage/change-history/${encodeURIComponent(rowCode)}`,
} as const

// ─── Linkage Bus ────────────────────────────────────────────────────────────

export const linkageBus = {
  graph: '/api/linkage-bus/graph',
  resolve: '/api/linkage-bus/resolve',
  impact: '/api/linkage-bus/impact',
  override: '/api/linkage-bus/override',
  headerRule: '/api/linkage-bus/header-rule',
  auditLog: '/api/linkage-bus/audit-log',
  health: '/api/linkage-bus/health',
  formulaUsage: '/api/linkage-bus/formula-usage',
  formulasFor: '/api/linkage-bus/formulas-for',
  cellDetail: '/api/linkage-bus/cell-detail',
} as const

// ─── Conflict Guard ─────────────────────────────────────────────────────────

export const conflictGuard = {
  lock: (pid: string, entryGroupId: string) => `/api/projects/${pid}/adjustments/${entryGroupId}/lock`,
  heartbeat: (pid: string, entryGroupId: string) => `/api/projects/${pid}/adjustments/${entryGroupId}/lock/heartbeat`,
  unlock: (pid: string, entryGroupId: string) => `/api/projects/${pid}/adjustments/${entryGroupId}/lock`,
} as const

// ─── 全链路工作流 ───────────────────────────────────────────────────────────

export const chainWorkflow = {
  executeFullChain: (pid: string) => `/api/projects/${pid}/workflow/execute-full-chain`,
  progress: (pid: string, executionId: string) => `/api/projects/${pid}/workflow/progress/${executionId}`,
  executions: (pid: string) => `/api/projects/${pid}/workflow/executions`,
  retry: (pid: string, executionId: string) => `/api/projects/${pid}/workflow/retry/${executionId}`,
  consistencyCheck: (pid: string) => `/api/projects/${pid}/workflow/consistency-check`,
  compare: (pid: string, executionId: string) => `/api/projects/${pid}/workflow/compare/${executionId}`,
  dataHealth: (pid: string) => `/api/projects/${pid}/workflow/data-health`,
  notesSyncFromReport: (pid: string) => `/api/projects/${pid}/workflow/notes/sync-from-report`,
  notesTrimAndSort: (pid: string) => `/api/projects/${pid}/workflow/notes/trim-and-sort`,
  batchExecute: '/api/workflow/batch-execute',
} as const

// ─── 数据锁定与快照 ─────────────────────────────────────────────────────────

export const dataLock = {
  lock: (pid: string) => `/api/projects/${pid}/data-lock/lock`,
  unlock: (pid: string) => `/api/projects/${pid}/data-lock/unlock`,
  snapshot: (pid: string) => `/api/projects/${pid}/data-lock/snapshot`,
  snapshots: (pid: string) => `/api/projects/${pid}/data-lock/snapshots`,
  status: (pid: string) => `/api/projects/${pid}/data-lock/status`,
} as const

// ─── 地址坐标注册表 ─────────────────────────────────────────────────────────

export const addressRegistry = {
  search: '/api/address-registry',
  stats: '/api/address-registry/stats',
  resolve: '/api/address-registry/resolve',
  validate: '/api/address-registry/validate',
  jump: '/api/address-registry/jump',
  invalidate: '/api/address-registry/invalidate',
  v2: {
    stats: '/api/address-registry/v2/stats',
    resolve: '/api/address-registry/v2/resolve',
    anchors: '/api/address-registry/v2/anchors',
    staleImpact: '/api/address-registry/v2/stale-impact',
    dependencies: '/api/address-registry/v2/dependencies',
    // notify-cell-change 已停用（spec acnr-foundation-defect-closure D8），常量随之删除
  },
} as const

// ─── ACNR 地址坐标名称注册中心（统一出口） ──────────────────────────────────

export const acnr = {
  entries: '/api/acnr/entries',
  anchors: '/api/acnr/anchors',
  resolve: '/api/acnr/resolve',
  lookup: '/api/acnr/lookup',
  resolveInstance: '/api/acnr/resolve-instance',
} as const

// ─── 自定义查询 ─────────────────────────────────────────────────────────────

export const customQuery = {
  indicators: '/api/custom-query/indicators',
  execute: '/api/custom-query/execute',
  /** 业务视图「导出全部」：按当前查询服务端流式导出全量结果（R8.1，advanced-query-linkage-closure 任务 28 / 29） */
  export: '/api/custom-query/export',
  templates: '/api/custom-query/templates',
  templateDetail: (id: string) => `/api/custom-query/templates/${id}`,
  /** 解析含项目参数占位的用户模板（W3）；只在载入含 `$param` 的模板时调用。 */
  templateResolve: (id: string) => `/api/custom-query/templates/${id}/resolve`,
  /** 按当前项目执行模板（服务端重新鉴权、可翻页；年度缺省取目标项目审计年度，R9.3） */
  templateExecute: (id: string) => `/api/custom-query/templates/${id}/execute`,
  /** 系统预置目录与按当前项目、年度解析后的可编辑配置（W3）。 */
  templatePresets: '/api/custom-query/template-presets',
  templatePresetResolve: (id: string) => `/api/custom-query/template-presets/${id}/resolve`,
  /** 「保存为模板」里「指定项目共享」可选的项目（与保存时逐项目 edit 鉴权同一口径，AQ-39） */
  templateShareTargets: '/api/custom-query/template-share-targets',
  // AQF §8.1 — 查询历史与证据接口（10 个端点）
  /** 本人运行历史列表（按定义去重） */
  runs: '/api/custom-query/runs',
  runDetail: (id: string) => `/api/custom-query/runs/${id}`,
  runFreshness: (id: string) => `/api/custom-query/runs/${id}/freshness`,
  runsClear: '/api/custom-query/runs/clear',
  /** 本人证据列表 */
  artifacts: '/api/custom-query/artifacts',
  artifactDetail: (id: string) => `/api/custom-query/artifacts/${id}`,
  artifactDownload: (id: string) => `/api/custom-query/artifacts/${id}/download`,
  artifactManifest: (id: string) => `/api/custom-query/artifacts/${id}/manifest`,
  artifactFreshness: (id: string) => `/api/custom-query/artifacts/${id}/freshness`,
} as const

// ─── 高级查询构建器（advanced-query-linkage-closure 任务 30） ───────────────────────
// preview / execute / export-excel 三个请求仍以字符串字面量写在构建器里：acnr-foundation-defect-closure T16 的
// 请求体契约（components/custom-query/__tests__/queryPayloads.contract.spec.ts）按字面量识别构建器调用点。
export const queryBuilder = {
  /** 当前用户能否使用构建器、作用域内项目数与不可用原因（前端入口与后端门禁同一判定，R3.6） */
  access: '/api/query/access',
  schema: '/api/query/schema',
} as const

// ─── 系统枚举字典 ───────────────────────────────────────────────────────────

export const systemDicts = {
  list: '/api/system/dicts',
  usageCount: (key: string) => `/api/system/dicts/${key}/usage-count`,
  items: (key: string) => `/api/system/dicts/${key}/items`,
  itemDetail: (key: string, value: string) => `/api/system/dicts/${key}/items/${value}`,
} as const
// ─── MT-8 日志集中查看（admin only） ────────────────────────────────────────

export const adminLogs = {
  recent: '/api/admin/logs',
} as const
