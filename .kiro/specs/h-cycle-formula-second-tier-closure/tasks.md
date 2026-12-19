# H 循环公式管理第二档收口 — 任务

> 前置：requirements.md / design.md。体检数字现扫于 `tmp_h_formula_review/REPORT.md`；
> 🔴 2026-12-17 复核修订记录见文末「复核修订」节——原稿四处与代码现状不符已改（写入方口径 / H7 / standard_suite 范围 / 科目码来源），**接手以本文当前版为准，别按 REPORT.md 的旧判断动手**。
> 🔴 接手先查并发：`git log --oneline -5` 与 `formula_subjects.py` / `_impl.py` / `meta_parity_skeleton.py` 的 mtime——`d-cycle-formula-second-tier-closure` 波次 4 会话若正在改 `_impl.py`，其波次未收口前不动该文件（本 spec 波次 4 排最后即为此）。

## 波次 1：盘点钉死口径（只读，不改代码）

- [x] 1.1 **值来源路径逐科裁决**（✅ 2026-12-17 完成，`tmp_h_formula_review/KEYS_FINAL.md`：H2~H10 全走路径 B、H7 不做、H10 值在 conclusion 列、H4 单键双段）：对 H2~H10 逐科回答三问——①有无明细表且行落 `checklist_responses`、分组字段可否归一（⇒ 路径 A，登记 `wp_table_linkage.json`）；②无明细表但审定表/页面有权威计算函数（⇒ 路径 B，记录器）；③两者皆无（⇒ 不做，保留 REALTIME）。**H7 直接判不做**（extract `Unavailable`，只需在产出里记一句依据）。同时读 `balance_adj_extract.py` H 段确认「前端实际存了什么」，落 `tmp_h_formula_review/KEYS_FINAL.md`（每科：路径裁决 + 键名 + 字段 + 权威前端函数名与行号）
- [x] 1.2 逐条读前端源码钉死勾稽候选（✅ 2026-12-17 完成，`tmp_h_formula_review/CHECKS_FINAL.md`：H1×3 / H2×2 / H5×3 / H8×2 共 10 条建、不建/挂起均有依据；容差全 0.01 严格 `<`）（design §3.1 每科）：两侧取数字段、容差、方向、三态条件；产出/不产出逐条裁决（数据链不足如实砍）；落 `tmp_h_formula_review/CHECKS_FINAL.md`——**此文件是波次 3 的唯一口径来源，键名/容差写错=恒不产出静默故障（D7 教训）**。科目码从 `formula_push.bindings.balance_adj.SPECS[code].account_codes` 现取（design §3.3），不从 `wp_account_mapping` 另抄一份
- [x] 1.3 查两件并发落地情况（✅ 2026-12-17 结论：三元棘轮守卫与骨架反向断言**均未落地**——rollout 复盘 P0-①/P1-③ 都还是待办；`if not keys: assert BINDINGS == ()` 单分支散布在 ~40 个 parity 守卫。⇒ 5.6 做 **H 系子集**（全局版不在本批）、5.2 需**自己给骨架补**反向断言判据）：①rollout 复盘 P0-①（三元棘轮守卫）②P1-③（骨架「keys 非空 ⇒ 绑定覆盖全部 id 且互斥」反向断言）——`git log --oneline -- backend/tests/formula_management/meta_parity_skeleton.py backend/tests/formula_management/subject_guard_registry.py` + 读文件确认；结论决定 R4.4 做全局版还是 H 系子集、R4.1 是复用还是自己补判据

## 波次 2：值来源登记（R1）

- [x] 2.1 **路径 A 扩科**（1.1 判为 A 的科）：按 H1 现有条目格式在 `backend/data/wp_table_linkage.json` 登记（明细 item / 审定块 / 分组字段 / 归一化器）；需新归一化器的科，归一化器加进 `table_linkage.NORMALIZERS` 并配单测（口径同前端权威函数，如 H1 的 `h1CategoryClassify`）。🔴 改前先查有无 gen 脚本管理该 JSON（design §7）——**复核修订：KEYS_FINAL.md 裁决 H2~H10 无一科满足路径 A（明细表无分类分组维度可归一），本任务空转，全部走路径 B（2026-12-17）**
- [x] 2.2 **路径 B 三件套**（1.1 判为 B 的科）：新建 `h_cycle_registry.py`（照 `f_cycle_registry`，`H_CYCLE_MODULES` 登记 + `h_codes()`）+ `checklist_h_sources.py`（照 `checklist_f1/f2_sources`：`records(wp_id, responses)` / `prune_items()`，金额 round 2、比率 round 4、合计行与空白行跳过、宁缺勿造）+ `linkage_hcycle.py`（照 `linkage_fcycle`：`run_h_checklist_sources` 统一刷新步 + `on_h_saved` 保存钩子，单科失败不影响其他、`begin_nested` 隔离）；挂点 = `refresh.py` 统一刷新步（照 `run_f_checklist_sources` 一行）+ `table_linkage.on_workpaper_saved`（照 `code in f_codes()` 分支加 `h_codes()`）。🔴 事务内查询 strict 纪律（D2 教训）；🔴 prune 前缀不得含 H1 现有键（路径 A 责任）。**实施 2026-12-17：三件套已建、两挂点已接；修 3 处真缺陷（`_blank_fields` 补新格式字段 / `_scalar_text` 改 `read_number` 防脏数据记 0 / H3 选轨直读 remark 不走数值校验）；真库刷新 8 科 linked、产出 0 键属预期（前端未录入，证据 `tmp_h_wave2_db/EVIDENCE.md`）**
- [x] 2.3 `h{c}_value_bindings.py` 逐科加 BINDINGS（行级前缀通配、标量精确键）、删已转正 REALTIME id；`value_source_field_names` 补新字段中文名（🔴 先 grep 同键防重复键覆盖，D4 教训）+ `test_value_source_labels_chinese` 守卫同步——**字段中文名已补 44 条目、守卫已扩 H 系 8 科 + PBT `_NAME_FIELDS` 补 name/category；BINDINGS 按宁缺勿造留空（真库 0 键，写入方刚建、等前端录入后再登记转正）**
- [x] 2.4 单元守卫：路径 B 记录器逐科产出键集断言（喂前端形态的 responses 样例）+ 变异反证（改键名/改字段必须红）；路径 A 扩科的科跑 `table_linkage` 既有守卫确认登记不破坏现有 H1——**`test_checklist_h_sources.py` 21 例全绿（逐科键集 + 金额口径 + 空白/汇总/脏数据跳过 + 注册表排除 H1/H7 + prune 覆盖 + 变异 3 条 + 主模块接线）；路径 A 空转无破坏**
- [x] 2.5 真库落地验证：【测试】安徽统一刷新后现扫 H 系值键数（预期从 15 涨），刷新 `tests/fixtures/value_source_keys/h{c}.txt`（现扫，不预写数字）——**刷新链路已通（8 科 linked，job 225ca88d），现扫 H 系 0 键（前端未录入 H2~H10 审定表），无键可钉夹具；H1 的 15 键在另一项目 wp dbd9cc36 不受影响；待前端录入后复扫**

## 波次 3：勾稽伴生（R2）

- [x] 3.1 按 `CHECKS_FINAL.md` 建 `h{c}_extra_checks.py`（H1/H2/H5/H8 起步，其余按盘点结论）；`subject_checks(entries, tb_rows)` 与 D5/D6 同构；科目码常量取自 `balance_adj.SPECS` 并在注释注明出处与「与推送同源」——**✅ 2026-12-17/18 四科已建（h1×3 / h2×2 / h5×2 / h8×2，容差全 0.01 严格 `<`，三态宁缺勿造，warn=False 留痕级）**
- [x] 3.2 登记：`formula_subjects.SUBJECTS["H{c}"].check_producer`（🔴 混合文件按 hunk 挑）+ `CHECK_BINDINGS` + REALTIME 删转正 id——**✅ check_producer 四科已登记；🔴 实施中发现真缺口：H 系走 `balance_adj` 族 binding（批 C），该族没有 `entry_checks` 方法 ⇒ 引擎 `record_entry_checks`（getattr 缺省空）恒拿不到勾稽、`detail.checks` 恒无 H 系条目（真库 dry-run 现扫 check_codes 只有 D/F 系证实）。已补 `BalanceAdjudicationBinding.entry_checks`（照 tier_a 同语义，tb_rows 与 `note_rows` 同源经 `code_note_rows`），守卫 `test_h_binding_entry_checks.py` 10 例（四科产出 / tb_rows 同源 / 三态 / 摘登记返空 / 变异反证）**
- [x] 3.3 逐科测试（产出/三态/容差边界）+ 变异反证（改容差/方向/锚点必须红，照 D6/D7 样板）——**✅ 四科测试文件 + 接线守卫全绿；变异反证 `tmp_h_wave3/MUTATION_REPORT.txt`**
- [x] 3.4 真库产出验证：【测试】安徽刷新后 `formula_push_run.detail.checks` 现扫 H 系勾稽条目——**✅ 2026-12-18 完成（dry_run savepoint 回滚零写入）：推送链路 25 项 H 系条目全走 balance_adj binding 且新接线不再被吞；H1/H2 合成键注入即产出（H1 tb_diff 用真实 TB 数据出差异 -51,187,921.32 等）；H5/H8 右键键真库无写入方（CHECKS_FINAL 已注明未确证）⇒ 三态不产出属预期；证据 `tmp_h_wave3/WIRING_EVIDENCE.json` / `H_RESPONSES.json`（真库 H 系条目仅 3 个 tb_amount 标量键，前端未录入 H 系审定表 ⇒ 全量产出待前端录入后复扫）**

## 波次 4：门禁接入（R3，最后做——等 D-cycle 波次 4 收口）

- [x] 4.1 前置确认：`d-cycle-formula-second-tier-closure` 波次 4（`_d_cycle_checks.py`）是否已提交；未提交则本任务挂起并报告用户，不并改 `_impl.py`——**✅ 2026-12-18 确认已提交（84de4e76e / v1.0.589 已在 dev1.0）；F 循环 `_f_cycle_checks.py` 系并发 f-cycle 会话未提交产物，本波未动其文件**
- [x] 4.2 建 `_h_checks.py`（load/build，照 `_d4_checks`）+ mixin；`_impl.py` 加 `@_guarded("h_cycle_hub_checks")` 薄方法——**✅ 2026-12-18：伴生 `_h_checks.py`（SUBJECT_NAMES 四科 / 白名单 / `_tb_codes` 取 `balance_adj._SPECS` 单一来源 / `_load_entries` / `_load_tb_rows` / `_to_items` / `build_h_cycle_check` + 尾部 `HChecksMixin`）；`_impl.py` 主方法 + `_h_cycle_subject_items` 出口（每科一段字面量分支）+ `run_all_checks` 一行；`_branches.py` 5 条 `h_cycle_hub_checks.*` 分支；`qc_vr_heatmap._CYCLE_CHECK_MAP["H"]` 追加新方法；🔴 修复接线缺口：`_gate.ConsistencyGate` 组合类缺逐科出口方法与结构后缀类属性（D/F 循环潜伏同型问题，一并补 `_d/_f/_h` 三组经 `_ImplGate` 借用）——真库演练第一轮暴露，非 H 独有**
- [x] 4.3 `H_BLOCKING_CHECK_IDS` 初版白名单（审定↔TB 金额条）；真库演练校准——**✅ 初版 2 条（`h1.tb_diff` / `h2.tb_diff`）；2026-12-18【测试】安徽演练（`tmp_h_wave4/gate_rehearsal.py` → `GATE_REHEARSAL.json`，savepoint 零残留）：真实库四科各出一条（H1 未编制 / H2、H5、H8 空产出宁缺勿造），合成 H1 键注入 ⇒ h1.tb_diff blocking 判据生效（blocking_count=1、leftover=0）；`h1.triangle` 等表内核对留 warning（无 TB 侧、稳定性未演练）**
- [x] 4.4 旧 VR-H* 裁决落地——**✅ VR-H1-01/02 两段已从 `check_h_cycle_triangle_reconciliation` 删除（含分支 1~4 从 `_branches.py` 移除，5~8 保留原号）；函数头注释写明承接关系；`test_h_validation_rules.py` 同步（JSON 4 条保留属治理域、检查逻辑用例退役、集成测试改钉「旧 2 条 + 公式中心四科条目」）；守卫 `test_old_triangle_branches_trimmed` 钉住分支增删**
- [x] 4.5 `_gate.py` 组合类挂 `HChecksMixin`；仪表盘只加单测；门禁守卫补 H 分支用例——**✅ 新守卫 `tests/formula_hub/test_h_cycle_gate_branches.py` 28 例（_to_items / _load_entries 四态 / _impl 四类出口 / 白名单成员守卫 / 真实数据通路 H1 走真 subject_checks / 仪表盘归集单测 / 旧分支退役守卫）全绿；`test_consistency_gate_branches.py` 方法级异常计数 19→20**
- [x] 4.6 `_impl.py` 行数现测并在 design §4 记一行结果——**✅ 1874 行（本批前 1936 = HEAD 1751 + 并发未提交 hunk；白名单基线 2041）：退役删 ~90 行 + 新增 ~85 行，净改动为负，达标不抬白名单**

## 波次 5：守卫与生成器补债（R4）

- [x] 5.1 **H2~H10 九科** parity 守卫接 `standard_suite`（照 D4~D7 / F3~F5 的 `SuiteData` 装配；某科无 PIN 可钉则 `pin_min` 相应放宽并备注，不硬凑）
- [x] 5.2 **H1 最后接** `standard_suite`：若 1.3 确认骨架缺反向断言 ⇒ 给 `meta_parity_skeleton` 补共用判据（键清单非空 ⇒ BINDINGS∪CHECK∪REALTIME 覆盖全部 id 且互斥）+ 全科目跑一遍（D4~D7 等同步受益）；再装 H1 的 `SuiteData`
- [x] 5.3 
` 补 `H1_NO_COMPUTATION` ~ `H10_NO_COMPUTATION`（从各守卫页签清单减元数据覆盖 sheets 现算）；H 系守卫改读 registry
- [x] 5.4 `gen_formula_meta.CONFIGS` 补 H1~H10（逐科核对页签清单文件与 @expand；不适配科跳过并备注）；`--check` 全绿基线
- [x] 5.5 清 source 残留开发措辞（改前端 JSDoc `@source` → `gen --write`，diff 只含 source；2026-12-17 宽判据现扫 **40 条**，探针 `tmp_h_spec_review/count_source_module_names.py`）。🔴 残留分两类：`useXxx` 模块名 + `pullFromXxx`/`blockTotals` 等函数名，按骨架 `source_identifier_problems` 判据识别勿只 grep `use`；🔴 动了前端源码 ⇒ 重建离屏产物（`node node_modules/vite/bin/vite.js build --config tools/headless-disclosure/vite.config.ts`）并核对新鲜度
- [x] 5.6 棘轮守卫（按 1.3 结论做全局版或 H 系子集）+ 变异打红验证

## 波次 6：验证、实测与收口（R5）

- [x] 6.1 回归差集：`formula_hub` + `formula_management` 全量 vs HEAD 基线（分离头 worktree），失败集合差集，新增红才修；已知环境红/并发会话产物不计（记录归属）
- [x] 6.2 浏览器实测：无头脚本只读打开【测试】安徽 H1/H8 公式中心，带值 + 勾稽显示 + 0 console error；证据落 `tmp_h_formula_review/EVIDENCE.md`
- [x] 6.3 真实项目只读核查：重药安徽 0ec33ac9 H 系值键/responses 现扫 → `REAL_PROJECT_READCHECK.md`（只读，不刷新）——**✅ 2026-12-18 完成（readonly 会话零写入）：H2~H10 值键 0 属预期（写入方刚建未刷新+前端未录入）；H1 已有 15 键（cost/dep/impair 各 5 行 detailAudited，12-16 table_linkage 写入）；🔴 口径纠正：dbd9cc36 就是重药安徽自己的 H1 底稿 id 非另一项目；另发现 H4/H5/H7/H8 在该项目整科软删除；responses 重药 21 条 vs【测试】安徽 9 条（后者仅 tb-amount 推送快照）；报告 `tmp_h_formula_review/REAL_PROJECT_READCHECK.md`**
- [x] 6.4 提交推送：只挑本 spec 文件（混合文件 hunk 法）；`git add` 后核对暂存计数；分离头 worktree 经 `push_version.py` 推 dev1.0；INDEX 统计行 Active +1 单独 chore 提交；INDEX 活跃表登记本 spec 行——**✅ 2026-12-18 完成：主提交 f505b68af（116 文件，hunk 法剔除 I 系 `_impl.py`/`_branches.py`/棘轮/INDEX 并发内容——I/L/JK/M-N 会话 hunk 留工作区）；INDEX 无 Active 计数速递行（唯一命中是 append-only 历史现扫），h-cycle 行状态改 28/28 随主提交；CATALOG h-cycle 行 28/28 同批；推送版本见下方收尾记录**
- [x] 6.5 memory.md 锚点更新（≤300 行硬约束：本 spec 收口后压缩为一行活跃记录）

## 验收摘要（聚合）

- R1：H 系带值覆盖从 3/468 提升（以 1.1/2.5 实测数为准，不预写目标数字）；H7 明确跳过有依据；守卫钉住「REALTIME 理由成立 / 绑定与键清单一致」
- R2：≥4 科有 check_producer 且真库有产出；变异全红
- R3：H 系勾稽进 ConsistencyGate，blocking 白名单经真库演练；VR-H1-01/02 退役、VR-H1-03/H8-01 保留注明；`_impl.py` 行数不升
- R4：**H1~H10 十科**全接 standard_suite；registry 无就地空表；gen --check 覆盖 H 系；三元棘轮（或子集）防漏登回潮
- R5：回归新增红 0；浏览器 0 error；真实项目只读核查有报告

## 复核修订（2026-12-17，本次改文档不动代码）

| # | 原稿 | 复核实况 | 处置 |
|---|------|---------|------|
| 1 | 「写入方 = `balance_adj_extract` 已声明键，照 D5-2/D6 样板建记录器」 | 那是推送**读侧**声明；真库 H 域只有 15 键，写入方是 `table_linkage._save_provenance`（`wp_table_linkage.json` 登记 H1） | R1 拆路径 A（登记关联，零新增代码）/ 路径 B（`f_cycle_registry` 样板三件套），逐科裁决（design §2.0~2.1） |
| 2 | H8=`H8-1-rows` 行清单、H9=行清单+两标量、H7「以 extract 为准」 | H8=两标量 `_writeTotals`、H9=两标量无行清单、**H7=`Unavailable`（前端未实现）** | design §2.1 表改核实版；H7 进「明确不做」；R2.3 H7 勾稽默认不建 |
| 3 | 「H1 是唯一未接 standard_suite 的 H 科」 | H1~H10 **十科全未接**（全为 3 用例态；全仓 75 个接了 suite 的守卫无一个 h 系） | R4.1/tasks 5.1~5.2 改为十科全接、分两批（0 绑定态先行，H1 最后） |
| 4 | 科目码「从 `wp_account_mapping.json` 现取」 | `balance_adj.SPECS[code].account_codes` 已是推送侧单一来源（H1=1601/1602/1603/1606 等，H8/H9 走 `codes_for_cycle_slot`） | design §3.3 改为复用推送侧，避免口径分裂 |
| 5 | source 残留 27 条（h9 9/…，判据只 grep `use`） | 宽判据现扫 **40 条**（h9 12/h5 6/h4 6/h6 4/h3 3/h8 3/h1、h7、h10 各 2），含 `pullFromXxx`/`blockTotals` 等函数名 | 三处数字改 40 并注明「宽判据、正式数以骨架判据为准」；探针留 `tmp_h_spec_review/count_source_module_names.py` |
| 6 | 仪表盘「确认 H 前缀归集，不覆盖则补」 | `CYCLES` 已含 "H"、`_infer_cycle_from_check` 已有 `h_cycle` 与前缀匹配 | R3.4/tasks 4.5 改为「不改生产代码，只加单测钉住」 |
| 7 | `_impl.py` 1965 行「逼近软限」表述含糊 | 实测 1965 行；旧函数 833~983 = **151 行**；四条 VR 中两条可退役 | R3.3 明确「01/02 退役净删 ~80 行」，tasks 4.6 加行数现测收口 |
| 8 | 方案 a「`linkage_h*.py` 或 `checklist_value_sources` H 分支」 | H 系无任何 linkage 文件；`SPECS` 只有 D1~D7/E1；`prune_prefixes` 无 H 分支；该文件 816 行已超 800 门 | design §2.0 定死路径 B 走独立注册表，**不进** `checklist_value_sources`（§7 同步） |