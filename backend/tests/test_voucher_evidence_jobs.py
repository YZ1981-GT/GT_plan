"""批量识别耐久任务的波次（spec voucher-evidence-recognition-ai 任务 3）。"""

import pytest

from app.services.platform_job_registry import get_executor
from app.services.voucher_evidence_jobs import (
    OPERATION,
    carried_rows,
    pending_keys,
    run_waves,
)
from app.services import platform_job_service as jobs


def test_executor_is_registered() -> None:
    assert get_executor(OPERATION) is not None


def test_retry_skips_finished_keys() -> None:
    rows = [{"ok": True, "voucher_key": "a"}, {"ok": False, "voucher_key": "b"}]
    assert pending_keys(["a", "b", "c"], rows) == ["b", "c"]
    assert carried_rows(["a", "b", "c"], rows) == [{"ok": True, "voucher_key": "a"}]
    with pytest.raises(jobs.PlatformJobConflict):
        carried_rows(["a"], [{"ok": True, "voucher_key": "a"}])


@pytest.mark.asyncio
async def test_one_failure_does_not_stop_the_others() -> None:
    seen: list[str] = []

    async def recognize(key: str) -> dict:
        seen.append(key)
        if key == "b":
            raise RuntimeError("boom")
        return {"ok": True, "voucher_key": key, "message": "ok"}

    async def report(*_args) -> bool:
        return True

    rows, cancelled = await run_waves(["a", "b", "c"], [], recognize=recognize, report=report, concurrency=1)
    assert cancelled is False
    assert seen == ["a", "b", "c"]
    assert [row["ok"] for row in rows] == [True, False, True]


@pytest.mark.asyncio
async def test_cancel_does_not_start_the_next_wave() -> None:
    seen: list[str] = []

    async def recognize(key: str) -> dict:
        seen.append(key)
        return {"ok": True, "voucher_key": key}

    async def report(current, *_args) -> bool:
        return current == 0

    rows, cancelled = await run_waves(["a", "b", "c"], [], recognize=recognize, report=report, concurrency=1)
    assert cancelled is True
    assert seen == ["a"]
    assert [row["voucher_key"] for row in rows] == ["a"]


@pytest.mark.asyncio
async def test_retry_run_only_calls_unfinished() -> None:
    seen: list[str] = []

    async def recognize(key: str) -> dict:
        seen.append(key)
        return {"ok": True, "voucher_key": key}

    async def report(*_args) -> bool:
        return True

    kept = carried_rows(["a", "b"], [{"ok": True, "voucher_key": "a"}, {"ok": False, "voucher_key": "b"}])
    rows, cancelled = await run_waves(["a", "b"], kept, recognize=recognize, report=report, concurrency=1)
    assert cancelled is False
    assert seen == ["b"]
    assert {row["voucher_key"] for row in rows if row["ok"]} == {"a", "b"}
