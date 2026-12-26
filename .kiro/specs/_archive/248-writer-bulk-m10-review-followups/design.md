# 设计：writer / 批量导入导出 / M10 复盘后续修复

## W0 writer 清册保真（R0）

**现状（2026-12-25 现扫）**：`--check` 报 65 条「overlay 裁决了但源码不存在」：63 条是 spec 245 迁移后改成实例调用的写入点（`writer.upsert` / `scope.upsert`），2 条函数已删（`_d1_import_export._impl::_upsert_d1_cell` 在 HEAD 前一版已删、`_d2_disclosure_import_export::_upsert_text` 由 spec 245 删除）。HEAD 前一版另有 28 个未裁决 writer（公式联动、附注拉数等，非本批引入）。

**方案**：新增伴生模块 `backend/scripts/gen/writer_inventory_instance_bindings.py`，在委派闭包计算前给调用方补「实例调用边」：

- 绑定形式（函数内、保守）：`x = [await] Cls(...)`、`x = [await] Cls.factory(...)`、形参注解 `x: Cls` / `Cls | None` / `Optional[Cls]`、`x = [await] f(...)` 且 `f` 在本模块声明 `-> Cls`。
- 只在 `x.leaf` 指向的 `Cls.leaf` 自身以 SQL 写内容库（`sql_update_columns` 非空）、且 `Cls` 是显式导入的类时补边，写成现有解析器认识的 `Cls.leaf` 形式。
- 范围理由（实测）：跟所有实例调用会多拉 56 行，多为交付件渲染给非底稿模型赋 `file_path`；只认「方法本身直接写」也多 35 行同类误报。只认 SQL 写内容库的方法后，63 条旧裁决恢复有效，新增 19 行均为真实内容库写入。
- 只需重新解析含「小写接收者调用 SQL 写方法同名 leaf」的模块，生成器本体只加 1 行导入、改 1 行调用（行数门基线 1547、阈值 int(1547×1.05)=1624，HEAD 1623，现 1624，不能再长）。

**overlay**：2 个已删函数**从 overlay 移除**（实施时改定：记入 `retired_adjudications` 会被 `check_workpaper_writer_revision_gate.py` 判为 `retired_writer_not_verifiable`——退役行要求源码仍在且干净，删掉的函数做不到）。新出现的 20 个公式运行时写入点在 `adjudicate_task74_writer_domains.py` 加一条规则 `formula_runtime_mutation_entry`（lane `dedicated_router`），不逐条写显式裁决。随后 `adjudicate --apply` → `generate --apply` → `--check`。

## W1 manifest 双哈希（R1）

- `ManifestFileEntry` 新增 `content_sha256: str = ""`，`to_dict()` 输出该键（导入侧只读 `files/cycles/mode`，多一个键无影响）。
- 导出循环：语义哈希 `xlsx_content_sha256` 只进 `computed_hashes` 与增量比较，并写 `entry.content_sha256`；`entry.sha256` 取 `ZipAssembler.write()` 返回的原始字节哈希。
- 不做旧包兼容：把语义哈希写进 `sha256` 的版本只存在于 v1.0.678，且该版本导出的包本来就导不回去。

## W1b 导入门禁（R2）

- `ZipReader` 新增 `verify_readable()`：`ZipFile.testzip()` 找出 CRC 损坏成员 → `ZipIntegrityError`（中文原因）。`dry_run` / `run` 第 ② 步改调它；原 `verify_integrity()` 保留给离线核对工具，导入不再调用（回填流程本来就会改文件）。
- 未修改判定：新伴生模块 `bulk_tab/import_plan.py::is_unchanged(entry, payload)`（`align` / `package_binding_failure` 也挪进这里，纯函数）：原始字节哈希等于 `sha256`，或语义哈希等于 `content_sha256`（v1.0.678 的包没有 `content_sha256`、把语义哈希写在 `sha256`，按它再比一次）。
- `run()`：快照前把未修改的条目标 `unchanged`，不进 `writable_wp_ids`、不调 `import_tab`；`dry_run()` 同样标出。报告状态 `unchanged`（前端标签「未修改」，原因「自导出后未修改，已跳过（不会覆盖库中数据）」）。前端汇总 `成功` 缺省显示 0（后端汇总省略 0 值，全部未修改 / 整包被拒时原先显示「成功:」空白）。
- 缺失文件沿用 `align()` 的 `missing`。
- `bulk_import_service.py` HEAD 已 855 行（> 800）：拆成 `_prepare` / `_load_topology` / `_preflight_writes` / `_classify` / `_mark_unlisted` / `_execute`，降到 731 行，不抬白名单。

## W2 导入绑定路由项目（R3）

- `align()`：`AlignedItem.wp_id` 改取拓扑 `wp_id`；manifest 给了不同的 `wp_id` 记入 `ImportPlan.binding_conflicts`。
- `dry_run` / `run`：manifest `project_id` 与路由项目不一致，或 `binding_conflicts` 非空 → 标 `__project__` 失败并返回（在 preflight、快照、写入之前），中文原因区分「其他项目的包」与「导出后底稿已重建，请重新导出」。
- `make_bulk_preflight(..., expected_project_id)`：必填关键字参数；传给 `gate_wp(project_id=...)`（统一门已有 `cross_project` 判定），并在拿到上下文后再核一次 `ctx.project_id`。7 个调用方全部传路由项目：`wp_bulk_router.bulk_import` / `bulk_import_rollback`、`wp_batch_ops.batch_prefill`、`wp_export_import_router.import_enhanced` / `import_resolve`、`bulk_async_runner._run_import`、`durable_job_executor.execute_bulk_import`。
- 包级判定写在 `import_plan.package_binding_failure`，`bulk_import_service._prepare` 调用。

## W3 M10 明细单一存储（R4）

**现扫（2026-12-25）**：四条路径两套形态——前端保存 `M10-2-row-{n}-data` + `remark` + camelCase（28 键）；后端导入 `M10-2-row-{NNNN}` + `conclusion` + snake_case（14 列）；导出只读 `conclusion`（页面录入的行导不出来）；页面恢复先读从没人写的 `M10-2-full-data`，再把两套混着按字符串序回显（`row-10` 排在 `row-2` 前）。删行只按新行序重写、不清原末行，刷新后末行重复。共享库 `M10-2-*` 0 行，不需迁移。批量包里 M 循环只有 X-3（`M*-3`），M10-2 只走单表导入导出。

**权威形态 = 页面形态**：条目键 `M10-2-row-{n}-data`（n 为页面行序，从 1 起），`remark` 存 `STORED_FIELDS` 这 28 个 camelCase 键的 JSON，`conclusion` 恒空。理由：页面直接回显、字段最全（发行费用、AJE/RJE、递延等只有页面有）；改后端一侧即可，不动页面编辑逻辑。否决：以 provider / 模板 30 列为准（要重写页面）；只在前端归一（导出仍漏页面行）。

- **读兼容**：旧形态按编号依次占第 1..L 行，同一行序上页面形态优先；行序按数字排。前后端各一份实现（`useM10Detail.restoreM10DetailRows` / `app/services/m10_detail_rows.restore_rows`），对同一份样例 `backend/tests/fixtures/m10_detail_rows_cases.json` 断言，落库键清单两侧逐项比对。
- **前端写**：回显了旧形态或行序不连续 ⇒ 第一次保存整体改写成第 1..N 行并清空其余条目；之后逐行保存。删行整体写回并清空原末行。`M10TabDetail` 不再读 `M10-2-full-data`。
- **后端导入**：文件行集合整体替换明细；同名工具按出现顺序配对，沿用已有行的行身份与页面专有字段。文件只有「本期赎回/转换」一列：与库里两项之和相同则保留拆分，否则转换额尽量保留、其余记为赎回并给中文提示。「期末余额」与导出值相同则不动未审期末。被替换的条目经 writer 置空（不删行，writer 只有 upsert）。文件里没有明细行 ⇒ 不改动并提示。
- **后端导出**：与页面同一套还原规则，14 列；类型、CAS37 分类导出中文；期末 = 未审期末，为 0（页面录入的行不填它）时导出页面现算期末。
- 不在范围（如实报告）：provider `phase5_m10_other_equity_instruments.DETAIL_FIELDS`（OnlyOffice / 投影用）键集与页面不同，投影会按「字段不在 provider 声明里」逐键报原因；死代码 `_m*_import_export.py` 未动。

## W4 writer 加固（R5）

- `for_workpaper`：PG 下 `SELECT project_id FROM working_paper … FOR SHARE`，锁到事务结束：并发软删要等写入事务提交；先软删且未提交时解析会等它，提交后按「底稿不存在」拒绝。SQLite 跳过。
- 操作人：`updated_by` 缺省取请求上下文的操作人（`app.core.request_actor`，`deps.get_current_user` 鉴权后登记，事件派发继承）；耐久批量导入任务没有请求上下文，执行器用 `actor_scope(claim.actor_id)` 包住导入。没有操作人的后台写入不写该列；显式传 `None` 清空。所有来源都是真实 `users` 行（`updated_by` 有外键）。否决：41 个调用点逐个传 `current_user.id`（多数在 service 深处拿不到，漏一处就静默缺失）。
- `_d1_import_export._impl._confirm_d1_zero` 原为裸 `INSERT … ON CONFLICT`（不看 `is_deleted`），改走 `upsert_d1_response`（writer）。
- 守卫 `tests/test_checklist_response_orm_bypass_guard.py`（AST）：任何类映射 `checklist_responses`，或 `ChecklistResponse(...)` 交给 `add` / `add_all` / `merge` 即红；自检四种写法都能抓到、docstring 不算。

## 验证

- 每批：Ruff / py_compile / 相关 pytest / vitest / ESLint / 行数门 / diagnostics。
- 回归：对 HEAD worktree（`tmp_review_followups/head_wt2`）跑同一批测试做失败集合差集；真 PG 用例在一次性库 `gt_checklist_writer_<hex>` 上跑，跑完删库。
- 浏览器：无头 Chromium 实测 M10 旧形态回显、增删改刷新、导出改导入；批量原包导回、改包导回、底稿已重建的包、其他项目的包；实测前后按项目范围快照比对并还原。
