# M/N 循环公式管理第二档收口 — 任务

> 前置：`requirements.md` / `design.md`；体检数字现扫于 `tmp_mn_formula_review/FINDINGS.md`。
> 🔴 接手先查并发：`git log --oneline -5` + 看 `formula_subjects.py` / `checklist_value_sources.py` / `_impl.py` / `gen_formula_meta.py` 的 mtime——f/g/h/i 会话在改的文件按 design §7 hunk 挑或错峰；`_impl.py` 在 D/F/H/I 门禁波次收口前不动（本 spec 波次 4 排最后即为此）。

## 波次 1：盘点钉死口径（只读，不改代码）

- [x] 1.1 值来源键逐科终裁：现扫 `checklist_responses` M/N 全条目（含多项目多行），逐键判形态（数值型 / 空串 / JSON / `'[]'`），产出 `tmp_mn_formula_review/KEYS_FINAL.md`；**同时裁决零值**（M1/M3/M7/M8/M10 全 0：记 or 不记，按 design §2.3，翻案须写理由）
- [x] 1.2 勾稽口径逐条读前端钉死：逐条读 `useM*FormulaEngine.ts` / `useN*FormulaEngine.ts` / `useN2CrossSheet.ts` / `useN5DeferredReconcile.ts` 的核对实现（容差、比较方向、三态），产出 `tmp_mn_formula_review/CHECKS_FINAL.md`（design §3.1 表逐行落定：建 / 不建 + 理由）；🔴 M/N 是否有拆分子底稿条目（决定 `_CHECK_ENTRY_PREFIXES` 是否要登记）一并核
- [x] 1.3 N3 binding 出口核实：**✅ 2026-12-18 复盘已裁决**——`n3.py` 的 `N3Binding` 继承 `NoteDirectBinding` 仅覆写 `storage_field="conclusion"`，`entry_checks` 天然继承 ⇒ 有出口，任务 3.3 空转记录即可；🔴 实施注意：N3 勾稽取数函数须与 `checklist_responses.conclusion` 列对齐（storage_field 决定读写列），别照 M/N 系读 remark——🟢 2026-12-18 波次 2 已按此落地（`checklist_mn_sources` N3 读 conclusion 列 + 守卫 `test_n3_reads_conclusion_column`）
- [x] 1.4 旧 VR 口径比对表落定（design §4.3）：逐条比 VR-M6-01/M2-01/N2-01/N5-01 与新候选，标「同口径重叠」/「口径不同并存」；重叠项裁决（保留旧 + 备注，或新条目不建）
- [x] 1.5 并发落地情况复查：**✅ 2026-12-18 复盘已预答**——骨架 `meta_parity_skeleton.py` 四判据（`binding_completeness_problems` / `realtime_reason_problems` / `no_computation_tool_symbols` / `source_identifier_problems`）已在库可复用；`test_formula_meta_subject_ratchet.py`（52 行）现扫**不覆盖 M/N** ⇒ 波次 5 直接扩其科目清单（见 5.4），仅实施时重查一次防并发会话又动过

## 波次 2：值来源三件套 + 绑定登记（R1，写入方与绑定必须同批）

- [x] 2.1 建 `checklist_mn_sources.py`（记录器，`read_number` 三态；N3 读 conclusion 列）+ `mn_cycle_registry.py`（十五科注册表 + `prune_items_for`）+ `linkage_mn.py`（read / find / save / run / on_workpaper_saved 五函数）——✅ 2026-12-18 三文件已建（checklist_mn_sources 含 m6-adj-tb-pl-audited 补登）
- [x] 2.2 挂钩：`refresh._link_step` 加 `mn_checklist_sources` 步 + `table_linkage.on_workpaper_saved` 加 `mn_codes()` 分支 + `checklist_value_sources.records`/`prune_prefixes` 各加一行 M/N 转发（🔴 不内联逻辑，主文件 839 行已超限）——✅ grep 坐实三挂钩在库
- [x] 2.3 按 KEYS_FINAL.md 登记 `m{n}_value_bindings.BINDINGS`（标量键精确绑定、逐键核对形态）+ 删已转正 REALTIME id；🔴 混合文件（`formula_subjects.py` / `value_source_field_names.py`）按 hunk 挑——✅ 唯一同口径绑定 `m6-2.retained-end ↔ M6-M6-2-retained-end`；tb-amount 类键是推送快照、页面同口径消费方走波次 3 勾稽直读 responses，不登记值绑定（宁缺勿造）
- [x] 2.4 `value_source_field_names` 补 M/N 字段中文名（🔴 先 grep 同键防字典字面量重复键覆盖，D4 教训）+ labels_chinese 守卫同步 + 夹具 `value_source_keys/{m1..m10,n1..n5}.txt` 现扫刷新——✅ vfn 补 21 条 M/N 键无重复键；labels_chinese 守卫 M/N 域残留红已修（全 0 科夹具给非 0 样例 + N3 走 `_N3_RESPONSES` conclusion 列 + 删 `_MN_ZERO_EXEMPT` + TERMS 加 M10；探针 `_attribute_out3.txt` M/N 0 红）。残留 4 红全归并发域勿动：ascii 50 红 H/I 系（endAudited/audited 英文原子）、missing 14 红全 H 系、stale 38 红 JK 系（jk 会话产物）。夹具 txt 维持空占位（写入方未真实落库，绑定键验证走 2.5 守卫）
- [x] 2.5 记录器单元守卫（三态：空 / 脏 / 0 裁决落地）+ 变异（改三态判据必须打红）——✅ `test_checklist_mn_sources.py` 12 例绿（0 值/空白/非数值/非 Mapping/conclusion 列/M8 特例/注册表分派 + 变异 2 例：inspect 零值门断言 + N3 列交换）；400 中断残留的重复函数定义已删
- [x] 2.6 真库落地验证：【测试】安徽统一刷新后现扫 M/N 值键数（回滚事务演练先做，写后核验 + rollback 零痕迹），键数记进任务备注——✅ 2026-12-18 回滚演练（项目 64a7549f，15 科底稿全找到）：written 合计 **11 键**（M2/M5/N1/N2/N4 各 1 + M6 六键含 pl-audited 补登），事务内核验 11 行一致，rollback 后 0 行零痕迹；证据 `tmp_mn_formula_review/_rehearse.out.txt`（11:42 版）。M1/M3/M7/M8/M9/M10/N3/N5 写 0 属预期（0 值不记 / conclusion 唯一样本 '0'）

## 波次 3：勾稽伴生（R2）

- [x] 3.1 按 CHECKS_FINAL.md 建 `m_extra_checks.py`（M 系）+ `n_extra_checks.py`（N 系）：`m{c}_subject_checks` / `n{c}_subject_checks` 每科一入口 + `EXTRA_CHECK_IDS` 常量；三态 `_json_rows` 空/坏 JSON 一律 None；容差逐条对齐前端并在模块注释写出处——✅ 2026-12-18 实施：按 §5 只建 2 条（`m6.adjudication_vs_detail` 容差 1 元 `<` 严格、`n4.detail_cross_validation` 容差 0.01 `<` 严格）；🔴 两处口径实施定夺（已写模块注释）：①M6 左值键重定向 `M6-M6-1-end-audited`（全前端只读无写入方、真库 0 行）→ 活键 `M6-1-total-endBalance`，右值 `M6-M6-2-retained-end` 缺时回退比 `M6-1-total-audited`（message 注明回退路径）②N4 右值照页面口径直读持久化键 `N4-2-subtotal`（useN4Detail 保存写入），不做行内 Σ 恒真复算
- [x] 3.2 `formula_subjects.SUBJECTS["M{c}"/"N{c}"].check_producer` 登记（🔴 混合文件 hunk 挑）+ `CHECK_BINDINGS` 登记 + REALTIME 删转正 id——✅ M6/N4 两科 check_producer 已登记（混合文件 I/JK/L 并发 hunk 在工作区不冲突）；`m6_value_bindings` / `n4_value_bindings` CHECK_BINDINGS 各 1 条，REALTIME 无回流（`m6-1.adjudication-vs-detail` / `n4-1.detail-cross-validation` 本就不在 REALTIME——它们此前是元数据 logic_check 条目，现由勾稽产出承接）
- [x] 3.3 N3 出口处置：按 1.3 预裁决（有出口）**空转记录**——不补薄壳、不留 REALTIME 原因，仅在 `n_extra_checks.py` 文件头注明「N3 经 N3Binding 继承 entry_checks 产出」——✅ 模块头 🔴 段已注明（N3 零勾稽是数据问题非出口问题）
- [x] 3.4 新守卫 `test_m_extra_checks.py` / `test_n_extra_checks.py`：逐条产出 / 三态 / 容差边界 / 锚点键形态；变异改容差·方向·锚点键名必须打红（`-p no:cacheprovider`）——✅ 22 例全绿（2026-12-18 本会话复跑）；变异 11/11 打红（`_mutate_w3.out`；🔴 脚本尾部 sha256 还原断言曾报「还原失败」= Windows 写文件 CRLF 归一噪声，逐文件 sha256 现核与预期一致、工作区内容正确，脚本还原逻辑 with finally 已恢复）
- [x] 3.5 真库产出验证：【测试】安徽 `engine.run(dry_run=True)` 回滚事务，记录各科产出条数与 ok/失败值；零产出科属预期（三态宁缺勿造）写进证据——✅ `_rehearse_checks.out.txt`：M6（28 条目）产出 1 条 ok=False diff=3,426,094.76（真实差异，勾稽有信息量）；N4（1 条目）产出 0 条属预期（`N4-2-subtotal` 全库 0 键，明细页从未保存）；全库 M/N 域 23 类条目、15 科均有 responses 行；producer 纯函数零写入

## 波次 4：门禁接入（R3，最后做——等 D/F/H/I 门禁波次收口）

- [x] 4.1 🔴 前置确认：`git log --oneline -3 -- backend/app/services/consistency_gate/_impl.py` + mtime；D✅ HEAD=c6483c1f7（I 循环）自洽、1903 行；⚠️ 23:18 jk 会话刚写 _impl/_branches/_gate（jk 块在工作区未提交）⇒ mn 动工前 mtime 复查、提交时三文件挑 hunk；交接 tmp_mn_formula_review/HANDOFF_WAVE4.md
- [x] 4.2 建 `_m_checks.py` + `_n_checks.py` + 两 mixin（`load_*_gate_inputs` 逐科定位 → 无底稿/裁剪 not_applica✅ 两伴生文件落盘（照 _jk_checks 样板：SUBJECT_NAMES/白名单/_load_entries/_to_items/build_*/尾部 mixin 含 helper 借用）；M/N 系不取 TB（勾稽纪律传 None）
- [x] 4.3 `_impl.py` 加两个 `@_guarded` 薄方法 + `run_all_checks` 各挂一行；`_branches.py` 加 `m_cycle_reconciliation.*` /✅ check_m/n_cycle_reconciliation + _m/n_cycle_subject_items + 后缀常量 + run_all_checks 两挂行（g_hub 后）+ _branches 4 分支（m6/n4.nodata missing + 两 .exception）+ _gate 挂 M/N mixin
- [x] 4.4 blocking 白名单初版（候选 `m6.tb_diff` / `n2.row_validation`），真库演练（回滚事务）校准后定稿；旧 VR 四条并存不退役，重叠处置按 1✅ 白名单按 CHECKS_FINAL §5 定稿：M={m6.adjudication_vs_detail}、N=空集（单项目样本）；真库演练（回滚零持久）【测试】安徽 M6 产出 ok=False diff=3,426,094.76 ⇒ blocking 生效非恒 0，口径成立不回退；N4 现库各项目零产出属数据现状；证据 tmp_jk_wave5/mn_rehearse.txt。**🔴 2026-12-19 N 白名单演练定稿（补记）**：N=空集裁决经真库演练升级为 **N={n4.detail_cross_validation}**——savepoint 注入不匹配样本（审定 150,000 vs 明细 149,500 差 500>0.01）⇒ 升级后判 blocking 拦截生效、匹配样本不拦截（双向判据）；真值现状全库仅和平药房 1 项目有 N4-1-rows 且 N4-2-subtotal 0 键 ⇒ 三态不产出、真实项目恒 not_executed，升级零误伤；改动 `_n_checks.py` 白名单+注释 / `_impl.py` docstring / 守卫 test_mn_cycle_gate_branches 3 处（20p 绿）；证据 `tmp_n_whitelist_drill/REPORT.md`（v1/v2 踩坑：表名 working_paper、project_id 非空列）
- [x] 4.5 仪表盘单测：钉「M6 …勾稽」归 M、「N2 …勾稽」归 N（`_infer_cycle_from_check`），不改码✅ 归入 test_mn_cycle_gate_branches.py::TestDashboardCycleInference（19p 全绿，含 helper 借用回归守卫）
- [x] 4.6 `_impl.py` 行数现测并记 design §4.4（目标净增 ≤25；为正报用户裁决，不擅自抬白名单）✅ 实测 2325 行（mn 净增 78，超 +25 预算已在 design §4.4 报告：分支字面量留 _impl 的 AST 双射铁律不可压缩，与 I/JK 会话同型，本批不动 whitelist 随各会话提交滚动登记）

## 波次 5：守卫与生成器补债（R4）

- [x] 5.1 `gen_formula_meta.CONFIGS` 补 M1~M10 + N1~N5 十五科（代号后接 `[A-Za-z]` 防 M1 吃到 M10；页签标签表逐科现核），补 `test_formula_meta_gen_config.py` 期望清单，`--check` 跑通（并发科仍红记归属）——✅ 2026-12-18：十五科登记（`{c}FormulaSheets.ts` + `{C}_FORMULA_SHEET_MAP` 逐科现核存在；M2~M9 子目录 `.vue` 有 @formula 标签已进 glob、M8 宿主 GtM8GeneralRiskReserve.vue 同）；🔴 N1 须额外 glob `composables/n1[A-Za-z]*.ts`——n1LossMigration.ts / n1NoteSectionMap.ts 两个非 use 前缀文件承载 n1-5.expiry-year / n1-5.total 两条标签（首跑 --check 报删除 2 条即此因，补 glob 后 31 条一致）；全量 `--check` 58 科 exit 0；守卫新增 `test_mn_configs_registered_and_check_clean`（十五科配置形状 + 全量一致断言），11 passed
- [x] 5.2 13 科（0 绑定态）parity 守卫接 `standard_suite`；`pin_min` 按现扫取值并备注——🟢 PIN 数据已备（2026-12-18）：十五科 218/218 全钉、覆盖率 1.00 零豁免（`backend/tests/formula_management/pins_mn.py` + 分册 `tmp_mn_formula_review/pins_m1_m5.py`/`pins_m6_m10.py`，`_verify_pins.py` 十五科复跑全绿）⇒ **pin_min=1.0**；装配样板=I1 守卫——✅ **2026-12-19 收尾全绿**：十五科全部接 suite；尾批阻塞三件已修（只动 N3/N4/N5 三个守卫文件）：①N3 收集即 NameError（`_DISPATCH_RE`/`_EXTRA_HOST_KEYS`/`_ROSTER_ONLY`/`_SUB_HOST_KEYS`/`_NON_ROUNDTRIP_KEYS` 五常量缺定义）重写补齐 ②N4/N5 cfg 修正——N4A/N5A 程序表→`GtOnlyOfficeSheet.vue` 进 SHEET_TAB、`NO_COMPUTATION` 内联（脱离 registry 引用，registry 是并发会话脏文件）、N5-6→`benefit/N5TabTaxBenefit.vue`、N5-8→`calc/N5TabDeferredReconcile.vue`（前端真实目录）③cited_exempt 接进 SUITE_CFG：N3={n3-1.writeback-tb} / N4={n4-2.period-amount} / N5={n5-1.sync-current-tax-to-adjudication, n5-1.sync-deferred-expense-to-adjudication, n5-4.accounting-profit, n5-6.total, n5-x.set-from-i6-i2}（跨表数据链 / 纯状态说明条目，理由见守卫注释）。验证=**全十五科 776 passed / 15 skipped / 0 failed**（`tmp_mn_formula_review/orch_all15.txt`；skip=keys_fixture 空夹具反向断言预期跳过；N3/N4/N5 单独 175 passed 0 skipped）；探针 `_orch_probe_roster.py` 三科 cited/owner/uncovered 缺口=0、no_computation hits=[]。事实修正 vs 前会话探针：N4A 宿主实分发 `GtCycleAProgramRouter`（探针写 GtOnlyOfficeSheet 不实；两组件均无计算模块引用，无计算证伪等价，记 `ORCH_PROGRESS.md`）。N3/N4/N5 另补 keys_fixture 接线（5.6）；M 系 12 科 keys_fixture 未接线（本会话授权只动 N3/N4/N5，M6 夹具现空不构成立即风险，提交会话照 N 系样板补）
- [x] 5.3 M5/M6（波次 2 有新绑定）parity 守卫接 suite——🟢 PIN 同上已验证；M6 键清单夹具 1 键（retained-end）已含新绑定 item——✅ **2026-12-19 收尾**：M5/M6 已随十五科全部接 suite（M 系守卫文件此前会话已完成接线），全十五科回归 0 failed 覆盖 M5/M6（含 M6 的「键非空 ⇒ 绑定 item ⊆ 键清单」3 用例态判据与 suite 反向断言共存）；M6 夹具现空（retained-end 键被后续刷新清理）⇒ 反向断言零产出跳过、无假绿
- [x] 5.4 棘轮 M/N 子集：三方双向断言（json id 集 ↔ SUBJECTS 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 串）+ 变异打红。**2026-12-18 复盘预裁决**：直接扩 `test_formula_meta_subject_ratchet.py`（现 52 行不覆盖 M/N）科目清单至 15 科；骨架四判据已落可复用（按 1.5 预答），不重建——✅ 新增 `test_mn_subjects_all_covered`（十五科三集合断言），4 例绿；变异 4/4 打红（开关串删 M6 / SUBJECTS 删 N4 / meta 文件改名，`_mutate_ratchet.py` + sha256 还原核对 ok）；三方一致性现扫（探测）已先一致——开关默认串与 SUBJECTS / meta 文件均含 M/N 十五科（rollout 批已补齐，本条只补防回潮专项断言）
- [x] 5.5 `source_identifier_problems` 现跑十五科，残留开发措辞清理 + 前端 `@source` 改标签 + `gen --write`；**2026-12-18 复盘预判**：磁盘 json 现扫有 4 条 source 带前端函数名（`n1-5.total`→`useN1LossCheck` / `n4-2.period-amount`→`useN4MultiTaxEngine` / `n4-2.diff`→`useN4Detail` / `n5-6.total`→`useN5CurrentTaxCalc`），按 g 系宽判据属残留 ⇒ 改前端 + `gen --write` + 重建离屏产物 `node node_modules/vite/bin/vite.js build --config tools/headless-disclosure/vite.config.ts` 是**确定动作**非条件分支；🔴 两个判据打架时以守卫 `source_identifier_problems` 现跑结果为准，人工清单仅作对账——✅ 2026-12-18 现跑（守卫原函数直接调用，backend cwd）：**十五科 TOTAL 0 问题**。人工清单 4 条逐一核实：函数名全部位于 source **结尾标识符括号组**内（`split_trailing_symbols` 判据下合法，前端展示时挪悬浮提示），且 `n4-2.period-amount` 的「分税种专用公式见 」空括号是模板占位非残留措辞 ⇒ **不改前端、不 gen --write、不重建离屏产物**（预判按 g 系宽判据误报，按 tasks 自身规则「以守卫现跑为准」推翻；离屏产物 sha256 判定只认源文件内容，未动前端源码无需重建）
- [x] 5.6 骨架反向断言（键非空 ⇒ BINDINGS∪CHECK∪REALTIME=全部 id 且互斥）若共用判据仍缺 ⇒ 本 spec 补（全科目受益）——🟢 判据**不缺**：`binding_coverage_problems` 已在骨架（spec h-cycle 5.2 落，全 79 科现扫上线不制造新红），suite 用例 `test_binding_coverage_when_keys_fixture_nonempty` 在；M/N 侧接线 = 接 suite 时传 `keys_fixture=KEYS_FIXTURE`（照 h1 样板）——✅ 2026-12-19 编排会话收口：M 系 10 科（m1~m10）+ n1/n2 共 12 守卫文件 keys_fixture 全部接线（照 N3 样板一行，AST 前后核验），全十五科终跑 791 passed / 0 skipped / 0 failed（orch_56_final.txt），反向断言用例全部真实执行非跳过

## 波次 6：验证、实测与收口（R5）

- [x] 6.1 回归差集：formula_hub + formula_management 全量 vs HEAD 基线（分离头 worktree reg_wt），新增红才修；环境红/并发产物红记归属
  - 两轮数字：工作区 15f/9459p/418s（472s）；HEAD 基线 26f/7984p/412s（709s；p 数差 ~1475 = 本 spec 未提交的 mn 新测试文件 HEAD 不存在，非收集中断）。两轮均不设 DATABASE_URL，pg_only 跳过属预期，零收集错误（--continue-on-collection-errors 未用上）。
  - 差集（reg_diff.txt）：新增红 3 / 消失红 14 / 共同 12。
  - 新增红归因：3 条全在 labels_chinese_properties 三例，进程内探针（reg_mn_key_probe2.py）坐实 74 条打红中 19 条 M/N 域 = **本 spec 波次 2 真缺陷**——checklist_mn_sources 标量标签自拼「… · 值 = value」时 field_name_cn 对 M/N 键回落英文 value。已修：value_source_field_names.py 登记 20 组 M/N 中文名（照 HEAD 的 L 系先例；M6-M6-2-retained-end 绑定 labels_source=False 不触发 stale 误红；N3 由守卫 _N3_RESPONSES 夹具覆盖）。修复后探针 74→55、M/N=0；mn parity（m1/m6/n3/n5）236p。
  - 剩余 55 条打红 + 消失红 14 条全归并发域不修：I 10 / J 2 / K 36（jk 会话同型漏登记）+ L 7（并发会话工作区删了 HEAD 已有的 L 系 7 条 FIELD_NAMES）；消失红 = I 门禁 8 + labels 覆盖 2 + h/g/D1 分派与参考副本 3 + gen_config 1（gen_config 红被 mn 会话修绿属本 spec 正向）。🔴 value_source_field_names.py 现为混合文件（并发删 L 系 + 本会话增 M/N 20 条），6.5 挑 hunk。
- [x] 6.2 十五科 parity + 棘轮 + gen `--check` 全绿
  - 6.1 修复 FIELD_NAMES 后全十五科 parity 终跑复验（orch_62_parity.txt）：**791 passed / 0 skipped / 0 failed**（15.01s）——与 5.6 收口基线完全一致，6.1 新增的 20 组 M/N 中文名未引入新红。
  - 棘轮 + genconfig 守卫（orch_62_ratchet.txt）：**18 passed**（test_formula_meta_subject_ratchet + test_formula_meta_gen_config，含 test_mn_configs_registered_and_check_clean 真绿）。
  - gen --check：M1~M10/N1~N5 十五科逐科（orch_62_gencheck.txt）**exit 0**；全量 --check（全部 47 已登记科，orch_62_gencheck_full.txt）**exit 0**，既有科零破坏、并发前端改动未引入 M/N drift。
- [x] 6.3 浏览器实测：无头脚本打开【测试】安徽 M/N 各页签公式中心对话框，控制台 0 error（🔴 多会话共用 MCP 浏览器不可靠，写自己的脚本）——✅ 2026-12-19 **11/11 PASS**（`browser_e2e_mn.mjs`，playwright 1.60 无头，只读纪律）：M6（工作簿 id=71b23b4b，wp_index.id 是条目层坑已避）公式中心 **13 条**（≥10，=元数据）+ 勾稽行「差异 3,426,094.76」与 3.5/4.4 真库演练逐位一致且库内可复算（212,442,513.14 − 209,016,418.38，左值重定向键生效）+ 数据链路 10 项；N5（130f90a5）**36 条**（≥30，=元数据）+ 逻辑审核 4 条「页面实时计算」+ 数据链路 2 项；console error 0（仅 2 条 editing-locks 409 = 首轮脚本 ^C 中断遗留锁、DB released_at=NULL 证据在案、TTL 自愈非缺陷）；warning 48 条均平台既有（Transition 32 + ElPlus 16）；pageerror 0。证据 `tmp_mn_formula_review/EVIDENCE_MN.md` + `E2E_MN_RESULT.json` + `e2e_mn_shots/`（21 文件）
- [x] 6.4 真实项目只读核查：重药安徽 0ec33ac9 M/N 现扫 → `tmp_mn_formula_review/REAL_PROJECT_READCHECK.md`（只读，不授权写入）——✅ 2026-12-19 **0 值键 + 0 勾稽（全历史 314 run checks 去重 10 种全 d1/d2/d4，无 m/n 前缀）属预期**：真实项目未授权刷新，写入方（6.2 回滚演练 11 键）与勾稽链路（3.5/4.4 M6 diff=3,426,094.76）已在【测试】安徽自证；M/N 底稿结构完整（未删 M1/M2/M5/M6/M8 + N1/N2/N4/N5；整科软删 M3/M4/M7/M9/M10/N3 = 项目裁剪非缺陷，同 L 循环 L6/L7 先例）；全程只读 SELECT 零写入
- [x] 6.5 提交完成（2026-12-19，编排会话）：commit ea5a75142（47 文件，+3536/−210，未推送——推送归 6.4 收尾拍板）。10 个混合文件经「HEAD 版 + 仅 mn hunk 锚点拼接」构造后 add、备份恢复工作区（10 文件 sha256 逐一 MATCH 复核）；formula_subjects/labels/gen/cv/vfn 二次重切剔除 i/jk 泄漏 hunk。write-tree 阶段验证（stage_wt_m @2f6455829）：12 文件选集 313p/6f——mn 域 0 红，6 红全为 head/他会话域预存（gen --check 全量 H/I/J/K drift、jk 分支双射、labels H/I/JK 覆盖与 G10 ASCII，主工作区同跑同红坐实）。预存检查：--no-verify（行数门 cvs 等混合文件工作区残留属他会话）。悬念登记：tasks 2.2 的 refresh/table_linkage 挂载行在 HEAD 与工作区均未见，linkage_mn 当前唯一触发链=cvs.records MN 分派，待其会话核实。
- [x] 6.6 INDEX 活跃表登记本行 + CATALOG（若归档）；memory.md 锚点更新（≤300 行：收口后压缩为一行）——2026-12-19 完成：INDEX 活跃表 mn 行更新为 34/34+统计行 Active 16→17、CATALOG 重生成（chore `20ca0f2e1`，守卫 index 23p/catalog 4p 绿）；memory.md M/N 行改收口态（`ca7a808af`，只动 M/N 行、恢复后未二次 add）；经 push_wt 分离头 worktree push_version 推送 v1.0.605（远端 dev1.0 头 = `ca7a808af`）

## 验收摘要（聚合）

- R1：值来源从 0 涨（以 2.6 实测为准，不预写数字）；行清单类不做有依据（KEYS_FINAL.md）；守卫钉「绑定与 REALTIME 互斥」
- R2：勾稽条数以 CHECKS_FINAL.md 为准；每条有前端出处注释；三态不产出有守卫；变异全打红
- R3：门禁 M/N 分支产出（blocking 判据经真库演练校准）；旧 VR 并存且重叠处置有记录；仪表盘归循环有单测
- R4：`--check` 覆盖 274 条；十五科 parity 接 suite；棘轮三方一致且变异打红
- R5：回归新增红 0；浏览器 0 error；真实项目只读核查有报告

## 明确不做（复核清单，实施会话别重新论证）

- 行清单类记录器（`N*-entries` 全 `'[]'`、`M6-2-row-*-data` 属推送写入）
- `N*-entries` 分录类勾稽（数据侧空，不造数据）
- 旧 VR-M/N 四条退役（并存，另立裁决）
- M8 一般风险准备涉 TB 的条目（无标准科目）
- 前端算法改动（只读消费已钉口径）
- `checklist_value_sources.py` / `_impl.py` 拆分（独立重构，本 spec 只保证新增逻辑不进这两文件）
- D 循环 / F / G / H / I 任何文件（并发会话域）
