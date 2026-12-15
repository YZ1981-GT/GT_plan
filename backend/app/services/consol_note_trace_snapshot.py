"""合并附注本次写入的格级证据，只使用本次已确定的行和计算结果。"""
from collections import Counter
from datetime import datetime, timezone

from decimal import Decimal
from app.services.consol_note_reaggregate_rows import row_cells
from app.services.consol_note_row_identity import note_row_key
from app.services.consol_note_table_totals import to_decimal


def snapshot(rows, *, kept=(), contributions=None, issues=(), plans=None):
    contributions = contributions or {}
    manual = {(item['row'], item['col']): item for item in kept}
    plans = plans or {}
    cells = []
    for r, row in enumerate(rows):
        values = row_cells(row)
        for c, raw in enumerate(values[1:], 1):
            value = to_decimal(raw)
            if value is None:
                continue
            item = {'row': r, 'col': c, 'row_label': values[0], 'value': str(value), **contributions.get((r, c), {})}
            protected = manual.get((r, c))
            if protected:
                computed = to_decimal(protected.get('computed_value', protected.get('formula_value')))
                if computed is not None:
                    item.update(computed_value=str(computed), manual_difference=str(value - computed))
            if r in plans:
                item.pop('children', None)
                item.pop('sources', None)
                item['terms'] = [{'row': term, 'col': c, 'coefficient': str(coef)}
                                 for term, coef in plans[r]
                                 if term < len(rows) and c < len(row_cells(rows[term]))
                                 and to_decimal(row_cells(rows[term])[c]) is not None]
            evidence = []
            if item.get('children'):
                evidence = [to_decimal(child.get('value')) for child in item['children']]
            elif item.get('sources'):
                evidence = [to_decimal(source.get('value')) for source in item['sources']]
            if evidence and all(number is not None for number in evidence):
                total = sum(evidence, Decimal(0))
                item.setdefault('computed_value', str(total))
                if not protected and total != value:
                    item.update(incomplete=True, reason='本格与已记录贡献不一致，来源待复核')
            if not any(item.get(key) for key in ('terms', 'sources', 'children', 'entries')) and not item.get('reason'):
                item['reason'] = '本格未记录可核对的明细来源'
            cells.append(item)
    return {'version': 1, 'cells': cells, 'issues': list(issues),
            'computed_at': datetime.now(timezone.utc).isoformat()}


def detail_snapshot(rows, provenance, region, start, kept, built, template_rows, issues):
    links = {}
    insertion = next((index for index, final in built.kept_index.items() if final == start), len(template_rows))
    targets = {str(row['target_row_id']): built.kept_index.get(
        index + len(region) if region and index >= insertion else index)
        for index, row in enumerate(template_rows)}
    for entity in provenance:
        for contribution in entity.get('contributions', []):
            r = targets.get(contribution['target_row_id'])
            if r is None:
                continue
            for col, value in contribution['amounts'].items():
                source = {k: v for k, v in contribution.items() if k.startswith('source_')}
                source.update(entity_node_key=entity['entity_node_key'],
                              entity_project_id=entity['entity_project_id'], value=value)
                links.setdefault((r, int(col)), {}).setdefault('sources', []).append(source)
    for i, row in enumerate(region, start):
        prov = row['_agg_provenance']
        members = prov.get('merged_from') or [prov]
        for member in members:
            for col, value in (member.get('amounts') or {}).items():
                source = {**member, 'entity_node_key': member.get('entity'), 'value': value}
                links.setdefault((i, int(col)), {}).setdefault('sources', []).append(source)
    return snapshot(rows, kept=kept, contributions=links, issues=issues, plans=built.total_plans)


def child_links(children, rows, region=(), start=None):
    """按生产汇总相同的规范化行名与序号记录直接下级坐标。"""
    links = {}
    target = {}
    seen = Counter()
    for r, row in enumerate(rows):
        label = note_row_key(row_cells(row)[0])
        target[(label, seen[label])] = r
        seen[label] += 1
    for node, record in children:
        seen = Counter()
        for source_row, row in enumerate(record.data.get('rows') or []):
            values = row_cells(row)
            if not values:
                continue
            label = note_row_key(values[0])
            r = target.get((label, seen[label]))
            seen[label] += 1
            if r is None or start is not None and start <= r < start + len(region):
                continue
            for col, raw in enumerate(values[1:], 1):
                value = to_decimal(raw)
                if value is not None:
                    links.setdefault((r, col), {}).setdefault('children', []).append(
                        {'node_key': node.node_key, 'row': source_row, 'col': col, 'value': str(value),
                         'snapshot_at': (record.data.get('_source_trace') or {}).get('computed_at')})
    if start is not None:
        for r, item in enumerate(region, start):
            prov = item['_agg_provenance']
            members = prov.get('merged_from') or [prov]
            seen_refs = set()
            for member in members:
                for ref in member.get('_child_refs', []):
                    identity = (ref['node_key'], ref['row'], ref['col'])
                    if identity not in seen_refs:
                        links.setdefault((r, ref['col']), {}).setdefault('children', []).append(ref)
                        seen_refs.add(identity)
    return links


def direct_region(region, record, child):
    """浮动区跨一层时保留原成员，坐标引用改为本层直接下级。"""
    import copy
    from app.services.consol_note_confirmed_agg import floating_bounds

    start = floating_bounds(record.data)
    for offset, item in enumerate(region):
        refs = [{'node_key': child.node_key, 'row': start + offset, 'col': col, 'value': str(value),
                 'snapshot_at': (record.data.get('_source_trace') or {}).get('computed_at')}
                for col, raw in enumerate(item['cells'][1:], 1) if (value := to_decimal(raw)) is not None]
        prov = copy.deepcopy(item['_agg_provenance'])
        prov['_child_refs'] = refs
        if prov.get('merged_from'):
            prov['merged_from'] = [{**member, '_child_refs': refs} for member in prov['merged_from']]
        item['_agg_provenance'] = prov
    return region
