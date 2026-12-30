"""公式推送回执列出写进已裁剪页签的格（spec trim-refresh-sampling-defect-closure R2.2）。

推送照常写入，只在提交后按 ``{底稿}/{页签}/{条目}`` 地址查页签裁剪状态，记进 ``trimmed_writes`` 并加一条提醒。
"""
from __future__ import annotations

import uuid

import pytest

from app.services import sheet_trim_state as sts
from app.services.formula_push import after_commit
from app.services.formula_push.results import PushItem, RunResult


class _State:
    def __init__(self, keys):
        self.keys = set(keys)

    def reason(self, key):
        return "C 类简化" if key in self.keys else None


def _result() -> RunResult:
    r = RunResult(project_id=uuid.uuid4(), year=2025, trigger="manual")
    r.items = [
        PushItem("K8.a", "source", "workpaper", "K8/K8-5/K8-5-rows", "write"),
        PushItem("K8.b", "source", "workpaper", "K8/K8-1/K8-adj-tb-amount", "write"),
        PushItem("K8.c", "source", "workpaper", "K8/K8-5/K8-5-total", "unchanged"),
        PushItem("K8.n", "note", "note", "note:八、40/x", "write"),
    ]
    return r


@pytest.mark.asyncio
async def test_only_writes_into_trimmed_sheets_are_listed(monkeypatch):
    async def state(_db, _pid):
        return _State({"K8-5"})

    monkeypatch.setattr(sts, "try_load_sheet_trim_state", state)
    result = _result()
    await after_commit.annotate_trimmed_writes(object(), result.project_id, result)
    assert result.trimmed_write_count == 1
    assert result.trimmed_writes == [{"rule_id": "K8.a", "wp_code": "K8", "sheet_code": "K8-5", "item": "K8-5-rows",
                                      "addr_id": "K8/K8-5/K8-5-rows", "trim_reason": "C 类简化"}]
    assert any("1 格写进了已裁剪的页签（K8-5）" in w for w in result.warnings)
    summary = result.summary()
    assert summary["trimmed_write_count"] == 1 and summary["trimmed_writes"][0]["sheet_code"] == "K8-5"


@pytest.mark.asyncio
async def test_no_trim_state_or_no_hits_leaves_result_untouched(monkeypatch):
    async def none(_db, _pid):
        return None

    monkeypatch.setattr(sts, "try_load_sheet_trim_state", none)
    result = _result()
    await after_commit.annotate_trimmed_writes(object(), result.project_id, result)
    assert result.trimmed_write_count == 0 and result.trimmed_writes == [] and result.warnings == []

    async def other(_db, _pid):
        return _State({"D2-6"})

    monkeypatch.setattr(sts, "try_load_sheet_trim_state", other)
    await after_commit.annotate_trimmed_writes(object(), result.project_id, result)
    assert result.trimmed_write_count == 0 and result.warnings == []


@pytest.mark.asyncio
async def test_after_commit_hook_never_raises(monkeypatch):
    async def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(after_commit, "annotate_trimmed_writes", boom)
    result = _result()
    hook = after_commit.make_after_commit(object(), project_id=result.project_id, year=2025, triggered_by=None)
    await hook(result)  # 不抛
    assert result.trimmed_write_count == 0
