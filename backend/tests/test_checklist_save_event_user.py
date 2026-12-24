"""核对表保存发出的 WORKPAPER_SAVED 带上保存人（spec writeback-followup-issue-closure R7.2）。

附注刷新等下游按 `extra.user_id` 记 `updated_by`；事件不带它时只能记成系统重算（修前更糟：
builder 拿全零 UUID 当用户，撞 `disclosure_notes_updated_by_fkey`，真库判据见
`test_note_refresh_after_save_pg.py`）。
"""
from __future__ import annotations

import ast
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.routers import checklist_responses as R

_ROUTER = Path(R.__file__)


@pytest.mark.asyncio
async def test_event_carries_the_saver(monkeypatch):
    from app.services.event_bus import event_bus

    captured: list = []

    async def _publish(payload):
        captured.append(payload)

    monkeypatch.setattr(event_bus, "publish", _publish)
    saver = uuid.uuid4()
    await R._publish_checklist_saved(
        project_id=uuid.uuid4(), wp_id=uuid.uuid4(), wp_code="D3", year=2025, item_ids=["D3-x"], user_id=saver,
    )
    assert captured[0].extra["user_id"] == str(saver)


@pytest.mark.asyncio
async def test_event_without_saver_has_no_placeholder(monkeypatch):
    from app.services.event_bus import event_bus

    captured: list = []

    async def _publish(payload):
        captured.append(payload)

    monkeypatch.setattr(event_bus, "publish", _publish)
    await R._publish_checklist_saved(project_id=uuid.uuid4(), wp_id=uuid.uuid4(), wp_code="D3", year=2025, item_ids=[])
    assert "user_id" not in captured[0].extra, "没有保存人就不带，不编占位身份"


def test_every_save_path_passes_the_current_user():
    """调用点漏传 user_id 时函数照样能调通，只能靠结构判据钉住（每个调用点都显式传了）。"""
    tree = ast.parse(_ROUTER.read_text(encoding="utf-8"))
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_publish_checklist_saved"
    ]
    assert calls, "保存路径必须发 WORKPAPER_SAVED"
    for call in calls:
        assert any(kw.arg == "user_id" for kw in call.keywords), f"第 {call.lineno} 行没有传 user_id"


@pytest.mark.asyncio
@pytest.mark.parametrize(("sync_result", "expect_marker"), [(0, True), (None, False)])
async def test_e1_save_syncs_sources_and_marks_event_only_on_success(monkeypatch, sync_result, expect_marker):
    from app.services.event_bus import event_bus
    from app.services.formula_hub import linkage_e1

    captured: list = []
    sync_calls: list = []

    async def sync(project_id, year, wp_id, actor_id):
        sync_calls.append((project_id, year, wp_id, actor_id))
        return sync_result

    async def publish(payload):
        captured.append(payload)

    monkeypatch.setattr(linkage_e1, "on_e1_saved", sync)
    monkeypatch.setattr(event_bus, "publish", publish)
    pid, wid, saver = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await R._publish_checklist_saved(
        project_id=pid, wp_id=wid, wp_code="E1", year=2025,
        item_ids=["E1-bank-detail-rows"], user_id=saver,
    )
    assert sync_calls == [(pid, 2025, wid, saver)]
    assert captured[0].extra.get("e1_sources_synced", False) is expect_marker


@pytest.mark.asyncio
async def test_e1_saved_event_skips_duplicate_source_rebuild(monkeypatch):
    from app.services.formula_hub import linkage_e1, table_linkage

    calls: list = []

    async def should_not_run(*args):
        calls.append(args)

    monkeypatch.setattr(linkage_e1, "on_e1_saved", should_not_run)
    await table_linkage.on_workpaper_saved(SimpleNamespace(
        project_id=uuid.uuid4(), year=2025, actor_id=uuid.uuid4(),
        extra={"wp_code": "E1", "wp_id": str(uuid.uuid4()), "e1_sources_synced": True},
    ))
    assert calls == []
