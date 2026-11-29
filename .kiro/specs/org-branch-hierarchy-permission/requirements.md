# 组织层级与分公司数据权限（方案 B，实体级）— 需求

> 用户拍板（2026-11-28）：方案 B（实体级）。需求口径：① 组织两级：总公司→分公司；② 总公司管理员可见所有项目；③ 分公司管理员仅可见本分公司下的项目；④ 合伙人挂在分公司名下。
> 现状调研与差距分析见 `docs/panorama/01-PRD-产品需求文档.md` §3.6（v1.0 增补）。

## 背景

- 平台无 Organization/分公司实体；`users.office_code` 仅被 custom_template_ingestion 用作派生（存量大量为空，缺失回落 `'default'`），无权限语义。
- 项目可见性唯一真源 `deps.get_visible_project_ids`（`backend/app/deps.py:615`）：admin→全部；partner→六来源并集（`partner_visibility_service.py`）；其他→`project_users` 成员行；再并集部门负责人可见集。
- 部门负责人机制（`dept_head_visibility_service.py`）只授 readonly 兜底，且"项目归属"靠成员 `dept_id` 传递，不可靠。
- 权限中心 `sys_role`/`sys_user_role`/`sys_role_project` + data_scope：1 全部 / 2 自定义 / 5 仅本人 / 6 我参与；**3（本部门）/4（本部门及以下）已明确废弃**（`backend/app/models/sys_permission.py:72-76`），normalize 遇之降级为 5 并告警。
- `UserRole` 是 PG 枚举（库为准原则，`backend/app/models/base.py:26` 注释）：**本 spec 不新增枚举值**，分公司管理员走权限中心 `sys_role`，避免 enum 漂移。

## 需求

### R1 组织实体
1. 新表 `organizations`：id / name / code（未软删内唯一，partial unique index，同 `sys_role.role_key` 手法）/ org_type（`head_office`=总公司、`branch`=分公司）/ parent_id（自引用 FK，总公司为根、分公司挂根；预留多级）/ status（沿用 `'0'` 正常 `'1'` 停用约定）/ sort_order / description；软删 + 时间戳 Mixin；配对回滚脚本。
2. 端点 `/api/organizations`：树查询（全员登录可读，供下拉）、CRUD 与停用（仅 admin）；停用组织的账号与项目不迁移不阻断，仅禁止新建归属。
3. `users.org_id`（FK organizations，可空过渡）；`projects.org_id`（FK，可空过渡）。`dept_id` 与 `org_id` 并存：部门=行政/汇报线（`sys_dept` 现状不动），组织=法人分所（本 spec 新增）；两者不合并、不互写。

### R2 分公司管理员（权限中心新档 data_scope=7）
1. 新常量 `DATA_SCOPE_ORG = 7`（"本组织及以下"）：加入 `VALID_DATA_SCOPES` 与 `PRIORITY_ORDER`（位于 2 与 6 之间）；`normalize_data_scope` 对 7 原样保留；**3/4 的废弃降级语义一字不动**（`sys_permission.py:72` 的裁决保持，新档以 7 落地，ADR 化说明）。
2. `role_service.validate_data_scope` 放行 7；`SysRole.data_scope` 列注释同步。
3. seed 角色「分公司管理员」：`sys_role` 插入 `role_key='branch_admin'`、`data_scope=7`（幂等 INSERT WHERE NOT EXISTS，INT 自增主键）；账号经 `sys_user_role` 绑定（覆盖写语义沿用）。
4. 生效组织范围 = 绑定账号的 `users.org_id` 所在组织 + 其全部子孙组织；`org_id` 为空 → **空集**（fail-closed，绝不放行全部）。
5. admin 语义不变（全局超管）；partner 系统角色语义不变（可见性仍六来源并集）；`site_lead` 不动。

### R3 项目归属
1. 建项写入 `projects.org_id`：向导创建时 = 签字合伙人 `org_id`（已设置时）否则创建人 `org_id`；均空 → NULL（=总部/未归属）。
2. NULL 归属项目：admin 可见；分公司管理员**不可见**（fail-closed）；回填完成后历史项目不再有 NULL（迁移脚本保证，回填失败即迁移失败）。
3. 存量回填（幂等、dry-run 可预览）：项目 `org_id` 按 签字合伙人→经理→创建人 的 `org_id` 优先级回填；用户 `org_id` 按 `office_code` 映射表回填，无映射的由 admin 在界面手工分配（回填脚本只处理有映射的）。
4. 项目转移组织（罕见）：仅 admin 可改 `projects.org_id`，写审计日志。

### R4 可见性与门禁（四处同步）
1. `deps.get_visible_project_ids`：在现有合成（角色短路 ∪ 成员/合伙人六来源 ∪ 部门负责人）之上 **∪ org 可见集**（绑定 data_scope=7 角色的账号：本组织及以下项目并集）。
2. `data_scope_service.resolve_scope_project_ids`：新增 scope=7 分支，返回 **本组织及以下项目集 ∪ 我参与的项目集**（后者保跨分公司协作可见；与"最终可见 = 项目级 ∩ 数据权限"的交集模型组合后，org 集在两侧同时存在故交集不丢）。
3. `deps.assert_project_permission`：成员行不足时新增与部门负责人同款的 **org 只读兜底**（绑定 data_scope=7 且 `project.org_id ∈ 用户 org 子树` → 补至 readonly；写操作仍需真实成员行/权限项）。
4. 登录契约 `login_user`（Req 8.2 admin/partner 短路判据）同步扩展 scope=7 分支，契约测试更新。
5. `wp_visibility` **不改**（底稿级仍委派制 fail-closed）；`evidence_governance.scope_guard` / `custom_query.ownership_guard` 的"全项目角色"清单**不改**（仍只有 admin）。

### R5 分公司管理员的管理能力
1. 可管理本组织账号：创建/停用/编辑 `users.org_id = 本组织及以下` 的账号（admin 之外禁止操作总部账号与其他分公司账号）。
2. 可将本组织用户加入/移出本组织项目的 `project_users`（写审计日志，并通知项目经理/合伙人）；不得修改项目本身字段、不得删除项目。
3. 上述能力以权限项挂权限中心角色（沿用 `resolve_project_permissions` 机制新增 `org:user_manage`），不在 `UserRole` 枚举上加值。

### R6 前端
1. 系统管理新增「组织管理」页：树形展示、CRUD/停用、负责人设置（仅 admin）。
2. 用户管理页：新增「所属组织」列与组织选择器（admin 全量可选；分公司管理员只读本组织）。
3. 项目列表：归属组织列 + 筛选；项目详情/向导展示归属组织。
4. 全部走既有 apiProxy/apiPaths 规范；文案中文。

### R7 安全与治理
1. fail-closed：org 判定任何异常（无绑定、org 已删、树断裂）→ 空集，记 warning，绝不 `None` 放行（对齐 `data_scope_service` Req 9.4 精神）。
2. 组织树变更、`projects.org_id` 变更、`sys_user_role` 绑定变更走既有审计日志（写操作 middleware 自动落 `logs`）。
3. 回收站恢复/合并锁定/年度锁等既有守卫不放松；`office_code` 保留列不退役（custom_template_ingestion 继续用，切换真源另立 spec）。

## 验收要点
- 三档账号矩阵：admin 看全部；「分公司管理员」只见本分公司（及子孙）项目；partner 见六来源并集（不受 org 影响）；跨分公司参与的项目在分公司管理员账号下仍可见（若他是参与人）。
- 变异必红：org 判定改恒真 → 分公司管理员看到总部/他分公司项目（用例红）；org 分支改 `None` 放行 → 空集语义用例红。
- 归档项目、回收站、合并锁定项目在 org 维度下行为与现状一致。
- `login_user` 契约测试三档账号全部通过；既有 scope=1/2/5/6 用例零回归。
