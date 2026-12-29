"""子企业单体附注保存 → 合并附注只标该企业叶子及其上级汇总节点（2026-12-29 合并链路核查断点 3）。

原先整章全部节点都标待更新（兄弟子企业、差额户都被标），多层集团下汇总户遇到「下级已存来源过期」会整节点不汇总；
前 N 名表不建映射绑定，原先根本不标。
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_note_mapping_models import ConsolNoteMappingBinding
from app.services.consol_note_value_change_service import affected_node_keys, on_note_section_saved
from tests.services.test_consol_note_subtree_reaggregate import db, factory, group, user  # noqa: F401

_YEAR = 2025
_SECTION = "五-1-1"
_NODES = ("G:consol", "G:consol_elim", "A:consol", "A:consol_elim", "A:parent", "A1:subsidiary", "B:subsidiary")


def _n(key: str, kind: str, pid=None, children=()):
    return SimpleNamespace(node_key=key, kind=kind, project_id=pid, children=list(children))


def test_affected_node_keys_is_leaf_plus_ancestors():
    a1, b, a = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    root = _n("G:consol", "aggregate", children=[
        _n("G:consol_elim", "elim"),
        _n("A:consol", "aggregate", children=[
            _n("A:consol_elim", "elim"), _n("A:parent", "data", a), _n("A1:subsidiary", "data", a1)]),
        _n("B:subsidiary", "data", b),
    ])
    assert affected_node_keys(root, a1) == {"G:consol", "A:consol", "A1:subsidiary"}
    assert affected_node_keys(root, b, "B:subsidiary") == {"G:consol", "B:subsidiary"}
    # 绑定记录的叶子优先：同一项目只认绑定那个叶子
    assert affected_node_keys(root, a, "A:parent") == {"G:consol", "A:consol", "A:parent"}
    assert affected_node_keys(root, uuid.uuid4()) is None, "树里没有该企业 ⇒ None（调用方整章标记）"
    assert affected_node_keys(root, b, "X:gone") is None


async def _seed_rows(db, group) -> None:
    db.add_all([ConsolNoteData(project_id=group["G"].id, year=_YEAR, section_id=_SECTION, node_key=key, data={})
                for key in (*_NODES, None)])
    await db.flush()


async def _stale(db, group) -> set[str | None]:
    rows = (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == group["G"].id, ConsolNoteData.section_id == _SECTION,
    ).execution_options(populate_existing=True))).scalars().all()
    return {r.node_key for r in rows if r.is_stale}


@pytest.mark.asyncio
async def test_bound_entity_marks_only_its_lineage(db, group):  # noqa: F811
    await _seed_rows(db, group)
    db.add(ConsolNoteMappingBinding(
        id=uuid.uuid4(), project_id=group["G"].id, section_id=_SECTION, entity_node_key="A1:subsidiary",
        entity_project_id=group["A1"].id, rule_id=uuid.uuid4(), bound_source_hash="a" * 64, status="confirmed",
    ))
    await db.flush()
    result = await on_note_section_saved(db, entity_project_id=group["A1"].id, section_id=_SECTION, year=_YEAR)
    assert result["affected_projects"][0]["entity_node_key"] == "A1:subsidiary"
    assert await _stale(db, group) == {"G:consol", "A:consol", "A1:subsidiary", None}, \
        "兄弟子企业 B、A 本部、两个差额户都不标"


@pytest.mark.asyncio
async def test_unbound_topn_section_is_marked_when_caller_allows(db, group):  # noqa: F811
    await _seed_rows(db, group)
    assert await on_note_section_saved(db, entity_project_id=group["B"].id, section_id=_SECTION, year=_YEAR,
                                       consol_project_ids=[group["G"].id]) is None, "默认仍要求有绑定"
    assert await _stale(db, group) == set()
    trees: dict = {}
    result = await on_note_section_saved(db, entity_project_id=group["B"].id, section_id=_SECTION, year=_YEAR,
                                         consol_project_ids=[group["G"].id], allow_unbound=True, trees=trees)
    assert result["affected_projects"][0]["entity_node_key"] is None
    assert await _stale(db, group) == {"G:consol", "B:subsidiary", None}
    assert group["G"].id in trees, "企业树按合并项目缓存，同一保存事件多章节只读一次"


@pytest.mark.asyncio
async def test_readiness_lists_leaves_that_count_as_zero(db, group):  # noqa: F811
    """合并取数按 0 计入的数据节点（没有单体项目 / 没有本年度试算表）在就绪度里点名（原先无任何提示）。"""
    from app.services.consol_readiness_service import _zero_leaves
    from app.services.consol_tree_service import build_tree
    from tests.services.test_consol_note_subtree_reaggregate import _tb

    db.add(_tb(group["A"], "100"))   # 只有 A 本部有试算表；A1、B 没有；集团本部（G:parent）没有单体项目
    await db.flush()
    zero = {z["node_key"]: z["reason"] for z in await _zero_leaves(db, await build_tree(db, group["G"].id), _YEAR)}
    assert zero == {"G:parent": "本年度没有单体项目", "A1:subsidiary": "本年度没有试算表",
                    "B:subsidiary": "本年度没有试算表"}
