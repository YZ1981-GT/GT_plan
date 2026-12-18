"""一致性门控 — L 循环八科目勾稽 Mixin（组合进 _gate.ConsistencyGate）。

照 :mod:`_d1_gate_mixin` 先例独立成文件：tasks 4.2 明示「建 `_l_checks.py` + `_l_gate_mixin.py`」
（D-cycle 因方法少且 _d4 先例在前选了伴生尾部，L 系按三件套原文拆分）。import 放模块尾部——
_impl 定义完 check_l_cycle_hub_checks 后才能借。
"""
from __future__ import annotations

from app.services.consistency_gate._impl import ConsistencyGate as _Impl  # noqa: E402 须在 _impl 定义 L 循环方法后导入


class LCycleChecksMixin:
    """L 循环八科目统一勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_l_cycle_hub_checks = _Impl.check_l_cycle_hub_checks

    # 🔴 helper 必须一并借：组合类不是 _Impl 子类，主方法体内的 ``self._l_cycle_subject_items``
    # 与 ``self._L_CYCLE_STRUCTURAL_SUFFIXES`` 只会在 _Impl 上解析；只借主方法 ⇒ 生产入口
    # （router/签字/导出走 _gate.ComboConsistencyGate）跑 hub 检查必 AttributeError，被 ``@_guarded``
    # 吞成单条 exception 条目（tmp_i_gate/gate_rehearsal.py 演练实证的同型缺陷）。
    _l_cycle_subject_items = _Impl._l_cycle_subject_items
    _L_CYCLE_STRUCTURAL_SUFFIXES = _Impl._L_CYCLE_STRUCTURAL_SUFFIXES
