/**
 * 公式管理域 API 路径集中登记
 *
 * spec: formula-management-runtime-closure Task 14
 *   (Requirements 7.1, 7.2, 7.6 / Property 19)
 *
 * 🔴 **为什么要收敛**：公式端点散在 10 个后端 router，而前端 41 个 distinct URL
 * 里只有 14 个进了 `apiPaths`（`accounting.formula` / `accounting.formulaAuditLog`
 * / `report.*` / `system.linkageBus` / `workpaper.*`），其余 **27 个**以模板字符串
 * 硬编码在 18 个组件/composable 里。后果已实证：`useFormulaStatus.ts` 长期请求两个
 * **后端零命中**的端点（`/api/projects/{pid}/workpapers/{wpId}/formulas` 与
 * `.../prefill`），被 `catch` 吞成空结果，四层验证全绿 —— 改一个 prefix 要手工扫全仓。
 *
 * 🔴 **纯搬迁：URL 字符串逐字不变**（Task 14 红线）。任何"顺手规范化"
 * （补/删尾斜杠、统一 encodeURIComponent、合并相似路径）都属超范围，
 * 会把「零行为变化的搬迁」变成「需要回归的改动」。
 *
 * **范围**：`components/formula/**` 与 `composables/useFormula*.ts` 下的 17 个
 * distinct URL。以下**显式范围外**（R7.6，属各循环 spec）：
 * 6 个 `gN/hN/validate-formulas`（`/api/workpapers/{wpId}/{g8,g9,g10,g11,h10,l4,l5}/validate-formulas`）。
 *
 * **已在别处登记、本文件不重复**（避免双真源）：
 * - `accounting.formula.execute` / `.batchExecute`
 * - `accounting.formulaAuditLog.{list,create,rollback}`
 * - `report.*`（disclosure-notes 的 formulas / apply-formulas / clear-formulas 等）
 * - `workpaper.templateLibraryMgmt.*`（prefill-formulas / formula-coverage 等）
 */

// ─── 底稿公式（wp_formula 表，权威存储） ──────────────────────────────────────

export const wpFormula = {
  /** GET / PUT `/api/workpapers/{wp_id}/formulas` — 列出 / upsert 底稿公式 */
  list: (wpId: string) => `/api/workpapers/${wpId}/formulas`,
  /** PUT 同上（语义区分，便于阅读调用点） */
  upsert: (wpId: string) => `/api/workpapers/${wpId}/formulas`,
  /** DELETE `/api/workpapers/{wp_id}/formulas/{formula_id}` — 删除单条 */
  remove: (wpId: string, formulaId: string) =>
    `/api/workpapers/${wpId}/formulas/${formulaId}`,
} as const

// ─── 用户自定义公式（Wave 3 已收敛进 wp_formula 表，端点形状不变） ────────────

export const wpUserFormula = {
  /** GET / PUT `/api/workpapers/{wp_id}/user-formulas` */
  list: (wpId: string) => `/api/workpapers/${wpId}/user-formulas`,
  /** PUT 同上 */
  batchUpdate: (wpId: string) => `/api/workpapers/${wpId}/user-formulas`,
  /**
   * DELETE `/api/workpapers/{wp_id}/user-formulas/{cell_key}` — 恢复预设。
   *
   * 🔴 `cellKey` 形如 `sheet!A1`，**必须由调用方 `encodeURIComponent`**
   * （后端路由是 `{cell_key:path}`）。搬迁前两个调用点都是这么做的，
   * 此处保持「调用方编码」不变 —— 在本函数内编码会导致已编码的调用点二次编码。
   */
  restorePreset: (wpId: string, encodedCellKey: string) =>
    `/api/workpapers/${wpId}/user-formulas/${encodedCellKey}`,
  /** POST `/api/workpapers/{wp_id}/validate-formula` — 语法校验 + 预览 */
  validate: (wpId: string) => `/api/workpapers/${wpId}/validate-formula`,
  /** formula-toolbar Task 8 — v2 contract (new capability path; legacy dict stays migration-only) */
  v2: {
    list: (wpId: string) => `/api/workpapers/${wpId}/user-formulas/v2`,
    batchMutate: (wpId: string) => `/api/workpapers/${wpId}/user-formulas/v2:batchMutate`,
    history: (wpId: string, formulaId: string) =>
      `/api/workpapers/${wpId}/user-formulas/v2/${formulaId}/history`,
  },
} as const

// ─── 项目级公式（勾稽 / 自动生成） ────────────────────────────────────────────

export const projectFormula = {
  /**
   * GET `/api/projects/{project_id}/formula/report-cross-check?year=` —
   * 执行 7 条 logic_check 报表勾稽，返回 Issue_List。
   *
   * 搬迁前有**两个字面量副本**（`FormulaManagerDialog.vue` 用 `props.projectId`、
   * `useFormulaIssueHint.ts` 用 `projectId`），Task 14 收敛为本函数。
   */
  reportCrossCheck: (projectId: string) =>
    `/api/projects/${projectId}/formula/report-cross-check`,
  /**
   * GET / PUT `/api/projects/{project_id}/formula/cross-check-rules` —
   * 用户表间审核规则的落库读/写（存于 `project.wizard_state.cross_check_user_rules`）。
   *
   * spec: formula-manager-closure Phase 6 Task 6.2（需求 7.3）。GET 返
   * `{rules: {<nodeKey>: [...]}}`；PUT 整体替换、返回已保存集合。
   */
  crossCheckRules: (projectId: string) =>
    `/api/projects/${projectId}/formula/cross-check-rules`,
  // 注：曾登记过 `auto-generate` 前瞻占位（后端零实现 + 前端 404 降级）。
  // 现已由既有的 `POST /api/report-config/clone`（`reportConfig.clone`，mode=sync）
  // 落地「把报表预设落入项目级 project:{id}」，故该占位与其豁免登记一并删除。
} as const

// ─── 公式作用域目录（ACNR 地址目录） ──────────────────────────────────────────

export const formulaScope = {
  /** GET `/api/formula-scope/{project_id}/formulas?year=&domain=` */
  list: (projectId: string) => `/api/formula-scope/${projectId}/formulas`,
} as const

// ─── 公式预设库导入导出 ───────────────────────────────────────────────────────

/**
 * `/api/formula-management/import-export` 的 BASE。
 *
 * 🔴 它**本身不是完整端点**，真实请求是 `${BASE}/export-template` 等三个子路径。
 * 平台守卫按「后端某路由以该归一路径 + `/` 开头」判定其合法性（否则会误报未命中）。
 */
const IMPORT_EXPORT_BASE = '/api/formula-management/import-export'

export const formulaPresets = {
  /** POST `${BASE}/export-template` — 导出模板（首区块=编报说明） */
  exportTemplate: `${IMPORT_EXPORT_BASE}/export-template`,
  /** POST `${BASE}/export-data?page_key=` — 导出当前页面/模块已有公式 */
  exportData: `${IMPORT_EXPORT_BASE}/export-data`,
  /** POST `${BASE}/import-data` (multipart) — 上传 xlsx 逐条 full_resolve 校验 */
  importData: `${IMPORT_EXPORT_BASE}/import-data`,
  /** GET `/api/formula-management/reporting-instructions` */
  reportingInstructions: '/api/formula-management/reporting-instructions',
  /** GET `/api/formula-management/presets/inventory` */
  inventory: '/api/formula-management/presets/inventory',
  /** GET `/api/formula-management/presets/page?page_key=` */
  page: '/api/formula-management/presets/page',
  /** POST `/api/formula-management/presets/custom` */
  custom: '/api/formula-management/presets/custom',
  /** BASE（供需要自行拼接子路径的场景；新增子路径请在本对象登记而非拼字符串） */
  importExportBase: IMPORT_EXPORT_BASE,
} as const

// ─── 报表配置侧的公式（TB 明细公式） ─────────────────────────────────────────

export const reportConfigFormula = {
  /** GET / PUT `/api/report-config/tb-detail-formulas/{project_id}` */
  tbDetail: (projectId: string) =>
    `/api/report-config/tb-detail-formulas/${projectId}`,
} as const

// ─── 草稿刷新 / 刷新作用域（公式运行时协调器的两个前端入口） ──────────────────

export const draftRefresh = {
  /** GET `/api/workpapers/refresh-scopes` — 列出可刷新作用域（含 stale 计数） */
  scopes: '/api/workpapers/refresh-scopes',
  /** POST `/api/workpapers/draft-refresh` — 按作用域批量重算（返回 run_id + warnings） */
  run: '/api/workpapers/draft-refresh',
  /**
   * POST `/api/workpapers/draft-refresh/{run_id}/rollback` — 回滚一次刷新。
   *
   * `run_id` 由 `run` 的响应体给出，调用方直接透传（不需 encodeURIComponent，
   * 后端是 uuid 形态路径参数）。
   */
  rollback: (runId: string) => `/api/workpapers/draft-refresh/${runId}/rollback`,
} as const

// ─── 公式管理数据中枢（spec formula-hub-data-chain-closure）：链路状态 / 来源 / 统一刷新 ───

export const formulaHub = {
  /** GET `…/formula-hub/chain-status?year=` — 四表 → 未审 → 调整 → 审定 → 报表 → 底稿 → 附注 */
  chainStatus: (projectId: string) => `/api/projects/${projectId}/formula-hub/chain-status`,
  /** GET `…/formula-hub/source?domain=&key=&year=` — 任一值的来源 + 上游节点 */
  source: (projectId: string) => `/api/projects/${projectId}/formula-hub/source`,
  /** GET `…/formula-hub/sources?wp_id=&year=` — 本底稿已有来源记录的值清单（关联值 + 推送目标） */
  sources: (projectId: string) => `/api/projects/${projectId}/formula-hub/sources`,
  /** GET `…/formula-hub/refresh/steps` — 刷新步骤目录 */
  refreshSteps: (projectId: string) => `/api/projects/${projectId}/formula-hub/refresh/steps`,
  /** POST `…/formula-hub/refresh` — 提交统一刷新（耐久任务，唯一刷新入口） */
  refresh: (projectId: string) => `/api/projects/${projectId}/formula-hub/refresh`,
  /** GET `…/formula-hub/refresh/active` — 本人进行中的刷新任务 */
  refreshActive: (projectId: string) => `/api/projects/${projectId}/formula-hub/refresh/active`,
  /** GET `…/formula-hub/refresh/{job_id}` — 刷新任务进度与步骤结果 */
  refreshJob: (projectId: string, jobId: string) => `/api/projects/${projectId}/formula-hub/refresh/${jobId}`,
} as const

// ─── 附注公式（章节级） ───────────────────────────────────────────────────────

export const noteFormula = {
  /** GET / PUT `/api/disclosure-notes/{pid}/{year}/{note_section}/formulas` */
  list: (projectId: string, year: number | string, noteSection: string) =>
    `/api/disclosure-notes/${projectId}/${year}/${noteSection}/formulas`,
  /** POST `/api/disclosure-notes/{pid}/{year}/{note_section}/apply-formulas` */
  apply: (projectId: string, year: number | string, noteSection: string) =>
    `/api/disclosure-notes/${projectId}/${year}/${noteSection}/apply-formulas`,
} as const

// ─── 公式推送（chain-closure-phase2-formula-push-engine；backend/app/routers/formula_push.py） ──

const pushBase = (projectId: string) => `/api/projects/${projectId}/formula-push`

export const formulaPush = {
  /** GET `?wp_code=` — 推送规则清单（只读） */
  rules: (projectId: string) => `${pushBase(projectId)}/rules`,
  /** GET — 后端 binding 接入清单（请求失败时前端按空清单处理） */
  bindings: (projectId: string) => `${pushBase(projectId)}/bindings`,
  /** POST `{year, dry_run}` — 立即推送（dry_run 试跑，事务回滚） */
  run: (projectId: string) => `${pushBase(projectId)}/run`,
  /** GET `?year=` — 最近一次运行 + 状态计数 */
  latest: (projectId: string) => `${pushBase(projectId)}/latest`,
  /** GET — 本人进行中的推送任务 `{job}`（页面刷新后恢复进度条；没有为 null） */
  activeJob: (projectId: string) => `${pushBase(projectId)}/active-job`,
  /** GET — 推送覆盖率（全局静态数据，不带项目） */
  coverage: () => `/api/formula-push/coverage`,
  /** GET `?year=&state=` — 目标级状态（当前值 / 公式值 / 差异） */
  states: (projectId: string) => `${pushBase(projectId)}/states`,
  /** POST `{year, addr_ids}` — 采用公式值 */
  adopt: (projectId: string) => `${pushBase(projectId)}/states/adopt`,
  /** POST `{year, addr_ids, locked}` — 锁定 / 解锁 */
  lock: (projectId: string) => `${pushBase(projectId)}/states/lock`,
  /** GET `?year=&limit=&offset=` — 运行历史列表 */
  runs: (projectId: string) => `${pushBase(projectId)}/runs`,
  /** GET `/runs/{runId}/items?outcome=` — 按 run_id 查看逐项明细 */
  runItems: (projectId: string, runId: string) => `${pushBase(projectId)}/runs/${runId}/items`,
} as const

// ─── 公式健康度总览（spec: formula-management-deep-optimization · R2） ────────
export const formulaHealth = {
  get: (projectId: string, year: number | string) => `/api/formula-health/${projectId}/${year}`,
} as const

// ─── 公式调试（spec: formula-management-deep-optimization · R3） ──────────────
export const formulaDebug = {
  run: () => `/api/formula/debug`,
} as const

// ─── 推送反向校验（spec: formula-management-deep-optimization · R5） ──────────
export const formulaPushVerify = {
  verify: (projectId: string, year: number | string) => `/api/formula-push/${projectId}/${year}/verify`,
} as const

// ─── 公式版本时间轴（spec: formula-management-deep-optimization · R6） ────────
export const formulaTimeline = {
  list: (projectId: string, year: number | string) => `/api/formula-timeline/${projectId}/${year}`,
} as const

// ─── 公式依赖 / 表间审核执行历史（公式管理面板） ──────────────────────────────
export const formulaPanels = {
  /** GET `?addr_id=` — 某地址的公式依赖关系 */
  dependencies: (projectId: string) => `/api/projects/${projectId}/formula-settings/dependencies`,
  /** GET `?year=` — 表间审核执行历史 */
  crossCheckHistory: (projectId: string) => `/api/projects/${projectId}/formula/cross-check-history`,
  /** GET `?year=` — 按报表行次聚合校验结果（公式位关联校验状态） */
  crossCheckByRow: (projectId: string) => `/api/projects/${projectId}/formula/cross-check-by-row`,
} as const

// ─── 自定义公式函数（全局能力，迁移 V290；写操作 admin-only） ─────────────────
export const formulaCustomFunctions = {
  /** GET `/api/formula/custom-functions` — 列出全部自定义函数 */
  list: () => `/api/formula/custom-functions`,
  /** POST 同上 — 注册（body: name/expression/description/param_names） */
  register: () => `/api/formula/custom-functions`,
  /** DELETE `/api/formula/custom-functions/{name}` — 注销（name 由调用方 encodeURIComponent） */
  remove: (name: string) => `/api/formula/custom-functions/${encodeURIComponent(name)}`,
} as const

// ─── 公式登记差异自检（全局静态，#8；登录即可，不依赖项目/年度） ───────────────
export const formulaDiffSelfcheck = {
  /** GET `/api/formula-diff-selfcheck?subjects=` — 元数据声明 vs 实际可取数的登记完整性自检 */
  run: () => `/api/formula-diff-selfcheck`,
} as const

// ─── 公式片段库（项目级个人数据，迁移 V291；写操作 edit 级） ───────────────────
export const formulaSnippets = {
  /** GET `/api/formula/snippets/{projectId}` — 列出当前用户在某项目的片段 */
  list: (projectId: string) => `/api/formula/snippets/${projectId}`,
  /** POST 同上 — 保存（body: name/expression；同名覆盖） */
  save: (projectId: string) => `/api/formula/snippets/${projectId}`,
  /** DELETE `/api/formula/snippets/{projectId}/{snippetId}` — 删除本人某片段 */
  remove: (projectId: string, snippetId: string) => `/api/formula/snippets/${projectId}/${snippetId}`,
  /** DELETE `/api/formula/snippets/{projectId}` — 清空本人在某项目的全部片段 */
  clear: (projectId: string) => `/api/formula/snippets/${projectId}`,
} as const

/** 公式域聚合（便于 `import { formulaApi } from '@/services/apiPaths/formula'`） */
export const formulaApi = {
  wpFormula,
  wpUserFormula,
  projectFormula,
  formulaScope,
  formulaPresets,
  reportConfigFormula,
  draftRefresh,
  noteFormula,
  formulaPush,
  formulaHealth,
  formulaDebug,
  formulaPushVerify,
  formulaTimeline,
  formulaPanels,
  formulaCustomFunctions,
  formulaDiffSelfcheck,
  formulaSnippets,
} as const
