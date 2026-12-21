# 需求：D 循环公式管理第二档统一收口（D2 / D3 / D5 / D6 / D7 + 门禁）

> 用户 2026-12-17 裁定：「立spec，整个D循环都要合批的」⇒ 不逐科目各立一个 spec，D 循环剩余缺口统一规划、分批实施。
> 依据三份只读体检报告（均 2026-12-17 现扫，非记忆）：`tmp_d3_vs_d1_gap_analysis/REPORT.md` · `tmp_d6_formula_review/REPORT.md` · `tmp_d7_formula_review/REPORT.md`，另 D2 见 `tmp_d2_formula_review/REPORT.md`。

## 背景：D 循环现状（2026-12-17 二次现扫，HEAD = v1.0.585）

| 科目 | 元数据 | 值绑定 id | 勾稽 CHECK_BINDINGS | REALTIME | check_producer | consistency_gate 分支 |
|---|---|---|---|---|---|---|
| D1 应收票据 | 84 | 78 | 20 | 6 | ✅ | ✅（`_d1_checks`） |
| D2 应收账款 | 61 | ~14 | 4（tb_gap + 批 8 三条） | 43 | ✅ `d2_extra_checks` | ❌ |
| D3 预收账款 | 33 | 21 | 2 | 10 | ✅ `d3_aging_tb_check` | ❌ |
| D4 营业收入 | 57 | 30 | 10 | 36 | ✅ `d4_extra_checks` | ✅（`check_d4_revenue_hub_checks`） |
| D5 应收款项融资 | 22 | — | 4 | 5 | ✅ `d5_extra_checks` | ❌ |
| D6 合同资产 | 36 | 16 | 6 | 14 | ✅ `d6_extra_checks`（v1.0.576 已入库） | ❌ |
| D7 合同负债 | 30 | 9 | **0** | 21 | ❌ | ❌ |

**两类缺口，性质不同**：

1. **勾稽产出缺口（只剩 D7）**：D6 已于 v1.0.576 收口；D7 仍 `CHECK_BINDINGS` 为空、无 `check_producer`、无勾稽伴生模块。D 循环只剩这一个科目为零。
2. **门禁接入缺口（D2 / D3 / D5 / D6 / D7）**：`consistency_gate` 现只有 D1、D4 两条 D 循环分支（`_branches.py` 现扫确认，目录零脏文件、无人在改），其余五个科目即使有勾稽产出，签字 / 导出包检查也看不到。D3 体检已指出「宜考虑 D 循环统一批次避免三改 `_impl.py`」。

**已立 spec 的边界**（本 spec 与之互补，不重复实施）：

- ~~`d6-value-coverage-and-crosscheck`~~（**2026-12-17 已全部实施并推送 53ac91490 / v1.0.576**）：D6 勾稽 6 条 + ECL/转回核销值来源伴生 `checklist_d6_details.py` + 守卫，均已入库。本 spec 的 R0 从「吸收重做」改为「只做归档收口」（见 §R0）。
- `d3-value-coverage-and-crosscheck`（8/8 已收口）：D3 带值转正与勾稽口径，已完成，本 spec 只做其明确排除的门禁部分。另「D3 小修两项」已于 v1.0.572 推送（`d3-1.change-rate` 转正 + source 去模块名），D3 值绑定 21 / REALTIME 10。
- `d4-value-coverage-and-gate-closure`（17/17 已推送 v1.0.570；批 D 勾稽 4→10 条另经在途批收口）：D4 值覆盖与门禁，已完成。
- D2 批（v1.0.578 / 37adac4fd 已推送）：`d2_extra_checks.py` 勾稽 3 条（`d2.tb_gap` 委托 + `d2.vs_d2_2` + `d2.bad_debt_vs_d2_9`）+ **D2-7 覆盖率分母转后端**（coverageRatio 全链，含 `get_active_filter` 整事务回滚根因修复、`aggregate_period_movement` 加 strict）+ `d2-4.balance-check`（第 4 条勾稽）。⇒ 本 spec tasks 6 的三条候选中 **D2-7 已做掉、D2-4 借贷平衡已做掉**，仅剩 D2-12 质押比例分母与 D2-2 未分类 loose_hint 两条待核实现状。

## 需求

### R0 D6 独立 spec 归档收口（合批的最初动作已消失）

`d6-value-coverage-and-crosscheck` 任务 1~7 已全部实施推送（53ac91490 / v1.0.576，D6 勾稽 6 条 + CHECK_BINDINGS 0→6 + REALTIME 26→14 + 伴生 `checklist_d6_details.py`）。本 spec 不再吸收其实施范围，**只剩三件收口事**：

1. 该 spec 目录归档 `_archive/`（编号顺延），INDEX 注明「由 d-cycle-formula-second-tier-closure 承接归档」。
2. CATALOG 重新生成（新归档目录须补 OVERRIDES，否则落「未归类」——memory 已记教训）。
3. 核实该批遗留项归属：INDEX 该行写「任务 7 收尾=本批提交推送」而 tasks.md 任务 7 已标 `[x]`——以实际 git 历史为准（53ac91490 即任务 7 产物），归档时在 tasks.md 备注一行实际提交号即可，不改历史勾选。

🔴 **禁止重复实施 D6 批**：`d6_extra_checks.py` / `checklist_d6_details.py` / `d6_value_bindings` 均已在库，任何「新建」措辞的任务都已失效。

### R1 勾稽产出补齐（只剩 D7）

**D6 批已消失**：`d6_extra_checks.py` 6 条勾稽（`tb_reconciliation` / `reversal_vs_d6_3` / `writeoff_vs_d6_3` / `ecl_vs_impairment` / `check_balance` / `tb_diff`）已随 v1.0.576 入库，本 spec 不重建、不改口径；`note.percentage` 国企版在该批已核实「国企版无占比列」不扩（见其 tasks 备注），同样不做。

**D7 批**：照同一样板建 `d7_extra_checks.py`，**6 条勾稽口径已于 2026-12-17 逐条读前端 composable 核实钉死**（证据 `tmp_d_cycle_verification/D7_FACTS.md`，详表见 design §2）：

| check_id | 口径（前端权威式） | 容差 | 出处 |
|---|---|---|---|
| `d7.aging_tb_diff` | `model.aging.total.current.audited − trialBalanceAmount` | `< 0.005` | `useD7Adjudication.ts:115,159` |
| `d7.cross_validation` | `nature.subtotal.current.audited − aging.total.current.audited`（两个独立模型段，非恒真） | `<= 0.01` | `useD7Adjudication.ts:163-168` |
| `d7.detail_tb_check` | D7-2 明细 total vs responses 键 `D7-2-tb-priorAudited`/`D7-2-tb-currentAudited`（不查 TB 表） | `< 0.005` | `useD7Detail.ts:283-288` |
| `d7.debit_split_diff` | `D7-4-debit-total − Σ rows[].amount` | `< 0.005` | `useD7Analysis.ts:130` |
| `d7.credit_split_diff` | 贷方同型 | `< 0.005` | `useD7Analysis.ts:160` |
| `d7.adjustment_balance` | `Σ D7-3-rows[].debitAmount − Σ creditAmount` | `<= 0.01` | `useD7Adjustment.ts:137-139` |

🔴 **核实推翻了三处初稿假设**：①前端**无期初** TB 权威（只有 `trialBalance.current`）⇒ 删 `aging_tb_diff_prior`；②`cross_validation` 比的是 nature/aging 两个可独立覆盖的模型段 ⇒ **不是恒真，要建**（容差 0.01）；③split-diff 方向是 `total − Σrows`（初稿写反）。容差逐条不同，勿抽成单一常量。

两批共同要求：全部 `warn=False`、缺数据不产出（三态之一）、金额 round 2、diff 符号统一「本表 − 对方」、挂 `formula_subjects.SUBJECTS[...].check_producer`、`CHECK_BINDINGS` 登记同数条映射并删除对应 REALTIME 条目。

### R2 值来源转正（D7 为主，D5 三条补入；D6 批已入库、D2 批已缩窄）

**D5 三条（2026-12-17 用户裁定「勾稽接门禁 + 3 条 REALTIME 转正」立项，D5 vs D1 复盘产出）**：D5 现 22 条元数据 = 13 绑定 + 4 勾稽 + 5 REALTIME，覆盖完备无漏网；但下列三条后端两侧数据都在，属「宁缺勿造」前提已变、应转正：

| 条目 | 值键（拟） | 写入方落点 | 口径 |
|---|---|---|---|
| `d5-4.fair-value-total` | `D5-4-rows:total:fairValue` | `checklist_value_sources._compute_d5_fair_value` 补聚合记录 | Σ逐行公允价值；无行不记 |
| `d5-1.change-amount` | `D5-adj:<row>:change` | `d5_linkage_parts.all_records` 按 `_CATEGORY_ROWS`/`_OCI`/`_FV_TOTAL`/`subtotal` 各行补 | current-aud − prior-aud；缺一侧不记 |
| `d5-1.change-rate` | `D5-adj:<row>:change-rate` | 同上 | change ÷ prior-aud；\|prior-aud\|<0.005 **不记**（前端显示「—」，禁记 0 冒充 0%）；实现照 D3 小修先例复用 `d1_value_sources.template_change_rate`（round 4，同一函数跨科目复用） |

🔴 小数位与前端权威逐一对齐（比率 4 位、金额 round 2，同 `useD5FormulaEngine.calcChangeRate` / `useAuditSheetTable.changeRate` 口径）。转正后 D5 REALTIME 5→2，保留 `d5-3.approved-adjustment-bringin`（带入金额已在明细行调整列，单独记会重复）与 `note.impairment-end`（附注动态行页面现算，`useD5Disclosure` 已有「加载即补算落库」逻辑，动它收益低风险高）。

**D7**：13 条 REALTIME 可转正（`tmp_d7_formula_review/REPORT.md` §三 A 类），按数据形态分三组实施：
- **聚合组**（照 `checklist_aggregates` 现有 D7-3 / D7-7 聚合器样板）：`D7-4-debit-rows` / `D7-4-credit-rows` 行合计（解锁 debit/credit-split-diff 与 top10 分母）、`D7-5-rows` 三条（小计 / 账龄超 1 年合计 / 处置结论分组计数）。
- **勾稽组**：D7-1 变动额 / 变动率 / 交叉验证随 R1 的勾稽产出转（不必单独建值键）。
- **逐行组（可选）**：`D7-2-rows` 期初未审 / 期末未审 / 期末审定三值键，照 D5-2 `row_value_records` 模式（`d5_linkage_parts.row_value_records`）。🔴 值须从原始行按 `recalc_row` 同式现算（D5 教训：取模型列会全 0）。

预期：REALTIME 21 → 约 8，带值覆盖 30% → 约 73%。保留 REALTIME 的约 6 条（跨科目 D4 收入勾稽、只记非 0 调整导致固定段时断、D7-6 / D7-7 低优先表）理由保持平实中文。

**D2 剩余转正项（v1.0.578 后缩窄为两条 + 复核一条）**：原三条候选中 D2-7 覆盖率分母已由 v1.0.578 做掉（coverageRatio 全链，`tb_balance_rollup` 取 1122 借方 + strict 根因修复）、D2-4 借贷平衡已随第 4 条勾稽 `d2-4.balance-check` 收口 ⇒ 本 spec 只处理：**①D2-12 质押比例分母复核**（`D2-adj:total:current-aud` 聚合器是否已产出 `pledgeRatio` 绑定，v1.0.578 备注称 pledgeRatio 分母已在 HEAD——开工先现扫确认，已做则只验收）；**②D2-2 未分类 loose_hint**（后端已算无条目承接）。D2 REALTIME 现 43 条（61 = 绑定 ~14 + 勾稽 4 + 43），转正基数按开工时现扫值。D2 勾稽文件 `d2_extra_checks.py` 已入库，本 spec 不动。

### R3 门禁统一接入（consistency_gate，D 循环一次改完）

在 `consistency_gate` 建 D 循环统一分支，一次把 D2 / D3 / D5 / D6 / D7 五个科目的公式中心勾稽产出接进签字 / 导出包检查：

- 照 `d1-checks-consistency-gate` 的 `_d1_checks.py` + `_d1_gate_mixin.py` 伴生形态，建 `_d_cycle_checks.py`（一个伴生模块承载五个科目，避免五个科目各写一个模块 + 各改一次 `_impl.py`）。
- 只读消费各科目 `subject_checks` 产出（与 D1 批同样的「entries 叠加层 + tb_rows 推送同款」装配方式）。
- `_branches.py` 补对应分支（每科目 4 态：nodata / 未编制 / 空产出 / exception）。
- dashboard 映射补 D 循环条目。
- 🔴 **blocking 判据必须走金额型白名单**（照 D1 批教训：曾改成「warn=True 不通过即 blocking」，真库演练证明该判据 blocking 恒 0，最终回退白名单）；白名单只放金额勾稽，且**上线前须在真库演练校准**（D1 经验：`tmp_d1_review_probe/db_out6/7.txt`）。

## 验收

1. **勾稽**：D7 五~六条产出可用（D6 六条已在库、不重建）；`gen_formula_meta.py --subject D7 --check` exit 0；parity 守卫绑定完备性绿；新守卫 `test_d7_extra_checks.py`（照 D5/D6 样板：每条勾稽 一致 / 不一致 / 缺数据 3 例 + 边界容差）全绿；**变异反证**（改容差 / 改锚点 / 去掉排除条件）必须打红。
2. **值来源**：D7 转正后 REALTIME ≤ 8 条、**D5 三条转正后 REALTIME 5→2**、D2 剩余项按开工现扫（≥1 条做或验收）；宁缺勿造分支（分母 ≤0 / 无行 / 值为 0 / 期初审定为 0）各有用例；夹具 `value_source_keys/d{5,7}.txt` 按现扫替换（禁写死；d5.txt 现 57 键转正后预计 ~61；d7.txt 现 71 键；**d2.txt 不存在**——若做 D2 值键须新建，勿误以为「替换」）。
3. **门禁**：D 循环五科目分支接入，observe 模式真库演练出报告；blocking 白名单条目逐条有真库证据；`_impl.py` 只改一处（统一分支）。
4. **回归差集**：`tests/formula_management` + `tests/formula_hub` + consistency_gate 全套，对 HEAD 基线 worktree 做失败集合**按违规集合**差集（新增红 = 0；开工时先记基线红清单——若工作区仍有他会话未提交脏文件，红须先归因再判差集，不能只写「D1 域既有红」一条）。
5. **真库 + 浏览器实测**：【测试】安徽（64a7549f，D7 宿主 bc8a0162 / D6 宿主 92f417c8）统一刷新后现扫 `formula_value_provenance` 新键 + 运行记录 `detail.checks` 产出；无头浏览器脚本（自写、端口隔离，见 memory 多会话铁律）实测公式中心显示，0 console error。
6. **提交**：只挑本批文件（`formula_subjects.py` / `checklist_value_sources.py` / `_impl.py` 等混合文件按 hunk 挑，须逐文件核对无并发会话 hunk 泄漏）；INDEX 统计行 chore；push_version 推 dev1.0。
7. **归档**：D6 独立 spec 目录归档 `_archive/`、INDEX/CATALOG 同步、memory 锚点更新（R0 三件收口事全部完成）。

## 明确不做

- **D1 / D4 / D6 不动**：三科目标杆已收口（D1 8/8 门禁已接、D4 17/17 已推送、D6 勾稽+值来源 v1.0.576 已入库）。
- **真实项目刷新**（重药安徽 0ec33ac9 等）：用户 2026-12-17 已授权**只读核查**（探测 D5/D7 底稿与科目存在性、核对勾稽产出是否合理）；**写入刷新产物仍须逐次确认**，不在本 spec 自行做。
- **跨科目勾稽**（如 `d7-4.d4-revenue-reconcile` 需取 D4 审定数）留 REALTIME，理由已如实告知审计员。
- **逐行三值键的 D7-6 / D7-7**（关联方 / 抽凭期后结转）：落库行有，但属裁剪边缘表、收益低，留拍板。
- **D6-1 / D7-1 动态展开固定键转正**：区块按合同类型 / 款项性质动态展开，固定键难登记，留拍板（原 D6 spec 同裁定）。
- **D2 迁徙率口径争议**（D2-8 三年平均固定除 3 vs D2-10 `filter(r>0)` 后平均）：疑似真实缺陷但须业务定口径，不在本 spec 修，登记待用户裁定。
- **`wp_formula.py` 行数上限**（1534→2048 软限）：拆伴生另议，与 D 循环公式内容无关。
- **非 D 循环科目**（E1 / F / G~N）：属 `formula-center-subject-rollout` 范围。