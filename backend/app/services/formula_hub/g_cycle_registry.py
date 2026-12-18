"""G 循环（金融资产投资）审定表值来源的循环代号注册表（spec g-cycle-formula-second-tier-closure 波次 3）。

与 I/H/L 循环同型：G 循环**不做审定表行同步**（行清单键真库全 NULL/'[]'，ROI_TABLE B2 终裁），
只把审定表前端已存的审定结论键（conclusion 列）写进值来源库。伴生模块 :mod:`checklist_g_details`
暴露一对入口：

* ``records(code, wp_id, responses) -> list[Record]``：结论键透传（G2~G5/G8~G11 八科）；
* ``prune_items(code) -> list[str]``：该科拥有的条目（清旧键用）。

🔴 G1/G6 结论键不登记（``balance_adj_extract.AUDITED_SOURCES`` 裁决 ``Unavailable``：
G1 宿主只收 1501 事件、G6 发布码 1505 vs 监听 1503，键从未写入；缺陷记录不修，design §8.1~8.2）。
本模块**不得**在顶层 import ``checklist_value_sources``（反向依赖会成环）。
"""
from __future__ import annotations

from typing import Any

#: 循环代号 → 伴生模块（键名逐科定死见 ROI_TABLE.md / checklist_g_details 文件头）
_G_MODULE = "app.services.formula_hub.checklist_g_details"


def g_codes() -> tuple[str, ...]:
    """G1~G14 全部主底稿码（含 G1/G6——保存钩子要能识别，records/prune 由注册表内部裁掉）。"""
    return tuple(f"G{i}" for i in range(1, 15))


#: 有结论键登记的八科（records/prune 只对这些科产出）
_RECORD_CODES = ("G2", "G3", "G4", "G5", "G8", "G9", "G10", "G11")


def records_for(code: str, wp_id: Any, responses: Any) -> list:
    if code not in _RECORD_CODES:
        return []
    from importlib import import_module

    return list(import_module(_G_MODULE).records(code, wp_id, responses))


def prune_items_for(code: str) -> list[str]:
    if code not in _RECORD_CODES:
        return []
    from importlib import import_module

    return list(import_module(_G_MODULE).prune_items(code))