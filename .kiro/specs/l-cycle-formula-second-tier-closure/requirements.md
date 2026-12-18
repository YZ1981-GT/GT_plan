# L 循环公式管理第二档收口 — 需求

> 2026-12-18 立项。用户指令：「分析下程序中的公式管理功能，特别是 D1 及 D 循环的，参照这个继续分析 L 循环的公式管理，还有哪些要优化改进的地方，生成三件套」。
> 差距分析全部现扫实测（共享库 SQL + 源码 grep），证据见 `tmp_l_formula_review/FINDINGS.md`。

## 背景

L 循环（筹资：L1 短期借款 / L2 应付利息 / L3 长期借款 / L4 应付债券 / L5 长期应付款 / L6 专项应付款 / L7 其他非流动负债 / L8 财务费用）已随 `formula-center-subject-rollout` 批 7 接入公式中心第一档：156 条元数据（30/24/27/21/14/9/8/23，计算 86 / 取数 35 / logic_check 35）、8 个 parity 守卫、页签解析（`l{c}_formula_instance.resolve_*`）、`FORMULA_INSTANCE_SUBJECTS` 开关含 L1~L8。REALTIME 理由已是平实中文（无 D2 型开发备注）。

对照 D1 标杆（值绑定 127 / 勾稽 20 / 门禁已接）与 D2~D7、E1、F、H、I 已收口/在收口的第二档，L 循环现状（2026-12-18 现扫）：

- **带值覆盖 0/156**：八科 BINDINGS 全空、共享库 `formula_value_provenance` L 系 **0 键**；夹具 `value_source_keys/l{1..8}.txt` 全 0 行；全部元数据 100% REALTIME。
- **锚点数据已在库**（转正的前提）：`L{1,2,3,4,5,7,8}-1-tb-amount` 各 7 wp 有记录（含重药安徽 236,912,472.13、宜宾 L8 1,328.48、和平物流 L8 −1,614,039.31 真实值），写入方 = 公式推送规则 `L{c}.tb_amount`（`formula_push_rules.json`，source = `TB('<科目>','期末余额')`；L8 为 `'6603','本期发生额'`）。
- **审定行散键是 E2E seed**：`L{2,3,4,5,8}-adj-1-{name,unadjusted,aje,rje,audited}` 各 5 键，全部来自首汽租车（已删项目）的 E2E seed ⇒ 不能当真实数据证据，只能证明键形态；`L2-L2-3-entries` 2 wp remark=`[]`；`L6-L6-1-total-audited` 5 wp remark 全 0 且键名双前缀异常。
- **行清单键真库 0 行**：`L1-2-rows`（明细整表 JSON，前端 `useL1FormData.ts` 有写入路径）等全部 0 行；审定表走 `L1-adj-{n}-{field}` 标量键、其余四表走 `L1-{int,cred,ovd,plg}-{n}-{field}` 位置化键，均有写入路径但无项目落库。
- **勾稽 0 条**：无 `l_extra_checks.py`、八科均无 `check_producer`、CHECK_BINDINGS 全空。
- **门禁旧体系并行**：`consistency_gate._impl.check_l_cycle_triangle_reconciliation`（L1503~1650 约 150 行）3 条读体系 A `parsed_data` 硬编码键：VR-L8-01 利息支出汇总（blocking, tol=1.0，**跨循环含 H9 租赁利息与 L5**）/ VR-L1-01 期末=期初+新增−偿还（blocking, tol=1.0）/ VR-L3-01 期末+重分类=期初+新增−偿还（warning, tol=1.0）。
- **门禁未接公式中心**：无 `_l_checks.py`、`_branches.py` 无 `l_cycle_hub_checks` 分支。
- **科目码单一来源已就绪**：`four_table/l_cycle_specs.py`（report_config DB 实证）L1=2001 / L2=2231 / L3=2501 / L4=2502 / L5=2701 / L6=2711 / **L7 无标准科目**（`note_direct._NO_ACCOUNT_REASONS` 已声明「报表行归集、无兜底码」）/ L8=6603（损益类取发生额）。L 系走 `note_direct` 族 binding，该族**已有 `entry_checks`**（f-cycle 任务 6 修复时补上）⇒ H 循环踩过的「族没有 entry_checks 恒不产出」缺口 L 不存在，但接线后须实测 `detail.checks` 真产出。
- **守卫债面**：八科 parity 守卫全部 3 用例态、全未接 `standard_suite`；`subject_guard_registry` 无任何 `L*_NO_COMPUTATION`。
- **生成器盲区**：`gen_formula_meta.CONFIGS` 27 科（止于 G14）**无 L1~L8** ⇒ `l{c}.json` 无 `--check` 防漂移。
- **仪表盘无需改码**：`CYCLES` 已含 "L"、`_infer_cycle_from_check` 的 `startswith` 前缀匹配即归 L（同 H 现核结论），只加单测钉住。

## 需求

### R1 值来源登记（带值覆盖转正）

- R1.1 **写入方三件套照 I 循环路径 B 样板**：新建 `checklist_l_sources.py`（标量透传记录器）+ `l_cycle_registry.py`（循环代号注册表）+ `linkage_l.py`（挂 refresh 的 link 步 + `on_workpaper_saved`，两挂点 fail-open），`checklist_value_sources.py` records()/prune_prefixes 加 L 分支（🔴 该文件现 708 行 / 800 门，L 分支只加分派行与清单行，超出即抽伴生）。
- R1.2 **只记可解析数值**（宁缺勿造）：候选键 = `L{c}-1-tb-amount`（七科）+ L6 特例键 `L6-L6-1-total-audited`（2026-12-18 复盘坐实：双前缀 = 现行规则 `L6.tb_amount` 的正式 target ⇒ 登记），L7 亦在库但**无标准科目**——照 I5 先例逐键裁决：键有数据且 remark 为数值 ⇒ 记值来源；无绑定消费方则可不登绑定，值来源记录与绑定登记分开裁决。
- R1.3 **审定行散键不做记录器**（E2E seed 证据 + 真库无真实行）：`L{c}-adj-1-*` / `L2-L2-3-entries` / `L1-2-rows` 等真库 0 真实数据 ⇒ 恒空跑，整类跳过并在 tasks 备注；推翻条件 = 真实项目有落库（同 I spec R1.1 纪律）。
- R1.4 绑定登记：对 R1.2 落库的键在 `l{c}_value_bindings.BINDINGS` 登记同口径 Binding、对应 id 从 REALTIME 删除（候选 `l{c}-1.tb-check` 类条目——**动手前逐条读元数据 formula 字段核实两侧口径**，前端权威算法如 `adjudicationVsDetail` 是计算类条目，绑它会让公式中心显示推送值而非页面算式，拿不准留 REALTIME）。
- R1.5 `value_source_field_names` 补新键中文名（🔴 先 grep 同键防重复键覆盖，D4 教训）+ `test_value_source_labels_chinese` 守卫同步（CHECKLIST_CODES 扩 L 系）；夹具 `tests/fixtures/value_source_keys/l{c}.txt` 现扫刷新（不预写）。

### R2 结构化勾稽（check_producer）

- R2.1 建勾稽伴生模块 `l_extra_checks.py`（单模块管八科，照 `i_extra_checks` / `d6_extra_checks` 先例）。候选口径（逐条动手前读前端源码钉死，容差照各页权威算法、不抽单一常量；三态：任一侧缺数不产出）：
  - **审定合计 ↔ TB 科目**（L1/L2/L3/L4/L5/L6/L8 七科）：审定侧 = responses 审定行散键或审定合计（真库 0 ⇒ 现状多数三态不产出，**数据链语义成立、录入后即生效**）；TB 侧 = 推送同款 `tb_rows`（`code_note_rows`），科目码**复用 `four_table/l_cycle_specs.py` 与 `wp_account_mapping.json`（L8 取发生额口径）**，不从别处另抄。L7 无标准科目 ⇒ 「审定↔TB」不建。
  - **借贷平衡**（L1-3 / L2-3 / L3-3 / L4 / L6-3 / L7-3 / L8-3）：AJE/RJE 分录行真库 0 ⇒ 同上裁决，倾向建（照 D3-4 / I 借贷平衡先例），测试覆盖三态而非编数据。
  - **征信倒轧核对**（L1-4 creditDiff）与 **利息测算差异**（L1-5 interestDiff）：行清单键位置化形态（`L1-cred-{n}-{field}` / `L1-int-{n}-{field}`），后端按同型正则聚合候选——波次 1 用真库确认 0 行后裁决建/不建。
  - 旧 VR-L1-01 / VR-L3-01 的「期末=期初+新增−偿还」三角口径：前端有无同型页面算法待波次 1 核实，**核不出前端权威就退役旧 VR 而不硬造后端勾稽**（宁缺勿造）。
- R2.2 口径钉死铁律：每条勾稽动手前逐条读前端源码核实两侧取数与容差；`tmp_l_formula_review/CHECKS_FINAL.md`（波次 1 产出）为波次 2 唯一口径来源。
- R2.3 登记：`formula_subjects.SUBJECTS["L{c}"].check_producer`（🔴 混合文件按 hunk 挑，该文件混有并发会话在改的 D1/D5 hunk）+ `l{c}_value_bindings.CHECK_BINDINGS` + REALTIME 删转正 id。

### R3 一致性门禁接入与旧检查裁决

- R3.1 照 `_d1_checks` / `_d_cycle_checks` 样板建 `_l_checks.py`（八科一个伴生模块，SUBJECT_NAMES 前缀「L{c} …勾稽」）+ `_l_gate_mixin.py`（独立文件，不碰 `_d_cycle_checks.py` / `_f_cycle_checks.py` / `_h_checks.py` / `_i_checks.py`）；`_impl.py` 只加 `@_guarded` 薄方法 + `run_all_checks` 挂一行；`_branches.py` 加 `l_cycle_hub_checks.*` 分支。
- R3.2 blocking 白名单初版只放「审定↔TB」金额条；D1 教训：须真库演练校准（演练写操作在回滚事务内）。
- R3.3 旧 VR 裁决（`_impl.check_l_cycle_triangle_reconciliation`，约 150 行）：VR-L1-01 / VR-L3-01 若 l_extra_checks 建了同型口径 ⇒ 退役（照 D4/H 先例）；**VR-L8-01 跨循环利息汇总含 H9，若新勾稽不建跨循环条则保留**并在函数头注明「待承接」。🔴 `_impl.py` 现 1874 行：退役两条净删可覆盖薄方法净增；若净增为正报用户裁决，不擅自抬白名单。🔴 波次排最后：等 D-cycle（已收口）之后仍在动的 F/H/I 门禁波次错峰，防 `_impl.py` 撞车。
- R3.4 仪表盘无需改码（`CYCLES` 已含 "L"、前缀匹配即归 L）——只加一条单测钉住「L1 …勾稽」中文名归 L。

### R4 守卫与生成器补债

- R4.1 **八科 parity 守卫全接 `standard_suite`**（现全 3 用例态）。分批：L6/L7（最小）先接，L1 最后接（REALTIME 最多 30 条）；`pin_min` 按各科现有 PIN 现扫放宽并备注，不硬凑；接线暴露的预存数据缺陷逐条修复（同 G/H/I 纪律）。
- R4.2 `subject_guard_registry` 补 `L1_NO_COMPUTATION` ~ `L8_NO_COMPUTATION`（各科页签清单减元数据覆盖现算；程序表 L1A~L8A 预计是主项）。🔴 该文件正被 F/G/H/I 并发会话补登记——提交按 hunk 挑。
- R4.3 `gen_formula_meta.CONFIGS` 补 L1~L8（页签清单文件 `l{c}FormulaSheets.ts`、map 名、宿主 `GtL*.vue`、`expands=()`），`--check` 全绿基线；🔴 与 H/I spec 波次同文件撞车，错峰或按 hunk 挑。
- R4.4 棘轮守卫补 **L 系子集**：`formula_meta/l*.json` id 集 ↔ `SUBJECTS` L 键集 ↔ `FORMULA_INSTANCE_SUBJECTS` 串含 L1~L8 三方双向断言 + 变异打红（若 H/I 会话已落地共用三元棘轮则只登记 L 键，动手前重查）。

### R5 验证与实测

- R5.1 回归差集：formula_hub + formula_management 全量对 HEAD 基线（分离头 worktree），失败集合差集，新增红才修；并发会话产物引起的红不计（记录归属）。
- R5.2 真库实测：【测试】安徽统一刷新（`link_workpapers` + `push_formulas`）后现扫 L 系值键与 `formula_push_run.detail.checks` 勾稽产出；🔴 `detail.checks` 产出须实测确认（note_direct 族 entry_checks 接线后 F 系曾实证可用，L 系仍须自证）。
- R5.3 浏览器实测：无头脚本（`wb_e2e.mjs` 样板）只读打开【测试】安徽 L1 公式中心，带值 + 勾稽显示 + 0 console error；证据落 `tmp_l_formula_review/EVIDENCE.md`。
- R5.4 变异反证：勾稽伴生改容差/方向/锚点必须打红对应守卫；`-p no:cacheprovider`（cross-wp 教训）；变异备份存 tmp 目录、还原后 grep mutated。

## 明确不做

- **审定行散键与行清单记录器**：`L{c}-adj-1-*`（E2E seed）、`L1-2-rows` / 位置化四表键真库 0 真实数据 ⇒ 恒空跑（R1.3；推翻条件 = 真实项目有落库）。
- **L7「审定↔TB」勾稽与绑定**：无标准科目（note_direct 已声明报表行归集），照 I5 先例不建；值来源记录逐键裁决后如实备注。
- 展开（`@expand`）与 facts_loader：L 系无票据种类/账龄类展开维度，科目性质差异非缺口。
- checklist 检查表值来源（L1-4/7/8、L2-4、L3-9、L6-4 等检查表）：录入表/凭证抽查登记表，照 D3「录入表留 REALTIME」先例不动。
- 跨循环利息汇总勾稽（旧 VR-L8-01 口径，含 H9）：涉及 H 循环域，本 spec 只裁决旧 VR 去留、不在公式中心重建跨循环条。
- 零值确认：等业务反馈（D5 同款搁置）。
- 前端 Vue/composable 逻辑改动：本 spec 全部后端 + 守卫 + 可能的前端 JSDoc `@source` 文字（若 gen --check 基线即绿则前端零改动）。
- D~N 其他循环域、M/N 循环（各自后续 spec）的任何收口项。
