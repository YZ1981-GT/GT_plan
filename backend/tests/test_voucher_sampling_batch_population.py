"""一键抽凭总体四态：未映射科目 / 无项目本级明细账 / 筛选后总体为零 / 可抽取。"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.routers import voucher_sampling_batch as batch
from app.services.voucher_sampling_batch import population_diagnosis
from tests._voucher_batch_no_lock import no_editing_lock  # noqa: F401

PID = uuid4()
WP_ID = uuid4()


def _sample(no: str, fp: str) -> dict:
    return {
        "voucher_no": no,
        "voucher_date": "2025-06-01",
        "debit_amount": "10",
        "credit_amount": None,
        "summary": "测试",
        "line_fp": fp,
        "voucher_key": f"k-{no}",
        "counterpart_account": "1002",
    }


@pytest.mark.parametrize(
    ("status", "codes", "labels", "message_part", "action_kinds"),
    [
        ("unmapped", ["1122"], "未映射科目", "未映射科目：1122", ["mapping"]),
        ("unmapped", [], "未映射科目", "未配置或未解析出可用抽凭科目", ["mapping"]),
        ("no_ledger", ["1122"], "无项目本级明细账", "集团项目不得以子公司账或合并结果替代", ["import_ledger"]),
        ("no_ledger_rows", ["1122"], "明细账无该科目分录", "明细账无该科目分录", ["ledger_filter"]),
        ("no_balance", ["1122"], "科目无余额/无分录", "科目无余额/无分录", ["view_tb"]),
        ("filtered_zero", ["1122"], "筛选后总体为零", "筛选后总体为零", ["ledger_filter", "workpaper_filter"]),
        ("extractable", ["1122"], "可抽取", "可抽取：科目 1122", []),
        ("pending_precheck", ["1122"], "待预检", "是否有可抽分录以预检为准", []),
    ],
)
def test_population_diagnosis_four_states_and_actions(
    status, codes, labels, message_part, action_kinds,
):
    result = population_diagnosis(
        status, project_id=PID, year=2025, wp_code="D2", wp_id=WP_ID,
        account_codes=codes, population_count=3 if status == "filtered_zero" else 0,
    )
    assert result["population_status"] == status
    assert result["reason_code"] == status
    assert result["population_status_label"] == labels
    assert message_part in result["message"]
    assert [action["kind"] for action in result["actions"]] == action_kinds
    for action in result["actions"]:
        assert action["href"].startswith(f"/projects/{PID}/")
        assert action["label"]


def test_population_diagnosis_texts_and_hrefs():
    mapping = population_diagnosis("unmapped", project_id=PID, year=2025, wp_code="D2", account_codes=["1122"])
    assert "原表未改动" in mapping["message"]
    assert mapping["actions"][0]["href"] == f"/projects/{PID}/mapping"

    no_ledger = population_diagnosis("no_ledger", project_id=PID, year=2025, wp_code="E1", account_codes=["1002"])
    assert "2025 年" in no_ledger["message"]
    assert "原表未改动" in no_ledger["message"]
    assert no_ledger["actions"][0]["href"] == f"/projects/{PID}/ledger-import"

    no_rows = population_diagnosis("no_ledger_rows", project_id=PID, year=2025, wp_code="D2", account_codes=["1122"])
    assert "明细账无该科目分录" in no_rows["message"]
    assert "原表未改动" in no_rows["message"]
    assert no_rows["actions"][0]["href"] == f"/projects/{PID}/ledger?year=2025&account=1122"

    no_balance = population_diagnosis("no_balance", project_id=PID, year=2025, wp_code="D2", account_codes=["1122"])
    assert "科目无余额/无分录" in no_balance["message"]
    assert "按实际业务跳过" in no_balance["message"]
    assert no_balance["actions"][0]["href"] == f"/projects/{PID}/trial-balance?year=2025"

    filtered = population_diagnosis(
        "filtered_zero", project_id=PID, year=2025, wp_code="D2", wp_id=WP_ID,
        account_codes=["1122"], population_count=0,
    )
    assert "总体 0 条" not in filtered["message"]
    assert "原表未改动" in filtered["message"]
    assert filtered["actions"][0]["href"] == f"/projects/{PID}/ledger?year=2025&account=1122"
    assert filtered["actions"][1]["href"] == f"/projects/{PID}/workpapers/{WP_ID}/edit"


def test_population_diagnosis_rejects_unknown_status():
    with pytest.raises(ValueError):
        population_diagnosis("bogus", project_id=PID, year=2025, wp_code="D2")


@pytest.mark.asyncio
async def test_diagnose_empty_population_priority_and_unknown_probe(monkeypatch):
    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=False))
    result = await batch._diagnose_empty_population(
        object(), pid=PID, year=2025, wp_code="D2", wp_id=WP_ID, account_codes=[], population_count=0,
    )
    assert result["population_status"] == "no_ledger"

    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=True))
    result = await batch._diagnose_empty_population(
        object(), pid=PID, year=2025, wp_code="D2", wp_id=WP_ID, account_codes=[], population_count=0,
    )
    assert result["population_status"] == "unmapped"
    assert "未配置或未解析出可用抽凭科目" in result["message"]

    monkeypatch.setattr(batch, "_mapped_standard_codes", AsyncMock(return_value={"1002"}))
    ledger_rows = AsyncMock(return_value=False)
    tb_balance = AsyncMock(return_value=True)
    monkeypatch.setattr(batch, "_ledger_has_code_rows", ledger_rows)
    monkeypatch.setattr(batch, "_trial_balance_has_balance", tb_balance)
    result = await batch._diagnose_empty_population(
        object(), pid=PID, year=2025, wp_code="D2", wp_id=WP_ID, account_codes=["1122"], population_count=0,
    )
    assert result["population_status"] == "unmapped"
    ledger_rows.assert_awaited_once()

    # 已映射但明细账无分录、试算表有余额 → 明细账无该科目分录
    monkeypatch.setattr(batch, "_mapped_standard_codes", AsyncMock(return_value={"1122"}))
    result = await batch._diagnose_empty_population(
        object(), pid=PID, year=2025, wp_code="D2", wp_id=WP_ID, account_codes=["1122"], population_count=0,
    )
    assert result["population_status"] == "no_ledger_rows"

    # 已映射、明细账无分录且试算表余额为 0 → 按实际业务跳过（动态口径）
    monkeypatch.setattr(batch, "_trial_balance_has_balance", AsyncMock(return_value=False))
    result = await batch._diagnose_empty_population(
        object(), pid=PID, year=2025, wp_code="D2", wp_id=WP_ID, account_codes=["1122"], population_count=0,
    )
    assert result["population_status"] == "no_balance"

    ledger_rows = AsyncMock(return_value=True)
    monkeypatch.setattr(batch, "_ledger_has_code_rows", ledger_rows)
    result = await batch._diagnose_empty_population(
        object(), pid=PID, year=2025, wp_code="D2", wp_id=WP_ID, account_codes=["1122"], population_count=0,
    )
    assert result["population_status"] == "filtered_zero"

    # 探针取不到（测试库缺表）时不误判为未映射或无账，归到筛选后为零。
    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=None))
    monkeypatch.setattr(batch, "_ledger_has_code_rows", AsyncMock(return_value=None))
    result = await batch._diagnose_empty_population(
        object(), pid=PID, year=2025, wp_code="D2", wp_id=WP_ID, account_codes=["1122"], population_count=0,
    )
    assert result["population_status"] == "filtered_zero"


def _target_db():
    db = SimpleNamespace(
        execute=AsyncMock(side_effect=[
            Mock(first=lambda: (2025, date(2025, 12, 31))),
            Mock(first=lambda: (str(WP_ID),)),
            Mock(first=lambda: None),
        ]),
        begin_nested=AsyncMock(),
    )
    return db


@pytest.mark.asyncio
@pytest.mark.parametrize("preview", [True, False])
@pytest.mark.parametrize(
    ("has_ledger", "mapped", "ledger_rows", "expected", "action_kind"),
    [
        (False, {"1121"}, True, "no_ledger", "import_ledger"),
        (True, {"1002"}, False, "unmapped", "mapping"),
        (True, {"1121"}, None, "filtered_zero", "ledger_filter"),
    ],
)
async def test_process_target_empty_returns_diagnosis_without_writing(
    monkeypatch, has_ledger, mapped, ledger_rows, expected, action_kind, preview,
):
    db = _target_db()
    monkeypatch.setattr(batch, "authorize_wp_edit", AsyncMock())
    from app.services import voucher_sampling_batch_plan as batch_plan

    async def planned(**kwargs):
        return batch_plan.Extracted([], 0, {})

    monkeypatch.setattr(batch_plan, "planned_extract", planned)
    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=has_ledger))
    monkeypatch.setattr(batch, "_mapped_standard_codes", AsyncMock(return_value=mapped))
    monkeypatch.setattr(batch, "_ledger_has_code_rows", AsyncMock(return_value=ledger_rows))
    monkeypatch.setattr(batch, "stage_cutoff_fill", AsyncMock())
    monkeypatch.setattr(batch, "merge_sheet_rows", Mock())

    result = await batch._process_target(
        PID,
        batch.BatchRunRequest(item_id="D1-sampling-vouching-rows", wp_id=WP_ID, sample_size=5),
        db,
        SimpleNamespace(id=uuid4()),
        preview=preview,
    )
    assert result["ok"] is True and result["preview"] is preview
    assert result["population_status"] == expected
    assert result["population_status_label"]
    assert result["reason_code"] == expected
    assert result["actions"][0]["kind"] == action_kind
    assert result["message"] == result["population_reason"]
    assert "原表未改动" in result["message"]
    assert result["sample_count"] == 0 and result["population_count"] == 0
    assert result["added"] == result["kept"] == result["replaced"] == 0
    batch.merge_sheet_rows.assert_not_called()
    batch.stage_cutoff_fill.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_target_extractable_marks_status(monkeypatch):
    db = _target_db()
    monkeypatch.setattr(batch, "authorize_wp_edit", AsyncMock())
    monkeypatch.setattr(batch, "project_phase", AsyncMock(return_value="final"))
    from app.services import voucher_sampling_batch_plan as batch_plan

    async def planned(**kwargs):
        return batch_plan.Extracted([_sample("记-1", "a")], 10, {"population_count": 10}, seed=1,
                                    plan_resolved={"method": "random"})

    monkeypatch.setattr(batch_plan, "planned_extract", planned)
    result = await batch._process_target(
        PID,
        batch.BatchRunRequest(item_id="K1-12-voucher-check", wp_id=WP_ID, sample_size=5),
        db,
        SimpleNamespace(id=uuid4()),
        preview=True,
    )
    assert result["ok"] is True and result["preview"] is True
    assert result["sample_count"] == 1 and result["population_count"] == 10
    assert result["population_status"] == "extractable"
    assert result["population_status_label"] == "可抽取"
    assert result["reason_code"] == "extractable"
    assert result["actions"] == []
    assert "可抽取" in result["population_reason"]
    assert "message" not in result


@pytest.mark.asyncio
async def test_list_batch_targets_classifies_unmapped_and_no_ledger(monkeypatch):
    rows = [
        {"wp_code": "D2", "wp_id": str(WP_ID), "wp_name": "应收账款"},
        {"wp_code": "D4", "wp_id": str(uuid4()), "wp_name": "营业收入"},
        {"wp_code": "K4", "wp_id": str(uuid4()), "wp_name": "长期借款"},
    ]

    class _Mappings:
        def all(self):
            return rows

    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(mappings=lambda: _Mappings())))
    monkeypatch.setattr(batch, "assert_project_permission", AsyncMock())
    monkeypatch.setattr(batch.sampling_jobs, "latest", AsyncMock(return_value=None))
    monkeypatch.setattr(batch, "load_project_audit_phase", AsyncMock(
        return_value=SimpleNamespace(audit_year=2025, phase="preliminary"),
    ))
    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=True))
    monkeypatch.setattr(batch, "_mapped_standard_codes", AsyncMock(return_value={"6001"}))
    monkeypatch.setattr(batch, "_ledger_has_code_rows", AsyncMock(return_value=False))
    monkeypatch.setattr(batch, "_trial_balance_has_balance", AsyncMock(return_value=True))

    result = await batch.list_batch_targets(PID, db, SimpleNamespace(id=uuid4()))
    by_code = {row["wp_code"]: row for row in result["targets"]}
    assert by_code["D2"]["population_status"] == "unmapped"
    assert by_code["D2"]["ready"] is False
    assert by_code["D2"]["actions"][0]["kind"] == "mapping"
    assert by_code["D4"]["population_status"] == "no_ledger_rows"
    assert by_code["D4"]["ready"] is False
    assert by_code["K4"]["population_status"] == "unmapped"
    assert by_code["K4"]["account_codes"] == []
    assert by_code["K4"]["ready"] is False

    # 有明细账行且已映射 → 待预检（待预检只承诺预检，不承诺样本）
    monkeypatch.setattr(batch, "_ledger_has_code_rows", AsyncMock(return_value=True))
    result = await batch.list_batch_targets(PID, db, SimpleNamespace(id=uuid4()))
    by_code = {row["wp_code"]: row for row in result["targets"]}
    assert by_code["D4"]["population_status"] == "pending_precheck"
    assert by_code["D4"]["ready"] is True
    assert "未预检" not in by_code["D4"]["message"]
    assert "以预检为准" in by_code["D4"]["message"]

    monkeypatch.setattr(batch, "_project_has_ledger", AsyncMock(return_value=False))
    result = await batch.list_batch_targets(PID, db, SimpleNamespace(id=uuid4()))
    by_code = {row["wp_code"]: row for row in result["targets"]}
    assert {by_code[code]["population_status"] for code in ("D2", "D4", "K4")} == {"no_ledger"}
    assert all(not row["ready"] for row in by_code.values())
    assert by_code["D2"]["actions"][0]["kind"] == "import_ledger"
