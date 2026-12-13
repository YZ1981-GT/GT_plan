"""D1 公式中心：给实例条目附当前值（spec d1-formula-center-value-and-binding-closure R4 / design C4）。

纯函数，供 :mod:`d1_formula_instance` 调用；值绑定登记在 :mod:`d1_value_bindings`，按 :func:`value_shape` 三种形状组装：

* **single**（一条公式 = 一个值）：``current_value`` + ``value_key``，语义同改动前（``{k}`` = 实例键，遇「未识别种类」
  或无实例键不出值；非模板绑定落在展开条目上也不出值）；
* **parts**（一条公式并列登记几个值，如「借方合计 / 贷方合计」）：``current_values = [{label, value, value_key}]``，
  段名取绑定的 ``label``，否则取元数据 ``name`` 按「 / 」拆分的第 ``part`` 段；无记录的段 ``value`` 为 None，
  全部无记录不带该字段；
* **rows**（逐行值）：``value_summary = {count, value_key_prefixes}``，``count`` = 有任一绑定字段记录的不同行数
  （行 = ``(条目, row)``，聚合行 ``_aggregate`` 不算）；不带 ``current_value``（不挑一行冒充当前值）；count 为 0 不带字段。

只用 ``values`` 里已有的记录组装，不造值（R4.4）；新增字段都是可选的（R12.1）。绑定登记了 ``unit``（比率 / 判定）时
single 另带 ``value_unit``、parts 每段另带 ``unit``，前端据此显示百分比 / 是否；没登记的不带。

勾稽状态由 :func:`attach_check` 按 :data:`d1_value_bindings.CHECK_BINDINGS` 附 ``check_status``（R6.3 / R6.4 / C6）。

spec formula-center-generalization-and-coverage C4：组装逻辑移到通用模块 :mod:`formula_values`，本模块是
``subject="D1"`` 的包装，旧签名不变。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import formula_values as _fv
from app.services.formula_hub.d1_value_bindings import SUBJECT
from app.services.formula_hub.formula_values import PART_SEPARATOR, UNCLASSIFIED_KEY

__all__ = ["PART_SEPARATOR", "UNCLASSIFIED_KEY", "attach_check", "attach_values", "single_value_key"]


def single_value_key(meta_id: str, wp_id: str, instance_key: str | None) -> str | None:
    """single 形状的候选值来源键；其他形状返回 None。"""
    return _fv.single_value_key(SUBJECT, meta_id, wp_id, instance_key)


def attach_values(entry: dict[str, Any], meta_id: str, wp_id: str, instance_key: str | None,
                  values: Mapping[str, Any], *, name: str | None = None) -> dict[str, Any]:
    """按值绑定给条目附当前值字段（原地修改并返回 ``entry``）；``name`` 缺省取条目 ``row_name``（多段段名用）。"""
    return _fv.attach_values(entry, SUBJECT, meta_id, wp_id, instance_key, values, name=name)


def attach_check(entry: dict[str, Any], meta_id: str, checks: Mapping[str, Mapping[str, Any]] | None,
                 at: str | None, *, check_bindings: Mapping[str, str] | None = None) -> dict[str, Any]:
    """按勾稽绑定附 ``check_status = {ok, diff, at}``（R6.3 / R6.4，原地修改并返回 ``entry``）。

    ``meta_id`` 不在勾稽绑定里或 ``checks`` 为 None（运行记录读取失败）⇒ 不加字段；映射里缺该勾稽标识
    （无运行 / 旧记录无 ``checks`` / 本次未产出）⇒ ``ok`` / ``diff`` 为 None，前端显示「未刷新」。
    ``check_bindings`` 缺省用 :data:`d1_value_bindings.CHECK_BINDINGS`（性质测试可传入）。
    """
    return _fv.attach_check(entry, SUBJECT, meta_id, checks, at, check_bindings=check_bindings)
