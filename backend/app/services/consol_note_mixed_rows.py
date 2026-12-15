"""混合表按最终行序计算；保护格只按可证明的行身份迁移。"""
from collections import defaultdict
from typing import Any

from app.services.consol_note_confirmed_agg import AggOptionError
from app.services.consol_note_row_identity import note_row_key
from app.services.consol_note_table_totals import _amount_cols, _row_label, build_note_rows, to_decimal
from app.services.note_total_terms import row_kind, total_terms


def _floating_identity(item: dict[str, Any]):
    prov = item.get('_agg_provenance') or {}

    def key(p):
        if not p.get('entity') or p.get('_source_row_ambiguous') and not p.get('_source_row_id'):
            return None
        source = p.get('_source_row_id') or (p.get('_group') or '', p.get('source_label'))
        return (p['entity'], p.get('_source_table_key'), source, p.get('_subject_code'))

    parts = [key(p) for p in (prov.get('merged_from') or [prov])]
    if not parts or any(p is None for p in parts) or len(set(parts)) != len(parts):
        return ('ambiguous',)
    return ('floating', len(prov.get('merged_from') or []), frozenset(parts))


def _keys(labels, region, start):
    floating = {start + i: _floating_identity(item) for i, item in enumerate(region)} if start is not None else {}
    return [floating.get(i, ('fixed', note_row_key(label))) for i, label in enumerate(labels)]


def _unique_saved_float(existing, region, start, row, candidates, protected):
    """同名行的旁注按未保护的原始金额/文本交叉核验；不能只信浮动区起点和下标。"""
    cells = existing[row]
    if not isinstance(cells, (list, tuple)):
        return False
    # 已知保护格可以改值；仅当其他列足以把该旁注与所有同名行区分时才迁移。
    omit = {c for r, c in protected if r in candidates}
    if any(not start <= i < start + len(region) for i in candidates):
        return False
    from app.services.consol_note_table_totals import amount_equal

    matches = []
    for i in candidates:
        previous = region[i - start]['cells']
        if len(cells) == len(previous) and all(amount_equal(v, previous[c]) for c, v in enumerate(cells) if c not in omit):
            matches.append(i)
    return matches == [row]


def _protected_correspondence(existing, old_region, old_start, skeleton, region, start, protected, width):
    old = _keys([_row_label(row) for row in existing], old_region, old_start)
    new = _keys([name for name, _ in skeleton], region, start)
    before, after = defaultdict(list), defaultdict(list)
    for lookup, keys in ((before, old), (after, new)):
        for i, key in enumerate(keys):
            lookup[key].append(i)
    corr = {}
    new_float_names = {note_row_key(item['cells'][0]) for item in region}
    for r, col in sorted(protected):
        key = old[r] if r < len(old) else ('ambiguous',)
        old_row = existing[r] if r < len(old) else None
        old_width = len(old_row) if isinstance(old_row, (list, tuple)) else width
        if key[:1] == ('floating',) and _row_label(old_row):
            same_label = [i for i, row in enumerate(existing) if _row_label(row) == _row_label(old_row)]
            if len(same_label) > 1 and not _unique_saved_float(existing, old_region, old_start, r, same_label, protected):
                key = ('ambiguous',)
        if (key in (('ambiguous',), ('fixed', '')) or len(before[key]) != 1 or len(after[key]) != 1
                or key[0] == 'fixed' and key[1] in new_float_names and not old_region
                or col >= min(width, old_width)
                or col == 0 and _row_label(old_row) != skeleton[after[key][0]][0]):
            raise AggOptionError(409, 'PROTECTED_ROW_UNRESOLVED',
                                 f'第 {r+1} 行第 {col+1} 列的保护格无法唯一定位，已保留旧表，请复核')
        corr[after[key][0]] = r
    return corr


def _insert_position(skeleton, region):
    shaped = [{'label': label, 'row_type': rt} for label, rt in skeleton]
    kinds = [row_kind(row) for row in shaped]
    totals = [i for i, kind in enumerate(kinds) if kind in ('total', 'subtotal')]
    if any(row_kind({'label': item['cells'][0], 'row_type': 'data'}) != 'data' for item in region):
        raise AggOptionError(422, 'INVALID_FLOAT_ROW', '标题或结构行不能作为浮动明细，请复核映射')
    if not totals:
        return len(skeleton)
    grand = [i for i in totals if kinds[i] == 'total']
    at = totals[-1]
    # 自动放置仅限明确的表尾总计或唯一表尾小计，不替未绑定的浮动行选择多个小计中的某一组。
    if (len(grand) > 1 or not grand and len(totals) > 1 or grand and grand[0] != at
            or any(k not in ('skip',) for k in kinds[at+1:])):
        raise AggOptionError(422, 'FLOATING_TOTAL_UNRESOLVED', '浮动明细无法确定所属合计，请复核模板或改用固定行映射')
    floating = [{'label': item['cells'][0], 'row_type': 'data'} for item in region]
    final = shaped[:at] + floating + shaped[at:]
    plans, _ = total_terms(final)
    from app.services.note_total_terms import flatten_terms

    total = at + len(floating)
    direct = set(plans.get(total, []))
    expanded = flatten_terms(final, plans, total)
    expected = {(i, 1) for i in range(at, total)}
    if not expected.issubset(direct if expanded is None else set(expanded)):
        raise AggOptionError(422, 'FLOATING_TOTAL_UNRESOLVED', '表尾合计无法按模板规则纳入浮动明细，请复核模板或改用固定行映射')
    return at


def build_scoped_rows(skeleton, amounts, region, *, width, protected, data, placeholders, table, strict=False):
    """先放明细、迁移保护，再重算小计、合计和比例；旧表只用于读保护值。"""
    from app.services.consol_note_confirmed_agg import floating_bounds

    existing = data.get('rows') or []
    old_region = data.get('_agg_provenance') or []
    if (protected and (strict or region or old_region) and table and data.get('headers')
            and list(data['headers']) != list(table['headers'])):
        raise AggOptionError(409, 'PROTECTED_ROW_UNRESOLVED', '保护格所在表的列结构已变化，已保留旧表，请复核')
    old_start = floating_bounds(data)
    if old_region and old_start is None and protected:
        raise AggOptionError(409, 'PROTECTED_ROW_UNRESOLVED', '旧表浮动区无法定位保护格，已保留旧表，请复核')
    at = _insert_position(skeleton, region) if region else len(skeleton)
    size = len(region)
    if size:
        skeleton = [*skeleton[:at], *((item['cells'][0], 'data') for item in region), *skeleton[at:]]
        amounts = {i if i < at else i + size: vals for i, vals in amounts.items()}
        placeholders = [i if i < at else i + size for i in placeholders]
        amount_cols = set(_amount_cols(table, width))
        for i, item in enumerate(region, at):
            amounts[i] = {c: v for c in amount_cols if c < len(item['cells'])
                          and (v := to_decimal(item['cells'][c])) is not None}
    corr = None
    if protected and (strict or size or old_region):
        corr = _protected_correspondence(existing, old_region, old_start, skeleton, region, at, protected, width)
    built = build_note_rows(skeleton, amounts, width=width, protected=protected, existing_rows=existing,
                            placeholders=placeholders, table=table, correspondence=corr)
    if corr is not None and any(r not in built.old_to_new for r, _ in protected):
        raise AggOptionError(409, 'PROTECTED_ROW_UNRESOLVED', '保护格所在行未保留，已保留旧表，请复核')
    guard = {(built.old_to_new[r], c) for r, c in protected if r in built.old_to_new}
    if size:
        from app.services.note_table_header_library import column_keys

        text_cols = {k.index for k in column_keys(table)[1:] if k.kind == 'text'} if table else set()
        for i, item in enumerate(region, at):
            row = built.kept_index[i]
            for c in text_cols:
                if c < min(width, len(item['cells'])) and (row, c) not in guard:
                    built.rows[row][c] = item['cells'][c]
    return built, built.kept_index[at] if size else len(built.rows)
