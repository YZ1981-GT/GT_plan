# 一致性门禁 A→B 代迁移路线图

> 日期：2027-01-02
> 状态：提案（待拍板）

## 背景

`consistency_gate/_impl.py` 的 `run_all_checks()` 有约 30 个 `checks.extend(...)` 调用，其中存在两代体系并存：

- **A 代（三角勾稽）**：`check_{x}_cycle_triangle_reconciliation` 系列方法，在门禁内部直接查 DB 数据并计算差额。每个方法自带完整的数据加载和计算逻辑。
- **B 代（hub 勾稽）**：`check_{x}_cycle_hub_checks` 系列方法，只读消费 `formula_hub` 的 `check_producer` 纯函数产出。数据加载由 `_subject_entries.load_subject_entries` 统一处理。

两代对同一循环产出重叠的检查结论（如 H 循环同时有 `check_h_cycle_triangle_reconciliation` 和 `check_h_cycle_hub_checks`），结果叠加展示。

## 现状数字

| 代 | 方法数 | 涉及循环 | 产出检查项（估计） |
|----|--------|---------|------------------|
| A 代三角勾稽 | 10 | D1/D4/F5F2/H/I/G/J/K/L/M/N | 约 30 条 |
| B 代 hub 勾稽 | 12 | D/E1/F/G/H/I/JK/L/MN | 约 80 条 |

## 迁移策略

### 原则

1. **逐条迁移，不批量退役**——每迁移一条 A 代检查，在 B 代的 `extra_checks` 里实现同口径纯函数，加过渡守卫「两代结论一致」。
2. **A 代方法保留空壳**——退役的 A 代条目从方法体中删除，但方法本身保留（返回空列表），避免 `run_all_checks` 调用链断裂。全部清空后再删方法。
3. **不改 `run_all_checks` 调度结构**——迁移期间不做注册式重构，降低风险。

### 分批路线

| 批次 | 循环 | A 代方法 | A 代条目数 | 优先级 | 说明 |
|------|------|---------|-----------|--------|------|
| 1 | H | `check_h_cycle_triangle_reconciliation` | 2 | 高 | B 代已有 4 科（H1/H2/H5/H8），且 A 代 VR-H1-01/02 已退役 |
| 2 | I | `check_i_cycle_triangle_reconciliation` | 2 | 高 | B 代已有 5 科，A 代 VR-I6-01 已退役 |
| 3 | G | `check_g_cycle_triangle_reconciliation` | 4 | 中 | B 代已有 4 科（G1/G4/G5/G6） |
| 4 | J/K | `check_j/k_cycle_triangle_reconciliation` | 3+3 | 中 | B 代已有 JK 合并 |
| 5 | L | `check_l_cycle_triangle_reconciliation` | 3 | 中 | B 代已有 L1-L8 |
| 6 | M/N | `check_m/n_cycle_triangle_reconciliation` | 2+2 | 低 | B 代已有 M6/N4 |
| 7 | F | `check_f5_f2_triangle_reconciliation` | 4 | 低 | B 代已有 F1/F3/F4/F5 |
| 8 | D1/D4 | `check_d1_receivable_reconciliation` / `check_d4_revenue_hub_checks` | 各自独立 | 低 | D1 已完全在 B 代 |
| 9 | E1 | `check_e1_cfs_reconciliation` | 3 | 低 | 特殊：E1↔CFS 跨域 |

### 每条迁移的步骤

1. 在 B 代对应的 `*_extra_checks.py` 中新增同口径纯函数
2. 在门禁 mixin 的 `check_{x}_cycle_hub_checks` 中调用新函数
3. 加过渡守卫：A 代 vs B 代结论一致（同 project/year，ok 和 diff 方向相同）
4. 守卫通过后，A 代方法体改为 `return []`
5. 下一批次确认无回退后删除空方法

### 预期收益

- `_impl.py` 从约 2400 行降至约 1200 行
- `run_all_checks` 调用从 30 个降至约 15 个
- 新增科目只需在 `extra_checks` 注册纯函数，不需改门禁核心类
- A 代的数据加载逻辑消除（统一走 `_subject_entries`）

## 下一步

1. **拍板是否启动**——如果近期没有新循环接入计划，可以放后做
2. **第一批 H 循环**作为试点——改动量最小（2 条已退役 + 2 条待迁移），风险可控
3. 试点成功后按批次推进

## 不做的事

- 不做注册式调度重构（`run_all_checks` 遍历注册表）——迁移完成后再评估
- 不改 A 代的检查 ID 或文案——B 代产出的 ID 可以和 A 代不同
- 不改前端展示——门禁结论的渲染层已经统一
