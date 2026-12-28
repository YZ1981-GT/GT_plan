"""一键抽凭批量请求/期间模式/抽取筛选补充测试。"""

from __future__ import annotations

import pytest


def _sample(no: str, fp: str, debit: str = "10") -> dict:
    return {
        "voucher_no": no,
        "voucher_date": "2025-06-01",
        "debit_amount": debit,
        "credit_amount": None,
        "summary": "测试",
        "line_fp": fp,
        "voucher_key": f"k-{no}",
        "counterpart_account": "1002",
    }


def test_batch_request_can_ask_for_the_remaining_period():
    from app.routers.voucher_sampling_batch import BatchRunRequest

    body = BatchRunRequest(item_id="G7-10-voucher-samples", final_population_mode="remaining")
    assert body.final_population_mode == "remaining"
    assert BatchRunRequest(item_id="D5-2-rows").final_population_mode is None


def test_population_mode_summary_lets_the_user_pick_the_remaining_period():
    from datetime import date

    from app.services.sampling_final_population import InterimWork, PhaseContext
    from app.services.voucher_sampling_batch import attach_population_trace, population_mode_summary

    interim = InterimWork(batch_count=1, sample_count=2, line_count=2)
    summary = population_mode_summary([
        PhaseContext("final", date(2025, 6, 30), date(2025, 12, 31), interim, None),
    ])
    assert summary == {
        "required": True,
        "default_mode": "full_minus_interim",
        "workpaper_count": 1,
        "remaining_available": True,
    }
    agreed = population_mode_summary([
        PhaseContext("final", date(2025, 6, 30), None, interim, "remaining"),
        PhaseContext("final", date(2025, 6, 30), None, interim, "remaining"),
    ])
    assert agreed["default_mode"] == "remaining" and agreed["workpaper_count"] == 2
    mixed = population_mode_summary([
        PhaseContext("final", date(2025, 6, 30), None, interim, "remaining"),
        PhaseContext("final", date(2025, 6, 30), None, interim, "full_minus_interim"),
    ])
    assert mixed["default_mode"] == "full_minus_interim"
    blocked = population_mode_summary([
        PhaseContext("final", None, None, interim, "remaining"),
    ])
    assert blocked["remaining_available"] is False
    assert blocked["default_mode"] == "full_minus_interim"
    none = population_mode_summary([
        PhaseContext("preliminary", date(2025, 6, 30), None, interim, None),
    ])
    assert none["required"] is False and none["default_mode"] is None

    criteria = {"phase": "final"}
    attach_population_trace(criteria, {"final_population": {"mode": "remaining", "date_start": "2025-07-01"}})
    assert criteria["final_population_mode"] == "remaining"
    assert criteria["final_population"]["date_start"] == "2025-07-01"
    other = {"phase": "final"}
    attach_population_trace(other, {})
    assert "final_population_mode" not in other


def test_extract_filters_follow_side_and_post_window():
    from datetime import date

    from app.services.voucher_sampling_batch import (
        BATCH_TARGETS,
        POST_WINDOW_DAYS,
        extract_filters,
        needs_post_pass,
        select_samples,
    )

    by_item = {item.item_id: item for item in BATCH_TARGETS}
    end = date(2025, 12, 31)
    credit_post = extract_filters(by_item["F1-vc-post-rows"], ["2202"], end)
    assert credit_post["direction_filter"] == "credit"
    assert credit_post["date_from"] == "2026-01-01"
    assert POST_WINDOW_DAYS == 90
    assert credit_post["date_to"] == "2026-03-31"
    current = extract_filters(by_item["D2-vc-current-rows"], ["1122"], end)
    assert current == {"account_codes": ["1122"]}
    assert "date_from" not in extract_filters(by_item["D2-vc-post-rows"], ["1122"], None)
    packed = extract_filters(by_item["K1-12-voucher-check"], ["1221"], end, post=True)
    assert packed["date_from"] == "2026-01-01" and "direction_filter" not in packed
    assert needs_post_pass(by_item["K1-12-voucher-check"])
    assert needs_post_pass(by_item["G6-15-rows"])
    assert not needs_post_pass(by_item["J1-8-voucher-check"])
    assert not needs_post_pass(by_item["D2-vc-post-rows"])
    # 页面有期后段的才写期后数组；K2/K4/K7/K8-8/K9-8/M1/M2/N2 页面没有，写了看不到
    with_post = {item.item_id for item in BATCH_TARGETS if item.post_key}
    assert with_post == {
        "G5-12-voucher-check", "K1-12-voucher-check", "K3-7-voucher-check", "K5-7-voucher-check",
    }

    late = dict(_sample("记-后", "fp-late"), voucher_date="2026-01-10")
    early = dict(_sample("记-前", "fp-early"), voucher_date="2025-12-20")
    picked = select_samples([late, early], "", "post", "2025-12-31")
    assert [row["voucher_no"] for row in picked] == ["记-后"]
    assert select_samples([early], "credit", "", "") == []
