from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import tests.conftest  # noqa: F401
from app.models.base import Base, ProjectStatus
from app.models.consol_operation_models import ConsolOperation
from app.models.core import Project, User
from app.schemas.consol_context import ConsolContext
from app.schemas.consol_operation import ConsolVersionVector
from app.services import consol_operation_service as service
from app.services.consol_version_vector import vector_digest

YEAR = 2025


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(
            Base.metadata.create_all,
            tables=[User.__table__, Project.__table__, ConsolOperation.__table__],
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def project() -> Project:
    return Project(
        id=uuid.uuid4(), name="【测试】运行状态机_2025", client_name="【测试】运行状态机",
        company_code="OPS", audit_year=YEAR, report_scope="consolidated",
        status=ProjectStatus.execution, consol_lock=False,
    )


def vector() -> ConsolVersionVector:
    raw = {
        "schema_version": 1, "tree_revision": None, "tree_fingerprint": "a" * 64,
        "recorded_tree_fingerprint": None, "worksheet_versions": {},
        "tb_digest": "b" * 64, "elimination_digest": "c" * 64,
        "formula_digest": "d" * 64, "note_mapping_digest": "e" * 64,
        "template_digest": "f" * 64, "digest": "0" * 64,
    }
    raw["digest"] = vector_digest(raw)
    return ConsolVersionVector.model_validate(raw)


def install_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(_db, project_id, year, operation_id):
        return (
            ConsolContext(
                project_id=project_id, year=year, run_id=operation_id,
                tree_fingerprint="a" * 64, template_type="soe", report_scope="consolidated",
            ),
            vector(),
        )
    monkeypatch.setattr(service, "_snapshot", fake)


@pytest.mark.asyncio
async def test_request_replay_coalesce_and_conflict(db: AsyncSession, monkeypatch: pytest.MonkeyPatch):
    p = project()
    db.add(p)
    await db.commit()
    install_snapshot(monkeypatch)
    first = await service.request_operation(
        db, project_id=p.id, year=YEAR, operation_type="push",
        idempotency_key="request-one", trigger_source="formula_changed", requested_actions=("notes",),
    )
    await db.commit()
    first_payload = service.operation_payload(first.operation)
    assert first_payload["requested_actions"] == ["notes"]
    assert first_payload["is_full_run"] is False
    second = await service.request_operation(
        db, project_id=p.id, year=YEAR, operation_type="refresh_all",
        idempotency_key="request-two", trigger_source="manual", requested_actions=("report",),
    )
    await db.commit()
    assert second.disposition == "coalesced" and second.operation.id == first.operation.id
    assert second.operation.revision == 2
    assert second.operation.operation_type == "refresh_all"
    assert set(second.operation.idempotency_keys) == {"request-one", "request-two"}
    assert second.operation.request_payload["requested_actions"] == []
    assert second.operation.request_payload["fallback_actions"] == ["report"]
    second_payload = service.operation_payload(second.operation)
    assert second_payload["fallback_actions"] == ["report"]

    replay = await service.request_operation(
        db, project_id=p.id, year=YEAR, operation_type="refresh_all",
        idempotency_key="request-two", trigger_source="manual", requested_actions=("report",),
    )
    assert replay.disposition == "replayed" and replay.operation.id == first.operation.id
    with pytest.raises(service.OperationConflict):
        await service.request_operation(
            db, project_id=p.id, year=YEAR, operation_type="refresh_all",
            idempotency_key="request-two", trigger_source="manual", requested_actions=("trial",),
        )


@pytest.mark.asyncio
async def test_claim_blocks_pending_then_expired_lease_is_reclaimed(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch,
):
    p = project()
    db.add(p)
    await db.commit()
    install_snapshot(monkeypatch)
    first = await service.request_operation(
        db, project_id=p.id, year=YEAR, operation_type="push",
        idempotency_key="claim-one", trigger_source="manual",
    )
    await db.commit()
    owner_one = uuid.uuid4()
    claim_one = await service.claim_next_operation(db, lease_owner=owner_one)
    assert claim_one and claim_one.operation_id == first.operation.id
    await db.commit()

    pending = await service.request_operation(
        db, project_id=p.id, year=YEAR, operation_type="refresh_all",
        idempotency_key="claim-two", trigger_source="manual",
    )
    await db.commit()
    assert pending.disposition == "created" and pending.operation.id != first.operation.id
    assert await service.claim_next_operation(db, lease_owner=uuid.uuid4()) is None

    assert await service.complete_operation(
        db, claim_one, "succeeded", steps=[], errors=[], metrics={}, result_refs={},
    )
    await db.commit()
    owner_two = uuid.uuid4()
    claim_two = await service.claim_next_operation(db, lease_owner=owner_two)
    assert claim_two and claim_two.operation_id == pending.operation.id
    await db.commit()

    await db.execute(sa.update(ConsolOperation).where(
        ConsolOperation.id == claim_two.operation_id,
    ).values(lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    await db.commit()
    owner_three = uuid.uuid4()
    reclaimed = await service.claim_next_operation(db, lease_owner=owner_three)
    assert reclaimed and reclaimed.operation_id == claim_two.operation_id
    assert reclaimed.lease_owner == owner_three
    assert not await service.complete_operation(
        db, claim_two, "succeeded", steps=[], errors=[], metrics={}, result_refs={},
    )
    assert await service.complete_operation(
        db, reclaimed, "failed", steps=[], errors=[{"error": "injected"}], metrics={}, result_refs={},
    )
    await db.commit()
    final = await service.get_operation(db, p.id, YEAR, reclaimed.operation_id)
    assert final and final.status == "failed" and final.attempt == 2
    assert final.lease_owner is None and final.lease_expires_at is None


@pytest.mark.asyncio
async def test_cancel_and_legacy_partial_payload(db: AsyncSession, monkeypatch: pytest.MonkeyPatch):
    p = project()
    db.add(p)
    await db.commit()
    install_snapshot(monkeypatch)
    created = await service.request_operation(
        db, project_id=p.id, year=YEAR, operation_type="refresh_all",
        idempotency_key="cancel-me", trigger_source="manual",
    )
    cancelled = await service.cancel_operation(db, p.id, YEAR, created.operation.id)
    assert cancelled and cancelled.status == "cancelled"
    await db.commit()

    partial = ConsolOperation(
        id=uuid.uuid4(), project_id=p.id, year=YEAR, operation_type="refresh_all",
        idempotency_key="partial-row", idempotency_keys={"partial-row": "x" * 64},
        request_hash="x" * 64, request_payload={}, context_json={}, version_vector={},
        status="partial", revision=1, trigger_source="manual", steps=[
            {"step": "tree", "status": "succeeded"},
            {"step": "notes", "status": "failed"},
        ], errors=[{"step": "notes", "error": "injected"}], result_refs={}, metrics={},
    )
    db.add(partial)
    await db.commit()
    payload = service.legacy_refresh_payload(partial)
    assert payload["status"] == "completed"
    assert payload["operation_status"] == "partial"
    assert payload["requested_actions"] == []
    assert payload["fallback_actions"] == []
    assert payload["is_full_run"] is True
    assert payload["errors"][0]["step"] == "notes"


@pytest.mark.asyncio
async def test_refresh_progress_is_visible_before_operation_finishes(db, monkeypatch):
    from inspect import isawaitable

    from app.core import database
    from app.services import consol_operation_runner as runner

    p = project()
    db.add(p)
    await db.commit()
    install_snapshot(monkeypatch)
    request = await service.request_operation(
        db, project_id=p.id, year=YEAR, operation_type='refresh_all',
        idempotency_key='progress-test', trigger_source='manual',
    )
    await db.commit()
    claim = await service.claim_next_operation(db, lease_owner=uuid.uuid4())
    assert claim is not None
    await db.commit()
    reader_factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(database, 'async_session', reader_factory)

    async def refresh(*args, progress_cb, **kwargs):
        for step, index, state in [('tree', 1, 'completed'), ('worksheet', 2, 'running')]:
            emitted = progress_cb(step, index, 6, '集团', state)
            if isawaitable(emitted):
                await emitted
        async with reader_factory() as reader:
            operation = await service.get_operation(reader, p.id, YEAR, claim.operation_id)
            payload = service.legacy_refresh_payload(operation)
            assert payload['status'] == 'running'
            assert payload['current_step'] == 'worksheet'
            assert payload['current_node'] == '集团'
            assert payload['steps_completed'] == ['tree']
        return SimpleNamespace(
            nodes_refreshed=1, steps_completed=['tree', 'worksheet'], steps_skipped=[],
            errors=[], duration_ms=25, report_run_id=None,
            reconciliation=SimpleNamespace(is_reconciled=True, diffs=[], max_abs_diff=0),
        )

    with patch('app.services.consol_cascade_refresh_service.refresh_all', new=refresh), \
         patch('app.services.consol_push_service._advisory_lock', new=AsyncMock()), \
         patch('app.services.consol_push_service._assert_target_unlocked', new=AsyncMock()), \
         patch('app.services.consol_report_run_service.reserve_consol_report_run', new=AsyncMock()), \
         patch.object(runner, '_post_vector', new=AsyncMock(return_value=vector())), \
         patch.object(runner, 'complete_operation', new=AsyncMock(return_value=True)):
        execution = await runner._execute_refresh(
            db, request.operation, claim,
            ConsolContext(project_id=p.id, year=YEAR, run_id=claim.operation_id, tree_fingerprint='a' * 64),
            SimpleNamespace(node_key='ROOT:consol'), 0.0,
        )
        assert execution.event_payload['reconciliation'] == {
            'is_reconciled': True, 'diff_count': 0, 'max_abs_diff': '0',
        }


@pytest.mark.asyncio
async def test_refresh_runner_publishes_report_run_ref_with_existing_refs_preserved():
    """refresh 最终 CAS 同时写 refresh_result、report_run_id 与 input revision；漏任一项都应失败。"""
    from app.services import consol_operation_runner as runner

    pid = uuid.uuid4()
    op_id = uuid.uuid4()
    report_run_id = uuid.uuid4()
    claim = service.OperationClaim(
        operation_id=op_id, project_id=pid, year=YEAR, operation_type="refresh_all",
        lease_owner=uuid.uuid4(), revision=3,
    )
    v = vector()
    operation = SimpleNamespace(
        id=op_id, trigger_source="manual", triggered_by=None,
        version_vector=v.model_dump(mode="json"),
    )
    refresh_result = SimpleNamespace(
        nodes_refreshed=4,
        steps_completed=["tree", "worksheet", "trial", "reconcile", "report", "notes"],
        steps_skipped=[], errors=[], duration_ms=25, reconciliation=None,
        report_run_id=report_run_id, report_row_digest="r" * 64,
    )
    complete = AsyncMock(return_value=True)
    reserve = AsyncMock(return_value=report_run_id)
    fence = AsyncMock()
    db = AsyncMock()
    with patch("app.services.consol_cascade_refresh_service.refresh_all", new=AsyncMock(return_value=refresh_result)) as refresh, \
         patch("app.services.consol_push_service._advisory_lock", new=AsyncMock()) as advisory, \
         patch("app.services.consol_push_service._assert_target_unlocked", new=AsyncMock()) as unlocked, \
         patch("app.services.consol_report_run_service.reserve_consol_report_run", new=reserve), \
         patch("app.services.consol_report_run_service.assert_latest_target_participation", new=fence), \
         patch.object(runner, "_post_vector", new=AsyncMock(return_value=v)), \
         patch.object(runner, "complete_operation", new=complete):
        result = await runner._execute_refresh(
            db, operation, claim,
            ConsolContext(project_id=pid, year=YEAR, run_id=op_id, tree_fingerprint="a" * 64),
            SimpleNamespace(node_key="ROOT:consol"), 0.0,
        )
        await refresh.await_args.kwargs["before_write"]()
    assert result.status == "succeeded"
    assert refresh.await_args.kwargs["operation_revision"] == 3
    assert callable(refresh.await_args.kwargs["before_write"])
    reserve.assert_awaited_once()
    assert reserve.await_args.kwargs["operation_id"] == op_id
    assert advisory.await_count == 2 and unlocked.await_count == 2
    fence.assert_awaited_once_with(
        db, pid, YEAR, operation_id=op_id, operation_revision=3,
    )
    refs = complete.await_args.kwargs["result_refs"]
    assert refs["report_run_id"] == str(report_run_id)
    assert refs["report_row_digest"] == "r" * 64
    assert refs["input_revision"] == 3
    assert "refresh_result" in refs and "post_version_vector" in refs


@pytest.mark.asyncio
async def test_push_runner_publishes_source_and_parent_report_run_refs():
    """push 多目标运行保留完整 run map，同时把源项目 run 提升为默认 published 引用。"""
    from app.services import consol_operation_runner as runner

    pid = uuid.uuid4()
    parent_id = uuid.uuid4()
    op_id = uuid.uuid4()
    source_run = uuid.uuid4()
    parent_run = uuid.uuid4()
    claim = service.OperationClaim(
        operation_id=op_id, project_id=pid, year=YEAR, operation_type="push",
        lease_owner=uuid.uuid4(), revision=2,
    )
    v = vector()
    operation = SimpleNamespace(
        id=op_id, trigger_source="formula_changed", triggered_by=None,
        request_payload={"requested_actions": []},
        operation_type="push",
        version_vector=v.model_dump(mode="json"),
    )
    push_result = SimpleNamespace(
        run_id=uuid.uuid4(), status="succeeded", warnings=[], steps=[],
        pushed_projects=[str(pid), str(parent_id)],
        report_run_ids={str(pid): str(source_run), str(parent_id): str(parent_run)},
        report_row_digests={str(pid): "s" * 64, str(parent_id): "p" * 64},
    )
    complete = AsyncMock(return_value=True)
    with patch("app.services.consol_push_service.push", new=AsyncMock(return_value=push_result)) as push, \
         patch.object(runner, "_post_vector", new=AsyncMock(return_value=v)), \
         patch.object(runner, "complete_operation", new=complete):
        result = await runner._execute_push(
            AsyncMock(), operation, claim,
            ConsolContext(project_id=pid, year=YEAR, run_id=op_id, tree_fingerprint="a" * 64),
            SimpleNamespace(node_key="ROOT:consol"), 0.0,
        )
    assert result.status == "succeeded"
    assert push.await_args.kwargs["operation_revision"] == 2
    assert push.await_args.kwargs["requested_actions"] == ()
    refs = complete.await_args.kwargs["result_refs"]
    assert refs["report_run_ids"] == push_result.report_run_ids
    assert refs["report_row_digests"] == push_result.report_row_digests
    assert refs["report_run_id"] == str(source_run)
    assert refs["report_row_digest"] == "s" * 64
    assert refs["input_revision"] == 2
    assert "push_run_id" in refs and "post_version_vector" in refs


@pytest.mark.asyncio
async def test_push_runner_passes_exact_notes_action():
    from app.services import consol_operation_runner as runner

    pid, op_id = uuid.uuid4(), uuid.uuid4()
    claim = service.OperationClaim(
        operation_id=op_id, project_id=pid, year=YEAR, operation_type="push",
        lease_owner=uuid.uuid4(), revision=1,
    )
    v = vector()
    operation = SimpleNamespace(
        id=op_id, trigger_source="formula_changed", triggered_by=None,
        request_payload={"requested_actions": ["notes"]}, operation_type="push",
        version_vector=v.model_dump(mode="json"),
    )
    push_result = SimpleNamespace(
        run_id=uuid.uuid4(), status="succeeded", warnings=[], steps=[],
        pushed_projects=[str(pid)], report_run_ids={}, report_row_digests={},
    )
    with patch("app.services.consol_push_service.push", new=AsyncMock(return_value=push_result)) as push, \
         patch.object(runner, "_post_vector", new=AsyncMock(return_value=v)), \
         patch.object(runner, "complete_operation", new=AsyncMock(return_value=True)):
        result = await runner._execute_push(
            AsyncMock(), operation, claim,
            ConsolContext(project_id=pid, year=YEAR, run_id=op_id, tree_fingerprint="a" * 64),
            SimpleNamespace(node_key="ROOT:consol"), 0.0,
        )
    assert result.status == "succeeded"
    assert push.await_args.kwargs["requested_actions"] == ("notes",)


@pytest.mark.asyncio
@pytest.mark.parametrize("actions", [("future_action",), ("notes", "report")])
async def test_push_runner_preserves_nonlocal_actions_for_safe_fallback_warning(actions):
    """runner 透传规范化请求动作，由 push 单点执行 full 并留下安全降级 warning。"""
    from app.services import consol_operation_runner as runner

    pid, op_id = uuid.uuid4(), uuid.uuid4()
    claim = service.OperationClaim(
        operation_id=op_id, project_id=pid, year=YEAR, operation_type="push",
        lease_owner=uuid.uuid4(), revision=1,
    )
    v = vector()
    operation = SimpleNamespace(
        id=op_id, trigger_source="formula_changed", triggered_by=None,
        request_payload={"requested_actions": list(reversed(actions))},
        operation_type="push", version_vector=v.model_dump(mode="json"),
    )
    push_result = SimpleNamespace(
        run_id=uuid.uuid4(), status="succeeded", warnings=["已按完整四步执行"], steps=[],
        pushed_projects=[str(pid)], report_run_ids={}, report_row_digests={},
    )
    with patch("app.services.consol_push_service.push", new=AsyncMock(return_value=push_result)) as push, \
         patch.object(runner, "_post_vector", new=AsyncMock(return_value=v)), \
         patch.object(runner, "complete_operation", new=AsyncMock(return_value=True)):
        result = await runner._execute_push(
            AsyncMock(), operation, claim,
            ConsolContext(project_id=pid, year=YEAR, run_id=op_id, tree_fingerprint="a" * 64),
            SimpleNamespace(node_key="ROOT:consol"), 0.0,
        )

    assert result.status == "succeeded"
    assert push.await_args.kwargs["requested_actions"] == tuple(sorted(actions))


@pytest.mark.asyncio
async def test_push_runner_replays_merged_fallback_actions_for_warning():
    """queued full 吸收未知动作后，worker 仍把原动作交给 push 留下降级 warning。"""
    from app.services import consol_operation_runner as runner

    pid, op_id = uuid.uuid4(), uuid.uuid4()
    claim = service.OperationClaim(
        operation_id=op_id, project_id=pid, year=YEAR, operation_type="push",
        lease_owner=uuid.uuid4(), revision=1,
    )
    v = vector()
    operation = SimpleNamespace(
        id=op_id, trigger_source="manual", triggered_by=None,
        request_payload={"requested_actions": [], "fallback_actions": ["future_action"]},
        operation_type="push", version_vector=v.model_dump(mode="json"),
    )
    push_result = SimpleNamespace(
        run_id=uuid.uuid4(), status="succeeded", warnings=["已按完整四步执行"], steps=[],
        pushed_projects=[str(pid)], report_run_ids={}, report_row_digests={},
    )
    with patch("app.services.consol_push_service.push", new=AsyncMock(return_value=push_result)) as push, \
         patch.object(runner, "_post_vector", new=AsyncMock(return_value=v)), \
         patch.object(runner, "complete_operation", new=AsyncMock(return_value=True)):
        result = await runner._execute_push(
            AsyncMock(), operation, claim,
            ConsolContext(project_id=pid, year=YEAR, run_id=op_id, tree_fingerprint="a" * 64),
            SimpleNamespace(node_key="ROOT:consol"), 0.0,
        )

    assert result.status == "succeeded"
    assert push.await_args.kwargs["requested_actions"] == ("future_action",)


@pytest.mark.asyncio
async def test_push_runner_records_executed_steps_in_refs():
    """refs.push_steps 记录本次实际执行步骤；stale 补偿据此跳过仅附注刷新的试算误标。"""
    from app.services import consol_operation_runner as runner

    pid, op_id = uuid.uuid4(), uuid.uuid4()
    claim = service.OperationClaim(
        operation_id=op_id, project_id=pid, year=YEAR, operation_type="push",
        lease_owner=uuid.uuid4(), revision=1,
    )
    v = vector()
    operation = SimpleNamespace(
        id=op_id, trigger_source="formula_changed", triggered_by=None,
        request_payload={"requested_actions": ["notes"]}, operation_type="push",
        version_vector=v.model_dump(mode="json"),
    )
    push_result = SimpleNamespace(
        run_id=uuid.uuid4(), status="succeeded", warnings=[],
        steps=[{"project_id": str(pid), "step": "notes", "status": "succeeded"}],
        pushed_projects=[str(pid)], report_run_ids={}, report_row_digests={},
    )
    complete = AsyncMock(return_value=True)
    with patch("app.services.consol_push_service.push", new=AsyncMock(return_value=push_result)), \
         patch.object(runner, "_post_vector", new=AsyncMock(return_value=v)), \
         patch.object(runner, "complete_operation", new=complete):
        await runner._execute_push(
            AsyncMock(), operation, claim,
            ConsolContext(project_id=pid, year=YEAR, run_id=op_id, tree_fingerprint="a" * 64),
            SimpleNamespace(node_key="ROOT:consol"), 0.0,
        )
    refs = complete.await_args.kwargs["result_refs"]
    assert refs["push_steps"] == [{"project_id": str(pid), "step": "notes"}]
