# 任务：D6 公式管理第二档实施

> 每个任务完成的判据写在括号里。改动前必读 design.md §0 现状确认表（全部 2026-12-17 现扫锚点）。

- [x] 1. 勾稽伴生模块 `d6_extra_checks.py`（R1）
  - 1.1 照 `d5_extra_checks.py` 建 6 条勾稽纯函数 + `subject_checks(entries, tb_rows)` 入口；口径与容差逐条钉 design §2（特别注意 d6.tb_reconciliation 用 subtotal 不是 total、ecl_vs_impairment 排除 archived 行、tb_diff 三码合成 1141−1142−1231-05 与手工格优先）
  - 1.2 `formula_subjects.SUBJECTS["D6"]` 加 `check_producer`（🔴 该文件混批 7 并发 hunk，只加 D6 一行，提交时按 design §6 挑 hunk）
  - 1.3 `d6_value_bindings`：CHECK_BINDINGS 登记 6 条映射、对应 6 条 REALTIME 删除
  - （判据：`gen_formula_meta --subject D6 --check` exit 0；parity 守卫绑定完备性绿）

- [x] 2. ECL / 转回核销值来源伴生（R2）
  - 2.1 新建 `checklist_d6_details.py`（伴生，勿撑主文件行数）：`_compute_d6_ecl` 行级规格（single + groups 嵌套展开、跳过 archived、缺字段不记）+ D6-9 两条合计聚合 + 抽样进度聚合（design §3 键设计）
  - 2.2 `checklist_value_sources.py` 只动三处：SPECS["D6"] 填引用、records() D6 分支追加聚合调用、prune 补 item（🔴 改前数行数，逼近 800 立即停）
  - 2.3 `d6_value_bindings`：REALTIME 删 5 条、BINDINGS 补对应绑定（EACH_ROW 用 rowId、聚合键带 `_aggregate`）
  - （判据：新守卫用例绿；宁缺勿造分支——lossRate/余额为 0、分母 ≤0、无行——各 1 例）

- [x] 3. 附注国企占比条目（R3）
  - 3.1 核实 `useD6Disclosure.soeSections` 占比列计算归属 ⇒ `note.percentage` @sheet 扩两版，或 `d6FormulaDeclarations.ts` 补 `note.soe-percentage` 声明
  - 3.2 重跑 `gen_formula_meta.py --subject D6 --write` + 对应 REALTIME/BINDINGS 同步
  - （判据：gen --check exit 0；ACNR 发布指纹不受影响——未改 *SheetLabels.ts）

- [x] 4. 守卫与变异反证
  - 4.1 新建 `test_d6_extra_checks.py`（照 D5 九例：每条勾稽 一致/不一致/缺数据 3 例 + 边界 0.01 容差、>1 元阈值、archived 排除）
  - 4.2 值来源守卫：ECL 行级 + 两聚合 + 进度 + 宁缺勿造分支用例
  - 4.3 变异反证：改容差 / 改锚点（subtotal→total）/ 去掉 archived 排除 必须打红
  - （判据：全部用例过；变异全红 = 非恒绿证据留档）

- [x] 5. 回归差集
  - 5.1 `tests/formula_management` + `tests/formula_hub` 全量（隔离库，显式设 DATABASE_URL 不存在的库名）
  - 5.2 对 HEAD 基线 worktree 跑同选集做失败集合差集（新增红 = 0；D1 域既有并发红不算，按违规集合比不按用例比）
  - （判据：差集报告落盘 tmp_d6_second_tier/，新增红 0）

- [x] 6. 真库实测
  - 6.1 【测试】安徽（92f417c8）统一刷新（link_workpapers）后现扫 `formula_value_provenance` D6 键 + 运行记录 detail.checks 六条产出
  - 6.2 浏览器实测公式中心（无头脚本、端口隔离、【测试】安徽 D6 页签：勾稽显示 / ECL 与转回核销值显示）
  - 6.3 夹具 `value_source_keys/d6.txt` 按现扫结果替换（禁写死）
  - （判据：6 条勾稽有产出、新值键有记录、浏览器 0 console error）

- [x] 7. 收尾
  - 7.1 只挑本批文件提交（混合文件按 design §6 挑 hunk）；INDEX 统计行 chore（fix_spec_index_archive_paths.py --apply）
  - 7.2 push_version 推 dev1.0（PYTHONIOENCODING=utf-8；推送前 fetch 同步）
  - 7.3 memory 锚点 + 本 spec 归档 `_archive/` + CATALOG 重新生成
  - （判据：提交内容逐文件核对无并发 hunk 泄漏；推送成功带版本号）

- \*8. 后续拍板项（不在本 spec 实施，留档）
  - d6-1.change-rate/change-amount 转正（D6-1 动态展开固定键难登记）
  - D6-2/D6-3 逐行三值键（D5 row_value_records 模式）
  - consistency_gate 接 D6（blocking 白名单须真库演练校准）

> **归档备注（2026-12-17）**：任务 1~7 实际全部完成并推送（53ac91490 / v1.0.576 主体 + b3b412912 / v1.0.577 收尾），归档时 tasks.md 勾选状态保留历史原样不回改；本 spec 由 `d-cycle-formula-second-tier-closure` 承接归档（其 tasks 1 / R0）。
