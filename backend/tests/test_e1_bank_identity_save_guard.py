"""E1-3 银行明细行身份写边界。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.routers.checklist_responses import ChecklistResponseItem, _do_batch_save
from app.services.formula_hub.e1_bank_identity import bank_row_identity_issues


class _NoWriteDb:
    def __init__(self) -> None:
        self.execute_count = 0

    async def execute(self, *_args, **_kwargs):
        self.execute_count += 1
        raise AssertionError("身份校验必须在任何 UPSERT 之前完成")


@pytest.mark.parametrize(("raw", "code"), [
    (json.dumps({"id": "x"}), "invalid_payload"),
    (json.dumps([{"accountName": "A"}]), "missing_id"),
    (json.dumps([{"id": "same"}, {"id": "same"}]), "duplicate_id"),
])
def test_identity_issues_are_structured(raw, code):
    issues = bank_row_identity_issues(raw)
    assert issues and issues[0]["code"] == code


def test_legal_ids_are_preserved_and_empty_array_is_valid():
    rows = [{"id": " a ", "accountName": "A"}, {"id": "b", "accountName": "B"}]
    assert bank_row_identity_issues(rows) == []
    assert rows[0]["id"] == " a ", "后端只校验，不静默改写客户端 JSON"
    assert bank_row_identity_issues("[]") == []


@pytest.mark.asyncio
async def test_batch_rejects_bad_bank_rows_before_any_item_is_written():
    db = _NoWriteDb()
    body = SimpleNamespace(items=[
        ChecklistResponseItem(item_id="E1-note", remark="先出现的普通项"),
        ChecklistResponseItem(item_id="E1-bank-detail-rows", remark='[{"id":"dup"},{"id":"dup"}]'),
    ])
    with pytest.raises(HTTPException) as caught:
        await _do_batch_save(
            db, uuid.uuid4(), body, SimpleNamespace(id=uuid.uuid4()),
            datetime.now(timezone.utc), uuid.uuid4(), {},
        )
    assert caught.value.status_code == 422
    assert caught.value.detail["code"] == "invalid_e1_bank_row_identity"
    assert caught.value.detail["atomic"] is True
    assert db.execute_count == 0


class _WriteDb:
    def __init__(self) -> None:
        self.execute_count = 0
        self.flushed = False

    async def execute(self, _sql, params):
        self.execute_count += 1
        stamp = params["now"]
        row = SimpleNamespace(
            id=uuid.uuid4(), item_id=params["item_id"], conclusion=params["conclusion"],
            remark=params["remark"], wp_ref=params["wp_ref"],
            updated_by=uuid.UUID(params["updated_by"]), updated_at=stamp,
        )
        return SimpleNamespace(fetchone=lambda: row)

    async def flush(self):
        self.flushed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("blank", [None, ""])
async def test_blank_bank_payload_remains_a_valid_unfilled_state(blank):
    db = _WriteDb()
    result = await _do_batch_save(
        db, uuid.uuid4(),
        SimpleNamespace(items=[ChecklistResponseItem(item_id="E1-bank-detail-rows", remark=blank)]),
        SimpleNamespace(id=uuid.uuid4()), datetime.now(timezone.utc), uuid.uuid4(), {},
    )
    assert len(result) == 1 and result[0].remark == blank
    assert db.execute_count == 1 and db.flushed is True
