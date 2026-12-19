"""I 循环（无形资产）审定表值来源的循环代号注册表（spec i-cycle-formula-second-tier-closure 波次 2）。

与 F/H 循环同型：I 循环**不做审定表行同步**（I1 走 ``wp_table_linkage.json`` 路径 A），只把审定表
前端已存锚点标量写进值来源库。伴生模块 :mod:`checklist_i_sources` 暴露一对入口：

* ``records(code, wp_id, responses) -> list[Record]``：标量透传（KEYS_FINAL.md 数值型键）；
* ``prune_items(code) -> list[str]``：该科拥有的条目（清旧键用）。

本模块**不得**在顶层 import ``checklist_value_sources``（后者在函数内懒加载，反向依赖会成环）。
🔴 I1 不登记 ``I1-2-rows`` 明细关联（路径 A，键归 ``table_linkage._save_provenance`` 管，
prune 前缀不得含 ``I1-2-rows`` / ``I1-adj-*-rows``）。
"""
from __future__ import annotations

from typing import Any

#: 循环代号 → 伴生模块（I1~I6 全部走同一个模块，键名逐科定死见 KEYS_FINAL.md）
_I_MODULE = "app.services.formula_hub.checklist_i_sources"

I_CYCLE_MODULES: dict[str, str] = {code: _I_MODULE for code in ("I1", "I2", "I3", "I4", "I5", "I6")}


def i_codes() -> tuple[str, ...]:
    return tuple(I_CYCLE_MODULES)


def records_for(code: str, wp_id: Any, responses: Any) -> list:
    if code not in I_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_I_MODULE).records(code, wp_id, responses))


def prune_items_for(code: str) -> list[str]:
    if code not in I_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_I_MODULE).prune_items(code))
