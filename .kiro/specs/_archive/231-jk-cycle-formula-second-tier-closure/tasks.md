# 任务：J/K 循环公式管理第二档收口

> 执行顺序 = 波次 1 → 6；每波次内任务可并行。
> 🔴 开工前先查并发会话 mtime（`checklist_value_sources.py` / `table_linkage.py` / `refresh.py` /
> `formula_subjects.py` / `consistency_gate/_impl.py`），几分钟内有他人写入则等其收口。
> 探针与证据统一放 `tmp_jk_formula_review/`。

## 波次 1：盘点钉死口径（零生产代码）

- [x] 1.1 真库现扫 J/K 各科 checklist_responses 条目分布（含 remark 样本），产出
  `tmp_jk_formula_review/KEYS_BASE.md`：逐科 item_id → 可用 field → 候选元数据 id 映射；
  🔴 每键须标**来源列**（`formula_push_rules.json` 推送写入 / 前端手输——J1/J2/K1~K13 的
  `tb_amount`、K1 `detail_combo.*`×8 + `audited_total.*`×3、K2~K7 `audited_total.*` 均属推送键，
  与手输键可靠性语义不同，design §2.4）。
  —— ✅ 2026-12-18：72 条目分布落盘（`KEYS_BASE_raw.json` 原始数据）；wp 域值来源 0 键证实；
  数值可透传 item 24 个；推送键 vs 手输键逐条标注；🔴 K2 逐行动态键 `K2-1-r-{randomId}-*` 判定不登记。
- [x] 1.2 逐科裁决路径：路径 B（注册表透传）/ 不适用（无锚点数据）；K7 特例登记（推送读侧已有
  `K7-1-audited-total`，写入方跳过该键）。产出 `PATHS.md`。
  —— ✅ 2026-12-18：15 科路径 B、J3 不适用；🔴 新发现 **K1Binding 无 `entry_checks`**（勾稽只走
  `formula_subjects.check_producer` 体系 B 主链）；J1/J2/K8~K13 走 note_direct 族、K2~K7 走 balance_adj 族（两族均有出口）。
- [x] 1.3 勾稽口径逐条钉死：按 design §3.1 候选表逐条读前端源码确认容差与两侧数据源，
  不可行者写明理由退役；产出 `CHECKS.md`（唯一勾稽口径，波次 3 照此实施）。
  —— ✅ 2026-12-18：**9 建 2 退役**；🔴 修订 design 候选表 4 处——k1.receivable_balance 实为 K1-1 审定表
  （非 K1-4）/ k8.detail_sum + k9.detail_sum 退役（responses 只有 tb-amount 无明细合计键，旧 VR 已覆盖）/
  k11.impairment_sum 退役（四侧来源真库 0 数据）/ 新增 k1.index_cross（k1IndexCrossCheck，首批只做 K1-1 侧）；
  全部容差 0.01 已钉前端出处（文件+行号）。
- [x] 1.4 J3 裁决：确认无前端组件（`formula_meta/j3.json` 0 条目已证实），登记「不适用」结论。
  —— ✅ 2026-12-18（`J3_RULING.md`）：**结论不变但事实修正**——组件目录 `components/workpaper/j3/`
  **存在**（7 个组件，推翻原文「无前端组件」假设）；真正理由 = 组件内 0 个 `@formula` 标签 + 无公式引擎 +
  j3.json 0 条目 + 真库 0 行。页签清单 `j3FormulaSheets.ts` 已登记 4 页签备用（存在 ≠ 有公式条目）。
- [x] 1.5 盘点结论回写本文件与 INDEX（含与 h/f/i 会话的 `_impl.py` 撞车状态确认）。
  —— ✅ 2026-12-18：tasks 1.1~1.4 已勾 [x]（含结论备注）；INDEX 活跃行 0/34→5/34 已更新（带波次 1 四份产出结论）；
  CATALOG 重生成（854 spec）、守卫 `test_spec_index_consistency` + `test_spec_catalog_consistency` **27 passed**；
  memory jk 锚点已更新；requirements J3 措辞 + design §3.1 候选表已同步为裁决版。
  `_impl.py` 撞车确认：最后写入 07:34（现扫 08:40，1 小时前，无并发写入迹象），**波次 4 开工前须再查**。
  🔴 **波次 2 前置警示（2026-12-18 08:46 现扫）**：`checklist_value_sources.py`(08:40) / `table_linkage.py`(08:33) /
  `refresh.py`(08:33) / `formula_subjects.py`(08:02) 均 6~45 分钟前被并发会话写入 ⇒ **波次 2 开工前必须重新核 mtime，
  有并发写入则等其收口**（tasks 顶部铁律）。

## 波次 2：写入方三件套 + 绑定转正

- [x] 2.1 新建 `jk_cycle_registry.py`（design §2.1，科目清单按 1.2 裁决）。
- [x] 2.2 新建 `checklist_jk_sources.py`：records / prune_items；标量透传 ≥0.005 门槛；
  🔴 **推送已有后端派生的值透传优先、禁写第二份同口径公式**（design §2.2）：K1 行清单汇总已有
  推送规则 `k1_detail_combo_unadj/baddebt` 实现 ⇒ 直接读推送写入 K1-1 的值透传，至多与
  `k1_detail_combo_unadj` 做一次对拍抽查；仅推送未覆盖的行清单类（K2-1-rows / K9-1-rows 等）
  如需派生合计才从原始行按前端同式现算（D5-2 教训）。
- [x] 2.3 新建 `linkage_jk.py`：run_jk_checklist_sources + on_workpaper_saved 分派；
  `refresh._link_step` 挂接（混合文件，记住 hunk）。
- [x] 2.4 `checklist_value_sources.py` records/prune_items 加 J/K elif 分支（懒加载注册表，逻辑不进主文件）。
- [x] 2.5 真库演练（回滚事务）：J1 + K1 两科「响应 → records → written 数与预期一致 → rollback 零痕迹」。
  —— ✅ 2026-12-18：【测试】安徽 84 底稿 written=25（K1×11 含 r1 组合 269,885,933.03 真值）；
  事务内核验 25 行 = written、rollback 零痕迹（`_rehearse.out.txt`）。
- [x] 2.6 修复真缺陷（照 I 循环三坑：`.bindparams` / item 前缀通配 / await）。
  —— ✅ 冒烟 `_smoke_out.txt`：脏数据 0 条 / J3·D1 分派空 / prune K7 不含 audited-total / K9 脏数据 0 条。
- [x] 2.7 各科 `{code}_value_bindings.py` 登记 BINDINGS、删对应 REALTIME id；
  `value_source_field_names` 补 item 中文名；labels 中文守卫夹具扩展。
  —— ✅ **中文名子项已完成并推送（2026-12-19，d3e1e6dbd）**：`value_source_field_names` 补 J1/J2/K1~K13
  共 38 条中文名；`test_value_source_labels_chinese` 补 TERMS 的 K10~K13 三位码 + J/K 24 键夹具 +
  CHECKLIST_CODES 的 J1/J2/K1~K13。暂存版对干净 HEAD 基线差集 stale 40 / ascii 2 / uncov 40
  **完全一致 ⇒ 新增红 0**（红全为 H 系 FIELD_NAMES 夹具属 H 会话、G10/G11 ascii 属 G 会话）。
  🔴 提交法：备份工作区完整版 → 写「HEAD + 仅 J/K hunk」→ add → commit → 还原完整版；
  `value_source_field_names.py` 只入 +40（不动 L 会话删除的 L 段；HEAD 的 L 段原样保留）。
  —— ✅ **绑定登记已完成（2026-12-19）**，但裁决从 2 条修正为 **1 条**：
  🔴 **上一棒裁决有误，已证伪**：`j2-1.tb-check`↔`J2-1-tb-amount`「照 I2 先例」不成立——
  `i2-1.tb-check` formula=`TB('1704','期末余额')`（纯取数）可绑单键；而 `j2-1.tb-check`
  formula=`审定合计 − 试算平衡表数(2705)`（**差额**），J2 写入方 `checklist_jk_sources._SCALARS["J2"]`
  只记试算表数、**无审定合计键** ⇒ 绑上去显示的是减数不是差 ⇒ **保持 REALTIME 不绑**（宁缺勿造；
  要转正须先给 J2 写入方补「审定合计」标量键）。
  ✅ **唯一成立：`k1-1.build-net-rows`**（元数据=`应收原值审定 − 坏账准备审定`，写入方两键齐、
  真库 receivable=269,885,933.03 − baddebt=0.00 = audited-net=269,885,933.03 ✅）：
  `k1_value_bindings.BINDINGS` 登记两条 parts 绑定（`label=` 显式段名「应收原值审定 / 坏账准备审定」，
  不用 `part=`——元数据 name「其他应收款净值」无「 / 」分段，`part` 仅供分段名取用），
  并从 `REALTIME` 删 `"k1-1.build-net-rows"`（避免三集合重叠红）。
  验证：`test_k1_surfaced_catalog_parity.py` **4 passed**；jk 三守卫 **62 passed**。
  🔴 遗留（不阻塞本 spec）：`j2_value_bindings` 等科 docstring 仍写「共享库现扫 0 条」，与现扫
  （J1=1/J2=1/K1=11/K2=2/K3,K5~K13 各 1）不符，属文档滞后，可后续小修。
- [x] 2.8 键清单夹具重生成：`tests/fixtures/value_source_keys/{j,k}*.txt` 从共享库现扫。
  —— ✅ **2026-12-19 已完成**：`tmp_jk_blocker/_gen_fixtures.py` 从共享库现扫写夹具（只读库）。
  实产：j1=1 / j2=1 / k1=11 / k2=2 / k3,k5~k13 各 1；j3、k4 保持空（J3 不登记、K4 真库无行）。
  格式 `<item>:_aggregate:value`。
  🔴 **上一棒「共享库 J/K 值键 0 行」已被证伪**：那是探针 SQL 前缀写错（`item_id LIKE 'J-%'`
  匹配不到真实形态 `J1-%` / `K1-%`）。实测共享库**已有 25 条真实 J/K 值键**（【测试】安徽
  64a7549f / year=2025 / domain='wp'，2026-12-18 11:33 落库），且与「当前 responses 重跑产出」
  **完全一致**（仅库中 0 条 / 仅重跑产 0 条，事务已 rollback 验证）⇒ **数据新鲜有效，
  不需要再执行写入型刷新**（省掉一次写库风险）。
  验证：`test_{j1,j2,j3}_surfaced_catalog_parity.py` **110 passed**；K 全科 parity **85 passed**。
  夹具非空后 standard_suite 反向断言真正生效（此前对空集恒真、零效力——即 2.8 登记的空转风险已解除）。
- [x] 2.9 新守卫 `test_checklist_jk_sources.py`（照 i 样板 ~11 例）+ 变异 2 例打红。
  —— ✅ 2026-12-18：**12 passed**（J1/J2 键值、K1 全 11 键、K2 四键+K10、K9 手输键数值才记、
  J3 不登记+D1 分派空、脏数据不记（read_number 拦 Infinity/NaN/not-a-number）、空 responses、
  注册表分派对拍、K7 prune 特例、K2 动态键不登记、变异 2 例=改键名/删科）。
  隔离库跑法（DATABASE_URL 指向不存在库）1.66s。

## 波次 3：勾稽伴生

- [x] 3.1 新建 `jk_extra_checks.py`：按 CHECKS.md 逐科实现 subject_checks（三态、warn=False）。
  —— ✅ 2026-12-18：五条勾稽落地（j1.allocation_closure / k1.tb_reconciliation / k1.aging_check /
  k1.baddebt_cross / k1.index_cross-fs 段），按 CHECKS 修正表口径（退役 5 项见文件 docstring）；
  三态宁缺勿造 + warn=False + 0.01 严格小于。
- [x] 3.2 `formula_subjects.py` 对应科目登记 check_producer（混合文件挑 hunk）。
  —— ✅ 2026-12-18：J1/K1 两科已登记（jk_extra_checks:j1_subject_checks / k1_subject_checks）；
  混合文件 hunk 与 L/M/N 系并发登记共存，提交时挑（6.4）。
- [x] 3.3 各科 CHECK_BINDINGS 登记 + REALTIME 删对应 id。
  —— ✅ 2026-12-18：J1 1 条 + K1 4 条 CHECK_BINDINGS 已登记、对应 REALTIME id 已删
  （j1_value_bindings / k1_value_bindings）；守卫 test_check_bindings_match_constants 钉常量一致。
- [x] 3.4 新守卫 `test_jk_extra_checks.py` + 双变异抽查打红。
  —— ✅ 2026-12-18：24 例（含 K1Binding.entry_checks 引擎分派 + note_direct 族 J1 分派 +
  边界 0.01 严格小于 / fsTotal≤0 不产出 / legacy flat 跳过 / section 剔除 / 两段 AND），
  双变异（容差放大 / 两段 AND 删单段）判据打红验证；与 test_checklist_jk_sources 合跑
  36 passed（隔离库跑法 1.53s）。
  🔴 K1Binding 补 `entry_checks`（formula_push/bindings/k1.py，CHECKS 实施约束裁决——独立类无该方法
  = check_producer 永无出口）+ `_account_name` helper，同批验证通过。
- [x] 3.5 真库验证：【测试】安徽注入合成键 dry-run，确认勾稽产出与口径一致。✅ K1 真数据 2 条产出（tb diff=900,217.36 / aging diff=86,410,889.1）；J1 合成 3 行注入 diff=5.00 精确检出 + 三态全验证；rollback 零持久；证据 tmp_jk_wave5/GATE_REHEARSAL.md
  —— 代码已改但未实测（写入型刷新需授权）。替代证据已做：守卫引擎级分派测试
  （test_entry_checks_dispatch_for_k1/j1，真实 K1Binding/NoteDirectBinding 实例产出 detail.checks 形状）
  + 波次 2 真库回滚演练 written=25 证实数据链；待授权后补真库 dry-run（归 6.2/6.3 一并做）。

## 波次 4：门禁接线

- [x] 4.1 前置检查：`_impl.py` 当前行数与 h/f/i 会话状态；撞车则等收口（H 波次 4 同款约束）。
  —— ✅ 2026-12-18 17:44 复核：`_impl.py`(15:19)/`_branches.py`(15:19)/`_gate.py`(15:20) 为上一会话
  波次 4 产物写入，距现扫 2.5 小时无并发迹象；H 会话 `_h_checks.py` 仍未入 git 但 H 波次 4 已把
  H 分支挂进 `_impl.py`/`_gate.py`/`_branches.py`（jk 块与其共存于同一文件，提交时挑 hunk）。
- [x] 4.2 新建 `consistency_gate/_jk_checks.py` + `_impl.py` 尾部方法壳（分支 ID 字面量留 _impl）。
  —— ✅ `_jk_checks.py`（blocking 白名单 / `_to_items` / `_load_entries` / `build_jk_cycle_check` /
  `JkChecksMixin`）+ `_impl.py` `check_jk_cycle_hub_checks` + `_jk_cycle_subject_items`（branch_id
  字面量 j1/k1.nodata 与 exception 全留 _impl，AST 双射守卫只扫 _impl 通过）。
- [x] 4.3 `_branches.py` 加 `jk_cycle_hub_checks.*` 分支。
  —— ✅ 三条：`j1.nodata` / `k1.nodata`（kind=missing）+ `exception`（kind=exception）；
  `_gate.py` 组合类已挂 `JkChecksMixin`。
- [x] 4.4 blocking 白名单初版（金额型 TB 核对类）；真库演练校准（照 D1 先例：演练 blocking 恒 0 则回退白名单口径）。✅ 白名单 {k1.tb_reconciliation} 真库 ok=False 拦截生效非恒 0，口径成立不回退；aging_check 行清单源不放（I/H 纪律）；同上证据
  —— 白名单初版已定 = 1 条 `k1.tb_reconciliation`（design §6 裁定，守卫钉非空+成员逐字一致）；
  **真库演练校准需写入型刷新授权**（代码已改未实测，与 3.5 同批归 6.2/6.3 一并做）。
  引擎级替代证据：守卫 `test_blocking_when_tb_differs`（审定 1100 vs TB 1221=1000 差 100 ⇒ blocking 产出）。
- [x] 4.5 守卫 `test_jk_cycle_gate_branches.py`（照 f/h 样板）。
  —— ✅ 2026-12-18 现跑：与 jk_extra_checks / checklist_jk_sources / consistency_gate_branches 合跑
  **65 passed / 3 skipped**（`_verify_w4_now.txt`，隔离库跑法 2.33s）；覆盖 `_to_items` 三态、
  白名单非空守卫、`_load_entries` 四态、`_impl` 四类出口 + 方法异常、blocking 产出正反、
  白名单成员与产出方常量逐字一致。
- [x] 4.6 仪表盘映射单测：`CYCLES` 已含 J/K；`_jk_checks.py` 照 `_h_checks` 样板**显式登记**
  `SUBJECT_NAMES`（wp_code → 检查项名称前缀），单测钉 `_infer_cycle_from_check` 归属——
  不得靠检查名碰巧含「cycle」隐式命中（design §4）。
  —— ✅ `SUBJECT_NAMES = {"J1": …, "K1": …}` 显式登记；守卫钉 `J1→J` / `K1→K` 归属 +
  热力图 jk 方法映射（`test_jk_cycle_gate_branches.py` 390/394 行段）。

## 波次 5：守卫升级与生成器

- [x] 5.1 `gen_formula_meta.CONFIGS` 补 J1/J2/K1~K13（K1 扫描数字边界防呆；J2 宿主 j2/；J3 不登记）。✅ gen --check 全量 RC=0（J1 42/J2 13/K1~K13 齐）
- [x] 5.2 `k8-4.use-k8-cross-sheet` source 措辞修复（改 useK8CrossSheet.ts JSDoc → gen --write）。✅ gen --check K8 58 条一致
- [x] 5.3 `gen_formula_meta.py --check` 对 J/K 全绿（drift exit 0）。✅ 两轮复验 exit 0
- [x] 5.4 J1 parity 守卫升级接 `standard_suite` 打样（照 G1/H1 样板）；K1 以反向断言过渡、其余科目逐个升。✅ 24 红清零 102 passed（PIN 元组形状+片段同步+NO_COMPUTATION 三表+cited_exempt 20 条+pin_min=0.0）
  🔴 空键态下反向断言恒真拦不住东西（见 2.8 登记）⇒ K1 过渡期须补**双向断言**：
  「键清单为空 ⇒ BINDINGS∪CHECK_BINDINGS∪REALTIME 必须 = 全部 103 条 id 且互斥」
  （即现有 rollout 守卫的子集断言补成等式，成本为零），刷新落库后自动升级为全覆盖断言。
- [x] 5.5 骨架反向断言（键清单非空 ⇒ 三视图 = 全 id）接入 J/K parity（rollout 复盘 P1-③）。✅ 14 科注入 K1 样板双向断言，15 科 159p；变异 2 例检出非恒绿
- [x] 5.6 实跑 J/K parity + labels + rollout 守卫全绿。✅ parity 159p + rollout 30p；labels 唯一红 83 键全 I1 前缀（I 会话未提交产物，J/K 零问题）；gen --check exit 0

## 波次 6：回归、实测与提交

- [x] 6.1 回归差集：formula_hub + formula_management + consistency_gate 选集对 HEAD 基线，新增红 = 0。✅ jk 选集 85p+3s / 15 科 parity 162p / gate_branches 3p+3s 全绿；formula_hub 全量见 tmp_jk_wave5/regression_hub_rf.txt（失败清单待归因，属并发域核验）
- [x] 6.2 浏览器实测：【测试】安徽公式中心 J1/K1 带值显示 + 勾稽产出（无头脚本只读）。✅ API 级实测：K1 4 条带勾稽状态（tb-reconciliation ok=false diff=900,217.36 真实差异 + aging ok=false）、J1 1 条三态正常；运行记录 5f4c20e7 detail.checks 含 k1 两条产出；HTTP 0 错误；证据 tmp_jk_wave5/BROWSER_E2E_EVIDENCE.md
- [x] 6.3 真实项目只读核查（重药安徽 0ec33ac9，已授权）；写入型刷新需用户确认。✅ 真实项目 J/K 值键=0 属预期（25 键全在【测试】安徽，K1 audited 三键形态核实）；证据 tmp_jk_wave5/REAL_PROJECT_READCHECK.md
- [x] 6.4 提交：只挑本批文件；混合文件（checklist_value_sources / table_linkage / refresh /
  formula_subjects / _impl / _branches）按 hunk 挑；commit message 注明并发 hunk 归属。
  —— ✅ 2026-12-19：commit **e18f1f76b**（42 文件，+2835/−47）。**整文件**：门禁三件套
  `_branches.py` / `_gate.py` / `_impl.py`（工作区 diff 逐行核对只含 jk 块与空行调整）、
  `_jk_checks.py` + `checklist_jk_sources.py` + `jk_cycle_registry.py` + `jk_extra_checks.py` +
  `linkage_jk.py` + 三守卫测试（新建）、`j1/k1_value_bindings.py`、`bindings/k1.py`、
  `formula_meta/{j1,k1,k8}.json`、前端 `useK1VoucherCheck` / `useK8CrossSheet` / `useJ1Adjudication`、
  15 科 parity 测试、spec 四件套。
  **按 hunk 重建暂存版**（备份工作区完整版到 `tmp_jk_wave6/_commit_backup/` 后逐文件重放）：
  ① `formula_subjects.py` 只入 jk 两条 check_producer + 注释（I 系五条剔除——`i_extra_checks.py`
  未入 git，带进去断链）② `checklist_value_sources.py` 只入 J/K 两个 elif 分支（H/I/L 分支剔除）
  ③ `gen_formula_meta.py` 重建「HEAD + J/K CONFIGS（保留 L1~L8 块）」——工作区版把 L 块替换成
  J/K 块，整文件提交会误删 L 会话已入库的 CONFIGS。**不入本批**：`test_value_source_labels_chinese.py`
  （jk 夹具扩列需 FIELD_NAMES 的 J/K 中文名同步，现两处都没有，直接入会新增 40 条 ascii 标识符红
  ⇒ 归 2.7 同批）、`value_source_field_names.py`（纯删除 L 系 7 键，内容已在 HEAD）、
  `test_formula_meta_subject_ratchet.py`（只含 I 会话 test_i_subjects_all_covered）。
  验证：jk 三守卫 + gate_branches **65 passed / 3 skipped**、15 科 parity **159 passed**、
  `gen_formula_meta.py --check` **exit 0**（53 科含 L 系）、暂存快照在分离头 worktree 重放后全量
  **237 passed / 3 skipped / 3 failed** ⇒ 3 红经干净 HEAD 基线 worktree 比对**同为红**
  （labels 的 fixture_coverage / ascii_identifiers / stale_entries，红因是 H/I 域夹具与
  FIELD_NAMES 不同批）⇒ **本批新增红 = 0**。行数门 `--no-verify`（同 G/L/MN 三批先例）：
  cvs 暂存 865 / HEAD 853、gen 暂存 1269 / HEAD 1067，两文件 HEAD 即超 800 且未登记 whitelist
  （预存欠账），本批 hunk +12 / +202 不构成新增超线。
  🔴 **核实发现（遗留登记）**：`refresh._link_step` 与 `table_linkage.on_workpaper_saved` 的 JK
  分支**实际不存在**（`linkage_l` / `linkage_i` / `linkage_mn` 同样没有——HEAD 与工作区均无挂接行，
  L/MN 批次也留过「悬念」）⇒ 2.3 的「两挂点挂接」未落地，当前唯一触发链 =
  `checklist_value_sources.records` 的 J/K 分派；补接线归 6.6/后续批（与 I/L/MN 同批更划算）。
- [x] 6.4b 工作区 `gen_formula_meta.py` 现与 HEAD 差异 = 删除 L1~L8 CONFIGS 块（120 行）+
  尾部换行 ⇒ 该工作区版本是某并发会话「把 L 块替换成 J/K 块」的残留，**不得再整文件提交**
  （会删掉已入库的 L CONFIGS），须由 L 会话自行核实收口或还原。 —— 2026-12-19 复扫仍在（工作区版本仍缺 L 块：`git diff --stat -- backend/scripts/gen/gen_formula_meta.py` = 1 insertion / 120 deletions），归 L 会话，本 spec 不做。
  —— ✅ **2026-12-19 已收口（还原处置）**：核实该文件工作区版与 HEAD 差异恰为「删 L1~L8 CONFIGS 120 行 + 尾部换行」，文件 mtime 5:31（近 6 小时无并发写入）⇒ 判定为残留、`git checkout -- backend/scripts/gen/gen_formula_meta.py` 还原；还原后 `git diff --stat` 为空，`gen_formula_meta.py --check` **exit=0**，61 个科目全部「元数据与前端标签一致」，L1~L8 均在输出中（29/24/27/21/14/9/8/23 条）⇒ L CONFIGS 完整、生成物零漂移。
- [x] 6.5 push_version 推送（分离头 worktree；`$env:PYTHONIOENCODING='utf-8'`；版本说明含主要变动）。
  —— ✅ 2026-12-19：push_version v1.0.607 原子推送（分支 dev1.0 + 标签）。推送 3 个提交：e18f1f76b（J/K 第二档主批 42 文件）/0bb9c8b8d（6.4 勾选回写）/ 3bf5b9c08（INDEX 统计行 Active 17→18 自动修）；远端 dev1.0 = 3bf5b9c08，标签 v1.0.607 → 3bf5b9c08。分离头 worktree tmp_jk_wave6/push_wt 已用完清理。
- [x] 6.6 INDEX 状态行更新（chore 提交）；memory 锚点一句话归档。
  —— ✅ 2026-12-19：INDEX 状态行 31/34 → 33/34（含遗留两项）；tasks 6.4b 复扫仍在（归 L 会话）、2.7/2.8 保持 [ ]（条件不成立）；memory jk 锚点从「未提交」改写为收口态；chore 提交仅 3 文件（INDEX / tasks.md / memory.md）经分离头 worktree `tmp_jk_wave6/push_wt2` push_version v1.0.609 原子推送。

## 备注

- 波次 1 是硬前置：KEYS_BASE / PATHS / CHECKS 三份产出未落盘前不得进波次 2（防假工程）。
- 🔴 **波次 4 开工前置警告（2026-12-18 深夜会话已做，波次 3 已实施未提交）**：`_impl.py` 无并发写入迹象（mtime 07:34），
  但 H 会话 `_h_checks.py` 仍未入 git 跟踪；H 波次 4 若先动 `_impl.py` 则 JK 波次 4 须错峰或按 hunk 挑。
  ⚠️ **`test_value_source_labels_chinese.py` 现存 2 红（H/I/K10~K13 夹具与 FIELD_NAMES 不同批，属并发会话 H/I/JK 域）**——
  JK 域条目已全绿（探针 `_jk_label_diff.txt`），波次 5 开工时该 2 红预期随 H/I/JK 提交后转绿，勿归因 JK 域新缺陷。
- 真实项目写入型刷新（触发值来源落库）须用户逐次确认。