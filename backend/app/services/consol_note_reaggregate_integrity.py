"""重汇总来源权限、未完成传播与差额证据。"""
import copy
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa

from app.models.consol_note_data_models import ConsolNoteData
from app.services.consol_note_elim_totals import ISSUE_CODE as ELIM_ISSUE_CODE
from app.services.consol_note_protection import section_locked
from app.services.consol_note_scope_elimination import ISSUE_CODES, MODE_PARTICIPANT, remember_note
from app.services.consol_note_stale_state import ConsolNoteStaleSource, mark_stale
from app.services.consol_note_trace_snapshot import snapshot
from app.services.consol_tree_service import iter_nodes

ZERO = Decimal("0")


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
        if not annotate or section_locked(record):
            continue    # 整节锁定的章节不覆盖 data（locked = 不写是平台铁律），只标待更新
        data = copy.deepcopy(record.data or {})
        trace = data.setdefault('_source_trace', {'version': 1, 'cells': []})
        # 部分范围差额的待复核提示、差额待分配到明细的提示是本次写入的结论，标「未完成」时不能把它们冲掉
        scoped = [item for item in trace.get('issues') or [] if item.get('code') in ISSUE_CODES | {ELIM_ISSUE_CODE}]
        trace['issues'] = [{'code': 'source_incomplete', 'reason': reason}, *scoped]
        record.data = data


async def elimination_snapshot(run, sid, node, record, kept, note=None):
    """差额户写入后的格级来源证据。

    ``note`` 为 None（全范围）时与改动前相同；非 None 时（部分范围，见 ``consol_note_scope_elimination``）：
    按参与方口径重算的差额户穿透不列未计入的分录（贡献合计 = 格值），每格说明写口径，需复核时写提示，
    ``data['_scope_elimination']`` 存判定证据；上级汇总户只被部分选中时按 M1 改由重新汇总持有。
    """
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
        lines, total = drill['lines'], drill['total']
        if note is not None and note.mode == MODE_PARTICIPANT:   # 其余模式格值就是全集团口径，穿透不变
            excluded = note.excluded_ids()
            lines = [line for line in lines if UUID(line['entry_id']) not in excluded]
            total = _scoped_total(drill, lines)
        for line in lines:
            entries.append({**line, 'project_id': project_by_id[line['entry_id']]})
        links[(formula.row_index, formula.col_index)] = {
            'entries': entries,
            'computed_value': total,
            'incomplete': not drill['decomposable'],
            'reason': _reason(run, note, drill['note']),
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
    if note is None:
        data.pop('_scope_elimination', None)   # 改回全范围后不留上一次部分范围的证据
    else:
        if (issue := note.issue()) is not None:
            trace['issues'].append(issue)
        data['_scope_elimination'] = note.summary()
        if note.held_by_reaggregate:
            _hold_by_reaggregate(record, data, note)
    data['_source_trace'] = trace
    record.data = data
    record.source_digest = source_digest(data)
    if note is not None:
        remember_note(run, note)


def _reason(run, note, drill_note):
    if note is not None:
        return drill_note or note.cell_reason()
    return drill_note or ('已按正式差额节点全口径取已审批分录，未按部分企业范围拆分' if run.scope_keys is not None
                          else '已按正式差额节点取已审批分录')


def _scoped_total(drill, lines):
    """计入分录的贡献合计；公式不能展开到科目时不给合计（与 ``entry_drill_rows`` 同口径）。"""
    if not drill['decomposable']:
        return None
    return str(sum((Decimal(line['contribution']) for line in lines), ZERO))


def _hold_by_reaggregate(record, data, note):
    """M1（C1_PLAN §5）：部分范围差额户改由重新汇总持有。

    写入来源改 ``subtree_aggregate``（在 ``PULLED_SOURCES`` 里）⇒ 后台按公式刷新只比对快照、
    不再自动改回全集团数；``last_formula_value`` 存全集团口径快照，上游变化时只标待更新。
    """
    from datetime import datetime, timezone

    from app.services.consol_note_formula_service import formula_snapshot
    from app.services.consol_note_protection import parse_locked_cells, parse_manual_cells
    from app.services.consol_note_source_projection import (
        compute_source_mode, source_digest as _digest, update_source_projection,
    )
    from app.services.consol_note_subtree_reaggregate import WRITE_SOURCE

    data['_last_write_source'] = WRITE_SOURCE
    record.last_formula_value = formula_snapshot(note.full_cells, datetime.now(timezone.utc))
    # 不传 previous_source：本差额户的全部公式格刚由本次重新汇总写入，前一个来源只是同一次写入的中间态。
    # 坏保护元数据在前面的 fill_by_formula 已拒写，这里解析失败就让本章节整体回滚。
    mode = compute_source_mode(WRITE_SOURCE, manual_cells=parse_manual_cells(data),
                               locked_cells=parse_locked_cells(record))
    update_source_projection(record, mode, digest=_digest(data))
