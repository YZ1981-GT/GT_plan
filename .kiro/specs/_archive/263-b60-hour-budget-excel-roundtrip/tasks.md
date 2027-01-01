# 任务

- [x] 1. 后端服务 `b60_hour_budget_io.py`：模板读取与哈希、`build_workbook`、`parse_workbook`、`merge_rows`、三个入口
- [x] 2. 后端路由 `b60_hour_budget_io.py` 与 `router_registry/workpaper.py` 登记
- [x] 3. 后端测试 `test_b60_hour_budget_io.py`（往返、改值、超行、按行号认、四类拒绝、规范化、无身份行、非 B60-1）
- [x] 4. 守卫与清册（IE 路由台账等）按实测更新
- [x] 5. 前端 `useB601HourBudgetIo.ts` + `GtB60Bundle` / `GtBIndex` 暴露 getter + vitest
- [x] 6. 变异测试与回归差集
- [x] 7. 浏览器实测（真实项目 B60 页导出 → 改值导入 → 比对 → 还原）
- [x] 8. 文档（INDEX / CATALOG / memory）与提交推送

## 验收记录（2026-12-31，证据 `tmp_b60_ie/`）

- **后端**：`test_b60_hour_budget_io.py` 23 passed（真 SQLite + 权威模板真文件 + 只挂本 router 的最小应用 httpx 真发请求）。运行中后端热重载后三个端点都挂 `dedicated_wp_gate`；导出两个归「不写底稿」，导入默认校验编辑锁。
- **前端**：`useB601HourBudgetIo.spec.ts` 7 例（含异步组件 ref 透传 getter）+ `vForStringRef.guard.spec.ts` 2 例；区域类型检查本批文件无新增错误（`GtB60Bundle.vue` 模板 2 个 TS7006 在 HEAD 同样存在，行号后移）。
- **变异 20/20 KILLED**：后端 12（判写不比较、空白模板行空格清值、不做规范化、不查重复身份 / 表头 / 合计行、不认 B60-1、模板导出写身份、模板外行不插到合计前、金额不转数字、不拒缺身份的现存行、不跳过已占用的模板身份）；前端组合函数 5（任何页签都交出函数、导出前不落库、导入后不重载、只读也导入、选完不清空）；守卫 3（三个函数 ref 各改回字符串 ref）。
- **回归差集**（不存在的库名，对 HEAD `0a1e32c4c` worktree 同条件）：后端 130 个文件，基线 1796 passed / 116 failed，工作区 1825 passed / 111 failed，两边共有用例新增红 0；`test_g6_sppi_import_export_ai` 5 例基线红、工作区绿，本批未碰，按并行跑抢资源的不稳定处理、不计为修复。前端 116 / 118 个 spec，基线 2378 全过，工作区 2387 全过，新增红 0。
- **浏览器**（`tmp_b60_ie/e2e_b601_io.mjs`，重药安徽，从空状态开始，13/13）：打开 B60-1 → B60 `?tab=B60-1`；工具栏「导出数据」得到权威模板、J 列模板行身份并隐藏；在模板第 7 行与合计前插入一行后「导入」⇒ 写到 B60-1 自己的底稿、新增 2 行、面板显示两行、提示行数；再导出 ⇒ 张三在第 7 行、王五在合计前、费用预算公式在；原样再导入 ⇒ 不写库、提示一致；Excel 改值导入 ⇒ 更新 2 行、行数不变；表头不对 ⇒ 400 并提示原因；切到 B60 页签「导出数据」照旧提示不支持；写库只经导入接口；除坏文件那次 400 外控制台 / 页面错误与意外 4xx·5xx 为 0。测完删掉测试写入的检查表行，与备份一致（0 行）。
- **实测抓到的缺陷**（HEAD 即存在）：`GtB60Bundle` 里工时面板、主册章节编辑器、在线编辑宿主三个字符串 ref 都在 `<el-tab-pane v-for>` 里，被 Vue 收集成数组 ⇒ 切在线编辑前面板落库抛错、主册切在线编辑前章节落库静默不执行、有改动时强制保存抛错。三处改函数 ref；全仓扫描只此一处（`NoteTablesReadonly` 的 `blockRefs` 按数组用，不算），新守卫扫全部 `.vue`。
- **writer 清册**：两个新写入函数按 `adjudicate_task74_writer_domains` 的规则表裁决为 `checklist_response_store`（与 M7 同类行同一规则），只把这两条写进 overlay。`test_workpaper_writer_inventory` 两例在 HEAD 即红（清册过期、20 个他人未裁决行），本批不重生成。
- **未做**：底稿批量导出包（B 循环在地址目录里未启用导入导出）、单张底稿带元数据导出 / 导入（共性问题）、元信息 A3~F4。
