# D4 公式管理比照 D1 差距修复（需求）

> 立项 2026-12-16。来源：用户「对比 d1，按差距逐一修复」。复盘基线见 memory「D4 vs D1 差距复盘」节与 `tmp_d4_vs_d1/ROI_TABLE.md`。

## 背景

D1 已达成标杆深度：值绑定 127 条、后端勾稽 20 条、REALTIME 仅 6 条（全部为文字判定类硬理由）、勾稽接入 ConsistencyGate（金额型白名单 blocking，真库演练校准）。
D4 现状：值绑定 30 条、勾稽 4 条（未接门禁）、REALTIME 42 条（多数输入其实已落库）。

子代理逐条对账（`tmp_d4_vs_d1/ROI_TABLE.md`，42 条实读前端权威与落库键）结论：
- **A 可转正 38 条**（90.5%）：输入数据已随各页签 persistAll 落 checklist_responses，后端缺聚合器去读
- **B 保留 4 条**：d4-2.import-from-ledger / d4-4.approved-adjustment-bringin / d4-11.import-products（取数动作，结果已由落库行承载）+ d4-23.parse-num（解析工具函数）
- **C 需前端补落库 0 条**

另两处结构性差距：
1. 勾稽未接 ConsistencyGate；门禁里另有旧体系 A `check_d4_revenue_reconciliation`（VR-D4-01~04，读 parsed_data 硬编码键，全仓 grep 无写入方 ⇒ 恒 not_executed 僵尸）
2. 附注 3 条 note.* 全 REALTIME，但 TB 快照缓存键 D4-disc-*-tb-balances 已落库且后端 d4_analysis_follow 已在读

## 需求

### R1 带值转正（REALTIME 42 → ≤6）

- R1.1 A 档 38 条按「明细/审定链、分析表、检查表、附注」四组分批转正：新增后端写入方（伴生模块）+ BINDINGS 登记 + REALTIME 删条 + 守卫同步。阈值/勾稽型的 5 条（d4-1.difference-row / d4-1.adjustment-totals-check / d4-9.concentration-warning / d4-10.price-abnormal / d4-11.price-abnormal / note.report-reconcile）走 `d4_extra_checks.py` 勾稽伴生而非值绑定
- R1.2 B 档 4 条保留 REALTIME，理由文字按「给审计员看」口径复核（已是平实中文则不动）
- R1.3 宁缺勿造三例外点：D4-17/18-cutoff-date 缺键不记；D4-21-revenue-audited 缺键不记（前端记 0 是既有缺陷行为，不复制）；D4-disc-*-tb-balances 分项缺失不记
- R1.4 d4-29.completion-rate 依赖前端 CUSTOMER_FIELDS 31 字段：后端同步常量并加守卫（两侧字段数漂移即红）

### R2 勾稽接 ConsistencyGate

- R2.1 照 `d1-checks-consistency-gate` 模式：伴生 `_d4_checks`（只读消费 `d4_extra_checks.subject_checks`，entries 叠加层 + 推送同款 tb_rows）+ `_impl.py` 尾部方法 + `_branches.py` 分支 + 仪表盘映射复核
- R2.2 blocking 判据 = 金额型白名单（4 条现有勾稽里选硬勾稽），沿用 D1 教训（warn 推导判据 blocking 恒 0 已被推翻）
- R2.3 旧 VR-D4-01~04（僵尸）退役：删 `check_d4_revenue_reconciliation` 方法与分支登记，其 4 条规则中金额型语义已由新 4 条勾稽覆盖（6001/6051 TB 核对 + 主营/其他交叉）；毛利率波动/增长率合理性/合同负债 3 条无数据源，不迁移，记入 design 裁决记录

### R3 回归与实测

- R3.1 隔离库全量 formula_hub + formula_management；HEAD 基线 worktree 差集，新增红 = 0
- R3.2 【测试】安徽 D4 浏览器实测：公式中心转正条目显示值、勾稽进 detail.checks、控制台 0 error；实测后数据还原
- R3.3 提交只挑本 spec 文件（工作区混并发会话 D1/D3/G 系列脏文件）；推送走 push_version.py

## 非目标

- 不动 D4 前端计算逻辑（页面权威不变，后端只镜像记录）
- 不改推送/公式中心页面结构（value_hint 机制沿用现状）
- checklist_value_sources.py 行数门现 741 < 800 暂不抽伴生；若本 spec 实施中逼近上限则抽 D4 伴生（动态决策）
- E0 函证、其他科目 REALTIME 中文化不在本 spec