# Checklist 响应写入契约收口设计

## 1. 现状裁定

真实表 11 列：`id/project_id/wp_id/item_id/conclusion/remark/wp_ref/updated_by/created_at/updated_at/content_version`。无 ORM、无更新时间触发器、无软删除列。41 个站点全部漏 `project_id`；J2 与 M 系另有 7 个幽灵列站点。

本次不新增 ORM 或迁移。新增窄 service primitive，调用方保留业务解析与事务编排。

## 2. 共享 writer

新增 `backend/app/services/checklist_response_writer.py`：

```python
scope = await ChecklistResponseWriter.for_workpaper(
    db, wp_id, expected_project_id=None, updated_by=None,
)
await scope.upsert(item_id, remark=value)
await scope.upsert(item_id, conclusion=value)
```

`for_workpaper` 查询未删除 `working_paper`，得到权威 `project_id`；若传 expected 值则必须一致。scope 复用身份，避免逐格 SELECT。

`upsert` 规则：

- item_id 非空且不超过 64；至少提供一个合法业务字段；
- Python UTC 时间作为绑定值，避免同一事务 `CURRENT_TIMESTAMP` 固定；
- INSERT 显式写 `project_id` 与 `content_version=1`；
- 冲突只更新显式字段，同时把 `project_id` 修正为 scope 权威值，`content_version + 1`；
- 不 commit。调用方决定 flush/commit/rollback；
- 动态列只能来自 writer 内固定白名单。

D1 私有 `_d1_cells` 保留兼容导入名，内部委派共享 writer，避免跨循环反向依赖 router 包。

## 3. 迁移分组

|组|站点|处理|
|---|---:|---|
|D/C|D2×2、D3×3、D5×3、D6×1、C24×1|入口预取 scope，替换普通/逐格/辅助 upsert|
|H/J|H5、H7、J2|H5/H7 用 writer；J2 `content` 全链改 `remark`|
|L|L1/L2/L4×3/L5/L6×2/L7/L8|各请求复用 scope；两套 L6 都修，不顺带删 API|
|M|M1~M6/M8/M10|`value→remark`；删除 `status` SQL；原 JSON 行结构不变|
|N/S|N3×2/N4/N5、S×2|两套 N3 都修；S 保留 delete→insert 但由外层事务原子包裹|
|G|G6/G7×3|无当前调用方的方法仍迁移 writer，保持潜在 API 可用|

## 4. 事务改造

D2/D3/D5/D6 导入核心新增内部 `commit: bool = True`（仅 Python 调用参数，不暴露为 HTTP Query）。单独路由按默认提交；bulk adapter 显式传 `False`，由 bulk 编排统一提交/回滚。若 FastAPI 签名会暴露该参数，则抽 `_import_*_impl(..., commit)`，路由只调用 `commit=True`。

H7 移除吞异常返回计数的做法：服务抛业务/数据库异常，路由在统一 try/except 中 rollback 并返回失败。service 仍只 flush。

S 的前缀 DELETE 与后续 INSERT 必须在同一事务；writer 不在中间 commit。

## 5. 非法列映射

- J2：数据库载荷统一 `remark`；Excel 对外仍可保留“content/内容”列名，内部字典不再拼 SQL列。
- M1/M2/M6：所有 SELECT/INSERT/UPDATE 的 `value` 改 `remark`。
- M4/M5/M10：删除 `status` 的 INSERT 与 UPDATE；状态若仅为导入来源，不进入通用表。
- 同步下调 `test_raw_sql_unqualified_column_contract.py` 和 `test_checklist_responses_insert_columns_baseline.py` 的对应基线，最终 checklist 的 unknown/missing 均为 0。

## 6. PostgreSQL 测试世界

抽取 D1 PG world 为通用 fixture，DDL使用生产 `item_id VARCHAR(64)`、FK、唯一键和版本列。表驱动 case 直接调用生产 callable，执行：

1. 首次写入，核 project_id/载荷/version=1；
2. 同键更新，核行数不增/version=2/未传字段保留；
3. 第二项目相同 item_id，核隔离；
4. 注入数据库失败，核整体 rollback；
5. scope 传错 expected_project_id、软删/不存在 wp，核拒绝。

专项 case：辅助 merge、L4 三 sheet、S delete-insert、H7 HTTP、bulk all-or-nothing、G7事件。

## 7. 浏览器与回归

无头浏览器使用独立端口/上下文，验证 H5、bulk ZIP、G7、N4或M10。所有测试数据走临时项目或事务回滚，结束后核残留 0。

回归包括所有受影响模块测试、两套 AST/schema 守卫、文件行数门、路由注册/鉴权；对混合工作树做 HEAD 基线差集，禁止把并发会话红算成本批。

## 8. 风险与边界

- 不把普通导入升级为严格 CAS；现有 LWW 行为保持，严格 CAS 仍由 `WorkpaperMutationAdapter` 使用。
- 不在本批把全平台 CAS token 从 `updated_at` 改成 `content_version`。
- 不删除 G6/G7/L6/N3 的重复或死入口，以免破坏未知外部调用；先修成安全写入，后续另做死代码裁决。
- 不修改 Excel 模板业务字段、item_id、计算公式或页面布局。