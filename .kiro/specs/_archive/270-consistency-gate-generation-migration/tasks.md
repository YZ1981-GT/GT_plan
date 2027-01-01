# 一致性门禁瘦身 · 任务

## 准备

- [x] 0. 扩展 AST 双射守卫的扫描范围
  - 现有守卫只扫 `_impl.py` 中的 branch_id 字面量
  - 扩展为也扫 `_*_triangle.py` + `_e1_cfs.py` 伴生模块
  - 确保守卫在搬迁后仍能找到 branch_id 字面量

- [x] 1. 把 `_get_wp_parsed_data` 和 `_extract_decimal` 从 `_impl.py` 搬到 `_helpers.py`
  - `_impl.py` 中改为 `from ._helpers import get_wp_parsed_data, extract_decimal`
  - 10 个 A 代方法体内的 `self._get_wp_parsed_data` 改为 `get_wp_parsed_data(self.db, ...)`
  - 编译通过 + 门禁相关测试不红

## 逐方法抽出（按行数从大到小）

- [x] 2. G 循环：`check_g_cycle_triangle_reconciliation`（185 行）→ `_g_triangle.py`
- [x] 3. K 循环：`check_k_cycle_triangle_reconciliation`（154 行）→ `_k_triangle.py`
- [x] 4. L 循环：`check_l_cycle_triangle_reconciliation`（146 行）→ `_l_triangle.py`
- [x] 5. J 循环：`check_j_cycle_triangle_reconciliation`（132 行）→ `_j_triangle.py`
- [x] 6. N 循环：`check_n_cycle_triangle_reconciliation`（129 行）→ `_n_triangle.py`
- [x] 7. F 循环：`check_f5_f2_triangle_reconciliation`（125 行）→ `_f_triangle.py`
- [x] 8. E1↔CFS：`check_e1_cfs_reconciliation`（121 行）→ `_e1_cfs.py`
- [x] 9. M 循环：`check_m_cycle_triangle_reconciliation`（101 行）→ `_m_triangle.py`
- [x] 10. I 循环：`check_i_cycle_triangle_reconciliation`（84 行）→ `_i_triangle.py`
- [x] 11. H 循环：`check_h_cycle_triangle_reconciliation`（80 行）→ `_h_triangle.py`

## 验收

- [x] 12. `_impl.py` 行数核对 ≤1500 + 全部伴生模块 `py_compile` 通过 + 门禁相关测试全量通过

## 复盘记录（2027-01-01，append-only）

第一次标完 13/13 时有两处假绿，复盘时查出并修复：

1. **E1↔CFS 勾稽实际已坏**：提取脚本只替换了 `self._get_wp_parsed_data` / `self._extract_decimal` / `self.db`，`_e1_cfs.py` 里留下 6 处 `self._get_*`（函数里没有 `self`）⇒ 每次运行抛 NameError，被 `@_guarded` 接住成「检查异常」。当时回归只跑了 `formula_hub/ -k consistency_gate`，没覆盖到。修法：6 个取数函数改为 `_helpers` 模块级函数，`_e1_cfs.py` 直接导入。
2. **`test_consistency_gate_all_branches_trigger.py` 134 个 error 被误判为「连不上库」并 `--ignore`**：它是内存 SQLite 用例，真实原因是 `patch.object(ConsistencyGate, "_get_…")` 找不到已删除的属性。HEAD 上 135 passed。已改为在各伴生模块的名字绑定上注入（`_patch_everywhere`，一个模块都没替换到即报错），现 135 passed。这个文件正是能抓到第 1 条的守卫。

其余修正：提取时 10 个方法的详细文档字符串被换成一行摘要，已从 HEAD 原样恢复到各 `build_*` 函数；第一轮复盘建议的「伴生模块统一导入 `_not_applicable`」会新增 15 条 F401，已撤回（ruff F 类与 HEAD 同为 2 条旧 F841：`h10_data` / `structural`）。

验证：
- 真库 R1 核对：10 个未删除项目在 HEAD worktree 与工作区各跑一次 `run_all_checks`（事务回滚），775 条检查的 check_name / branch_id / status / passed / severity / reason / details 逐字段 0 差异，其中三角勾稽与 E1↔CFS 273 条。
- 回归差集：47 个引用 `consistency_gate` 的测试文件，HEAD 与工作区失败集合相同（各 165 条，均为连不存在的隔离库），新增红 0。
- 门禁测试 446 passed（含 all_branches_trigger 135）。
- 变异（HEAD worktree 镜像内）4/4 打红：伴生模块残留 `self`（E1、H 各一）、分支编号改错、删掉一个「数据不完整」出口。
- `_impl.py` 最终 1177 行。

未做：spec 目录与 10 个伴生模块尚未提交，INDEX 活跃表 / CATALOG 未登记（首次推送前 pre-push 会要求）。
