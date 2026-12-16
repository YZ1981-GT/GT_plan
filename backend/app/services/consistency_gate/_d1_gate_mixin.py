"""一致性门控 — D1 检查方法 mixin（照 _d4_checks 样板从 _impl 借方法，避免 _d1_checks 循环导入 _impl）。"""
from __future__ import annotations

from app.services.consistency_gate._impl import ConsistencyGate as _Impl


class D1ChecksMixin:
    """D1 应收票据勾稽（组合类见 _gate.ConsistencyGate）。"""

    check_d1_receivable_reconciliation = _Impl.check_d1_receivable_reconciliation