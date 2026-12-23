"""事件箱只做留痕（spec attachment-evidence-policy-closure R6 / ADR-AEP-06）。

原消费者 ``StaleClosureWorker`` 生产零调用，事件名、payload、URI、边方向均与生产方不一致，已删除；
统一证据图（法定保全、归档清单、影响查询在用）保留。本文件钉住这两点：删掉的不许悄悄加回来
（要补消费者须先统一契约并另立 spec），留下的不许被连带删掉。
"""

from __future__ import annotations

from app.services.evidence_governance import unified_graph_builder as ugb

REMOVED = ("StaleClosureWorker", "ClosureResult", "STALE_CHANGE_SOURCE_EVENTS", "_key_to_uri",
           "SYNC_CLOSURE_THRESHOLD")
KEPT = ("UnifiedGraph", "UnifiedGraphBuilder", "EdgeProvenance", "GraphScope", "NormalizedEdge",
        "normalize_node_key", "compute_canonical_edge_hash", "normalize_evidence_dependency_edge",
        "normalize_acnr_edge", "normalize_legacy_edge")


def test_unwired_consumer_is_gone():
    assert [name for name in REMOVED if hasattr(ugb, name)] == []


def test_unified_graph_surface_kept_and_all_is_consistent():
    assert [name for name in KEPT if not hasattr(ugb, name)] == []
    assert sorted(ugb.__all__) == sorted(KEPT)


def test_legal_hold_and_archive_still_use_unified_graph():
    """法定保全、归档清单仍从本模块取统一图类型（删 worker 不能连带断掉它们）。"""
    from app.services.evidence_governance import archive_manifest_service, retention_legal_hold_service

    assert retention_legal_hold_service.UnifiedGraphBuilder is ugb.UnifiedGraphBuilder
    assert archive_manifest_service.GraphScope is ugb.GraphScope
