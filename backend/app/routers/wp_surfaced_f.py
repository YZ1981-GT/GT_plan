"""F 循环底稿公式 surfacing 的共用页签登记（旧静态目录已退役）。

F1~F5 的静态公式目录已随元数据化退役（spec formula-center-subject-rollout 批 2）：公式中心读
``backend/data/formula_meta/f1~f5.json``（前端 JSDoc 标签生成），旧 CATALOG 不再被
``wp_formula._build_surfaced_formulas`` 消费（E1/F1~F5 走 META_SUBJECTS 分支）。
「无计算」登记在 tests/formula_management/subject_guard_registry.py。本文件只保留实例服务
仍在读的共用页签登记 F3_SHARED_SHEETS。
"""
from __future__ import annotations

#: F3 附注两版共用一份条目（spec formula-center-subject-rollout 批 2：与 D5~D7 同形，经
#: ``formula_subjects.SUBJECTS["F3"].shared_sheets`` 在实例清单归并）
F3_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}
