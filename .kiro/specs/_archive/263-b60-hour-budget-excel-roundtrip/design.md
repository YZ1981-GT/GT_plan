# 设计

## 后端

新服务 `backend/app/services/b60_hour_budget_io.py`（纯函数 + 三个入口）：

- 常量全部取自 `pilot_simple_checklist`（`TEMPLATE_RELATIVE_PATH` / `TEMPLATE_SHA256` / `MANAGED_SHEET` / `FIRST_DATA_ROW`~`FOOTER_ROW` / `UUID_COL` / `MANAGED_FIELD_SPECS` / `FOOTER_MARKER` / `STORE_ITEM_ID` / `ROW_IDENTITY_STORE_KEY`）与 `instrumentation_spec().row_uuid(row)`，不另抄一份。
- 模板路径用 `canonical_paths.TEMPLATE_ROOT`，自行比对哈希；不走 `ExcelIdentityCarrierGate`（那是在线编辑载体证据，导出不该依赖它）。
- `build_workbook(rows) -> bytes`：模板行写回原行，其余行 `insert_rows(FOOTER_ROW)` 后写入；复制第 23 行样式、补 `=(C+D)*E`、更新打印区域；J 列写身份并隐藏。
- `parse_workbook(content) -> list[ParsedRow]`：`data_only=True`（与在线编辑读回同口径）；表头按 `MANAGED_FIELD_SPECS` 第 5、6 位核对；文本列数字转字符串，空串记 None。
- `merge_rows(parsed, base_rows) -> (rows, stats)`：组装投影（`stable_keys()` / `get()`，字段值带 `row_key` / `value` / `is_protected`）交给 `merge_projection_into_store_rows`；喂入前对每格用 `merge.normalize_value` 与原值比较，相同则喂原值；没有 `rowUuid` 的原行原样留在原位置。
- `export_template / export_data / import_data(db, wp_id, …)`：先查 `working_paper JOIN wp_index` 认定是 B60-1；导入 `applied == 0` 且无新行时不写。

新路由 `backend/app/routers/b60_hour_budget_io.py`，前缀 `/api/b60-hour-budget`：`GET /{wp_id}/export-template`、`GET /{wp_id}/export-data`、`POST /{wp_id}/import-data`；`ValueError` → 400；路由 commit。登记 `router_registry/workpaper.py`，注册时自动挂 `dedicated_wp_gate`（可见性 + 写动作 + 编辑锁；导出命中「不写底稿」规则不查锁）。

## 前端

- 新文件 `b60/useB601HourBudgetIo.ts`：`exportTemplate / exportData / pickAndImport`，用 `downloadFile` 与 `http.post` 表单上传；导出导入前 `await panel.flushPendingSave()`，导入后 `panel.reload()`，消息按回执拼。
- `GtB60Bundle.vue`：隐藏文件框 + `defineExpose` 三个 getter，仅当 `activeTab === 'B60-1'` 且 `b601WpId` 非空时返回函数，否则 `undefined`。
- `GtBIndex.vue`：给内嵌的 `GtB60Bundle` 加 ref，`defineExpose` 同样用 getter 转出 bundle 的函数（非 B60 或拿不到时 `undefined`）。
- 渲染器按 `typeof child.handleX === 'function'` 判是否委托；返回 `undefined` ⇒ 原有兜底（通用导出模板 / 「暂不支持」提示）不变，不改 `GtWpRenderer`。

## 实施中定下的两处（2026-12-31）

- **导出模板 J 列留空，导入时空格不清值**：空白模板里一行只填一格，若按「J 列有身份 = 整行权威」处理，会把已有行的其余格清空。⇒ 导出模板不写 J 列；导入时 J 列为空的行（空白模板 / 用户插入的行）只写填了的格，J 列有身份的行（来自导出数据）空格即清空。合并后与原行逐行比较决定写不写（合并函数的改动计数会把「没填姓名、随后被丢掉的新行」也计一次）。现存行缺身份或身份重复 ⇒ 400，不猜。
- **`GtB60Bundle` 的 `v-for` 字符串 ref 是数组**（浏览器实测发现，HEAD 即存在）：工时面板、主册章节编辑器、在线编辑宿主都在 `<el-tab-pane v-for>` 里，`ref="x"` 被收集成数组，`x.value?.flushPendingSave()` 抛「不是函数」、`chapterEditorRef.value?.flushPendingSaves?.()` 静默不执行、`syncEditorHostRef.value.forceSave()` 抛错 ⇒ 切在线编辑前落库、主册切在线编辑前落库、有改动时强制保存都失效。三处改函数 ref；新守卫 `vForStringRef.guard.spec.ts` 扫全部 `.vue`（全仓仅此一处，`NoteTablesReadonly` 的 `blockRefs` 按数组用、不算）。

## 守卫与清册

- `test_ie_route_inventory.py`：新增一个形态 B 前缀 `b60-hour-budget` 三态齐全 ⇒ 三态端点 +3、分组 +1、三态齐全 +1、形态 B +1；登记为 `_POST_X3_SHAPE_B_PREFIXES`，X-3 轴算术扣掉它照旧成立，另加一条「登记的前缀必须真在运行期、三态齐全、属形态 B」。
- writer 清册：两个新写入函数按 `adjudicate_task74_writer_domains` 的规则表裁决（`checklist_store` → `checklist_response_store`，与 M7 同类行同规则），只写这两条进 overlay。清册本身在 HEAD 已过期（20 个他人未裁决行，`test_inventory_on_disk_matches_the_ast` HEAD 即红），不由本批重生成。
- 编辑锁、鉴权棘轮：注册时自动挂 `dedicated_wp_gate`（`_PROJECT_LEVEL_TOKENS` 已认它），导出命中「不写底稿」规则、导入默认校验，不需改白名单。

## 测试

`backend/tests/test_b60_hour_budget_io.py`（真 SQLite）：往返不变且不写库、改值落同一行、超出模板行、J 为空按行号认、重复身份 / 表头不符 / 缺页 / 非 B60-1 拒绝、金额规范化、无 `rowUuid` 原行保留、模板哈希；前端 vitest 覆盖 getter 只在 B60-1 页签返回函数。浏览器在真实项目 B60 页导出 → 导入 → 存储行比对后还原。
