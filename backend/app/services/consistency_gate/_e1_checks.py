"""一致性门控 — E1 勾稽 mixin

两个来源：
- 旧体系 A：E1↔CFS 勾稽 3 条（E1 spec Sprint 1 Task 1.13，动态容差）；
- 公式中心：E1 货币资金四条勾稽（``_e1_cycle_checks.py`` 伴生，``_impl.check_e1_cycle_hub_checks``
  为主方法；D~N 域公式管理体检 2026-12-19 补接线，见该模块 docstring）。
"""
from __future__ import annotations

from app.services.consistency_gate._impl import ConsistencyGate as _Impl


class E1ChecksMixin:
    """E1 勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_e1_cfs_reconciliation = _Impl.check_e1_cfs_reconciliation

    check_e1_cycle_hub_checks = _Impl.check_e1_cycle_hub_checks

    # 🔴 helper 必须一并借（tmp_i_gate/gate_rehearsal.py 演练实证的同型缺陷）：组合类不是
    # _Impl 子类，主方法体内 ``self._E1_CYCLE_STRUCTURAL_SUFFIXES`` 只会在 _Impl 上解析；
    # 只借主方法 ⇒ 生产入口（router/签字/导出走 _gate.ConsistencyGate）跑 hub 检查必
    # AttributeError，被 ``@_guarded`` 吞成单条 exception 条目，勾稽在生产路径恒不执行。
    _E1_CYCLE_STRUCTURAL_SUFFIXES = _Impl._E1_CYCLE_STRUCTURAL_SUFFIXES
