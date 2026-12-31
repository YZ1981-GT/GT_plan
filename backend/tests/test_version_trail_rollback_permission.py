"""底稿版本链回滚的角色门（原在 test_version_trail_integration.py 场景 4，行数门拆出）。

Validates: Requirements 5.6, 10.3
"""
from __future__ import annotations

import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from tests._unified_content_commit_stub import stub_unified_content_commit
from tests.test_version_trail_integration import _make_mapping_row, _make_user, _plain_request


# ═══════════════════════════════════════════════════════════════════════════════
# 场景4: 回滚权限 — 审计助理调用返回403
# ═══════════════════════════════════════════════════════════════════════════════


class TestRollbackPermission:
    """审计助理(auditor)调用回滚端点应返回403。

    Validates: Requirements 5.6, 10.3

    回滚先过底稿级授权门（`enforce_wp_gate`，version_restore），再过本组测的角色门。底稿级门
    要查委派与可见性，替身库给不出 ⇒ 这里换成放行并断言确实调用过；门本身由 wp_bound_gate 的用例覆盖。
    """

    @pytest.fixture(autouse=True)
    def _allow_wp_gate(self, monkeypatch):
        gate = AsyncMock(return_value=MagicMock(readonly=False))
        monkeypatch.setattr("app.routers._wp_gate.enforce_wp_gate", gate)
        yield
        assert gate.await_count == 1
        assert gate.await_args.kwargs["action"] == "version_restore"

    @pytest.mark.asyncio
    async def test_auditor_cannot_rollback(self):
        """Router-level permission check: auditor role → 403."""
        from app.routers.version_trail import _ROLLBACK_ALLOWED_ROLES, rollback_version

        user = _make_user(role="auditor")
        pid = uuid.uuid4()
        wp_id = uuid.uuid4()
        vid = uuid.uuid4()
        db = AsyncMock()

        with pytest.raises(HTTPException) as exc_info:
            await rollback_version(
                pid=pid,
                wp_id=wp_id,
                vid=vid,
                request=_plain_request(),
                db=db,
                current_user=user,
            )
        assert exc_info.value.status_code == 403
        assert "仅现场经理及以上" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_manager_can_rollback(self):
        """Manager role passes permission check (reaches service call)."""
        from app.routers.version_trail import rollback_version

        user = _make_user(role="manager")
        pid = uuid.uuid4()
        wp_id = uuid.uuid4()
        vid = uuid.uuid4()
        db = AsyncMock()

        # Mock the _validate call
        validate_row = MagicMock()
        validate_row.fetchone.return_value = MagicMock()  # workpaper exists

        # Mock the rollback service call
        snap_row = _make_mapping_row({
            "id": vid,
            "project_id": pid,
            "workpaper_id": wp_id,
            "data_json": [{"item_id": "x1", "conclusion": "Y", "remark": None, "wp_ref": None}],
            "created_at": datetime(2024, 3, 1),
        })
        snap_select = MagicMock()
        snap_select.mappings.return_value.first.return_value = snap_row
        snap_select.fetchone.return_value = MagicMock()

        db.execute.return_value = snap_select
        db.flush = AsyncMock()
        db.commit = AsyncMock()

        rollback_id = uuid.uuid4()
        # 编辑锁判定另有专测（test_wp_edit_lock_scope_guard）；这里只测角色门，放行锁校验
        # 统一内容提交边界换成替身（见 tests/_unified_content_commit_stub.py：本组只测角色门）
        with patch("app.routers._wp_gate.enforce_edit_lock_for_content_write", new_callable=AsyncMock), \
                patch("app.services.version_trail_service.WorkpaperSnapshot") as MockSnap, \
                stub_unified_content_commit() as unified_calls:
            mock_rb = MagicMock()
            mock_rb.id = rollback_id
            mock_rb.snapshot_type = "rollback"
            mock_rb.description = "回滚到2024-03-01 00:00:00的版本"
            mock_rb.change_summary = None
            mock_rb.item_count = 1
            mock_rb.data_size_bytes = 80
            mock_rb.user_id = user.id
            mock_rb.created_at = datetime.now()
            MockSnap.return_value = mock_rb

            result = await rollback_version(
                pid=pid,
                wp_id=wp_id,
                vid=vid,
                request=_plain_request(),
                db=db,
                current_user=user,
            )

        assert result.snapshot_type == "rollback"
        assert len(unified_calls.projection) == 1  # 角色门放行后确实走到了恢复写入

    @pytest.mark.asyncio
    async def test_readonly_cannot_rollback(self):
        """Readonly role → 403."""
        from app.routers.version_trail import rollback_version

        user = _make_user(role="readonly")
        db = AsyncMock()

        with pytest.raises(HTTPException) as exc_info:
            await rollback_version(
                pid=uuid.uuid4(),
                wp_id=uuid.uuid4(),
                vid=uuid.uuid4(),
                request=_plain_request(),
                db=db,
                current_user=user,
            )
        assert exc_info.value.status_code == 403
