"""M/N 循环（股东权益 / 税费）审定表值来源的循环代号注册表（spec m-n-cycle-formula-second-tier-closure 波次 2）。

与 I/H/L 循环同型：M/N 循环**不做审定表行同步**（行清单 / entries / disclosure JSON 真库无
消费价值，KEYS_FINAL 终裁），只把审定表锚点标量（推送规则 ``M{c}.tb_amount`` / ``N{c}.tb_amount``
写入的 ``*-1-tb-amount``、M6 前端保存的审定合计四键、N3 conclusion 列合计）写进值来源库。
伴生模块 :mod:`checklist_mn_sources` 暴露一对入口：

* ``records(code, wp_id, responses) -> list[Record]``：标量透传（KEYS_FINAL.md 数值型键，0 值不记）；
* ``prune_items(code) -> list[str]``：该科拥有的条目（清旧键用）。

本模块**不得**在顶层 import ``checklist_value_sources``（后者在函数内懒加载，反向依赖会成环）。
🔴 M8 一般风险准备无标准科目（无推送规则），登记但恒空产出（照 L7/I5 先例）；
🔴 N3 的条目在 conclusion 列（N3Binding storage_field），列选择由伴生模块 _SCALARS 登记，
prune 前缀照常覆盖。
"""
from __future__ import annotations

from typing import Any

#: 循环代号 → 伴生模块（M1~M10 / N1~N5 全部走同一个模块，键名逐科定死见 KEYS_FINAL.md）
_MN_MODULE = "app.services.formula_hub.checklist_mn_sources"

MN_CYCLE_MODULES: dict[str, str] = {
    code: _MN_MODULE
    for code in ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10",
                 "N1", "N2", "N3", "N4", "N5")
}


def mn_codes() -> tuple[str, ...]:
    return tuple(MN_CYCLE_MODULES)


def records_for(code: str, wp_id: Any, responses: Any) -> list:
    if code not in MN_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_MN_MODULE).records(code, wp_id, responses))


def prune_items_for(code: str) -> list[str]:
    if code not in MN_CYCLE_MODULES:
        return []
    from importlib import import_module

    return list(import_module(_MN_MODULE).prune_items(code))