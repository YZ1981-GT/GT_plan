# H 循环公式管理第二档收口 — 需求

> 2026-12-17 立项。用户指令：「分析下平台的公式管理功能，特别是 D1 的，参照 D1 分析修改 H 循环的所有底稿，还有哪些改进建议，生成修改三件套」。
> 体检报告（全部现扫实测数字）见 `tmp_h_formula_review/REPORT.md`。

## 背景

H 循环（H1 固定资产 / H2 在建工程 / H3 投资性房地产 / H4 工程物资 / H5 油气资产 / H6 固定资产清理 / H7 生产性生物资产 / H8 使用权资产 / H9 租赁负债 / H10 资产处置收益）已随 `formula-center-subject-rollout` 批 4 接入公式中心第一档：468 条元数据、10 个 parity 守卫、页签解析、`FORMULA_INSTANCE_SUBJECTS` 开关。

对照 D1 标杆（值绑定 127 / 勾稽 20 / REALTIME 6 / 门禁已接）与 D2~D7、E1 已收口的第二档，H 循环现状：

- **带值覆盖 3/468**：只有 H1 三条绑定（审定表三区块逐行明细审定数，15 个值来源键，1 个测试项目）；H2~H10 全部 REALTIME、共享库 0 键。
- **勾稽 0 条**：10 科均无 `check_producer`、无 `h{c}_extra_checks` 伴生、CHECK_BINDINGS 全空（D 循环 D1~D7 + E1 全部已有）。
- **门禁旧体系并行**：`consistency_gate` 里的 VR-H1-01/02/03 + VR-H8-01 读体系 A `parsed_data` 硬编码键（D4 已裁决此类僵尸退役、公式中心勾稽为唯一产出方），H 系未裁决。
- **写入方缺登记不缺数据（🔴 2026-12-17 复核纠正，原判断错配）**：`formula_push.bindings.balance_adj_extract` 逐科声明的键（`H2-1-rows` / `H8-1-cost-audited-total` / `H9-1-liability-audited` …）是**公式推送的读侧口径**——`balance_adj.binding_for(code)` 读它们来算附注主表，**不是** `formula_value_provenance` 的写入方。真正的写入方现状：共享库现扫 H 域只有 **15 键**（`H1-1-cost-rows` / `-dep-rows` / `-impair-rows` 各 5 行、字段全 `detailAudited`），由 `formula_hub.table_linkage._save_provenance` 产出（`backend/data/wp_table_linkage.json` 已登记 H1，identity `wp_table_linkage:H1`，口径 = 明细表按分类分组的金额合计 → 审定表行）。⇒ H2~H10 零键的根因是**没有对应的明细表→审定表关联登记、也没有检查表层记录器**，不是「同一口径只差接线」。
- **H7 整科无写入方**：`balance_adj_extract["H7"]` = `Unavailable("生产性生物资产审定表前端尚未实现（只有取数函数，没有行、没有写入）")` ⇒ 25 条 REALTIME 是**正确现状**，本 spec 不做 H7 值来源。
- **守卫债面比预想大一倍**：H1~H10 **十个** parity 守卫全部是 3 用例态、**全部未接** `standard_suite`（全仓 `import standard_suite` 的守卫 75 个，无一个 h 系）；`subject_guard_registry` 只有 D2~D7/E1/F1~F5/G1~G14 的 `*_NO_COMPUTATION`，H 系一个没有（H1 守卫注释自陈「registry 无 H1_NO_COMPUTATION，就地空表」）。
- **生成器盲区**：H 系不在 `gen_formula_meta.CONFIGS`（只有 D1~D7/E1/F1~F5）⇒ 前端标签改动无漂移检测；**40 条**元数据 `source` 残留开发措辞（2026-12-17 现扫，探针 `tmp_h_spec_review/count_source_module_names.py`：h9 12 / h5 6 / h4 6 / h6 4 / h3 3 / h8 3 / h1、h7、h10 各 2；含 `useXxx` 模块名与 `pullFromXxx` / `blockTotals` 等函数名两类。此为宽判据计数，正式清理数以骨架 `source_identifier_problems` + `gen --write` 后 diff 为准）。

## 需求

### R1 值来源登记（带值覆盖转正）

- R1.1 **两条路径分别裁决**（2026-12-17 复核后拆清，不许混为一谈）：
  - **路径 A（明细表→审定表关联，H1 已用）**：某科若有「明细表分组 → 审定表行」的同型数据（明细行落 `checklist_responses`、审定表按分类分组），照 H1 在 `backend/data/wp_table_linkage.json` 登记条目 ⇒ 值键由 `table_linkage._save_provenance` 产出（字段 `detailAudited` 等，identity `wp_table_linkage:{code}`），**零新增写入代码**，只需登记 + 绑定。逐科盘点有无明细表可关联（H1-2 固定资产明细已有；H5-2 / H8-2 / H9-2 明细形态实施时核实）。
  - **路径 B（检查表/审定表派生值记录器，无明细表可关联的科）**：照 `f_cycle_registry` 样板新建 H 系注册表 + `checklist_h_sources` 伴生模块（`records` / `prune_items` 入口对），挂钩点照 `linkage_fcycle`（`refresh.py` 统一刷新步 + `table_linkage.on_workpaper_saved` 保存钩子）——🔴 **不是**照 `checklist_value_sources.save_and_prune`（那条链路的 `SPECS` 是检查表条目口径，H 系检查表多为纯文本判断表无金额行，先例裁决不做）。记录什么值以「前端权威实现同口径重算」为准（宁缺勿造铁律不变）。
  - 两路径产出的键在 `h{c}_value_bindings.BINDINGS` 登记同口径绑定、把已转正的 id 从 REALTIME 删除。
- R1.2 宁缺勿造不变：某科某键前端没有实际持久化 / 页面没有权威计算函数 ⇒ 不登记、保留 REALTIME；「键清单夹具」（`tests/fixtures/value_source_keys/h{c}.txt`）按写入方口径刷新（真实落库后现扫）。**H7 整科不做**（extract `Unavailable`：前端未实现审定表，无行无写入）。
- R1.3 H1 现有 15 键（`table_linkage` 产出）与三条绑定不回退；prune 责任现状 = `table_linkage._save_provenance(prefixes)` 自清，路径 B 新增的键前缀不得误伤 H1 键。
- R1.4 值来源中文标签：新增字段名进 `value_source_field_names`（含守卫 `test_value_source_labels_chinese` 同步）。🔴 加字典条目前先 grep 同键是否已存在（D4 教训：重复键静默覆盖）。

### R2 结构化勾稽（check_producer）

- R2.1 为金额数据链齐全的科目建勾稽伴生模块（候选 `h1_extra_checks.py` / `h2_extra_checks.py` / `h5_extra_checks.py` / `h8_extra_checks.py`，其余科目按盘点结论取舍），勾稽类型限「两侧数据都在后端可算」的：审定合计↔试算表科目（TB）、审定表↔明细表合计、借贷平衡、跨表交叉验证。全部 `warn=False` 留痕级（与 D5/D6 一致），三态：数据不足不产出。
- R2.2 口径钉死原则（D7 教训）：每条勾稽动手前**逐条读前端源码核实两侧取数与容差**，不得按元数据文字推断；容差逐条不同不抽单一常量。
- R2.3 H3/H7 成本模式与公允价值模式双轨：第一档只做成本模式轨（键口径唯一）；公允价值模式轨列「已知不做」并写明理由。**H7 勾稽基本不建**：extract 现核 `Unavailable`（审定表前端未实现、无行无写入）⇒「审定↔TB」缺审定侧数据，仅当 `h7-1.tb-check` 类条目两侧数据实测可得才建（数据链不足如实砍，宁缺勿造）。H8↔H9 联动勾稽（`h8-x.h8-vs-h9-linkage` 同型，亦即 VR-H8-01 的公式中心承接）列第二批候选，实施时按数据可用性裁决。
- R2.4 `formula_subjects.SUBJECTS["H{c}"]` 登记 `check_producer`；`h{c}_value_bindings.CHECK_BINDINGS` 登记映射；REALTIME 删除已转正 id。🔴 `formula_subjects.py` 当前混有并发 D5/D7 hunk，改动按 hunk 挑。

### R3 一致性门禁接入与旧检查裁决

- R3.1 照 `_d1_checks` / `_d4_checks` 样板建 H 循环门禁伴生模块（如 `_h_checks.py` + `_h_gate_mixin.py`）：只读消费 R2 的 `subject_checks` 产出，金额型白名单不通过 ⇒ blocking，其余 ⇒ warning；无底稿/裁剪 ⇒ not_applicable，未编制/空产出 ⇒ not_executed。
- R3.2 真库演练校准 blocking 白名单（D1 教训：blocking 判据必须拿真实项目数据走一遍，「warn=True 不通过即 blocking」类判据会被 C 类项淹没）。
- R3.3 旧 VR-H1-01/02/03 + VR-H8-01（`_impl.check_h_cycle_triangle_reconciliation`，833~983 行约 **151 行**，读 parsed_data 体系 A）处置：与新公式中心勾稽口径重叠的条目退役（照 D4 `check_d4_revenue_reconciliation` 裁决先例）；新勾稽不覆盖的口径若 R2 未建同型勾稽则保留旧检查并在注释注明「待 h{c}_extra_checks 承接」。已知四条口径（读旧函数 docstring 现核）：VR-H1-01 原值期末=期初+增加−减少+H10 处置 / VR-H1-02 折旧期末=期初+计提−处置冲减 / VR-H8-01 使用权资产=租赁负债+初始直接费用−激励（**H8/H9 联动勾稽列第二批 ⇒ 此条本批保留**）/ VR-H1-03 折旧率波动<5%（warning）。🔴 `_impl.py` 现 1965 行（2026-12-17 实测）：退役两条 H1 金额条即净删 ~80 行，足以给新薄方法腾空间；若四条全保留则 `_impl.py` 只加 mixin 薄方法（净增 <30 行）并**在 design 记一行「本 spec 后行数」实测值**。新增逻辑一律进伴生模块。
- R3.4 仪表盘归集：✅ 现成无需改——`dashboard_aggregator_service.CYCLES` 已含 `"H"`，`_infer_cycle_from_check` 有 `h_cycle` 匹配分支（docstring 示例即 `h_cycle_triangle → H`）；新检查名若按 D1/D4 先例起「H1 …勾稽」中文名，`name_lower.startswith("h")` 即归 H ⇒ 实施时跑一条单测钉住即可，不改仪表盘代码。

### R4 守卫与生成器补债

- R4.1 **H1~H10 十科 parity 守卫全接 `standard_suite`**（2026-12-17 复核纠正：不是「H1 一科」——十个守卫现全为 3 用例态）。分批：H2~H10（0 绑定态）先接，按 D4~D7/F3~F5 已接先例逐科适配 `SuiteData`；H1（有 BINDINGS）最后接，需骨架 `meta_parity_skeleton` 补「keys 非空 ⇒ BINDINGS∪CHECK∪REALTIME=全部 id 且互斥」共用反向断言（rollout 复盘 P1-③，先按任务 1.3 查是否已被并发会话落地，落地则直接复用），H1 接入后全科目跑一遍。
- R4.2 `subject_guard_registry` 补 `H1_NO_COMPUTATION` ~ `H10_NO_COMPUTATION`（各科目无计算页签及理由，从各守卫页签清单减元数据覆盖现算），H 系守卫从就地空表改为读 registry。
- R4.3 H1~H10 进 `gen_formula_meta.CONFIGS`（逐科核对页签标签表文件、变量名、合法 @expand），使 `--check` 覆盖 H 系漂移；随后清理 source 残留开发措辞（改前端 JSDoc `@source` → `gen --write` 重生成；2026-12-17 宽判据现扫 40 条，探针 `tmp_h_spec_review/count_source_module_names.py`，正式数以骨架判据为准）。
- R4.4 棘轮守卫升级（rollout 复盘 P0-①）：`formula_meta/*.json` 键集 ↔ `SUBJECTS` 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 双向一致断言，至少覆盖 H 系（若全局版由 rollout 会话另做，本 spec 只补 H 系子集并在 design 注明依赖）。

### R5 验证与实测

- R5.1 回归差集：formula_hub + formula_management 相关选集，对 HEAD 基线做失败集合差集（新增红才修；H 域并发会话产物如 `formula_subjects.py` D5/D7 hunk 引起的红不计）。
- R5.2 真库实测：【测试】安徽项目统一刷新（link_workpapers + push_formulas）后现扫 H 系新值键与勾稽产出；浏览器（无头脚本，遵守多会话浏览器占用铁律）实测公式中心带值与勾稽显示。
- R5.3 真实项目只读核查（已授权口径同 rollout 批 9）：重药安徽 H 系值键与 responses 现扫，只读、不写入。
- R5.4 变异反证：勾稽伴生改容差/改锚点/改方向必须打红对应守卫（照 D6/D7 样板）。

## 明确不做

- 展开插件 / facts_loader（H 系无票据种类、账龄类展开维度，科目性质差异非缺口）。
- checklist 层值来源（H1-4/5/7/8 等检查表为纯文本判断表，无金额行，同 D3「录入表留 REALTIME」先例裁决）。🔴 措辞澄清（2026-12-17 复核）：R1 路径 B 的 `checklist_h_sources` 记录的是**审定表/明细派生金额**（有权威计算函数的表），不是检查表判断项——两者不冲突。
- **H7 值来源与勾稽**（extract `Unavailable`：审定表前端未实现）——除非实施中盘点发现 H7 已有前端落库（推翻 Unavailable 声明），整科跳过并在 tasks 备注。
- H 系勾稽并入 D 循环 `_d_cycle_checks`（用户拍板的合批范围是 D 循环；H 独立伴生避免与并发中的 `d-cycle-formula-second-tier-closure` 波次 4 撞文件）。
- D1 型零值确认（挂合并附注链路，等业务反馈；D5 同款搁置先例）。
- H3/H7 公允价值模式轨勾稽、H8/H9 联动勾稽（除非实施中数据链核实成立且用户追加授权，列第二批候选）。
- 前端页面改动（本 spec 全部后端 + 守卫 + 前端 JSDoc 标签文字；不改任何 Vue/composable 逻辑）。