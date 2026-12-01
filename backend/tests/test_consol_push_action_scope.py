"""合并推送动作范围：notes-only、未知/混合动作安全全量、锁定 target 拒写与运行状态投影。

复用 ``test_consol_push`` 的真实 SQLite 集团夹具（G ⊃ A ⊃ A1；G ⊃ B）。
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

import tests.test_consol_push as _push_fixtures

# 夹具按模块属性转发注册（pytest 认属性上的 fixture 标记），避免导入名被参数遮蔽触发 F811。
Y = _push_fixtures.Y
factory = _push_fixtures.factory
db = _push_fixtures.db
group = _push_fixtures.group


class TestPushActionScope:
    @pytest.mark.asyncio
    async def test_notes_only_push_records_only_notes_and_notifies_upper_targets(self, db, group):
        """精确 notes 局部运行不写工作表/试算/报表，上层项目仍收到刷新通知。"""
        from app.services.consol_push_service import push

        note_stats = {
            "stale_marked": 0,
            "distinct_section_count": 1,
            "node_count": 1,
            "refreshed_count": 1,
            "failed_count": 0,
            "skipped_count": 0,
            "note_status": "persisted",
        }
        with patch(
            "app.services.consol_push_service._refresh_notes",
            new=AsyncMock(return_value=note_stats),
        ), patch("app.services.event_bus.event_bus.broadcast_raw") as sse:
            result = await push(
                db,
                group["A"].id,
                Y,
                trigger="manual",
                requested_actions=("notes",),
            )

        assert result.status == "succeeded"
        assert [step["step"] for step in result.steps] == ["notes", "notes"]
        assert result.pushed_projects == [str(group["A"].id), str(group["G"].id)]
        assert result.report_run_ids == {}
        assert (result.requested_actions, result.is_full_run) == (["notes"], False)
        assert [(call.args[0], call.args[1]["project_id"]) for call in sse.call_args_list] == [
            ("consol.pushed", str(group["A"].id)),
            ("consol.pushed", str(group["G"].id)),
        ]
        assert all(
            call.args[1]["is_full_run"] is False and call.args[1]["requested_actions"] == ["notes"]
            for call in sse.call_args_list
        ), "SSE 必须声明仅附注刷新，前端不得显示为完整合并推送成功"

    @pytest.mark.asyncio
    async def test_mixed_or_unknown_actions_fall_back_to_full_four_steps(self, db, group):
        """未知或混合动作不能缩窄写路径，必须安全退回完整四步并留 warning。"""
        from app.services.consol_push_service import push

        note_stats = {
            "stale_marked": 0,
            "distinct_section_count": 1,
            "node_count": 1,
            "refreshed_count": 1,
            "failed_count": 0,
            "skipped_count": 0,
            "note_status": "persisted",
        }
        with patch(
            "app.services.consol_push_service._refresh_notes",
            new=AsyncMock(return_value=note_stats),
        ), patch("app.services.event_bus.event_bus.broadcast_raw"):
            result = await push(
                db,
                group["G"].id,
                Y,
                trigger="manual",
                requested_actions=("future_action", "notes"),
            )

        assert [step["step"] for step in result.steps] == [
            "worksheet", "trial", "report", "notes",
        ]
        assert result.pushed_projects == [str(group["G"].id)]
        assert any("已按完整四步执行" in warning for warning in result.warnings)
        assert (result.requested_actions, result.is_full_run) == (["future_action", "notes"], True)

    @pytest.mark.asyncio
    async def test_locked_target_rejects_every_write_step(self, db, group):
        """签字提交后，已在排队的 push 也必须在首个步骤前停住。"""
        from app.services.consol_push_service import push

        target = group["G"]
        target.consol_lock = True
        await db.commit()
        with patch("app.services.event_bus.event_bus.broadcast_raw") as sse:
            result = await push(db, target.id, Y, trigger="manual")

        assert result.status == "failed"
        assert result.pushed_projects == []
        assert [step["status"] for step in result.steps] == [
            "failed", "skipped", "skipped", "skipped",
        ]
        assert "已锁定" in result.steps[0]["detail"]
        assert sse.call_args.args[0] == "consol.push_failed"


class TestPushRunScopeProjection:
    @pytest.mark.asyncio
    async def test_push_status_keeps_last_full_run_separate_from_notes_only(self, db, group):
        """完整推送失败后的仅附注成功，不能把“最近一次完整推送失败”冲掉。"""
        import uuid
        from datetime import datetime, timedelta, timezone

        from app.models.consol_operation_models import ConsolOperation
        from app.models.consol_push_models import ConsolPushRun
        from app.services.consol_push_service import list_runs, push_status

        gid = group["G"].id
        now = datetime.now(timezone.utc)

        def operation(actions: list[str], status: str) -> ConsolOperation:
            return ConsolOperation(
                id=uuid.uuid4(), project_id=gid, year=Y, operation_type="push",
                idempotency_key=f"scope-{uuid.uuid4().hex}", idempotency_keys={},
                request_hash="s" * 64, request_payload={"requested_actions": actions},
                status=status, revision=1, trigger_source="manual", finished_at=now,
            )

        full, notes = operation([], "failed"), operation(["notes"], "succeeded")
        legacy_notes_id = uuid.uuid4()
        db.add_all([full, notes])
        db.add_all([
            ConsolPushRun(
                id=uuid.uuid4(), operation_id=full.id, project_id=gid, year=Y,
                trigger_source="manual", status="failed", steps=[], warnings=["报表失败"],
                started_at=now, finished_at=now,
            ),
            ConsolPushRun(
                id=legacy_notes_id, operation_id=None, project_id=gid, year=Y,
                trigger_source="formula_changed", status="succeeded",
                steps=[{"step": "notes", "status": "succeeded"}], warnings=[],
                started_at=now + timedelta(seconds=1), finished_at=now + timedelta(seconds=1),
            ),
            ConsolPushRun(
                id=uuid.uuid4(), operation_id=notes.id, project_id=gid, year=Y,
                trigger_source="formula_changed", status="succeeded",
                steps=[{"step": "notes", "status": "succeeded"}], warnings=[],
                started_at=now + timedelta(seconds=2), finished_at=now + timedelta(seconds=2),
            ),
        ])
        await db.commit()

        status = await push_status(db, gid, Y)
        assert status["last_run"]["is_full_run"] is False
        assert status["last_run"]["requested_actions"] == ["notes"]
        assert status["last_full_run"]["status"] == "failed"
        assert status["last_full_run"]["operation_id"] == str(full.id)
        runs = await list_runs(db, gid, Y)
        assert [(run["is_full_run"], run["requested_actions"]) for run in runs] == [
            (False, ["notes"]), (False, ["notes"]), (True, []),
        ], "无 operation 的旧运行按实际执行步骤推断为仅附注"
        assert runs[1]["id"] == str(legacy_notes_id)

    @pytest.mark.asyncio
    async def test_push_status_full_run_is_its_own_last_full_run(self, db, group):
        from app.services.consol_push_service import push, push_status

        with patch("app.services.event_bus.event_bus.broadcast_raw"):
            await push(db, group["G"].id, Y, trigger="manual")
        status = await push_status(db, group["G"].id, Y)
        assert status["last_run"]["is_full_run"] is True
        assert status["last_full_run"] == status["last_run"]
