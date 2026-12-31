# 任务：工作底稿同步清册守卫收口

- [x] 1. 复核门：现算源码摘要，更新 `approved_source_digest`，重生成清册与产物，`--check` 退出 0
  - 复核结论见 design §1.1；遗留基线守卫绿
  - _需求：R1_
- [x] 2. task73 共用辅助函数与分层推导：`_independent_adjudicated` / `_pending_ids` / `_supplemental_ids`；`test_report_has_no_missing_profile_and_real_drift`、`test_drift_shrinks…`、`test_descriptor_is_absent…`、`test_room_observation…` 改用已裁决集合
  - _需求：R2.1、R2.3_
- [x] 3. task73 合成反例：RG-15 / RG-16 / 不可达推导 / 门禁消费漂移 / 生成器 unreachable 规则校验，各带合规对照
  - _需求：R2.2、R2.5_
- [x] 4. task73 反重言式与 provenance：翻转表改 `bidirectional→single_html`；补充入口指针断言
  - _需求：R2.3、R2.4_
- [x] 5. discovery：统计重算、补充入口、resolver 常量、a51 如实待裁决
  - _需求：R3_
- [x] 6. 变异：M05 锚点修正，两份测试相关变异全部 KILLED
  - _需求：R4_
- [x] 7. 验收：两份文件全绿；相关 workpaper_sync / 遗留基线 / 前端 sync 测试不新增红；对 HEAD worktree 失败集合差集新增红 0
  - _需求：R5_
- [x] 8. 提交推送（单提交，分离头 worktree，`push_version.py`），INDEX / CATALOG / memory 同步

## 验收记录（2026-12-31，证据 `tmp_wpsync_closure/`）

- **复核门**：`approved_source_digest` `b13c406e…` → `00cd3ea6…`。重生成后入口 197、统计、能力全部不变；变化的字段只有 `mounts` 42 条、`profile_source` 136 条、`wp_match` 18 条。两个生成器 `--check` 退出 0。
- **测试**：task73 46 passed，discovery 20 passed；加上遗留基线与清册契约共 79 passed。
- **变异**：`mutate_sync_editor_host_discovery.py` 7/7 符合预期（M02 按设计 GREEN）。M05 锚点原是旧 resolver 名，命中 0 次。M01 原先改的是 Map 键，属于等价变异，此前被红测试掩盖，已改为删掉整条白名单项，并加 `must_contain`。task73 另写一次性变异 13 条，全部 KILLED。
- **回归差集**：选集为 `tests/workpaper_sync`（558 个文件）加根目录 3 个读清册的测试，共 18100 例，对照 HEAD worktree。新增红 0，修复 20（本 spec 17 条，另 3 条是重生成后转绿的循环投影 / 产物检查）。全量跑测期间并发会话改过挂点源码（当时现算摘要为 `d0fcde1b…`），工作区有 6 条生成器用例因此报「source mounts changed」；基线那边同样是红的，跑完后 `--check` 回到 0，单独重跑也通过。前端 `sync/__tests__` 60 个文件 1666 例全部通过。
- **行数门**：改写后 task73 文件 1515 行，超过白名单基线 1203 +5%。拆成三份：`test_task73_entry_profile_manifest.py`（853 行，第 1~4、7 节）、新的 `test_task73_cross_rules_real_manifest.py`（549 行，第 5、6 节），以及共用常量与推导 `_test_task73_manifest_support.py`（198 行，不被 pytest 收集）。夹具留在各测试文件里，从模块导入夹具会让 ruff 报 F811。拆分后合计仍是 46 passed，`ruff --select F` 全过，13 条变异重跑仍全部 KILLED。
- **范围外**：补充 entry 观察器签名、a51 的 BP-* 阻断项。
