# 致同审计作业平台（GT_plan）产品需求文档（PRD）

> 编号：panorama-01 ｜ 版本：v1.0 ｜ 日期：2026-11-28 ｜ 状态：正式稿
> 事实源：`docs/panorama/research/01-data.md`、`02-workpaper.md`、`03-platform.md`、`04-ai.md`、`05-frontend.md`（五篇研究简报，全部实测口径）＋任务已核实基线。本文未读取 `.env`，不含任何密钥信息。
> 本文所有 `文件:行号` 引用均转引自研究简报实测记录。

## 目录

1. 文档说明
2. 产品定位与价值主张
3. 用户与角色体系
4. 业务范围与适配
5. 功能模块总表
6. 关键用户旅程
7. 关键业务规则摘要
8. 非功能需求
9. 版本边界与路线
10. 术语表与来源清单

---

## 1. 文档说明

| 项 | 内容 |
|----|------|
| 版本 / 日期 | v1.0 ／ 2026-11-28 |
| 读者 | 产品与项目经理、实施交付团队、架构与研发负责人、QA 与质控；可裁剪用于售前与客户沟通 |
| 套件位置 | 本文档是 `docs/panorama/` 全景套件的第一份正式产出：研究简报（research/01–05，事实源）→ 本 PRD（产品语言转写）→ 后续概要/详细设计文档（规划中） |
| 数字口径 | 所有规模与参数以五篇研究简报实测为准；`README.md`（routers 742、迁移 V001–V118 等）与 `.kiro/steering/architecture.md`（2026-05-18 快照，202 路由、10 worker 等）数字已滞后，引用处单独注明 |
| 不确定项 | 一律标注「待核实」，不臆造 |

平台规模基线（实测）：后端 905,948 行 Python、routers 879 文件、services 2,038 文件（36 子包）、PG 表 376 张（01-data 复核 375，时点差异）、迁移 V001–V274（269 个 V*.sql ＋ 214 个 R*.sql）、workers 25 文件、后端测试 1,637 个；前端 2,539 个 .vue（约 228.5 万行 TS+Vue）、views 144 个页面、121 条路由（11 个域文件，projects 域 45 条最大）、底稿模板 484 文件（xlsx 368 ＋ docx 111）、精细化规则 344 个 JSON、附注模板国企 190 / 上市 206 章节、公式预设 seed 1,433 条。

## 2. 产品定位与价值主张

**定位**：面向会计师事务所的审计全流程数字化作业平台——覆盖「承接与计划 → 控制测试 → 实质性程序 → 完成与报告」，把账表导入、查账穿透、底稿编制、审定数、报表/附注/审计报告出品物收敛在一条以**审定数为单一数据源**的主线上。

价值主张四条：

1. **审定数单一数据源**：调整分录 → 审定试算表 → 财务报表 → 附注 → 出品物双向联动，上游变更全链 stale 传播，杜绝「表与表数字对不上」。
2. **四式联动**：底稿 Excel ＋ HTML ＋ Word ＋ structure.json（权威数据源）四形态同源同步——EventBus（debounce 500ms）＋统一依赖图 46K 节点/36K 边 ＋ Stale Propagation Engine BFS。
3. **AI 全本地可控**：vLLM 本地推理（chat :8100 / bge-m3 :8101）＋信任域管控＋审计判断边界词拒答，客户数据不出域、无云模型硬依赖。
4. **企业级治理**：统一门禁引擎、审计链 fail-closed、数据集版本治理（staged→active→superseded 可回滚）、底稿可见性 fail-closed。

```mermaid
flowchart LR
    A["账表导入<br/>四表 tb_*"] --> B["试算表未审数<br/>trial_balance"]
    B --> C["调整分录<br/>手工/底稿汇聚/外部导入"]
    C --> D["审定试算表<br/>audited = unadjusted + rje + aje + wp"]
    D --> E["财务报表 4 张<br/>report_config 1191 行公式"]
    D --> F["底稿<br/>484 模板 · 公式 10 类"]
    D --> G["附注<br/>国企 190 / 上市 206 节"]
    E --> H["审计报告出品物<br/>docxtpl 17 套意见×企业类型"]
    F --> D
    G --> H
```

## 3. 用户与角色体系

### 3.1 系统角色（UserRole 8 值，`backend/app/models/base.py`；site_lead 为 V206 补齐的库侧既有值）

| 角色 | 定位 | 项目级权限 | 关键独占/特征动作 |
|------|------|-----------|------------------|
| admin | 系统管理员 | 全部（跳过项目校验，RLS SECURITY DEFINER 跨项目） | 用户/权限中心、报表解绑双人授权 force-unbind |
| partner | 项目合伙人（签字注师） | edit(3)，仅限自己名下项目 | `sign:execute`、`archive:execute`、`project:delete`、`qc:initiate`（PARTNER_OWN 6 项） |
| manager | 项目经理 | edit(3) | `adjustment:review/delete`、`workpaper:review_approve/reject/escalate`、`approve_workhours`（MANAGER_OWN 22 项） |
| auditor | 审计编制人 | edit(3)（底稿编制） | `workpaper:edit+submit_review`、`adjustment:*` 录入、`independence:edit`（基础集 10 项） |
| qc | 质控合伙人 | review(2) | QC_OWN 4 项；无底稿写权限（WORKPAPER_WRITE 403） |
| eqcr | 独立复核人 | review(2) | `view_eqcr / record_opinion / shadow_compute / approve_eqcr`（5 项） |
| readonly | 只读 | readonly(1) | 仅查看；知识库写动作 403 |
| site_lead | 站点负责人 | 对齐 manager | 权限别名归一与 manager 一致（前后端同源映射） |

角色继承：admin ＞ partner ＞ manager ＞ auditor；partner/manager 权限必须为下级 superset。

### 3.2 项目级权限三级

项目角色 ProjectUserRole 6 值（partner/manager/auditor/qc/eqcr/readonly）；权限级别 `PermissionLevel`：**edit(3) ＞ review(2) ＞ readonly(1)**（PERMISSION_HIERARCHY，`backend/app/deps.py` 成员行直接查库，权限缓存已移除）。归档项目写操作返回 423（仅 project:view / archive:manage 放行）。

### 3.3 按钮/操作级权限（前后端共享矩阵）

单一入口 `can(role, action, resource, context)`：**6 角色（assistant/manager/partner/qc_partner/eqcr/readonly）× 6 资源（workpaper/adjustment/report/note/template/project_settings）× 8 动作（edit/review/approve/delete/export/import/refresh/view）**。后端安全边界真源 `backend/app/permissions/permission_matrix.py`，前端 `audit-platform/frontend/src/permissions/permission-matrix.ts` 仅 UX 镜像（按钮显隐/只读态）。特殊规则：view 恒允许；锁定底稿仅 partner 可 edit；reviewStatus=approved 后任何角色不可 edit。

### 3.4 底稿级可见性（fail-closed）

可见集唯一公式：**（委派集 ∪ 历史授权集）∩ scope_cycles**（`backend/app/services/wp_visibility/visibility_query.py`）。列表/render-config/checklist/download/附件/OnlyOffice 全部服务端强制；未委派资源统一 404（不区分原因，防信息泄露）；仅因历史授权可见 → readonly。撤权与 policy epoch 同事务提交，Redis 只做提交后 fan-out，DB epoch ≤1s 兜底。

### 3.5 认证

JWT access 24h / refresh 30d；黑名单 ＋ SoD 撤销检查；密码 bcrypt cost 12（`backend/app/core/security.py`、`backend/app/deps.py`）。前端 token 存 sessionStorage，多标签页 Web Locks 单飞刷新 ＋ BroadcastChannel 同步（`audit-platform/frontend/src/stores/auth.ts`）。

### 3.6 组织层级与数据权限（总公司 → 分公司）——需求与现状差距（v1.0 增补，2026-11-28）

**业务需求口径**：① 组织两级：总公司→分公司；② 总公司管理员可见所有项目；③ 分公司管理员仅可见本分公司下的项目；④ 合伙人挂靠在分公司名下。

**现状实测**：

- **无 Organization/分公司实体**。最接近的组织载体是部门树 `sys_dept`（V150 建表，`parent_id` 自引用 + `head_id` 负责人，`backend/app/models/core.py:30`；`/api/departments` 支持树查询，`backend/app/routers/departments.py:273`）。
- 用户侧组织字段：`users.dept_id`（部门关联，认证与操作日志在用）、`users.office_code`（仅 custom_template_ingestion 派生 organization_id 使用，存量大量为空、缺失回落 `'default'`，`backend/app/services/custom_template_ingestion/authorization.py:200`）、`users.parent_partner_id`（下属账号挂合伙人，方向 staff→partner，`backend/app/models/core.py:78`）。
- 项目可见性唯一真源 `get_visible_project_ids`（`backend/app/deps.py:615`）：**admin → 全部**；partner → 六来源并集（`backend/app/services/partner_visibility_service.py`）；其他角色 → `project_users` 成员行；以上再并集"部门负责人可见集"。
- 部门负责人机制：`dept_head_visibility_service` —— `sys_dept.head_id` 指向的用户可见「本部门＋子孙部门**成员参与**的项目」（口径 = 项目的创建人/经理/签字合伙人/成员行的 `dept_id` ∈ 负责人部门子树，`backend/app/services/dept_head_visibility_service.py:75`）；在单项目门禁中**仅授予 readonly**（`backend/app/deps.py:325-331`："仅授予 readonly：更高操作仍需真实成员行"）。
- 权限中心 `sys_role`/`sys_user_role`/`sys_role_project` + data_scope（1 全部 / 2 自定义 / 5 仅本人 / 6 我参与）；**部门维度的 data_scope=3（本部门）/4（本部门及以下）曾设计后明确废弃**（`backend/app/models/sys_permission.py:72-76`："部门维度不实现，解析层降级为 SELF"）。
- `projects.relation_to_parent` 的 branch/subsidiary 是**被审计单位**的企业树口径（合并报表用），与事务所内部组织无关（`backend/app/models/core.py:154`）。

**差距对照**：

| 需求 | 现状 | 结论 |
|---|---|---|
| 总公司管理员看所有项目 | `admin` 系统角色 = 全局可见 + 跳过项目校验（`deps.py:308`、`deps.py:624`） | ✅ 已支持（语义为超管，与组织结构无关） |
| 分公司管理员只看本分公司项目 | 无对应角色；近似做法 = 设为分公司部门 `head_id`，但**只有只读可见**，且口径靠成员 `dept_id` 传递（未回填则漏判） | ⚠️ 仅近似，无管理权、可靠性依赖数据质量 |
| 合伙人挂在分公司名下 | partner 可见性六来源不含组织维度；挂靠只能设 `dept_id`/`office_code`，当前不产生任何权限效果 | ⚠️ 可挂靠但不生效 |
| 总公司→分公司两级组织 | `sys_dept` 树可承载层级，但语义是"部门"非"分公司"；无组织实体 | ⚠️ 载体在、语义缺 |

**规划方向（待立项，二选一）**：

- **方案 A（配置级，零迁移）**：`sys_dept` 直接当组织树用（总公司=根、分公司=子部门），分公司管理员 = 该部门 `head_id`，合伙人/成员回填 `dept_id`。代价最小，但可见性只读、且"项目归属"靠成员传递，数据质量要求高。
- **方案 B（实体级，推荐长期）**：新增组织实体（或赋予 `sys_dept` 组织语义）；`projects.org_id` 落项目归属（默认=签字合伙人所在分公司）；分公司管理员走权限中心 `sys_role` 新角色并**复活 data_scope=4（本组织及以下）**——需新 spec 推翻"部门维度不实现"的既有裁决并 ADR 化；`UserRole` PG 枚举不动（库为准原则，避免枚举漂移，参见 `backend/app/models/base.py:26` 注释）；可见性/单项目门禁/RLS/`wp_visibility` 同步 org 维度；存量迁移按 `office_code`＋部门树回填。


## 4. 业务范围与适配

### 4.1 会计准则 × 审计类型

准则解析 `resolve_applicable_standard` 按项目类型动态匹配报表配置（README 产品口径）。审计类型 6 种：**年度 / 专项 / IPO / 内控 / 验资 / 税审**，建项向导以 project_type 承载；各类型的专属底稿模板覆盖深度「待核实」。

| 会计准则 | 报表行次/附注模板落地现状 | 说明 |
|----------|--------------------------|------|
| 企业会计准则（国企 soe / 上市 listed × 合并/单体） | 已种子化：report_config_seed 22 组配置 1191 行；附注模板 soe 190 节 / listed 206 节 | 年审主力场景，`backend/data/report_config_seed.json` |
| 小企业会计准则 | 准则解析支持；报表配置覆盖「待核实」 | README 多准则口径 |
| 政府会计准则 | 同上「待核实」 | 同上 |
| IFRS | 同上「待核实」 | 同上 |

### 4.2 科目体系与底稿科目映射

- 标准科目表：`backend/data/standard_account_chart.json` enterprise 标准 174 个科目（实测；architecture.md 记 166 为旧口径，以 JSON 实际条数为准）。
- **底稿科目映射 1,025 条（v2025-R5）**：`backend/data/wp_account_mapping.json` 实测 1,025 条 mappings（1,025 个唯一 wp_code），五级映射 `wp_code → account_codes → report_row → note_section_soe / note_section_listed`；作用是按科目自动圈定底稿范围并锚定报表行次与附注章节归属（architecture.md 记 206 条为早期子集口径，已滞后）。
- 客户科目 → 标准科目映射：`account_mapping` 由 `mapping_service.auto_match` 生成（幂等自愈），数据集激活事件自动触发。
- 章节号权威源：`backend/data/note_template_variant_matrix.json`（v2026-1，每账户四变体 soe/listed × 单体/合并）。

## 5. 功能模块总表

域划分口径：`router_registry` 现为 **5 注册组（system / workpaper / report / collaboration / cycle_engines）＋完整性守卫**（`backend/app/router_registry/__init__.py`）；`.kiro/steering/architecture.md` 的「11 业务域」为早期业务分组视图，本节沿用其业务口径组织功能清单。另有 `docs/architecture/domain-boundaries.json` 实测 **22 域**（16 业务 ＋ 3 后端分层 ＋ 3 前端分层）；前端 121 条路由分布 11 个域文件。

### 5.1 域一：基础设施（认证/健康/WOPI）

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 登录与令牌 | JWT 签发/刷新、黑名单、SoD 撤销 | `POST /api/auth/login`、`/refresh`（backend/app/api/auth.py） |
| 健康与探针 | /api/health 13 字段；存活/就绪探针供灰度停机 | backend/app/api/health.py、backend/app/api/probes.py |
| WOPI 兼容 | OnlyOffice DocServer 拉取/回调（机对机 public 端点） | backend/app/api/wopi.py |
| 当前用户 | 下发 permissions 供前端按钮级判定 | `/api/users/me`（backend/app/api/users.py） |

### 5.2 域二：项目与向导（建项/导入/映射/数据集版本）

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 建项向导 | 客户/年度/准则/项目类型/企业子类/自定义模板 | `/projects/new` → ProjectWizard.vue（stores/wizard） |
| 账表导入 v2 | 探测→识别→分块解析→staged 数据集→门控→激活 | `POST /detect`、`/submit`（backend/app/routers/ledger_import_v2.py:104、:228） |
| 数据集版本治理 | activate/rollback/purge、ActivationRecord 留痕 | backend/app/services/dataset_service.py:136、:305 |
| 科目表与映射 | auto_match 幂等自愈，激活事件自动触发 | backend/app/services/mapping_service.py；`/projects/:id/mapping` |
| 列映射历史 | 用户确认列映射复用契约 | import_column_mapping_history 表 |

前端 projects 域 45 条路由为本域最大页面集（trial-balance / adjustments / ledger / mapping / ledger-import / consolidation / task-tree 等，`audit-platform/frontend/src/router/domains/projects.ts`）。

### 5.3 域三：查账与试算

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 试算表三步重算 | 未审数 → 调整列 → 审定数 | backend/app/services/trial_balance_service.py:59、:303、:409；`/projects/:id/trial-balance` |
| 四表穿透 | 余额表↔序时账↔明细账↔凭证逐层下钻＋金额反查；balance-tree 三层树＋服务端分页 | `/projects/:id/ledger` → LedgerPenetration.vue；backend/app/services/ledger_penetration.py |
| 调整分录 | 25 端点；状态机 draft→pending_review→approved/rejected；协作接力/客户已入账/外部导入 | backend/app/routers/adjustments.py；backend/app/services/state_machines/adjustment_sm.py:14 |
| 重要性水平与错报 | materiality 联动试算表；未更正错报独立登记（与调整分离） | backend/app/models/audit_platform_models.py（unadjusted_misstatements） |
| 辅助维度汇总 | 按维度冗余存储模型重建汇总树 | backend/app/services/smart_import_engine.py:3147 |

### 5.4 域四：报表与附注

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 报表生成 | 公式依赖拓扑序逐行求值＋上期解析＋陈旧告警 | backend/app/services/report_engine.py:1269；`/projects/:id/reports` |
| 报表配置编辑 | 项目级 `project:{id}` 覆盖准则行；空公式＝停用不回退 | `/projects/:id/report-config` → ReportConfigEditor.vue |
| 附注编辑 | TipTap 富文本；J 跳转/R 定向刷新/S 结构化同步三链 | `/projects/:id/disclosure-notes`；backend/app/services/wp_disclosure_sync_service.py:795 |
| 国企↔上市转换 | 模板丝滑切换，保留用户编辑（ADR-021） | backend/app/services/note_conversion_service.py |
| 审计报告与出品物 | docxtpl 占位符渲染（17 套意见×企业类型）；DeliverableCenter 编辑回填 | backend/app/services/report_body_service.py:421；`/projects/:id/audit-report`、`/projects/:id/deliverable-center` |
| 报表溯源 | cell 提取源与追溯码 | `/projects/:id/report-trace` → ReportTracePanel.vue |

### 5.5 域五：底稿管理（最大域）

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 底稿列表/编辑 | GtWpRenderer 统一运行时边界（provide 8 项平台能力） | `/projects/:id/workpapers`、`.../:wpId/edit` → WorkpaperEditor.vue |
| 底稿生成 | 幂等 ensure_working_paper；程序指派/手动双触发 | backend/app/services/workpaper_generation_service.py:24；`POST /api/workpapers/generate-from-index`（backend/app/routers/wp_render_config.py:528） |
| 渲染管线 | componentType 226 个 × RENDERER_DISPATCH 171 键；单 sheet 失败隔离 | backend/app/routers/wp_render_strategies/__init__.py:170 |
| 提交复核/复核对话 | 5 项门禁；4 级复核任务；批注状态机；退回自动建工单 | `POST /api/working-papers/{wp_id}/submit-review`（backend/app/routers/wp_review_router.py:193） |
| 精细化规则 | 344 个 JSON（A 级 77 含 layout/key_rows/detail_discovery） | `/api/wp-fine-rules`（backend/data/wp_fine_rules/） |
| 公式管理 | 三子系统 formula_management(48)/formula_settings(72)/formula_push(58)；自定义 wp_formula；预设库 seed 1,433 条 | backend/app/services/formula_*/ |
| 版本链 | 自动快照＋版本抽屉 | backend/app/services/version_line_service.py；GtWpVersionTrail |
| 可见性/委派 | fail-closed 计算＋epoch 失效 ≤1s | backend/app/services/wp_visibility/ |

### 5.6 域六：合并报表

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 合并范围与建树 | 范围确认＋层级链防环；范围变更事件自动建树 | `/projects/:id/consolidation`；backend/app/services/consol_scope_service.py |
| 差额表引擎 | data/elim/aggregate 三类节点全量重算 | backend/app/services/consol_worksheet_engine.py（recalc_full） |
| 自动抵销 | 4 类规则（内部往来/收入/存货未实现利润/股利），只产 draft | backend/app/services/consol_auto_elimination_service.py（ADR-203） |
| 合并试算/报表/附注 | 复用单体 ReportEngine，数据源切 consol_amount；附注按已确认映射拉取单体 | backend/app/services/consol_trial_service.py、consol_report_service.py、consol_note_subtree_reaggregate |
| 级联推送 | 审批后自下而上母公司→上层集团刷新 | backend/app/services/consol_push_service.py、consol_cascade_refresh_service.py |
| 合并锁 | 三层一致（ORM 列＋迁移＋SAVEPOINT），锁定后 423 | check_consol_lock（backend/app/deps.py） |

### 5.7 域七：团队与看板

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 人员库与委派 | 底稿主编＋程序行两层委派；批量指派策略 | backend/app/routers/assignments.py |
| 角色看板 | 合伙人/经理/个人工作台 | `/dashboard/partner`、`/dashboard/manager`、`/my/dashboard` |
| 我的程序任务 | 编制人任务视图 | `/my-procedures` → MyProcedureTasks.vue |
| 工时与预算预警 | 80%/100% 双阈值提醒 PM＋签字合伙人 | backend/app/workers/budget_alert_worker.py |
| 程序裁剪 | 数据驱动智能裁剪，取数失败 fail-safe 不裁 | `GET /api/b50/scope-accounts` |

### 5.8 域八：系统管理

| 功能点 | 说明 | 代表端点/页面 |
|--------|------|--------------|
| 权限中心/员工管理 | 角色与项目授权管理 | `/settings/permissions`、`/settings/staff` |
| 回收站 | 软删对象恢复 | `/recycle-bin` |
| 模板库与扩展 | 模板库/自定义模板接入向导/模板市场/底稿编码体系 | `/template-library`、`/extension/custom-templates`、`/extension/template-market` |
| 知识库 | 全局＋项目库、上传/检索/OCR 重试 | `/knowledge`；`/api/knowledge-library` |
| 签名管理 | 三级电子签名凭证管理 | `/extension/signatures` |
| 监管与运维 | 性能监控、事件死信查询 | `/admin/performance`、`/admin/event-dlq` |
| 归档 | 5 步串行 gate→package→cloud→lock→purge，断点续传 | `/archive`；backend/app/services/archive_orchestrator.py |
| 显示偏好 | 金额单位/字号/小数位服务端持久化 | `/display-settings` |

### 5.9 域九：门禁与治理（Phase 14）

| 功能点 | 说明 | 代表位置 |
|--------|------|---------|
| 统一门禁引擎 | 4 类 GateType：submit_review / sign_off / eqcr_approval / export_package | backend/app/services/gate_engine.py |
| 规则注册表 | QC 28 条＋SoD 职责分离等规则族，启动期注册 | startup_registry register_phase_handlers |
| 门禁语义 | not_executed 不放行（observe 降 warning / enforce blocking；ADR-CCN-07） | backend/app/services/gate_engine.py |
| 操作留痕与审计链 | 哈希链式审计日志＋分叉扫描＋隔离区＋死信 | backend/app/services/audit_chain/ |
| SLA 升级 | 24h/8h 黄橙前置预警→IssueTicket | backend/app/workers/sla_worker.py |

### 5.10 域十：任务树与编排（Phase 15）

| 功能点 | 说明 | 代表位置 |
|--------|------|---------|
| 四级任务树 | 项目任务分解与编排视图 | `/projects/:id/task-tree` → TaskTreeView.vue |
| 程序行任务 | ProcedureRowTask（V105）有序 outbox 投递＋SSE | backend/app/workers/procedure_dispatcher_worker.py |
| 事件总线 | 进程内 EventBus＋Redis Stream audit:events（MAXLEN 10000）＋SSE 推送 | backend/app/services/event_bus.py |
| 问题单 | 复核退回自动建 IssueTicket，工单失败不阻断复核 | backend/app/services/wp_review_service.py |

### 5.11 域十一：取证与版本链（Phase 16）

| 功能点 | 说明 | 代表位置 |
|--------|------|---------|
| 报表快照版本戳 | 每报表类型一个版本戳 | backend/app/services/report_engine.py:1387-1388 |
| 试算表快照与发布幂等 | 版本链快照＋tb_publish_ack（publish_token 唯一，V162） | backend/app/models/audit_platform_models.py:822-858 |
| 一致性复算 | 独立取数复算对 diff（EQCR 影子计算复用） | backend/app/services/consistency_replay_engine |
| 导出完整性 | 归档包 manifest_hash＋sha256 | backend/app/services/archive_package_builder.py:163 |
| 离线导出/导入治理 | 附注离线包下发与导入治理（ADR-022） | backend/app/services/note_offline_export_service.py |

### 5.12 AI 能力（独立小节）

| 能力 | 说明 | 代表端点/位置 |
|------|------|--------------|
| 对话与生成 | 文档/文件夹 Chat Run 两阶段（创建→SSE 事件→采纳）；底稿 AI 结论 copilot 9+ 端点；底稿 LLM 对话 SSE＋[FILL:单元格=值] 填写建议；附注 AI 正文生成/改写；70+ 循环底稿 AI 生成策略 | backend/app/routers/doc_ai_chat.py:176、wp_ai.py:44-541、wp_guidance_chat_stream.py |
| RAG 检索 | bge-m3 向量（pgvector 1024 维）＋词法权威层＋bm25s/ILIKE 兜底；机读严格模式不伪降级；Citation 溯源（doc_version/is_stale） | backend/app/services/knowledge_index_service.py:467-560 |
| AI 治理 | 熔断 3 次开路/60s 半开；限流 LLM 10 次/分、Chat Run 20 次/分；平台并发 LLM_SLOT=5；15 个审计判断边界词拒答；AI 贡献水印＋采纳留痕 | backend/app/services/llm_client.py:38-41、backend/app/middleware/rate_limiter.py、backend/app/services/ai_service.py:611-648 |
| 模型网关 | vLLM Qwen3.5-27B-NVFP4 :8100（max-model-len 32768）＋ bge-m3 :8101；本机优先/服务器兜底路由＋failover＋结构化输出 guided_json | backend/app/services/ai_service.py；docker-compose.yml |

### 5.13 OCR（独立小节）

- 统一路由（V197）：能力槽 ocr / layout_parsing，本机优先、服务器兜底，候选冷却 30s（`backend/app/services/unified_ocr_service.py:98-185`）。
- 引擎链：PaddleOCR（中文单据精度优先）→ Tesseract（速度优先）→ MinerU（可选 GPU，300s 超时）；OCR 独立容器 :9990（`backend/ocr_service/app.py`）。
- 单据识别 v2：PDF 文本层优先（前 5 页 ≥50 字符跳过 OCR）；19 类单据规则分类、12 类 LLM 兜底；识别结果与序时账自动匹配（`backend/app/services/ocr_service_v2.py`）。
- 循环底稿定制 OCR：合同/银行回单/盘点表/函证替代单据等（`backend/app/routers/wp_render_strategies/_*_ocr.py`）。
- 知识库扫描件后台 OCR：knowledge_ocr_worker 租约 15min、退避 60/300/900s（`backend/app/workers/knowledge_ocr_worker.py`）。

### 5.14 知识库与 RAG（独立小节）

- 上传：单请求 250 文件 / 单文件 50MB / 250MB（`backend/app/services/knowledge_upload_service.py:43-45`）。
- 解析链（实测，README「MarkItDown 主→MinerU OCR→PyPDF2」描述滞后）：**anydoc（Rust 主路径）→ MarkItDown → pypdf/python-docx 兜底**；扫描件标 pending 转后台 OCR。
- 检索：向量召回＋文档正文词法权威层（恒执行）＋可选 rerank＋上下文加权 0.7/0.3；权限单一判定面 fail-closed。
- 全局库入哨兵分区 GLOBAL_KB_PROJECT_ID；文档换版 mark_previous_version_stale。

### 5.15 导入导出（独立小节）

- 账表导入：20MB 流式 / overwrite 软删 / append＋基座校验双轨（`backend/app/services/import_service.py:51`、`backend/app/routers/data_import.py:24-39`）。
- 底稿导出/导入：wp_export 17 文件——ZIP＋manifest.json、元数据嵌入、确定性序列化、快照冲突检测（`backend/app/services/wp_export/`）；各循环 export-template / export-data / import-data 三端点。
- 报表 xlsx（4 sheets 模板填值）/ 附注 docx（致同 21 项排版规范，`backend/app/services/note_word_exporter.py`）/ 审计报告 docx（docxtpl 占位符）。
- pdf：LibreOffice 池化 Semaphore(2)＋60s 超时；离线包 note_offline_*（ADR-022）。
- 前端下载统一 `downloadFile`（axios blob ＋ Bearer；禁 window.open——不带 token 401）。

### 5.16 在线编辑（独立小节）

| 栈 | 场景 | 关键机制 |
|----|------|---------|
| Univer | 底稿表格在线编辑（xlsx 语义）＋ Word 底稿正文 | 快照写 parsed_data.univer_snapshot；乐观锁 X-File-Opened-At → 409 |
| OnlyOffice | ~90 个循环 sheet 高保真编辑＋出品物 Word/附注章节 | health 探活不健康自动摘除「在线编辑」；useXDualMode 族 91 文件 |
| TipTap | 附注富文本编辑 | section 同步走 S 链 canonical 端点 |
| vue-office | docx/excel/pdf 只读预览（OO 降级路径） | 懒加载 |
| 回写底座 | HTML↔OnlyOffice 双向回写域 workpaper_sync 501 文件 | SyncContract 契约强校验＋materialize_coordinator＋ooxml_security 安全门 |

### 5.17 电子签名（独立小节）

- 三级电子签名：用户名＋密码 / 手写 / CA（`backend/app/services/sign_service.py`）。
- 状态机联动：order=4 EQCR 签字 → eqcr_approved；order=5 归档签字 → final。
- 签发一致性清单：每项独立 SAVEPOINT，失败即 blocking fail-closed（`backend/app/services/signoff_checklist_service.py`）。
- 独立性声明：independence_signing_service ＋ EQCR 路由年度声明门禁 requiresAnnualDeclaration。
- 签字决策页 `/partner/sign-decision/...`（permission=sign:execute）。

### 5.18 Metabase 看板（独立小节）

- 集成 Metabase 项目级看板（audit-metabase 容器 :3000；README）。
- 平台自有可观测：`/metrics` Prometheus 三 registry 合流＋`/api/health` capacity 只读快照（db_pool / event_loop / libreoffice / bulk_import / slots / durable_queues）。

## 6. 关键用户旅程

### 旅程① 项目负责人：建项 → 导入账套 → 查账 → 生成底稿 → 出报告

```mermaid
flowchart TD
    A["① 建项<br/>/projects/new ProjectWizard.vue<br/>客户/年度/准则/项目类型/模板"] --> B["② 导入账套<br/>POST /detect → /submit<br/>识别·分块解析·staged 数据集"]
    B --> C{"③ 激活门控<br/>L2 借贷平衡 · L3 余额↔序时累计"}
    C -->|"通过"| D["激活数据集 staged→active<br/>旧 active→superseded · 事件入 outbox"]
    C -->|"blocking"| X["修复 findings 后重提<br/>或 force_activate 留痕跳过"]
    X --> B
    D --> E["自动科目映射 auto_match<br/>→ 试算表未审数 recalc_unadjusted"]
    E --> F["④ 查账穿透<br/>余额表↔序时账↔明细账↔凭证<br/>LedgerPenetration.vue"]
    F --> G["⑤ 生成底稿<br/>generate-from-index 幂等<br/>wp_visibility 指派后可见"]
    G --> H["⑥ 编制与调整分录<br/>ADJ 审批 → recalc_audited 审定数"]
    H --> I["⑦ 生成报表 4 张<br/>generate_all_reports 拓扑序求值"]
    I --> J["⑧ 附注/审计报告出品物<br/>DisclosureEditor · DeliverableCenter"]
```

### 旅程② 编制人：底稿编制 → 提交 → 复核退回 → EQCR → 签名

```mermaid
flowchart TD
    A["指派 procedure_service.init_from_templates<br/>未委派统一 404（fail-closed）"] --> B["生成底稿 ensure_working_paper 幂等<br/>workpaper_generation_service.py:24"]
    B --> C["编制（HTML/Univer/OnlyOffice 双模式）<br/>checklist_responses 批量 UPSERT + CAS"]
    C --> D["提交复核 submit-review<br/>5 项门禁（wp_review_router.py:193）"]
    D --> E{"1~4 级复核<br/>批注 open→replied→resolved"}
    E -->|"revision_required<br/>退回自动建 IssueTicket"| C
    E -->|"4 级通过"| F["EQCR 质控工作台<br/>qc_engine 14 规则 + 影子计算 diff"]
    F -->|"needs_supplement / major_concern"| C
    F -->|"sufficient"| G["电子签名 sign_service<br/>order=4 → eqcr_approved"]
    G --> H["归档签字 order=5 → final<br/>archive_orchestrator 5 步断点续传"]
```

### 旅程③ 合并报表编制

```mermaid
flowchart TD
    A["确认合并范围 consol_scope_service<br/>层级链防环 validate_lineage_dag"] --> B["自动建树<br/>CONSOL_SCOPE_CHANGED 事件（手动刷新兜底）"]
    B --> C["差额表引擎 recalc_full<br/>data/elim/aggregate 三类节点"]
    C --> D["自动抵销 4 类规则<br/>只产 draft 绝不直接生效（ADR-203）"]
    D --> E{"审计师审批"}
    E -->|"ELIMINATION_APPROVED 事件"| F["合并试算 recalculate_trial<br/>individual_sum + 分录"]
    E -->|"驳回"| D
    F --> G["对账 reconcile"]
    G --> H["合并报表 generate_consol_reports<br/>复用单体引擎 · 数据源切 consol_amount<br/>verify_balance 平衡校验"]
    H --> I["合并附注<br/>按已确认映射拉取单体附注<br/>consolidation_breakdown 溯源"]
    I --> J["自下而上推送 consol_push_service<br/>母公司→上层集团级联刷新"]
    K["合并锁 consol_lock<br/>三层一致 · 锁定后 423"] -.-> C
```

### 旅程④ 财务数据导入失败诊断修复

```mermaid
flowchart TD
    A["提交导入 POST /submit<br/>六相位检查点 · 进度 5%/万行节流"] --> B["L1/L2/L3 校验门控<br/>evaluate_activation"]
    B -->|"blocking 命中"| C["dataset=failed + staged 行清理<br/>findings 逐条指引修复"]
    C --> D["用户修复源文件重提<br/>规模异常需 force_submit=true 留审计"]
    D --> A
    B -->|"作业中断"| F["import_recover_worker 每 30s<br/>心跳超时 → resume_from_checkpoint<br/>按 current_phase 路由续跑"]
    F --> B
    B -->|"通过"| E["activate 行数 integrity check<br/>不符抛 DatasetIntegrityError 阻断"]
    E -->|"成功"| G["激活生效<br/>下游 stale 传播"]
    G --> H{"事后发现数据有误"}
    H -->|"回滚版本"| I["DatasetService.rollback<br/>active→rolled_back · previous→active<br/>绑定 final 报表时 409 SIGNED_REPORTS_BOUND"]
    H -->|"补提/追加"| J["append 语义＋基座校验<br/>expected_active_dataset_id CAS"]
```

## 7. 关键业务规则摘要（口径铁律）

| # | 规则 | 代码出处 |
|---|------|---------|
| 1 | **审定数恒等式**：audited = unadjusted ＋ rje ＋ aje ＋ wp_adjustment，四分量均已方向归一直接相加 | `backend/app/services/trial_balance_service.py:409-441` |
| 2 | **带符号求和**：tb_balance 期末可能为无符号绝对值（方向在列），SUM 前按 opening/closing_direction 归一借正贷负，否则资产≠负债＋权益 | `backend/app/services/trial_balance_service.py:93-109` |
| 3 | **叶子过滤防父子双计**：多级科目树只累加叶子（NOT EXISTS 'code.%' 前缀子行） | `backend/app/services/tb_balance_rollup.py:25-43`；`backend/app/services/four_table/leaf_aggregation.py:104-123` |
| 4 | **最长前缀映射继承**：未映射叶子回退最近已映射祖先，杜绝静默丢数 | `backend/app/services/tb_balance_rollup.py:46-63` |
| 5 | **调整净额方向归一**：贷方性质科目净额取反，保证各类别 audited 方向正确 | `backend/app/services/trial_balance_service.py:392-402` |
| 6 | **防双计**：recalc_adjustments 排除 origin='workpaper' 且仅纳入 approved | `backend/app/services/trial_balance_service.py:316-356` |
| 7 | **辅助维度校验铁律**：按 aux_type GROUP BY 求和后与主表比对；禁止全 aux 行求和（=父×2 误报） | `backend/app/services/smart_import_engine.py:1287-1328`（ADR-001） |
| 8 | **数据集可见性 B' 架构**：业务查询一律走 get_active_filter，禁用 Tb*.is_deleted==（CI 卡点 baseline 6） | `backend/app/services/dataset_query.py:27-115`；`.kiro/steering/architecture.md` CI guard |
| 9 | **回滚合规保护**：active 数据集被 final/eqcr_approved 报表绑定时拒绝回滚，409 SIGNED_REPORTS_BOUND；解绑须 admin 双人授权 | `backend/app/services/dataset_service.py:356-396` |
| 10 | **激活完整性核验**：staged 实际行数 vs record_summary 四表预期，不符抛 DatasetIntegrityError | `backend/app/services/dataset_service.py:187-212` |
| 11 | **文字回填严禁金额倒灌**：报告正文文字章节只写文字，财务数字一律走报表取数链 | `backend/app/services/report_body_service.py`（02-workpaper §6.2） |
| 12 | **报表取数前缀/区间口径**：TB('父码') 前缀聚合含子科目；SUM_TB 区间宽集合只计叶子，止码父行不计入 | `backend/app/services/report_engine.py:644-666`、:697-733 |

## 8. 非功能需求

### 8.1 性能与容量

- 请求/上传上限：请求体 ≤850MB（超限 413），上传 ≤800MB（`backend/app/middleware/body_limit.py`；`backend/app/routers/data_import.py:60-65`）。
- 20MB 流式导入：xlsx/xlsm/csv ≥20MB 自动切流式分块（`backend/app/services/import_service.py:51`）。
- 解析引擎动态切换：calamine（<50 万行，快 3-5×）/ openpyxl；内存 >80% 降级 chunk 10k（`backend/app/services/ledger_import/pipeline.py:290-341`）。
- 容量基线：200–500 并发（任务基线口径；分场景压测报告「待核实」）。
- 激活 <1s：B' 架构 activate/rollback 只改 2 行元数据，不 UPDATE 百万行（`backend/app/services/dataset_service.py:136`）。
- 路由加速：route_index 前缀树（全仓 2551 条路由）＋ lazy routes 导入期优化（约 5.9s→首次使用）；GZip ≥256KB 块卸载工作线程。

### 8.2 安全

- 权限三真源：操作级 `permission_matrix.can()`＋项目级 `deps.py`（require_project_access＋RLS）＋底稿级 wp_visibility fail-closed。
- 审计链 fail-closed：哈希链 append_entry 唯一写入内核；任何读取/校验错误上抛（AuditChainError → 503），绝不退回创世哈希继续写；分叉扫描＋隔离区＋死信（`backend/app/services/audit_chain/`）。
- 附件安全：上传隔离区独立磁盘＋TTL 24h 加密擦除；opaque-locator 禁泄露绝对路径；启动自检为 critical 任务。
- **AI TrustZone 四域**（V236）：local_device / firm_private / approved_provider / restricted；客户数据仅允许前两域；脱敏策略本机 role_based、其余 strict；出站端点白名单＋禁环境代理。
- **15 个审计判断边界词拒答**：命中（审计意见/出具报告/减值判断/合并范围判断等）即拒答，固定话术「AI 仅提供数据参考，不生成结论」（`backend/app/services/ai_service.py:611-648`）。
- AI 留痕：贡献水印＋/adopt 采纳留痕＋内容日志＋结论草稿审计链；出品物草稿水印（python-docx 后处理）。
- 知识检索权限单一判定面 fail-closed；机读严格模式空列表＝真无匹配，绝不词法伪降级。

### 8.3 可用性与可观测

- 优雅停机：SIGTERM → readyz 503 停接入 → SSE close_all → drain in-flight ≤30s → 停 worker → dispose 连接池（`backend/app/core/graceful_shutdown.py`）。
- 灰度切流：reload_handoff 热重载三模式（standalone/overlap/never）＋候选树身份校验＋候选实例 lazy routes 同步物化（`backend/reload_supervisor.py`）。
- 启动序列冻结：startup_registry 单一真源，critical 任务失败即终止启动；脱敏启动报告（`backend/app/core/startup_registry.py`）。
- **健康检查 13 字段**：status / services / redis / migration / schema_drift / audit_chain / audit_log / events / capacity / gc / reload / candidate_tree / startup；未知状态显式表达不伪装成 0（`backend/app/api/health.py`）。
- 事件无损：三类 DB outbox＋Redis Stream＋消费幂等；outbox_replay_worker 指数退避＋唯一监督重启。
- 多副本安全：Redis/PG 选主锁（`backend/app/workers/_leader_lock.py`）；部分 worker 选主接线不全为已知风险点（03-platform 简报风险 4）。

### 8.4 数据可靠性

- 数据集状态机 staged/active/superseded/rolled_back/failed；每日 03:00 purge 保留最近 3 代 superseded＋REINDEX。
- 激活/回滚全留痕 ActivationRecord（ip/duration/行数前后）；REPEATABLE READ 事务隔离＋幂等键＋attempt 四次 CAS。
- TB 发布幂等 tb_publish_ack（publish_token 唯一，V162）；版本链快照 trial_balance_snapshots / report_snapshot 版本戳。
- 归档断点续传（section_progress）；导出 Round-Trip 快照哈希冲突检测。

## 9. 版本边界与路线

### 9.1 今年范围（2026-11-28 领导沟通口径）

- **范围**：数据导入 → 查账 → 刷底稿 → 报告生成，四段主线交付。
- **本期不做**：附件册、底稿编制深水区。
- **交付方式**：年审期试点几个项目。
- 说明：以上为承诺交付/试点验收口径；平台现状代码能力面（226 个 componentType、10 个循环专属底稿组件、合并/AI/门禁等）远大于该边界，边界聚焦≠功能裁剪。

### 9.2 明年展望（来自领导沟通，规划性，落地节奏待立项确认）

- **底稿工作台在线＋桌面端**：在现有 Univer/OnlyOffice 双模式与三栏工作台基础上沉淀统一底稿工作台，并交付桌面端形态（桌面端技术选型「待核实」）。
- **AI 工作台**：在现有 Chat Run / RAG / AI 批任务（附注批量草稿、底稿批量复核）之上向工作台化整合。

## 10. 术语表与来源清单

### 10.1 术语表

| 术语 | 含义 |
|------|------|
| TB | Trial Balance 试算表；四列口径：未审数/调整净额（rje、aje）/审定数 |
| 四表 | tb_balance 科目余额表、tb_ledger 序时账、tb_aux_balance 辅助余额表、tb_aux_ledger 辅助明细账 |
| 审定数 | audited_amount＝未审数＋RJE＋AJE＋底稿调整（wp_adjustment），报表/附注/出品物唯一取数源 |
| 未审数 | unadjusted_amount，账套导入经映射归集后的试算余额 |
| AJE / RJE | 审计调整分录 / 重分类分录 |
| wp_adjustment | 底稿审定表回写产生的第四调整分量（origin='workpaper'，重算时排除防双计） |
| WP / 底稿 | Working Paper 审计工作底稿；状态机 draft→edit_complete→under_review→revision_required→review_passed→archived |
| EQCR | 项目质量复核（独立复核）；判定 sufficient / needs_supplement / major_concern |
| QC | 质控；qc_engine 14 条规则（5 阻断＋8 警告＋1 提示） |
| ACNR | Address Coordinate & Naming Registry 地址坐标与命名注册表；wp:// 五域 URI 取数底座 |
| 四式联动 | 底稿 Excel＋HTML＋Word＋structure.json（权威数据源）四形态同源联动 |
| 数据集（dataset） | ledger_datasets 版本单元，状态 staged/active/superseded/rolled_back/failed；同项目同年度唯一 active |
| B' 架构 | 可见性由 dataset.status 元数据控制（物理行 is_deleted 恒 false），activate/rollback <1s |
| outbox | 事务性发件箱：业务变更同事务写事件行，commit 后独立派发，至少一次投递 |
| stale | 联动链陈旧标记：上游变更后下游（报表/附注/底稿）标记待刷新 |
| Tier A / Tier B | 四表取数两层：Tier A 可编辑预设公式；Tier B render 策略只读溯源预填 |
| 附注（Disclosure Note） | table_data JSONB 唯一真源；三镜像（structure.json/xlsx/HTML）禁止反向直写 |
| soe / listed | 国企版 / 上市公司版模板与公式变体（附注 190 / 206 节） |
| 重要性水平 | materiality，与试算表联动 |
| 未更正错报 | unadjusted_misstatements，与调整分录分离的错报登记（错报≠调整） |
| 差额表 | 合并底稿引擎的抵销计算载体（data/elim/aggregate 三类节点） |
| fail-closed | 失败即拒绝：异常/取不到数据不放行、不降级放行（如 wp_visibility、审计链、EQCR 签名令牌） |
| fail-soft | 失败温和降级：如 LLM 兼容入口返回中文占位串不抛错 |
| scope_cycles | 底稿委派的循环范围；空集＝什么都不给（绝不回退循环级） |
| TrustZone | AI 信任域四值：local_device / firm_private / approved_provider / restricted |

### 10.2 来源清单

| 来源 | 说明 |
|------|------|
| `docs/panorama/research/01-data.md` | 数据域实证：导入→数据集版本治理→四表→试算→调整→审定数→报表口径 |
| `docs/panorama/research/02-workpaper.md` | 底稿域实证：生成/公式/渲染/附注三链/合并/导出 |
| `docs/panorama/research/03-platform.md` | 平台横切：启动序列/中间件/权限/事件/审计链/域划分/可观测 |
| `docs/panorama/research/04-ai.md` | AI 域实证：对话/RAG/OCR/LLM 网关/异步任务/数据安全 |
| `docs/panorama/research/05-frontend.md` | 前端实证：路由/交互规范/权限三层/在线编辑三栈/SSE 总线 |
| `README.md` | 产品概述（规模与 OCR 链路描述滞后，文中已注明） |
| `.kiro/steering/architecture.md` | 架构参考（2026-05-18 快照部分滞后，文中已注明；11 业务域口径沿用） |
| `docs/architecture/domain-boundaries.json` | 域边界（22 域实测，经 03-platform 复核） |
| 2026-11-28 领导沟通纪要 | 今年边界与明年展望口径（任务给定基线） |

> 说明：本文为转写文档，所有代码事实（含 `文件:行号`）以五篇研究简报的实读记录为准；简报之间或与 README/architecture.md 冲突时，一律采用简报实测并已在正文标注滞后项。
