"""H 循环（固定资产）审定表值来源的循环代号注册表（spec h-cycle-formula-second-tier-closure 波次 2）。

与 F 循环（:mod:`f_cycle_registry`）不同：H 循环**不做审定表行同步**（H1 走 ``wp_table_linkage.json``
路径 A，H2~H10 审定表由前端读时现算），只把检查表 / 审定表派生值与前端已存标量写进值来源库。
伴生模块 :mod:`checklist_h_sources` 暴露与 F 系相同的一对入口：

* ``records(wp_id, responses) -> list[Record]``：按前端权威实现重算 / 透传；
* ``prune_items(wp_code) -> list[str]``：该科拥有的检查表条目（清旧键用）。

本模块**不得**在顶层 import ``checklist_value_sources``（后者在函数内懒加载，反向依赖会成环）。
🔴 H1 不登记（路径 A，键归 ``table_linkage._save_provenance`` 管，prune 前缀不得含 ``H1-1-*``）；
H7 不登记（审定表前端未实现，extract ``Unavailable``，见 KEYS_FINAL.md 裁决）。
"""
from __future__ import annotations

from typing import Any

#: 循环代号 → 伴生模块（H2~H10 全部走同一个模块，键名逐科定死见 KEYS_FINAL.md）
_H_MODULE = "app.services.formula_hub.checklist_h_sources"

H_CYCLE_MODULES: dict[str, str] = {code: _H_MODULE for code in (
    "H2", "H3", "H4", "H5", "H6", "H8", "H9", "H10",
)}


def h_codes() -> tuple[str, ...]:
    return tuple(H_CYCLE_MODULES)


def records_for(code: str, wp_id: Any, responses: Any) -> list:
    if code not in H_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_H_MODULE).records(code, wp_id, responses))


def prune_items_for(code: str) -> list[str]:
    if code not in H_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_H_MODULE).prune_items(code))