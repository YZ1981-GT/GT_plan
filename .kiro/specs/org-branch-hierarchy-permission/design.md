# 组织层级与分公司数据权限（方案 B，实体级）— 设计

## 1. 现状锚点（全部 2026-11-28 实读核实）

| 锚点 | 位置 | 本 spec 动作 |
|---|---|---|
| 项目可见性唯一真源 | `backend/app/deps.py:615` `get_visible_project_ids`（admin 短路 / partner 六来源 / 成员行 / ∪ 部门负责人） | ∪ org 可见集 |
| 单项目门禁 | `backend/app/deps.py:289` `assert_project_permission`（admin 跳过；成员行；部门负责人 readonly 兜底 :325-331） | 新增 org 只读兜底（同款） |
| 数据权限解析 | `backend/app/services/data_scope_service.py:211` `resolve_scope_project_ids`（1→None / 2→自定义 / 6→转调 `_project_level_visible_ids` / 5→created_by / 3/4→降级 5+告警）；`PRIORITY_ORDER` / `normalize_data_scope` / `effective_data_scope`（:180-203） | 新增 7 分支；PRIORITY_ORDER 插位 |
| 权限中心三表 | `backend/app/models/sys_permission.py`：`SysRole`（INT 自增、role_key partial unique、status '0'/'1'）、`SysUserRole`（覆盖写、无软删）、`SysRoleProject`（仅 scope=2）；校验唯一入口 `role_service.validate_data_scope` | seed 角色 + 常量 + 注释 |
| 部门负责人先例 | `backend/app/services/dept_head_visibility_service.py:75`（BFS 子树、成员传递口径）；`deps.py:325-331` 只读兜底 | org 机制照此风格实现，但口径改为 `projects.org_id` 直连（不走成员传递） |
| 登录契约 | `backend/app/schemas/login_user.py`（Req 8.2 admin/partner 短路判据）+ `login_user_service.py:112/:229` | 契约与实现同步扩展 |
| 直接消费可见集的调用方 | `routers/custom_query.py:1174/:1586`、`routers/data_lifecycle.py:67`、`routers/project_wizard.py:90/:151`、`services/custom_query/ownership_guard.py:46`、`services/evidence_governance/scope_guard.py:37` | 继承（不逐个改）；清单进回归 |
| 迁移体系 | `backend/migrations/` V001–V274 + R 配对；启动 MigrationRunner 自动执行 | 实施时取号 |

## 2. 方案决策

### D1 独立 `organizations` 表，不并入 `sys_dept`
`sys_dept` 已被部门负责人可见性占用（head_id 只读可见、成员 dept_id 传递口径）。混用会让"部门可见性"与"组织可见性"两个口径互相干扰（同一棵树上两种语义）。独立表 + 自引用 `parent_id`（总公司为根、分公司挂根，天然支持未来多级）。**ADR 化**：`docs/adr/ADR-ORG-001-organization-entity-separate-from-dept.md`（实施时随任务 2 产出）。

### D2 data_scope=7 新档，不复活 3/4
`sys_permission.py:72-76` 明文废弃 3/4（"部门维度不实现，解析层降级为 SELF"），其降级逻辑与告警被测试钉住。本 spec **不改写历史裁决**：新增 7（本组织及以下）承载组织维度，3/4 的废弃语义原样保留。`ADR-ORG-002-org-scope-as-data-scope-7.md` 记录该裁决关系。

### D3 scope=7 解析 = 本组织及以下项目 ∪ 我参与的项目
交集模型（`最终可见 = 项目级 ∩ 数据权限`）下，若 scope=7 只返回组织集，跨分公司参与的项目会被项目级侧保留、数据权限侧剔除 → 参与人反而看不见自己参与的他分公司项目。并集后：org 集在 `get_visible_project_ids`（项目级侧，R4.1）与 `resolve_scope_project_ids`（数据权限侧）**两侧同时存在**，交集不丢；未参与的他分公司项目两侧都没有 → 不可见；总部/未归属（NULL org）项目两侧都没有 → 分公司管理员不可见（fail-closed）。

### D4 门禁兜底只读 + 管理能力走权限项
单项目门禁 org 兜底对齐部门负责人先例：**仅补至 readonly**。写操作（编辑底稿/调整分录等）仍需真实成员行；「分公司管理员把本组织用户加进项目成员」走新权限项 `org:user_manage`（`resolve_project_permissions` 机制），不放开任何既有的 PARTNER_OWN/MANAGER_OWN 权限集。

### D5 组合公式（改造后）
```
项目级可见（deps.get_visible_project_ids）
  = admin短路(全部)
  ∪ partner六来源
  ∪ 成员行 / 经理 / 合伙人 / 创建人
  ∪ 部门负责人可见集          （现状保留，不动）
  ∪ org可见集(scope=7 生效者)  （新增）
数据权限（data_scope_service.resolve_scope_project_ids）
  = scope=1 → None(不过滤)
  | scope=7 → org子树项目 ∪ 我参与   （新增）
最终可见 = 项目级可见 ∩ 数据权限（None=不过滤）
```

### D6 组织子树计算
对齐 `dept_head_visibility_service.headed_department_ids` 的 BFS 手法（不用递归 CTE，SQLite 测试方言可跑）；组织规模为几十节点，**不做缓存**（预留 Redis epoch 缓存优化位，对齐 ACNR 模式，本期不实现）。

### D7 迁移与回填（号实施时分配）
- `V__organizations_and_org_scope.sql` / `R__organizations_and_org_scope.sql`：
  - `CREATE TABLE IF NOT EXISTS organizations`（id UUID PK / name / code / org_type / parent_id FK self / status / sort_order / description + created_at/updated_at 显式列，TimestampMixin 表铁律）+ `uq_organizations_code` partial unique + `idx_organizations_parent`；
  - `ALTER TABLE users ADD COLUMN IF NOT EXISTS org_id UUID REFERENCES organizations(id)` + 索引；
  - `ALTER TABLE projects ADD COLUMN IF NOT EXISTS org_id UUID REFERENCES organizations(id)` + 索引；
  - seed：`sys_role` 幂等插 `role_key='branch_admin'`（`INSERT ... SELECT ... WHERE NOT EXISTS`，status='0'，data_scope=7）。
  - 回滚：先降列后删表（DROP COLUMN org_id 两处 / DROP TABLE organizations / DELETE sys_role role_key='branch_admin'），回滚前核对无引用行。
- 回填脚本（`backend/scripts/`，幂等、`--dry-run` 默认、`--apply` 显式）：用户按 `office_code→organizations.code` 映射回填；项目按 签字合伙人→经理→创建人 优先级回填；回填完成前迁移不算落地完成（NULL=未归属期间分公司管理员侧天然 fail-closed，不产生越权）。

## 3. 影响面清单

| 层 | 文件 | 改动 |
|---|---|---|
| ORM | `app/models/core.py`（User/Project 加列）、新 `app/models/organization_models.py`、`app/models/sys_permission.py`（常量+注释）、`app/models/__init__.py` 登记 | 新增/修改 |
| 服务 | 新 `app/services/organization_service.py`（树/BFS 子树/可见集/fail-closed）；`data_scope_service.py`（7 分支）；新 `app/services/org_membership_service.py`（R5.2 成员管理） | 新增/修改 |
| 门禁 | `deps.py`（get_visible_project_ids、assert_project_permission）；`role_service.validate_data_scope` | 修改 |
| 登录契约 | `schemas/login_user.py`、`services/login_user_service.py` | 修改 |
| 路由 | 新 `routers/organizations.py`（树/CRUD）；users 路由 org 字段；向导建项写 org_id；`router_registry/system.py` 注册 | 新增/修改 |
| 前端 | apiPaths + 组织管理页 + 用户管理列/选择器 + 项目列表列与筛选 + 权限中心角色绑定（既有 RoleDataScopeManager 支持 7 档展示） | 新增/修改 |
| 迁移 | V/R 一对 + 回填脚本 | 新增 |

## 4. 测试策略

1. **契约**：`login_user` 契约扩展（admin/partner/branch_admin/普通成员四态）。
2. **矩阵用例**（隔离 SQLite）：三档账号 × {本组织项目、他分公司项目、NULL org 项目、跨分公司参与项目、归档项目、合并锁定项目}；partner+org 双身份并集；部门负责人与 org 并集叠加。
3. **变异必红**：org 判定改恒真；org 分支改 None 放行；fail-closed 分支改抛异常（三组，靶点各恰 1 次）。
4. **零回归**：既有 scope=1/2/5/6 用例、部门负责人用例、wp_visibility 用例全部原样通过。
5. **真库**：迁移在共享库执行后 `/api/health` 迁移无错；浏览器实测组织管理页、用户分配、分公司管理员登录后项目列表（三档账号走查）。

## 5. 风险

| 风险 | 缓解 |
|---|---|
| org 可见集放大（误配根节点） | `branch_admin` 绑定校验：账号 org 不得为 `head_office`（绑定时 400）；根组织只允许 admin 操作 |
| 成员传递口径残留（部门负责人机制仍靠 dept_id） | 两机制独立并存；文档明示部门机制逐步让位于 org 机制，不删（存量兼容） |
| NULL org 项目长期滞留 | 回填脚本保证历史项目非 NULL；新建路径三处兜底；health 增加 org 回填完成度指标（可选，任务 10 决定） |
| 权限中心双轨混淆（UserRole vs sys_role） | R2 明确不动枚举；`ADR-ORG-002` 记录裁决关系 |

## 6. 与既有 spec/ADR 的关系
- 依赖事实：`docs/panorama/01-PRD-产品需求文档.md` §3.6（差距分析）；`docs/panorama/04-代码实现架构图.md` §8（权限三层）。
- 不动裁决：`sys_permission.py` 3/4 废弃语义；`ADR-030`（temporary grant 表）；`wp_visibility` 委派制。
- 后续可另立：office_code 真源切换；桌面端/外网访问的组织维度（领导沟通的中长期规划）。

## 7. 待拍板（实施前确认，阻塞任务 1）
1. 组织树初始数据：admin 界面手工建 vs 提供清单由回填脚本导入（建议：界面建，脚本只做映射回填）。
2. 「分公司管理员」是否允许直接建项目（建议：允许，建项默认归属其组织；走既有建项授权 `project_creation_grants` 口径）。
3. partner 是否自动可见本分公司全部项目（建议：**否**，保持六来源并集，避免权限放大；需要时 admin 显式加成员）。
4. 分公司管理员直接加成员是否需要项目经理确认（建议：不需要确认但必通知 + 审计；如需确认改为申请单，工作量 +1 任务）。
