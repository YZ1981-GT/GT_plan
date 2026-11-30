from __future__ import annotations

from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.services.disclosure_engine import RefillReport
from app.services.note_wp_mapping_service import _finalize_refill_report


@pytest.mark.asyncio
async def test_value_unchanged_success_is_cleared():
    db = AsyncMock()
    project_id = uuid4()
    report = RefillReport(
        requested_sections=["八、1"],
        sections_recomputed=["八、1"],
        changed_sections=[],
    )

    with (
        patch(
            "app.services.note_wp_mapping_service._apply_final_note_formulas",
            new=AsyncMock(return_value={
                "formula_updated": 0,
                "formula_sections": [],
                "formula_failed_sections": [],
                "formula_errors": [],
                "formula_differs": 0,
            }),
        ),
        patch(
            "app.services.stale_state.clear_note_stale",
            new=AsyncMock(return_value=1),
        ) as clear,
    ):
        await _finalize_refill_report(db, project_id, 2025, report)

    assert report.recomputed_sections == ["八、1"]
    assert report.changed_sections == []
    assert report.failed_sections == []
    assert report.cleared_sections == ["八、1"]
    clear.assert_awaited_once_with(
        db, project_id, sections=["八、1"], year=2025
    )


@pytest.mark.asyncio
async def test_formula_failure_is_removed_from_clear_set():
    db = AsyncMock()
    project_id = uuid4()
    report = RefillReport(
        requested_sections=["八、1", "八、2"],
        sections_recomputed=["八、1", "八、2"],
        changed_sections=["八、1"],
    )

    with (
        patch(
            "app.services.note_wp_mapping_service._apply_final_note_formulas",
            new=AsyncMock(return_value={
                "formula_updated": 0,
                "formula_sections": [],
                "formula_failed_sections": ["八、2"],
                "formula_errors": ["附注公式失败 八、2: ZeroDivisionError"],
                "formula_differs": 0,
            }),
        ),
        patch(
            "app.services.stale_state.clear_note_stale",
            new=AsyncMock(return_value=1),
        ) as clear,
    ):
        await _finalize_refill_report(db, project_id, 2025, report)

    assert report.recomputed_sections == ["八、1"]
    assert report.failed_sections == ["八、2"]
    assert report.cleared_sections == ["八、1"]
    assert report.error_details == [{
        "section": "八、2",
        "stage": "formula",
        "message": "附注公式失败 八、2: ZeroDivisionError",
    }]
    clear.assert_awaited_once_with(
        db, project_id, sections=["八、1"], year=2025
    )


@pytest.mark.asyncio
async def test_formula_written_section_is_changed():
    db = AsyncMock()
    project_id = uuid4()
    report = RefillReport(sections_recomputed=["八、3"])

    with (
        patch(
            "app.services.note_wp_mapping_service._apply_final_note_formulas",
            new=AsyncMock(return_value={
                "formula_updated": 1,
                "formula_sections": ["八、3"],
                "formula_failed_sections": [],
                "formula_errors": [],
                "formula_differs": 0,
            }),
        ),
        patch(
            "app.services.stale_state.clear_note_stale",
            new=AsyncMock(return_value=1),
        ),
    ):
        await _finalize_refill_report(db, project_id, 2025, report)

    assert report.changed_sections == ["八、3"]
    assert report.cleared_sections == ["八、3"]


def _formulas(failed=()):
    return AsyncMock(return_value={
        "formula_updated": 0, "formula_sections": [], "formula_failed_sections": list(failed),
        "formula_errors": [f"附注公式失败 {s}: X" for s in failed], "formula_differs": 0,
    })


@pytest.mark.asyncio
async def test_no_source_section_is_cleared_but_not_recomputed():
    """没有自动格的章节（关联方 / 或有事项等纯手工表）：没有上游可重算 ⇒ 刷新清掉一刀切标上的过期，
    但不计入「重算成功」；它也要跑附注公式（用户公式失败就留过期）。"""
    db = AsyncMock()
    project_id = uuid4()
    report = RefillReport(sections_recomputed=["八、1"], no_source_sections=["十一、关联交易情况", "八、90"])
    apply = _formulas(failed=["八、90"])
    with (
        patch("app.services.note_wp_mapping_service._apply_final_note_formulas", new=apply),
        patch("app.services.stale_state.clear_note_stale", new=AsyncMock(return_value=2)) as clear,
    ):
        await _finalize_refill_report(db, project_id, 2025, report)

    assert apply.await_args.args[3] == ["八、1", "十一、关联交易情况", "八、90"]
    assert report.recomputed_sections == ["八、1"]
    assert report.cleared_sections == ["八、1", "十一、关联交易情况"]
    clear.assert_awaited_once_with(db, project_id, sections=["八、1", "十一、关联交易情况"], year=2025)


@pytest.mark.asyncio
async def test_failed_section_listed_as_no_source_is_not_cleared():
    db = AsyncMock()
    project_id = uuid4()
    report = RefillReport(failed_sections=["八、5"], no_source_sections=["八、5"])
    with (
        patch("app.services.note_wp_mapping_service._apply_final_note_formulas", new=_formulas()),
        patch("app.services.stale_state.clear_note_stale", new=AsyncMock(return_value=0)) as clear,
    ):
        await _finalize_refill_report(db, project_id, 2025, report)
    assert report.cleared_sections == []
    clear.assert_not_awaited()
