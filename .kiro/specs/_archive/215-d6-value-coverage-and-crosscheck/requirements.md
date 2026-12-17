# 需求：D6 公式管理第二档（带值转正 + 勾稽产出 + 门禁）

## 背景

- D6 合同资产第一档已收口（formula-center-subject-rollout 批 1，已推送）：36 条元数据 / 29 PIN 零豁免 / 页签解析跨语言夹具 / 守卫 83 passed。
- 分析结论（2026-12-17，`tmp_d6_formula_review/REPORT.md`）：D6 停在 D5 批 2 之前的第二档状态——
  - 勾稽 0 条（`CHECK_BINDINGS` 空、`formula_subjects["D6"]` 无 check_producer、consistency_gate 不含 D6）；
  - 值来源覆盖 10/36 = 28%（D1~D5 全部 100%）；REALTIME 26 条占 72%；
  - 真库现扫：D6 wp 域值来源仅【测试】安徽 1 个 wp 49 键（linkage 写入的 4 类），checklist 现值链齐全（D6-8 单项+组合、D6-9 转回核销、D6-4 分录、D6-6 双区块均有真实数据）。
- 后端数据链已具备：`d6_adjudication.totals_from_remarks`（审定表模型，前端逐字移植）、`d6_linkage_parts.recalc_gross/recalc_provision`（与前端 recalcRow 同口径）、checklist_responses 落库。

## 需求

### R1 勾稽产出（照 `d5_extra_checks.py` 样板）

新建 `backend/app/services/formula_hub/d6_extra_checks.py`，纯函数吃 checklist 快照 + tb_rows，产出结构化勾稽（`warn=False`，只进运行记录与公式中心），挂 `formula_subjects.SUBJECTS["D6"].check_producer`：

| check_id | 口径 | 前端权威 | 产出条件 |
|---|---|---|---|
| `d6.tb_reconciliation` | D6-3 期末审定合计 − D6-1 坏账准备小计（扣减「列示于其他非流动资产」之前的 subtotal） | `useD6ImpairmentDetail.reconciliation` | D6-3 有行 |
| `d6.reversal_vs_d6_3` | \|D6-9 转回合计 − Σ D6-3 转回列\| < 0.01 | `D6TabWriteoffCheck.writeoffCrossCheck` | D6-9 转回区与 D6-3 均有行 |
| `d6.writeoff_vs_d6_3` | 同上核销列 | 同上 | 同上 |
| `d6.ecl_vs_impairment` | D6-8 应计提合计 − D6-3 账面减值合计，\|diff\| > 1 元为重大（diff 保留判定） | `useD6CrossSheet.eclVsImpairmentDiff` | D6-8 或 D6-3 无行不产出 |
| `d6.check_balance` | D6-4 Σ借 − Σ贷，\|diff\| < 0.01 | `useD6Adjustment.isBalanced` | D6-4 有分录行 |
| `d6.tb_diff` | D6-1 净值合计期末审定 − 试算表（1141 − 1142 − 1231-05，推送同款 tb_rows；手工格 `D6-1-tb-amount` 优先） | `useD6Adjudication.trialBalanceDiff` | tb_rows 可用 + D6-2 有行 |

- `d6-1.net-value-validation`（净值交叉验证）**不转**：两侧同源（审定表模型派生）恒真，留 REALTIME，现有理由已准确。
- D6 的 `CHECK_BINDINGS` 登记 6 条映射；对应 6 条 REALTIME 条目删除。

### R2 ECL / 转回核销值来源（写入方转正）

- `checklist_value_sources.SPECS["D6"]` 现为空数组。照 D5-4（`_compute_d5_fair_value`）加 `_compute_d6_ecl` 行级规格：D6-8 单项行与组合行（`D6-8-groups` 嵌套 rows 需展开）各记 `expectedProvision = auditedBalance × lossRate`（可负、round 2）、`difference = expectedProvision − bookBalance`；缺字段 / lossRate 或余额为 0 时该 field 不记（宁缺勿造）。
  - 🔴 `checklist_value_sources.py` 行数门 800：本批实现**放伴生模块**（如 `checklist_d6_details.py`），SPECS 表引用不膨胀主文件。
  - 组合行键用 rowId（segmentKey 在测试数据为空串，不可依赖）。
- D6-9 转回 / 核销合计聚合：照 `_aggregate_d6_ratio` 同款加两条聚合（读 `D6-9-reversal-rows` / `D6-9-writeoff-rows` 的 ΣreversalAmount / ΣwriteoffAmount），键 `_aggregate:total`。
- 解锁 REALTIME：`d6-8.expected-provision` / `d6-8.ecl-difference` / `d6-8.ecl-reference-values`（合计聚合键）/ `d6-9.reversal-total` / `d6-9.writeoff-total`，登记对应值绑定。

### R3 抽样进度聚合 + 附注国企条目

- `d6-6.sample-progress` 转正：分子 = block1+block2 行数、分母 = `D6-6-sampling-params.targetSampleSize`（页面封顶 100% 的口径注明），加一条聚合器；分母 ≤ 0 不记。
- `note.percentage` 现只挂「附注上市」；国企版 (1)(2) 子节同样有占比/变动列（`soeSections`）⇒ @sheet 扩为两版或补 `note.soe-percentage` 条目（照 D1 国企条目做法，实施时看 useD6Disclosure 现算函数归属定）。

## 验收

1. `gen_formula_meta.py --subject D6 --check` exit 0（R3 改标签后重新生成，条数 36→36 或 37）。
2. 新守卫 `test_d6_extra_checks.py`（照 D5 九例样板）+ parity 守卫 REALTIME/绑定完备性全绿；变异反证非恒绿。
3. 回归差集：`tests/formula_management` + `tests/formula_hub` 对 HEAD 基线新增红 = 0（既有 D1 域并发红除外）。
4. 【测试】安徽（92f417c8）真库：统一刷新后公式中心 D6 六条勾稽有产出、ECL/转回核销值来源有记录；浏览器实测 0 console error。
5. 门禁接入（consistency_gate D6 分支）**不在本 spec**——blocking 白名单须按 D1 经验真库演练校准，另拍板。

## 明确不做

- `d6-1.change-rate` / `change-amount` 转正（D6-1 区块按合同类型动态展开，固定键难登记；ROI 中，留待用户单独拍板）。
- D6-2 / D6-3 逐行三值键（D5 `row_value_records` 模式；收益中等，同留拍板）。
- consistency_gate 接 D6（见验收 5）。
- 真实项目刷新（重药安徽）需用户授权，不自行做。
