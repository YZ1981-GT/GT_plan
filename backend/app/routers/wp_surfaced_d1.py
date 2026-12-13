"""D1 应收票据底稿公式 surfacing 声明（只读）。

spec: d1-formula-management-and-save-integrity-closure R1；d1-formula-center-instance-driven 任务 9。

D1 的公式条目不再在这里手写：公式文字 / 分类 / 所属表 / 表内顺序只写在前端函数旁的 JSDoc 标签里，
``scripts/gen/gen_d1_formula_meta.py`` 扫描生成 ``backend/data/formula_meta/d1.json``，公式中心经
``services/formula_hub/d1_formula_instance`` 读它（开关 ``D1_INSTANCE_CATALOG_ENABLED`` 开 = 按底稿实例展开，
关 = 元数据原样）。原手写目录 ``D1_CATALOG`` 已退役，D1 也不再并入 ``CYCLE_SHEET_FORMULAS``。

这里只留两份声明（守卫 ``tests/formula_management/test_d1_surfaced_catalog_parity.py`` 读它们）：

* :data:`D1_NO_COMPUTATION_SHEETS`：没有数值计算的表（守卫会证伪）；
* :data:`D1_SHARED_SHEETS`：与另一张表共用同一组条目的表（实例清单按此只出一份）。
"""
from __future__ import annotations

#: 没有数值计算的表 → 理由（守卫：其页面代码不得引用 D1 共享计算模块的导出函数）
D1_NO_COMPUTATION_SHEETS: dict[str, str] = {
    "D1A": "审计程序表：只记录程序执行状态与结论",
    "D1-14": "坏账准备会计政策检查：只有勾选与文字说明，唯一的 computed 用于控制明细是否展开",
}

#: 与另一张表共用同一组条目的表（守卫按此认定覆盖；两版附注在坐标目录里都没有独立节点，归到审定表 D1-1 显示）
D1_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}
