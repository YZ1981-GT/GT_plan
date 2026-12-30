"""抽凭 AI 草稿接口的服务层（spec voucher-evidence-recognition-ai R4.1–R4.4）。

台账读取、权限、读写库换成桩；草稿生成走真的 ``voucher_evidence_drafts`` 与事实校验，大模型用桩。
"""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import sqlalchemy as sa
from fastapi import HTTPException

from app.services import voucher_check_adopt as adopt_mod
from app.services import voucher_evidence_draft_writes as mod
from app.services import voucher_sampling_ledger as ledger_mod
from app.services import voucher_sampling_ledger_evidence as ev_mod
from app.services.llm_client import LLMInvocationResult, LLMInvocationStatus
from app.services.voucher_evidence_drafts import AI_DRAFT_PREFIX, REVIEW_PENDING
from app.services.voucher_identity import VoucherKey, line_fingerprint
from app.services.voucher_sampling_batch_targets import BATCH_TARGETS
from app.services.voucher_sampling_ledger import Place
from app.services.voucher_sampling_ledger_match import Recognized
from app.services.voucher_sampling_ledger_rows import row_facts

ITEM = "D1-sampling-vouching-rows"
VK = VoucherKey.of(year=2025, company_code="C1", voucher_date="2025-03-01", voucher_type="记", voucher_no="12")
FP = line_fingerprint(VK, "1122", "D", "1000.00", 0)
GOOD_NOTE = "凭证 12，记账日期 2025-03-01，账面金额 1000.00 元，单据金额 800.00 元，差额 200.00 元，对方甲公司"
FORGED_NOTE = "凭证 12，账面另有 9999.00 元没有着落"


def _row(**over) -> dict:
    row = {
        "rowId": "r-12", "voucherDate": "2025-03-01", "voucherNo": "12", "debitAmount": 1000,
        "customerName": "甲公司", "abnormalDesc": "", "isAbnormal": "否", "conclusion": "",
        "_gt": {"vk": VK.to_str(), "lfp": FP, "src": ["engine"]},
    }
    row.update(over)
    return row


def _llm(text: str) -> AsyncMock:
    return AsyncMock(return_value=LLMInvocationResult(status=LLMInvocationStatus.success, text=text))


class World:
    """一张 D1 抽凭表、一行、一份识别过的附件。``stored`` 是库里这张表的内容。"""

    def __init__(self, monkeypatch, *, writable: bool = True, row: dict | None = None):
        self.wp_id = str(uuid4())
        self.pid = uuid4()
        self.att_id = str(uuid4())
        body = row or _row()
        self.stored = [json.dumps([body], ensure_ascii=False)]
        self.writes: list[tuple[str, str]] = []
        self.summary_writes: list[tuple[str, str]] = []
        self.summary_record: dict | None = None
        facts = row_facts("", 0, body)
        self.place = Place(self.wp_id, "D1", "应收票据", ITEM, ITEM, "凭证核对", facts, key=VK.to_str())
        self.user = SimpleNamespace(id=uuid4(), full_name="张三", username="zs", role="auditor")
        self.db = SimpleNamespace(commit=AsyncMock())
        rec = Recognized(voucher_no="12", voucher_date="2025-03-05", amounts=[Decimal("800.00")],
                         strict_amount=True, method="llm")

        async def collect(db, project_id, user, batch_ids=None):
            return SimpleNamespace(places=[self.place], visible={self.wp_id}, year=2025,
                                   workpapers={"D1": {"wp_id": self.wp_id, "wp_name": "应收票据"}})

        async def ledger_facts(db, project_id, year, keys):
            return {VK.to_str(): {"debit_total": Decimal("1000.00"), "credit_total": Decimal("1000.00"),
                                  "summary": "销售", "account_names": {}}}

        async def evidence(db, project_id, keys, visible):
            return {VK.to_str(): [{"id": self.att_id, "file_name": "a.pdf", "recognized": rec.as_fields()}]}

        async def caches(db, ids):
            return {self.att_id: {"seller": "甲公司"}} if self.att_id in ids else {}

        async def can_write(db, user, wp_ids):
            return (list(wp_ids), []) if writable else ([], list(wp_ids))

        async def stored_text(db, wp, entry, *, mirror):
            return self.stored[0] if len(self.stored) == 1 else self.stored.pop(0)

        async def write_back(db, project_id, user, wp, entry, text, *, mirror):
            self.writes.append((entry, text))

        async def write_summary(db, project_id, user, wp, item, record):
            self.summary_writes.append((mod.summary_item_id(item), json.dumps(record, ensure_ascii=False)))
            self.summary_record = record

        async def read_summary(db, project_id, wp, item):
            return json.loads(json.dumps(self.summary_record)) if self.summary_record else None

        async def basis(db, project_id, year, wp, code, item):
            return {"population": None, "tolerable": None, "confidence": 0.95, "expected": "0"}

        monkeypatch.setattr(ledger_mod, "collect", collect)
        monkeypatch.setattr(ledger_mod, "_ledger_facts", ledger_facts)
        monkeypatch.setattr(ledger_mod, "voucher_evidence", evidence)
        monkeypatch.setattr(mod, "_cache_by_id", caches)
        monkeypatch.setattr(ev_mod, "_writable", can_write)
        monkeypatch.setattr(adopt_mod, "_stored_text", stored_text)
        monkeypatch.setattr(adopt_mod, "_write_back", write_back)
        monkeypatch.setattr(mod, "_write_summary", write_summary)
        monkeypatch.setattr(mod, "read_summary", read_summary)
        monkeypatch.setattr(mod, "sampling_basis", basis)

    def target(self, **over) -> dict:
        base = {"wp_id": self.wp_id, "entry_id": "", "container": "", "index": 0, "line_fp": FP, "row_id": ""}
        base.update(over)
        return base

    def saved_row(self) -> dict:
        return json.loads(self.writes[-1][1])[0]


# ─── 单笔检查记录 ────────────────────────────────────────────────────────────


async def test_forged_number_is_not_written(monkeypatch) -> None:
    w = World(monkeypatch)
    seen: dict = {}
    real = mod.drafts.generate_check_note

    async def spy(row, samples, books=None, **kw):
        seen.update(samples=samples, books=books, role=kw.get("role"))
        return await real(row, samples, books, **kw)

    monkeypatch.setattr(mod.drafts, "generate_check_note", spy)
    with patch("app.services.ai_task_executor.chat_completion_result", new=_llm(FORGED_NOTE)):
        out = await mod.draft_check_note(w.db, w.pid, w.user, w.target())
    assert out["written"] is False
    assert out["text"] is None and out["field"] is None
    assert out["reason"]
    assert w.writes == []
    w.db.commit.assert_not_awaited()
    # 送给模型的事实：本行凭证要素、附件识别字段（单据金额、日期、对方）、账面借贷合计
    assert seen["samples"] == [{
        "voucher_no": "12", "book_date": "2025-03-01", "book_amount": "1000.00", "account_code": "1122",
        "side": "D", "counterparty_book": "甲公司", "document_date": "2025-03-05",
        "document_amount": "800.00", "difference": "200.00", "misstatement": "200.00", "counterparty": "甲公司",
    }]
    assert seen["books"] == [{"voucher_no": "12", "voucher_date": "2025-03-01", "amount": "1000.00"}]
    assert seen["role"] == "auditor"


async def test_verified_note_goes_to_exception_field_with_prefix_then_confirm_strips(monkeypatch) -> None:
    w = World(monkeypatch)
    with patch("app.services.ai_task_executor.chat_completion_result", new=_llm(GOOD_NOTE)):
        out = await mod.draft_check_note(w.db, w.pid, w.user, w.target())
    assert out["written"] is True, out
    assert out["field"] == "abnormalDesc"
    assert out["text"].startswith(AI_DRAFT_PREFIX)
    assert out["disposition"]["component"] == "VoucherDispositionButton"
    # 草稿只改说明栏，不改异常判定列（R3.6）
    assert out["changes"] == {"abnormalDesc": out["text"]}
    entry, _text = w.writes[-1]
    assert entry == ITEM
    saved = w.saved_row()
    assert saved["abnormalDesc"] == out["text"]
    assert saved["conclusion"] == ""  # 不代写结论
    assert saved["isAbnormal"] == "否"  # 不代判异常
    w.db.commit.assert_awaited()

    w.stored = [json.dumps([saved], ensure_ascii=False)]
    done = await mod.confirm_check_note(w.db, w.pid, w.user, w.target(line_fp="", row_id="r-12"))
    assert done["written"] is True and done["field"] == "abnormalDesc"
    assert AI_DRAFT_PREFIX not in done["text"] and "1000.00" in done["text"]
    assert w.saved_row()["abnormalDesc"] == done["text"]

    w.stored = [json.dumps([w.saved_row()], ensure_ascii=False)]
    again = await mod.confirm_check_note(w.db, w.pid, w.user, w.target())
    assert again["written"] is False and "没有 AI 草稿" in again["reason"]


async def test_note_falls_back_to_support_field(monkeypatch) -> None:
    row = _row()
    row.pop("abnormalDesc")
    row.pop("isAbnormal")
    row["supportingDoc"] = "[电子凭证] a.pdf"
    w = World(monkeypatch, row=row)
    with patch("app.services.ai_task_executor.chat_completion_result", new=_llm(GOOD_NOTE)):
        out = await mod.draft_check_note(w.db, w.pid, w.user, w.target())
    assert out["written"] is True and out["field"] == "supportingDoc"
    assert out["text"].startswith(f"[电子凭证] a.pdf\n{AI_DRAFT_PREFIX}")


async def test_no_edit_permission_is_403_before_calling_model(monkeypatch) -> None:
    w = World(monkeypatch, writable=False)
    model = _llm(GOOD_NOTE)
    with patch("app.services.ai_task_executor.chat_completion_result", new=model):
        with pytest.raises(HTTPException) as denied:
            await mod.draft_check_note(w.db, w.pid, w.user, w.target())
        with pytest.raises(HTTPException) as denied_confirm:
            await mod.confirm_check_note(w.db, w.pid, w.user, w.target())
    assert denied.value.status_code == 403 and denied_confirm.value.status_code == 403
    model.assert_not_awaited()
    assert w.writes == []


async def test_row_changed_during_generation_is_not_written(monkeypatch) -> None:
    w = World(monkeypatch)
    edited = _row(abnormalDesc="编制人刚写的说明")
    w.stored = [w.stored[0], json.dumps([edited], ensure_ascii=False)]
    with patch("app.services.ai_task_executor.chat_completion_result", new=_llm(GOOD_NOTE)):
        out = await mod.draft_check_note(w.db, w.pid, w.user, w.target())
    assert out["written"] is False and "已被修改" in out["reason"]
    assert w.writes == []


async def test_unknown_row_returns_reason_without_model(monkeypatch) -> None:
    w = World(monkeypatch)
    model = _llm(GOOD_NOTE)
    with patch("app.services.ai_task_executor.chat_completion_result", new=model):
        out = await mod.draft_check_note(w.db, w.pid, w.user, w.target(line_fp="别的分录"))
    assert out["written"] is False and "已变化或不存在" in out["reason"]
    model.assert_not_awaited()
    # 库里这个位置已换成另一笔分录（行被删后顺延）：同样不写
    other = line_fingerprint(VK, "1122", "D", "500.00", 1)
    w.stored = [json.dumps([_row(_gt={"vk": VK.to_str(), "lfp": other, "src": ["engine"]})], ensure_ascii=False)]
    with patch("app.services.ai_task_executor.chat_completion_result", new=model):
        out = await mod.draft_check_note(w.db, w.pid, w.user, w.target())
    assert out["written"] is False and w.writes == []


# ─── 表级抽凭小结 ────────────────────────────────────────────────────────────


GOOD_SUMMARY = "样本 1 笔，金额覆盖 1000.00 元，关键项目全查 0 笔，异常 1 笔，异常金额 200.00 元，错报上限未计算"


async def test_summary_rejects_forged_limit(monkeypatch) -> None:
    w = World(monkeypatch)
    with patch("app.services.ai_task_executor.chat_completion_result",
               new=_llm("样本 1 笔，错报上限 12345.67 元")):
        out = await mod.draft_sample_summary(w.db, w.pid, w.user, wp_id=w.wp_id, item_id=ITEM)
    assert out["written"] is False and out["reason"]
    assert w.summary_writes == [] and w.writes == []


async def test_summary_is_a_separate_entry_and_page_conclusion_untouched(monkeypatch) -> None:
    w = World(monkeypatch)
    page_before = w.stored[0]
    with patch("app.services.ai_task_executor.chat_completion_result", new=_llm(GOOD_SUMMARY)):
        out = await mod.draft_sample_summary(w.db, w.pid, w.user, wp_id=w.wp_id, item_id=ITEM)
    assert out["written"] is True, out
    assert out["text"].startswith(AI_DRAFT_PREFIX)
    item, remark = w.summary_writes[-1]
    assert item == f"{ITEM}::ai-sample-summary" and len(item) <= 64
    record = json.loads(remark)
    assert record["conclusion_message"].startswith(AI_DRAFT_PREFIX)
    assert record["review_status"] == REVIEW_PENDING and record["conclusion_confirmed"] is False
    assert record["by"] == "张三" and record["generated_at"]
    # 页面抽凭表（含结论栏）一个字没改
    assert w.writes == [] and w.stored[0] == page_before

    done = await mod.confirm_sample_summary(w.db, w.pid, w.user, wp_id=w.wp_id, item_id=ITEM)
    assert done["written"] is True
    assert not done["text"].startswith(AI_DRAFT_PREFIX)
    confirmed = json.loads(w.summary_writes[-1][1])
    assert confirmed["review_status"] == REVIEW_PENDING and confirmed["conclusion_confirmed"] is False
    assert confirmed["confirmed_by"] == "张三"
    again = await mod.confirm_sample_summary(w.db, w.pid, w.user, wp_id=w.wp_id, item_id=ITEM)
    assert again["written"] is False


async def test_summary_permission_and_unknown_sheet(monkeypatch) -> None:
    w = World(monkeypatch, writable=False)
    model = _llm(GOOD_SUMMARY)
    with patch("app.services.ai_task_executor.chat_completion_result", new=model):
        with pytest.raises(HTTPException) as denied:
            await mod.draft_sample_summary(w.db, w.pid, w.user, wp_id=w.wp_id, item_id=ITEM)
        with pytest.raises(HTTPException) as denied_confirm:
            await mod.confirm_sample_summary(w.db, w.pid, w.user, wp_id=w.wp_id, item_id=ITEM)
        with pytest.raises(HTTPException) as unknown:
            await mod.draft_sample_summary(w.db, w.pid, w.user, wp_id=w.wp_id, item_id="X-not-a-sheet")
        with pytest.raises(HTTPException) as other_wp:
            await mod.draft_sample_summary(w.db, w.pid, w.user, wp_id=str(uuid4()), item_id=ITEM)
    assert denied.value.status_code == 403 and denied_confirm.value.status_code == 403
    assert unknown.value.status_code == 400 and other_wp.value.status_code == 404
    model.assert_not_awaited()
    assert w.summary_writes == []


class _ScalarDb:
    def __init__(self, value):
        self.value = value

    async def execute(self, *_a, **_k):
        return SimpleNamespace(scalar=lambda: self.value)


async def test_sampling_basis_reads_methodology_then_materiality(monkeypatch) -> None:
    from app.services import voucher_sampling_plan as plan

    pm = AsyncMock(return_value=Decimal("300000"))
    monkeypatch.setattr(plan, "performance_materiality", pm)
    method = {"source": "batch", "tables": [
        {"itemId": "other", "populationAmount": "1"},
        {"itemId": ITEM, "populationAmount": "5000000.00"},
    ]}
    basis = await mod.sampling_basis(_ScalarDb(json.dumps(method)), uuid4(), 2025, str(uuid4()), "D1", ITEM)
    assert basis == {"population": "5000000.00", "tolerable": "300000.00", "confidence": 0.95, "expected": "0"}

    page = {"populationAmount": "800", "tolerableMisstatement": "50", "confidenceLevel": 90, "expectedMisstatement": "5"}
    basis = await mod.sampling_basis(_ScalarDb(json.dumps(page)), uuid4(), 2025, str(uuid4()), "D1", ITEM)
    assert basis == {"population": "800.00", "tolerable": "50.00", "confidence": 0.9, "expected": "5.00"}

    pm.return_value = None
    basis = await mod.sampling_basis(_ScalarDb(None), uuid4(), 2025, str(uuid4()), "D1", ITEM)
    assert basis["population"] is None and basis["tolerable"] is None  # 取不到不当 0


def test_build_sample_matching_voucher_total_is_not_a_misstatement() -> None:
    w_row = _row()
    place = Place("w", "D1", "", ITEM, ITEM, "", row_facts("", 0, w_row), key=VK.to_str())
    best = {"attachment_id": "a", "fields": {"voucherDate": "2025-03-01", "amounts": ["1000.00"], "strictAmount": True}}
    sample = mod.build_sample(place, w_row, {"debit_total": "1000.00"}, best, ["乙公司", "甲公司有限"])
    assert sample["difference"] == "0" and "misstatement" not in sample
    assert sample["counterparty"] == "甲公司有限" and sample["counterparty_book"] == "甲公司"
    loose = {"attachment_id": "a", "fields": {"amounts": ["777.00"], "strictAmount": False}}
    assert "document_amount" not in mod.build_sample(place, w_row, {}, loose, [])


async def test_summary_entry_goes_through_the_checklist_writer() -> None:
    """独立条目经 ChecklistResponseWriter 写入（键长 ≤ 64，不绕开写入契约），重复写覆盖同一条。"""
    import uuid

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from tests.test_checklist_response_writer import _METADATA, _PROJECTS, _RESPONSES, _WORKPAPERS

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    pid, wp = str(uuid.uuid4()), str(uuid.uuid4())
    async with engine.begin() as conn:
        await conn.run_sync(_METADATA.create_all)
        await conn.execute(_PROJECTS.insert(), [{"id": pid}])
        await conn.execute(_WORKPAPERS.insert(), [{"id": wp, "project_id": pid, "is_deleted": False}])
    user = SimpleNamespace(id=uuid4())
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            assert max(len(mod.summary_item_id(t.item_id)) for t in BATCH_TARGETS) <= 64
            await mod._write_summary(db, uuid.UUID(pid), user, wp, ITEM, {"conclusion_message": "一"})
            await mod._write_summary(db, uuid.UUID(pid), user, wp, ITEM, {"conclusion_message": "二"})
            rows = (await db.execute(sa.select(_RESPONSES))).mappings().all()
        assert [(r["item_id"], json.loads(r["remark"])["conclusion_message"]) for r in rows] == [
            (f"{ITEM}::ai-sample-summary", "二"),
        ]
        assert rows[0]["project_id"] == pid and rows[0]["updated_by"] == str(user.id)
    finally:
        await engine.dispose()
