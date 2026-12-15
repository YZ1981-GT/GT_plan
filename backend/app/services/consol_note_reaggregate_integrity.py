"""重汇总来源权限、未完成传播与差额证据。"""
import copy

import sqlalchemy as sa

from app.models.consol_note_data_models import ConsolNoteData
from app.services.consol_note_stale_state import ConsolNoteStaleSource, mark_stale
from app.services.consol_note_trace_snapshot import snapshot
from app.services.consol_tree_service import iter_nodes


async def mark_incomplete(run, sid, node, reason, *, annotate=True):
    """保留旧行和证据，并把当前子树以外的祖先也标为待更新。"""
    parents = {child.node_key: parent for parent in iter_nodes(run.tree) for child in parent.children}
    keys = {node.node_key}
    parent = parents.get(node.node_key)
    while parent is not None:
        keys.add(parent.node_key)
        parent = parents.get(parent.node_key)
    records = (await run.db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == run.project_id, ConsolNoteData.year == run.year,
        ConsolNoteData.section_id == sid,
        sa.or_(ConsolNoteData.node_key.in_(keys), ConsolNoteData.node_key.is_(None)),
    ))).scalars().all()
    for record in records:
        mark_stale(record, ConsolNoteStaleSource.MAPPING_INCOMPLETE)
        if not annotate:
            continue
        data = copy.deepcopy(record.data or {})
        trace = data.setdefault('_source_trace', {'version': 1, 'cells': []})
        trace['issues'] = [{'code': 'source_incomplete', 'reason': reason}]
        record.data = data


async def elimination_snapshot(run, sid, node, record, kept):
    from app.services.consol_calc_basis import load_tree_entries, MEASURE_CONSOLIDATED
    from app.services.consol_note_formula_service import note_rows
    from app.services.consol_report_view_service import entry_drill_rows

    if not hasattr(run, 'trace_entries'):
        run.trace_entries = await load_tree_entries(run.db, run.tree, run.year)
    formulas = run.formulas[sid]
    rows = [*run.view.rows, *note_rows(formulas)]
    links = {}
    for formula, pseudo in zip(formulas, note_rows(formulas)):
        drill = entry_drill_rows(run.view.basis, run.trace_entries, rows, row_code=pseudo.row_code,
                                 measure=MEASURE_CONSOLIDATED, node_key=node.node_key)
        entries = []
        project_by_id = {str(entry.id): str(entry.project_id) for entry in run.trace_entries}
        for line in drill['lines']:
            entries.append({**line, 'project_id': project_by_id[line['entry_id']]})
        links[(formula.row_index, formula.col_index)] = {
            'entries': entries,
            'computed_value': drill['total'],
            'incomplete': not drill['decomposable'],
            'reason': drill['note'] or ('已按正式差额节点全口径取已审批分录，未按部分企业范围拆分' if run.scope_keys is not None
                                       else '已按正式差额节点取已审批分录'),
        }
    from app.services.consol_note_source_projection import source_digest
    data = copy.deepcopy(record.data)
    trace = snapshot(data.get('rows') or [], kept=kept, contributions=links)
    recorded = {(cell['row'], cell['col']) for cell in trace['cells']}
    for (row, col), evidence in links.items():
        if (row, col) not in recorded:
            trace['cells'].append({'row': row, 'col': col, 'value': None, **evidence})
    for cell in trace['cells']:
        total = cell.get('computed_value')
        if total is not None and not cell.get('manual_difference'):
            from app.services.consol_note_table_totals import to_decimal
            if to_decimal(total) != to_decimal(cell['value']):
                cell['reason'] = '本格与已审批分录贡献不一致，差额来源未核明'
                cell['incomplete'] = True
    data['_source_trace'] = trace
    record.data = data
    record.source_digest = source_digest(data)
