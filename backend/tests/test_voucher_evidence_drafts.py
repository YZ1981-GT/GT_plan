"""抽凭 AI 草稿进底稿（spec voucher-evidence-recognition-ai 任务 7）。"""

from unittest.mock import AsyncMock, patch

import pytest

from app.services.ai_task_registry import AiTrustZone, get_ai_task_spec
from app.services.llm_client import LLMInvocationResult, LLMInvocationStatus
from app.services import voucher_evidence_drafts as drafts
from app.services.voucher_evidence_drafts import (
    AI_DRAFT_PREFIX,
    REVIEW_PENDING,
    apply_check_note,
    apply_sample_summary,
    build_fact_pack,
    confirm_check_note,
    confirm_sample_summary,
    generate_check_note,
    generate_sample_summary,
    mus_upper_limit,
)


def _sample(**over):
    base = {
        "voucher_no": "12",
        "book_date": "2025-03-01",
        "book_amount": "1000.00",
        "document_amount": "800.00",
        "counterparty": "甲公司",
        "counterparty_book": "甲公司",
        "misstatement": "200.00",
    }
    base.update(over)
    return base


def test_draft_tasks_stay_on_local_or_firm_and_mask_strictly() -> None:
    for code in ("voucher.check_note", "voucher.sample_summary"):
        spec = get_ai_task_spec(code)
        assert spec.allowed_trust_zones == frozenset({
            AiTrustZone.local_device, AiTrustZone.firm_private,
        })
        assert spec.mask_policy == "strict"
        assert spec.verifier_id == "note_fact_claims"
        assert spec.allowed_actions == frozenset({"draft"})


def test_upper_limit_reuses_sampling_methodology(monkeypatch) -> None:
    monkeypatch.setattr(drafts, "compute_mus_interval", lambda *_a, **_k: "10.00")
    monkeypatch.setattr(
        drafts, "reliability_factor", lambda _level, errors: 3.0 if errors == 0 else 4.75,
    )
    clean = mus_upper_limit([{"book_amount": "100", "misstatement": "0"}], tolerable="100")
    assert clean["interval"] == "10.00"
    assert clean["upper_limit"] == "30.00"
    tainted = mus_upper_limit([{"book_amount": "100", "misstatement": "50"}], tolerable="100")
    assert tainted["projected"] == "5.00"
    assert tainted["incremental_allowance"] == "3.75"
    assert tainted["upper_limit"] == "38.75"
    high = mus_upper_limit(
        [{"book_amount": "100", "misstatement": "50", "high_value": True}], tolerable="100",
    )
    assert high["projected"] == "50.00"
    assert high["upper_limit"] == "80.00"


def test_known_mus_vector_and_missing_tolerable() -> None:
    out = mus_upper_limit(
        [{"book_amount": "10000.00", "misstatement": "0"}],
        tolerable="100000", confidence=0.95, expected="0",
    )
    assert out["interval"] == "33333.33"
    assert out["upper_limit"] == "99999.99"
    assert mus_upper_limit([{"book_amount": "100"}], tolerable=None)["upper_limit"] is None


def test_check_note_rejects_unknown_amount_and_confirm_strips_prefix() -> None:
    pack = build_fact_pack([_sample()], [{"voucher_no": "12", "voucher_date": "2025-03-01", "amount": "1000.00"}])
    row = {"abnormalDesc": "原说明", "isAbnormal": "否"}
    bad = apply_check_note(row, "账面另有 9999.00 元没有着落", pack)
    assert bad.written is False
    assert bad.text is None
    assert row == {"abnormalDesc": "原说明", "isAbnormal": "否"}

    good = (
        "凭证 12，记账日期 2025-03-01，账面金额 1000.00 元，"
        "单据金额 800.00 元，差额 200.00 元，1 笔"
    )
    wrote = apply_check_note(row, good, pack)
    assert wrote.written is True
    assert wrote.text is not None and wrote.text.startswith(f"原说明\n{AI_DRAFT_PREFIX}")
    # 只写说明栏；异常判定列由人确认，草稿不改（R3.6）
    assert row["isAbnormal"] == "否"
    assert wrote.disposition["exception_count"] == 1
    assert wrote.disposition["a13_event"] == "a13:push-misstatement"
    assert wrote.disposition["component"] == "VoucherDispositionButton"
    assert confirm_check_note(row) is True
    assert AI_DRAFT_PREFIX not in row["abnormalDesc"]
    assert row["abnormalDesc"].startswith("原说明")
    assert "1000.00" in row["abnormalDesc"]
    assert confirm_check_note(row) is False


def test_unknown_count_is_not_written() -> None:
    pack = build_fact_pack([_sample()])
    row = {"supportingDoc": ""}
    # 这一行没有异常说明，草稿进支持性文件栏。9 笔不在样本笔数里。
    result = apply_check_note(row, "发现 9 笔，账面金额 1000.00 元", pack)
    assert result.written is False
    assert result.text is None
    assert row["supportingDoc"] == ""


def test_summary_rejects_invented_limit_and_stays_pending_after_confirm() -> None:
    pack = build_fact_pack(
        [{"book_amount": "10000.00", "misstatement": "0", "voucher_no": "3", "book_date": "2025-06-30"}],
        tolerable="100000",
        population="100000",
    )
    area: dict = {}
    bad = apply_sample_summary(area, "错报上限 12345.67 元，样本 1 笔", pack)
    assert bad.written is False
    assert bad.text is None
    assert area == {}

    good = (
        f"样本 {pack.sample_count} 笔，金额覆盖 {pack.coverage} 元，"
        f"关键项目全查 {pack.key_full_count} 笔，异常 {pack.exception_count} 笔，"
        f"异常金额 {pack.exception_amount} 元，错报上限 {pack.upper_limit} 元，不需要扩大样本"
    )
    wrote = apply_sample_summary(area, good, pack)
    assert wrote.written is True
    assert area["conclusion_message"].startswith(AI_DRAFT_PREFIX)
    assert area["review_status"] == REVIEW_PENDING
    assert area["conclusion_confirmed"] is False
    assert confirm_sample_summary(area) is True
    assert not area["conclusion_message"].startswith(AI_DRAFT_PREFIX)
    assert pack.upper_limit in area["conclusion_message"]
    assert area["review_status"] == REVIEW_PENDING
    assert area["conclusion_confirmed"] is False


def test_summary_cannot_flip_expand_sample() -> None:
    pack = build_fact_pack(
        [{"book_amount": "10000.00", "misstatement": "0", "voucher_no": "3"}],
        tolerable="100000",
    )
    area: dict = {"conclusion_message": "已有结论"}
    result = apply_sample_summary(area, "样本 1 笔，错报上限 99999.99 元，需要扩大样本", pack)
    assert result.written is False
    assert area["conclusion_message"] == "已有结论"


def test_matched_amounts_do_not_open_disposition() -> None:
    pack = build_fact_pack([_sample(
        document_amount="1000.00", misstatement="0", counterparty_book="甲公司",
    )])
    row = {"abnormalDesc": "", "isAbnormal": "否"}
    wrote = apply_check_note(row, "凭证 12，记账日期 2025-03-01，账面金额 1000.00 元，1 笔", pack)
    assert wrote.written is True
    assert wrote.disposition is None
    assert row["isAbnormal"] == "否"


@pytest.mark.asyncio
async def test_generate_does_not_store_unverified_draft_and_masks_strictly() -> None:
    row = {"abnormalDesc": "", "isAbnormal": "否"}
    forged = LLMInvocationResult(
        status=LLMInvocationStatus.success,
        text="账面差额 9999.00 元，凭证 12",
    )
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=forged)) as model:
        blocked = await generate_check_note(row, [_sample()], role="auditor")
    assert blocked.written is False
    assert blocked.text is None
    assert row["abnormalDesc"] == ""
    assert model.await_args.kwargs["task_mask_policy"] == "strict"
    assert model.await_args.kwargs["allowed_trust_zones"] == frozenset({"local_device", "firm_private"})

    accepted = LLMInvocationResult(
        status=LLMInvocationStatus.success,
        text="凭证 12，记账日期 2025-03-01，账面金额 1000.00 元，单据金额 800.00 元，差额 200.00 元",
    )
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=accepted)):
        wrote = await generate_check_note(row, [_sample()], role="auditor")
    assert wrote.written is True
    assert row["abnormalDesc"].startswith(AI_DRAFT_PREFIX)


@pytest.mark.asyncio
async def test_generate_summary_drops_text_when_verifier_fails() -> None:
    area: dict = {}
    forged = LLMInvocationResult(status=LLMInvocationStatus.success, text="错报上限 1.00 元")
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=forged)):
        result = await generate_sample_summary(
            area,
            [{"book_amount": "10000.00", "misstatement": "0", "voucher_no": "3"}],
            role="auditor",
            tolerable="100000",
        )
    assert result.written is False
    assert result.text is None
    assert area == {}


_SUMMARY_SAMPLES = [
    {"voucher_no": "0212", "book_date": "2025-02-28", "book_amount": "1000.00"},
    {"voucher_no": "0263", "book_date": "2025-11-26", "book_amount": "500.00"},
]


async def _summary_with(text: str) -> tuple[object, dict]:
    area: dict = {}
    reply = LLMInvocationResult(status=LLMInvocationStatus.success, text=text)
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=reply)):
        result = await generate_sample_summary(area, _SUMMARY_SAMPLES, role="auditor")
    return result, area


@pytest.mark.asyncio
async def test_summary_may_restate_sample_dates_as_year_and_month() -> None:
    """陕西华氏实测：模型把日期写成「2025年2月至11月」，校验器把 2025、11 当成编造数字整段拒掉。"""
    result, area = await _summary_with("本次抽取样本2笔，记账日期分布于2025年2月至11月，金额覆盖1500.00，未发现异常。")
    assert result.written is True, result.reason
    assert area["conclusion_message"].startswith(AI_DRAFT_PREFIX)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [
    "本次抽取样本2笔，记账日期分布于2025年2月至12月，金额覆盖1500.00。",  # 12 月不在样本里
    "本次抽取样本11笔，记账日期分布于2025年2月至11月，金额覆盖1500.00。",  # 月份数字不能顶替笔数
    "本次抽取样本2笔，日期在2024年，金额覆盖1500.00。",  # 年度不在样本里
])
async def test_year_month_allowance_does_not_cover_other_numbers(text: str) -> None:
    result, area = await _summary_with(text)
    assert result.written is False
    assert area == {}
    assert "未通过事实校验" in (result.reason or "") or "不在本次样本" in (result.reason or "")


@pytest.mark.asyncio
async def test_model_failure_is_not_reported_as_fact_check() -> None:
    area: dict = {}
    down = LLMInvocationResult(status=LLMInvocationStatus.timeout, error_code="task_timeout",
                               error_message="AI 任务超过 60 秒未完成，本次未生成内容")
    with patch("app.services.ai_task_executor.chat_completion_result", new=AsyncMock(return_value=down)):
        result = await generate_sample_summary(area, _SUMMARY_SAMPLES, role="auditor")
    assert result.written is False
    assert result.reason == "AI 任务超过 60 秒未完成，本次未生成内容"


def test_second_draft_is_refused_while_one_is_unconfirmed() -> None:
    """陕西华氏实测：连点三次生成，同一格叠了三段草稿。"""
    pack = build_fact_pack([_sample()])
    body = "凭证 12，记账日期 2025-03-01，账面金额 1000.00 元，单据金额 800.00 元，差额 200.00 元"
    row = {"abnormalDesc": "人写的说明"}
    assert apply_check_note(row, body, pack).written is True
    first = row["abnormalDesc"]
    again = apply_check_note(row, body + "。", pack)
    assert again.written is False and "未确认的 AI 草稿" in (again.reason or "")
    assert row["abnormalDesc"] == first
    assert confirm_check_note(row) is True
    assert apply_check_note(row, body + "。", pack).written is True  # 确认后可以再生成一段


def test_check_note_uses_prompt_that_forbids_chatting() -> None:
    from app.services.ai_task_registry import get_prompt

    spec = get_ai_task_spec("voucher.check_note")
    assert spec.prompt_version == "1.0.1"
    content = get_prompt(spec.prompt_id, spec.prompt_version).content
    assert "不是本行金额" in content and "不要向用户提问" in content


def test_whole_voucher_total_is_not_presented_as_line_amount() -> None:
    """陕西华氏实测：整张凭证借贷合计曾写成「账面 … 金额」，模型把它当本行账面金额去比，写出不存在的差异。"""
    pack = build_fact_pack([_sample(document_amount=None, misstatement=None)],
                           [{"voucher_no": "12", "voucher_date": "2025-03-01", "amount": "28549144.14"}])
    line = pack.line_text.splitlines()[-1]
    assert line.startswith("整张凭证 ")
    assert "借贷合计 28549144.14" in line and "不是本行金额" in line
    assert pack.exception_count == 0


def test_module_does_not_build_a_new_misstatement_or_adjustment() -> None:
    source = open(drafts.__file__, encoding="utf-8").read()
    assert "UnadjustedMisstatement" not in source
    assert "adjustment_service" not in source
