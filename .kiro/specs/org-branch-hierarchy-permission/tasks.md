# 组织层级与分公司数据权限（方案 B，实体级）— 任务

> 迁移号铁律：实施第一步才取号（`ls backend/migrations/V*.sql | sort -V | tail -1` 最高 +1），本文件一律写「实施时分配」，禁止预占。

- [ ] 1. 拍板 4 项（design §7）+ spec 修订定稿；产出 ADR-ORG-001（组织实体独立于部门）、ADR-ORG-002（org 维度以 data_scope=7 落地，不复活 3/4）
- [ ] 2. 迁移 V/R（实施时分配）：`organizations` 表 + `users.org_id` + `projects.org_id` + `sys_role` seed `branch_admin`(data_scope=7) + 回滚配对；ORM（Organization / User.org_id / Project.org_id / `__init__` 登记 / SysRole 注释）
- [ ] 3. `organization_service`：树查询 / CRUD / 停用 / BFS 子树（SQLite 兼容）/ org 可见集与 fail-closed（异常=空集+warning）；`role_service.validate_data_scope` 放行 7；`sys_permission.py` 常量 + `PRIORITY_ORDER` 插位 + 既有基线测试补 7 档覆盖
- [ ] 4. `data_scope_service.resolve_scope_project_ids` scope=7 分支（org 子树项目 ∪ 我参与）；`login_user` 契约与 `login_user_service` 同步；契约测试四态
- [ ] 5. `deps.get_visible_project_ids` ∪ org 可见集；`assert_project_permission` org 只读兜底（对齐部门负责人兜底形态）；变异三组（恒真 / None 放行 / fail-closed 改抛）全红并还原
- [ ] 6. 建项向导写 `projects.org_id`（签字合伙人 org 优先，否则创建人 org）；`org:user_manage` 权限项 + `org_membership_service`（分公司管理员管理本组织账号、加/移项目成员，审计 + 通知）
- [ ] 7. 路由：`/api/organizations`（树全员可读、CRUD 仅 admin）、users org 字段读写、`router_registry/system.py` 注册；回填脚本（office_code 映射 + partner→manager→created_by 项目归属，幂等 dry-run/apply）
- [ ] 8. 前端：apiPaths + 组织管理页（树形 CRUD/停用/负责人）+ 用户管理「所属组织」列与选择器 + 项目列表归属列与筛选 + 权限中心 data_scope=7 展示（RoleDataScopeManager）
- [ ] 9. 测试收口：三档账号 × 六类项目矩阵用例；既有 scope=1/2/5/6 与部门负责人、wp_visibility 用例零回归；`docs/panorama/01-PRD` §3.6 与 §5.8 增补"已实现"注记
- [ ] 10. 真库迁移执行 + 回填 apply + 浏览器实测（admin 建组织树、分配账号、分公司管理员登录看列表、跨分公司参与用例、审计日志核对）；INDEX 速递行与进度更新
