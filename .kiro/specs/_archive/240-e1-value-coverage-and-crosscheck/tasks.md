# 实施任务：E1 值来源覆盖与勾稽收口

- [x] 1. 核对已转正科目的真实绑定形态，定稿 E1 绑定方案
  - 已读 `d7_value_sources.row_value_records` / `d5_linkage_parts.row_value_records` / `d7_value_bindings`
  - 裁决写进 design.md §3.4「任务 1 裁决」：**逐行显式登记**（同 D7 `_period_parts`），不用 `EACH_ROW`
  - 挂点裁决：`records()` 新增 `elif wp_code == "E1"` 分支 + `prune_prefixes()` 加 E1 条目
  - _需求: R3.1_

- [x] 2. 钉死并实现 E1-1 审定表行级值
- [x] 2.1 新建伴生模块 `formula_hub/e1_adjudication_values.py` 的 `adjudication_records`
  - 行矩阵 12 行按 design §2.1；账项调整复刻 `e1AdjustmentFor`（本地 + 大厅，相加不替换）
  - 审定数 / 变动额 / 变动率按 §2.2 / §2.3；变动率算出 `''` ⇒ 不记该字段
  - 应计利息小计按 §2.4（四子项汇总 + 全零回落）；合计行按 §2.5（`SUMMABLE_KEYS` 五项）
  - _需求: R1.1, R1.2, R1.3, R1.4, R1.5, R1.6, R1.7_

- [x] 2.2 实现 `audited_by_code` 按 §2.6 科目码映射
  - 1002 只取 `bank_principal`；1012 = other_mf + digital；明细行取不到 ⇒ None
  - _需求: R4.1_

- [x] 2.3 单测 `tests/formula_hub/test_e1_adjudication_values.py`（30 例全绿）
  - _需求: R1.*, R4.1_

- [x] 3. E1-3 银行明细行级值（2026-12-24 后补收口）
  - 独立伴生模块 `e1_bank_values.py`；不改推送独占键、不造无人消费的分组记录
  - 真库 7 项目 144 行落库 440 条值来源；公式中心 5 条全部有消费结果
- [x] 3.1 读前端 `useE1BankDetail` 等权威 composable 钉死逐行算法，写进 design.md
  - design §3.2 钉死两 variant / 三 fx 形态、汇率三态、缺/重复 id、空白行与跨表合计口径
  - 纠正交接实现 7 处偏差：分组累加原始列、按 id 反查行、编造 `auditedRmb` 等
  - _需求: R2.1, R2.2_
- [x] 3.2 实现 `bank_detail_records` + 分组合计
  - 行级 `ending` / `audited`；原币权威行另记 `endingRmb`；缺必要输入整行不记
  - 两合计复用 `e1_calc.bank_group_totals`，键为同一条目下 `_aggregate:{principalTotal|otherTotal}`
  - 分组小计放合计 `parts` 供追溯；没有元数据消费者的独立 group-total 记录不落库
  - _需求: R2.1, R2.2, R2.3_
- [x] 3.3 单测覆盖 E1-3 逐行与分组合计
  - 后端定向 7 例 + 前后端夹具对拍 8 例；前端真实 composable 夹具 1 例覆盖两 variant / 三形态 / 缺重复 id / 历史分组
  - 关键口径变异 8/8 KILLED，生产文件字节哈希还原一致
  - _需求: R2.*_

- [x] 4. 勾稽 `e1.adjudication_vs_stored_total`
- [x] 4.1 裁决勾稽条目的挂载位
  - 现扫：E1 元数据 11 个 `logic_check` 条目**无空闲位**；新建条目要改前端 ⇒ 越界
  - 裁决（design §3.5）：进 `EXTRA_CHECK_IDS` **不登记** `CHECK_BINDINGS`
  - 先例实证：`d7_extra_checks` 6 个 id vs `CHECK_BINDINGS` 5 条，`d7.adjustment_balance` 未映射仍运转
  - _需求: R4.4_

- [x] 4.2 在 `e1_extra_checks.py` 追加勾稽实现
  - 容差 0.01 严格小于；任一侧取不到 ⇒ `not_executed`；`warn=False`
  - _需求: R4.1, R4.2, R4.3, R4.5_

- [x] 4.3 单测覆盖勾稽三态与容差边界（5 例 + 1 例「不映射仍产出」反向断言）
  - _需求: R4.2, R4.3_

- [x] 5. 绑定登记与 REALTIME 收口
- [x] 5.1 登记 `BINDINGS`，从 `REALTIME` 移除 9 条
  - E1 `BINDINGS` 3 → 39 条（9 个 meta id × 行矩阵逐行）；`REALTIME` 49 → 40 条
  - _需求: R3.1_

- [x] 5.2 登记 E1-3 的 5 条（2026-12-24）
  - `ending-balance` / `audited` / `fx-convert` 走逐行 `EACH_ROW`；两合计走 `_aggregate` 单值
  - `BINDINGS` 实际 tuple 对象 32 → 37，`REALTIME` 40 → 35（5.1 旧记的 39 混用了 meta id 与行展开计数）
  - 真库夹具与 `test_every_binding_has_a_real_value_source_record` 证明五条均有真实记录，不是假绑定
  - _需求: R3.2_

- [x] 5.3 保留条目的理由改写为真实原因
  - `e1-1.digital-from-detail` → 「本项目没有数字货币明细表数据，取不到期末未审数」
  - `e1-1.accrued-interest-from-detail` → 「本项目没有应计利息测算表数据，取不到分项汇总」
  - _需求: R3.3, R3.4_

- [x] 5.4 更新夹具 `tests/fixtures/value_source_keys/e1.txt`（2026-12-22 晚补完）
  - 陕西华氏一键刷新（job `ddfe1986-fe50-4531-bfaa-1b66a8817274`，28.3 秒，五步全部完成）把
    `E1-adj-rows:*` 写进 `formula_value_provenance`：0 → 48 条（6 行 × 8 个字段）
  - 夹具按刷新后的真库现扫（未软删项目）重生成 **3 → 51 键**，只并入真实存在的键（脚本 `tmp_fm_eval_1222/w_e1fixture.py`）
  - `test_rollout_value_bindings.SUBJECT_MODULES` 纳入 E1 ⇒ E1 每条绑定都必须在真库有记录，否则红
  - 2026-12-24 后补 E1-3：先事务内写入并逐项校验后回滚（新会话确认 0 条恢复），再对同一 7 个真实项目提交
    **440 条**银行明细来源；夹具按未删除真实项目精确重扫 **51 → 479 键**，删除交接代码编造的 `r1/r2` 键
  - _需求: R3.1, R3.2_

- [x] 6. 验证与收口
- [x] 6.1 变异测试（第二版，审定表改调 `e1_calc` 之后重跑）10/10 全部 KILLED
  - M1 合计漏排除「其中」子项 / M2 账项调整改大厅替换本地（打在 `e1_calc`）/ M3 变动率「期初零期末负」改记 0 /
    M4 科目码 1002 加上子项 / M5 宁缺勿造改成照样记 0 / M6 取数分量漏掉大厅调整键 /
    M7 银行分组映射错位（打在 `e1_calc`）/ M8、M9 独占键写回字面量（独占键守卫打红）/
    M10 试算表键改错名（规则对齐断言打红）
  - 出口守卫另跑 3/3 KILLED（去掉 `E1Binding.entry_checks` / 不补 `wp_code` / 吞掉产出）
  - 三个被变异文件还原后 sha256 一致、`py_compile` 通过、无残留片段
    （脚本 `tmp_fm_eval_1222/w_mutate.py`、`w_mutate_outlet.py`）
  - _需求: R1.*, R4.1_

- [x] 6.2 守卫全绿
  - `gen_formula_meta.py --check` exit 0；E1 parity 守卫 279 passed；
    行数门：本批 7 个文件全部未超限（`checklist_value_sources.py` 765/800，
    报的 33 个超限全是本批没碰过的前端文件 = 预存）
  - _需求: R3.*_

- [x] 6.3 真库验证 + 真实刷新 + 浏览器实测
  - 只读：后端逐行汇总 vs 库里已存 `E1-adj-total-{1001,1002,1012}`：**8/8 项目差 0.00**；
    每项目产出 6 行 / 48 条值来源记录（脚本 `tmp_fm_eval_1222/w_prove.py`，输出 `w_prove.txt`）
  - 写（用户点名陕西华氏实测）：一键刷新落库 48 条，见 5.4；之后只重跑推送（job `6cb0cfe8`，
    `recalc_tb` + `push_formulas`）让差异数勾稽进运行记录
  - 无头浏览器（自写脚本 `tmp_fm_eval_1222/w_browser_fm.mjs`，证据 `browser_after_fix/`）：
    E1-1 审定表 9 条新绑定全部带值（合计 112,166,836.03，变动率按比率显示 −418.19% 等）；
    数字货币、应计利息两条显示「页面计算」，悬浮说明是改写后的真实原因；
    差异数修复前「未刷新」→ 修复后「一致 截至 2026-12-22 16:42」；控制台 0 错误、失败请求 0
  - 重构等价性（改调 `e1_calc` 之后）：8/8 项目记录条数、审定合计、按码汇总、tb_diff 是否产出与重构前一致；
    华氏落库 48 条逐条比值与取数分量全部一致（脚本 `w_equiv.py`，输出 `w_equiv.txt`）
  - _需求: R1.1, R4.1_

- [x] 6.4 回归差集
  - 第一轮（立项当天）：`tests/formula_hub/` + `tests/formula_management/` 全量 10153 passed / 422 skipped / 0 failed。
    🔴 这个选集**漏了**顶层 `tests/test_formula_push_*.py`，独占键守卫就在那里，所以没发现它红（见「附带修复三」）
  - 第二轮（2026-12-22 晚，含全部修复）：选集扩到 `formula_hub/` + `formula_management/` +
    `formula_grammar/test_value_none_callers.py` + 64 个 `test_formula_push_*.py`，
    当前工作区 vs HEAD d367e7e09 基线 worktree 同时跑、按用例名做失败集合差集（`tmp_fm_eval_1222/w_junit_diff.txt`）：
    - 当前 **1 failed / 11688 passed / 429 skipped**；基线 3 failed / 11546 passed / 419 skipped
    - **新增红 0**；转绿 2（独占键守卫 = 本批修复；d3 参考副本字节比对 = 基线检出把它转成 CRLF，主树是 LF，内容相同）
    - 两边都红 1：`test_formula_push_note_skip_pg` 类别 A 12 > 8，HEAD 预存（重药安徽 D1 来源底稿未填，棘轮基线陈旧）
    - 当前多出的 skipped 10 条全部是并发会话未跟踪文件 `test_report_template_pair_formula_guard.py` 的 requires PostgreSQL
  - 🔴 环境如实说明：本来要让两轮都指向不存在的隔离库，但回归脚本 `w_regress.ps1` 里设置 `DATABASE_URL` 的那一行
    紧跟在中文注释后，被 PowerShell 5.1 按系统编码读脚本时吞进了注释（另写探针坐实：中文注释后一行的赋值不执行）。
    后台终端本身也不带这个变量 ⇒ 两轮实际是同一环境：conftest 判非 PG、`pg_only` 全部跳过，应用引擎按代码默认值连共享库。
    两轮条件相同，差集结论成立；但 `pg_only` 用例这一轮都没在可用 PG 上跑过（它们覆盖 K1/D4 推送写入、CAS 等，本批未改这些路径）。
    共享库写入核查（全部 1155 个时间戳列，回归 12 分钟窗口 vs 紧前 12 分钟对照，`w_shared_writes2.txt`）：
    除 Metabase 自己的整点重建索引外，只有一条 7 小时前已过期的编辑锁被惰性释放（重药安徽 H1-3，持有人 role_partner）；
    本选集没有任何用例引用编辑锁或该底稿，未能确定是谁触发；`tmp_` 临时 schema 残留 0
  - _需求: 全部_

- [x] 6.5 提交（等用户点头）
  - 2026-12-23 用户「推送」：随本会话推送批提交（分离头 worktree 只挑本会话文件与 hunk；版本号见该提交上的 `v1.0.N` 附注标签）
  - _需求: 全部_

### 任务 3 / 5.2 后补批验收（2026-12-24）

- 算法：前端真实 `useE1BankDetail` 生成夹具，后端逐值对拍 `recalcRow` 六列、
  `calcGroupTotal` 六列及 `crossSheetValues`；前端 27 passed，后端定向 32 passed。
- 真库：7 个有 E1-3 行的真实项目共 144 行（138 `fc-authoritative` / 6 `base-identity`）；事务演练
  产出 440 条并逐键核值，公式中心五条都有值，两个合计与页面跨表键差额均 ≤ 0.01；整批回滚后
  新会话确认恢复 0 条，再执行相同校验后提交 440 条（`tmp_e1_bank/rehearsal.json` / `commit.json`）。
- 浏览器：陕西华氏 E1-3 公式中心显示期末余额 55 行、审定数 55 行、外币折算 53 行、存款本金
  −297,771,168.89、其他货币资金 409,938,004.92；控制台 / page error / 失败请求均 0
  （`tmp_e1_bank/browser/report.json`）。
- 守卫：`gen_formula_meta.py --check --subject E1` 56 条一致；绑定 / catalog parity / 独占键等 211 passed；
  行数门通过；变异 8/8 KILLED 且字节级还原。候选与干净 HEAD f854beefa 的共同回归选集均
  **358 passed / 0 failed**，新增红 0；本批新增测试另行全绿。扩大的 1.1 万级选集曾跑到 98% 后
  触发 10 分钟超时且无完成摘要，不作为通过证据，也没有据此放宽或跳过任何断言。
- 提交 / 推送：本批只从分离头 worktree 挑 E1 文件提交，版本以提交上的 `v1.0.N` 附注标签为权威。

---

## 附带修复：一条恒不产出的勾稽（不在原计划内，实施中现扫发现）

**缺陷**：`e1_extra_checks._adjudication_total_ending` 自带一份审定合计算法副本，且要求
`_CROSS_KEYS`（含 `E1-digital-opening-unaudited` / `E1-digital-total-unaudited`）**全部非空**才出值。

**影响实证**：真库 8 个有 E1 底稿的项目**全都没有**这两个键（企业无数字货币业务是常态）
⇒ `e1.tb_diff` 在 **8/8 项目恒 `not_executed`**，而它正在一致性门禁的 blocking 白名单
（`consistency_gate/_e1_cycle_checks.E1_CYCLE_BLOCKING_CHECK_IDS`）—— 恒不产出的门禁等于没门禁。
连带四条勾稽在 8 个项目全部零产出（探针输出 `tmp_fm_eval_1222/w_prove.txt` 第一版）。

**修法**：口径改「行级宁缺勿造」（缺某行就不计该行，与前端 `parseNum(undefined) === 0` 等效；
一行都没有才 `None`），实现收敛到 `e1_adjudication_values.total_ending_audited` 一处，消除重复副本。

**验证**：修复后真库 **8/8 → 7/8 正常产出**（唯一剩的「重庆医药（集团）股份」没有
`E1-adj-tb-amount-ending` 键，`not_executed` 是正确行为）；7 个产出的全部 `ok=True diff=0.0`。
旧测试 `test_tb_diff_missing_cross_key_skipped` 按有意行为变更改写为
`test_tb_diff_still_produced_without_digital_keys`，并补 `test_tb_diff_skipped_when_no_adjudication_row_at_all`
守住宁缺勿造底线没被这次放宽破坏。

## 本批交付边界（2026-12-24 后补批完成后更新）

| 已完成 | 有意保留 |
|---|---|
| E1-1 审定表 9 个 meta id 转值绑定 | `e1-1.digital-from-detail` / `accrued-interest-from-detail`：真实项目无对应明细，保留 REALTIME |
| E1-3 银行明细 5 条转值绑定；7 项目 440 条来源已落库 | E1-3 对账单差异 / 函证差异：后端未存差异结果，保留 REALTIME |
| 新勾稽 `e1.adjudication_vs_stored_total` + 修活 `e1.tb_diff` | 缺 id / 重复 id / 外币待录入行不造行级来源，仍计入页面合计 |
| 公式中心出口、独占键、真库、前后端对拍、浏览器均验证 | 独立分组小计无 meta 消费方，不落孤儿值；通过合计 `parts` 追溯 |
| spec 24/24；本批提交推送证据见任务 6.5 后补记录 | — |

## 附带产物：门禁勾稽活性巡检（不在原计划内）

`backend/scripts/check/check_gate_check_liveness.py`（只读，exit 0 / 2 恒死 / 3 真库不可达）。

**动机**：上面那条恒不产出的勾稽是盘点时**偶然**读代码发现的，平台既有守卫一条都查不出
「某条勾稽在全部真实项目从未产出」。各循环 spec 当年都做过「真库演练校准 blocking 白名单」，
但演练是一次性的、数据一变就失效，没有常设复检。

**做法**：逐项目走**生产路径** `build_*_cycle_check`（与门禁 `_impl` 同一函数，entries / tb_rows
全由它自己装配），统计每条勾稽在多少真实项目产出。

**判据被自己的探针连纠三次**（教训本身要记）：

| 版本 | 判据 | 结果 | 错在哪 |
|---|---|---|---|
| v1 | 直调 `check_producer(entries, None)` | 报 21 条恒死 | `tb_rows=None` ⇒ 全部 `tb_diff` 族取不到试算表侧，**假警报** |
| v2 | 改走 `build_*`，用「有产出的项目数」判跑没跑 | 报 20 条「门禁没跑起来」 | F1/I1 实测 entries 有 2~5 个键 = 跑起来了，只是返回 0 个 CheckItem ⇒ 把「跑了但零产出」误标成「没跑」 |
| v3 | 分开统计 `ran`（拿到 entries）/ `hosts`（有产出） | 16 条「跑了但从不产出」 | ✓ 与逐模块手工复核一致 |

**首次巡检结果**（8 个真实项目 / 30 条 blocking 白名单 / 覆盖 24 条）：

- ✅ 活着 6 条：`d3.aging_tb_diff` 4/7 · `d5.tb_diff` 1/6 · `d6.tb_diff` 1/6 ·
  **`e1.tb_diff` 7/8（本批修活）** · `h1.tb_diff` 3/3 · `k1.tb_reconciliation` 7/7
- 🔴 跑了但从不产出 **16 条**：D7 2 条 / F 3 条 / G 3 条 / H2 1 条 / I 5 条 / M6 1 条 / N4 1 条
- ⬜ 巡检未覆盖 6 条（D1 4 / D4 2，两模块门禁入口形态不同，需补 `_BUILDERS`）

**结论**：签字 / 导出前的质量门禁在真实项目里约 2/3 是摆设。这比「86% 条目是 REALTIME」
严重得多 —— 后者只是公式中心少显示一个值，前者是质量门禁没在把关。

**未做**：逐条排查那 16 条的零产出根因（大概率同 E1：判据要求了企业未必有的键）；
补 D1/D4 入口到 30/30；挂定时巡检（需真库，不适合 CI）。

**第四版（同日晚，逐条排查完成；更正上面「约 2/3 是摆设」的结论，未提交）**

v3 的分母把「底稿只有公式推送写的试算表数、审计师从没编制」也算成「跑起来了」。

| 版本 | 判据 | 结果 | 错在哪 |
|---|---|---|---|
| v4 | 再按「底稿有推送独占键以外的数据」（`owned_item_ids`）分出「编制过」与「只有推送锚点」；D1/D4 按 `load_d*_gate_inputs` 接入 | 编制过但从不产出 1 条（n4） | ✓ 与逐条排查一致，覆盖 30/30 |

- 14 条是底稿未编制（d7×2 / f3 / f5 / g1 / g4 / g5 / h2 / i1~i4 / i6 / m6），不是判据缺陷：在填过数据的已删【测试】项目上都能产出。
- `f1.tb_diff` 是代码缺陷，已修：照页面取数顺序（手工值优先，否则 F1-2 明细按段聚合；试算表数页面保存值优先，否则推送键 `F1-1-tb-amount`），真库 7/7 产出且一致。
- `n4.detail_cross_validation` 是边界：和平药房 N4-1 编制了、N4-2 明细页从没编辑过，右值缺，不产出是对的。
- 同型排查另修 3 处编制后才会暴露的问题：`d7.detail_tb_check` 右值键全仓无写入方、`m6` 左右值取错、`i6` 标量优先取到旧值。
- D1/D4 覆盖后都有产出。

**结论更正**：拦截勾稽本身大体是活的。真正的问题在控制口径：「未执行」走 `_not_executed` 默认 warning，enforce 模式下也不拦，
且默认 observe；真库 27 个「科目 × 项目」底稿未编制但试算表有余额，9 个超过整体重要性。全文 `tmp_dead_gate_1222/REPORT.md`。

## 附带修复二：E1 勾稽从来没进过运行记录（2026-12-22 浏览器实测查出）

**现象**：陕西华氏 E1 公式中心「差异数」显示「未刷新」，刷新后仍是。

**根因**：`formula_push/bindings/e1.py` 的 `E1Binding` 没有 `entry_checks` 方法。引擎
`results.record_entry_checks` 用 `getattr(binding, "entry_checks", 空)` 取，拿不到就当没有勾稽
⇒ `formula_push_run.detail.checks` 从来没有 E1 条目 ⇒ 公式中心 E1 勾稽在**所有项目**都显示「未刷新」。
E1 的 `check_producer` 自 2026-12-17 就登记了。一致性门禁走另一条路径（`build_e1_cycle_check` 直接调 producer），
不受影响，所以门禁实测和活性巡检都发现不了。

**同型第三次**：H 系 balance_adj 族（h-cycle spec 补）、K1Binding（jk-cycle spec 补）、E1Binding（本次补）。
前两次都只修了当事科目，没有全量守卫，所以第三次照样漏。

**修法**：
- `E1Binding.entry_checks` 照 K1 / note_direct 同语义补上（`tb_rows=None`：E1 勾稽的试算平衡表数读推送写入的条目）
- 新守卫 `tests/formula_hub/test_check_producer_outlets.py`（43 例）：对 `SUBJECTS` 里每个登记了 `check_producer` 的科目，
  断言它的推送 binding 有 `entry_checks` 出口；现扫 37 个科目里只有 E1 缺
- 生产风险已核：`record_entry_checks` 把异常吞掉只记日志，勾稽出错不会拖垮推送写入

**验证**：出口变异 3/3 KILLED；华氏只重跑推送后运行记录含 `e1.tb_diff ok diff 0.0`，浏览器显示「一致 截至 16:42」。

## 附带修复三：独占键守卫自 2026-12-17 起就是红的

**现象**：全量回归里 `tests/test_formula_push_owned_keys_baseline.py::test_e1_owned_key_references_only_in_baseline` 红。

**归因**：守卫扫 `app/`（推送层除外）里字符串字面量等于 E1 推送独占键的文件，只许基线两份文件出现。
`e1_extra_checks.py`（2026-12-17 提交 d836abbdf）写了 `E1-adj-tb-amount-ending` 等字面量，从那天起就红；
本批新文件 `e1_adjudication_values.py` 又加了一份。两个文件都只读不写 `checklist_responses`。
这个守卫不在 `formula_hub` / `formula_management` 目录下，之前的回归选集没覆盖到它，所以 6.4 当时报零失败。

**修法**（不加基线、不删守卫）：
- 推送层 `e1_calc` 补三个公开名：`TB_AMOUNT_ENDING_KEY`、`BANK_GROUP_OF_ITEM`、`ACCRUED_CHILDREN`（原私有 `_ACCRUED_CHILDREN`），
  两个键函数 `local_adj_key` / `manual_unadj_key`；`e1_calc` 内部原有字面量改调它们（行为不变，对拍夹具守卫）
- `e1_adjudication_values`：逐行未审 / 调整 / 审定数**直接调** `e1_calc.adjudication_row`（已与前端逐值对拍），
  删掉自带的重复实现（文件 359 → 294 行）；本模块只保留「这行有没有输入」判定、变动额 / 变动率、合计行
- `e1_extra_checks`：条目名改从 `e1_calc` 取；删掉已无调用方的 `_CROSS_KEYS` / `_HALL_ADJ_KEYS`，
  门禁测试 `test_e1_cycle_gate_branches` 改用 `e1_calc` 的键函数组装输入
- 新增 2 例：`audited_by_code` 与 `e1_calc.adjudicated_total` 逐码一致；试算表键 == 推送规则 `E1.tb_amount.ending` 的目标条目

**验证**：守卫转绿；E1 相关 10 个测试文件 357 passed；变异第二版 10/10（见 6.1）；
重构前后 8 个真实项目结果逐项一致、华氏 48 条落库值与取数分量逐条一致（见 6.3）。

## 同批附带（不属本 spec 需求）：K1 / K2 值绑定补登

用户「直接修复」：`k1_value_bindings` BINDINGS 2→6、`k2_value_bindings` 0→1，`k2.txt` 夹具 2→4 键，
`test_rollout_value_bindings` 纳入 K1/K2。口径核对、有意不绑的键、验证明细见 `tmp_fm_eval_1222/ROI_TABLE.md` 第十节。
浏览器（华氏）：K1 两条显示 266,734,721.92 / 0.00 / 266,734,721.92；K2 合计显示「无记录」（华氏没有 K2 明细行，正确）。
副作用如实记录：打开 K1 页面让页面自动保存了 9 个默认标签键（组合行名 + `receivable-count`），触发一次推送、写入 0 格，未改金额。


## 归档前文档勘误（2026-12-24）

- 任务 5.1 的对象计数应为 `BINDINGS 3 → 32`；原“3 → 39”把 9 个 meta id 展开的行绑定数与 tuple 对象数混用了。后续任务 5.2 再由 32 → 37。
- 任务 6.5 的实际推送证据：commit `653b4bcb6`，附注标签 `v1.0.676`。
- requirements 的 R2.2 / R4.3 / R4.4 以文末“实施裁决修订”为准；代码与测试已按该口径交付。
