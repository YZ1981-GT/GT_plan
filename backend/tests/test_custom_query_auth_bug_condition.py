"""Bug condition exploration test: custom-query authorization IDOR & cross-project write.

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.6**

This test encodes the EXPECTED behavior after fix:
  - execute with invisible project_id → 403（batch-execute 已删除：advanced-query-linkage-closure 任务 6）
  - cell-writeback without edit permission → 403
  - workpaper lookup must filter by project_id (no cross-project hit)

On UNFIXED code, these tests MUST FAIL — confirming the bugs exist.

Bug Condition:
  §5.12: execute (and the since-deleted batch-execute) had no project_id ∈ get_visible_project_ids check
  §5.13: cell-writeback has zero auth for workpaper module, wp lookup ignores project_id
"""

import json
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

st_project_id = st.uuids().map(str)
st_non_admin_role = st.sampled_from(["manager", "auditor", "qc", "readonly"])
st_source = st.sampled_from([
    "trial_balance", "report", "workpaper:D2", "disclosure", "account_balance",
])
st_wp_code = st.sampled_from(["D2-1", "E1-1", "F3-1", "A1"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_user(role: str = "auditor", user_id=None):
    """Create a mock user object."""
    user = MagicMock()
    user.id = user_id or uuid.uuid4()
    user.username = f"test_{role}"
    mock_role = MagicMock()
    mock_role.value = role
    user.role = mock_role
    return user


# ---------------------------------------------------------------------------
# Property 1a: IDOR on execute — no visibility check exists
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    invisible_project_id=st_project_id,
    role=st_non_admin_role,
    source=st_source,
)
async def test_execute_rejects_invisible_project(
    invisible_project_id, role, source
):
    """Property 1a: Bug Condition — execute with invisible project_id must return 403.

    For any (user, project_id) where project_id NOT IN get_visible_project_ids(user),
    execute_query SHALL return 403 without executing any query or touching cache.

    **Validates: Requirements 1.1, 1.3**

    EXPECTED: This test FAILS on unfixed code (no visibility check exists).
    """
    from fastapi import HTTPException
    from app.routers.custom_query import execute_query

    user = _make_user(role=role)

    # Create a request body
    body = MagicMock()
    body.project_id = invisible_project_id
    body.source = source
    body.year = 2024
    body.filters = {}
    body.limit = 100

    response = MagicMock()
    response.headers = {}

    # Mock db — get_visible_project_ids will query db.execute().all()
    # User is non-admin so it queries ProjectUser — return empty (no projects visible)
    db = AsyncMock()
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []  # user sees no projects
    db.execute.return_value = mock_exec_result

    # Mock dependencies that execute_query calls internally:
    # - query_cache: make it miss so the query actually runs
    # - gin_index_monitor: not building
    # - the _query_* functions: return some data
    with patch("app.services.gin_index_monitor.is_index_building", return_value=False), \
         patch("app.services.query_cache.compute_cache_key", return_value="test_key"), \
         patch("app.services.query_cache.get_cached_result", new_callable=AsyncMock, return_value=None), \
         patch("app.services.query_cache.set_cached_result", new_callable=AsyncMock):

        # On UNFIXED code: execute_query will proceed to query dispatch and return data.
        # On FIXED code: it should raise HTTPException(403) BEFORE any query.
        try:
            result = await execute_query(body=body, response=response, db=db, current_user=user)
            # If we reach here, the endpoint did NOT raise 403 → BUG CONFIRMED
            got_403 = False
        except HTTPException as e:
            got_403 = (e.status_code == 403)
            if not got_403:
                raise  # unexpected error

    assert got_403, (
        f"BUG CONFIRMED: execute_query did NOT return 403 for invisible project! "
        f"User role={role}, project_id={invisible_project_id}. "
        f"The endpoint has no project visibility check — any logged-in user "
        f"can query any project's data (IDOR read)."
    )


# ---------------------------------------------------------------------------
# Property 1c/1d（cell-writeback 零授权 / 跨项目 wp_code）：写入面已随 2026-12-27
# 死代码清退整体退役 —— 三个写端点一律 410（运行时守卫
# tests/advanced_query_linkage/test_aql_writeback_retired_runtime.py）。
# 原先经死处理器 cell_writeback 验证的两条性质由存活读路径等价承载：
#   · 项目可见性 → test_execute_rejects_invisible_project（业务视图，上文）
#   · wp_code 定位限本项目 → test_wp_id_by_code_scopes_to_project（下一条）
# ---------------------------------------------------------------------------

async def test_wp_id_by_code_scopes_to_project(monkeypatch):
    """Property 1d（存活等价）：wp-id-by-code 的 wp 查找必须限定请求项目。"""
    from fastapi import HTTPException
    from app.routers import custom_query as cq
    from app.services.custom_query import ownership_guard as guard_mod

    project_id = str(uuid.uuid4())

    async def _allow(*, user, project_id, db):
        return None

    monkeypatch.setattr(guard_mod.ownership_guard, "assert_target_accessible", _allow)

    db = AsyncMock()

    def _result(row):
        r = MagicMock()
        r.first.return_value = row
        return r

    db.execute.return_value = _result(None)  # 项目内查不到该 wp_code
    with pytest.raises(HTTPException) as exc:
        await cq.wp_id_by_code(
            project_id=project_id, wp_code="D2", db=db, current_user=_make_user(role="manager")
        )
    assert exc.value.status_code == 404

    db.execute.return_value = _result((uuid.uuid4(),))
    out = await cq.wp_id_by_code(
        project_id=project_id, wp_code="D2", db=db, current_user=_make_user(role="manager")
    )
    assert out["wp_code"] == "D2" and out["project_id"] == project_id
    sql_text = str(db.execute.call_args[0][0])
    assert "project_id" in sql_text.lower() or ":pid" in sql_text, (
        "wp-id-by-code 的 SQL 必须按 project_id 过滤（防跨项目 wp_code 撞车）"
    )
