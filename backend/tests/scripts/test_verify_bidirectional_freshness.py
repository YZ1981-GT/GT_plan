# -*- coding: utf-8 -*-
"""体检脚本 ⑤′：已发布在线编辑版本 有效 / 过期 / 无契约 判定。

spec: workpaper-sync-online-edit-availability-closure · R1.1

判据与运行时同一口径：contract slot ↔ 契约 canonical digest（`assert_contract_identity_frozen`），
template / instrumentation slot ↔ 契约声明的两个 definition digest（`assert_matches_bundle_slots`）。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "e2e" / "verify_bidirectional_roundtrip.py"


def _load():
    spec = importlib.util.spec_from_file_location("verify_bidirectional_roundtrip", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


M = _load()
EXPECTED = {"contract": "c1", "template": "t1", "instrumentation": "i1"}


def _row(wp, entry, adapter, client, c="c1", t="t1", i="i1"):
    return {"wp_id": wp, "entry_id": entry, "adapter_id": adapter, "client_name": client,
            "contract_slot_digest": c, "template_slot_digest": t, "instrumentation_slot_digest": i}


def test_classify_current_stale_no_contract():
    assert M.classify_representation(EXPECTED, dict(EXPECTED)) == ("current", [])
    assert M.classify_representation(EXPECTED, {**EXPECTED, "contract": "old"}) == ("stale", ["contract"])
    # 只有 template / instrumentation 变了也算过期（运行时 assert_matches_bundle_slots 同样拒）
    assert M.classify_representation(EXPECTED, {**EXPECTED, "instrumentation": "old"}) == (
        "stale", ["instrumentation"])
    assert M.classify_representation(None, dict(EXPECTED)) == ("no_contract", [])
    # 入口生效能力不是 bidirectional：界面本就不开放在线编辑，不是重发布对象（先于 digest 判定）
    assert M.classify_representation(EXPECTED, {**EXPECTED, "contract": "old"}, offered=False) == (
        "not_offered", [])
    # 运行时指针没指向该版本：界面等于未发布（adapter_not_registered），即使 digest 全对也不可用
    assert M.classify_representation(EXPECTED, dict(EXPECTED), bound=False) == ("unbound", [])


def test_report_aggregates_by_state_and_client_and_caches_contract_loads():
    calls: list[str] = []

    def digests_of(aid):
        calls.append(aid)
        return None if aid == "opaque" else EXPECTED

    rows = [
        _row("w1", "xlsx/a", "a", "甲"),
        _row("w2", "xlsx/a", "a", "乙", c="old", t="old"),
        _row("w3", "opaque-x", "opaque", "乙"),
    ]
    rows.append(_row("w4", "xlsx/pending", "a", "甲", c="old"))
    rows.append({**_row("w5", "xlsx/a", "a", "甲"), "has_pointer": False})
    rep = M.freshness_report(rows, digests_of=digests_of, offered_of=lambda eid: eid != "xlsx/pending")
    assert rep["total"] == 5
    assert rep["by_state"] == {"current": 1, "stale": 1, "unbound": 1, "no_contract": 1, "not_offered": 1}
    assert rep["by_client"]["乙"] == {"current": 0, "stale": 1, "unbound": 0, "no_contract": 1, "not_offered": 0}
    assert [i["mismatched"] for i in rep["items"]] == [[], ["contract", "template"], [], [], []]
    assert calls == ["a", "opaque"], "同一 adapter 只加载一次契约"


def test_sql_takes_latest_generation_per_workpaper_and_entry():
    sql = " ".join(M.FRESHNESS_SQL.split())
    assert "DISTINCT ON (r.wp_id, r.entry_id)" in sql
    assert "ORDER BY r.wp_id, r.entry_id, r.generation DESC, r.created_at DESC" in sql
    for col in ("contract_slot_digest", "template_slot_digest", "instrumentation_slot_digest"):
        assert f"b.{col}" in sql
    # 已删除的底稿 / 项目 / 索引行与运行时注册同样不可见，不计入（否则会把它们误报成可用或过期）
    assert "w.is_deleted = false AND p.is_deleted = false AND i.is_deleted = false" in sql
    # 运行时只认 entry_state 指针：没指针的版本要单独标出来（否则 J1 / L5 这类会被误报为可用）
    assert "LEFT JOIN working_paper_sync_entry_state s ON s.wp_id = r.wp_id AND s.entry_id = r.entry_id" in sql
    assert "s.current_representation_id = r.id) AS has_pointer" in sql


# ── 整册真栈脚本：只对 current 版本跑、按阶段汇总失败 ─────────────────────────
_FULL_BOOK = _SCRIPT.with_name("verify_full_book_real_stack.py")


def _load_full_book():
    spec = importlib.util.spec_from_file_location("verify_full_book_real_stack", _FULL_BOOK)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[spec.name] = mod  # dataclass 定义时要从 sys.modules 取所在模块
    spec.loader.exec_module(mod)
    return mod


def test_full_book_targets_only_current_and_dedupes():
    FB = _load_full_book()
    report = {"items": [
        {"entry_id": "xlsx/a", "wp_id": "w1", "state": "current"},
        {"entry_id": "xlsx/a", "wp_id": "w1", "state": "current"},
        {"entry_id": "xlsx/b", "wp_id": "w2", "state": "stale"},
        # 没有运行时指针：注册一步必报 adapter_not_registered，不能当成整册体检对象
        {"entry_id": "xlsx/c", "wp_id": "w3", "state": "unbound"},
        {"entry_id": "xlsx/d", "wp_id": "w4", "state": "not_offered"},
        {"entry_id": "xlsx/e", "wp_id": "w5", "state": "current"},
    ]}
    assert FB.targets_from_report(report) == [("xlsx/a", "w1"), ("xlsx/e", "w5")]


def test_full_book_summary_groups_failures_by_stage_and_code():
    FB = _load_full_book()
    rs = [FB.BookResult("x", "1", state="pass"),
          FB.BookResult("x", "2", state="fail", stage="unmanaged", error_code="unmanaged_region_drift"),
          FB.BookResult("x", "3", state="fail", stage="unmanaged", error_code="unmanaged_region_drift"),
          FB.BookResult("x", "4", state="fail", stage="register", error_code="adapter_not_registered"),
          FB.BookResult("x", "5", state="uncovered", stage="store")]
    s = FB.summarize(rs)
    assert s["by_state"] == {"pass": 1, "fail": 3, "uncovered": 1}
    assert s["fail_by_stage"] == {"unmanaged:unmanaged_region_drift": 2, "register:adapter_not_registered": 1}
