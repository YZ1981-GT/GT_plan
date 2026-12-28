# 设计：项目看板「数据一致性」改用一致性门禁结果

## 1. 现状与选型

| 方案 | 做法 | 取舍 |
|---|---|---|
| A（选用） | 保留 `/api/projects/{id}/consistency-check` 路径，`check_full_chain` 改为「门禁结果 + 调整额一项」 | 两个前端消费方只改展示，不改地址；调整额这一项不进门禁，签字 / 导出结论不变 |
| B | 前端改调已有的 `GET /workflow/consistency-check`，删旧接口 | 调整额检查没处放，要么丢掉，要么并入门禁（改变门禁结论），不选 |

门禁现成入口：`ConsistencyGate(db).run_all_checks(project_id, year)` 返回 `ConsistencyResult`，
`checks` 为 `CheckItem`（`check_name / status / passed / severity / reason / details / branch_id`），
`status_counts()` 给五态计数；每个检查方法被 `@_guarded` 包住，异常落成 `status="error"`，不抛出。
`routers/chain_workflow.py` 的 `consistency_check` 已有同样的序列化写法，可直接照抄。

陕西华氏实测门禁耗时约 2 秒，看板刷新可接受。

## 2. 后端

### 2.1 `ConsistencyCheckService.check_full_chain`（`services/consistency_check_service.py`）

```text
gate = ConsistencyGate(db); result = await gate.run_all_checks(pid, year)
items = [序列化(c) for c in result.checks] + [await self._adjustment_snapshot_item(pid, year)]
返回 {project_id, year, checked_at, all_consistent, counts{passed,failed,not_executed,not_applicable,error}, total, checks: items}
```

- `all_consistent` = 每项 status ∈ {passed, not_applicable}，且 items 非空。
- 计数按 items 现算（含调整额一项），不复用 `status_counts()`，免得两处口径不同。
- 删除 `_check_tb_vs_balance / _check_tb_vs_report / _check_report_vs_notes / _check_tb_vs_workpaper / _check_notes_vs_workpaper`
  与 `except` 里的「降级通过」。
- `_check_adjustment_snapshot_vs_realtime` 保留方法名（`test_adj_formula_function` 钉住它存在），
  返回改为与门禁同形的字典：
  - 试算表无行 ⇒ `not_executed`，原因「试算表无数据，无法核对调整额」（原来是通过）；
  - 有不一致 ⇒ `failed`，`reason` 列前 5 条差异，`details` 写不一致条数 / 总数；
  - 全部一致 ⇒ `passed`；
  - `severity="warning"`，`branch_id="adj_snapshot_vs_realtime"`。
- 调整额这一项单独 try：异常 ⇒ `error`，原因「检查异常：…」。门禁整体调用异常 ⇒ 不吞，交给路由返回 500（前端按 R3.2 显示未执行）。

### 2.2 路由（`routers/consistency.py`）
- 两个端点的鉴权依赖改为 `require_project_access("readonly")`。
- POST 不再 `db.commit()`（检查只读；门禁用保存点，不写库）。

### 2.3 文件规模
`consistency_check_service.py` 删掉五个方法后变短，不触发行数门。

## 3. 前端

### 3.1 共享状态文案 `utils/consistencyStatus.ts`（新）
`statusLabel(status)`：passed 通过 / failed 失败 / not_executed 未执行 / not_applicable 不适用 / error 未执行（检查出错）；
`statusOrder`：failed → error → not_executed → passed → not_applicable；`severityLabel`：blocking 阻断 / warning 提示 / info 信息。
两页共用，避免各写一套。

### 3.2 `ProjectDashboard.vue` 卡片
- 顶部一行计数：通过 N / 失败 N / 未执行 N（含出错）/ 不适用 N。
- 失败与出错项逐条列出：名称 + 原因（单行截断，`title` 显示全文），最多 5 条，多出的写「另有 N 项」。
- 未执行只显示条数。
- 接口失败：`consistency` 置为错误态，显示「一致性检查未执行」+「重试」按钮（原来 `.catch(() => null)` 后显示「点击刷新加载」）。
- 「查看全部」跳 `ConsistencyDashboard`（路由名已存在）。
- ⚠ 该文件有未提交的看板改版改动（信息头、指标卡），在其之上改，不回退。

### 3.3 `ConsistencyDashboard.vue` 一致性页签
- 顶部汇总提示：全部一致 ⇒ 成功提示；否则「失败 N 项，未执行 N 项」。
- 表格按 `statusOrder` 排序：状态标签、严重程度、检查项、原因（可展开看全文）。
- 删除依赖 `passed_items / total_items / failed_items` 的卡片。

## 4. 测试
- 后端：`test_adj_snapshot_drift_signal.test_full_chain_still_has_all_six_checks` 断言的是旧 6 项，改为断言「门禁各项 + 调整额一项都在、无旧假项名」；
  新增：门禁某项异常 ⇒ 该项 `error` 且 `all_consistent=False`；调整额无试算表 ⇒ `not_executed`；路由非成员 403。
- 前端：`consistencyStatus` 单测；`ProjectDashboard.refresh.spec` 补「接口失败显示未执行、不出现通过」。
- 变异：把 `all_consistent` 判据改回只看 `passed` 计数、把 error 计入通过，测试应打红。
- 浏览器：陕西华氏看板卡片显示「失败 2」并列出两条 K1；校验页列出 81+1 项。

## 5. 风险
- 门禁结果多（华氏 82 项），看板只放计数与失败项，全部明细在校验页。
- 门禁跑得慢的项目（附注多的合并项目）看板刷新会更慢；先实测集团项目耗时，超过 10 秒再考虑缓存。
