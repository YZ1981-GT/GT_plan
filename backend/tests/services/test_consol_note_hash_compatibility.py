"""合并附注 selector hash v1/v2 兼容与未绑定企业 stale 契约。"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest
import sqlalchemy as sa

from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_note_mapping_models import ConsolNoteMappingBinding
from app.models.report_models import DisclosureNote
from app.services.consol_note_detail_apply_service import apply_detail_refresh
from app.services.consol_note_detail_source_service import (
    compute_source_structure_hash,
    compute_source_structure_hash_v1,
)
from app.services.consol_note_detail_template_service import bind_template_version, create_template
from app.services.consol_note_mapping_rule_service import confirm_mapping
from app.services.note_template_type_resolver import (
    resolve_active_note_template_type,
    resolve_active_note_template_types,
)
from tests.services import test_consol_note_detail_apply as fixtures
from tests.services.test_consol_note_detail_apply import _SECTION, _YEAR, _seed_disclosure

# 复用真实 SQLite/ORM fixture，不在本文件复制表定义。
db = fixtures.db
user = fixtures.user
consol_project = fixtures.consol_project
child_projects = fixtures.child_projects


async def _template(db, user, consol_project):
    result = await create_template(
        db,
        template_type="soe",
        section_id=_SECTION,
        rows=[{"canonical_name": "职工薪酬"}, {"canonical_name": "合计", "row_type": "total"}],
        created_by=user.id,
    )
    version_id = UUID(result["latest_version"]["id"])
    await bind_template_version(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        template_version_id=version_id,
        bound_by=user.id,
    )
    return result["latest_version"]["rows"], version_id


@pytest.mark.asyncio
async def test_legacy_v1_binding_is_validated_then_upgraded_to_v2(
    db, user, consol_project, child_projects,
):
    source = [["工资", "100", "80"]]
    await _seed_disclosure(db, child_projects[0].id, source)
    rows, version_id = await _template(db, user, consol_project)
    old_hash = compute_source_structure_hash_v1(_SECTION, source)
    new_hash = compute_source_structure_hash(_SECTION, source)
    assert old_hash != new_hash
    await confirm_mapping(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        year=_YEAR,
        template_version_id=version_id,
        source_structure_hash=old_hash,
        mappings=[{"source_label": "工资", "target_row_id": rows[0]["target_row_id"], "mapping_action": "map"}],
        entity_node_keys=[{
            "node_key": "A:sub", "project_id": str(child_projects[0].id), "hash": old_hash,
        }],
        confirmed_by=user.id,
    )

    result = await apply_detail_refresh(
        db, project_id=consol_project.id, section_id=_SECTION, year=_YEAR,
    )
    binding = (await db.execute(sa.select(ConsolNoteMappingBinding))).scalar_one()
    assert result["status"] == "applied"
    assert binding.status == "confirmed"
    assert binding.bound_source_hash == new_hash


@pytest.mark.asyncio
async def test_unbound_usable_leaf_keeps_new_result_stale(
    db, user, consol_project, child_projects,
):
    source_a = [["工资", "100", "80"]]
    source_b = [["工资", "200", "160"]]
    await _seed_disclosure(db, child_projects[0].id, source_a)
    await _seed_disclosure(db, child_projects[1].id, source_b)
    rows, version_id = await _template(db, user, consol_project)
    current_hash = compute_source_structure_hash(_SECTION, source_a)
    await confirm_mapping(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        year=_YEAR,
        template_version_id=version_id,
        source_structure_hash=current_hash,
        mappings=[{"source_label": "工资", "target_row_id": rows[0]["target_row_id"], "mapping_action": "map"}],
        entity_node_keys=[{
            "node_key": "A:sub", "project_id": str(child_projects[0].id), "hash": current_hash,
        }],
        confirmed_by=user.id,
    )
    leaves = [
        SimpleNamespace(node_key="A:sub", project_id=child_projects[0].id, company_name="甲公司"),
        SimpleNamespace(node_key="B:sub", project_id=child_projects[1].id, company_name="乙公司"),
    ]

    result = await apply_detail_refresh(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        year=_YEAR,
        scope_leaves=leaves,
    )
    record = (await db.execute(sa.select(ConsolNoteData))).scalar_one()
    assert result["unbound_entities"] == [{"node_key": "B:sub", "company_name": "乙公司"}]
    assert record.is_stale is True
    assert record.stale_reason == "mapping_incomplete"


@pytest.mark.asyncio
async def test_existing_stale_binding_keeps_partial_result_stale(
    db, user, consol_project, child_projects,
):
    source = [["工资", "100", "80"]]
    for child in child_projects:
        await _seed_disclosure(db, child.id, source)
    rows, version_id = await _template(db, user, consol_project)
    current_hash = compute_source_structure_hash(_SECTION, source)
    await confirm_mapping(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        year=_YEAR,
        template_version_id=version_id,
        source_structure_hash=current_hash,
        mappings=[{"source_label": "工资", "target_row_id": rows[0]["target_row_id"], "mapping_action": "map"}],
        entity_node_keys=[
            {"node_key": f"{child.company_code}:sub", "project_id": str(child.id), "hash": current_hash}
            for child in child_projects
        ],
        confirmed_by=user.id,
    )
    bindings = (await db.execute(sa.select(ConsolNoteMappingBinding))).scalars().all()
    next(item for item in bindings if item.entity_node_key == "B:sub").status = "stale"
    await db.flush()

    result = await apply_detail_refresh(
        db, project_id=consol_project.id, section_id=_SECTION, year=_YEAR,
    )
    record = (await db.execute(sa.select(ConsolNoteData))).scalar_one()
    assert result["applied_entity_count"] == 1
    assert result["incomplete_entities"] == [{
        "node_key": "B:sub", "reason": "来源结构已变化，需重新确认映射",
    }]
    assert record.is_stale is True and record.stale_reason == "mapping_incomplete"


@pytest.mark.asyncio
async def test_unbound_missing_leaf_keeps_partial_result_stale(
    db, user, consol_project, child_projects,
):
    source = [["工资", "100", "80"]]
    await _seed_disclosure(db, child_projects[0].id, source)
    rows, version_id = await _template(db, user, consol_project)
    current_hash = compute_source_structure_hash(_SECTION, source)
    await confirm_mapping(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        year=_YEAR,
        template_version_id=version_id,
        source_structure_hash=current_hash,
        mappings=[{"source_label": "工资", "target_row_id": rows[0]["target_row_id"], "mapping_action": "map"}],
        entity_node_keys=[{
            "node_key": "A:sub", "project_id": str(child_projects[0].id), "hash": current_hash,
        }],
        confirmed_by=user.id,
    )
    leaves = [
        SimpleNamespace(node_key="A:sub", project_id=child_projects[0].id, company_name="甲公司"),
        SimpleNamespace(node_key="B:sub", project_id=child_projects[1].id, company_name="乙公司"),
    ]

    result = await apply_detail_refresh(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        year=_YEAR,
        scope_leaves=leaves,
    )
    record = (await db.execute(sa.select(ConsolNoteData))).scalar_one()
    assert result["unbound_entities"] == []
    assert result["incomplete_entities"][0]["node_key"] == "B:sub"
    assert "未生成" in result["incomplete_entities"][0]["reason"]
    assert record.is_stale is True and record.stale_reason == "mapping_incomplete"


@pytest.mark.asyncio
async def test_formula_push_only_materialized_table_flows_through_apply(
    db, user, consol_project, child_projects,
):
    source = [["工资", "100", "80"]]
    await _seed_disclosure(db, child_projects[0].id, source)
    note = (await db.execute(sa.select(DisclosureNote))).scalar_one()
    note.table_data = {**note.table_data, "_source": "workpaper"}
    note.last_sync_source = "formula_push"
    await db.flush()
    rows, version_id = await _template(db, user, consol_project)
    current_hash = compute_source_structure_hash(_SECTION, source)
    await confirm_mapping(
        db,
        project_id=consol_project.id,
        section_id=_SECTION,
        year=_YEAR,
        template_version_id=version_id,
        source_structure_hash=current_hash,
        mappings=[{"source_label": "工资", "target_row_id": rows[0]["target_row_id"], "mapping_action": "map"}],
        entity_node_keys=[{
            "node_key": "A:sub", "project_id": str(child_projects[0].id), "hash": current_hash,
        }],
        confirmed_by=user.id,
    )

    result = await apply_detail_refresh(
        db, project_id=consol_project.id, section_id=_SECTION, year=_YEAR,
    )
    record = (await db.execute(sa.select(ConsolNoteData))).scalar_one()
    assert result["status"] == "applied" and result["applied_entity_count"] == 1
    assert record.data["rows"][0][1:3] == ["100.00", "80.00"]
    assert record.is_stale is False


@pytest.mark.asyncio
async def test_template_type_resolver_reads_wizard_not_project_column(db, child_projects):
    child_projects[0].template_type = "soe"
    child_projects[0].wizard_state = {
        "steps": {"basic_info": {"data": {"template_type": "listed"}}},
    }
    child_projects[1].template_type = "listed"
    child_projects[1].wizard_state = {
        "basic_info": {"data": {"template_type": "soe"}},
    }
    await db.flush()

    resolved = await resolve_active_note_template_types(db, [item.id for item in child_projects])
    assert resolved == {child_projects[0].id: "listed", child_projects[1].id: "soe"}
    assert await resolve_active_note_template_type(db, child_projects[0].id) == "listed"

    child_projects[0].wizard_state = {
        "steps": {"basic_info": {"data": {"template_type": "custom", "custom_template_id": "missing"}}},
    }
    await db.flush()
    before = repr(child_projects[0].wizard_state)
    assert await resolve_active_note_template_type(db, child_projects[0].id) == "custom"
    assert repr(child_projects[0].wizard_state) == before
    assert child_projects[0] not in db.dirty
