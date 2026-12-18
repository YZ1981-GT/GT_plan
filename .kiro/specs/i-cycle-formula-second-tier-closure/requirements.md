# I 循环公式管理第二档收口 — 需求

> 2026-12-17 立项。用户指令：「分析下平台的公式管理功能，特别是 D1 的公式管理，参照 D1 分析下 I 循环的所有底稿，还有哪些进一步优化改进的地方，生成三件套，之后复盘下，有问题及时修改三件套，无误后开干」。
> 体检报告（全部现扫实测数字，两轮深扫）见 `tmp_i_formula_review/FINDINGS.md`；波次 1 输入基料 `tmp_i_formula_review/KEYS_BASE.md`。

## 背景

I 循环（I1 无形资产 / I2 开发支出 / I3 商誉 / I4 长期待摊费用 / I5 其他非流动资产 / I6 研发费用）已随 `formula-center-subject-rollout` 批 5 接入公式中心第一档：194 条元数据（59/41/33/23/16/22）、6 个 parity 守卫、页签解析（`i{c}_formula_instance.resolve_*`）、`FORMULA_INSTANCE_SUBJECTS` 开关含 I1~I6（`app/core/config.py`，rollout 批 9 已修 82 科）。

对照 D1 标杆（值绑定 127 / 勾稽 20 / REALTIME 6 / 门禁已接 15 条）与 D2~D7、E1 已收口的第二档，I 循环现状（2026-12-17 现扫）：

- **带值覆盖 0/194**：六科 BINDINGS 全空、共享库 `formula_value_provenance` I 系 **0 键**；全部元数据 100% REALTIME（理由已平实中文，无 D2 型开发备注）。
- **勾稽 0 条**：六科均无 `check_producer`、无勾稽伴生模块、CHECK_BINDINGS 全空。
- **门禁旧体系并行**：`consistency_gate._impl.check_i_cycle_triangle_reconciliation`（L986~1100，VR-I1-01 / VR-I3-01 / VR-I6-01 三条 blocking）读体系 A `parsed_data` 硬编码键（`intangible_asset_closing` / `goodwill_closing` / `rd_expense_total` 等 11 键，取 I1/I2/I3/I6 四底稿），与公式中心 `i{c}-1.*` 条目不连。
- **守卫债面**：I1~I6 六个 parity 守卫全部 3 用例态（页签清单 / 回环 / 无绑定），**全部未接** `standard_suite`；`subject_guard_registry` 无任何 `I*_NO_COMPUTATION`（各守卫就地空表 `{}`）。
- **生成器盲区**：I1~I6 **不在** `gen_formula_meta.CONFIGS`（止于 G14）⇒ `i{c}.json` 无 `--check` 防漂移。
- **source 残留**：骨架真判据 `source_identifier_problems` 现跑 I1~I6 全部 **0 problems**（与 H 的 40 条不同，本 spec 无 source 清理任务）。

## 数据链现况（决定 R1/R2 范围的关键事实）

真库（共享库 PG，8 项目口径）`checklist_responses` I 系扫描（`tmp_i_formula_review/ALL_I_ROWS.txt` / `I_DB_KEYS_FULL.txt`）：

- **锚点标量键已有数据**：`I1-1-tb-cost/amort/impair`（8 项目）、`I1-1-audited-net/receivable`（4 项目）、`I2-1-tb-amount`（5）、`I3-1-tb-amount`（6）、`I4-1-tb-amount`（8）、`I5-1-tb-amount`（3）、`I6-1-tb-amount`（8）；派生审定合计 `I{c}-1-audited-*` 各 3~4 项目；I6 另有 `I6-adj-audited-total` / `I6-adj-capitalized-i2` / `I6-adj-expected-total`（各 1 项目）。
- **审定行清单全库 0 行**：`I1-adj-cost/amort/impair-rows` 仅【测试】安徽 64a7549f 各 1 条（11 行仅 1 行非零）；`I2-1-rows` / `I3-adj-rows` / `I4-adj-rows` / `I5-adj-rows` / `I6-1-rows` **全库 0 行**。
- **明细行几乎全空**：`I1-2-rows` 0 行；`I5-2-rows` 1 行（1 项目）；`I6-2-detail-rows` 2 行（1 项目，字段 `aje/category/id/months`）；其余明细/调整行键全 0。
- **I1 关联登记已就绪但无源数据**：`wp_table_linkage.json` 已含 I1 条目（detail=`I1-2-rows` + 三 blocks `I1-adj-cost/amort/impair-rows` + adjustment_push 1701/1702/1703），但 I1-2-rows 全库 0 行 ⇒ 链路缺触发源，非缺登记。
- 前端审定行模型字段齐全（逐科已读源码：`i2AdjudicationModel` / `i3AdjudicationModel`（键候选含 legacy `I3-1-adj-rows`）/ `i4AdjudicationModel` / `i5AdjudicationModel` / `useI6Adjudication`），前端没存 ≠ 模型不存在——键名口径已钉死可做「审定↔TB」读侧。

## 需求

### R1 值来源登记（带值覆盖转正，范围刻意收窄）

- R1.1 **行清单类记录器不做**（宁缺勿造，H7 先例）：`I2-1-rows` / `I3-adj-rows` / `I4-adj-rows` / `I5-adj-rows` / `I6-1-rows` 真库全 0 行、前端无持久化写入事件证据（审定行仅内存模型，保存走 `*-rows` 键的写入路径未被任何项目触发过）⇒ 建 `checklist_i_sources` 记录器 = 恒空跑。**除非波次 1.1 实施时发现任一行清单键在真实项目有落库**（推翻 0 行结论），否则整类跳过并在 tasks 备注。
- R1.2 **锚点标量绑定登记**（本 spec 的值来源主体）：对真库已有数据的锚点键逐键核对 remark 数值形态（`I1-1-tb-cost` 形如 `"4900426.62"` 字符串数值、`I1-adj-cost-rows` 形如 JSON 行清单）后，在 `i{c}_value_bindings.BINDINGS` 登记 Binding、对应 id 从 REALTIME 删除。候选（数据已在库、绑定即可亮值）：I1 的 `i1-1.tb-check-1701/1702/1703`（锚 `I1-1-tb-cost/amort/impair`）；I2~I6 的 `i{c}-1.tb-check`（锚 `I{c}-1-tb-amount`）。🔴 **I5 例外**：无标准科目 ⇒ 推送规则侧没有 I5 的 tb-amount source（`I5-1-tb-amount` 是旧存量数据，非现行推送产出）——I5 绑定候选单独裁决或直接不登（宁缺勿造）。逐键裁决在波次 2.1，**键形态不符（空串/非数值/JSON 行）不登记**；审定合计类（`i1-1.audited-amount` 等）是计算类条目、前端公式现算，绑它会让公式中心显示推送值而非页面算式——拿不准就留 REALTIME。
- R1.3 `value_source_field_names` 补新字段中文名（🔴 先 grep 同键防重复键覆盖，D4 教训）+ `test_value_source_labels_chinese` 守卫同步；夹具 `tests/fixtures/value_source_keys/i{c}.txt` 现扫刷新（从空文件改为实键清单，或维持空 + 备注——以真库现扫为准，不预写）。
- R1.4 I1 路径 A（`wp_table_linkage` 登记）**不动**：登记已存在，缺的是明细数据源；真实项目录入 I1-2 明细后链路自然产出 `detailAudited` 键。本 spec 不为触发它做任何事（不做「造数据」）。

### R2 结构化勾稽（check_producer）

- R2.1 为六科建勾稽伴生模块 `i_extra_checks.py`（单模块管六科，照 `d6_extra_checks` / `d7_extra_checks` 先例；六科体量小不拆六文件）。候选类型限「两侧数据都在后端可算或语义成立的三态不产出」：
  - **审定合计 ↔ TB 科目**（六科全建）：读侧 = responses 锚点键（`I{c}-1-tb-amount` / `I1-1-tb-*` 三科目），TB 侧 = 推送同款 `code_note_rows`（科目码复用 `balance_adj.SPECS[code].account_codes`——I1=`('1701','1702','1703')` 系 / I2=`('1704',)` / I3=`('1711',)` / I4=`('1801',)` / I5 无标准科目（`has_account=False`，跳过或用报表行码裁决）/ I6=`('6604',)` 本期发生额——**不从 `wp_account_mapping` 另抄**）。三态：锚点键缺失 ⇒ 不产出。
  - **借贷平衡**（I1-3/I2-3/I3-3/I4-3/I5-3/I6-3）：AJE/RJE 行清单键真库 0 行 ⇒ 建了现状恒「三态不产出」，数据链语义成立（录入后即生效）。逐科裁决在波次 1.2：倾向建（照 D3-4 分拆行先例），但**不产出是预期行为**，测试用例须覆盖三态而非编数据硬凑通过。
  - **交叉验证 / 三角勾稽**：需审定行清单（0 行）⇒ 同上裁决。
- R2.2 口径钉死铁律：每条勾稽动手前逐条读前端源码核实两侧取数与容差（`tmp_i_formula_review/CHECKS_FINAL.md` 为波次 3 唯一口径来源）；容差逐条不同不抽单一常量。
- R2.3 登记：`formula_subjects.SUBJECTS["I{c}"].check_producer`（🔴 混合文件按 hunk 挑）+ `i{c}_value_bindings.CHECK_BINDINGS` + REALTIME 删转正 id。I5 无标准科目 ⇒ 「审定↔TB」条目留审（波次 1.2 用 `codes_for_cycle_slot` / 报表行码核实后裁决，核不出如实砍）。

### R3 一致性门禁接入与旧检查裁决

- R3.1 照 `_d1_checks` / `_d4_checks` 样板建 `_i_checks.py` + `_i_gate_mixin.py`（**独立文件，不碰 `_d_cycle_checks.py` / `_f_cycle_checks.py` / `_h_checks.py`**）；`_impl.py` 只加 `@_guarded` 薄方法 + `run_all_checks` 挂一行（照 E1 先例 +33 行形态）；`_branches.py` 加 `i_cycle_reconciliation.*` 分支。
- R3.2 blocking 白名单初版只放「审定↔TB」金额条（D1 教训：须真库演练校准；演练写操作在回滚事务内）。
- R3.3 旧 VR-I1-01 / VR-I3-01 / VR-I6-01（`_impl.py` L986~1100，约 114 行）裁决：公式中心勾稽若建了同型口径（审定↔TB / 三角恒等式）⇒ 对应 VR 退役（照 D4 先例）；没建同型的保留并在函数头注明「待 i_extra_checks 承接」。🔴 `_impl.py` HEAD 即 2048 行超 2000 软限：**本 spec 净增必须 ≤0**——退役删函数体应足以覆盖薄方法；若净增为正，报用户裁决，不擅自抬白名单。🔴 波次排最后：等 D-cycle（`_d_cycle_checks.py`）/ F（`_f_cycle_checks.py`）/ H（`_h_checks.py`）三个并发 spec 的门禁波次收口后再动 `_impl.py`。
- R3.4 仪表盘无需改码（`_infer_cycle_from_check` 已有 `i_cycle` 分支，`CYCLES` 已含 "I"，同 H 现核结论）——只加一条单测钉住「I1 …勾稽」中文名归 I。

### R4 守卫与生成器补债

- R4.1 **I1~I6 六科 parity 守卫全接 `standard_suite`**（现全 3 用例态；全仓 75 个接了 suite 的守卫无一个 i 系）。分批：I2~I6（0 绑定态）先接，I1 最后接（有 BINDINGS）；`pin_min` 按各科现有 PIN 现扫放宽并备注，不硬凑。
- R4.2 `subject_guard_registry` 补 `I1_NO_COMPUTATION` ~ `I6_NO_COMPUTATION`（各科页签清单减元数据覆盖现算；程序表 I1A~I6A 预计是主项）。🔴 该文件正被 G/H 并发会话同文件补 `G*_NO_COMPUTATION` / `H*_NO_COMPUTATION`（23:35 仍在写）——提交按 hunk 挑。
- R4.3 `gen_formula_meta.CONFIGS` 补 I1~I6（页签清单文件 `i{c}FormulaSheets.ts`、map 名 `I{c}_FORMULA_SHEET_MAP`、宿主 `GtI{c}*.vue`、`expands=()`），`--check` 全绿基线；🔴 与 H spec 波次 5.4 同文件撞车，错峰或按 hunk 挑。
- R4.4 棘轮守卫（H spec 波次 1.3 已核实：三元棘轮与骨架反向断言**均未落地**）——本 spec 做 **I 系子集**：`formula_meta/i*.json` id 集 ↔ `SUBJECTS` I 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 串含 I1~I6 三方双向断言 + 变异打红；骨架反向断言（键非空 ⇒ BINDINGS∪CHECK∪REALTIME=全部 id 且互斥）等 H/I 谁先做谁补共用判据（写在本 spec 波次 5 任务备注，动手前重查）。

### R5 验证与实测

- R5.1 回归差集：formula_hub + formula_management 全量对 HEAD 基线（分离头 worktree），失败集合差集，新增红才修；并发会话产物引起的红不计（记录归属）。
- R5.2 真库实测：【测试】安徽统一刷新（`link_workpapers` + `push_formulas`）后现扫 I 系值键与 `formula_push_run.detail.checks` 勾稽产出。
- R5.3 浏览器实测：无头脚本（`wb_e2e.mjs` 样板）只读打开【测试】安徽 I1 公式中心，带值 + 勾稽显示 + 0 console error；证据落 `tmp_i_formula_review/EVIDENCE.md`。
- R5.4 变异反证：勾稽伴生改容差/方向/锚点必须打红对应守卫（照 D6/D7 样板）；`-p no:cacheprovider`（cross-wp 教训）。

## 明确不做

- **行清单类值来源记录器**（`checklist_i_sources` / `i_cycle_registry` / `linkage_i` 三件套）：I2~I6 审定行清单真库 0 行、I1 三区块行仅 1 项目 1 行非零 ⇒ 记录器恒空跑（R1.1；推翻条件=真实项目有落库）。
- **I1 路径 A 扩科/改登记**：`wp_table_linkage.json` I1 条目已就绪，缺源数据不缺登记；不为触发它造数据。
- 展开（`@expand`）与 facts_loader：I 系无票据种类/账龄类展开维度（`expands=()`），科目性质差异非缺口。
- checklist 检查表值来源：I1-4/5/6/7/8 等检查表为纯文本判断/比例登记表（`i1-5.summary` 类有数值但系前端派生），照 D3「录入表留 REALTIME」先例不动。
- source 残留清理：骨架判据现跑 0 problems（上会话 §5.3 宽判据 4 条已证伪为合规末尾括号组），无任务。
- 零值确认：等业务反馈（D5 同款搁置）。
- 前端 Vue/composable 逻辑改动：本 spec 全部后端 + 守卫 + 可能的前端 JSDoc `@source` 文字（若 gen --check 基线即绿则前端零改动）。
- D2~D7 / E1 / F / G / H 域的任何收口项（各自 spec 范围）。
