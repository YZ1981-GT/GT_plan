"""第12项只使用内存 SQLite，调用生产重汇总、来源读取与权限门禁。"""
import copy
import json

import pytest
from app.models.consol_note_data_models import ConsolNoteData
from app.models.base import UserRole
from app.models.core import ProjectUser
from app.services.consol_node_scope import resolve_node_scope, save_scoped_note_record
from app.services.consol_note_source_trace import source_trace
from app.services.consol_note_subtree_reaggregate import reaggregate_subtree
from tests.services.test_consol_note_subtree_reaggregate import (
    _setup, _rec, _YEAR, _SECTION,
)


pytest_plugins = ['tests.services.test_consol_note_subtree_reaggregate']


async def allow(db, user, *projects):
    user.role = UserRole.partner
    for project in projects:
        db.add(ProjectUser(project_id=project.id, user_id=user.id, role='auditor', permission_level='readonly'))
    await db.flush()


async def trace(db, user, group):
    scope = await resolve_node_scope(db, group['G'].id, _YEAR, 'G:consol', _SECTION)
    return await source_trace(db, user, scope)


def cell(result, row=1, col=1):
    return next(item for item in result['cells'] if (item['row'], item['col']) == (row, col))


@pytest.mark.asyncio
async def test_root_direct_children_leaf_rows_and_approved_entry(db, user, group):
    await _setup(db, user, group)
    await allow(db, user, *group.values())
    result = await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION], actor=user)
    assert result['status'] == 'persisted', result
    root = await trace(db, user, group)
    bank = cell(root)
    assert bank['value'] == '1001900.00'
    sub = next(c for c in bank['children'] if c['node_key'] == 'A:consol')
    assert sub['value'] == '1001900.00'
    elim = next(c for c in sub['children'] if c['node_key'] == 'A:consol_elim')
    assert elim['entries'][0]['entry_no'] == 'IA-1'
    assert elim['entries'][0]['contribution'] == '-100.00'
    leaf = next(c for c in sub['children'] if c['node_key'] == 'A:parent')
    assert sum(float(s['value']) for s in leaf['sources']) == 1000000
    assert leaf['sources'][0]['source_table_key']
    assert not root['incomplete']


@pytest.mark.asyncio
async def test_manual_difference_persists_and_snapshot_change_is_reported(db, user, group):
    await _setup(db, user, group)
    await allow(db, user, *group.values())
    db.add(ConsolNoteData(project_id=group['G'].id, year=_YEAR, section_id=_SECTION, node_key='G:consol',
        data={'rows': [['库存现金', '', ''], ['银行存款', '999', '']], 'manual_cells': [{'row': 1, 'col': 1}]}))
    await db.flush()
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    bank = cell(await trace(db, user, group))
    assert bank['value'] == '999' and bank['computed_value'] == '1001900.00'
    assert bank['manual_difference'] == '-1000901.00'
    record = await _rec(db, group, 'A:consol')
    data = copy.deepcopy(record.data)
    data['rows'][1][1] = '88'
    record.data = data
    await db.flush()
    root = await trace(db, user, group)
    assert root['incomplete']
    assert any('变化' in c.get('reason', '') for c in cell(root)['children'])


@pytest.mark.asyncio
async def test_restricted_leaf_hides_ancestors_and_raw_sources(db, user, group):
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    await allow(db, user, group['G'], group['A_consol'], group['A'], group['B'])
    result = await trace(db, user, group)
    bank = cell(result)
    assert bank['restricted'] and 'value' not in bank and 'computed_value' not in bank
    sub = next(c for c in bank['children'] if c.get('node_key') == 'A:consol')
    assert sub['restricted'] and 'value' not in sub
    restricted = next(c for c in sub['children'] if c.get('restricted'))
    assert set(restricted) == {'label', 'restricted', 'reason'}
    assert str(group['A1'].id) not in json.dumps(result)


@pytest.mark.asyncio
async def test_restricted_reaggregate_keeps_rows_marks_ancestors_and_reports_partial(db, user, group):
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    before = copy.deepcopy((await _rec(db, group, 'G:consol')).data['rows'])
    await allow(db, user, group['G'], group['A_consol'], group['A'], group['B'])
    result = await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION], actor=user)
    assert result['status'] == 'partial'
    assert result['results'][0]['incomplete']
    for key in ('A1:subsidiary', 'A:consol', 'G:consol'):
        assert (await _rec(db, group, key)).is_stale
    assert (await _rec(db, group, 'G:consol')).data['rows'] == before


@pytest.mark.asyncio
async def test_sanitized_save_preserves_server_snapshot_and_ignores_client_forgery(db, user, group):
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    record = await _rec(db, group, 'G:consol')
    original = copy.deepcopy(record.data['_source_trace'])
    scope = await resolve_node_scope(db, group['G'].id, _YEAR, 'G:consol', _SECTION)
    await save_scoped_note_record(db, scope, {'rows': [['手工', '1']], '_source_trace': {'forged': True}},
                                 preserve_source_sidecars=True)
    assert record.data['_source_trace'] == original


@pytest.mark.asyncio
@pytest.mark.parametrize('status', ['missing', 'stale', 'unreadable'])
async def test_source_failure_propagates_from_subtree_to_outside_ancestor(db, user, group, monkeypatch, status):
    from app.services import consol_note_reaggregate_prefetch as prefetch
    from app.services.consol_note_standalone_reader import SourceTable
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    before = copy.deepcopy((await _rec(db, group, 'G:consol')).data['rows'])
    original = prefetch.load_source_tables
    async def changed(*args, **kwargs):
        sources = await original(*args, **kwargs)
        sources[group['A1'].id] = SourceTable(status=status, reason=f'来源{status}')
        return sources
    monkeypatch.setattr(prefetch, 'load_source_tables', changed)
    result = await reaggregate_subtree(db, group['G'].id, _YEAR, node_key='A:consol', section_ids=[_SECTION])
    assert result['results'][0]['incomplete']
    assert (await _rec(db, group, 'A:consol')).is_stale
    assert (await _rec(db, group, 'G:consol')).is_stale
    assert (await _rec(db, group, 'G:consol')).data['rows'] == before


@pytest.mark.asyncio
async def test_unplaced_leaf_row_marks_all_ancestors(db, user, group, monkeypatch):
    from app.services import consol_note_subtree_reaggregate as module
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    original = module.apply_detail_refresh
    async def extra(*args, **kwargs):
        result = await original(*args, **kwargs)
        if kwargs['node_key'] == 'A1:subsidiary':
            record = await _rec(db, group, 'A1:subsidiary')
            data = copy.deepcopy(record.data)
            data['rows'].append(['模板外明细', '12.00', ''])
            record.data = data
        return result
    monkeypatch.setattr(module, 'apply_detail_refresh', extra)
    result = await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    assert result['status'] == 'partial' and result['results'][0]['incomplete']
    assert (await _rec(db, group, 'A:consol')).is_stale
    assert (await _rec(db, group, 'G:consol')).is_stale


@pytest.mark.asyncio
async def test_department_head_readonly_and_rls_restore(db, user, group, monkeypatch):
    from uuid import uuid4
    from app.models.core import Department, User
    from app.services import consol_note_trace_access as access_module
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    await allow(db, user, group['G'], group['A_consol'], group['A'], group['B'])
    dept = Department(id=uuid4(), name='测试部门', head_id=user.id)
    colleague = User(id=uuid4(), username='colleague', email='colleague@test.com', hashed_password='x',
                     role=UserRole.auditor, dept_id=dept.id)
    db.add_all([dept, colleague])
    group['A1'].created_by = colleague.id
    await db.flush()
    restored = []
    original = access_module.set_rls_context
    async def observe(db, pid):
        restored.append(pid)
        await original(db, pid)
    monkeypatch.setattr(access_module, 'set_rls_context', observe)
    result = await trace(db, user, group)
    assert not cell(result).get('restricted')
    assert restored and set(restored) == {group['G'].id}


@pytest.mark.asyncio
async def test_partial_scope_keeps_existing_audit_difference_ownership(db, user, group):
    import sqlalchemy as sa
    from app.models.consol_note_mapping_models import ConsolNoteMappingRule
    await _setup(db, user, group)
    await allow(db, user, *group.values())
    rules = (await db.scalars(sa.select(ConsolNoteMappingRule))).all()
    for rule in rules:
        rule.agg_options = {'scope': {'kind': 'picked', 'node_keys': ['A1:subsidiary']}, 'floating_mode': 'flatten'}
    await db.flush()
    result = await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    assert result['status'] == 'persisted', result
    bank = cell(await trace(db, user, group))
    assert bank['value'] == '1900.00'  # A1单体2000 + A正式差额-100；IA-1 归属不明 ⇒ (a) 保留全集团口径
    sub = next(c for c in bank['children'] if c['node_key'] == 'A:consol')
    elim = next(c for c in sub['children'] if c['node_key'] == 'A:consol_elim')
    assert elim['entries'][0]['entry_no'] == 'IA-1'
    # 新口径（spec consol-note-d1-refresh-integrity R6.1）：无参与企业 ⇒ 归属不明 ⇒ 回退提示，
    # 不再写「未按部分企业范围拆分」
    assert '归属不明' in elim['reason']
    assert '未按部分企业范围拆分' not in elim['reason']


@pytest.mark.asyncio
async def test_source_endpoint_and_data_response_use_real_readonly_gate(db, user, group):
    from app.routers.consol_note_sections import get_note_data, get_source_trace
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    await allow(db, user, group['G'])
    response = await get_note_data(group['G'].id, _YEAR, _SECTION, node_key='G:consol', db=db, user=user)
    assert '_source_trace' not in response['content']
    assert '_subtree_provenance' not in response['content']
    result = await get_source_trace(group['G'].id, _YEAR, _SECTION, node_key='G:consol', db=db, user=user)
    assert result['incomplete']
    assert cell(result)['restricted']
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        await get_note_data(group['G'].id, _YEAR, _SECTION, node_key='A:consol', db=db, user=user)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_no_approved_entry_proof_is_reported_for_nonlinear_formula(db, user, group):
    import sqlalchemy as sa
    from app.models.consol_push_models import ConsolNoteFormula
    await _setup(db, user, group)
    formula = (await db.scalars(sa.select(ConsolNoteFormula).where(ConsolNoteFormula.source == 'manual'))).one()
    formula.formula = "TB('1002') * TB('1002')"
    await db.flush()
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    record = await _rec(db, group, 'A:consol_elim')
    item = next(c for c in record.data['_source_trace']['cells'] if (c['row'], c['col']) == (1, 1))
    assert '不能展开' in item['reason']
    assert item['computed_value'] is None


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['flatten', 'by_column'])
async def test_mixed_fixed_and_floating_trace_reconciles_380(db, user, mode):
    import sqlalchemy as sa
    from app.models.consol_note_mapping_models import ConsolNoteMappingRule
    from tests.services.test_consol_note_agg_apply_integration import _setup_unit_world, UNIT_SECTION as sid, _test_uscc
    code = _test_uscc('91310000MA1K3Q2X1')
    world = await _setup_unit_world(db, codes=(code, code))
    rule = (await db.scalars(sa.select(ConsolNoteMappingRule))).one()
    rule.agg_options = {'scope': {'kind': 'all'}, 'floating_mode': mode}
    if mode == 'by_column':
        rule.agg_options = {**rule.agg_options, 'merge_column': {'header': '关联方', 'index': 1}}
    await db.flush()
    user.role = UserRole.admin
    result = await reaggregate_subtree(db, world['g'].id, _YEAR, section_ids=[sid])
    assert result['status'] == 'persisted', result
    scope = await resolve_node_scope(db, world['g'].id, _YEAR, 'G:consol', sid)
    response = await source_trace(db, user, scope)
    total = next(c for c in response['cells'] if c['col'] == 2 and c['row'] == len(response['cells']) // 2 - 1)
    assert total['value'] == '380.00'
    assert not response['incomplete'], response
    floated = [c for c in response['cells'] if c['col'] == 2 and c['row'] > 0 and c['row'] != total['row']]
    assert sorted(c['value'] for c in floated) == (['30.00', '50.00'] if mode == 'flatten' else ['80.00'])
    for item in floated:
        assert item['children'] and all(c['sources'] for c in item['children'])


@pytest.mark.asyncio
async def test_no_formula_manual_difference_explicitly_reports_unverified_source(db, user, group):
    from tests.services.test_consol_note_subtree_reaggregate import _UNBOUND
    await _setup(db, user, group)
    await allow(db, user, *group.values())
    db.add_all([
        ConsolNoteData(project_id=group['G'].id, year=_YEAR, section_id=_UNBOUND, node_key='B:subsidiary',
                       data={'rows': [['银行承兑汇票保证金', '88', '']]}),
        ConsolNoteData(project_id=group['G'].id, year=_YEAR, section_id=_UNBOUND, node_key='G:consol_elim',
                       data={'rows': [['银行承兑汇票保证金', '-8', '']]}),
    ])
    await db.flush()
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_UNBOUND])
    scope = await resolve_node_scope(db, group['G'].id, _YEAR, 'G:consol', _UNBOUND)
    result = await source_trace(db, user, scope)
    assert result['incomplete']
    assert any('快照' in c.get('reason', '') for item in result['cells'] for c in item['children'])


@pytest.mark.asyncio
async def test_new_source_endpoint_asgi_has_root_readonly_and_no_commit(factory, db, user, group):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.database import get_db
    from app.deps import get_current_user
    from app.routers.consol_note_sections import router
    await _setup(db, user, group)
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    await allow(db, user, group['G'])
    await db.commit()
    app = FastAPI()
    app.include_router(router)
    async def isolated_db():
        async with factory() as session:
            yield session
    app.dependency_overrides[get_db] = isolated_db
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.get(f'/api/consol-note-sections/source-trace/{group["G"].id}/2025/{_SECTION}',
                                    params={'node_key': 'G:consol'})
        assert response.status_code == 200, response.text
        assert response.json()['incomplete']
        bad = await client.get(f'/api/consol-note-sections/source-trace/{group["G"].id}/2025/{_SECTION}',
                               params={'node_key': 'other:consol'})
        assert bad.status_code == 404


@pytest.mark.asyncio
async def test_same_amount_new_child_batch_does_not_reuse_old_parent_evidence(db, user, group):
    await _setup(db, user, group)
    await allow(db, user, *group.values())
    await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=[_SECTION])
    await reaggregate_subtree(db, group['G'].id, _YEAR, node_key='A:consol', section_ids=[_SECTION])
    result = await trace(db, user, group)
    assert result['incomplete']
    assert any('批次已变化' in c.get('reason', '') for c in cell(result)['children'])


def test_detail_snapshot_uses_final_mapping_after_placeholder_drop_and_float_insert():
    from types import SimpleNamespace
    from app.services.consol_note_trace_snapshot import detail_snapshot
    built = SimpleNamespace(kept_index={0: 0, 2: 1, 3: 2, 4: 3}, total_plans={})
    template = [{'target_row_id': 'fixed', 'canonical_name': '固定'},
                {'target_row_id': 'placeholder', 'canonical_name': '……'},
                {'target_row_id': 'same', 'canonical_name': '专项'},
                {'target_row_id': 'total', 'canonical_name': '合计'}]
    prov = [{'entity_node_key': 'A', 'entity_project_id': 'pid', 'contributions': [
        {'source_label': '专项', 'target_row_id': 'same', 'amounts': {'1': '9'}}]}]
    region = [{'cells': ['专项', '3'], '_agg_provenance': {'entity': 'B', 'amounts': {'1': '3'}}}]
    result = detail_snapshot([['固定', '1'], ['专项', '9'], ['专项', '3'], ['合计', '13']],
                             prov, region, 2, [], built, template, [])
    assert result['cells'][1]['sources'][0]['value'] == '9'
    assert result['cells'][2]['sources'][0]['value'] == '3'
