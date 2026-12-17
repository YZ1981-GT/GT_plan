# F 循环公式管理第二档收口 — 任务

> 依赖波次：1 → 2 → 3 → 5 → 6；波次 4 可与 2 并行。证据与探针对象目录 `tmp_f_cycle_spec/`。

## 波次 1：F4 / F5 值来源写入方（R1）

- [x] 1. 落库条目核实与对账表
  - 1.1 读前端保存链路，核实 F4/F5 哪些表条目真会写 `checklist_responses`（design §2.2/§2.3 候选表逐条判定；不会落库的表剔除并记录理由）
  - 1.2 逐表抄前端 recalc 权威函数（字段名、回退链、舍入），产出对账表 `tmp_f_cycle_spec/W1_RECONCILE.md`（条目 × 字段 × 前端函数 × 公式）
- [x] 2. `checklist_f4_sources.py` + `checklist_f5_sources.py`
  - 2.1 照 `checklist_f1_sources.py` 范式实现（Record/prune_items/空白跳过/汇总跳过/round2），docstring 标注对照的前端函数名
  - 2.2 `f_cycle_registry.F_CYCLE_MODULES` 登记 "F4" / "F5" 两行
  - 2.3 新守卫 `test_checklist_f4_sources.py` / `test_checklist_f5_sources.py`（每表 一致/不一致/缺数据/空白行跳过/汇总行跳过；变异打红）
  - （判据：两模块守卫绿；registry 五科可枚举；gen --check 不红）
- [x] 3. 【测试】安徽录入样例 + 刷新 + 夹具 + 绑定
  - 3.1 【测试】安徽（64a7549f）F4/F5 底稿录入含金额明细（浏览器或接口），触发保存或统一刷新「底稿表间关联」
  - 3.2 现扫真库 `F4-%` / `F5-%` 值键 → 写夹具 `value_source_keys/f4.txt` / `f5.txt`
  - 3.3 `f4/f5_value_bindings.BINDINGS` 增 EACH_ROW 绑定、REALTIME 删对应 id；`value_source_field_names.py` 补字段中文名（先 grep 防重复键）
  - 3.4 守卫复跑：test_rollout_value_bindings + labels_chinese + subject_guard_suite 全绿
  - （判据：真库有 F4/F5 键且与夹具一致；零录入项目不写入——宁缺勿造分支有用例）

## 波次 2：后端勾稽（R2）

- [x] 4. 口径钉死（每条必做，记录写本任务备注）
  - 4.1 逐条读前端页面判定代码，抄「比较双方/方向/容差字面量/文案」到 `tmp_f_cycle_spec/W2_CALIBERS.md`（design §3.2 流程）
  - 4.2 借贷平衡类逐科核实页面 PIN（0.005 vs 0.01）与行内借/贷字段名
- [x] 5. `f_extra_checks.py` 实现 + 登记
  - 5.1 勾稽函数：f1.tb_diff / f3.tb_diff / f4.tb_diff / f4.cross_check（F4-1 两分类交叉验证，PIN=0.005 两段 AND，条目 `F4-1-adj-nature-rows`/`F4-1-adj-aging-rows` 不依赖写入方）/ f1.balance_check（`F1-aje-rows`）/ f3.balance_check（`F3-3-rows`）/ f4.balance_check（`F4-3-rows`）/ f5.balance_check（`F5-4-rows`）（实施时按 4.x 结论增减；三态缺数据不产出）
  - 5.2 `formula_subjects.py` 五科 check_producer 补登记（混合热点，改前查 mtime）
  - 5.3 各科 CHECK_BINDINGS 增映射、REALTIME 删对应 id
  - 5.4 新守卫 `test_f_extra_checks.py`（每条 一致/不一致/缺数据 3 例 + 边界容差；方向反转/容差变异打红）
  - （判据：新守卫绿；F1 用现有 6934 键立即有产出；REALTIME 计数相应下降）
- [x] 6. 真库产出验证
  - 6.1 【测试】安徽统一刷新后六科 subject_checks 产出落盘 `tmp_f_cycle_spec/W6_CHECKS.json`，逐条人工核对方向与差额合理
  - （判据：每条勾稽产出可见且数值与页面一致；不一致项须能解释）

## 波次 3：consistency_gate 接入（R3，依赖波次 2）

- [x] 7. `_f_cycle_checks.py` + `_f_cycle_gate_mixin.py` + `_impl.py` 方法壳 + `_branches.py` F 分支 + 热力图映射
  - 7.1 四态语义照 `_d1_checks.py` / `_d4_checks.py`；🔴 方法壳挂 `_impl.py`（约 20~30 行，照 D4 先例；分支 ID 字面量必须留在 `_impl.py`——AST 双射守卫只扫它；`_gate.py` 组合类追加 mixin）
  - 7.2 `qc_vr_heatmap._CYCLE_CHECK_MAP["F"]` 追加 `check_f_cycle_hub_checks`（旧 `check_f5_f2_triangle_reconciliation` 保留并存，不退役）
  - 7.3 gate 既有测试全绿 + 新增分支用例（五科四态）；`test_consistency_display_snapshots.HEATMAP` 同步核对
  - （判据：gate 全套绿；`_impl.py` 增量按 D4 先例形态、不越行数门基线）
- [x] 8. blocking 真库演练校准（强制项）
  - 8.1 【测试】安徽回滚事务跑完整门禁，落盘五科产出与判定 `tmp_f_cycle_gate/`
  - 8.2 构造不一致数据逐条验证「blocking 白名单项真会 blocking」（D1 教训：恒 0 = 没门禁）
  - （判据：白名单每条有正反两向证据；演练记录归档）

## 波次 4：F2 / F3 带值转正（R4，可与波次 2 并行，零新建代码）

- [x] 9. F2/F3 样例录入 → 刷新 → 转正
  - 9.1 【测试】安徽 F2（F2-47-rows / F2-3-rows）与 F3（F3-2-rows / F3-4-rows）录入含金额明细
  - 9.2 现扫键 → 补夹具 f2.txt / f3.txt → BINDINGS 增 EACH_ROW → REALTIME 删对应 id → 守卫绿
  - 9.3 顺带复扫 F1 现有 7 条绑定无过期键
  - （判据：至少各一科完成转正 REALTIME 下降；录不进的表如实记录原因不算失败）

## 波次 5：全量验证（R5）

- [x] 10. 回归差集 + 真库 + 浏览器
  - 10.1 formula_hub + formula_management + consistency_gate 全量（隔离库；DATABASE_URL 设不存在库名；跑前清 shell 残留）
  - 10.2 对 HEAD 基线 worktree 同选集按**违规集合**做失败差集，新增红 = 0（D 系既有红按文件归因清单落盘）
  - 10.3 浏览器无头脚本实测【测试】安徽 F1/F4 公式中心对话框（勾稽条目显示、0 error）
  - 10.4 真实项目只读核查（已授权口径）：F4/F5 值键现扫记录，不写入
  - （判据：差集 0 新增红；浏览器证据落 `tmp_f_cycle_spec/W5_EVIDENCE.md`）

## 波次 6：收尾

- [ ] 11. 提交与推送
  - 11.1 只挑本批文件提交；混合文件（formula_subjects / value_source_field_names / checklist_value_sources 若有）按 hunk 挑，暂存档法核对无并发 hunk 泄漏
  - 11.2 INDEX 活跃表加本 spec 行 + 统计行 chore（fix_spec_index_archive_paths.py --apply）
  - 11.3 push_version 标版本号与主要变动（分离头 worktree 若主树脏）
- [ ] 12. 可选：F2/F5 勾稽扩展（若波次 4 数据到位且 4.x 口径核实成立则做，否则记录不做理由）

## 备注

- 并发红线：不碰 D 系未提交文件；`d-cycle-formula-second-tier-closure` 会话活跃期间，`_f_cycle_checks.py` 保持独立文件（design §8）。
- 证据目录 `tmp_f_cycle_spec/`（gitignore 已覆盖 tmp_*）。
- 🔴 F 循环门禁有体系 A 旧检查 `check_f5_f2_triangle_reconciliation` 并存（design §4.2）：新分支只增不改旧；旧分支退役须另裁（涉及 `test_f5_validation_rules.py` / `backend/data/f_cycle_validation_rules.json` / 热力图）。
- 🔴 F5 落库条目名以现行键为准（`F5-2-monthly-rows` / `F5-3-other-cost-rows` / `F5-7-cost-rollforward`，无 `-rows` 后缀的例外就是这个），`F5-x-rows` 只有 LEGACY 旧键——写码前先按前端 STORAGE_KEY 常量再扫一遍（design §2.3）。

## 实施对账记录（2026-12-18 01:20 会话核对回写）

> 前会话（2026-12-17 21:00 ~ 12-18 00:35）已实施波次 1~5 全部任务但 tasks.md 勾选未回写；本会话逐项核实后补勾，未重做。

- **任务 1~3（波次 1）**：checklist_f4_sources.py / checklist_f5_sources.py 已建、_cycle_registry 已登记 F4/F5、守卫 83 passed（f4/f5 sources + f_extra_checks + f_cycle_gate_branches 四文件现跑）；夹具 f4.txt/f5.txt 现扫已写；f4/f5_value_bindings 已改（diff +117/−54）。对账表 	mp_f_cycle_spec/W1_RECONCILE.md。
- **任务 4~6（波次 2）**：_extra_checks.py + 	est_f_extra_checks.py 已建；ormula_subjects.py 五科 check_producer 已登记；真库产出验证 	mp_f_cycle_spec/W6_CHECKS.json（事务内 seed 数据，已随事务回滚）。口径表 	mp_f_cycle_spec/W2_CALIBERS.md（实际实现较 tasks 原稿增减：f1.balance_check 精确相等、新增 f5.tb_diff/f5.prior_tb_check，以 CALIBERS 为准）。
- **任务 7~8（波次 3）**：_f_cycle_checks.py（mixin 内嵌，未单开 _f_cycle_gate_mixin.py，形态照 _d_cycle_checks 先例）+ _impl.py 方法壳（L2048+，增量含分支 ID 字面量）+ _branches.py/_gate.py/qc_vr_heatmap.py F 分支均已接线；blocking 真库演练两轮 	mp_f_cycle_gate/GATE_DRILL.json/GATE_DRILL2.json——白名单 f1/f3/f5.tb_diff 正反两向证据齐，f4.cross_check 留 warning；变异反证打红。
- **任务 9（波次 4）**：F2/F3 已录入样例转正——f2_value_bindings/f3_value_bindings 已增 EACH_ROW（f2: F2-47-rows 六字段；f3: F3-2-rows 三字段 + F3-4-rows 逐行三值），夹具 f2.txt/f3.txt 已现扫更新，REALTIME 对应 id 已删。
- **任务 10（波次 5）**：全量回归差集已做（	mp_f_cycle_gate/full_worktree.txt vs ull_baseline.txt：F 域条目 0 新增红；10 条工作区独有红单跑复绿 = 并发 G 系会话噪声）；浏览器无头实测 F1/F4 公式中心 0 error（BROWSER_REPORT.json + 截图）；真实项目只读核查完成（非测试项目 F4/F5 键 0 条属预期）。汇总 	mp_f_cycle_gate/REPORT.md。
- **任务 11（波次 6）待做**：提交推送（本批文件与 I/G/H 并发会话 hunk 混在工作区，ormula_subjects.py/alue_source_field_names.py/checklist_value_sources.py/efresh.py/	able_linkage.py 等热点须挑 hunk；INDEX 统计行已是 0/12 待随本批更新）。
- **任务 12**：f5.tb_diff / f5.prior_tb_check 已在波次 2 顺带实现（CALIBERS §8）；F2 勾稽扩展未做——F2 无审定合计↔TB 型勾稽候选，维持不做。