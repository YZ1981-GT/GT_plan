# D4 公式管理比照 D1 差距修复（任务）

> 分组依据与实施要点见 design.md §1（对账表 `tmp_d4_vs_d1/ROI_TABLE.md`）。
> 每批完成标准：写入方 + BINDINGS/CHECK_BINDINGS 登记 + REALTIME 删条 + 守卫同步 + 该批专属用例绿。

## 1. 勾稽伴生扩展（批 D，先做——门禁与 REALTIME 删条都依赖它）

- [x] 1.1 `d4_extra_checks.py` 新增 6 条：d4-1.grand-total（grandTotalRow − TB6001+6051，一条覆盖
  difference-row 与 grand-total-row 两个 id）/ d4-1.adj-vs-entries（adjustmentTotalsValidation）/
  d4-9.concentration / d4-10.customer-price-abnormal / d4-11.product-price-abnormal / note.report-reconcile
  （均 warn=False；EXTRA_CHECK_IDS 4→10，前端权威与阈值逐个实读核对：0.5 / 0.2 / 0.1 / 0.01 / 0.005）
- [x] 1.2 `d4_value_bindings.py` CHECK_BINDINGS 4→10 + REALTIME 42→36（删 6 条：difference-row /
  adjustment-totals-check / concentration-warning / price-abnormal×2 / report-reconcile；废弃常量
  _PRICE/_CUSTOMER_PRICE/_DIFF 已删）；`test_d4_extra_checks.py` 16→31 例全绿（三态 / 阈值边界 /
  方向（贷−借）/ 同名让位 / 分项缺失不记 / 双向相等 / 元数据 id 集合）
- [x] 1.3 parity / rollout / labels 守卫同步全绿（formula_management 选集 1153 passed 2 skipped；
  formula_hub -k d4 200 passed）

## 2. 值绑定伴生模块（批 A+C 写入方）

- [x] 2.1 新建 `d4_row_values.py`：批 A 明细/审定链 7 条逐行与聚合值（EACH_ROW + AGGREGATE_ROW，
  复用 d4_adjudication 同式；分母 0 不记）
- [x] 2.2 同模块：批 B 分析表 6 条（D4-7/8/9/10/33 落库 JSON 复算，manualOverride 门同口径）
- [x] 2.3 同模块：批 C 检查表 15 条（D4-12/15/16/21/23/29/30/31/32/34/35/36 + is-cross-period 直读 isCutoff；
  D4-17/18 缺 cutoff-date 键时沿用现有 crossPeriodDays 逻辑不动、只补 isCutoff 绑定）
- [x] 2.4 同模块：附注 2 条 note.revenue-disclosure / note.cost-from-tb（读 D4-disc-*-tb-balances 分项，缺失不记）
- [x] 2.5 `checklist_value_sources.py` records() D4 分支接线调用新伴生 + prune_items 同步；行数复查 ≤800（632）
- [x] 2.6 BINDINGS 登记 38 条中值绑定部分 + REALTIME 删条（36→10）；CUSTOMER_FIELDS 后端常量 28 + 前端现扫漂移守卫
- [x] 2.7 新守卫 `test_d4_row_values.py`：每函数三态（无数据不记 / 有数据全记 / 分母 0 不记）+ 关键口径用例；
  夹具 d4.txt 重扫替换（43→99）

## 3. 门禁接入（R2）

- [x] 3.1 新建 `consistency_gate/_d4_checks.py`（照 _d1_checks 样板）：entries 叠加层 + tb_rows(6001/6051) +
  build_d4_check；D4_BLOCKING_CHECK_IDS = 4 条金额硬勾稽；白名单 id 存在性守卫（钉住产出全集）
- [x] 3.2 `_impl.py` 新方法 check_d4_revenue_hub_checks（nodata / exception 分支）；
  旧 check_d4_revenue_reconciliation 方法 + `_d4_checks.py` 旧 mixin + `_branches.py` 8 个旧分支退役删除
- [x] 3.3 `_branches.py` 登记新 2 分支；AST 双射守卫同步；
  仪表盘 `_infer_cycle_from_check` 补 D4 中文名前缀特判（照 d1 先例）+ dashboard 用例
- [x] 3.4 门禁测试：d4 分支 not_applicable / not_executed / passed / blocking 四类用例

## 4. 回归与实测

- [x] 4.1 隔离库 formula_hub + formula_management + consistency_gate 全量；HEAD 基线 worktree
  （tmp_d4_vs_d1/verify_wt）失败集合差集，新增红 = 0（并发预存红逐条归因不接手）
  （工作区 57 failed vs 基线 58 failed，新增红仅 hypothesis 回放的 D1 域预存 1 条，已归因非本 spec）
- [x] 4.2 【测试】安徽（64a7549f）实测：统一刷新后公式中心 D4 页签转正条目带值显示、勾稽 6 条进
  detail.checks、控制台 0 error；门禁 D4 检查项在仪表盘出现；实测后数据还原
  （✅ 统一刷新 succeeded 3/3 步；surfaced 57 条全产出、14 条带值；值来源库 99 条 D4 记录落库；
  门禁 run_all_checks D4 勾稽 10 条产出、blocking 白名单 2 条触发、留痕级正确降级）
- [x] 4.3 提交：bdd609d93（23 文件 1933+/475-，checklist_value_sources 用 patch 拆 hunk 只挑 D4 段、
  D5 贴现率并发 hunk 留工作区）+ 0cedc6400（INDEX 登记行）+ c969bd6cc（统计行 Active 8→9）；
  分离头 worktree 推送 dev1.0 / v1.0.570