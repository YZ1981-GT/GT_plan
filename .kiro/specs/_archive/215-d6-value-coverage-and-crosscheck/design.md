# 设计：D6 公式管理第二档

> 依据 spec 铁律「设计阶段必做现状 grep 确认」：以下所有锚点均为 2026-12-17 现扫（`tmp_d6_formula_review/REPORT.md` §六验证记录），非记忆。

## 0. 现状确认（grep 结论）

| 项 | 现状 | 结论 |
|---|---|---|
| D6 勾稽 | `d6_value_bindings.CHECK_BINDINGS = {}`；`formula_subjects.SUBJECTS["D6"]` 无 check_producer；`consistency_gate/*` 无 D6 引用 | 从零建，无重叠裁决问题（旧体系 A 无 D6 检查） |
| `checklist_value_sources.SPECS["D6"]` | 空数组 `[]`（docstring 注明 D6-6 是聚合见 `_aggregate_d6_ratio`） | 加 ECL 行级 + D6-9 聚合 + 抽样进度 |
| 行数门 | `checklist_value_sources.py` 约 790~792 / 上限 800（D3 伴生已抽） | **本批写入方一律放伴生**，主文件只动 SPECS 引用与 prune 分支各 1 行 |
| D6-8 数据形态 | `D6-8-single-rows`（平铺行）+ `D6-8-groups`（组合嵌套 rows，行含 rowId/segmentKey/agingBand/auditedBalance/lossRate/expectedProvision/bookBalance/difference） | 嵌套展开需专门读法；行键用 rowId（segmentKey 测试数据为空串） |
| D6-9 数据形态 | `D6-9-reversal-rows`（reversalAmount）/ `D6-9-writeoff-rows`（writeoffAmount），已落库 | 纯聚合 |
| D6-4 数据形态 | `D6-4-rows`（debitAmount/creditAmount），已落库 | 借贷平衡聚合，同 `d5_extra_checks.check_balance_check` 完全同型 |
| 试算表行 | 推送同款 `note_direct.code_note_rows` 可用；`D6-1-tb-amount` 手工格存在（【测试】安徽 270000） | tb_diff 勾稽可照 `d5_extra_checks.tb_diff_check`；科目锚 = 1141 − 1142 − 1231-05（`table_linkage.ADJUSTMENT_LINKED["D6"]` 同三码） |
| note.percentage | JSDoc `@sheet 附注上市`；国企版 (1)(2) 子节由 `soeSections` 派生、无独立占比条目 | R3 补条目 |
| 并发占用 | `formula_subjects.py` 07:19 被批 7 会话改过（未提交）；D6 段本批**追加 check_producer 一行**，提交时只挑本 hunk | 混合文件处理照 D4/D5 先例（暂存档2版本→add→还原工作区） |

## 1. 架构与文件清单

```
backend/app/services/formula_hub/
  d6_extra_checks.py            新建：6 条勾稽纯函数 + subject_checks 入口（照 d5_extra_checks.py）
  checklist_d6_details.py       新建（伴生）：_compute_d6_ecl 行级规格 + D6-9 两条聚合 + 抽样进度聚合
  checklist_value_sources.py    只动：SPECS["D6"] 填引用、records() D6 分支追加聚合调用、prune 补 item
  formula_subjects.py           只动：SUBJECTS["D6"] 加 check_producer="…d6_extra_checks:subject_checks"
  d6_value_bindings.py          BINDINGS 补 6~8 条；CHECK_BINDINGS 补 6 条；REALTIME 删 6~8 条
backend/scripts/gen/gen_formula_meta.py  不动（R3 改的是 JSDoc @sheet，不是 CONFIGS）
audit-platform/frontend/.../composables/useD6EclCalculation.ts   R3：@sheet 扩国企（或补条目声明）
backend/tests/formula_management/test_d6_extra_checks.py         新建：勾稽单测 + 变异反证
backend/tests/fixtures/value_source_keys/d6.txt                   重扫替换（统一刷新后现扫）
```

前端页面/公式逻辑**零改动**（全部是后端补写入方 + R3 一处 JSDoc）。

## 2. 勾稽口径细则（R1）

全部 `warn=False`、两侧缺一无从比较不产出、金额 round 2、diff 符号 = 「本表 − 对方」。

1. `d6.tb_reconciliation`：`model["provision"]["total"]["current"]["audited"]`（= 小计 − 扣减，见 d6_adjudication._block 的 total 定义）**与前端不同**——前端 PIN 钉的是 `blockTotals.block2.subtotal`（扣减前）。后端用 `model["provision"]["subtotal"]["current"]["audited"]` 对齐页面。D6-3 无行不产出。
2. `d6.reversal_vs_d6_3`：Σ`D6-9-reversal-rows[].reversalAmount` − Σ`D6-3-rows[].reversal`，`< 0.01` 通过（页面同式；两区任一为空不产出）。
3. `d6.writeoff_vs_d6_3`：ΣwriteoffAmount − Σ`D6-3-rows[].writeOff`。
4. `d6.ecl_vs_impairment`：D6-8 应计提合计（单项 ΣexpectedProvision + 组合各段 Σ，排除 `archived` 行——与 `d6_disclosure_extract.build_groups_end` 同口径）− D6-3 坏账小计（同 1 的 subtotal），`|diff| > 1` ⇒ ok=False（页面「差异>1元视为重大」）。
5. `d6.check_balance`：ΣdebitAmount − ΣcreditAmount（`D6-4-rows`），`|diff| < 0.01`；无行不产出。
6. `d6.tb_diff`：净值合计期末审定（`model["net"]["total"]["current"]["audited"]`）− tb；tb 取法 = 手工格 `D6-1-tb-amount` 非空优先，否则 tb_rows 1141−1142−1231-05 三码合成（`code_note_rows` 逐码 ending 求和；试算表不可用不产出）。`|diff| < 0.01`。D6-2 无行不产出（同 `gap_reason`）。

## 3. 值来源键设计（R2/R3）

- ECL 行级（伴生模块 `compute` 规格，照 `ChecklistSpec`）：
  - `D6-8-single-rows` 每行记 `expectedProvision` / `difference`（fields 缺或非数值不记）。
  - `D6-8-groups` 展开嵌套 rows（跳过 `archived`），键 `D6-8-groups:{组合名或rowId}:{rowId}:{field}`——嵌套结构的 rowId 全局唯一性已核实（`fill-d68-g1-0` 形态），键用 `D6-8-groups:{rowId}:{field}` 两段即可（组合名进 label 不进键，避免中文键漂移）。
  - `expectedProvision = round(auditedBalance × lossRate, 2)`（与前端 `calcExpectedProvision` 同）；`difference = expectedProvision − bookBalance`。
- D6-9 聚合（照 `_aggregate_d6_ratio` 的 `_aggregate` 键形态）：`D6-9-reversal-rows:_aggregate:total`、`D6-9-writeoff-rows:_aggregate:total`；inputs 记行数 + 行级原子。
- 抽样进度：`D6-6-sampling-params:_aggregate:progress`，值 = min(行数/目标, 1)（封顶口径注明 label），分母 ≤ 0 不记。
- **REALTIME 转正**（d6_value_bindings）：
  - `d6-8.expected-provision`、`d6-8.ecl-difference` → EACH_ROW 绑定（single + groups 两键族）；
  - `d6-8.ecl-reference-values` → 合计聚合（新聚合键 `D6-8-groups:_aggregate:expected-provision-total` 或绑定到 single+groups 聚合，实施时定，宁选聚合键）；
  - `d6-9.reversal-total` / `d6-9.writeoff-total` → 两条 `_aggregate:total`；
  - `d6-6.sample-progress` → progress 聚合键。
- REALTIME 26 → 26 − 6(R1) − 5(R2) − 1(R3) = 14 条，每条理由保持平实中文。

## 4. R3 附注国企条目

- 首选：`note.percentage` @sheet 扩为「附注上市、附注国企」（国企 (2) 子节确有占比列）。若前端国企侧计算函数与上市不同（`soeSections` 无独立 percentage computed），则在 `d6FormulaDeclarations.ts` 补 `note.soe-percentage` 声明条目（@owner 指前端或后端实际计算点，实施时按 useD6Disclosure 现状定），重跑 `gen_formula_meta.py --subject D6 --write`。
- 该改动会进 ACNR 发布指纹吗？**不会**——JSDoc 在 composables/页面组件，不是 `*SheetLabels.ts`；但 `d6FormulaDeclarations.ts` 属生成器扫描范围，改后必须重生成并过 parity。

## 5. 测试与验证设计

1. `test_d6_extra_checks.py`（照 D5）：每条勾稽 ≥3 例（一致 / 不一致 / 缺数据不产出）+ 口径边界（0.01 容差、>1 元阈值、archived 排除）+ **变异反证**（改容差/改锚点必须打红）。
2. 值来源：照 `test_checklist_value_sources_d247.py` 加 D6 用例（ECL 行级 + 两条聚合 + 进度，宁缺勿造分支各 1 例）。
3. parity 守卫自动跟随（REALTIME/绑定完备性由 `subject_guard_suite` 钉）；`gen --check` 必须 exit 0。
4. 回归差集：`tests/formula_management` + `tests/formula_hub`，对 HEAD 基线 worktree 差集，新增红 = 0（D1 域既有并发红不算）。
5. 真库：【测试】安徽统一刷新（link_workpapers）后现扫 `formula_value_provenance` D6 键 + `formula_value_run.detail.checks` 六条产出；浏览器实测公式中心（无头脚本，端口隔离）。
6. 夹具 `value_source_keys/d6.txt` 刷新后**现扫替换**（禁写死）。

## 6. 提交与推送

- 混合文件 `formula_subjects.py` / `checklist_value_sources.py` 可能混并发批 7 hunk ⇒ 照 D4/D5 先例「暂存档2版本→git add→还原工作区」只入本批 hunk；实施时先 `git status` 确认哪些文件混。
- 单独 chore：INDEX 统计行 Active +1（fix_spec_index_archive_paths.py --apply）。
- 推送按现行裁定走分离头 worktree 直推 dev1.0 + push_version.py（`$env:PYTHONIOENCODING='utf-8'`）。

## 7. 风险与降级

- 🔴 并发会话正在改 `formula_subjects.py`（批 7）⇒ 本 spec 实施窗口须先确认该文件无分钟级 mtime 写入再动；撞车时本批只动 D6 段 hunk。
- ECL 组合嵌套结构若真实项目有 archived 行残留，排除逻辑已对齐披露推送口径；不新增「归档确认」交互。
- `checklist_value_sources.py` 行数若逼近 800（并发批 7 可能也在加 D 系内容），伴生模块方案天然免疫，但 **prune 分支追加行仍须数一遍行数门**。

## 修正记录（实施期回写）

- 2026-12-17 任务 6 完成后只读核查（tmp_d6_second_tier/REAL_PROJECT_READCHECK.md）：真实项目 5 个有 D5~D7 底稿（重药安徽仅 D7 属预期）；formula_value_provenance 真实项目 0 个 D5/D6/D7 新键——写入方只在统一刷新时落库、真实项目自本批上线后从未刷新；checklist_responses 现扫显示真实项目 D6 只有老底稿手工格/少量 D6-2 行 ⇒ 勾稽在真实项目现阶段 0 产出属预期（宁缺勿造生效），非缺陷。新链路真实落库验证仅在【测试】安徽（D6 80 键 + 六条勾稽 + 浏览器 0 error）。
