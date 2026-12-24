"""部分范围差额归属：真实 SQLite 全表 + 生产重新汇总 / 来源明细 / 后台按公式刷新（spec consol-note-d1-refresh-integrity R6.1）。

夹具世界见 ``test_consol_note_subtree_reaggregate``：
  G:consol ─ G:consol_elim / G:parent（无单体项目）/ A:consol / B:subsidiary
  A:consol ─ A:consol_elim / A:parent（A本部）/ A1:subsidiary
五-1-1 银行存款期末 = TB('1002')；A 合并承载 IA-1（贷 1002 100，没登记参与企业）。
本文件在 G 合并再放两笔：GE-1（A1↔B，贷 30）、GE-2（A↔B，贷 20）。全集团口径 G 差额 = −50。
"""
from __future__ import annotations

from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_note_mapping_models import ConsolNoteMappingRule
from app.models.consol_push_models import ConsolNoteFormula
from app.services import consol_note_formula_service as formula_service
from app.services import consol_note_scope_elimination as scope_module
from app.services import consol_note_subtree_reaggregate as reaggregate_module
from app.services.consol_note_subtree_reaggregate import reaggregate_subtree
from tests.services.test_consol_note_source_trace import allow, cell, trace
from tests.services.test_consol_note_subtree_reaggregate import _UNBOUND, _YEAR, _SECTION, _entry, _rec, _rows, _setup

pytest_plugins = ['tests.services.test_consol_note_subtree_reaggregate']
D = Decimal
A1_B = ['A1:subsidiary', 'B:subsidiary']


async def _world(db, user, group, *extra):
    await _setup(db, user, group)
    await allow(db, user, *group.values())
    for no, credit, parties in (('GE-1', '30', ['A1', 'B']), ('GE-2', '20', ['A', 'B']), *extra):
        entry = _entry(group['G'], no, credit)
        entry.related_company_codes = parties
        db.add(entry)
    await db.flush()


async def _scope(db, option):
    for rule in (await db.scalars(sa.select(ConsolNoteMappingRule))).all():
        rule.agg_options = None if option is None else {
            'scope': option if isinstance(option, dict) else {'kind': 'picked', 'node_keys': option},
            'floating_mode': 'flatten'}
    await db.flush()


async def _run(db, group, sections=(_SECTION,)):
    return await reaggregate_subtree(db, group['G'].id, _YEAR, section_ids=list(sections))


async def _bank(db, group, key, section=_SECTION):
    return _rows(await _rec(db, group, key, section))['银行存款'][0]


@pytest.mark.asyncio
@pytest.mark.parametrize('option', [None, {'kind': 'all'}, ['A:parent', 'A1:subsidiary', 'B:subsidiary']],
                         ids=['no-scope', 'all', 'picked-all'])
async def test_full_range_is_unchanged_and_never_judges(db, user, group, monkeypatch, option):
    def forbidden(*_a, **_k):
        raise AssertionError('全范围章节不得逐笔判定参与企业')
    monkeypatch.setattr(scope_module, 'participant_verdicts', forbidden)
    await _world(db, user, group)
    await _scope(db, option)
    result = await _run(db, group)
    assert result['status'] == 'persisted', result
    assert result['scope_eliminations'] == []
    for key, value in (('G:consol_elim', D('-50')), ('A:consol_elim', D('-100'))):
        record = await _rec(db, group, key)
        assert await _bank(db, group, key) == value
        assert record.data['_last_write_source'] == 'formula' and '_scope_elimination' not in record.data


@pytest.mark.asyncio
async def test_partial_scope_counts_only_in_scope_entries_and_reports_the_rest(db, user, group):
    await _world(db, user, group)
    await _scope(db, A1_B)
    result = await _run(db, group)
    assert result['status'] == 'persisted', result
    g_elim = await _rec(db, group, 'G:consol_elim')
    assert await _bank(db, group, 'G:consol_elim') == D('-30')           # GE-2（A 未入选）不计入
    assert await _bank(db, group, 'A:consol_elim') == D('-100')          # IA-1 归属不明 ⇒ 保留全集团口径
    assert await _bank(db, group, 'G:consol') == D('1870.00')            # A1 2000 − 100 − 30
    # M1：改由重新汇总持有；快照存全集团口径
    assert g_elim.data['_last_write_source'] == 'subtree_aggregate' and g_elim.source_mode == 'subtree_aggregate'
    assert [c['value'] for c in g_elim.last_formula_value['cells']] == ['-50.00']
    assert g_elim.data['_scope_elimination']['mode'] == 'participant'
    # 来源明细：差额户只列计入分录，贡献合计 = 格值，格本身不报「贡献不一致」；有待复核提示 ⇒ 读出时标待复核
    bank = cell(await trace(db, user, group))
    elim = next(c for c in bank['children'] if c['node_key'] == 'G:consol_elim')
    assert [e['entry_no'] for e in elim['entries']] == ['GE-1']
    assert elim['computed_value'] == elim['value'] == '-30.00' and '参与方口径' in elim['reason']
    saved = next(c for c in g_elim.data['_source_trace']['cells'] if (c['row'], c['col']) == (1, 1))
    assert not saved.get('incomplete') and elim['incomplete']
    root = await _rec(db, group, 'G:consol')
    issues = {i['node_key']: i for i in root.data['_source_trace']['issues']}
    assert issues['G:consol_elim']['code'] == 'scope_pending_review' and 'GE-2' in issues['G:consol_elim']['reason']
    # A 合并承载的差额在 G 只写笔数，不写分录号
    assert issues['A:consol_elim']['code'] == 'scope_unclear_fallback' and 'IA-1' not in issues['A:consol_elim']['reason']
    report = {item['node_key']: item for item in result['scope_eliminations']}
    assert report['G:consol_elim']['needs_review'] and report['A:consol_elim']['verdicts'] == []
    assert [item['needs_review'] for item in result['scope_eliminations']] == [True, True]


@pytest.mark.asyncio
async def test_scope_with_every_entry_out_of_range_gives_zero(db, user, group):
    await _world(db, user, group)
    await _scope(db, ['B:subsidiary'])
    result = await _run(db, group)
    assert result['status'] == 'persisted', result
    assert await _bank(db, group, 'G:consol_elim') == D('0.00')
    note = (await _rec(db, group, 'G:consol_elim')).data['_scope_elimination']
    assert [v['status'] for v in note['verdicts']] == ['excluded', 'excluded']


@pytest.mark.asyncio
async def test_one_party_entry_keeps_full_group_and_says_why(db, user, group):
    await _world(db, user, group, ('GE-3', '5', ['B']))
    await _scope(db, A1_B)
    result = await _run(db, group)
    assert await _bank(db, group, 'G:consol_elim') == D('-55')
    item = next(i for i in result['scope_eliminations'] if i['node_key'] == 'G:consol_elim')
    assert item['mode'] == 'fallback' and '只登记了一家参与企业' in item['text']


@pytest.mark.asyncio
@pytest.mark.parametrize('order', [(_SECTION, _UNBOUND), (_UNBOUND, _SECTION)], ids=['scoped-first', 'full-first'])
async def test_partial_and_full_sections_in_one_run_do_not_share_values(db, user, group, order):
    """同一轮：五-1-1 部分范围、五-1-2 没有表级范围；两种顺序下各得各的差额（正式度量与快照缓存不被改）。"""
    await _world(db, user, group)
    db.add(ConsolNoteFormula(template_type='soe', section_id=_UNBOUND, row_index=0, col_index=1,
                             formula="TB('1002','期末余额')", source='manual'))
    await _scope(db, A1_B)
    await _run(db, group, order)
    assert await _bank(db, group, 'G:consol_elim') == D('-30')
    full = (await _rec(db, group, 'G:consol_elim', _UNBOUND)).data['rows'][0][1]
    assert D(full) == D('-50') and '_scope_elimination' not in (await _rec(db, group, 'G:consol_elim', _UNBOUND)).data


@pytest.mark.asyncio
async def test_m1_background_refresh_keeps_partial_elim_and_only_marks_stale(db, user, group):
    await _world(db, user, group)
    await _scope(db, A1_B)
    await _run(db, group)
    before = (await _rec(db, group, 'G:consol_elim')).data['rows']
    same = await formula_service.fill_note_sections(db, group['G'].id, _YEAR, [_SECTION], node_key='G:consol_elim',
                                                    template_type='soe', preserve_pulled=True)
    assert same['results'][0]['status'] == 'kept_pulled' and same['results'][0]['stale_marked'] is False
    db.add(_entry(group['G'], 'GE-4', '7'))           # 全集团口径变了（−57）
    await db.flush()
    changed = await formula_service.fill_note_sections(db, group['G'].id, _YEAR, [_SECTION], node_key='G:consol_elim',
                                                       template_type='soe', preserve_pulled=True)
    record = await _rec(db, group, 'G:consol_elim')
    assert changed['results'][0]['stale_marked'] is True and record.is_stale is True
    assert record.data['rows'] == before                # 不改回全集团数，只标待更新


@pytest.mark.asyncio
async def test_whole_sub_group_picked_counts_its_elim_without_parties(db, user, group):
    """A 子树（A本部 + A1）全部入选：A 的差额整户计入，IA-1 没登记参与企业也不报、来源仍是公式。"""
    await _world(db, user, group)
    await _scope(db, ['A:parent', 'A1:subsidiary'])
    result = await _run(db, group)
    a_elim = await _rec(db, group, 'A:consol_elim')
    assert await _bank(db, group, 'A:consol_elim') == D('-100')
    assert a_elim.data['_last_write_source'] == 'formula' and a_elim.data['_scope_elimination']['mode'] == 'host_covered'
    assert await _bank(db, group, 'G:consol_elim') == D('0.00')   # GE-1 / GE-2 都牵涉未入选的 B
    assert [i['node_key'] for i in result['scope_eliminations'] if i['needs_review']] == ['G:consol_elim']


@pytest.mark.asyncio
async def test_entries_changed_during_run_fall_back_and_say_so(db, user, group, monkeypatch):
    await _world(db, user, group)
    await _scope(db, A1_B)
    original = scope_module.load_tree_entries

    async def drop_one(*args, **kwargs):
        return [e for e in await original(*args, **kwargs) if e.entry_no != 'GE-2']
    monkeypatch.setattr(scope_module, 'load_tree_entries', drop_one)
    result = await _run(db, group)
    assert await _bank(db, group, 'G:consol_elim') == D('-50')
    item = next(i for i in result['scope_eliminations'] if i['node_key'] == 'G:consol_elim')
    assert item['mode'] == 'fallback' and '对不上' in item['text']
    root_issue = next(i for i in (await _rec(db, group, 'G:consol')).data['_source_trace']['issues']
                      if i['node_key'] == 'G:consol_elim')
    assert root_issue['code'] == 'scope_fallback'


@pytest.mark.asyncio
async def test_locked_elim_and_rolled_back_section_are_not_reported(db, user, group, monkeypatch):
    await _world(db, user, group)
    await _scope(db, A1_B)
    db.add(ConsolNoteData(project_id=group['G'].id, year=_YEAR, section_id=_SECTION, node_key='G:consol_elim',
                          cell_state='locked', data={'rows': [['银行存款', '-1.00', '']]}))
    await db.flush()
    result = await _run(db, group)
    assert [i['node_key'] for i in result['scope_eliminations']] == ['A:consol_elim']   # 整节锁定没写入，不报

    def broken(*_a, **_k):
        raise RuntimeError('汇总写入失败')
    monkeypatch.setattr(reaggregate_module, 'build_scoped_rows', broken)
    failed = await _run(db, group)
    assert failed['failures'] and failed['scope_eliminations'] == []                 # 章节回滚：已登记的一并丢掉


@pytest.mark.asyncio
async def test_back_to_full_range_restores_formula_source_and_drops_scope_evidence(db, user, group):
    await _world(db, user, group)
    await _scope(db, A1_B)
    await _run(db, group)
    await _scope(db, None)
    await _run(db, group)
    record = await _rec(db, group, 'G:consol_elim')
    assert await _bank(db, group, 'G:consol_elim') == D('-50')
    assert record.data['_last_write_source'] == 'formula' and '_scope_elimination' not in record.data


@pytest.mark.asyncio
async def test_scope_evidence_is_a_server_sidecar(db, user, group):
    """判定证据含分录号与参与企业：普通读取不返回，手工保存不能伪造或删掉。"""
    from app.services.consol_node_scope import resolve_node_scope, save_scoped_note_record
    from app.services.consol_note_trace_access import public_content
    await _world(db, user, group)
    await _scope(db, A1_B)
    await _run(db, group)
    record = await _rec(db, group, 'G:consol_elim')
    original = record.data['_scope_elimination']
    assert '_scope_elimination' not in public_content(record.data)
    scope = await resolve_node_scope(db, group['G'].id, _YEAR, 'G:consol_elim', _SECTION)
    await save_scoped_note_record(db, scope, {'rows': [['银行存款', '1', '']], '_scope_elimination': {'forged': 1}},
                                  preserve_source_sidecars=True)
    assert (await _rec(db, group, 'G:consol_elim')).data['_scope_elimination'] == original


@pytest.mark.asyncio
async def test_incomplete_parent_keeps_scope_notice(db, user, group, monkeypatch):
    """上级汇总有未安放的数被标「未完成」时，本次部分范围差额的待复核提示不能被冲掉（R2 实测发现）。"""
    await _world(db, user, group)
    await _scope(db, A1_B)
    original = reaggregate_module.apply_detail_refresh

    async def extra(*args, **kwargs):
        result = await original(*args, **kwargs)
        if kwargs['node_key'] == 'A1:subsidiary':
            record = await _rec(db, group, 'A1:subsidiary')
            record.data = {**record.data, 'rows': [*record.data['rows'], ['模板外明细', '12.00', '']]}
        return result
    monkeypatch.setattr(reaggregate_module, 'apply_detail_refresh', extra)
    await _run(db, group)
    a_consol = await _rec(db, group, 'A:consol')
    codes = [i['code'] for i in a_consol.data['_source_trace']['issues']]
    assert a_consol.is_stale and codes[0] == 'source_incomplete' and 'scope_unclear_fallback' in codes
