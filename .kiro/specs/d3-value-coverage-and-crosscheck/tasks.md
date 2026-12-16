# D3 带值覆盖转正与勾稽口径收口（任务）

## 1. 盘点与拍板（检查点：停下等用户）

- [x] 1.1 一次性脚本逐条盘点 22 条 REALTIME（数据在哪 / 后端可否同口径重算 / 改动文件 / 风险），输出对账表 `tmp_d3_value_coverage/ROI_TABLE.md`；核实 `checklist_value_sources.py` 「D3-6/7 是录入表」断言与 `d3_analysis_totals` 分拆行数据源
  - _Requirements: R1.1, R1.2_
- [x] 1.2 勾稽方向 (a)/(b) 核实两侧取数是否同源，连同 1.1 对账表一起交用户拍板
  - _Requirements: R2_

## 2. 带值覆盖转正（按 1.2 确认范围实施）

- [x] 2.1 写入方：缺口按 design C2 补记录（伴生模块优先，不动 790 行主文件）；宁缺勿造
  - _Requirements: R1.3_
  - ✅ 2026-12-16：伴生 `d3_checklist_records.py`（D3-3 借贷平衡 / D3-4 分拆合计差异 / D3-6 行级期末 / D3-7 凭证检查汇总）+ 批 A 变动额扩 `d3_value_sources.adjudication_records`（逐行 0 也写）+ `linkage_d3` 接 `save_and_prune`（fail-open 同 D2/D4）+ prune_items 登记；`checklist_value_sources.py` 741 行（<800 门）
- [x] 2.2 登记与守卫：BINDINGS 增条 / REALTIME 删条 / 键清单夹具重采 / `test_d3_value_bindings.py` 计数与豁免集合 / parity 守卫
  - _Requirements: R1.3_
  - ✅ BINDINGS 11→20、REALTIME 22→12、CHECK_BINDINGS 0→2；`value_source_field_names` 补 D3 五条目；对拍夹具 `formula_meta_value_parity_d3.json` 重生成（vitest 生成器挂真 composable）+ parity/catalog 守卫同步；331 passed
- [x] 2.3 对拍夹具：B 类值 vitest 挂真 composable 逐值断言 + 磁盘变异点名
  - _Requirements: R1.3, 验收 2_
  - ✅ `generateD3MetaValueParityFixture.spec.ts` +8 行（批 A~D 键入夹具）；pytest 侧 `test_d3_meta_value_parity` 98 例全绿

## 3. 勾稽（仅当用户选方向 a）

- [x] 3.1 后端同口径勾稽纯函数 + check_producer / subject_checks 挂接 + CHECK_BINDINGS 登记；`test_d3_value_bindings.py` 的 check_producer=None 断言同步改写
  - _Requirements: R2, 验收 3_
  - ✅ 2026-12-16：`d3_aging_tb_check.py`（两条 id，容差 0.005 同页面 PIN）+ `formula_subjects.SUBJECTS["D3"].check_producer` + CHECK_BINDINGS 2 条 + REALTIME 移出 2 条；守卫 123 passed、formula_hub -k d3 211 passed、全量差集新增 0（14 红预存 HEAD 复现）。未提交
- [x] 3.2 三态用例（一致 / 不一致 / 一侧缺数不产出）+ 推送 `detail.checks` 引擎级用例（warnings 文字不变）
  - _Requirements: R2, 验收 3_
  - ✅ `test_d3_aging_tb_check.py` 16 例（含引擎级分派带 wp_code、warn=False、变异 2）；推送真跑（detail.checks 实测）留任务 4.2 浏览器/真库阶段

## 4. 实测与收口

- [x] 4.1 回归差集：改动文件相关测试 vs HEAD 基线，新增红 = 0；`checklist_value_sources.py` 行数门复查
  - _Requirements: 验收 2, 5_
  - ✅ 2026-12-16：formula_hub 选集（d3/d1/value_source/checklist/formula_subjects/parity）1281 passed / 10 failed，10 红在 HEAD 基线 worktree（44a48653c）逐条复现同为红（D1 域并发会话预存）⇒ 新增红 0；`checklist_value_sources.py` 741 行 < 800 门；PBT 两个反例已修（溢出比例不产记录 + 生成器名称字段不随机缺失），5 轮稳定全绿
- [x] 4.2 重药安徽（0ec33ac9，已授权）只读核查 + 触发统一刷新后带值覆盖 / 勾稽产出复核；浏览器公式中心实测控制台 0 error
  - _Requirements: 验收 4_
  - ✅ 统一刷新 link_workpapers + push_formulas 各跑一次（job succeeded）：批 A~D 26 条新值键落库（change×8 / aje×4 / ana×4 / rp×2 / vc×8，`/formula-hub/sources` 92 条全命中）；`detail.checks` 产出 `d3.aging_tb_diff` / `_prior` 两条（实测差 200,000 / 150,000，warn=false 不动告警）；无头浏览器【测试】安徽 D3-1 公式中心实测：变动额条目 + 两条勾稽「差异 200,000.00 / 150,000.00（截至 21:13）」显示，pageerror 0
- [x] 4.3 提交推送（只挑本 spec 文件；INDEX 活跃表登记）与 tasks 收口
  - _Requirements: 验收 5_
  - ✅ 2026-12-16：20 文件入提交（D3 服务 5 + 伴生 2 + 测试 6 + 夹具 1 + 前端生成器 1 + 三件套 + INDEX）；混合文件 formula_subjects.py / checklist_value_sources.py 已核对暂存版只含 D3 hunk；提交前索引态复跑 D3 选集 174 passed；分离头 worktree 直推 dev1.0（push_version 打 tag）