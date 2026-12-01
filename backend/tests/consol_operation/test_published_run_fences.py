"""正式 report run 的 target 参与围栏、最新 full 判定与多 target 封存回链。

复用 ``test_report_run_and_artifact`` 的 SQLite 夹具与 operation/run 构造器。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report_generation_models import ReportGenerationRun
from app.services.consol_operation_service import seal_operation_for_signoff
from app.services.consol_report_run_service import (
    ReportRunError,
    assert_latest_target_participation,
    reserve_consol_report_run,
    resolve_published_run,
)
import tests.consol_operation.test_report_run_and_artifact as _run_fixtures

# 夹具与构造器按模块属性转发（pytest 认属性上的 fixture 标记），避免导入名被参数遮蔽触发 F811。
VECTOR = _run_fixtures.VECTOR
YEAR = _run_fixtures.YEAR
_published_fixture = _run_fixtures._published_fixture
context = _run_fixtures.context
db = _run_fixtures.db
operation = _run_fixtures.operation
project = _run_fixtures.project


@pytest.mark.asyncio
async def test_multi_target_operation_preserves_each_projects_sealed_reference(db: AsyncSession):
    """同一 full operation 的源项目与上层项目签字互不覆盖封存回链。"""
    source = project()
    source.company_code = "SUB"
    source.name = "【测试】下级合并项目_2025"
    parent = project()
    parent.company_code = "ROOT"
    parent.name = "【测试】上层合并项目_2025"
    op = operation(source.id)
    op.status = "succeeded"
    op.lease_owner = None
    op.lease_expires_at = None
    op.heartbeat_at = None
    op.finished_at = datetime.now(timezone.utc)
    source_run_id, parent_run_id = uuid.uuid4(), uuid.uuid4()
    op.result_refs = {
        "report_run_ids": {
            str(source.id): str(source_run_id),
            str(parent.id): str(parent_run_id),
        }
    }
    runs = [
        ReportGenerationRun(
            id=source_run_id, project_id=source.id, year=YEAR,
            operation_id=op.id, operation_revision=op.revision,
            trigger="manual", node_key="SUB:consol", status="succeeded",
            calc_version=1, row_digest="1" * 64, row_count=0,
            report_types=[], rows_json={}, finished_at=datetime.now(timezone.utc),
        ),
        ReportGenerationRun(
            id=parent_run_id, project_id=parent.id, year=YEAR,
            operation_id=op.id, operation_revision=op.revision,
            trigger="manual", node_key="ROOT:consol", status="succeeded",
            calc_version=1, row_digest="2" * 64, row_count=0,
            report_types=[], rows_json={}, finished_at=datetime.now(timezone.utc),
        ),
    ]
    db.add_all([source, parent, op, *runs])
    await db.commit()

    await seal_operation_for_signoff(
        db, source.id, YEAR,
        snapshot_id="snapshot-source", snapshot_hash="a" * 64, signed_by=uuid.uuid4(),
    )
    await seal_operation_for_signoff(
        db, parent.id, YEAR,
        snapshot_id="snapshot-parent", snapshot_hash="b" * 64, signed_by=uuid.uuid4(),
    )
    await db.flush()
    await db.refresh(op)

    sealed_by_project = op.result_refs["sealed_by_project"]
    assert set(sealed_by_project) == {str(source.id), str(parent.id)}
    assert sealed_by_project[str(source.id)]["snapshot_id"] == "snapshot-source"
    assert sealed_by_project[str(source.id)]["report_run_id"] == str(source_run_id)
    assert sealed_by_project[str(parent.id)]["snapshot_id"] == "snapshot-parent"
    assert sealed_by_project[str(parent.id)]["report_run_id"] == str(parent_run_id)
    assert op.result_refs["sealed"] == sealed_by_project[str(source.id)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "new_status",
    ["queued", "running", "partial", "failed", "stale", "cancelled"],
)
async def test_newer_non_succeeded_full_operation_blocks_older_published_run(
    db: AsyncSession,
    new_status: str,
):
    """较新 full 未成功时必须 fail-closed，不能回退旧正式 run。"""
    p, _old_operation, _old_run = await _published_fixture(db)
    newer = operation(p.id)
    newer.status = new_status
    newer.queued_at = datetime.now(timezone.utc) + timedelta(minutes=1)
    if new_status != "running":
        newer.lease_owner = None
        newer.lease_expires_at = None
        newer.heartbeat_at = None
    if new_status in {"partial", "failed", "stale", "cancelled"}:
        newer.finished_at = newer.queued_at
    db.add(newer)
    await db.commit()

    assert await resolve_published_run(db, p.id, YEAR) is None


@pytest.mark.asyncio
async def test_newer_partial_child_operation_blocks_parent_old_published_run(db: AsyncSession):
    """上层 target 已被较新 partial operation 写过时，同样不能复用旧正式 run。"""
    parent, _old_operation, _old_run = await _published_fixture(db)
    child = project()
    child.company_code = "CHILD"
    child.name = "【测试】触发上层刷新子项目_2025"
    newer = operation(child.id)
    newer.status = "partial"
    newer.lease_owner = None
    newer.lease_expires_at = None
    newer.heartbeat_at = None
    newer.queued_at = datetime.now(timezone.utc) + timedelta(minutes=1)
    newer.finished_at = newer.queued_at
    parent_run = ReportGenerationRun(
        id=uuid.uuid4(), project_id=parent.id, year=YEAR,
        operation_id=newer.id, operation_revision=newer.revision,
        trigger="manual", node_key="RUN:consol", status="succeeded",
        calc_version=1, row_digest="3" * 64, row_count=0,
        report_types=[], rows_json={}, started_at=newer.queued_at,
        finished_at=newer.finished_at,
    )
    newer.result_refs = {"report_run_ids": {str(parent.id): str(parent_run.id)}}
    db.add_all([child, newer, parent_run])
    await db.commit()

    assert await resolve_published_run(db, parent.id, YEAR) is None


@pytest.mark.asyncio
async def test_more_than_one_hundred_notes_only_runs_do_not_hide_last_full(db: AsyncSession):
    """长期 notes-only 历史不得因候选截断让仍有效的 full run 消失。"""
    p, old_operation, old_run = await _published_fixture(db)
    base = datetime.now(timezone.utc) + timedelta(minutes=1)
    notes_operations = []
    for index in range(101):
        notes = operation(p.id)
        notes.operation_type = "push"
        notes.request_payload = {"requested_actions": ["notes"]}
        notes.status = "succeeded"
        notes.lease_owner = None
        notes.lease_expires_at = None
        notes.heartbeat_at = None
        notes.queued_at = base + timedelta(seconds=index)
        notes.finished_at = notes.queued_at
        notes_operations.append(notes)
    db.add_all(notes_operations)
    await db.commit()

    published = await resolve_published_run(db, p.id, YEAR)
    assert published is not None and published.id == old_run.id
    assert old_operation.id != notes_operations[-1].id


@pytest.mark.asyncio
async def test_target_participation_is_reserved_before_report_materialization(db: AsyncSession):
    """full target 在四步写入前即有 building run，签字门可识别 running operation。"""
    p = project()
    op = operation(p.id)
    ctx = context(p.id, op.id)
    tree = SimpleNamespace(node_key="RUN:consol")
    db.add_all([p, op])
    await db.commit()

    first_id = await reserve_consol_report_run(
        db,
        p.id,
        YEAR,
        operation_id=op.id,
        operation_revision=op.revision,
        trigger="manual",
        triggered_by=None,
        context=ctx,
        tree=tree,
        input_version_vector=VECTOR,
    )
    await db.commit()
    second_id = await reserve_consol_report_run(
        db,
        p.id,
        YEAR,
        operation_id=op.id,
        operation_revision=op.revision,
        trigger="manual",
        triggered_by=None,
        context=ctx,
        tree=tree,
        input_version_vector=VECTOR,
    )

    assert second_id == first_id
    marker = await db.get(ReportGenerationRun, first_id)
    assert marker.status == "building"
    assert marker.provenance["target_participation"] is True
    assert marker.provenance["version_vector"]["tree_fingerprint"] == VECTOR["tree_fingerprint"]
    assert await resolve_published_run(db, p.id, YEAR) is None


@pytest.mark.asyncio
async def test_parent_selects_latest_target_participation_not_source_queue_time(db: AsyncSession):
    """较早排队但较晚到达上层 target 的 operation 必须成为最新候选并阻断旧 run。"""
    parent, old_operation, old_run = await _published_fixture(db)
    base = datetime.now(timezone.utc)
    old_operation.queued_at = base + timedelta(minutes=2)
    old_run.started_at = base + timedelta(minutes=2)
    old_run.finished_at = base + timedelta(minutes=2)

    child = project()
    child.company_code = "LATE"
    child.name = "【测试】较晚参与上层的下级项目_2025"
    newer = operation(child.id)
    newer.queued_at = base + timedelta(minutes=1)
    marker = ReportGenerationRun(
        id=uuid.uuid4(), project_id=parent.id, year=YEAR,
        operation_id=newer.id, operation_revision=newer.revision,
        trigger="manual", node_key="RUN:consol", status="building",
        calc_version=1, row_count=0, report_types=[], rows_json={},
        started_at=base + timedelta(minutes=3),
    )
    db.add_all([child, newer, marker])
    await db.commit()

    assert await resolve_published_run(db, parent.id, YEAR) is None

    newer.status = "succeeded"
    newer.lease_owner = None
    newer.lease_expires_at = None
    newer.heartbeat_at = None
    newer.finished_at = base + timedelta(minutes=4)
    newer.result_refs = {"report_run_ids": {str(parent.id): str(marker.id)}}
    marker.status = "succeeded"
    marker.row_digest = "4" * 64
    marker.finished_at = newer.finished_at
    await db.commit()

    published = await resolve_published_run(db, parent.id, YEAR)
    assert published is not None and published.id == marker.id


@pytest.mark.asyncio
async def test_newer_target_marker_fences_older_operation_writes(db: AsyncSession):
    """共同上层 target 的后到 marker 必须禁止旧 operation 继续覆盖任何步骤。"""
    parent = project()
    child_a = project()
    child_a.company_code = "FA"
    child_a.name = "【测试】围栏下级A_2025"
    child_b = project()
    child_b.company_code = "FB"
    child_b.name = "【测试】围栏下级B_2025"
    op_a = operation(child_a.id)
    op_b = operation(child_b.id)
    db.add_all([parent, child_a, child_b, op_a, op_b])
    await db.commit()
    tree = SimpleNamespace(node_key="RUN:consol")

    await reserve_consol_report_run(
        db,
        parent.id,
        YEAR,
        operation_id=op_a.id,
        operation_revision=op_a.revision,
        trigger="manual",
        triggered_by=None,
        context=context(parent.id, op_a.id),
        tree=tree,
        input_version_vector=VECTOR,
    )
    await db.commit()
    await reserve_consol_report_run(
        db,
        parent.id,
        YEAR,
        operation_id=op_b.id,
        operation_revision=op_b.revision,
        trigger="manual",
        triggered_by=None,
        context=context(parent.id, op_b.id),
        tree=tree,
        input_version_vector=VECTOR,
    )
    await db.commit()

    with pytest.raises(ReportRunError, match="已有更新的合并运行") as exc_info:
        await assert_latest_target_participation(
            db,
            parent.id,
            YEAR,
            operation_id=op_a.id,
            operation_revision=op_a.revision,
        )
    assert exc_info.value.code == "TARGET_PARTICIPATION_SUPERSEDED"
    await assert_latest_target_participation(
        db,
        parent.id,
        YEAR,
        operation_id=op_b.id,
        operation_revision=op_b.revision,
    )
