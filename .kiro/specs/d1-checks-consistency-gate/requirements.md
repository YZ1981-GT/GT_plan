# Requirements: D1 金额型勾稽接入 consistency_gate

## 背景与问题

平台存在三套互不相通的勾稽体系：
- **A. consistency_gate**（`backend/app/services/consistency_gate/_impl.py`）：16 类项目级检查（tb/bs/E1/D4/F/H/I/G/J/K/L/M/N），被签字就绪（`chain_workflow.py`）、导出包（`export_package_service.py`）、仪表盘消费，blocking 项可拦截。
- **B. 公式中心勾稽**（`formula_hub/d1_extra_checks.py` 9 条 + `d1_disclosure_extract.py` 11 条，共 20 条 D1 勾稽）：经 `formula_push/bindings/tier_a.entry_checks` → `RunResult.checks` → `formula_push_run.detail.checks` 落库，消费方只有公式中心页面（`formula_instance.attach_check`）与运行历史展示。`record_entry_checks` 外层 `try/except` 吞异常，**不影响推送、不进任何门禁**。
- **C. D1 附注导出确认**（`d1_note_export_confirmation.py`）：只管 D1 附注单体导出的确认令牌链。

后果：审计员在 D1 上算出金额勾稽不通过（真实案例：【测试】安徽 12-14 运行 8 项 4 项不通过，试算表期末差 −2,847,711.97），推送仍 succeeded、签字与导出均不受影响。D1 是唯一有 20 条勾稽却完全不在体系 A 里的科目。

## 需求

### R1 门禁新增 D1 应收票据检查项
`ConsistencyGate.run_all_checks` 新增 `check_d1_receivable_reconciliation(project_id, year)`：
- 定位项目内 wp_code = D1 的底稿，读取其 checklist 快照（与 `tier_a.entry_checks` 同一取法：推送叠加层 entries + tb_rows）。
- 调用 `d1_disclosure_extract.subject_checks(entries, tb_rows)` 产出结构化勾稽结果（`{check_id, ok, diff, message, warn?}`）。
- 映射为 `CheckItem`（check_name / passed / severity / details），severity 按 R2 白名单判定。
- 项目内没有 D1 底稿 ⇒ 该检查项标记「不适用」，不计入 blocking（与现有 check_* 的 not_applicable 口径一致）。

### R2 blocking 白名单（首期只升 4 条金额型硬勾稽）
仅以下 check_id 映射为 blocking，其余保持 warning / 留痕：
- `d1.provision_gap`（审定表坏账区 vs D1-4 合计）
- `d1.gross_vs_d1_2`（审定表原值小计期末未审 vs D1-2 合计）
- `d1.tb_check_current`（净值小计审定数 vs 试算表 1121−1231-01，期末）
- `d1.tb_check_prior`（同上，期初）

白名单以模块级常量 `D1_BLOCKING_CHECK_IDS` 定义，附中文说明注释；后续扩条只改常量不改结构。

### R3 不改变体系 B 现有行为
- `formula_push_run.detail.checks` 落库、公式中心显示、`record_entry_checks` 的容错吞异常语义一律不动。
- 体系 A 新增检查项是**只读消费** `subject_checks`（纯函数），不回写任何数据。
- warn=False 的勾稽（C 类扩展 9 条等）不进门禁，维持留痕。

### R4 门禁模式兼容
- 新检查项走 consistency_gate 现有 observe/enforce 机制（V217 逐项确认 acknowledged 链路）：enforce 下 blocking 失败会拦截签字/导出；observe 下只记录 would_block。
- 不新造豁免机制；用户已有逐项确认（acknowledgement）能力。

### R5 测试与守卫
- 单测：无 D1 底稿 ⇒ 不适用；有底稿且勾稽通过 ⇒ passed；blocking 项失败 ⇒ passed=False + severity=blocking；非白名单项失败 ⇒ severity 非 blocking。
- 映射测试：`subject_checks` 产出的每个 check_id 在白名单内/外的归类正确（防新增勾稽意外进门禁）。
- 现有 consistency_gate 守卫（`test_consistency_gate*.py`）不回归。
- 端点集成：sign-readiness / consistency-check 端点返回里出现新检查项（pg 用例按现有样板）。

## 非目标（明确不做）
- 不移植附注表内 20 条勾稽到后端（另批处理）。
- 不改 consistency_gate 其他 16 类检查。
- 不把体系 B 从 formula_push 链路剥离。
- 不新增数据库迁移（无新表无新列）。

## 验收标准
1. enforce 模式下，D1 勾稽 blocking 项不通过的项目在签字就绪检查中显示 fail；observe 模式下显示 would_block。
2. 项目无 D1 底稿时该检查项为不适用，overall 不受影响。
3. `formula_push` 运行、公式中心页面行为与改造前完全一致（既有测试全绿即证）。
4. 新守卫测试全绿；consistency_gate 既有守卫全绿。