# F 循环公式管理第二档收口 — 需求

> 立项背景：2026-12-17 F 循环对标 D1 全面分析（报告 `tmp_f_cycle_vs_d1/REPORT.md`）。第一档（标签→元数据→页签解析→绑定登记→守卫→gen 漂移）F1~F5 完整无假绿、无可小修点；差距全在第二档。用户拍板「生成三件套」立项。

## 1. 背景与现状（2026-12-17 现扫）

| 层 | D1 标杆 | F1 | F2 | F3 | F4 | F5 |
|---|---|---|---|---|---|---|
| 元数据 | 84 | 53 | 47 | 41 | 56 | 49 |
| 值绑定 | 127 | 7 | 0 | 0 | 0 | 0 |
| 勾稽 CHECK_BINDINGS | 20 | 0 | 0 | 0 | 0 | 0 |
| REALTIME | 6 | 46 | 47 | 41 | 56 | 49 |
| 值来源写入方 | 多伴生 | ✅ checklist_f1_sources | ✅ checklist_f2_sources | ✅ checklist_f3_sources | ❌ | ❌ |
| consistency_gate | ✅ v1.0.565 | ❌ | ❌ | ❌ | ❌ | ❌ |
| 真库 wp 域值键 | 629 | 6934 | 0 | 0 | 0 | 0 |

已核实事实（实施时不必重查，动手前按 mtime 复核有无并发改动）：
- F2/F3 零值键**不是缺陷**：【测试】安徽 F2 只有 `F2-1-tb-*`、F3 只有 `F3-1-tb-amount`，无明细行，写入方按「宁缺勿造」正确不记。
- F1 的 6934 键证明写入方→绑定链路运转正常（【测试】公式同步 3f12413a + 【测试】安徽 254008ee 两宿主）。
- `f_cycle_registry.F_CYCLE_MODULES` 注册表机制闭环：新增循环 = 写伴生模块 + 登记一行，主模块 / refresh / table_linkage 零改动。
- `gen_formula_meta.py` CONFIGS 已含 F1~F5，`--check` 全绿；REALTIME 理由已平实中文。
- `checklist_value_sources.py` 现扫 618 行（2026-12-17 复扫，D3 伴生化后从 790 降下），但接近 800 行数门 ⇒ F4/F5 记录逻辑**必须**放伴生模块。
- 🔴 F 循环在 consistency_gate 里**已有体系 A 旧检查** `check_f5_f2_triangle_reconciliation`（4 条 VR 规则：VR-F5-01 营业成本三角勾稽 blocking + VR-F5-02 毛利率波动 + VR-F2-01/02，数据读各底稿 parsed_data，定义在 `backend/data/f_cycle_validation_rules.json`）；`_branches.py` / `_cycle_checks.py` / `qc_vr_heatmap._CYCLE_CHECK_MAP["F"]` 均已挂它。本 spec 新接的是体系 B（公式中心勾稽产出），**两者并存、旧分支不退役**（数据源不同；退役与否见 §4）。
- F4 交叉验证前端 PIN 已核实（2026-12-17 复扫）：`useF4Adjudication.crossCheckPassed` = 性质两分类与账龄两分类审定合计各自 |差额| < `BALANCE_TOLERANCE`=0.005（期初段 AND 期末段），两侧数据 `F4-1-adj-nature-rows` / `F4-1-adj-aging-rows` 均落 responses ⇒ 可作勾稽候选，不依赖 R1 新写入方。

## 2. 需求（R1~R5）

### R1：F4 / F5 值来源写入方（P1，核心）
- 新建 `checklist_f4_sources.py` / `checklist_f5_sources.py`，范式照 `checklist_f1_sources.py`：暴露 `records(wp_id, responses) -> list[Record]` + `prune_items()`，逐行重算、口径逐函数对照前端权威实现（F4 = `useF4Detail` / `useF4LongOutstanding` / `useF4RelatedParty`；F5 = `useF5MonthlyDetail` / `useF5OtherCost` / `useF5CostRollforward`），金额 round 2 位（JS 同款舍入）。
- 在 `f_cycle_registry.F_CYCLE_MODULES` 登记 `"F4"` / `"F5"` 两行。
- 铁律：宁缺勿造（空白行 / 汇总行 / `__` 元数据行不记）；行结构演进抛错跳过该行；合计/核对/比例类页面派生值不落库。
- 具体记录哪些表、哪些字段，实施时以「前端确有 recalc 权威实现 + 该表条目确实落 `checklist_responses`」双条件筛选，不硬编码本文件（本文件只定原则，防前端演进后清单过期）。

### R2：后端勾稽伴生模块（P2）
- 新建 `f_extra_checks.py`（F 系一个伴生模块管五科，避免五改文件；照 `d6_extra_checks.py` 样板：勾稽 id 常量 + `EXTRA_CHECK_IDS` + `subject_checks(entries, tb_rows)` 出口）。
- 初版候选（实施时逐条读前端源码钉死口径与方向，D7 教训：不读源码会写反）：
  - F1：`f1.tb_diff`（明细期末审定合计 vs TB1123）、`f1.balance_check`（F1-3 借贷平衡，同 D7-3 口径，行数据条目 `F1-aje-rows` 的 debitAmount/creditAmount——前端 PIN 已核实）
  - F3：`f3.tb_diff`（明细合计 vs TB2201）、`f3.balance_check`（F3-3 借贷平衡，条目 `F3-3-rows`）
  - F4：`f4.tb_diff`（明细合计 vs TB2202）、`f4.balance_check`（F4-3 借贷平衡，条目 `F4-3-rows`）、`f4.cross_check`（F4-1 两分类交叉验证，前端 PIN=|差额|<0.005 两段 AND，条目 `F4-1-adj-nature-rows` / `F4-1-adj-aging-rows`）
  - F5：`f5.balance_check`（F5-4 借贷平衡，条目 `F5-4-rows`）
  - 金额型 `warn=False`；容差逐条定（页面 PIN 同口径），勿抽单一常量。
- `formula_subjects.SUBJECTS["F1"~"F5"].check_producer` 指向 `f_extra_checks:subject_checks`；各科目 `*_value_bindings.CHECK_BINDINGS` 登记 id 映射、对应条目从 REALTIME 删除。
- 前置依赖：多数勾稽的明细侧数据要 R1 入库后才产出；缺数据时三态不产出（无底稿/未编制/空产出静默跳过，不报错）。

### R3：consistency_gate 统一接入（P3，依赖 R2）
- 新建 `_f_cycle_checks.py`（收集 F 系五科 check_producer 产出）+ `_f_cycle_gate_mixin.py`（照 `_d1_gate_mixin` 样板）；`_branches.py` 加分支；qc_vr_heatmap `_CYCLE_CHECK_MAP["F"]` 追加新检查。
- 🔴 与体系 A 旧检查 `check_f5_f2_triangle_reconciliation` 的关系：本 spec **只增不改**旧分支（两套数据源不同，退役与否属旧 VR 规则治理、不在本 spec）；`qc_vr_heatmap._CYCLE_CHECK_MAP["F"]` 改为同时列新旧两条。
- **blocking 白名单**初版只放「写入方已稳定入库」的金额勾稽条目；🔴 必须真库回滚事务演练校准（D1 教训：判据写错 ⇒ blocking 恒 0 = 永红门禁等于没门禁）。
- `_impl.py` 现 1965 行 / 119KB 超限 ⇒ 照 D4 先例：**方法壳挂 `_impl.py`**（约 20~30 行：签名 + 分支 ID 字面量 + 调伴生取数/装配），取数组装全部走伴生；分支 ID 字面量必须留在 `_impl.py`（AST 双射守卫只扫 `_impl.py`）。

### R4：F2 / F3 带值转正（P4，零新建代码）
- 写入方与 REALTIME 注释已写明转正步骤：在【测试】安徽 F2/F3 底稿录入明细数据 → 统一刷新「底稿表间关联」步骤 → 现扫真库键 → 按 D5/F3 先例登记 EACH_ROW 绑定（`labels_source=False`）→ 对应 id 从 REALTIME 删除 → 夹具 `value_source_keys/f2.txt`/`f3.txt` 现扫补。
- F1 已有的 7 条绑定同样复扫校准（确认无过期键）。

### R5：守卫与回归
- 新增 `test_checklist_f4_sources.py` / `test_checklist_f5_sources.py`（照 test_checklist_f1_sources 样板：每表 一致/不一致/缺数据 + 空白行跳过 + 汇总行跳过）。
- 新增 `test_f_extra_checks.py`（照 d6 样板：每条勾稽 一致/不一致/缺数据 3 例 + 边界容差）。
- 既有守卫必须保持绿：test_rollout_value_bindings（REALTIME/BINDINGS 完备性）、test_value_source_labels_chinese、f3/f4/f5 surfaced_catalog_parity、subject_guard_suite。
- 回归差集：对 HEAD 基线 worktree 按**违规集合**做失败差集，新增红 = 0（D 循环域既有红按文件归因，不算本批）。

## 3. 验收标准

1. R1：F4/F5 写入方在【测试】安徽录入样例明细后统一刷新产出值键；夹具现扫一致；不录入时零写入（宁缺勿造分支有用例钉住）。
2. R2：每条勾稽有测试且变异（改方向/改容差）打红；真库【测试】安徽六科（含 F1）勾稽产出可见。
3. R3：gate 全套测试绿；真库演练落盘五科产出与判定；blocking 白名单逐条有「不通过真会 blocking」证据。
4. R4：F2/F3 至少各一条 id 完成转正（REALTIME 数下降、绑定数上升）或有「数据不足无法转正」的如实记录。
5. R5：全守卫绿、回归差集新增红 0、`gen_formula_meta.py --check` exit 0。
6. 前端零改动（除 R4 若需页面录入数据属测试操作非代码改动）。

## 4. 明确不做

- REALTIME 理由中文化（已完成）；gen CONFIGS 补登记（已含）；f_cycle_registry 机制改造（已闭环）。
- F 系附注级勾稽（note.* 类，条目多口径杂，收益低，将来另议）。
- 真实项目数据刷新（写操作，仍按既有授权规则等用户确认；本 spec 验证一律用【测试】项目）。
- D 循环文件（`d-cycle-formula-second-tier-closure` 并发会话在做，本 spec 实施时不碰 `_d_cycle_checks.py` / D 系文件）。
- F2/F5 审定表行同步（F 循环设计上不做，审定表前端读时现算）。
- 🔴 体系 A 旧检查 `check_f5_f2_triangle_reconciliation`（VR-F5/F2 4 条）退役或改造——它读 parsed_data 属旧 VR 规则治理域（同 D4 旧 `check_d4_revenue_reconciliation` 退役时的裁决路径），本 spec 新分支与其并存；若用户裁定退役，须另立任务并处理 `test_f5_validation_rules.py` / `f_cycle_validation_rules.json` / 热力图映射。

## 5. 风险与降级

- R2 勾稽方向/口径写反 ⇒ 每条勾稽测试钉死方向 + 变异反证。
- R3 blocking 恒 0 或恒误拦 ⇒ 真库演练强制项，演练不过不得标完成。
- R1 前端 recalc 口径演进 ⇒ 写入方 docstring 标注对照的前端函数名与测试文件，parity 守卫已有 f3/f4/f5 兜底。
- 共享库并发会话污染 ⇒ 提交只挑本批文件；跑 PG 用例显式设 DATABASE_URL。