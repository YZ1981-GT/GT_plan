# 任务：检查表计算过程入值来源库

- [x] 1. 现读前端权威实现，锁定移植清单
  - [x] 1.1 现读 `useD1InterestCheck` / `useD1EclCheck`（或实际名）/ `useD1WriteoffCheck` / `useD1SamplingCheck` / D5-4 `useD5FairValue` / D6-6 `checkRatioSummary` 宿主，逐表核键名 / 字段名 / 公式 / 容差，修订 design §1 表
  - [x] 1.2 查共享库这些键在【测试】安徽的实际行结构（只读），确定样例行

- [ ] 2. 后端共享模块 `formula_hub/checklist_value_sources.py`
  - [x] 2.1 `ChecklistSpec` + `SPECS` 注册表（D1 四表 / D5-4 / D6-6）+ `records()` 组记录（inputs 原子 / round 2 / 宁缺勿造）
  - [x] 2.2 `save()` 复用 `d2_value_sources.save`（identity `wp_checklist:{wp_code}`）

- [ ] 3. 挂钩三个 linkage（D1 / D5 / D6）
  - [x] 3.1 `linkage_d1._save_provenance` 追加检查表 records + prune 前缀
  - [x] 3.2 `linkage_d5` / `linkage_d6` 同样追加

- [x] 4. 对拍夹具与测试
  - [x] 4.1 前端 vitest 用真函数生成 `checklist_value_parity_d1.json`（含 ÷365 边界）
  - [x] 4.2 后端 pytest：夹具逐值断言 + 组记录 / 落库 / prune / 幂等单测（SQLite）
  - [x] 4.3 磁盘变异 ≥5 组全红（÷360 / 删 CROSS_SHEET / 删 prune / 不 round / 假值）+ 阴性对照绿
  - [x] 4.4 回归：`tests/formula_hub/` 候选 vs HEAD 基线失败集合差集 = ∅；前端区域 vue-tsc 无新错

- [x] 5. 实测
  - [x] 5.1 真库回滚事务：【测试】安徽跑 `link_d1`，检查键出现 + 与页面对账，回滚
  - [x] 5.2 用户放行后统一刷新 + 浏览器「数据链路 → 值来源」看到检查表键并下钻，0 console error

- [ ] 6. 收尾
  - [x] 6.1 INDEX.md / CATALOG.md 登记 + 两个一致性守卫
  - [-] 6.2 分离头 worktree + `push_version.py` 打版本推送