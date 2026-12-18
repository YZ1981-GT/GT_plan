"""L 循环（筹资）审定表值来源的循环代号注册表（spec l-cycle-formula-second-tier-closure 波次 2）。

与 I/H 循环同型：L 循环**不做审定表行同步**（行清单键真库全空，KEYS_FINAL 终裁），只把审定表
锚点标量（推送规则 ``L{c}.tb_amount`` 写入的 ``L{c}-1-tb-amount`` / L6 双前缀键）写进值来源库。
伴生模块 :mod:`checklist_l_sources` 暴露一对入口：

* ``records(code, wp_id, responses) -> list[Record]``：标量透传（KEYS_FINAL.md 数值型键）；
* ``prune_items(code) -> list[str]``：该科拥有的条目（清旧键用）。

本模块**不得**在顶层 import ``checklist_value_sources``（后者在函数内懒加载，反向依赖会成环）。
🔴 L6 的条目是 ``L6-L6-1-total-audited``（规则正式命名的双前缀键），prune 前缀不得想当然写
``L6-L6-1-tb-amount``；L7 不登记条目（无标准科目、无现行推送规则，历史存量不记）。
"""
from __future__ import annotations

from typing import Any

#: 循环代号 → 伴生模块（L1~L8 全部走同一个模块，键名逐科定死见 KEYS_FINAL.md）
_L_MODULE = "app.services.formula_hub.checklist_l_sources"

#: L0 函证程序表不在范围（无审定表锚点）；L7 登记但 _SCALARS 无条目（空产出合法，照 I5 先例）
L_CYCLE_MODULES: dict[str, str] = {code: _L_MODULE for code in ("L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8")}


def l_codes() -> tuple[str, ...]:
    return tuple(L_CYCLE_MODULES)


def records_for(code: str, wp_id: Any, responses: Any) -> list:
    if code not in L_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_L_MODULE).records(code, wp_id, responses))


def prune_items_for(code: str) -> list[str]:
    if code not in L_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_L_MODULE).prune_items(code))