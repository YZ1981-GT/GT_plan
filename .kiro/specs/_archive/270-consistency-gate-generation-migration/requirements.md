# 一致性门禁瘦身 · 需求

## 背景

`consistency_gate/_impl.py`（2454 行）的 `run_all_checks()` 有 25 个检查调用。其中 10 个 A 代三角勾稽方法（1257 行，占 51%）各自内联了完整的 DB 查询 + Decimal 计算逻辑。

2027-01-01 调查确认：A 代 26 条 VR 规则已被各循环 CHECKS_FINAL 裁决「保持并存不退役」——它们验证跨科目/跨底稿的三角恒等式，超出 B 代单科目 `check_producer` 的架构边界。双代是互补关系。

## 目标

把 A 代三角勾稽方法的计算逻辑抽到伴生模块（照 B 代 `_d_cycle_checks.py` / `_h_checks.py` 的先例），`_impl.py` 只留薄调度壳，降低文件体积到 ≤1500 行。

## 需求

### R1 不改检查结论

抽模块是纯重构——同 project/year 下门禁结论（ok/diff/severity）必须逐条不变。

### R2 `_impl.py` 只留薄壳

每个被抽出的方法在 `_impl.py` 中保留 ≤10 行的调度壳（import + 调用 + 返回），计算逻辑全部移到伴生模块。

### R3 伴生模块命名规范

新建 `_f_triangle.py`、`_h_triangle.py`、`_i_triangle.py`、`_g_triangle.py`、`_j_triangle.py`、`_k_triangle.py`、`_l_triangle.py`、`_m_triangle.py`、`_n_triangle.py`、`_e1_cfs.py`，每个模块包含对应 A 代方法的完整计算逻辑。

### R4 `_branches.py` 不变

分支 ID 注册不改。`@_guarded("…")` 留在 `_impl.py` 薄壳；规则级 `_not_executed(branch_id=…)` 字面量随方法体进伴生模块，AST 双射守卫扩展为同时扫描 `_impl.py` 与 10 个伴生模块（任务 0）。

### R5 不迁移 VR 规则到 B 代

A 代三角勾稽保持现有数据源（`_get_wp_parsed_data`），不改为读 `checklist_responses`。

## 验收标准

1. `_impl.py` 行数 ≤1500
2. 10 个伴生模块各自可独立 `py_compile` 通过
3. 门禁相关测试全量通过
