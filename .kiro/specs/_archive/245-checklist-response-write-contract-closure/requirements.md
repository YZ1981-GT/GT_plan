# Checklist 响应写入契约收口需求

## 背景

`checklist_responses.project_id` 在 PostgreSQL 中为 `NOT NULL` 且无默认值，唯一键为 `(wp_id, item_id)`。现扫 `backend/app` 仍有 41 个裸 INSERT（39 个函数）漏写 `project_id`，其中 7 个站点还引用不存在的 `value`、`status`、`content` 列。SQLite、Mock 和只测 Excel 解析无法发现这些缺陷。

本规格修复全部 41 个站点，并收敛写入契约。现有 API、Excel 模板、item_id、JSON 形态和页面行为保持兼容；不新增数据库表或列。

## R1 全量清零与可追溯

1. 41 个现存裸 INSERT 必须逐处处理，棘轮最终为 0；不得靠删除扫描器、抬高基线、拆字符串或改写成扫描器识别不到的等价坏 SQL 绕过。
2. 每个站点须记录业务入口、载荷列、事务归属和验证证据。当前无生产调用方的 6 个站点也必须修复或在证明无调用方后删除，不能留潜在坏写入口。
3. `checklist_responses` 的合法列以 V085/V089/V098/V161 叠加后的真实 PostgreSQL schema 为准。

## R2 统一安全写入契约

1. 新增 service 层共享 writer。项目身份只能从 `working_paper` 解析；上传内容、Form 或 JSON 中的 `project_id` 不可信。
2. writer 只允许显式更新 `remark`、`conclusion`、`wp_ref`、`updated_by`，并区分“未传”与“显式清空”。禁止兼容不存在的伪列。
3. 新行写入权威 `project_id`；冲突更新保持 `(wp_id,item_id)` 唯一语义，并将历史错项目归属修正为底稿所属项目。
4. 每次成功更新推进 `updated_at` 与 `content_version`；`created_at` 保持不变。service 只 execute/flush，不 commit。
5. 同一导入批次只解析一次底稿归属，逐格写入复用 scope；不存在或已删除底稿须明确失败。

## R3 业务载荷兼容

1. 原写 `remark` / `conclusion` 的站点保持原载荷列与 JSON 形态。
2. M1/M2/M6 的 `value` 改存 `remark`，同步修复读取与导出查询；M4/M5/M10 删除不存在的 `status` 列依赖，原行 JSON 继续存 `conclusion`。
3. J2 的 `content` 改存 `remark`，导入、导出、回读和 Excel 列标题语义保持一致。
4. D2/D3/D5/D6 辅助余额 merge、S 的先删后插、L4 三 sheet 合并等原业务规则不变。

## R4 事务与错误语义

1. 单个导入请求由路由/编排层统一 commit；任何中途失败必须整体 rollback，不得留下半批数据。
2. bulk-tab `all_or_nothing` 调用 D1~D7 时，被复用导入函数不得内部 commit；单独 HTTP 端点仍保持一次成功提交。
3. H7 不得吞写库异常后返回假成功；数据库失败要回滚并向调用方返回明确失败。
4. G6/G7 保存成功后才可发布事件；数据库失败不得发成功事件，事件失败不得反向破坏已明确提交的业务语义。

## R5 权限与项目隔离

1. 标准 workpaper 路由、legacy Form 路由和 JSON 保存路由均按现有项目权限门禁执行。
2. 相同 item_id 在不同 wp/project 下互不串值；响应行的 `project_id` 必须始终等于 `working_paper.project_id`。
3. 不存在、软删除、无权限的底稿不得创建响应。

## R6 验收

1. 一次性 PostgreSQL 库覆盖首次插入、冲突更新、版本递增、项目隔离、失败回滚；不得连接共享业务库。
2. 39 个函数全部由生产 callable 或真实 HTTP 入口至少执行一次；L4 三站点、S 两站点必须真实命中。
3. 专项验证 D3/D5/D6 辅助 merge、S 删除后失败回滚、L4 多 sheet 原子性、H7 错误传播、D bulk all-or-nothing、G6/G7 事件边界。
4. 浏览器至少覆盖 H5、bulk ZIP、G7、一个 legacy Form 入口；刷新后值可回读，控制台与失败请求为 0。
5. 两套 schema 棘轮最终均为 0，相关后端回归相对基线新增失败为 0。