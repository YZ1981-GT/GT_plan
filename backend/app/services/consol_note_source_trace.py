"""只读穿透已存来源快照，逐来源项目鉴权并向祖先传播受限状态。"""
from uuid import UUID

import sqlalchemy as sa

from app.models.consol_note_data_models import ConsolNoteData
from app.services.consol_note_reaggregate_rows import row_cells
from app.services.consol_note_table_totals import to_decimal
from app.services.consol_note_trace_access import SourceAccess
from app.services.consol_tree_service import iter_nodes


async def source_trace(db, user, scope):
    access = SourceAccess(db, user, scope.project_id)
    nodes = {node.node_key: node for node in iter_nodes(scope.tree)}
    records = (await db.execute(sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == scope.project_id, ConsolNoteData.year == scope.year,
        ConsolNoteData.section_id == scope.section_id,
    ))).scalars().all()
    by_key = {record.node_key: record for record in records}
    if scope.tree.node_key not in by_key and None in by_key:
        by_key[scope.tree.node_key] = by_key[None]

    async def visit(node, row, col, expected=None, path=frozenset()):
        identity = (node.node_key, row, col)
        base = {'node_key': node.node_key, 'row': row, 'col': col,
                'label': node.display_name or node.company_name, 'children': []}
        if not await access.node_allowed(node):
            return {'label': base['label'], 'restricted': True, 'reason': '来源项目无只读权限'}
        if identity in path:
            return {**base, 'incomplete': True, 'reason': '来源快照存在循环引用'}
        record = by_key.get(node.node_key)
        if record is None:
            return {**base, 'incomplete': True, 'reason': '来源表尚未生成'}
        data = record.data or {}
        trace = data.get('_source_trace') or {}
        if trace.get('version') != 1:
            restricted = any([not await access.node_allowed(n) for n in iter_nodes(node)])
            return {**base, 'incomplete': True, 'restricted': restricted,
                    'reason': '来源受限或快照版本不可用，请重新汇总'}
        saved = next((item for item in trace.get('cells', [])
                      if item.get('row') == row and item.get('col') == col), None)
        if saved is None:
            restricted = any([not await access.node_allowed(n) for n in iter_nodes(node)])
            return {**base, 'incomplete': True, 'restricted': restricted,
                    'reason': '来源受限或尚未记录可核对的来源快照'}
        children = []
        for child in saved.get('children', []):
            target = next((n for n in node.children if n.node_key == child.get('node_key')), None)
            if target is None:
                children.append({'incomplete': True, 'reason': '来源节点已失效'})
            else:
                child_result = await visit(target, child['row'], child['col'], child.get('value'), path | {identity})
                target_record = by_key.get(target.node_key)
                current_snapshot = ((target_record.data or {}).get('_source_trace') or {}).get('computed_at') if target_record else None
                if not child_result.get('restricted') and child.get('snapshot_at') != current_snapshot:
                    child_result = {'node_key': target.node_key, 'incomplete': True,
                                    'reason': '直接下级来源批次已变化，请重新汇总本级'}
                children.append(child_result)
        for term in saved.get('terms', []):
            detail = await visit(node, term['row'], term['col'], path=path | {identity})
            children.append({**detail, 'coefficient': term['coefficient']})
        sources = []
        for item in saved.get('sources', []):
            source_node = nodes.get(item.get('entity_node_key'))
            if source_node is None or not await access.node_allowed(source_node):
                children.append({'restricted': True, 'reason': '来源项目无只读权限'})
            else:
                allowed_fields = ('entity_node_key', 'source_label', 'source_table_key', 'source_row_id',
                                  'source_group', 'source_occurrence', 'source_index', 'value', '_source_table_key',
                                  '_source_row_id', '_group')
                sources.append({key: item[key] for key in allowed_fields if key in item})
        entries = []
        for item in saved.get('entries', []):
            pid = UUID(item['project_id'])
            if pid != node.host_project_id or not await access.can_read(pid):
                children.append({'restricted': True, 'reason': '差额来源项目无只读权限'})
            else:
                entries.append(item)
        if any(child.get('restricted') for child in children):
            return {**base, 'restricted': True, 'incomplete': True, 'children': children,
                    'reason': '来源范围含受限项目，金额与单体详情已隐藏'}
        if not any(saved.get(key) for key in ('children', 'sources', 'entries', 'terms')):
            for descendant in iter_nodes(node):
                if not await access.node_allowed(descendant):
                    return {**base, 'restricted': True, 'incomplete': True,
                            'reason': '来源范围含受限项目，金额与单体详情已隐藏'}
        rows = data.get('rows') or []
        values = row_cells(rows[row]) if 0 <= row < len(rows) else []
        value = to_decimal(values[col]) if 0 <= col < len(values) else None
        stale = (value != to_decimal(saved.get('value')) or
                 saved.get('row_label') is not None and (not values or values[0] != saved['row_label']) or
                 expected is not None and value != to_decimal(expected))
        if stale:
            return {**base, 'incomplete': True, 'reason': '已存金额与来源快照已变化，请重新汇总'}
        base['label'] = f"{base['label']} / {saved.get('row_label', '')}"
        result = {**base, **{k: saved[k] for k in ('value', 'computed_value', 'manual_difference', 'reason') if k in saved},
                  'children': children, 'sources': sources, 'entries': entries,
                  'incomplete': bool(record.is_stale or trace.get('issues') or saved.get('incomplete') or saved.get('reason') == '本格未记录可核对的明细来源'
                                     or any(c.get('incomplete') for c in children))}
        return result

    root = scope.node or scope.tree
    restricted_scope = any([not await access.node_allowed(n) for n in iter_nodes(root)])
    record = by_key.get(root.node_key)
    trace = (record.data or {}).get('_source_trace') if record else None
    cells = [await visit(root, item['row'], item['col']) for item in (trace or {}).get('cells', [])]
    restricted = restricted_scope or any(cell.get('restricted') for cell in cells)
    return {'node_key': root.node_key, 'section_id': scope.section_id, 'cells': cells,
            'incomplete': bool(not trace or restricted or record.is_stale or any(c.get('incomplete') for c in cells)),
            'issues': ([{'code': 'restricted', 'reason': '来源范围含受限项目，需由有权人员复核'}] if restricted else
                       (trace or {}).get('issues') or ([] if trace else [{'code': 'trace_not_recorded', 'reason': '尚未记录格级来源，请重新汇总后复核'}]))}
