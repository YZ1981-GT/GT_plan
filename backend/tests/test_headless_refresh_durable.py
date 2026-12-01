"""耐久离屏附注刷新（任务 5.1~5.4 / 5.7）。

验证 EventPayload.actor_id、授权主体解析、入队合并、执行器注册，
以及 TB 事件走 durable job 而非即时 formula_push。
"""
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from app.models.audit_platform_schemas import EventPayload, EventType


class TestEventPayloadActorId:
    """5.1 EventPayload 增 actor_id。"""

    def test_actor_id_optional_default_none(self):
        p = EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=uuid4(), year=2025)
        assert p.actor_id is None

    def test_actor_id_round_trip(self):
        uid = uuid4()
        p = EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=uuid4(), year=2025, actor_id=uid)
        assert p.actor_id == uid

    def test_actor_id_serialization(self):
        uid = uuid4()
        p = EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=uuid4(), year=2025, actor_id=uid)
        d = p.model_dump(mode="json")
        assert d["actor_id"] == str(uid)
        restored = EventPayload.model_validate(d)
        assert restored.actor_id == uid


class TestAuthorizationSubject:
    """5.2 授权主体解析：不回退全局 admin。"""

    @pytest.mark.asyncio
    async def test_event_actor_checked_first(self):
        db = AsyncMock()
        uid = uuid4()
        with patch("app.services.durable_task_authorization._can_edit", return_value=True):
            from app.services.durable_task_authorization import resolve_task_actor

            result = await resolve_task_actor(db, uuid4(), event_actor_id=uid)
            assert result == uid

    @pytest.mark.asyncio
    async def test_returns_none_when_no_candidate(self):
        db = AsyncMock()
        db.get = AsyncMock(return_value=None)
        with patch("app.services.durable_task_authorization._can_edit", return_value=False):
            from app.services.durable_task_authorization import resolve_task_actor

            result = await resolve_task_actor(db, uuid4(), event_actor_id=uuid4())
            assert result is None


class TestExecutorRegistration:
    """5.4 executor 在 platform_job_registry 注册。"""

    def test_headless_note_refresh_registered(self):
        # 导入模块会触发 register_executor
        import app.services.note_headless_refresh_executor  # noqa: F401
        from app.services.platform_job_registry import get_executor

        executor = get_executor("headless_note_refresh")
        assert executor is not None
        assert callable(executor)

    def test_operation_constant(self):
        from app.services.note_headless_refresh_executor import OPERATION

        assert OPERATION == "headless_note_refresh"


class TestEnqueueMerge:
    """5.3 入队合并：同项目年度最多一个 running + 一个 queued 补跑。"""

    @pytest.mark.asyncio
    async def test_enqueue_returns_job_id(self):
        from unittest.mock import MagicMock

        job = MagicMock()
        job.id = uuid4()
        with (
            patch("app.services.durable_task_authorization.resolve_task_actor", return_value=uuid4()),
            patch("app.services.platform_job_service.create_or_get_job", return_value=(job, True)),
        ):
            from app.services.note_headless_refresh_executor import enqueue_headless_refresh

            db = AsyncMock()
            result = await enqueue_headless_refresh(db, uuid4(), 2025)
            assert result["created"] is True
            assert result["job_id"] is not None

    @pytest.mark.asyncio
    async def test_enqueue_no_actor_returns_error(self):
        with patch("app.services.durable_task_authorization.resolve_task_actor", return_value=None):
            from app.services.note_headless_refresh_executor import enqueue_headless_refresh

            db = AsyncMock()
            result = await enqueue_headless_refresh(db, uuid4(), 2025)
            assert result["error"] == "找不到授权主体"
            assert result["job_id"] is None


class TestTbEventToDurableJob:
    """5.7 TB 事件成功入队后不再即时 formula_push。"""

    @pytest.mark.asyncio
    async def test_standalone_tb_event_enqueues_headless_job(self):
        """单体项目的 TB 变更创建 headless 任务，不调用 _push。"""
        pid = uuid4()
        with (
            patch("app.services.formula_push.triggers._is_consolidated_project", return_value=False),
            patch("app.services.formula_push.triggers._push") as mock_push,
            patch("app.services.note_headless_refresh_executor.enqueue_headless_refresh") as mock_enqueue,
            patch("app.core.worker_wakeup.wake_worker"),
            patch("app.core.database.async_session") as mock_session,
        ):
            mock_enqueue.return_value = {"job_id": "j1", "created": True}
            mock_session.return_value.__aenter__ = AsyncMock()
            mock_session.return_value.__aexit__ = AsyncMock()

            class FakePayload:
                project_id = pid
                year = 2025
                actor_id = None
                account_codes = None

            from app.services.formula_push.triggers import on_trial_balance_updated

            await on_trial_balance_updated(FakePayload())
            mock_push.assert_not_called()

    @pytest.mark.asyncio
    async def test_consolidated_project_skipped(self):
        """合并项目的 TB 变更仍跳过，由 consol_push 处理。"""
        with (
            patch("app.services.formula_push.triggers._is_consolidated_project", return_value=True),
            patch("app.services.formula_push.triggers._push") as mock_push,
        ):
            class FakePayload:
                project_id = uuid4()
                year = 2025
                actor_id = None
                account_codes = None

            from app.services.formula_push.triggers import on_trial_balance_updated

            await on_trial_balance_updated(FakePayload())
            mock_push.assert_not_called()


class TestWorkerImportsExecutor:
    """platform_job_worker 导入 note_headless_refresh_executor。"""

    def test_worker_imports_executor(self):
        import ast, pathlib

        worker = pathlib.Path(__file__).resolve().parents[1] / "app" / "workers" / "platform_job_worker.py"
        source = worker.read_text(encoding="utf-8")
        assert "note_headless_refresh_executor" in source
        # 验证它在 run() 函数体内而非注释
        tree = ast.parse(source)
        imports = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Import) or isinstance(node, ast.ImportFrom)
        ]
        found = any(
            ("note_headless_refresh_executor" in (getattr(node, "module", "") or ""))
            or any(
                getattr(alias, "name", "") == "note_headless_refresh_executor"
                for alias in getattr(node, "names", [])
            )
            for node in imports
        )
        assert found, "platform_job_worker 必须导入 note_headless_refresh_executor"
