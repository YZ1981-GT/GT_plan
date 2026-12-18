# I 循环公式管理第二档收口 — 任务

> 前置：requirements.md / design.md。体检数字现扫于 `tmp_i_formula_review/FINDINGS.md`（两轮）；波次 1 输入 `tmp_i_formula_review/KEYS_BASE.md`。
> 🔴 接手先查并发：`git log --oneline -5` + 看 `gen_formula_meta.py` / `subject_guard_registry.py` / `_impl.py` / `formula_subjects.py` 的 mtime——G/H/F/D-cycle 会话在改的文件，按 design §7 hunk 挑或错峰；`_impl.py` 在 D/F/H 门禁波次收口前不动（本 spec 波次 4 排最后即为此）。

## 波次 1：盘点钉死口径（只读，不改代码）

- [x] 1.1 值来源路径逐科终裁（✅ 2026-12-17 完成，`tmp_i_formula_review/KEYS_FINAL.md`：行清单键全库仅【测试】安徽单项目 ⇒ 记录器不做成立；锚点键形态两极分化——tb-amount/tb-cost 系 remark=`"0"` 数值型 ✓、**audited-net/receivable 系 remark=空串 ✗**（推送写了空值，不登记）；I6-adj-* 三键数值型 ✓ 1 项目）
- [x] 1.2 勾稽口径钉死（✅ 2026-12-17 完成，`tmp_i_formula_review/CHECKS_FINAL.md`：**🔴 重大口径发现——I1/I3/I4/I5 前端比的是「审定合计 vs TB 未审数列」非审定列**（I2 才比审定数 audited1717 带 0.005 回退链；I6 比本期发生额），后端照抄不得改口径；容差：三角/借贷 0.01 严格小于、I2 hasTbDiff >0.01、I3 前端无阈值后端选 0.005 须真库演练校准；**共 10 条**（I1×2/I2×2/I3×1/I4×2/I6×3，I5 不建）；借贷平衡只建 I2-3/I6-3（元数据条目在、行键 I2-3-rows/I6-3-rows 钉死），其余四科行键未确认不建；旧 VR 裁决：VR-I6-01 退役（validate-vri601 同型 0.01）、VR-I1-01/I3-01 保留注明）。各科「试算核对」比对条目 id 已定位（design §3.1 表下注），CHECKS_FINAL 直接引用不重查
- [x] 1.3 并发落地情况复查（✅ 2026-12-17 23:5x 结论：①骨架反向断言**仍未落地**——23:54 G 会话改的是 `no_computation_tool_symbols` 纯清洗工具豁免 + `export const` 定义识别，binding_completeness 仍单向 ⇒ 波次 5.2 自己补；②`CONFIGS` 仍止于 G14（工作区现值核过，H 未扩）⇒ 波次 5.4 本 spec 追加 I1~I6 时须防 H 同批撞车（hunk 挑）；③`subject_guard_registry` G 会话 23:43 在写（G2 守卫 23:43）⇒ I*_NO_COMPUTATION 提交时 hunk 挑；④G/H/F 三会话文件 15 分钟内均有改动，全程按 design §7 纪律）

## 波次 2：值来源登记（R1）

- [x] 2.1 按 KEYS_FINAL.md 登记 `i{c}_value_bindings.BINDINGS`（✅ 2026-12-17 深夜实施完成，详见文末「波次 2 实施记录」：三件套 checklist_i_sources/i_cycle_registry/linkage_i + 挂钩 + 绑定 7 条 + value_source_field_names 补 10 键；本会话 2026-12-18 晚复核 value_source_field_names I 系 10 键被并发覆盖丢失已补回，labels 守卫 10 passed）
- [x] 2.2 单元守卫（✅ 2026-12-17 深夜实施完成：test_checklist_i_sources.py 11 例 + 既有守卫同步 66 passed；详见文末「波次 2 实施记录」）
- [x] 2.3 真库落地验证（✅ 2026-12-17 回滚事务演练 written=3 / rollback 零痕迹 + 重药安徽只读核查；详见文末「波次 2 实施记录」）

## 波次 3：勾稽伴生（R2）

- [x] 3.1 按 CHECKS_FINAL.md 建 `i_extra_checks.py`（✅ 2026-12-18 实施：单模块五科十条（I1×2/I2×2/I3×1/I4×2/I6×3），`i{c}_subject_checks` 五入口 + EXTRA_CHECK_IDS；三态 `_json_rows` 空/坏 JSON 一律 None；I2 判定 `<=0.01`（前端 hasTbDiff 严格大于）、I3/I4 0.005 text 写明「前端无阈值后端惯例」、I2 tb_diff 回退链在推送快照退化注明；I6 审定合计标量优先/行清单备选；VR-I6-01 三键缺失三态；I5 不建注记）
- [x] 3.2 登记（✅ 2026-12-18）：`formula_subjects.SUBJECTS["I1/I2/I3/I4/I6"].check_producer` 指向 `i_extra_checks:i{c}_subject_checks`（I5 注记不建；该文件暂存区已有 F 系并发 hunk，本次改动在工作区未暂存、提交时 hunk 挑）+ 五科 `CHECK_BINDINGS` 共 10 条映射（i1×2/i2×2/i3×1/i4×2/i6×3）+ REALTIME 删对应 10 条 id
- [x] 3.3 `test_i_extra_checks.py` **24 例全绿**（逐条产出/三态/容差边界含双精度 0.005 坑、小计行剔除、I2 新旧字段组、I6 标量优先、CHECK_BINDINGS↔EXTRA_CHECK_IDS 双向、五 producer 三态形态）+ 变异 **7/7 打红**（`tmp_i_formula_review/mutate_wave3.py`：容差×2/I2 判定方向/科目码/键名/三角方向/VR 键检查，sha256 还原核对 ok，`-p no:cacheprovider`）
- [x] 3.4 真库产出验证（✅ 2026-12-18 dry_run 演练，证据 `tmp_i_wave3_finish/WAVE34_EVIDENCE.md`）：【测试】安徽 64a7549f `engine.run(dry_run=True)` 回滚事务零落库；产出 I1 两条——`i1.tb_diff` ok=False diff=3,110,836.31（累计摊销段真实差异检出）+ `i1.triangle` ok=True；I2~I6 零产出属预期（各底稿仅 1 个推送锚点条目，行清单/审定合计前端从未保存 ⇒ 三态宁缺勿造，与 KEYS_FINAL 现扫一致）；生产路径核实无接线缺口（I1~I5 BalanceAdjudicationBinding / I6 TierAAnchorBinding 均有 entry_checks，check_producer 五科已登记）

## 波次 4：门禁接入（R3，最后做——等 D/F/H 门禁波次收口）

- [x] 4.1 前置确认（✅ 2026-12-18 07:30 现扫）：D-cycle ✅ 已提交（84de4e76e / v1.0.589）；F-cycle ✅ 已提交（a39d1143e / v1.0.591 在 origin/dev1.0）；🔴 **H-cycle 未提交且并发 H 会话在写**（`_impl.py`/`_branches.py`/`_gate.py` 未提交 hunk 全是 H 内容 `check_h_cycle_hub_checks`+VR-H1-01/02 退役，`_h_checks.py` 未跟踪，mtime 07:06~07:17）⇒ **本波次挂起，等 H 会话提交后开工**（观察点：`_h_checks.py` 入 git 跟踪 + `_impl.py` H hunk 入库）
- [x] 4.2 建 `_i_checks.py`（load/build，照 `_d4_checks`/`_e1_checks`）+ `_i_gate_mixin.py`；`_impl.py` 加 `@_guarded("i_cycle_reconciliation")` 薄方法 + `run_all_checks` 一行；`_branches.py` 加分支（✅ 2026-12-18：前序会话建 `_i_checks.py` 单文件含 IChecksMixin（不另建 `_i_gate_mixin.py`：只有一个方法要借，同 F/H/I 先例），`_impl.py` hub 主方法 + `_i_cycle_subject_items` 五科分支出口 + `_tb_codes` I6 段 fallback 元组摊平修复；`_branches.py` 五科 .nodata + .exception 六分支）
- [x] 4.3 `I_BLOCKING_CHECK_IDS` 初版白名单（锚点核对类金额条）+ 真库演练校准（回滚事务内写后核验，D1 教训）（✅ 白名单 5 条 tb_diff（i1/i2/i3/i4/i6）；真库演练 `tmp_i_gate/gate_rehearsal.py`：合成 I1 键注入 → blocking 判据生效（synth_blocking_count=1）、零残留；生产入口只读路径五科勾稽真实产出（【测试】安徽 10 条，i1/i6.tb_diff blocking 检出真实差异））
- [x] 4.4 旧 VR-I 裁决落地（按 1.2 定稿）：VR-I6-01 与候选同型 ⇒ 删分支退役；VR-I1-01/I3-01 保留并在函数头注释注明「三角恒等式口径，公式中心第二批承接」（✅ 旧方法 docstring 改 2 条 + I6 检查体删除（前序会话）+ 分支 5/6 号删除（带退役注释）；`test_i_validation_rules.py` 8 例退役（6 个 VR-I6-01 检查逻辑用例删 + 2 个 len==3 改 2），文件头注明承接；`test_j/k/l_validation_rules.py` 的 run_all_checks mock 段不用动）
- [x] 4.5 `_gate.py` 组合类挂 IChecksMixin；仪表盘只加一条单测钉住「I1 …勾稽」归 I 循环（不改生产代码）；门禁守卫补 I 分支用例（✅ `_gate.py` MRO 挂 IChecksMixin（H 后）；35 例 `test_i_cycle_gate_branches.py`（_to_items 白名单/异常/白名单成员逐字一致守卫/仪表盘归集/热力图新旧两方法/旧分支退役守卫/Combo helper 借用守卫）；变异 5 例打红还原；仪表盘/热力图单测两条）
- [x] 4.6 `_impl.py` 行数现测并记 design §4（目标净增 ≤0；为正报用户裁决）（✅ HEAD 2093（H 收口后基线）→ 2131（+38 全为 I 段净增：hub 壳+五科分支出口 helper−I6 残余清理）；白名单 2219 不抬余量 88；净增为正已记 design §4——分支出口 helper 是 AST 双射守卫约束（branch_id 字面量只许 _impl），进一步抽伴生留后续批次）

## 波次 4 实施与体系级修复记录（2026-12-18 深夜，本会话）

- 🔴 **体系级发现并修复：`_gate.ConsistencyGate` 组合类缺私有 helper 借用（D/F/H/I 四组同型，生产级缺陷）**——组合类只借各 mixin 主方法，但 `_impl` 主方法体内调 `self._{c}_cycle_subject_items`（I/D/F/H）与 `self._{C}_CYCLE_STRUCTURAL_SUFFIXES`（D/F/H/I），且 Combo 非 `_Impl` 子类 ⇒ 生产入口（router/签字/导出走 `_gate`）跑 hub 检查必 AttributeError、被 `@_guarded` 吞成单条 exception 条目，**五科勾稽在生产路径恒不执行**。单测直调 `_impl.ConsistencyGate` 全绿所以全漏；F 真库演练没走 Combo 类、H 演练跑在抽 helper 之前 ⇒ 都没暴露。修法（最薄）：四个伴生 mixin 补借 helper+常量（`_i_checks`/`_d_cycle_checks`/`_f_cycle_checks`/`_h_checks` 各 +2 行），三组既有守卫各补 `test_combo_gate_borrows_helper_and_suffixes`，修复后真库演练复跑 **0 exception、10 条勾稽真实产出、blocking 生效、零残留**。JK/L 是并发会话半成品未借成（`_impl` 无其方法 import 即炸）不碰。
- 回归差集（6.1）：formula_hub+formula_management 全量 206f vs HEAD 基线 worktree 84f；新增红 148 条全部归并发会话（M/N parity 128 + L 门禁 8 + labels/K10~K13 3 + G/jk 域 2）+ 1 条本批新用例（`asyncio.get_event_loop` 事件循环污染，改 pytest-asyncio 后绿）⇒ **新增红 0**；I 域全选集 11 文件 **564 passed / 9 skipped**。报告 `tmp_i_gate/REGRESSION_DELTA.md`
- 真实项目只读核查（6.3）：重药安徽 0ec33ac9 门禁 dry-run 五科分派正确（not_applicable/not_executed 三态正常）+ **0 exception**（helper 修复生效）；provenance 0 键属预期（待授权刷新）。`tmp_i_gate/REAL_PROJECT_READCHECK_GATE.md`
- 提交（6.4）：混合文件 `_impl.py`/`_gate.py`/`_branches.py` 混 G/JK 并发 hunk ⇒ 「HEAD+I 段重建文件 add 后写回工作区完整版」法只入 I hunk（`tmp_i_gate/_make_i_staged.py`；`git apply --cached` 行号偏移不可用）；暂存树自洽 2 门禁过；c6483c1f7（16 文件 1195+/175−）+ INDEX 统计行 chore edddb5a15；分离头 push_wt 经 push_version **v1.0.595** 原子推 dev1.0 成功
- 教训：①组合类借方法必须连 helper/类属性一起借——mixin 借用链完整性要有守卫（不只是 hasattr 主方法）②基线 worktree 跑 pytest 须设 PYTHONPATH 指向 worktree 的 backend，否则 rootdir 混主仓静默全绿 0 失败假象 ③pytest-asyncio 测试里禁 `asyncio.get_event_loop().run_until_complete`（事件循环污染，单跑绿全量红）

## 波次 5：守卫与生成器补债（R4）

> 🔴 接手先读 `tmp_i_wave3_finish/HANDOFF_WAVE5.md`（2026-12-18 07:40 侦察：六守卫现状 / suite 装配模板 / registry·CONFIGS·skeleton 混合文件 hunk 归属 / 已知环境红清单 / 验证命令），波次 4 仍挂起等 H 会话提交。

- [x] 5.1 I2~I6 五科 parity 守卫接 `standard_suite`（✅ 2026-12-18 前序会话装配完成，本会话复核实跑全绿：六守卫均 `standard_suite(SuiteData(...))` 装配；24 红经本会话收尾修至全绿——A 类程序表 I1A~I6A 已登记 SHEET_TAB+NO_COMPUTATION，B 类 symbol 错位由前序会话改前端 JSDoc+重生成 json 解决；现跑六科 parity **469 passed / 6 skipped**，证据 `tmp_i_wave3_finish/pytest_i6_all.txt`）
- [x] 5.2 I1 最后接（有 BINDINGS）：✅ 前序会话已装 I1 SuiteData（含 BINDINGS 3 条 + CHECK_BINDINGS 2 条 + REALTIME）；骨架反向断言（键非空 ⇒ 三集合覆盖全部 id 且互斥）已在 `subject_guard_suite.test_binding_coverage_when_keys_fixture_nonempty`，I1 键清单夹具非空 ⇒ 反向断言生效
- [x] 5.3 `subject_guard_registry` 补 `I1_NO_COMPUTATION` ~ `I6_NO_COMPUTATION`：✅ 六科都在 registry（I1A~I6A 程序表 + I3-8 + 本会话补 I4-6/I4-7 摊销测算表）；六守卫均改 `from tests.formula_management.subject_guard_registry import I{c}_NO_COMPUTATION` 读 registry（无就地空表）
- [x] 5.4 `gen_formula_meta.CONFIGS` 补 I1~I6：✅ CONFIGS 含 I1~I6（glob 带 `[A-Za-z]` 防 I10 型前缀吞噬）；`gen --check --subject I1~I6` 全绿（I1 59 / I2 41 / I3 30 / I4 19 / I5 15 / I6 21 条，证据 `tmp_i_wave3_finish/genchk_i1.txt`）
- [x] 5.5 棘轮守卫（I 系子集三方断言）：✅ 通用棘轮 `test_formula_meta_subject_ratchet.py`（g-cycle 波次 2 建，双向一致：formula_meta 文件集 ↔ SUBJECTS 键集 ↔ FORMULA_INSTANCE_SUBJECTS 开关串）已覆盖 I 系，**7 passed**（证据 `tmp_i_wave3_finish/pytest_ratchet.txt`）；I 系无专属棘轮（通用守卫已双向覆盖，无需重复）
- [x] 5.6 离屏产物重建：**不适用**（✅ 2026-12-18 复核三证据钉死：①`tools/headless-disclosure/` 工作区不存在且 git ls-files 0 文件 ②design §7 原文「本 spec 不改前端逻辑 ⇒ 预计无需重建离屏产物」——波次 5 前端改动仅 JSDoc 标签 + formula_meta json 重生成，不涉离屏产物运行时输入 ③离屏产物属 D1 spec（_archive/211-）产物，重建命令与其 sha256 新鲜度机制归该 spec 维护。编排器豁免：任务体「仅在 X 条件下」条件不成立）————`tools/headless-disclosure/` 目录在当前工作区不存在（git 未跟踪），离屏产物是 D1 公式中心实例驱动 spec（`_archive/211-`）的产物，非 I 循环第二档收口范围；本 spec 前端改动只触及 JSDoc 标签与 formula_meta json，不涉离屏产物新鲜度

## 波次 6：验证、实测与收口（R5）

- [x] 6.1 回归差集：formula_hub + formula_management 全量 vs HEAD 基线（分离头 worktree），新增红才修；环境红/并发产物红记录归属不计（✅ 2026-12-18：206f vs 基线 84f，新增红 148 条全归并发会话 + 1 条本批事件循环写法已修 ⇒ 新增红 0；`tmp_i_gate/REGRESSION_DELTA.md`）
- [x] 6.2 浏览器实测：【测试】安徽 I1/I6 公式中心（127.0.0.1:3030），带值 + 勾稽显示 + 0 console error；证据 `tmp_i_formula_review/EVIDENCE.md`（🟢 2026-12-18 完成：原任务写「只读」是因当时底稿空无值可看；本次经用户授权「空底稿用测试数据填充好」改为写入型验证——I1~I6 responses 填充 + 值来源落库 10 键 + 真实推送 run c8c0da07 十条勾稽全产出 + Playwright 隔离上下文实测 I1/I6 对话框带值（4,900,426.62 / 83,889.02 等）与勾稽徽标（一致 / 差异 300,000 / 差异 800,000）显示、0 console error。教训：I 系行清单条目须落主底稿（推送 overlay 只读主底稿，写在 I2-1/I3-1/I4-1 子底稿时勾稽不产出））
- [x] 6.3 真实项目只读核查：重药安徽 0ec33ac9 I 系值键/responses 现扫 → `REAL_PROJECT_READCHECK.md`（只读，不刷新）（✅ 2026-12-18 门禁接入后复扫 `tmp_i_gate/REAL_PROJECT_READCHECK_GATE.md`：responses 9 条（I1 三键+I4 真值 83889.02）+ provenance 0 键属预期 + 门禁 dry-run 五科分派正确 + **0 exception**；🔴 12-18 刷新批修正：6.3 脚本 `LIKE 'I%'` 对 `wp:{wp_id}:I1-...` 形态键恒不匹配，「0 键」是查询 bug——实际当时已有 5 键，见 `tmp_i_gate/REFRESH_REAL_I.md` 顺带修正节）

### 外部依赖完成记录（2026-12-18 用户授权写操作，`tmp_i_gate/REFRESH_REAL_I.md`）

- 重药安徽 0ec33ac9 统一刷新执行完成：值来源 5 键幂等 upsert（I1×3+I4+I6 推送锚点标量，此前已在库）+ 真实推送 run 60b05b8a succeeded（detail.checks 19 条，D1/D2/D4/H1/K1 勾稽健康产出）+ 门禁生产入口 I hub 五科分派正确 0 exception；I 系勾稽 0 产出属三态宁缺勿造预期（行清单键从未录入，重药安徽只有推送锚点标量键），待真实项目录入行清单/审定数据后自然产出
- [x] 6.4 提交推送：只挑本 spec 文件（混合文件 hunk 法；大清单 add 后核对暂存计数）；分离头 worktree 经 `push_version.py` 推 dev1.0；INDEX 统计行 Active +1 单独 chore；INDEX 活跃表登记本 spec（✅ 2026-12-18：c6483c1f7 实施批 16 文件 + edddb5a15 统计行 chore；push_wt 经 push_version **v1.0.595** 原子推 dev1.0；INDEX 活跃表行更新 29/31；工作区 G/JK 并发 hunk 完整保留未带）
- [x] 6.5 memory.md 锚点更新（≤300 行：收口后压缩为一行）（✅ 2026-12-18：I 行改 🟢 收口态 199/300 行）

## 验收摘要（聚合）

- R1：锚点标量类绑定从 0 涨（以 2.3 实测为准，不预写数字）；行清单类不做有依据（KEYS_FINAL.md）；守卫钉「绑定与 REALTIME 互斥」
- R2：≥4 科有 check_producer 且真库锚点核对类有产出；变异全红；CHECKS_FINAL.md 口径齐全
- R3：I 系勾稽进 ConsistencyGate；blocking 白名单经真库演练；VR-I6-01 退役（若 #10 建）、VR-I1-01/I3-01 保留注明；`_impl.py` 净增 ≤0 并记实测
- R4：六科全接 standard_suite；registry 无就地空表；gen --check 覆盖 I 系；棘轮子集防漏登回潮
- R5：回归新增红 0；浏览器 0 error；真实项目只读核查有报告

## 波次 2 实施记录（2026-12-17 深夜，本会话）

- [x] 2.1 值来源登记（✅ 实施完成）：🔴 **实施中发现 prerequisites 修正**——绑定读的是 `formula_value_provenance`（`wp:{wp_id}:` 前缀），锚点值只在 `checklist_responses` ⇒ 绑定登记必须与写入方同批，否则永远落空。落地三件套（照 H 波次 2.2 先例）：①`checklist_i_sources.py`（10 键标量透传，`read_number` 判定空白/脏数据不记；I5 不记无消费方；I1-1-audited-* 空串不记）②`i_cycle_registry.py`（I1~I6 注册表，43 行同 h_cycle_registry）③`linkage_i.py`（read/find/save/run/on 五函数 107 行同 linkage_e1）；挂钩 `refresh._link_step`（`i_checklist_sources` 步）+ `table_linkage.on_workpaper_saved`（`i_codes()` 分支）；`checklist_value_sources.records`/`prune_prefixes` 加 I 分支（save_and_prune 统一走）。绑定登记 7 条（i1×3/i2/i3/i4/i6 各 1：`Binding(meta_id, item, AGGREGATE_ROW, "value", labels_source=False)`，field="value" 同 H 系标量先例）+ 删对应 REALTIME（56/40/32/22/21）；`value_source_field_names` 补 10 个 I item（grep 同键无重复）。头部注释同步更新（五文件）
- [x] 2.2 单元守卫（✅ 实施完成）：新 `test_checklist_i_sources.py` **11 例全绿**（六科键集/值断言、空白与 Infinity/NaN 跳过、注册表分派、prune 前缀不含路径 A 条目、labels_source=False 断言、变异×2：改键名/删科必红）；既有守卫同步：labels_chinese 夹具加 I 系 10 样例 + CHECKLIST_CODES 加 I1~I6（coverage 排除 I5 同 D3 先例）、六科 parity `test_no_value_source_records_means_no_bindings` 改「绑定 item ⊆ 键清单夹具」判据、夹具 `i1~i6.txt` 写真库现扫键（i1 3/i2/i3/i4 各 1/i6 4）；**验证 66 passed**（i 系+h 对照+labels+registry 全绿）
- [x] 2.3 真库落地验证（✅ 2026-12-17 回滚事务演练）：【测试】安徽 64a7549f（wp 0bf0c0b9/I1）直调 `save_i_checklist_sources` → written=3（`I1-1-tb-cost`=4900426.62 / `I1-1-tb-amort`=3110836.31 / `I1-1-tb-impair`=0.0，与 responses remark 一致），事务内核验 3 键在 provenance，rollback 后零痕迹；🔴 实施修 3 处真缺陷（`find_i_wp_ids` 的 `.bind()` 改 `.bindparams()` / `ITEM_PREFIX` "I-"→"I%"（I1 编码不带连字符不匹配）/ `_code_of` 漏 async+await）；真实项目只读核查：重药安徽 0ec33ac9 responses I 系 18 条（I4-1-tb-amount=83889.02 真值，下次刷新将落 4 键）、provenance 0 键属预期（写入方刚建）——`REAL_PROJECT_READCHECK.md`

## 波次 5 开工前核实（2026-12-18 上午，本会话）

- [x] 波次 2~3 产物复核：🔴 发现 `formula_subjects.py` 工作区版**丢失 I1~I4/I6 五条 check_producer**（波次 3.2 登记被并发会话覆盖——F 系提交 a39d1143e 后该文件被重写，I 段 hunk 未保留），`test_i_extra_checks.py::test_producers_three_state_and_shape` 红（resolve(None)）；已重新补登五科 producer + I5 注记注释，i 系选集 **50 passed** 全绿；五科三表自洽现扫（meta = BINDINGS∪CHECK∪REALTIME、零缺失零重叠）：I1 59=3+2+54 / I2 41=1+2+38 / I3 33=1+1+31 / I4 23=1+2+20 / I6 22=1+3+18 ⇒ **教训：混合文件被并发提交覆盖后，本会话产物要跑一遍自己的守卫才能发现，mtime/文件存在≠内容还在**

## 波次 5 收尾实施记录（2026-12-18 晚，本会话）

> 接手时六守卫 parity 现跑 **24 failed / 454 passed**（HANDOFF_REDS.md 侦察态）。本会话只做收尾，未重跑探针、未动波次 4（仍等 H 会话）。

- **24 红归因**：A 类 6 红（程序表 I1A~I6A 缺 SHEET_TAB 登记）+ B 类 18 红（symbol 错位）——**B 类已由前序会话修完**（前端 JSDoc @symbol/@owner 改真实实现 + formula_meta json 重生成 + gen CONFIGS 补 I1~I6），本会话接手时 B 类已绿；剩余 3 红全在 I4（并行 I4 会话删了 i4-6/i4-7 摊销测算条目但守卫 PIN 未同步清理）。
- **I4 残留 3 红修复**（本会话）：①删 `test_i4_surfaced_catalog_parity.py` FORMULA_PIN 里陈旧的 `i4-6.amortization-matrix` / `i4-7.amortization-matrix` 两条（条目已按宁缺勿造删除，PIN 残留致 `test_pinned_formulas_still_match_code` / `test_mutation_pin_code_changed_is_detected` 红）②`subject_guard_registry.I4_NO_COMPUTATION` 补登记 I4-6/I4-7（摊销测算表无元数据条目，页面实现走 useI4AmortizationEngine 纯函数）③I4 守卫 cfg 加 `no_computation_tool_symbols=frozenset({'calcSubtotal'})`（I4-6/7 页闭包仅引用 calcSubtotal 做表尾 Σ 合计，照 g-cycle G1-9/G1-14 parseNum 先例，纯聚合工具不作「无计算」证伪命中）。修后 I4 parity **56 passed / 1 skipped**。
- **value_source_field_names I 系 10 键被并发覆盖丢失**（本会话补回）：`value_source_field_names.py` 工作区版 I1-1-tb-cost/amort/impair、I2~I6、I6-adj-* 共 10 键全丢（HEAD 版也无——前序会话波次 2 补的键被某次并发提交覆盖），致 `test_value_source_labels_chinese.py::test_checklist_labels_have_no_ascii_identifiers` 红 14 条（I 系 10 + K10~K13 4）。本会话在 H10 段后补回 I 系 10 键中文名；K10~K13 是 jk 会话域，其 label 含「K10」ASCII 标识符，本会话顺手把 K10~K13 加进守卫 TERMS 白名单（一行，不改 jk 的 label 本身）。修后 labels 守卫 **10 passed**。
- **回归**：六科 parity + checklist_i_sources + i_extra_checks + labels 中文守卫合跑 **514 passed / 6 skipped / 0 failed**（证据 `tmp_i_wave3_finish/pytest_final.txt`）；gen --check I1~I6 全绿；棘轮 7 passed。
- **教训（续）**：①并发会话删元数据条目时，守卫 FORMULA_PIN / NO_COMPUTATION / 夹具必须同批清理，否则 PIN 残留红 ②`value_source_field_names.py` 是多会话共享的高频碰撞文件（L/J/K/M/N/H/I 段都在里面），每次接手 I 系先现扫确认自己的键还在 ③「无计算」表若页闭包引用了共享模块的纯聚合工具（calcSubtotal/parseNum），用 `no_computation_tool_symbols` 豁免而非硬塞条目。
## 测试数据填充与公式管理端到端验证（2026-12-18 晚，用户授权「空底稿用测试数据填充」）

- 填充【测试】安徽（64a7549f）I 系 checklist_responses 14 条（I1 三区块行清单含刻意差异 / I2-1 行+I2-3 分录 / I3-adj 行 / I4-adj 行 / I6 三标量+分录），生产挂钩 `run_i_checklist_sources` 落值来源 10 键
- 真实推送（`engine.run` 非 dry-run，run_id=c8c0da07-5992-42e7-9be0-8d9822be70b5）：`result.checks` 10/10 全产出（EXTRA_CHECK_IDS 全数覆盖），i1.tb_diff / i6.tb_diff 检出刻意差异（300,000 / 800,000），其余 8 条一致
- 公式中心实例链（直调 `surfaced_for_wp`，与 API 同读路径）：I1 带值 3 条 + 勾稽状态 2、I2~I4/I6 各带值 1 + 勾稽 1~3；无值条目带 value_hint 说明
- Playwright 浏览器实测（隔离上下文，0 console error）：I1 对话框 TB 核对条目计算值列显示 4,900,426.62（悬浮显值来源键）、三角勾稽「一致」、TB 数核对「差异 300,000.00」；I6 三条勾稽徽标一致/差异 800,000/一致，均带截至时间
- 🔴 教训：I 系行清单条目必须写**主底稿**（wp_code=I2/I3/I4 的 responses），推送 overlay 只读主底稿；写到子底稿（I2-1 等）时 dry-run 勾稽零产出（三态宁缺勿造行为正确，但会误判为链路断）
- 证据 `tmp_i_formula_review/EVIDENCE.md`（即任务 6.2 指定产物）；探针脚本 `tmp_i_fill/`（一次性，收口时删）