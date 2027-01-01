# 一致性门禁瘦身 · 设计

## 方案

对 10 个 A 代三角勾稽方法，逐个执行：

1. 新建伴生模块 `_x_triangle.py`（或 `_e1_cfs.py`）
2. 把方法体中的计算逻辑（DB 查询 + Decimal 计算 + CheckItem 组装）搬到伴生模块的 `build_*` 函数
3. `_impl.py` 中保留薄壳：`@_guarded` 装饰器 + branch_id 字面量分支 + `from ... import build_*` + `return await build_*(self.db, project_id, year)`
4. `_get_wp_parsed_data` 和 `_extract_decimal` 搬到共享 helper（被多个伴生模块使用）

## 模块清单

| A 代方法 | 行数 | 新伴生模块 | 说明 |
|---------|------|-----------|------|
| `check_g_cycle_triangle_reconciliation` | 185 | `_g_triangle.py` | 最大，4 条 VR |
| `check_k_cycle_triangle_reconciliation` | 154 | `_k_triangle.py` | 3 条 VR |
| `check_l_cycle_triangle_reconciliation` | 146 | `_l_triangle.py` | 3 条 VR |
| `check_j_cycle_triangle_reconciliation` | 132 | `_j_triangle.py` | 3 条 VR |
| `check_n_cycle_triangle_reconciliation` | 129 | `_n_triangle.py` | 2 条 VR |
| `check_f5_f2_triangle_reconciliation` | 125 | `_f_triangle.py` | 4 条 VR |
| `check_e1_cfs_reconciliation` | 121 | `_e1_cfs.py` | 3 条 E1↔CFS |
| `check_m_cycle_triangle_reconciliation` | 101 | `_m_triangle.py` | 2 条 VR |
| `check_i_cycle_triangle_reconciliation` | 84 | `_i_triangle.py` | 2 条 VR |
| `check_h_cycle_triangle_reconciliation` | 80 | `_h_triangle.py` | 2 条 VR |

## 共享 helper 提取

`_get_wp_parsed_data` 和 `_extract_decimal` 是 10 个方法共用的；E1↔CFS 另用 6 个取数函数（`_get_dynamic_tolerance` 等）。`_helpers.HelpersMixin` 原已有同名方法副本，做法是：在 `_helpers.py` 新增同名去下划线的模块级函数（`get_wp_parsed_data(db, …)` 等），`HelpersMixin` 方法改为代理，`_impl.py` 里的副本删除，伴生模块直接导入模块级函数。

受影响的测试注入点（实施时才发现，设计阶段应先 grep `patch.object(ConsistencyGate, "_get_` / `gate._get_`）：`test_consistency_gate_all_branches_trigger.py`（改为在各伴生模块的名字绑定上注入，并断言注入没有空转）、`test_i_cycle_gate_branches.py`、`test_e1_consistency_gate.py`。

## 薄壳示例

```python
@_guarded("h_cycle_triangle_reconciliation")
async def check_h_cycle_triangle_reconciliation(self, project_id: UUID, year: int) -> list[CheckItem]:
    """2 条 H 固定资产循环三角勾稽规则（VR-H8-01 + VR-H1-03）"""
    from app.services.consistency_gate._h_triangle import build_h_triangle_checks
    return await build_h_triangle_checks(self.db, project_id, year)
```

## 预期效果

- `_impl.py`：2454 → ~1200 行（10 个方法各减 ~120 行，保留 ~10 行薄壳）
- 新增 10 个伴生模块，各 80~185 行
- 总代码量不变（纯搬迁），但 `_impl.py` 可读性大幅提升
