"""F 循环（采购与付款）检查表值来源的循环代号注册表。

F2 / F3 / … 各自一个「伴生模块」（``checklist_fN_sources``），都暴露同一对入口：

* ``records(wp_id, responses) -> list[Record]``：按前端权威实现重算检查表派生值；
* ``prune_items() -> list[str]``：本模块拥有的检查表条目（清旧键用）。

主模块 :mod:`checklist_value_sources` 与挂钩 :mod:`linkage_fcycle` 只认本注册表，新增一个循环 =
写一个伴生模块 + 在 :data:`F_CYCLE_MODULES` 登记一行，不再改主模块 / refresh / table_linkage。

本模块**不得**在顶层 import ``checklist_value_sources``（后者在函数内懒加载本模块，反向依赖会成环）。
"""
from __future__ import annotations

import importlib
from typing import Any

F_CYCLE_MODULES: dict[str, str] = {
    "F1": "app.services.formula_hub.checklist_f1_sources",
    "F2": "app.services.formula_hub.checklist_f2_sources",
    "F3": "app.services.formula_hub.checklist_f3_sources",
    "F4": "app.services.formula_hub.checklist_f4_sources",
    "F5": "app.services.formula_hub.checklist_f5_sources",
}


def f_codes() -> tuple[str, ...]:
    return tuple(F_CYCLE_MODULES)


def _module(code: str):
    path = F_CYCLE_MODULES.get(code)
    return importlib.import_module(path) if path else None


def records_for(code: str, wp_id: Any, responses: Any) -> list:
    mod = _module(code)
    return list(mod.records(wp_id, responses)) if mod else []


def prune_items_for(code: str) -> list[str]:
    mod = _module(code)
    return list(mod.prune_items()) if mod else []
