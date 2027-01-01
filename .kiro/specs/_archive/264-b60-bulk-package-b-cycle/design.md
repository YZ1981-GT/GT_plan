# 设计

## 目录登记

- 新文件 `backend/data/acnr/sources/b_cycle_ie_manifest.yaml`（行尾与 d/f/g/h/k 五份相同）：一条 `B60-1`，`api_prefix: b60-hour-budget`、`item_id: "B60-1-hour-budget-rows"`、`storage_field: remark`、`storage_mode: row_json`、`import_order: 10`、`depends_on_sheets: []`。不标 `partial`：目录里 B 循环启用导入导出的只有这一条，清单完整覆盖。
- `backend/scripts/acnr/generate_catalog.py` 的 `_ALL_CYCLES` 末尾加 `"b"`（`check_x3_deviation_registry` 要求清单文件集与生成器循环集一致）。
- 发新批次：`generate_catalog.py --write` → 同步「钉死清单四处」：`test_catalog_index_fail_closed._SNAPSHOT_CONTENT_SHA256` 补被取代批次、`test_catalog_schema_single_source` legacy 集合补被取代批次、架构文档状态节的版本号 / 快照数、重生成 `gen_editor_save_inputs.py --write` 与 `reconcile_v2_canonical.py --write`；新快照 `git add`。前端 `gen_cycle_import_export_registry.py --apply`（多一个 `b60-hour-budget` 键，生产代码按键名点取、B60 页不用它，不新增入口）。

## 批量适配器

新模块 `backend/app/services/bulk_tab/_b_cycle_adapters.py`，`register_b_cycle_adapters()` 注册 `b60-hour-budget`，模块导入即注册；`bulk_tab/__init__.py` 导入它。不进 `_PREFIX_TO_MODULE`（通用工厂按 `/{prefix}/{suffix}` 认端点，形态 B 认不出；也避免 `test_x3_*` 的键数基线）。

- 导出：`mode == "template"` ⇒ `export_template`，否则 `export_data`。
- 导入：`import_data(db, wp_id, content, strategy=…)`，`B601NotFound` / `ValueError` / `ConflictRejected` ⇒ `TabImportResult(status="failed", errors=[原因])`；成功 ⇒ `rows_imported = updated + added`、提示原样带上。

服务层 `b60_hour_budget_io`：

- `merge_rows(parsed, base, *, fill_empty=False)`：`fill_empty` 时已有行里非空的格不喂入合并（`conflict_resolver.is_field_empty` 同一判空口径）。
- `import_data(…, strategy="overwrite")`：`fill-empty` ⇒ `fill_empty=True`；`reject` ⇒ 合并结果与原行不同且原行有非空数据时抛 `ConflictRejected(sheet_code="B60-1", conflicting_item_ids=[STORE_ITEM_ID])`；未知策略 ⇒ `ValueError`（不回退覆盖）。页面导入接口不变（缺省覆盖）。

## 循环显示名

`scenario_registry` 加 `cycle_display_name(code)`：驾驶舱 `CYCLE_NAMES` 优先，没有的取本模块 `_EXTRA_CYCLE_NAMES = {"B": "初步业务"}`（与前端 `CYCLE_LABELS` 的「B 初步业务」同名）；`cycle_options_for_ui` 改用它（对话框显示「编码 名称」，原先 B 会显示成「B B」）。README「未纳入的循环」段只列不支持的循环，B 现已支持，不改。不改 `CYCLE_NAMES`（刷新范围发现等用它产 `workpaper:{循环}`）。

## 守卫

- `check_ie_catalog_sync._SUPPORTED_CYCLES` 加 `B`（全量登记，跑 Step 3 + 4）。
- `test_x3_ie_manifest_registration.test_all_cycles_literal…`：期望字面量 = 五个控制组 + l/m/n + 本次登记的 `b`。
- `test_ie_route_inventory._adapter_registry_keys` 显式触发 `_b_cycle_adapters` 的注册函数（不靠包导入的副作用）。
- `test_bulk_export_usability` 名称断言改用 `cycle_display_name`，并要求可勾选循环必须有中文名。
- `test_x3_ie_manifest_registration` 的生成器差量判据：控制组加上后来登记的 `b`（X-3 作业面仍恰为 16 张）。
- （实施中补）前端 registry 由 catalog 派生，B60-1 进 catalog 后多出 `b60-hour-budget`，但它没有形态 A 路径（`/api/workpapers/{wp_id}/b60-hour-budget/*`），`test_ie_prefix_reachability` 打红。处理：伴生模块 `tests/_ie_prefix_shape_b.py` 定义 `SHAPE_B_BY_DESIGN_PREFIXES = {"b60-hour-budget"}`（另有只许按 spec 扩充的 `SHAPE_B_BASELINE`），`test_ie_prefix_reachability` 把它并入 `NON_PATH_FORM_PREFIXES`（`.vue` 挂载点扫描禁止挂 dropdown），`{"h5", "n4"}` 的上限 2 不变、只对缺陷部分计数（该文件 HEAD 恰 800 行 = 行数门，改动净零行）；前端镜像 `ieWiringIntegrity.spec.ts` 不改、后端双向锁死只比 h5 / n4（该文件 1859 行已超前端 1500 行门且不在白名单，碰一行就被 pre-commit 拦下）；新测试 `test_ie_prefix_shape_b_by_design.py` 钉死清单不越基线、确实在 registry 里、三态 `/api/{prefix}/{wp_id}/{三态}` 齐全且没有形态 A。不加形态 A 别名路由（重复路由、动 IE 基线），也不把它排出 registry（会破坏「registry 覆盖 catalog 全部前缀」）。

## 测试

`backend/tests/test_b60_bulk_adapter.py`（真 SQLite）：注册在位；导出两模式与页面导出同字节语义；三种策略各自行为；坏文件 / 非 B60-1 失败不写库；`list_import_export` 对 B60 / B60-1 的目标是 B60-1 自己；`cycle_options_for_ui` 里 B 可勾选且名为「初步业务」。

## 隔离副本库实测

1. `pg_dump -Fd -j 8 --exclude-table-data=public.tb_aux_ledger --exclude-table-data=public.tb_ledger audit_platform` → `createdb gt_b60_bulk_1231` → `pg_restore -j 8`。
2. 隔离后端：推送 worktree 的 `backend`，`DATABASE_URL` 指向副本库、`REDIS_URL` 用独立库号 `/7`、端口 9987、不热重载；批量包文件落在 worktree 的 `backend/storage/`。
3. 隔离前端：worktree 的前端，`VITE_DEV_PORT=3037`、`VITE_API_BASE_URL=http://127.0.0.1:9987`。
4. 浏览器（无头脚本）：底稿列表批量导出 B 循环数据包 → 改包里 B60-1 文件 → 批量导入 → 副本库 B60-1 工时行与预期一致、B60 主底稿条目不变；原样导回不写库；共享库 B60-1 工时行仍为 0。
5. 收尾 `DROP DATABASE gt_b60_bulk_1231 WITH (FORCE)`，清 Redis 库 7。
