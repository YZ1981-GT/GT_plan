# 任务：D 循环公式管理第二档统一收口

> 改动前必读 design.md §0 现状确认表（2026-12-17 二次现扫，HEAD = v1.0.585）+ §6 混合文件提交策略。
> 🔴 **D6 批已入库（53ac91490 / v1.0.576）**：本 spec 不新建任何 D6 文件，只验收 + 归档（tasks 1）。
> 🔴 **D2 批已入库（37adac4fd / v1.0.578）**：D2-7 覆盖率分母 + 4 条勾稽已做，tasks 6 缩窄为两条。
> 波次见 design §5；同一波内任务串行做（多处共改 `formula_subjects.py` / `checklist_value_sources.py`）。

## 波次 1：D6 归档收口 + D7 勾稽 + D5 转正

- [x] 1. D6 独立 spec 归档收口（R0，三件事）
  - 1.1 `.kiro/specs/d6-value-coverage-and-crosscheck/` 目录归档至 `_archive/<NNN>-d6-value-coverage-and-crosscheck/`（编号顺延）
  - 1.2 INDEX 该行注明「由 d-cycle-formula-second-tier-closure 承接归档」；tasks.md 备注一行实际提交号 53ac91490
  - 1.3 CATALOG 重新生成（`build_spec_catalog.py`，新归档目录须补 OVERRIDES 否则落「未归类」）
  - （判据：归档目录存在、INDEX/CATALOG 守卫绿）

- [x] 2. D7 勾稽伴生 `d7_extra_checks.py`（R1，口径**已核实钉死**见 design §2 表）
  - 2.1 🔴 **先核 design §2.1 的 4 个待核项**（responses item 确切名 / `totals_from_remarks` 是否返回 nature.subtotal 与 aging.total / `D7-5-rows` 落库字段 / 现有 BINDINGS 46 调用清单防撞名）——**键名写错 = 恒不产出的静默故障**，核实结论回写 `tmp_d_cycle_verification/D7_FACTS.md`
  - 2.2 建 **6 条**勾稽（照 design §2 表的口径/容差/出处逐条实现，勿自创容差）：`aging_tb_diff`（`<0.005`）/ `cross_validation`（`<=0.01`）/ `detail_tb_check`（读 `D7-2-tb-*Audited` 键，不查 TB 表）/ `debit_split_diff` + `credit_split_diff`（**total − Σrows**，`<0.005`）/ `adjustment_balance`（复用 `_aggregate_d7_adjustment_balance` 的 `<=0.01`，勿改成严格小于）
  - 2.3 🔴 **不做 `d7.aging_tb_diff_prior`**（前端只有 `trialBalance.current` 期末，无期初权威 ⇒ 宁缺勿造；此裁定已并入 design §2 修正记录 1）
  - 2.4 `formula_subjects.SUBJECTS["D7"]` 加 `check_producer`（🔴 混合文件，只加这一行，按 design §6 挑 hunk）
  - 2.5 `d7_value_bindings`：CHECK_BINDINGS 登记 6 条、对应 REALTIME 删除（`d7-1.trial-balance-diff` / `cross-validation` / `d7-2.tb-check` / `d7-4.debit-split-diff` / `credit-split-diff`，对照 design §3.1 处置表第 3/4/8/13/14 条）
  - （判据：`gen_formula_meta --subject D7 --check` exit 0；parity 绿；每条勾稽有单测且**缺数据分支断言返回 None**）

- [x] 2A. D5 三条 REALTIME 转正（R2，2026-12-17 用户裁定补入；源于 D5 vs D1 复盘 `tmp_d5_analysis/`）
  - 2A.1 `d5-4.fair-value-total`：`_compute_d5_fair_value`（或其伴生）补合计聚合记录，键 `D5-4-rows:total:fairValue`；无行不记。🔴 `checklist_value_sources.py` 逼近 800 行上限 ⇒ 会撞门就写进 D5 伴生，**不抬白名单**
  - 2A.2 `d5-1.change-amount`：`d5_linkage_parts.all_records` 按 `_CATEGORY_ROWS` / `_OCI` / `_FV_TOTAL` / `subtotal` 各行补 `D5-adj:<row>:change` = current-aud − prior-aud；缺一侧不记
  - 2A.3 `d5-1.change-rate`：同 2A.2 补 `:change-rate`；实现照 D3 小修先例复用 `d1_value_sources.template_change_rate`（round 4，期初 0 算不出不记，禁记 0 冒充 0%）
  - 2A.4 `d5_value_bindings`：BINDINGS +3（`labels_source=False`，来源标签写入方自拼纯中文）、REALTIME −3 ⇒ 剩 `d5-3.approved-adjustment-bringin` / `note.impairment-end`（🔴 混合文件按 design §6 挑 hunk）
  - 2A.5 `value_source_field_names.py` 补新键中文名；重生成 `tests/fixtures/value_source_keys/d5.txt`（现扫，现 57 键）
  - 2A.6 单测：三条各有数据/缺一侧/分母 0 用例 + 与前端 composable 对拍；守卫「转正三条不得回流 REALTIME」
  - （判据：D5 REALTIME 5→2；parity 绑定完备性守卫绿；变异「把 change-rate 分母 0 记成 0」打红）

## 波次 2：D7 聚合组值来源

- [x] 3. D7 聚合组值来源（R2）
  - 3.1 新建 `checklist_d7_details.py`：`D7-4-debit-rows` / `D7-4-credit-rows` 行合计 + `D7-5-rows` 三条（小计 / 账龄超 1 年 / 处置结论分组计数），键形态照 `_aggregate_d7_adjustment_balance`
  - 3.2 `checklist_value_sources.py` 同 D6 三处（SPECS["D7"] / records 分支 / prune）
  - 3.3 `d7_value_bindings`：BINDINGS 补对应绑定，REALTIME 删 `d7-4.debit-split-diff` / `credit-split-diff` / `d7-5.subtotal` / `sum-over-one-year` / `disposal-summary`（共 5 条）
  - 3.4 `d7-4.top10` / `top10-concentration` / `high-concentration`：确认能否绑到已有 D7-2 明细键；不能则新建聚合键或保留 REALTIME（宁缺勿造，理由要平实中文）
  - （判据：REALTIME ≤ 11 条；守卫绿；分母 ≤0 / 无行分支各 1 例）

## 波次 3：剩余转正

- [x] 4. D7 逐行三值键（R2 可选组，拍板后做）
  - 4.1 照 `d5_linkage_parts.row_value_records` 建 `D7-2-rows:{rowId}:{field}` 三值键（期初未审 / 期末未审 / 期末审定）
  - 4.2 🔴 值须按 `recalc_row` 同式现算（D5 教训：取模型列会全 0——模型行 H/T 为 0、J 不在映射）
  - 4.3 `d7_value_bindings`：BINDINGS 补、REALTIME 删 `d7-2.audited-amount` / `credit-end-balance`（若做）
  - （判据：REALTIME 降到 ~8；变异「取模型列」打红）

- [x] 5. D2 剩余两条（R2，v1.0.578 后缩窄）
  - 5.1 **复核 D2-12 质押比例分母**：开工先现扫 `d2_value_bindings` / `checklist_aggregates` 确认 `pledgeRatio` 是否已产出绑定（v1.0.578 备注称已在 HEAD）——已做则只验收、不重复建
  - 5.2 **D2-2 未分类 loose_hint**：后端已算无条目承接 ⇒ 补值绑定或聚合键（宁缺勿造：后端真没算就不建）
  - 5.3 `d2_value_bindings`：若需 BINDINGS +N、REALTIME −N（🔴 该文件 D2 批已入库，现扫干净可整文件 add 前确认）
  - （判据：D2 REALTIME 按开工现扫基数 −N；守卫绿；🔴 不碰已入库的 `d2_extra_checks.py`）

## 波次 4：门禁统一接入（R3）

- [x] 6. consistency_gate D 循环统一分支
  - 6.1 新建 `_d_cycle_checks.py`：`collect_d_cycle_checks(...)` 逐科目懒加载 check_producer 消费产出，四态（无底稿 / 未编制 / 空产出 / 异常）照 `_d1_checks` 语义
  - 6.2 新建 `_d_cycle_gate_mixin.py`：`@_guarded("d_cycle_hub_checks")` 的 `check_d_cycle_hub_checks`，装配照 `_d1_gate_mixin`（entries 叠加层 + `code_note_rows` tb_rows，只读）
  - 6.3 `_impl.py` 加 `check_d_cycle_hub_checks`（🔴 **判据 2026-12-17 用户裁定修正**：原措辞「只加一处 checks.extend + 一行 import、禁把逻辑写进去」与 AST 双射守卫「branch_id 必须是 _impl.py 里的字符串字面量」不可兼得——每科目一个 .nodata 分支键（5 条）必须逐字面量落在 _impl ⇒ 改为「每科目分支 ≤ ~6 行、取数组全部在伴生模块」；实际实现 = 主方法循环体 5 行 + 伴生出口方法 `_d_cycle_subject_items` 按科目各一段字面量分支）
  - 6.4 `_branches.py` 补五科目分支（每科目一个 `.nodata`（kind=missing）+ 方法级 `d_cycle_hub_checks.exception`，共 6 条；`test_consistency_gate_branches.py::test_branch_count` 方法级异常计数按裁定 17→18）
  - 6.5 dashboard 映射补 D 循环条目（`qc_vr_heatmap._CYCLE_CHECK_MAP["D"]` 加 `check_d_cycle_hub_checks`；`_infer_cycle_from_check` 经 CYCLES 泛化前缀已命中 D 系名称，现跑验证无需改）
  - 6.6 `D_CYCLE_BLOCKING_CHECK_IDS` 白名单常量（金额型勾稽，初版 5 条：d3.aging_tb_diff / d5.tb_diff / d6.tb_diff / d7.aging_tb_diff / d7.detail_tb_check；`d2.tb_gap` 标待复核不放——产出方跨 d2_note_main/d2_extra_checks 两模块、未真库演练），observe/warning 语义同 D1
  - （判据：gate 全套测试绿；每科目分支 ≤ ~6 行）

- [x] 7. 门禁真库演练校准 blocking 判据
  - 7.1 【测试】安徽（64a7549f）在**回滚事务**里跑完整门禁，落盘五科目产出与判定结果
  - 7.2 🔴 核对 blocking 白名单：逐条确认「不通过时真会 blocking」（D1 教训：判据写错 ⇒ blocking 恒 0 = 永红门禁等于没门禁）
  - 7.3 演练报告落盘 `tmp_d_cycle_gate/`，把结论写回 design 修正记录
  - （判据：白名单每条有真库证据；演练零共享库写入）

## 波次 5：验证

- [x] 8. 守卫与变异反证
  - 8.1 新建 `test_d7_extra_checks.py`（照 D5/D6 样板：每条勾稽 一致 / 不一致 / 缺数据 3 例 + 边界容差）
  - 8.2 值来源守卫：D7 分拆合计 + D7-5 三条；D5 三条；宁缺勿造分支
  - 8.3 门禁守卫 `test_d_cycle_gate_branches.py`：五科目分支四态 + observe/enforce + 白名单生效性
  - 8.4 变异反证：改容差 / 改锚点（subtotal→total）/ 去掉 archived 排除 / 白名单置空 —— 必须逐个打红，证据留档
  - 8.5（建议）给 D5/D7 parity 守卫接上 `realtime_reason_problems` 骨架判据（现只接 D2/D3；本 spec 大动 REALTIME 后防理由回潮）
  - （判据：全部绿；变异全红 = 非恒绿证据）

- [x] 9. 回归差集 + 真库 + 浏览器实测
  - 9.1 `tests/formula_management` + `tests/formula_hub` + consistency_gate 全量（隔离库，显式设 `DATABASE_URL` 为不存在库名；跑前 `Remove-Item Env:\DATABASE_URL` 之外的残留）
  - 9.2 对 HEAD 基线 worktree 跑同选集，**按违规集合**做失败差集（新增红 = 0；开工时先记基线红清单归因，不能只写「D1 域既有红」一条）
  - 9.3 【测试】安徽统一刷新（`link_workpapers`）后现扫 `formula_value_provenance` 新键 + 运行记录 `detail.checks` 产出（D5 新键宿主 = 64a7549f 自身）
  - 9.3b **真实项目只读核查（用户 2026-12-17 已授权只读）**：探测哪些真实项目有 D5/D7 底稿与对应科目（重药安徽 0ec33ac9 优先），核对勾稽产出与公式中心显示是否合理；**只读不改数据**，结论（含「无底稿属预期」）写回 design 修正记录；写入刷新产物仍须逐次确认
  - 9.4 夹具 `value_source_keys/d{5,7}.txt` 按现扫结果替换（禁写死；d2.txt 不存在，做 D2 值键则新建）
  - 9.5 无头浏览器脚本（自写，端口隔离 998x/303x，见 memory 多会话铁律）实测 D7 公式中心：勾稽显示 + 新值来源显示，0 console error
  - （判据：差集报告落盘 `tmp_d_cycle_gate/`，新增红 0；浏览器 0 error）

## 波次 6：收尾

- [x] 10. 提交与推送
  - 10.1 只挑本批文件提交；混合文件按 design §6 逐文件核对 `git diff --cached` 无并发 hunk 泄漏
  - 10.2 INDEX：活跃表加本 spec 行、统计行 chore（`fix_spec_index_archive_paths.py --apply`）
  - 10.3 `push_version.py` 推 dev1.0（先 `$env:PYTHONIOENCODING='utf-8'`；推送前 fetch 同步；分离头 worktree 按 memory 铁律）
  - 10.4 memory 锚点 + CATALOG 重新生成
  - （判据：推送带版本号；提交内容逐文件核对通过）
  - 备注（2026-12-17 实施）：任务 9.3b 真实项目只读核查产物 `tmp_d_cycle_gate/real_project_readcheck.txt`；簇①缺陷（`_branches.py` 与 `_impl.py` 方法名不一致致 101 setup ERROR）已由编排方修复，复跑确认绿（all_branches_trigger + branches + display_snapshots 109p / gate 36p / 本批全套 154p+273p）。

- \*11. 留档拍板项（不在本 spec 实施）
  - D6-1 / D7-1 动态展开固定键转正（区块按合同类型 / 款项性质动态展开，固定键难登记）
  - D7-6 / D7-7 逐行三值键（落库行有，属裁剪边缘表收益低）
  - D2 迁徙率口径争议（D2-8 三年平均固定除 3 vs D2-10 `filter(r>0)` 后平均 ⇒ 只有两年有数时差 2/3、`migrationD10Deviation` 报假差异）：**疑似真实缺陷，须业务定口径**
  - D2-7 覆盖率分母打通 linkage→TB（v1.0.578 已做 coverageRatio 全链，但 linkage→TB 打通属另一链路，原 D2 盘点已标另行立项）
  - `wp_formula.py` 行数上限拆分（1534→2048 软限，与 D 循环公式内容无关）
  - 非 D 循环科目（E1 / F / G~N）：归 `formula-center-subject-rollout`