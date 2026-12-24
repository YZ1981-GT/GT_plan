"""E1 值来源健康五态与 surfaced 挂载。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.formula_hub import checklist_value_sources as cvs
from app.services.formula_hub import e1_formula_instance as e1fi
from app.services.formula_hub import formula_instance as fi
from app.services.formula_hub.e1_source_health import (
    _latest_relevant_update, _source_item_ids, classify_source_health,
)
from app.services.formula_push.bindings import e1_calc
from app.services.formula_hub.formula_subjects import SUBJECTS

T0 = datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)


def test_source_health_five_states():
    assert classify_source_health({}, {})["status"] == "no_source"
    assert classify_source_health({"a": 1}, {})["status"] == "missing"
    assert classify_source_health({"a": 1}, {"a": 2})["status"] == "stale"
    assert classify_source_health({"a": 1}, {"a": 1, "old": 3})["status"] == "stale"
    assert classify_source_health({"a": 1}, {"a": 1}, invalid_rows=1)["status"] == "invalid"
    fresh = classify_source_health({"a": 1.0}, {"a": 1}, source_updated_at=T0,
                                   provenance_updated_at=T0 + timedelta(seconds=1))
    assert fresh["status"] == "fresh" and fresh["actual_count"] == 1


def test_source_health_detects_timestamp_staleness_even_when_values_equal():
    stale = classify_source_health({"a": 1}, {"a": 1}, source_updated_at=T0,
                                   provenance_updated_at=T0 - timedelta(seconds=1))
    assert stale["status"] == "stale" and "更新时间" in stale["reason"]


def test_source_health_normalizes_naive_timestamps_and_ignores_unowned_e1_items():
    naive = T0.replace(tzinfo=None)
    latest = _latest_relevant_update([
        {"item_id": "E1-adj-rows", "updated_at": naive},
        {"item_id": "E1-unowned-note", "updated_at": T0 + timedelta(days=1)},
    ], {"E1-adj-rows"})
    assert latest == T0
    health = classify_source_health({"a": 1}, {"a": 1}, source_updated_at=naive,
                                    provenance_updated_at=T0 + timedelta(seconds=1))
    assert health["status"] == "fresh"
    assert health["source_updated_at"].endswith("+00:00")


def test_source_health_tracks_real_adjudication_input_items_not_output_prefixes():
    items = _source_item_ids(cvs)
    assert "E1-adj-rows" not in items, "E1-adj-rows 是 provenance 输出身份，不是真实 checklist 输入"
    assert e1_calc.CASH_TOTAL_KEYS["ending"] in items
    assert e1_calc.bank_total_key("institution", "ending") in items
    assert e1_calc.local_adj_key("cash", "ending") in items
    assert "E1-bank-detail-rows" in items


def test_generic_build_entries_attaches_subject_health_to_every_e1_entry():
    spec = SUBJECTS["E1"]
    meta = fi.load_meta(fi.meta_path("E1"))[:2]
    sheets = frozenset(sheet for item in meta for sheet in item["sheets"])
    health = {"status": "fresh", "text": "E1 值来源已同步", "reason": "一致"}
    snap = fi.Snapshot(subject="E1", wp_id="wp", sheets=sheets, facts={"source_health": health})
    entries = fi.build_entries(spec, meta, snap)
    assert entries and all(entry["source_health"] == health for entry in entries)


@pytest.mark.asyncio
async def test_e1_facts_loader_returns_health(monkeypatch):
    async def fake_year(_db, _project):
        return 2025

    async def fake_health(_db, wp, project, year):
        assert (wp, project, year) == ("wp", "project", 2025)
        return {"status": "fresh", "text": "E1 值来源已同步", "reason": "一致"}

    monkeypatch.setattr(fi, "_project_year", fake_year)
    from app.services.formula_hub import e1_source_health
    monkeypatch.setattr(e1_source_health, "compute_e1_source_health", fake_health)
    facts = await e1fi.facts_loader(object(), "wp", "project", [])
    assert facts["source_health"]["status"] == "fresh"
