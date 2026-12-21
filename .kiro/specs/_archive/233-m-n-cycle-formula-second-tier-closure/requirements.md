# M/N 循环公式管理第二档收口 — 需求

> 2026-12-18 立项。用户指令：「你分析下程序中的公式管理功能，特别是 D1 及 D 循环的，你参照这个继续分析 M\N 循环的公式管理，还有哪些要优化改进的地方，生成三件套」。
> 体检报告（全部现扫实测数字）见 `tmp_mn_formula_review/FINDINGS.md`；探针 `tmp_mn_formula_review/scan_bindings.py`。

## 背景

M 循环（M1 应付股利 / M2 实收资本 / M3 库存股 / M4 资本公积 / M5 盈余公积 / M6 未分配利润 / M7 专项储备 / M8 一般风险准备 / M9 其他权益工具 / M10 …）与 N 循环（N1 递延所得税资产 / N2 应交税费 / N3 递延所得税负债 / N4 税金及附加 / N5 所得税费用）已随 `formula-center-subject-rollout` 批 7 接入公式中心第一档：274 条元数据（M 系 165 / N 系 109；计算 155 / 取数 55 / logic_check 64，🔴 2026-12-18 复盘现扫磁盘 `formula_meta/{m,n}*.json` 权威口径，FINDINGS.md 与本文旧稿的 284 及逐类分解有误、append-only 不回改）、15 个 parity 守卫、页签解析（`m{n}_formula_instance.resolve_*`）、`FORMULA_INSTANCE_SUBJECTS` 含 15 科。

第一档质量本身合格（无假绿）：元数据齐、id 完备、实例服务与开关都在。差距**全在第二档**——值来源写入方、结构化勾稽、门禁接入、守卫深度、生成器覆盖，五处同时为零或半截。

与 D 循环的关键结构差异（决定本 spec 的路线）：

| 维度 | D 循环（D1~D7） | M/N 循环 |
|---|---|---|
| 推送 binding 族 | `tier_a`（D1）/ `balance_adj`（审定表族） | **`note_direct`（附注直推族）**，N3 例外走 `bindings/n3.py`（conclusion 列） |
| 值来源写入方 | `table_linkage` / `linkage_d*` / `checklist_*_sources` | **完全没有**（后端不落任何 M/N 值） |
| 勾稽出口 | `tier_a.entry_checks` / `balance_adj.entry_checks` | `note_direct.entry_checks` **已存在**（F 系先例），只差登记 `check_producer` |
| 门禁旧账 | D4 旧 VR 已退役 | 旧 VR-M/N 三角勾稽 4 条**并存不退役**（同 F 先例） |

⇒ M/N 的勾稽接线成本远低于 I/H（通道现成）；值来源是唯一需要从零建的部分。

## 数据链现况（决定 R1/R2 范围的关键事实，全部 2026-12-18 现扫）

1. **值来源库零记录**：`formula_value_provenance`（domain='wp' 8850 键）M 系 0 键、N 系 0 键；`checklist_value_sources.SPECS` / `prune_prefixes` 无 M/N 分支；15 科 `BINDINGS=0`、`CHECK_BINDINGS=0`、`REALTIME=274`。
2. **但 `checklist_responses` 有真实数据**（推送锚点由 note_direct 族写入）：
   - 有真值：M2 / M4 / M5 / M6 / M9 / N1 / N2 / N4 / N5 的 `*-1-tb-amount`；M5 另有 `total-audited` / `statutory-subtotal` / `discretionary-subtotal`；N3 有 `N3-1-end-balance-total`（conclusion 列，4 项目）。
   - 全 0：M1 / M3 / M7 / M8 / M10 的 `*-1-tb-amount`（6/2/3/2/3 个项目皆 `'0'`）⇒ 勾稽三态不产出，属数据现状不是缺陷。
   - M6  richest：34 条 —— `M6-1-total-audited` / `M6-1-total-endBalance` / `M6-1-m6-adj-tb-4104-{audited,endBalance,category,name}` / `M6-1-m6-adj-tb-pl-*` / `M6-M6-2-retained-end` + `M6-2-row-{1..14}-data`（14 行 JSON）。
   - N1 独有：`N1-disclosure-{soe,listed}-{unoffset,netoffset,lossexpiry,unrecognized,offsetdetail,offset-mode,synced-tables}`（`unoffset` 约 1KB JSON）⇒ 抵销明细类勾稽的数据侧存在。
   - 空数组：`N1-3-entries` / `N2-3-entries` / `N3-3-entries` / `N5-3-entries` 均 `'[]'` ⇒ 分录类勾稽不产出（宁缺勿造）。
3. **生成器不覆盖**：`gen_formula_meta.CONFIGS` 只有 D1~D7 / E1 / F1~F5 / G1~G14，**无任何 M/N 键** ⇒ 274 条元数据的前端标签漂移无人守卫（rollout 批 7 已知债）。
4. **守卫浅**：15 个 parity 守卫全为 3 用例态（页签清单 / 回环 / 无绑定），文件头自述「不接 standard_suite」。
5. **仪表盘无需改码**：`CYCLES` 已含 M/N，`_infer_cycle_from_check` 有 `x_cycle` 模式分支。
6. **行数红线**：`checklist_value_sources.py` 现 839 行 / 上限 800（超限来自并发 h-cycle 未提交块）⇒ M/N 记录器**必须**走伴生模块；`consistency_gate/_impl.py` 现 2099 行 / 软限 2000 ⇒ 新逻辑全部进伴生文件，`_impl.py` 只加薄方法。

## 需求

### R1 值来源写入方（从零建，范围以「真库有消费价值的键」为限）

- R1.1 建 M/N 值来源三件套（照 `checklist_i_sources` / `i_cycle_registry` / `linkage_i` 先例）：伴生记录器 `checklist_mn_sources.py`（**不进 `checklist_value_sources.py`**，839 行已超限）+ 注册表 `mn_cycle_registry.py` + `linkage_mn.py`；挂 `refresh._link_step` 与 `table_linkage.on_workpaper_saved`；`checklist_value_sources.records` / `prune_prefixes` 只加**一行 M/N 分支**转发到 registry（不内联逻辑）。
- R1.2 记录键范围限「审定锚点标量」：各科 `*-1-tb-amount` 及 M5 三个小计/合计、M6 审定/期末两合计与 `m6-adj-tb-*` 两组、N3 `end-balance-total`。**行清单类不建**（`N*-entries` 全 `'[]'`、`M6-2-row-*-data` 属推送写入非前端录入 ⇒ 恒空跑，H7 先例）。
- R1.3 三态纪律：值缺失/空白/脏数据一律不记（`read_number` 判定，同 `checklist_i_sources`）；**0 值是否记录须显式裁决**（M1/M3/M7/M8/M10 全 0——记 0 会产出「值为 0 的绑定」但无信息量，倾向不记 0 并在 design 写明，实施时按「页面语义上 0 与未录入是否可区分」定）。
- R1.4 写入方与绑定登记**必须同批**：绑定读的是 `formula_value_provenance`（`wp:{wp_id}:` 前缀），锚点值只在 `checklist_responses` ⇒ 分两批做的话绑定永远落空（i-cycle 波次 2 实踩教训）。
- R1.5 `value_source_field_names` 补字段中文名（🔴 先 grep 同键防字典字面量重复键覆盖，D4 教训）+ `value_source_keys` 夹具 `m{c}.txt` / `n{c}.txt` 现扫刷新。

### R2 结构化勾稽（check_producer）

- R2.1 建勾稽伴生 `m_extra_checks.py` 与 `n_extra_checks.py`（两循环各一模块，照 `i_extra_checks` 单模块多科先例；M 十科 / N 五科体量不足以再拆）。每科一个 `m{c}_subject_checks(entries, tb_rows)` / `n{c}_subject_checks(...)` 入口，纯函数、三态不产出（缺任一侧 ⇒ 返回 `None` 不塞 0）。
- R2.2 候选口径**逐条以前端 JSDoc 已钉的实现为准**（不新造口径），首批候选（详见 design §3）：M6 三条（`writeback-tb` / `adjudication-vs-detail` / `writeback` 借贷平衡）、M2 一条（期末=期初+增资−减资，与旧 VR-M2-01 同口径但走 responses）、N2 两条（行级校验 `n2-1.diff` 0.01 / 账面 vs 申报 `n2-2.diff`）、N5 两条（`n5-8.n1-diff` / `n5-8.n3-diff`，0.01）、N1 一条（审定 ↔ 明细，数据侧待波次 1 核实）。跨科条目（`m6-4.surplus-vs-m5` / `dividend-vs-m1`）须核两侧是否同源可算，否则留 REALTIME。
- R2.3 登记：`formula_subjects.SUBJECTS["M{c}"/"N{c}"].check_producer`（🔴 混合文件按 hunk 挑，`formula_subjects.py` 有 f/h/i 并发内容）+ `m{n}_value_bindings.CHECK_BINDINGS` + 从 `REALTIME` 删已转正 id。
- R2.4 N3 例外处置：`bindings/n3.py` 是 `note_direct` 同形的独立 binding，实施时须核它是否继承 `entry_checks`；没有 ⇒ 要么在 `n3.py` 补出口（同语义薄壳），要么 N3 勾稽留 REALTIME 并在文件头写明原因（不硬塞）。
- R2.5 科目码复用 `formula_push.bindings.note_direct` 的口径单一来源（`_single_source_codes` / `wp_account_mapping`，M8 一般风险准备与 M3~M10 曾有映射错位史——现取数已走单一来源，勾稽侧照抄同一来源，**不另抄一份映射表**）。

### R3 一致性门禁接入与旧检查裁决

- R3.1 照 `_i_checks` / `_h_checks` 样板建 `_m_checks.py` + `_n_checks.py`（或合并 `_mn_checks.py`，design §4 裁决）+ mixin；`_impl.py` 只加 `@_guarded` 薄方法 + `run_all_checks` 各挂一行；`_branches.py` 加 `m_cycle_reconciliation.*` / `n_cycle_reconciliation.*` 分支。
- R3.2 **旧 VR-M6-01 / VR-M2-01 / VR-N2-01 / VR-N5-01 并存不退役**（F 先例），但须逐条比对口径：新勾稽与旧规则同口径者在新条目备注「与旧 VR-* 同口径」，口径不同者写明差异（避免两套数字打架时无人能解释）。
- R3.3 blocking 白名单**初版只放两侧真库都有数据且金额型**的条目（候选：M6 `writeback-tb`、N2 `n2-1.diff`），其余 warning；真库演练（回滚事务）后再调——D1 教训：warn 判据拦不到东西 ⇒ blocking 必须靠金额型白名单。
- R3.4 仪表盘只加单测（钉「M6 …勾稽」中文名归 M、「N2 …勾稽」归 N），不改码。
- R3.5 🔴 前置：`_impl.py` 与 D/F/H/I 门禁波次共用 ⇒ 实施前查 `git log -- _impl.py` 与 mtime，未收口则本波次挂起报告用户（i-cycle 波次 4 同款纪律）。

### R4 守卫与生成器补债

- R4.1 `gen_formula_meta.CONFIGS` 补 M1~M10 / N1~N5 十五科 GenConfig（页签标签表文件与变量名逐个现核，代号后接 `[A-Za-z]` 防 M1 吃到 M10，同 G1 先例），使 `--check` 覆盖 274 条；补进 `test_formula_meta_gen_config.py` 的期望清单。
- R4.2 15 科 parity 守卫接 `standard_suite`（照 D4~D7/F3~F5 装配；`pin_min` 按各科现有 PIN 现扫取值并备注，不硬凑）。分批：先 0 绑定态的 13 科，R1 落地后再接 M5/M6 等有新绑定的科。
- R4.3 棘轮守卫 M/N 子集：`formula_meta/{m,n}*.json` id 集 ↔ `SUBJECTS` M/N 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 串三方双向一致 + 变异打红（删 `SUBJECTS["M6"]` 或从串里抠掉 N3 ⇒ 守卫红）。**2026-12-18 复盘预裁决**：骨架四判据（`binding_completeness_problems` / `realtime_reason_problems` / `no_computation_tool_symbols` / `source_identifier_problems`）已在库可复用；三元棘轮现扫 `test_formula_meta_subject_ratchet.py`（52 行）**不覆盖 M/N** ⇒ 直接扩该守卫科目清单至 15 科 + 变异打红，不做「已落则复用」悬置判断。
- R4.4 `source_identifier_problems` 现跑 M/N 十五科，若有开发措辞残留（模块名 / spec 编号 / 函数名）一并清理并改前端 `@source` 标签（改前端则须重建离屏产物 `tools/headless-disclosure`）。

### R5 验证与实测

- R5.1 回归差集：formula_hub + formula_management 全量对 HEAD 基线（分离头 worktree），失败集合差集，**新增红才修**；并发会话产物引起的红记录归属不计。
- R5.2 变异反证：勾稽伴生改容差/方向/锚点键名必须打红对应守卫；`-p no:cacheprovider`（cross-wp 教训）。
- R5.3 真库演练：回滚事务里跑勾稽产出与值来源写入（写后核验、rollback 零痕迹），证据落 `tmp_mn_formula_review/`。
- R5.4 浏览器实测：【测试】安徽公式中心 M/N 各页签对话框（改动后必实测，`getDiagnostics` 过 ≠ 运行时无错）；用独立无头脚本（多会话共用 MCP 浏览器不可靠）。
- R5.5 真实项目只读核查：重药安徽 0ec33ac9 的 M/N 系现扫 → `REAL_PROJECT_READCHECK.md`（**只读，不授权写入**）。

## 明确不做

- **行清单类值来源记录器**：`N*-entries` 全 `'[]'`、`M6-2-row-*-data` 由推送写入而非前端录入 ⇒ 建记录器是假工程（H7 / i-cycle R1.1 先例）。推翻条件 = 波次 1 现扫发现任一真实项目有前端落库行。
- **N1/N2/N3/N5 的 `*-entries` 分录类勾稽**：数据侧为空，不做「造数据」；留 REALTIME 并注明。
- **旧 VR-M/N 四条退役**：并存（F 先例），退役须另立裁决。
- **M8 一般风险准备**：无标准科目（`note_direct.py` 明写「各项目科目表都没有该科目」）⇒ 涉及 TB 侧的勾稽与绑定默认不建，核不出科目码如实砍。
- **前端计算逻辑改动**：本 spec 只读消费前端已钉口径，不改 `useM*FormulaEngine.ts` / `useN*FormulaEngine.ts` 的算法。
- **`checklist_value_sources.py` / `_impl.py` 拆分**：两处都超行数限，但拆分属独立重构（h-cycle / D-cycle 各自的债），本 spec 只保证「新增逻辑不进这两个文件」。
- **D 循环 / F / G / H / I 的任何文件**：并发会话在改，本 spec 只在 `formula_subjects.py` / `checklist_value_sources.py` 等混合文件里按 hunk 挑自己的片段。