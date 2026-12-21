# H 循环公式管理第二档收口 — 设计

> 前置阅读：`requirements.md`、体检报告 `tmp_h_formula_review/REPORT.md`（数字全部 2026-12-17 现扫）。
> 样板谱系：值来源登记 = D5 `d5_linkage_parts.row_value_records` / D6 `checklist_d6_details`；勾稽 = `d5_extra_checks` / `d6_extra_checks` / `d7_extra_checks`；门禁 = `_d1_checks` / `_d4_checks` + mixin；守卫 = `subject_guard_suite` / `meta_parity_skeleton`。

## §1 总体结构

```
backend/app/services/formula_hub/
  h{c}_value_bindings.py      # 已存在：BINDINGS/CHECK_BINDINGS/REALTIME 三表（本 spec 增删条目）
  h{c}_formula_instance.py    # 已存在：页签解析（不动）
  h1_extra_checks.py          # 新建（H1，若盘点成立）
  h2_extra_checks.py          # 新建（H2）
  h5_extra_checks.py          # 新建（H5）
  h8_extra_checks.py          # 新建（H8）
backend/data/wp_table_linkage.json  # 路径 A：给有明细表的科登记关联条目（生成/手改按现有登记格式）
backend/app/services/formula_hub/
  h_cycle_registry.py         # 新建（路径 B，若需要）：照 f_cycle_registry 样板
  checklist_h_sources.py      # 新建（路径 B，若需要）：照 checklist_f1/f2/f3_sources 样板
  linkage_hcycle.py           # 新建（路径 B，若需要）：照 linkage_fcycle 样板（refresh + on_saved 两挂钩）
backend/app/services/consistency_gate/
  _h_checks.py                # 新建：load_h_gate_inputs + build_h_check（照 _d4_checks）
  _h_gate_mixin.py            # 新建：从 _impl 借方法（照 _d1_gate_mixin）
  _impl.py                    # 只删旧 VR-H* 重叠函数体 + 挂 @guarded 薄方法
backend/app/services/formula_hub/formula_subjects.py   # SUBJECTS["H{c}"] 加 check_producer（混合文件按 hunk 挑）
backend/scripts/gen/gen_formula_meta.py                # CONFIGS 补 H1~H10 GenConfig
backend/tests/formula_management/                     # H1~H10 十守卫接 standard_suite；registry 补 H*_NO_COMPUTATION
backend/tests/fixtures/value_source_keys/h{c}.txt      # 写入方落地后现扫刷新
```

## §2 R1 值来源登记设计

> 🔴 2026-12-17 复核重写。原稿把「`balance_adj_extract` 声明的键」当 provenance 写入方是**口径错配**：
> 那是公式推送的**读侧**声明（`balance_adj.binding_for(code)` 读它们算附注主表），共享库 H 域现扫
> 只有 H1 三区块 15 键（`detailAudited` 字段），写入方是 `table_linkage._save_provenance`。
> 两路径分述如下，逐科裁决走哪条（或都不走）。

### 2.0 两路径与挂点

| 路径 | 适用 | 写入方 | 挂钩点 | 先例 |
|------|------|--------|--------|------|
| **A：明细表→审定表关联** | 该科有明细表（行落 `checklist_responses`）、审定表按分组汇总 | `table_linkage._save_provenance`（identity `wp_table_linkage:{code}`，键 `wp:{wp}:{item}:{rowId}:detailAudited` 等） | 已在链路里：`run_linkage` / `on_workpaper_saved` 按 `wp_table_linkage.json` 登记自动跑 | **H1 现状**（registry 已含 H1：H1-2 明细 → H1-1 三区块） |
| **B：派生值记录器** | 无明细表可关联、但审定表/页面有权威计算函数 | 新建 `checklist_h_sources.py`（`records` / `prune_items`）+ `h_cycle_registry.py` + `linkage_hcycle.py` | `refresh.py` 统一刷新步（照 `run_f_checklist_sources`）+ `table_linkage.on_workpaper_saved`（照 `on_f_saved`） | **F1~F3**（`f_cycle_registry` / `linkage_fcycle`） |

- 🔴 H 系现无任何 `linkage_h*.py`、`checklist_value_sources.SPECS` 无 H 键、`prune_prefixes` 无 H 分支（现扫确认）——路径 B 的三件套都是新建，不改造 D 系文件。
- 路径 B 的记录器**不进** `checklist_value_sources.SPECS`（那是 D 系检查表条目口径，H 系检查表纯文本判断表无金额行，「明确不做」已裁决）；走独立注册表避免与并发中的 D 系行数预算互踩（`checklist_value_sources.py` 现 816 行）。
- 🔴 事务纪律（D2 教训）：写入方事务内的查询若可能走 `get_active_filter` fail-open 路径，必须 `strict=True` 或保证在写入前完成，否则整事务静默回滚。
- prune 责任：路径 A 由 `table_linkage._save_provenance(prefixes)` 自清；路径 B 的 `prune_items()` 只列自己产出的前缀，**不得**把 `H1-1-cost-rows` 等 H1 现有键纳入（那是路径 A 的责任，纳入会双重清理）。

### 2.1 各科写入方口径（`balance_adj_extract` 现读 + 真库现扫，2026-12-17 核实版）

> 下表「extract 声明」列是**推送读侧口径**（`balance_adj.binding_for(code)` 读什么算附注主表），仅作「前端到底存了什么」的证据；
> 路径 A/B 实际产出的键**不必与之同名**，以各自写入方口径为准。

| 科目 | extract 声明的键（推送读侧） | 前端出处 | 真库键 | 路径裁决（初判，1.1 现扫定稿） |
|------|------------------------------|---------|--------|--------------------------------|
| H1 | `H1-1-cost-rows` / `-dep-rows` / `-impair-rows` | `useH1Adjudication` | ✅ 15 键（各 5 行，`detailAudited`） | **A 已建**，不动 |
| H2 | `H2-1-rows` / `H2-1-impair-rows` | `useH2Adjudication` | 0 | A？需查有无 CIP 明细表可关联；否则 B |
| H3 | `H3-1-cost-original-rows` / `-dep-rows` / `-impair-rows`；`H3-measurement-model` 选轨 | `useH3AdjudicationCost` / `Fair` | 0 | 成本轨先行；双轨 ⇒ 大概率 B 或不做 |
| H4 | `_H4_ORIGINAL` / `_H4_IMPAIRMENT`（一个数组分两段） | `useH4Adjudication` | 0 | B（审定表两段行清单，需读前端权威函数） |
| H5 | `H5-1-cost-rows` / `-depletion-rows` / `-impairment-rows` | `useH5Adjudication` | 0 | A？H5-2 明细表存在（`phase5_h5_02_detail` 有 39 列映射）⇒ 优先查 A |
| H6 | `H6-1-end-balance-audited`（单标量） | `useH6Adjudication._persist` | 0 | B（一个标量，记录器最简形态） |
| H7 | **`Unavailable`**：审定表前端未实现（只有取数函数、无行无写入） | `useH7AdjudicationCost`（桩） | 0 | **不做**（明确不做） |
| H8 | `H8-1-cost-audited-total` / `H8-1-net-audited`（两标量，非行清单） | `useH8Adjudication._writeTotals` | 0 | B（净值 = 原值 − 折旧 − 减值，前端有权威算式） |
| H9 | `H9-1-liability-audited` / `H9-1-net-audited`（两标量，**无行清单声明**） | `useH9Adjudication._persist` | 0 | B |
| H10 | `H10-1-adjudicated-amount`（结论列标量） | `useH10Adjudication.emitAdjudicated` | 0 | B（或不做：单值收益低，1.1 裁决） |

⚠️ 初判只是入口，**实施时逐科读该科前端 composable 的权威计算函数 + 真库 responses 形态**再定；
「A ？」= 需查该科明细表是否真的落 `checklist_responses` 且分组字段可归一（H1 的先例是 `h1CategoryClassify` 归一化器，
新科若无归一化器 ⇒ 路径 A 要连归一化器一起写，成本可能高于路径 B）。

### 2.2 绑定登记与 REALTIME 转正

- 每转正一个 id：`BINDINGS` 加 `Binding(元数据id, item, key通配, 字段, label=…, labels_source=False)`（同 H1 现有三条形态：`Binding("h1-1.adjudication-from-detail", item, f"{prefix}*", "detailAudited", …)`），从 `REALTIME` 删该 id；行级键用前缀通配（行 key 随分类配置变）。
- `tests/fixtures/value_source_keys/h{c}.txt` 在真库刷新后现扫替换占位空文件（现状：h1.txt 有 15 键，h2~h10 均为 1 字节空文件）。
- 每科登记完跑该科 parity 守卫：`binding_completeness_problems` 会因「绑定 id 仍在 REALTIME」报重叠，须同批删。

## §3 R2 勾稽伴生设计

### 3.1 候选勾稽盘点（按元数据 logic_check 条目与数据链）

每科动手前逐条读前端源码钉死两侧取数与容差（R2.2 铁律），以下为候选而非定案：

- **H1**：①审定表净值小计期末审定 ↔ TB 1601 系（科目码见 §3.3）；②原值期末 = 期初 + 增加(H1-7 类) − 减少（与旧 VR-H1-01 同口径迁移，数据源改公式中心链路）；③借贷平衡（H1-3 调整分录，同 D4-4/D7-3 先例）；④H1-14 应计提 ↔ H1-1 减值审定差额。
- **H2**：①期末审定 ↔ TB 1701 系；②在建工程转固与 H1 增加交叉（`h2-2.cross-validation-h1` 同型）；③利息资本化上限（`h2-10.exceeds-interest-ceiling`，比例类可 warn）。
- **H5**：①审定↔明细（`h5-1.adjudication-vs-detail`）；②折耗计提 ↔ 累计折耗贷方（`h5-12.depletion-reconcile`）；③减值应计提 ↔ H5-1 减值审定。
- **H8**：①审定↔明细（`h8-1.adjudication-vs-detail`）；②摊销↔审定（`h8-8.h81-dep-reconcile`）；③VR-H8-01 恒等式迁移（见 R3.3，本批保留旧检查 ⇒ 若不建同型勾稽则旧条目不退役）。
- H6/H9/H10 体量小：H6 单键审定、H10 结论列 ⇒ 只做「审定↔TB」一条或不建（数据链不足则如实不建，宁缺勿造）。
- H3：成本轨只做「审定↔TB」一条；公允轨不做。
- **H7：默认不建**——extract 现核 `Unavailable`（审定表前端未实现、无行无写入）⇒ 「审定↔TB」缺审定侧；仅 `h7-1.tb-check`（审定表↔试算表）若两侧数据实测可得才建，否则整科跳过。

### 3.2 产出形态

- 每科 `subject_checks(entries, tb_rows) -> list[dict]`，字段与 D5/D6 同构（id / left / right / diff / passed / warn=False / text）；三态：任一侧缺数 ⇒ 该条不产出。
- `entries` = 该科底稿 `checklist_responses` 现值叠加层（`{item_id: remark}`，remark 内 JSON 即前端落库行）；`tb_rows` = 推送同款 `code_note_rows`（复用 `_d4_checks.load_*` 同款装载，科目码换 H 系）。
- 登记：`formula_subjects.SUBJECTS["H{c}"].check_producer` + `CHECK_BINDINGS` 映射 + REALTIME 删对应 id。

### 3.3 科目码

TB 科目码不写死在勾稽模块。**首选直接复用** `formula_push.bindings.balance_adj.SPECS[code].account_codes`（推送侧已裁决的单一来源，含 H 系全部科目码，2026-12-17 现核）：H1=`('1601','1602','1603','1606')` / H2=`('1604',)` / H4=`('1605',)` / H5=`('1631',)` / H6=`_h6_codes()` / H7=`('1621',)` / H8·H9=`codes_for_cycle_slot(code, "gross")`（双族）。🔴 原稿「从 `wp_account_mapping.json` 现取」是绕远路且可能与推送侧口径分裂——若确需另一套（如明细子科目），必须在注释里写明与 `balance_adj` 口径的差异与理由。

## §4 R3 门禁设计

- `_h_checks.py`：`load_h_gate_inputs(db, project_id, year)` 逐科定位底稿（`WpIndex.wp_code == "H{c}"` 未删）→ 无底稿/裁剪 not_applicable；读 responses 组装 entries + tb_rows → `build_h_check(db, ...)` 逐科调 `subject_checks`，按 `H_BLOCKING_CHECK_IDS`（初版：各科「审定↔TB」金额条，实施时真库演练校准，D1 教训）分 blocking / warning。
- `_impl.py`：只加 `@_guarded("h_cycle_reconciliation")` 薄方法（~25 行/科或一科一方法，参照 D4 单方法形态）+ `run_all_checks` 挂一行；旧 `check_h_cycle_triangle_reconciliation`（833~983 行，151 行）按 R3.3 裁决：VR-H1-01/02 若 h1 勾稽建了同型 ⇒ 删对应分支（净删 ~80 行）；VR-H1-03（折旧率波动）与 VR-H8-01（H8/H9 恒等式）本批新勾稽不覆盖 ⇒ **保留**，函数头注释写明「VR-H1-01/02 已由 h1_extra_checks 承接、本函数只剩 03 与 H8-01」。
- `_gate.py` 组合类加 `HChecksMixin`；仪表盘无需改动（`CYCLES` 已含 "H"、`_infer_cycle_from_check` 有 `h_cycle` 分支与 `startswith` 前缀匹配，2026-12-17 现核）——只加一条单测钉住「H1 勾稽」中文名归 H。
- 🔴 `_impl.py` 行数：现 1965 行（2026-12-17 实测）。本 spec 目标净改动 ≤0：删 VR-H1-01/02 分支（~80 行）应足以覆盖薄方法新增（~25 行/科 × 实施科数）；若最终净增仍为正，把 `_get_wp_parsed_data` 辅助逻辑一并抽伴生，或报用户裁决抬白名单（不擅自抬）。

## §5 R4 守卫与生成器设计

- **R4.1 H1~H10 十守卫接 standard_suite**（2026-12-17 复核纠正：十个守卫现全为 3 用例态，非「H1 一科」）：
  - 先读 D4~D7 / F3~F5 已接守卫的 `SuiteData` 装配形态（`roster` / `bindings` / `formula_pin` / `no_computation` / `host_sheet_keys` / `backend_owned` 各字段），H 系逐科照装。
  - 分批：**H2~H10 先接**（0 绑定态，`pin_exempt` 与 formula_pin 按各科现有 PIN 现扫；若某科前端无 PIN 可钉 ⇒ `pin_min` 相应放宽并备注，不硬凑）；**H1 最后接**（有 BINDINGS，需骨架补反向断言，见下）。
  - 骨架缺口：`binding_completeness_problems` 现只做「每条元数据被覆盖」单向断言；按 rollout 复盘 P1-③ 补「键清单非空 ⇒ BINDINGS∪CHECK∪REALTIME 覆盖全部 id 且互斥」共用判据（任务 1.3 先查是否已被并发会话落地）。
- **R4.2 registry**：`subject_guard_registry.py` 补 `H1_NO_COMPUTATION` ~ `H10_NO_COMPUTATION`（从各守卫页签清单减元数据覆盖 sheets 现算 → 理由；不拍脑袋）。
- **R4.3 CONFIGS**：逐科加 GenConfig（扫描范围 = 该科 composables + 宿主目录、页签清单文件、合法 @expand、输出 `formula_meta/h{c}.json`）。先 `gen --check` 全绿基线（当前生成物已与前端一致），再清 source 残留开发措辞（改前端 `@source` 文字 → `gen --write` → diff 只含 source 变化；2026-12-17 宽判据现扫 **40 条**，探针 `tmp_h_spec_review/count_source_module_names.py`）。逐科核对，某科标签结构不适配就跳过该科并在 tasks 备注（不硬凑）。⚠️ 残留分两类：`useXxx` 模块名与 `pullFromXxx` / `blockTotals` 等函数名——按骨架 `source_identifier_problems` 判据识别，勿只 grep `use`。
- **R4.4 棘轮**：先查 rollout 复盘 P0-① 是否已被并发会话落地（动手前 `git log --oneline -5 -- backend/tests/formula_management`）；未落地则本 spec 建 H 系子集守卫：`formula_meta/h*.json` id 集 ↔ `SUBJECTS` H 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 串含 H1~H10，三方双向断言 + 变异打红。

## §6 验证设计

1. 单元：勾稽伴生逐条测试（产出/三态/容差边界）+ 变异反证（改容差、改方向、改锚点必须红）。
2. 守卫：H 系 parity 10 科 + registry + labels_chinese + gen --check + 棘轮（如建）。
3. 回归差集：`formula_hub` + `formula_management` 全量对 HEAD 基线（分离头 worktree），按失败集合差集；已知环境红（隔离库 pg_only ~50 条）不计。
4. 真库：【测试】安徽 64a7549f 统一刷新（`link_workpapers` + `push_formulas` 步）→ 现扫 H 系新值键数与 `formula_push_run.detail.checks` 勾稽产出；演练在回滚事务内做写后核验（如需）。
5. 浏览器：无头脚本（`.kiro/specs/consol-note-mapping-workbench/evidence/wb_e2e.mjs` 样板）只读打开【测试】安徽 H1/H8 公式中心，核对带值与勾稽显示、0 console error。
6. 真实项目只读核查：重药安徽 0ec33ac9 H 系值键/responses 现扫，产出 `REAL_PROJECT_READCHECK.md`（只读，不刷新）。

## §7 提交与撞车纪律

- 混合文件：`formula_subjects.py`（并发 D5/D7 hunk）、可能 `meta_parity_skeleton.py`（补反向断言时）；🔴 `checklist_value_sources.py` **预期不改**（路径 B 走独立注册表，见 §2.0）——若实施中真改了它，按 hunk 挑（该文件现 816 行、行数门 800 已被突破，别再往里塞 H 系代码）。
- `wp_table_linkage.json`（路径 A 若扩科）是**数据文件**、生成器管理 ⇒ 改前先查有无 gen 脚本（`backend/scripts/gen/` 下搜 `wp_table_linkage`），有则改生成源、无则手改并跑 `table_linkage.load_registry()` 守卫。
- 工作区当前 44 脏文件；提交只挑本 spec 文件；`git add` 大清单后核对 `git diff --cached --numstat | Measure` 计数（PowerShell 循环 add 静默漏文件教训）。
- 推送经分离头 worktree + `push_version.py`（主工作树脏时 pre-push 拒推）；INDEX 统计行 Active +1 需单独 chore 提交。
- 前端 JSDoc `@source` 文字改动不触发组件逻辑变化，但改后须重建离屏产物（`tools/headless-disclosure`，按 D1 铁律）——若本 spec 动了前端标签文件则列入任务。

## §8 已定死项（防实施会话重复论证）

| 项 | 裁定 | 依据 |
|----|------|------|
| H 系勾稽不进 `_d_cycle_checks` | 独立伴生 `_h_checks` | 用户拍板的合批范围是 D 循环；避免与并发波次 4 撞 `_impl.py` |
| 展开插件 / checklist 层判断项 | 不做 | H 系无展开维度、检查表纯文本判断（§明确不做） |
| 公允价值模式轨 | 不做（第二批候选） | 双轨键口径分裂，先成本轨 |
| **H7 值来源与勾稽** | **不做** | extract `Unavailable`：审定表前端未实现（无行无写入），25 条 REALTIME 是正确现状 |
| 旧 VR-H* 门禁 | VR-H1-01/02 重叠退役；VR-H1-03 + VR-H8-01 保留注明 | D4 僵尸退役先例；后两条本批无同型新勾稽 |
| 零值确认 | 不做 | 等业务反馈（D5 同款） |
| blocking 白名单初版 | 只放「审定↔TB」金额条 | D1 真库演练教训 |
| **仪表盘归集** | **不改代码** | `CYCLES` 已含 "H"、`_infer_cycle_from_check` 已有 `h_cycle` 与前缀匹配（现核），只加单测钉住 |
| **科目码来源** | 复用 `balance_adj.SPECS[code].account_codes` | 推送侧已裁决的单一来源，避免与推送口径分裂 |
| **standard_suite 接入范围** | H1~H10 十科全接（非 H1 一科） | 现扫：十守卫全为 3 用例态、全仓 75 个接了 suite 的守卫无一个 h 系 |