# 任务：writer / 批量导入导出 / M10 复盘后续修复

## W0 writer 清册保真

- [x] 1. 伴生模块 `writer_inventory_instance_bindings.py` 补实例调用边，生成器接线（本体净增 ≤1 行）
- [x] 2. overlay：2 个已删函数从 overlay 移除（改定见 requirements R0.2）；新出现的 20 个公式运行时写入点加规则 `formula_runtime_mutation_entry`；`--apply` 重生成清册
- [x] 3. 清册相关测试与 HEAD 基线差集新增红 0；补实例绑定的行为测试并做变异

## W1 manifest 双哈希

- [x] 4. `content_sha256` 字段与导出循环拆分；改 `test_bulk_export_service` 断言
- [x] 5. 测试：原样导出包过导入 ZIP 检查并能预检；只改 core.xml 不推进基线；改单元格推进基线

## W1b 导入门禁

- [x] 6. `verify_readable()` + `import_plan.is_unchanged()`；`dry_run`/`run` 接线，报告新增 `unchanged`，前端标签
- [x] 7. 测试：改过的文件导入、删掉的文件标 missing、未修改文件跳过且零写入零快照、CRC 损坏整包拒绝

## W2 导入绑定路由项目

- [x] 8. `align()` 以拓扑 wp_id 为准 + `binding_conflicts`；`__project__` 整包拒绝（伴生模块 `import_plan.py`，导入服务 855→731 行）
- [x] 9. `make_bulk_preflight(expected_project_id=...)` 必填，7 个调用方传路由项目
- [x] 10. 测试：跨项目包整包拒绝零写入；preflight 跨项目 404；调用方 AST 守卫

## W3 M10 明细单一存储

- [x] 11. 现扫四条路径并在 design 补全权威形态
- [x] 12. 后端导入导出与前端保存恢复统一；读兼容旧形态
- [x] 13. 测试：往返无重复行、旧形态可读；前后端对拍

## W4 writer 加固

- [x] 14. `for_workpaper` PG 下 `FOR SHARE`；操作人缺省取请求 / 任务上下文（改定见 design W4）；`_confirm_d1_zero` 改走 writer
- [x] 15. 真 PG 并发测试 + ORM 旁路守卫

## W5 验收收尾

- [x] 16. 浏览器实测：bulk 原包导回、改包导回、跨项目包被拒、M10 往返；共享库数据精确恢复
- [x] 17. HEAD 基线差集、行数门、diagnostics；INDEX / CATALOG / memory 更新

## 验收记录（2026-12-25，聚合）

证据目录 `tmp_review_followups/`（gitignore，可能被并发会话清理）。

- **回归差集**：115 个相关测试文件，工作区对 HEAD worktree（`3f2181aa0`）：修复 14（writer 清册 / task20 / task30 / task44 / task74 门禁用例，HEAD 因清册过期而红），新增红 5 条均为新加的真 PG 用例在回归用的不存在库名上被夹具拒跑，在一次性库 `gt_checklist_writer_<hex>` 上 111 例全过（含 writer task8 / task9、D1、M10、ORM 守卫）；其余红两边相同（归档 spec 文件缺失、探针证据过期等环境项）。
- **变异**：20 个注入缺陷全部被对应用例打红（W0 实例边 2、W1 双哈希 1、W1b 未修改 / CRC 2、W2 绑定 / preflight / 包项目 4、W3 前后端 8、W4 共享锁 / 操作人 / PG 往返 3），每次按字节还原并核对哈希。
- **清册**：`adjudicate --apply`（480 条裁决）→ `generate --apply` → `--check` 通过；writer 门禁 `retired_writer_not_verifiable=0`（门禁仍因 938 条存量收敛项 BLOCKED，HEAD 上门禁直接因清册过期报错）。
- **静态**：Ruff 对 34 个改动 .py 新增告警 0；行数门 41 个改动代码文件全过（生成器 1624 = 阈值）；ESLint 0 error；改动文件 diagnostics 0；vitest M10 58 例、批量报告 21 例通过。
- **浏览器**（无头 Chromium，`tmp_review_followups/w5/e2e_m10_bulk.mjs`）：13 个场景步骤全过（「其他项目的包」原用和平物流，其 D 循环底稿未生成、导出被拒，改用医疗器械补跑）——M10 旧形态回显、首存整体改写并清空旧条目、删中间行后末行清空、刷新无重复、导出三行页面口径、改文件导入沿用行身份并记操作人；D 循环原包导回全部「未修改」且零写入零快照、改 D3-1 一行只导该表并只建一个快照、重新导出可见改动、wp_id 对不上的包与其他项目的包整包拒绝且库不变。实测中修了批量报告「成功:」空白显示（后端汇总省略 0 值）。
- **数据恢复**：四川物流、医疗器械两个项目范围 278 张表实测前后指纹一致（还原 checklist_responses / formula_push_run / platform_jobs / projects 增量基线 / workpaper_snapshots）；删除 8 条测试编辑锁记录；ACNR 失效纪元按单调计数器不倒拨、经 `increment_epoch` 前进一次让测试期间缓存失效。留痕未删：`logs` 操作日志 HTTP 记录若干、`audit_log_entries` 2 条批量导入审计（哈希链，不可删）。
- **未做 / 不在范围**：provider `phase5_m10` 的 `DETAIL_FIELDS` 键集与页面不同（投影逐键报原因）；死代码 `_m*_import_export.py`；本轮不提交、不推送。
