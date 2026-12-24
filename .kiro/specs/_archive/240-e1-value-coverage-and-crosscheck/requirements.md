# E1 货币资金：值来源覆盖与勾稽收口

## 背景

公式管理机制层已统一（82 科元数据 / 七层链路 / 门禁全接），但 **2189 / 2537 = 86% 的条目是 REALTIME**
（前端现算，后端不计算、不记录、不勾稽）。这是公式管理当前最大的短板：机制完备而真实价值交付不足。

本 spec 不试图批量消灭 REALTIME。现扫（`tmp_fm_eval_1222/ROI_TABLE.md`）坐实：

- 真库 82 科里 **69 科只有 1 个有值键** `{code}-1-tb-amount`，而该键在 `formulaPushOwnedKeys.ts`
  里是 `FORMULA_PUSH_OWNED` —— 公式推送自己写进去的，不是审计师填的；
- 给这 69 科批量补写入方，转正后勾稽两侧只有一侧有数 ⇒ 恒 `not_executed` ⇒ **假工程**（平台铁律禁）。

真正有数据支撑的只有 6 科，其中 **E1 覆盖 8 个真实项目（全平台最多）**，其余 5 科只覆盖 1~3 个。
故本 spec 范围锁定 E1。

### E1 的特殊性：REALTIME 理由与事实不符

`useE1Adjudication.ts` L596-612 的注释明确写了 `aggregateAuditedByCode()` 会把期末/期初审定合计
写入 `E1-adj-total-{code}` / `E1-adj-total-{code}-opening`，真库这 6 个键 **8 个项目全部有值**。
而 `e1_value_bindings.REALTIME` 对这些条目写的是「后端没有存这个值」—— **陈述错误，值就在库里，只是没人读**。

## 需求

### R1 E1-1 审定表行级值入值来源库

**用户故事**：作为审计师，我在公式中心查 E1-1 审定表的「期末审定数 / 变动额 / 变动率 / 合计」时，
要能看到后端记录的值和它的取数链，而不是只有一句「由页面现算」。

#### 验收标准

1. WHEN 统一刷新跑 `link_workpapers` 步骤 THEN 系统 SHALL 为每个 E1 审定表行记录
   `期初未审数 / 期末未审数 / 期初账项调整 / 期末账项调整 / 期初审定数 / 期末审定数 / 变动额 / 变动率` 八个字段的值来源
2. WHEN 某行的输入键在 `checklist_responses` 没有值 THEN 系统 SHALL 不记录该行（宁缺勿造），不得填 0 冒充
3. WHEN 记录审定数 THEN 计算口径 SHALL 与前端 `useE1FormulaEngine.calcAudited`（未审数 + 账项调整）逐字对齐
4. WHEN 记录变动额 THEN 口径 SHALL 为 `calcChange`（期末审定 − 期初审定）
5. WHEN 记录变动率 THEN 口径 SHALL 为 `calcChangeRate`（变动额 ÷ 期初审定数），**且必须对齐 E1 自己的边界语义**
   （不得套用其他科目的变动率实现 —— 跨科目口径不一致已实证）
6. WHEN 账项调整取数 THEN SHALL 复刻 `e1AdjustmentFor`（ADR-PUSH-001）的口径：
   E1-5 按项目归集 + 调整分录大厅已确认调整（`E1-hall-adj-{itemKey}-ending`，仅期末三行）
7. WHEN 应计利息总行取数 THEN SHALL 严格汇总四个子项（`accrued_finance/bank/other/digital`），
   不得与子项重复计入

### R2 E1-3 银行存款明细行级值入值来源库

**用户故事**：作为审计师，我要能追溯 E1-3 每个银行账户的「期末余额 / 折算 / 审定数」是怎么算出来的。

#### 验收标准

1. WHEN `E1-bank-detail-rows` 有行 THEN 系统 SHALL 逐行记录 `期末余额 / 折算人民币 / 审定数` 的值来源
2. WHEN 记录分组合计 THEN SHALL 按 `section`（principal / institution / other / finance）分组汇总，
   与前端分组口径一致
3. WHEN 某行缺必要输入 THEN SHALL 跳过该行而不是记 0

### R3 条目从 REALTIME 转为值绑定

#### 验收标准

1. WHEN R1/R2 的值来源落库 THEN `e1_value_bindings.BINDINGS` SHALL 登记下列 9 条
   并从 `REALTIME` 移除：`e1-1.cash-from-detail`、`e1-1.bank-from-detail`、`e1-1.other-mf-from-detail`、
   `e1-1.adjustment-from-detail`、`e1-1.opening-audited`、`e1-1.closing-audited`、
   `e1-1.change-amount`、`e1-1.change-rate`、`e1-1.total`
2. WHEN R2 落库 THEN SHALL 另登记 5 条：`e1-3.ending-balance`、`e1-3.fx-convert`、
   `e1-3.audited`、`e1-3.principal-total`、`e1-3.other-total`
3. WHEN 真库无数据的条目 THEN SHALL **保留在 REALTIME**：`e1-1.digital-from-detail`
   （`E1-digital-total-unaudited` 0 项目有值）、`e1-1.accrued-interest-from-detail`
   （`E1-accrued-interest-rows` 0 项目有值）、盘点表与跨期判定类条目
4. WHEN 保留 REALTIME THEN 其理由 SHALL 改为平实中文说明真实原因（当前「后端没有存这个值」对已存键是错的）

### R4 审定合计勾稽

**用户故事**：作为质控，我要能发现「前端算出来的审定合计与明细行对不上」。

#### 验收标准

1. WHEN 后端算出逐行审定数 THEN 系统 SHALL 按科目码（1001 / 1002 / 1012）汇总，
   与已存的 `E1-adj-total-{code}` 比对，产出勾稽 `e1.adjudication-vs-stored-total`
2. WHEN 两侧差额绝对值 > 0.01 THEN 勾稽 SHALL 判不通过并给出两侧数值
3. WHEN 任一侧取不到值 THEN 勾稽 SHALL 产出 `not_executed`（三态，不产出 false）
4. WHEN 勾稽产出 THEN SHALL 登记进 `CHECK_BINDINGS` 并经 `formula_subjects` 的 E1 `check_producer` 暴露
5. 勾稽 SHALL `warn=False`（留痕级，不改现有告警行为）

### R5 不做（显式边界）

| 项 | 理由 |
|---|---|
| 其余 69 科批量补写入方 | 真库只有 `tb-amount` 一个有值键（还是公式推送写的），转正后恒 `not_executed` = 假工程 |
| 共享的后端「变动率」实现 | 跨科目口径不一致实证：H5/K2 返百分比、I4/I5/K1 返比率；prior=0 时 K3 返 1 / K4 返 null / H5 返 0；负 prior 时 K1 取绝对值而 I5/K3 不取 |
| H8/H9/H1 行级转正 | 真库只有 1~3 个项目有明细行，三科行结构互不相同（H8 block 分段 14 键 / H9 liability 11 键 / H1 85 键）⇒ 无法共享模块，ROI 低于 E1；留后续 spec |
| 前端改动 | 本 spec 后端单侧；前端算法是权威口径，后端复刻它，不改它 |
| 新增迁移 | 值来源落 `formula_value_provenance`，表已存在 |

## 口径铁律

1. **前端是权威**：`useE1Adjudication.ts` / `useE1FormulaEngine.ts` / `e1AdjustmentFor.ts` 的实现是口径真源，
   后端复刻它；改后端前先读前端，不凭记忆
2. **宁缺勿造**：取不到值就不记条目，不填 0
3. **三态**：勾稽只有「通过 / 不通过 / 数据不足不产出」，数据不足不得判不通过
4. **不碰并发会话文件**：实施前核对 `git status` 与文件 mtime


## 实施裁决修订（2026-12-24，归档前复核）

以下修订取代上文对应条款的文字歧义，不改历史原文：

- **R2.2**：银行行的 `section` 只有 `principal / accrued`，`group` 才是 `institution / finance / other`。持久化的两个消费者合计严格为：`principalTotal = principal.institution + principal.finance`，`otherTotal = principal.other`。其余分组小计没有独立 meta 消费方，只作为这两个合计 provenance 的 `parts` 留痕，不落孤儿值。
- **R4.3**：本 spec 交付时沿用三态旧契约，任一侧缺失由 check 函数返回 `None`，即“不产出该 check”，不得构造 `false`。后续 `e1-formula-management-integrity-closure` 才把该状态显式记录为 rich `status="not_executed"`，并保留具体原因。
- **R4.4**：新勾稽没有空闲公式元数据条目，因此不登记 `CHECK_BINDINGS`。实际挂点是 `e1_extra_checks.EXTRA_CHECK_IDS` + `formula_subjects.SUBJECTS["E1"].check_producer`；勾稽进入运行记录，但不臆造公式中心条目。
