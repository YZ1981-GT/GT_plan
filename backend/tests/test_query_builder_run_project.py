"""构建器运行记录的项目归属：显式项目 / 作用域唯一项目才记，跨项目为空。"""

from uuid import uuid4

from app.routers.query_builder import _single_project
from app.services.custom_query.builder_scope import BuilderScope


def test_requested_project_wins():
    pid = uuid4()
    assert _single_project(BuilderScope(project_ids=frozenset({pid}), requested_project_id=pid)) == pid


def test_single_project_in_scope_is_recorded():
    pid = uuid4()
    assert _single_project(BuilderScope(project_ids=frozenset({pid}))) == pid


def test_multi_or_all_projects_stay_empty():
    assert _single_project(BuilderScope(project_ids=frozenset({uuid4(), uuid4()}))) is None
    assert _single_project(BuilderScope(project_ids=None)) is None
    assert _single_project(BuilderScope(project_ids=frozenset())) is None
