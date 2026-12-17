# 设计：D 循环公式管理第二档统一收口

> spec 铁律「设计阶段必做现状 grep 确认」：以下锚点 2026-12-17 **二次现扫**（HEAD = v1.0.585 / 8faa02cbf），非记忆。
> 🔴 一次扫描（同日 08:30 前后）与二次扫描之间，D6 批已实施推送（53ac91490 / v1.0.576）、D2 批已推送（37adac4fd / v1.0.578）——实施时若与本文数字不符，**以开工时现扫为准并回写本表**。

## 0. 现状确认表

| 项 | 现扫结论 | 对本设计的影响 |
|---|---|---|
| `consistency_gate/_branches.py` D 循环分支 | 只有 `d1_receivable_reconciliation.*`（3 条）+ `d4_revenue_hub_checks.*`（2 条）；**目录零脏文件，无人在改** | R3 要补 D2/D3/D5/D6/D7 五科目分支，且无混合文件风险 |
| `formula_subjects.SUBJECTS` check_producer | D1~D6 全部已接（D6 = `d6_extra_checks:subject_checks` 已入库）· **仅 D7 无** | R1 只补 D7 一行（🔴 该文件仍是热点混合文件，见 §6） |
| D6 批现状 | `d6_extra_checks.py`（6 条）+ `checklist_d6_details.py` + `d6_value_bindings`（CHECK 6 / REALTIME 14 / 绑定 16 id，16+6+14=36 全覆盖）+ 守卫 + 夹具 d6.txt 均已入库 | R0 只剩归档三件事；tasks 中一切 D6「新建」措辞作废 |
| D2 批现状 | `d2_extra_checks.py` 3 条勾稽 + `d2-4.balance-check` 第 4 条 + D2-7 coverageRatio 全链（CHECK 4 / REALTIME 43）已入库 | tasks 6 缩窄为 D2-12 复核 + D2-2 loose_hint 两条 |
| `d7_value_bindings` | BINDINGS 46 调用 / 绑定 id 9 / CHECK_BINDINGS **{}** / REALTIME **21**；9+0+21=30 全覆盖 | 从零建勾稽，无重叠裁决 |
| `d7_value_sources` + `checklist_aggregates` | 写入方已有：`D7-adj`（审定表段）+ `D7-2-rows`（明细段，经 `class_value_sources`）+ `D7-3-rows`/`D7-7-period-rows`（聚合） | R2 聚合组照 `_aggregate_d7_*` 同型加 |
| D7-4 / D7-5 落库行 | `D7-4-debit-rows` / `D7-4-credit-rows`（`useD7Analysis` persist 落库）；`D7-5-rows`（`useD7LongTerm` persist）；`D7-6-rows`（`useD7RelatedParty` persist） | 有行 ⇒ 聚合可行；`D7-4-*-total` 由公式管理刷新写入（前端注释明示不在 import 里写，避免双写覆盖） |
| 行数门 `checklist_value_sources.py` | 二次现扫 591 行（D6 批已把写入方拆到伴生，门压大幅缓解） | D7 写入方**仍一律走伴生模块**（与 D6 同形态，且避免再撞 800 门） |
| 真库 D7 值来源 | 仅 2 个 wp：【测试】安徽 `bc8a0162` 71 键（adj+detail+聚合全段，12-16 更新）· 重药安徽 `6f23dcce` 50 键（仅 `D7-adj` 段） | 实测宿主选【测试】安徽；重药安徽刷新需授权 |
| 真库 D6 值来源 | 仅【测试】安徽 `92f417c8` 49 键（linkage 写的 4 类；D6 新伴生键待刷新后出现扫） | 门禁演练与浏览器实测宿主不变 |
| `realtime_reason_problems` 骨架判据 | 已抽入 `subject_guard_suite.py`，但**只接线 D2/D3 两个 parity 守卫**；D5/D6/D7 parity 守卫未接 | 本 spec 大动 D7 REALTIME ⇒ 建议实施时顺手给 D5/D7 parity 守卫接上该判据（防转正后手写理由回潮成开发备注） |
| `formula_subjects.py` 并发占用 | D6/D2 批已入库后该文件仍有他会话脏 hunk（提交前 `git diff` 确认） | 🔴 提交只挑 D7 相关 hunk（照 D4/D5 先例：暂存档2版本→add→还原工作区） |
| `_impl.py` 行数 | HEAD 2015+ 行、`d1-checks` 批后 2048（超 2000 软限，已记遗留） | 🔴 R3 统一分支**必须放伴生模块**（`_d_cycle_checks.py` + mixin），`_impl.py` 只加一处调用 + 一行 import |
## 1. 架构与文件清单

```
backend/app/services/formula_hub/
  d7_extra_checks.py                  新建（R1）：5~6 条勾稽 + subject_checks
  checklist_d7_details.py             新建（伴生，R2）：D7-4 借贷分拆合计 + D7-5 三条聚合
  checklist_value_sources.py          只动：SPECS["D7"/"D2"] 填引用、records() 分支追加、prune 补 item
  formula_subjects.py                 只动：SUBJECTS["D7"] 加 check_producer 一行
  d5_linkage_parts.py                 D5 三条转正：all_records 补 change / change-rate 键
  checklist_value_sources.py（D5 段）  _compute_d5_fair_value 补 fairValue 合计聚合（会撞门就写 D5 伴生）
  d5_value_bindings.py                BINDINGS +3、REALTIME −3
  d7_value_bindings.py                CHECK_BINDINGS +5~6、BINDINGS +8~10、REALTIME 21→~8
  d2_value_bindings.py                R2：复核 D2-12 / 补 D2-2 loose_hint（REALTIME 现 43 起算）
backend/app/services/consistency_gate/
  _d_cycle_checks.py                  新建（R3）：D2/D3/D5/D6/D7 五科目勾稽消费（一个模块）
  _d_cycle_gate_mixin.py              新建（R3）：@_guarded 方法挂 mixin
  _branches.py                        只动：补五科目分支（每科目 4 态）
  _impl.py                            只动：run_all_checks 加一次 checks.extend(await self.check_d_cycle_hub_checks(...)) + import
  dashboard 映射文件                    只动：补 D 循环条目
backend/tests/formula_management/
  test_d7_extra_checks.py             新建（R1）：照 D5/D6 样板九例
  test_d_cycle_gate_branches.py       新建（R3）：五科目分支 + observe/enforce + 白名单
backend/tests/fixtures/value_source_keys/
  d5.txt / d7.txt                     重扫替换（禁写死）；d2.txt 不存在，做 D2 值键则新建
```

**前端零改动**。这是本 spec 的核心约束：全部缺口都在后端写入方与门禁侧。
（D6 批已入库，其 `note.percentage` 国企版已核实不扩 ⇒ 本 spec 前端零改动结论不变。）

## 2. D7 勾稽口径细则（R1）—— ✅ 已核实钉死（证据 `tmp_d_cycle_verification/D7_FACTS.md`）

全部 `warn=False`、两侧缺一无从比较不产出、金额 round 2、diff 符号 =「本表 − 对方」。**容差逐条不同，勿抽成单一常量**：

| # | check_id | 口径（已核实的前端权威式） | 容差 | 前端出处 |
|---|---|---|---|---|
| 1 | `d7.aging_tb_diff` | `model.aging.total.current.audited − trialBalanceAmount`（后者 = `model.trialBalance.current ?? tbSeedAmount ?? 0`） | `< 0.005` | `useD7Adjudication.ts:115,159` |
| 2 | `d7.cross_validation` | `model.nature.subtotal.current.audited − model.aging.total.current.audited`（两个不同模型段，非同源恒真） | `<= 0.01` | `useD7Adjudication.ts:163-168` |
| 3 | `d7.detail_tb_check` | D7-2 明细 total 段 vs responses 键 `D7-2-tb-priorAudited` / `D7-2-tb-currentAudited`（🔴 TB 数取自 checklist 键，**不查 TB 表**） | `< 0.005` | `useD7Detail.ts:283-288` |
| 4 | `d7.debit_split_diff` | `D7-4-debit-total − Σ D7-4-debit-rows[].amount`（🔴 方向是 total 减行合计，design 初稿写反了） | `< 0.005` | `useD7Analysis.ts:130-133` |
| 5 | `d7.credit_split_diff` | 贷方同型：`D7-4-credit-total − Σ rows[].amount` | `< 0.005` | `useD7Analysis.ts:160-163` |
| 6 | `d7.adjustment_balance` | `Σ D7-3-rows[].debitAmount − Σ creditAmount`（🔴 **≤ 0.01**，不是 D4/D5 的严格 `< 0.005`；`checklist_aggregates._aggregate_d7_adjustment_balance` 已是 ≤0.01，直接复用其判定） | `<= 0.01` | `useD7Adjustment.ts:137-139` |

🔴 **相对 design 初稿的四处修正**（依据 `D7_FACTS.md` §三）：
1. **删 `d7.aging_tb_diff_prior`**：前端只有 `trialBalance.current`（期末），无期初权威 ⇒ 不建（自建期初口径会与页面不一致，属「宁缺勿造」）。
2. **`d7.cross_validation` 从「待定/可能恒真」改为「建」**：比的是 nature 与 aging 两个独立模型段，可被独立覆盖 ⇒ 有产出非零差异的真实可能；容差 0.01。
3. **split-diff 方向修正**为 `total − Σrows`（初稿写反）。
4. **detail_tb_check 数据源修正**为读 responses 键（降实现复杂度与真库依赖）。

⇒ **最终 6 条**（去 prior、加 cross-validation，总数不变）。

### 2.1 实施首步待核项（不阻塞设计，但**键名写错 = 恒不产出的静默故障**，必须先核）

| 项 | 核对方法 |
|---|---|
| `D7-4-debit-rows` / `credit-rows` / `*-total` 的确切 responses item 名 | grep `useD7Analysis.ts` 全部 `allResponses.value.get(` 字面量 |
| `d7_adjudication.totals_from_remarks` 是否返回 `nature.subtotal` 与 `aging.total` | 读 `d7_adjudication.py` |
| `D7-5-rows` 落库字段名（小计 / 账龄超 1 年 / 处置结论） | 读 `useD7LongTerm.ts` persist 段 |
| 现有 BINDINGS 46 调用绑的 item/field 清单（防撞名） | 读 `d7_value_bindings.py` |
## 3. D7 值来源键设计（R2）

- **聚合组**（伴生 `checklist_d7_details.py`，键形态照 `_aggregate_d7_adjustment_balance`）：
  - `D7-4-debit-rows:_aggregate:rowSum`、`D7-4-credit-rows:_aggregate:rowSum`（分拆行合计；inputs 记行数）
  - `D7-5-rows:_aggregate:subtotal` / `:aging-over-1y` / `:disposal-<结论>:count`（处置结论分组计数；结论值为空不记）
- **勾稽组**：D7-1 变动额 / 变动率 / 交叉验证随 R1 产出走，不建独立值键（避免与勾稽产出重复口径）。
- **逐行组（可选，任务 5 拍板）**：`D7-2-rows:{rowId}:{field}` 三值键（期初未审 / 期末未审 / 期末审定），照 `d5_linkage_parts.row_value_records`。🔴 值须按 `recalc_row` 同式现算（D5 教训：模型行 H/T 为 0、J 不在映射 ⇒ 取模型列会全 0）。
- **REALTIME 转正映射**：`d7-4.debit-split-diff` / `credit-split-diff` → 勾稽产出；`d7-4.top10` / `top10-concentration` / `high-concentration` → D7-2 明细聚合（实施时确认是否新建聚合键，宁选已有明细键绑定）；`d7-5.subtotal` / `sum-over-one-year` / `disposal-summary` → 三条新聚合键；`d7-1.change-amount` / `change-rate` / `trial-balance-diff` → 勾稽产出或值绑定（实施时按 D1 先例择一，不两头都建）。

### 3.1 D7 全部 21 条 REALTIME 逐条处置表（实施对照用，防漏防重复建键）

> 「处置」列在实施时可按「两侧数据是否真在后端」推翻，但**每条必须有明确去向**，不许无处置遗漏。

| # | id | 处置 | 去向 / 保留理由 |
|---|---|---|---|
| 1 | d7-1.change-amount | 转正 | 随 R1 勾稽（或值键，二选一不双建） |
| 2 | d7-1.change-rate | 转正 | 同上；期初 0 不记（照 D3/D5 change-rate 先例） |
| 3 | d7-1.trial-balance-diff | 转正 | 随 R1 的 `d7.aging_tb_diff[_prior]` |
| 4 | d7-1.cross-validation | **转正** | 随 R1 的 `d7.cross_validation`（已核实非恒真，容差 0.01） |
| 5 | d7-1.adjustment-from-detail | 保留 | 只记非 0 调整 ⇒ 固定段时断；理由平实中文，不动 |
| 6 | d7-2.audited-amount | 可选转正 | 逐行组（任务 5）；🔴 须按 recalc_row 现算 |
| 7 | d7-2.credit-end-balance | 可选转正 | 同 6 |
| 8 | d7-2.tb-check | 转正 | 随 R1 的 `d7.detail_tb_check` |
| 9 | d7-4.top10 | 转正 | D7-2 明细聚合；确认已有明细键可绑 |
| 10 | d7-4.top10-concentration | 转正 | 同 9（分母 = D7-4 分拆合计） |
| 11 | d7-4.high-concentration | 转正 | 同 9 |
| 12 | d7-4.change-rate | 转正 | 逐行变动率；照 D3/D5 change-rate 先例（期初 0 不记） |
| 13 | d7-4.debit-split-diff | 转正 | 随 R1 的 `d7.debit_split_diff` |
| 14 | d7-4.credit-split-diff | 转正 | 随 R1 的 `d7.credit_split_diff` |
| 15 | d7-4.d4-revenue-reconcile | 保留 | 跨科目（需 D4 审定数），理由已如实告知 |
| 16 | d7-5.subtotal | 转正 | 新聚合键 |
| 17 | d7-5.sum-over-one-year | 转正 | 新聚合键 |
| 18 | d7-5.disposal-summary | 转正 | 新聚合键（处置结论分组计数） |
| 19 | d7-5.d72-long-term-total | 保留 | 跨表（D7-2 长期段）；若实施中发现有现成聚合键可绑则转正 |
| 20 | d7-6.credit-end-balance | 保留 | 关联方表逐行现算；低优先 |
| 21 | d7-7.voucher-post-transfer-total | 保留 | 抽凭期后结转；裁剪边缘表、收益低 |

预期转正 14 条、保留 7 条 ⇒ REALTIME 21 → 约 7，带值覆盖 30% → 约 77%。
（2026-12-17 核实后：`d7-1.cross-validation` 由「待验证」改判「转正」，见 §2 修正记录 2。）

## 4. 门禁统一分支设计（R3）

一个伴生模块承载五科目，避免五改 `_impl.py`：

- `_d_cycle_checks.py` 暴露 `collect_d_cycle_checks(entries_by_subject, tb_rows) -> list[CheckItem]`：逐科目调其 `subject_checks`（懒加载 `formula_subjects` 的 check_producer），把结果转成 `CheckItem`；科目无产出 / 无底稿 / 未编制按 D1 批的四态语义分别给 `_not_executed`。
- `_d_cycle_gate_mixin.py`：`async def check_d_cycle_hub_checks(self, project_id, year)` 内部 `@_guarded("d_cycle_hub_checks")`，装配方式照 `_d1_gate_mixin`（entries 叠加层 + `code_note_rows` 推送同款 tb_rows，只读消费，不写库）。
- **blocking 白名单**：`D_CYCLE_BLOCKING_CHECK_IDS` 常量集中声明（金额型勾稽）。初版建议**只放产出方已稳定入库的条目**：`d6.tb_diff` / `d7.aging_tb_diff` / `d7.detail_tb_check` / `d5.tb_diff` / `d3.aging_tb_diff`；`d2.tb_gap` 标「待复核产出方迁移后是否仍稳定」——🔴 上线前必须真库演练校准（D1 教训：判据写错会让 blocking 恒 0，看似有门禁实则没有），最终以 tasks 8.2 演练结论为准。
- `_branches.py`：每科目 4 态分支键（`d_cycle_hub_checks.<subject>.nodata` 等，具体键名照 `_d1_checks` 现有命名形态在实施时对齐，不预设）。

### 修正记录（2026-12-17 实施裁定，用户拍板方案①）

- **`_impl.py` 增量判据由「≤ 5 行」改为「每科目分支 ≤ ~6 行」**：原措辞与 AST 双射守卫不可兼得——守卫要求每个 `branch_id` 是 `_impl.py` 里的**字符串字面量**（`test_consistency_gate_branches.py` 扫 AST），5 个科目各一个 `.nodata` 键无法用 f-string / 字典查表拼出，必须逐字面量出现 ⇒ 实际实现：主方法 `check_d_cycle_hub_checks` 循环体 5 行 + 伴生出口方法 `_d_cycle_subject_items`（同文件 `_impl.py`，按科目各一段字面量分支）；数据装配全部在 `_d_cycle_checks.py`。
- **分支键定死**：`d_cycle_hub_checks.d2.nodata` / `.d3.nodata` / `.d5.nodata` / `.d6.nodata` / `.d7.nodata`（kind=missing）+ `d_cycle_hub_checks.exception`（方法级，kind=exception），共 6 条；`test_branch_count` 方法级异常计数 17→18（nodata 是 3 段式，不进该计数）。
- **mixin 不另建 `_d_cycle_gate_mixin.py`**：照 `_d4_checks` 变体把 mixin 放伴生模块内（`DCycleChecksMixin`），只有一个方法要借、单独 5 行文件不值得多一个导入点。
- **`_impl.py` 行数**：1965 → 2039（+74：主方法 + 出口方法 + run_all_checks 一处 extend + 注释）。
- **dashboard `_infer_cycle_from_check` 无需改**：CYCLES 泛化分支已命中「D2/D3/D5/D6/D7 …」前缀（现跑验证）；`qc_vr_heatmap._CYCLE_CHECK_MAP["D"]` 补 `check_d_cycle_hub_checks`，快照守卫的 fixture 从「每循环取第一个方法」改为「逐方法替身」，快照文件本身不变（stub 返回空列表、五态仍由其余方法承担）。

## 5. 实施波次（waves，按依赖排序）

| wave | 内容 | 依赖 |
|---|---|---|
| 1 | R1-D7 勾稽（tasks 2.x）+ R2-D5 三条转正（tasks 2A.x） | 无（两者不同文件可并行；共改 `formula_subjects.py` 时串行） |
| 2 | R2-D7 聚合组（tasks 4.x） | wave 1（REALTIME 删除要与勾稽/值键同批，防 parity 守卫中途红） |
| 3 | R2-D7 逐行组（tasks 5.x，拍板后）+ R2-D2 剩余两条（tasks 6.x） | wave 2 |
| 4 | R3 门禁统一分支（tasks 7.x） | wave 2（D7 须先有勾稽产出；D6 已在库可一并消费） |
| 5 | 守卫变异反证 + 回归差集 + 真库实测 + 浏览器（tasks 9~10） | 全部 |
| 6 | 收尾提交推送 + D6 旧 spec 归档（tasks 11~12） | 全部 |

🔴 **波次 1 不含 D6 任何「新建」任务**——D6 批已入库，重复实施会撞已推送的 `d6_extra_checks.py`。

## 6. 混合文件提交策略（🔴 本 spec 最大风险点）

工作区当前仍有大量脏文件（他会话 G/H/I/J/K/L/M/N 系列、D1 溢出修复残留等）。涉及本 spec 要改的文件：

| 文件 | 并发来源 | 处理 |
|---|---|---|
| `formula_subjects.py` | 他会话未提交 hunk（D6/D2 批已入库后仍脏） | 只挑 D7 一行 hunk |
| `checklist_value_sources.py` | 他会话（591 行，D6 批已入库） | 只挑本批 SPECS/records/prune 各一行 |
| `value_source_field_names.py` | 多会话 | 只挑本批字段 hunk |
| `_impl.py` / `_branches.py` | `consistency_gate` 目录现扫零脏 ⇒ 理论干净 | 改前 `git diff` 确认，若脏则同法 |
| `d5_value_bindings.py` / `d5_linkage_parts.py` | D5 批已入库、现扫干净 | 整文件 add 前确认无新脏 |
| `d2_value_bindings.py` | D2 批已入库 | 同上 |

**统一做法**（照 D4/D5 先例，memory 已记）：暂存本批版本 → `git add <file>` → 立即把工作区还原成含并发 hunk 的版本 → 核对 `git diff --cached` 只含本批 hunk。禁止整文件 `git add` 混合文件。
## 修正记录：任务 7 门禁真库演练校准 blocking 判据（2026-12-17）

> 演练宿主【测试】安徽 `64a7549f`（year=2025），回滚事务、零 commit、零共享库写入（三表 checksum 前后一致，
> 脚本与完整输出 `tmp_d_cycle_gate/db_probe_d_cycle_gate.py` / `db_out.txt`，报告 `tmp_d_cycle_gate/REPORT.md`）。

1. **blocking 不恒 0（核心结论）**：`check_d_cycle_hub_checks` 完整门禁产出 22 项（passed=8 / failed=14；warning=17 /
   blocking=5）。**白名单 `D_CYCLE_BLOCKING_CHECK_IDS` 5 条在真库现值下全部真实不通过且
   severity=blocking / status=failed / would_block=True**——每条都有真库证据（最硬形态），无 D1 批
   「判据写错恒 0」问题。另有注入实验（内存 entries 改值，零 DB 写入）从「不一致」侧二次验证
   D3/D5/D6/D7 注入后仍 failed/blocking；`d7.detail_tb_check` 的库侧写验证因现值已 failed/blocking
   而**无需执行**（实际零条 UPDATE）。
2. **白名单维持初版 5 条不变**：`d3.aging_tb_diff` / `d5.tb_diff` / `d6.tb_diff` / `d7.aging_tb_diff` /
   `d7.detail_tb_check` 全部通过校准。
3. **`d2.tb_gap` 维持不放**：真库现值 passed（一致），其不入白名单的理由是产出方跨
   `d2_note_main`/`d2_extra_checks` 两模块的稳定性未裁决，与 blocking 判据无关；仍标待复核。
4. **severity 二分无越界**：非白名单不通过项（D2 bad_debt / D3 prior / D5 check_balance·oci_diff /
   D6 reversal·writeoff·ecl / D7 cross_validation·debit_split）全部落 warning。
5. **五科目产出统计**：D2 4 条 / D3 2 条 / D5 4 条 / D6 6 条 / D7 6 条（entries 31/21/15/26/28 条，
   tb_rows 3/1/1/4/1 行）。`d7.detail_tb_check` 在 `D7-2-tb-currentAudited` 键缺失时按 parseNum 当 0
   比对（明细合计 861,000 ≠ 0）⇒ 产出 failed/blocking——「键缺失当 0」路径在真库真实走到且判 blocking，
   属预期语义（页面同款）。
6. **附带观察（不属本 spec 修改范围）**：`_impl.check_d_cycle_hub_checks` 的异常兜底会吞掉事务内 SQL 错误
   产出 `d_cycle_hub_checks.exception` 单项——演练脚本首轮因自写 checksum SQL 列名错误触发过一次，
   门禁本体行为正确（异常⇒单项 error、不炸整批）。
## 修正记录：任务 9 验证收口（2026-12-17，回归差集 + 真库刷新 + 真实项目只读核查）
> 差集报告 `tmp_d_cycle_gate/DELTA_REPORT.md`；真库刷新证据 `tmp_d_cycle_gate/refresh_out.txt` /
> `scan_after.txt`；真实项目只读核查 `tmp_d_cycle_gate/real_project_readcheck.txt`（脚本
> `_real_projects_readonly.py`，全程 SELECT、零写入）。

1. **回归差集（9.1/9.2）**：工作区全量 `tests/formula_management` + `tests/formula_hub` +
   `test_consistency_gate.py` + `test_e1_consistency_gate.py`（隔离库 DATABASE_URL）= 66 failed /
   5352 passed / 106 errors；HEAD 基线 worktree 同选集 = 67 failed / 5 errors。按违规集合差集逐簇归因
   （详 DELTA_REPORT.md）：新增红全部归因到①`test_consistency_gate_all_branches_trigger` 整文件 106 个
   setup error（**真实缺陷**：`_branches.py` 分支 `check="d_cycle_hub_checks"` 但 `_impl.py` 方法名是
   `check_d_cycle_hub_checks`，测试 `getattr(gate, f"check_{check}")` 必炸 ⇒ 方法名应为 `check_d_cycle_hub_checks`
   或 BranchSpec 加方法名字段，交波次 4 收尾修）②G1 parity 7 红 = 并发 g-cycle 会话正在改
   `g1.json`/`subject_guard_registry.py`（工作区脏文件、mtime 21:56，非本批）③`test_no_subject_processes_all_registered`
   1 红 = 大批量下偶发（单跑/子集跑均绿，属测试间污染非代码红）④`test_disclosure_warnings_derived_and_unchanged`
   1 红 = D1 参考副本未同步（`FIX_REMAINING_PLAN.md` B 项已登记）。其余 62 条两侧同红 = 隔离库环境红。
   基线独有 10 条转绿 = d3 小修 v1.0.572 入库 + d3 ref_copy 字节守卫。**本批新增红 = 0**（除①外均非本批引入；①属本批波次 4 遗留，见下条）。
2. **🔴 波次 4 遗留缺陷（本条为任务 9 新发现，修复归任务 10 前）**：`_branches.py` 的
   `BranchSpec(check="d_cycle_hub_checks")` 与 `_impl.py` 方法名 `check_d_cycle_hub_checks` 不一致。
   `test_consistency_gate_branches.py`（AST 双射守卫）只扫 branch_id 字符串字面量所以绿，
   但 `test_consistency_gate_all_branches_trigger.py` 按 `check` 名拼方法名 ⇒ 106 个 ERROR。
   修法二选一：把方法改名为 `check_d_cycle_hub_checks`（同时改 `_d_cycle_checks.py` 尾部借用、
   `qc_vr_heatmap._CYCLE_CHECK_MAP["D"]`、`test_consistency_display_snapshots.py` HEATMAP 键、
   `test_d_cycle_gate_branches.py` 三处 `gate.check_d_cycle_hub_checks`），或给 `BranchSpec` 加
   `method` 字段并让 trigger 测试优先取 `method`（改动面更大）。倾向前者（D1/D4 先例方法名都带
   `_checks` 后缀且与 check id 全等）。
3. **【测试】安徽统一刷新（9.3）**：走生产编排 `refresh.run_refresh`（步骤
   `recalc_tb` → `link_workpapers` → `push_formulas`），三步全 completed（7.7s）。
   - `formula_value_provenance` 该项目 D5=68 键 / D7=88 键（刷新前后 distinct 键总数 5079 不变，
     **GONE_KEYS=0**，无键丢失）；本批新键全部落库：D5 `D5-adj:*:change` / `:change-rate`（4 段×2）、
     `D5-4-rows:_aggregate:fairValue`、`D5-4-rows:*:faceValue|discountRate`；D7 `D7-4-debit-rows|credit-rows:_aggregate:rowSum`、
     `D7-5-rows:_aggregate:endBalance|overOneYear|auditDateTransfer|disposal:正常挂账|disposal:应退回`、
     `D7-4-concentration:_aggregate:value`、`D7-7-period-rows:_aggregate:*`。
   - 运行记录 `formula_push_run.detail.checks`：最新一轮 47 条勾稽，其中 D5/D7 共 **10 条全产出**
     （D5 4 条：tb_diff/check_balance/oci_diff ok=False、rate_reasonability ok=True；
     D7 6 条：aging_tb_diff/cross_validation/detail_tb_check/debit_split_diff ok=False、
     credit_split_diff/adjustment_balance ok=True）⇒ D7 六条勾稽在真实链路端到端可用。
     不一致项差异值与任务 7 门禁演练同源（该项目为填充测试数据，勾稽大面积不一致属预期）。
4. **真实项目只读核查（9.3b，用户 2026-12-17 已授权只读）**：共享库 10 个未删除项目，结论——
   - **有 D5/D7 底稿的真实项目 4 个**：重庆医药集团医疗器械 `52c04ed1`、宜宾新健康大药房 `c8621493`、
     重庆和平药房连锁 `2aa00f57`、重药控股安徽 `0ec33ac9`（只有 D7 三张，无 D5）。
   - **四者 TB 1124 全为 0 行**（重药安徽/和平物流 TB 2205 各 1 行）⇒ D5 `tb_diff`、D7 `aging_tb_diff`
     缺锚点侧数据，按宁缺勿造语义不产出或产出 failed；`detail_tb_check` 走 responses 键不查 TB，可产出。
   - **值来源键**：重药安徽 D7=50 键（`D7-adj:aging-*` 审定段，12-11 一次保存），其余三个真实项目 D5/D7 均 0 键
     ——**属预期**：这三个项目的 D5/D7 底稿从未编制过明细行，写入方无从记录（宁缺勿造）。
   - **勾稽产出**：三个真实项目最近推送记录（12-04 / 12-05 / 12-16）`detail.checks` 里 D5/D7 条目为 0，
     因其运行时间早于本批 `d7_extra_checks` 上线；重药安徽 12-16 那轮有 10 条 checks 但无 d5./d7. 前缀条目。
     ⇒ 真实项目的 D7 勾稽产出**尚未验证**，需下次获授权刷新后复扫（本任务只读授权不含刷新）。
   - **无底稿项目**：重庆医药集团（母公司）`76fecd78`、陕西和平物流 `4f6dbc36`、陕西华氏 `a7fc75e5`、
     【测试】C 类一键裁剪 `58ffd3c2` 无 D5/D7 底稿 ⇒ 门禁走 `not_applicable`（无底稿），属预期。
5. **夹具替换（9.4）**：`value_source_keys/d5.txt` 66 → 45 键、`d7.txt` 79 → 82 键，按 9.3 现扫去重生成
   （脚本 `tmp_d_cycle_gate/_rewrite_fixtures.py`，动态行 id `fill-*` / `row-seed-*` 折叠为 `*` 沿用现有先例）。
   D5 键数下降是因为旧夹具里 33 条动态行 id 被折叠成 `*` 通配（`D5-2-rows:*:endAudited` 等），
   新增 12 条为本批新键；D7 新增 5 条（分拆行合计 ×2 + D7-5 三条聚合），删 2 条冗余 `aging-*` 通配
   （已有 8 条具名展开覆盖）。验证 `test_rollout_value_bindings.py` + D5/D7 值来源与勾稽守卫 78 passed。
   **D2 无产出 ⇒ 未新建 `d2.txt`**（任务 5 只做绑定复核，未新增后端值键写入方）。