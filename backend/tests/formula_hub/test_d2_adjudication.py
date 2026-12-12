"""D2 审定表模型：与前端 ``d2AdjudicationModel`` 逐值对拍 + 不完整判定（spec formula-hub-data-chain-closure §8.8）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.formula_hub import d2_adjudication as m

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d2_adjudication_parity.json"


def _cases():
    return json.loads(FIXTURE.read_text("utf-8"))["cases"]


def _close(actual, expected, path="") -> None:
    if isinstance(expected, dict):
        assert set(actual) == set(expected), path
        for k in expected:
            _close(actual[k], expected[k], f"{path}.{k}")
    elif isinstance(expected, list):
        assert len(actual) == len(expected), path
        for i, (a, e) in enumerate(zip(actual, expected)):
            _close(a, e, f"{path}[{i}]")
    elif isinstance(expected, bool) or isinstance(expected, str) or expected is None:
        assert actual == expected, path
    else:
        assert actual == pytest.approx(expected, abs=1e-9), path


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["name"])
def test_matches_frontend_fixture(case) -> None:
    _close(m.totals_from_remarks(case["remarks"]), case["expected"])


def test_fixture_covers_the_branches() -> None:
    names = {c["name"] for c in _cases()}
    assert {"detail_sumif_with_unclassified", "detail_wins_over_manual", "no_detail_manual", "empty", "bad_json"} <= names


@pytest.mark.parametrize("raw, expected", [
    ("10abc", 10.0), (" 7 ", 7.0), ("1,000", 1.0), ("0x10", 0.0), ("", 0.0), (None, 0.0), (True, 0.0),
    ([5], 5.0), ({"a": 1}, 0.0), ("-.5e1", -5.0), ("\u30003", 3.0), ("abc", 0.0), (float("nan"), 0.0),
])
def test_parse_num_follows_js_parse_float(raw, expected) -> None:
    assert m.parse_num(raw) == expected


def _remarks(rows, bd=True):
    out = {m.DETAIL_ITEM: json.dumps(rows, ensure_ascii=False)}
    if bd:
        out["D2-bd-aging-rows"] = json.dumps([{"rowId": "fixed-aging", "isFixed": True, "currentAudited": 5}])
    return out


def test_gap_reason_names_unclassified_rows_and_missing_bad_debt() -> None:
    ok = [{"creditRiskClassification": "账龄组合", "currentUnadjusted": 10, "currentAudited": 10}]
    assert m.gap_reason(m.totals_from_remarks(_remarks(ok))) is None
    loose = ok + [{"creditRiskClassification": "", "currentUnadjusted": 3, "currentAudited": 3}]
    reason = m.gap_reason(m.totals_from_remarks(_remarks(loose)))
    assert reason and "1 行未填" in reason and "3.00" in reason
    zero_loose = ok + [{"creditRiskClassification": "", "currentUnadjusted": 0}]
    assert m.gap_reason(m.totals_from_remarks(_remarks(zero_loose))) is None, "全零的未分类行不算缺口"
    assert "D2-3" in m.gap_reason(m.totals_from_remarks(_remarks(ok, bd=False)))
    assert "还没有行" in m.gap_reason(m.totals_from_remarks({}))
