"""多循环检查表来源分派（行数门禁拆分，2026-12-20）。

从主模块 :mod:`checklist_value_sources` 拆出 **F/H/I/L/M/N/J/K/G** 九个循环的分派块
（records + prune_prefixes 各一段 elif 链）。主文件保留 D1~E1 域的分派与生命周期函数。

依赖纪律（照各 cycle_registry 的约定反向钉死）：
- 本模块**不得**在顶层 import ``checklist_value_sources``（主模块在模块级 import 本模块，
  反向顶层依赖会成环）；本模块只在函数内懒加载各 ``*_cycle_registry``（它们是叶子模块，
  自身禁顶层反向依赖主模块，见各 registry 文件头）。
- 主模块通过 :data:`RECORDS_DISPATCH` / :data:`PRUNE_DISPATCH` 两张表查本模块的函数，
  不再保留逐循环 elif。

拆分背景：主文件 865→889 行（I/H 循环 hunk 未提交），远超 800 门禁且不在 whitelist；
按 checklist_d1_sampling / checklist_d1_totals 先例抽伴生，主文件回到 ~780 行。
"""

from __future__ import annotations

from typing import Any, Mapping

#: 与主模块 Record 类型同构（``tuple[key, value, atoms, item, label]``）。
#: 不直接 import 主模块（防环），类型只作注解；运行时主模块校验返回形状。
Record = tuple[Any, Any, list[dict[str, Any]], str, str]

#: 循环前缀 → registry 模块名（懒加载用）。F 循环是 ``startswith("F")`` 前缀匹配，单独判；
#: N 系在 M 系之后判不影响（M/N 前缀互斥）；J/K 各自单字母前缀（不是双字母「JK」——wp_code
#: 是 J1/J2/K1~K13，双字母前缀永远匹配不上，实踩教训）。
_CYCLES: tuple[tuple[str, str], ...] = (
    ("M", "mn_cycle_registry"),
    ("N", "mn_cycle_registry"),
    ("J", "jk_cycle_registry"),
    ("K", "jk_cycle_registry"),
    ("H", "h_cycle_registry"),
    ("I", "i_cycle_registry"),
    ("L", "l_cycle_registry"),
    ("G", "g_cycle_registry"),
)


def _registry_for(wp_code: str) -> str | None:
    """wp_code → 循环 registry 模块名；不是多循环分派域（D1~E1 / 非 F~G）⇒ None。"""
    if wp_code.startswith("F"):
        return "f_cycle_registry"
    for prefix, reg_name in _CYCLES:
        if wp_code.startswith(prefix):
            return reg_name
    return None


def records_for(wp_code: str, wp_id: Any,
                responses: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """F/H/I/L/M/N/J/K/G 九个循环：按注册表分派 ``records_for``；不属这些循环 ⇒ []。

    参数序与主模块 ``records()`` 的调用点一致（``(wp_code, wp_id, responses)``）。
    与主模块 ``records()`` 的原 elif 链逐一等价（含 F 前缀匹配、注释里钉的裁决：H1 路径 A、
    I1 路径 A、L 行清单不做、MN 行清单/entries/disclosure 不做、K2 动态行键不登记、J3 不适用、
    G1/G6 有意不登记）。
    """
    reg_name = _registry_for(wp_code)
    if reg_name is None:
        return []
    import importlib

    reg = importlib.import_module(f"app.services.formula_hub.{reg_name}")
    return reg.records_for(wp_code, wp_id, responses)


def prune_items_for(wp_code: str) -> list[str]:
    """同 :func:`records_for` 的 prune 版：返回该循环注册表声明的键前缀；不属 ⇒ []。"""
    reg_name = _registry_for(wp_code)
    if reg_name is None:
        return []
    import importlib

    reg = importlib.import_module(f"app.services.formula_hub.{reg_name}")
    return reg.prune_items_for(wp_code)
