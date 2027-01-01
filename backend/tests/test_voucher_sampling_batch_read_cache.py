"""一次预检任务里，重要性和期后分录探测各只查一次库。"""
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
import sqlalchemy as sa

from app.services.voucher_sampling_plan import (
    batch_job_cache,
    has_post_ledger,
    performance_materiality,
)


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value

    def first(self):
        return self._value


class _Nested:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *_exc):
        return None


class _Db:
    def __init__(self, value):
        self.value = value
        self.calls = 0

    def begin_nested(self):
        return _Nested()

    async def execute(self, *_args, **_kwargs):
        self.calls += 1
        return _Result(self.value)


@pytest.mark.asyncio
async def test_materiality_is_read_once_inside_a_batch():
    db = _Db(Decimal("100"))
    token = batch_job_cache.set({})
    try:
        pid = uuid4()
        assert await performance_materiality(db, pid, 2025) == Decimal("100")
        assert await performance_materiality(db, pid, 2025) == Decimal("100")
        assert db.calls == 1
    finally:
        batch_job_cache.reset(token)


@pytest.mark.asyncio
async def test_post_ledger_probe_is_read_once_inside_a_batch(monkeypatch):
    async def _active(*_args, **_kwargs):
        return sa.true()

    monkeypatch.setattr("app.services.voucher_sampling_plan.get_active_filter", _active)
    db = _Db((1,))
    token = batch_job_cache.set({})
    try:
        pid = uuid4()
        assert await has_post_ledger(db, pid, 2025, date(2025, 12, 31)) is True
        assert await has_post_ledger(db, pid, 2025, date(2025, 12, 31)) is True
        assert db.calls == 1
    finally:
        batch_job_cache.reset(token)
