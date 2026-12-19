"""J/K 循环审定表值来源的循环代号注册表（spec jk-cycle-formula-second-tier-closure 波次 2）。

与 I/H 循环同型：J/K 循环**不做审定表行同步**，只把审定表前端已存锚点标量（推送规则 / 保存写入的
remark 数值）写进值来源库。伴生模块 :mod:`checklist_jk_sources` 暴露一对入口：

* ``records(code, wp_id, responses) -> list[Record]``：标量透传（KEYS_BASE.md 数值可透传键）；
* ``prune_items(code) -> list[str]``：该科拥有的条目（清旧键用）。

本模块**不得**在顶层 import ``checklist_value_sources``（后者在函数内懒加载，反向依赖会成环）。
🔴 J3 不适用（组件目录存在但 0 个 @formula 标签、j3.json 0 条目、真库 0 行，J3_RULING.md）⇒ 不登记。
🔴 K2 逐行动态键 ``K2-1-r-{randomId}-*`` 不登记（rowId 随机后缀不稳定，KEYS_BASE 终裁）；
K7 特例：``K7-1-audited-total`` 是 ``balance_adj_extract.AUDITED_SOURCES`` 的推送读侧声明，
真库该键不存在，写入方跳过、prune 前缀不含它。
"""
from __future__ import annotations

from typing import Any

#: 循环代号 → 伴生模块（15 科全部走同一个模块，键名逐科定死见 KEYS_BASE.md）
_JK_MODULE = "app.services.formula_hub.checklist_jk_sources"

JK_CYCLE_MODULES: dict[str, str] = {
    code: _JK_MODULE
    for code in ("J1", "J2",
                 "K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "K9", "K10", "K11", "K12", "K13")
}


def jk_codes() -> tuple[str, ...]:
    return tuple(JK_CYCLE_MODULES)


def records_for(code: str, wp_id: Any, responses: Any) -> list:
    if code not in JK_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_JK_MODULE).records(code, wp_id, responses))


def prune_items_for(code: str) -> list[str]:
    if code not in JK_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_JK_MODULE).prune_items(code))