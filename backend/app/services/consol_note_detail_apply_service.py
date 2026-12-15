"""合并附注明细刷新 apply service（Phase 4 Task 22~27）。

spec: consol-note-detail-template-and-mapping（consol-note-pull-from-standalone 收口）

按已确认的映射规则，把各子企业单体附注的来源行（``consol_note_detail_source_service.
load_source_tables``，已按合并模板列对齐）汇总后写入 ``consol_note_data.data.rows``。
合计 / 小计行按本表数据重算。Service 只 flush 不 commit。
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_data_models import ConsolNoteData
from app.services.consol_note_table_totals import amount_equal, to_decimal as _to_decimal
from app.models.consol_note_mapping_models import (
    ConsolNoteDetailTemplate,
    ConsolNoteDetailTemplateVersion,
    ConsolNoteMappingBinding,
    ConsolNoteMappingRule,
    ConsolNoteTemplateBinding,
)
from app.services.consol_note_protection import (
    ProtectionMetadataError,
    parse_locked_cells,
    parse_manual_cells,
    protected_cells,
    section_locked,
)

logger = logging.getLogger(__name__)

#: 写入来源标记（ConsolNoteTab 据此显示「📋 明细映射」）
WRITE_SOURCE = "detail_mapping"


class ApplyError(Exception):
    def __init__(self, status: int, code: str, message: str, detail: Any = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.detail = detail


# ═══════════════════════════════════════════════════════════════════════════════
# apply（R4.1.3 / R4.3 / R4.4 / R5.4 / D§四）
# ═══════════════════════════════════════════════════════════════════════════════


async def apply_detail_refresh(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    year: int,
    node_key: str | None = None,
    preview_entity_hashes: dict[str, str] | None = None,
    scope_leaves: list[Any] | None = None,
    template_type: str | None = None,
    prefetched_sources: dict[UUID, Any] | None = None,
    agg_options: dict[str, Any] | None = None,
    scoped_tree: Any = None,
) -> dict[str, Any]:
    """按已确认映射规则，将来源行转换后写入 consol_note_data。

    ``scope_leaves`` / ``template_type``：节点子树重新汇总逐节点调用时传入（已建好的树里该节点的数据叶子、
    已解析的附注模板），免得每个章节每个节点重建一次企业树、重查一次模板口径。

    流程：
    1. 加载模板绑定 → 模板行
    2. 加载已确认绑定；``node_key`` 给定时只取该节点子树内的企业
    3. 一次读取全部来源（单体附注，按合并模板列对齐）；校验 preview 指纹（409 防护）
    4. 检查阻断条件（映射目标行不在模板中）
    5. 按规则把来源行汇总到目标行
    6. 读取 consol_note_data → 手工保护 / locked 跳过
    7. 写入新行（合计 / 小计按本表数据重算）+ 穿透 provenance
    8. 清 is_stale
    """
    from app.services.consol_note_detail_source_service import (
        _row_type,
        compute_source_structure_hash,
        compute_source_structure_hash_v1,
        extract_source_rows,
        load_source_tables,
        resolve_section_template_type,
        source_group,
        source_occurrence,
    )
    from app.services.consol_note_formula_service import find_table
    from app.services.consol_note_row_groups import row_groups
    from app.services.consol_note_topn import apply_topn_refresh, section_topn_limit

    if template_type is None:
        template_type = await resolve_section_template_type(db, project_id)
    # 表设置必须在过滤企业前确定，避免空范围或失效绑定丢失设置后回退全树。
    from app.services.consol_note_confirmed_agg import (
        AggOptionError, bound_rule_options, collect_options, conflict_error, scoped_leaves, validate_merge,
    )
    from app.services.consol_tree_service import build_tree, iter_nodes

    agg_option = (agg_options or {}).get(section_id) or None
    if agg_option is None and scoped_tree is None:
        options, conflicts = collect_options(await bound_rule_options(db, project_id, [section_id]))
        if section_id in conflicts:
            error = conflict_error(conflicts[section_id])
            raise ApplyError(error.status, error.code, error.message)
        agg_option = options.get(section_id)
    consol_table = find_table(template_type, section_id) or {}
    template_headers = list(consol_table.get("headers") or [])
    agg_tree = scoped_tree
    try:
        merge_idx = validate_merge(agg_option, template_headers) if agg_option is not None else None
        if agg_option is not None and scoped_tree is None:
            agg_tree = await build_tree(db, project_id)
            scope_leaves = scoped_leaves(agg_tree, agg_option, node_key, leaves=scope_leaves)
    except AggOptionError as exc:
        raise ApplyError(exc.status, exc.code, exc.message) from exc
    # 前 N 名继续走专用重排，使用同一表级范围。
    topn = section_topn_limit(template_type, section_id)
    if topn:
        return await apply_topn_refresh(db, project_id=project_id, section_id=section_id, year=year, limit=topn,
                                        template_type=template_type, node_key=node_key, scope_leaves=scope_leaves)
    agg_enabled = agg_option is not None
    agg_floating_mode = "by_column" if merge_idx is not None else "flatten"
    agg_merge_column = (agg_option or {}).get("merge_column")
    agg_table_title = ""
    agg_scope_entity_count = 0
    _agg_entity_name: Any = _agg_entity_name_builder({})
    entity_order = {}
    try:
        tree = agg_tree if agg_tree is not None else await build_tree(db, project_id)
        if tree is not None:
            nodes = list(iter_nodes(tree))
            entity_order = {n.node_key: i for i, n in enumerate(nodes)}
            _agg_entity_name = _agg_entity_name_builder({
                n.node_key: (n.display_name or n.company_name or "") for n in nodes if n.node_key
            })
    except Exception:  # 展示名解析失败不阻断汇总主链路
        pass

    # ── 1. 模板绑定 ──
    binding = (await db.execute(
        sa.select(ConsolNoteTemplateBinding).where(
            ConsolNoteTemplateBinding.project_id == project_id,
            ConsolNoteTemplateBinding.section_id == section_id,
        )
    )).scalar_one_or_none()
    if binding is None:
        raise ApplyError(400, "NO_TEMPLATE_BINDING", "该章节未绑定明细模板，请先绑定")

    version = (await db.execute(
        sa.select(ConsolNoteDetailTemplateVersion).where(
            ConsolNoteDetailTemplateVersion.id == binding.template_version_id,
        )
    )).scalar_one_or_none()
    if version is None:
        raise ApplyError(400, "VERSION_MISSING", "绑定的模板版本不存在")
    template_identity = (await db.execute(
        sa.select(ConsolNoteDetailTemplate.template_type, ConsolNoteDetailTemplate.section_id).where(
            ConsolNoteDetailTemplate.id == version.template_id,
            ConsolNoteDetailTemplate.is_deleted == sa.false(),
        )
    )).one_or_none()
    if template_identity is None or template_identity.template_type != template_type or template_identity.section_id != section_id:
        raise ApplyError(409, "TEMPLATE_BINDING_MISMATCH", "绑定的模板版本不属于当前附注口径或章节，请重新绑定")

    template_rows: list[dict[str, Any]] = version.rows if isinstance(version.rows, list) else []
    target_row_index = {str(tr["target_row_id"]): i for i, tr in enumerate(template_rows)}

    # ── 2. 加载确认绑定（按节点子树限定） ──
    entity_bindings = list((await db.execute(
        sa.select(ConsolNoteMappingBinding).where(
            ConsolNoteMappingBinding.project_id == project_id,
            ConsolNoteMappingBinding.section_id == section_id,
        )
    )).scalars().all())

    if scope_leaves is None:
        scope_leaves = await _scope_data_leaves(db, project_id, node_key)
    out_of_scope: list[str] = []
    scope_projects = {leaf.node_key: leaf.project_id for leaf in scope_leaves or []}
    if scope_leaves is not None:
        out_of_scope = [
            b.entity_node_key for b in entity_bindings
            if b.entity_node_key not in scope_projects and b.status in ("confirmed", "stale")
        ]
        entity_bindings = [b for b in entity_bindings if b.entity_node_key in scope_projects
                           and (agg_option is None or scope_projects[b.entity_node_key] == b.entity_project_id)]

    confirmed = [b for b in entity_bindings if b.status == "confirmed"]
    stale = [b for b in entity_bindings if b.status == "stale"]

    if not confirmed and not stale:
        raise ApplyError(400, "NO_BINDINGS", "该章节没有已确认的企业绑定，请先预览并确认映射")

    # ── 3. 一次读取全部来源（已确认企业 + 本节点范围内全部数据叶子） ──
    source_pids = [b.entity_project_id for b in confirmed]
    source_pids += [leaf.project_id for leaf in (scope_leaves or []) if leaf.project_id is not None]
    sources = prefetched_sources if prefetched_sources is not None else await load_source_tables(
        db, source_pids, section_id, year, template_type=template_type, consol_project_id=project_id,
    )

    stale_sources = [
        {"node_key": b.entity_node_key, "reason": sources[b.entity_project_id].reason}
        for b in confirmed
        if b.entity_project_id in sources
        and getattr(sources[b.entity_project_id], "status_code", "") == "stale"
    ]
    if stale_sources:
        raise ApplyError(
            409,
            "SOURCE_NOTE_STALE",
            f"{len(stale_sources)} 家企业的单体附注待刷新，本次未改写合并附注",
            {"entities": stale_sources[:50]},
        )

    def _rows_of(pid: UUID) -> list[Any]:
        src = sources.get(pid)
        # R15 / ADR-11：unreadable（金额列全未匹配）的来源不当作有行——apply 不应按空金额写入
        return src.rows if src is not None and src.usable else []

    # 服务端每次 apply 都复核绑定时结构，不能只相信可选的客户端 preview hash。
    fresh_confirmed: list[ConsolNoteMappingBinding] = []
    legacy_compatible: list[tuple[ConsolNoteMappingBinding, str]] = []
    structure_changed: list[str] = []
    for b in confirmed:
        source_rows = _rows_of(b.entity_project_id)
        current_hash = compute_source_structure_hash(section_id, source_rows)
        legacy_hash = compute_source_structure_hash_v1(section_id, source_rows)
        accepted_hashes = {current_hash, legacy_hash}
        if b.bound_source_hash not in accepted_hashes:
            b.status = "stale"
            stale.append(b)
            structure_changed.append(b.entity_node_key)
            continue
        if b.bound_source_hash == legacy_hash and legacy_hash != current_hash:
            legacy_compatible.append((b, current_hash))
        if preview_entity_hashes:
            expected = preview_entity_hashes.get(b.entity_node_key)
            if expected is not None and expected not in accepted_hashes:
                raise ApplyError(
                    409, "SOURCE_CHANGED",
                    f"企业 {b.entity_node_key} 的来源数据已变化，请重新预览",
                )
        fresh_confirmed.append(b)
    confirmed = fresh_confirmed
    if not confirmed and structure_changed:
        await db.flush()
        raise ApplyError(
            409, "SOURCE_CHANGED",
            "来源结构已变化，请重新预览并确认映射",
            {"stale_entities": structure_changed[:50]},
        )

    # ── 4. 加载规则并检查阻断 ──
    rule_ids = list({b.rule_id for b in confirmed if b.rule_id is not None})
    rule_cache: dict[UUID, ConsolNoteMappingRule] = {}
    if rule_ids:
        for rule in (await db.execute(
            sa.select(ConsolNoteMappingRule).where(ConsolNoteMappingRule.id.in_(rule_ids))
        )).scalars().all():
            rule_cache[rule.id] = rule

    # v1 绑定只有在旧规则对当前逐行 selector 仍闭合时才兼容；通过后原位升级为 v2 指纹。
    if legacy_compatible:
        from app.services.consol_note_mapping_rule_service import MappingRuleError, _validate_source_coverage

        incompatible: list[dict[str, Any]] = []
        for legacy_binding, current_hash in legacy_compatible:
            legacy_rule = rule_cache.get(legacy_binding.rule_id)
            if legacy_rule is None:
                continue
            try:
                _validate_source_coverage(
                    legacy_rule.mappings if isinstance(legacy_rule.mappings, list) else [],
                    {legacy_binding.entity_node_key: extract_source_rows(_rows_of(legacy_binding.entity_project_id))},
                    set(),
                )
            except MappingRuleError as exc:
                legacy_binding.status = "stale"
                incompatible.append({"node_key": legacy_binding.entity_node_key, "reason": exc.message})
            else:
                legacy_binding.bound_source_hash = current_hash
        if incompatible:
            await db.flush()
            raise ApplyError(
                409,
                "SOURCE_CHANGED",
                "存量映射与当前 selector 结构不再闭合，请重新预览并确认映射",
                {"stale_entities": incompatible[:50]},
            )

    unmapped_labels: list[str] = []
    for b in confirmed:
        rule = rule_cache.get(b.rule_id)
        if rule is None:
            unmapped_labels.append(f"企业 {b.entity_node_key} 的规则已删除")
            continue
        if (
            rule.is_active is not True
            or rule.project_id != project_id
            or rule.section_id != section_id
            or rule.template_version_id != binding.template_version_id
        ):
            unmapped_labels.append(f"企业 {b.entity_node_key} 的规则与当前项目、章节或模板版本不一致")
            continue
        for m in (rule.mappings if isinstance(rule.mappings, list) else []):
            action = m.get("mapping_action")
            trid = str(m.get("target_row_id") or "")
            if action in ("map", "map_merge") and trid not in target_row_index:
                unmapped_labels.append(f"映射目标行 {trid} 不在当前模板中")
            elif action == "float":
                if trid:
                    unmapped_labels.append("浮动保留不能填写目标行")
                agg_enabled = True  # 有显式浮动规则时，即使没设置汇总选项也默认平铺

    # R4.3.1：存在未处理行时阻断
    if unmapped_labels:
        raise ApplyError(
            400, "UNMAPPED_ROWS",
            f"存在 {len(unmapped_labels)} 条未处理映射，请先完善规则",
            {"unmapped": unmapped_labels[:20]},
        )

    # ── 5. 按规则汇总 ──
    if agg_enabled and not agg_table_title:
        agg_table_title = str(consol_table.get("title") or consol_table.get("name") or "").strip()
    width = max(len(template_headers), 3)  # 最少 3 列（项目名 + 本期 + 上期）
    amount_cols = None
    if template_headers:
        from app.services.note_formula_tables import amount_columns

        amount_cols = {c + 1 for c in amount_columns(consol_table)}
    for b in confirmed:
        for sr in _rows_of(b.entity_project_id):
            width = max(width, _row_width(sr))

    target_amounts: dict[int, dict[int, Decimal]] = {}
    provenance: list[dict[str, Any]] = []
    applied_entities: list[str] = []
    skipped_entities: list[dict[str, Any]] = [
        {"node_key": b.entity_node_key, "reason": "来源结构已变化，需重新确认映射"} for b in stale
    ]
    # 只收集规则明确标记的浮动行；普通固定规则不生成浮动区或摘要。
    agg_floating_rows: list[tuple[str, list[Any]]] | None = [] if agg_enabled else None

    for b in confirmed:
        rule = rule_cache.get(b.rule_id)
        if rule is None:
            continue
        source_rows = _rows_of(b.entity_project_id)
        if not source_rows:
            src = sources.get(b.entity_project_id)
            skipped_entities.append({
                "node_key": b.entity_node_key,
                "reason": (src.reason if src is not None else None) or "未读到来源",
            })
            continue
        source_by_label: dict[str, list[Any]] = {}
        # V204: 同时按 _pushed_row_id 索引（集团下推行即使改了名也能找到）
        source_by_rid: dict[str, list[Any]] = {}
        # 每行的（分组, 组内同名序号）：读取层带出，没有时按同一函数现算（R3）
        fallback_groups = row_groups([_first_cell(sr).strip() for sr in source_rows],
                                     [sr.get("row_type") if isinstance(sr, dict) else None for sr in source_rows])
        group_of = {id(sr): source_group(sr, *fallback) for sr, fallback in zip(source_rows, fallback_groups)}
        source_name_counts = Counter((sr.get("_source_table_key"), group_of[id(sr)][0], _first_cell(sr).strip())
                                     for sr in source_rows)
        source_id_counts = Counter((sr.get("_source_table_key"), sr.get("_source_row_id")) for sr in source_rows)
        for sr in source_rows:
            source_by_label.setdefault(_first_cell(sr).strip(), []).append(sr)
            rid = sr.get("_pushed_row_id") or (sr if isinstance(sr, dict) else {}).get("_pushed_row_id", "")
            if rid:
                source_by_rid.setdefault(rid, []).append(sr)

        entity_contrib: list[dict[str, Any]] = []
        source_indexes = {id(row): i for i, row in enumerate(source_rows)}
        inactive_optional: list[str] = []
        entity_floating: list[Any] = []
        consumed: set[int] = set()  # 同一来源行只累加一次（R11：同名行被两条映射同时认领时不重复加）
        for m in (rule.mappings if isinstance(rule.mappings, list) else []):
            action = m.get("mapping_action")
            if action not in ("map", "map_merge", "float"):
                continue
            target_row_id = str(m.get("target_row_id", ""))
            target_idx = target_row_index.get(target_row_id)
            source_label = str(m.get("source_label", "")).strip()
            # 按 label 找来源行（映射声明了同名序号 source_occurrence ⇒ 只取第几次出现的那一行，R11）；
            # 找不到时 fallback 按 _pushed_row_id（V204）
            matched_rows = source_by_label.get(source_label, [])
            occurrence = m.get("source_occurrence")
            group, group_occ = m.get("source_group"), m.get("source_group_occurrence")
            if isinstance(group, str):
                # 按（行名, 分组[, 组内序号]）取行（R3）：组里没有就不取，不按位置到别的组找
                matched_rows = [sr for sr in matched_rows if group_of[id(sr)][0] == group
                                and (not isinstance(group_occ, int) or group_of[id(sr)][1] == group_occ)]
            elif isinstance(occurrence, int) and not isinstance(occurrence, bool):
                matched_rows = [sr for k, sr in enumerate(matched_rows) if source_occurrence(sr, k) == occurrence]
            if not matched_rows:
                matched_rows = source_by_rid.get(target_row_id, [])
            for sr in matched_rows:
                if id(sr) in consumed:
                    continue
                consumed.add(id(sr))
                if _optional_inactive(sr):  # 子企业标了「本企业不适用」的下推可选行：不取数（R12）
                    inactive_optional.append(_first_cell(sr).strip())
                    continue
                if action == "float":
                    if _row_type(sr) in ("header", "total", "subtotal"):
                        raise ApplyError(400, "INVALID_FLOAT_ROW", "标题、合计和小计不能作为浮动明细")
                    item = dict(sr)
                    if merge_idx is not None and merge_idx > 0 and merge_idx not in (amount_cols or ()) and (
                        merge_idx not in item.get("_matched_text_columns", ())
                    ):
                        raise ApplyError(422, "MERGE_SOURCE_COLUMN_UNRESOLVED",
                                         f"企业 {b.entity_node_key} 的来源归并列缺失或无法唯一定位，请重新选择")
                    identity = (item.get("_source_table_key"), group_of[id(sr)][0], _first_cell(sr).strip())
                    row_id = item.get("_source_row_id")
                    if row_id and source_id_counts[(item.get("_source_table_key"), row_id)] != 1:
                        item.pop("_source_row_id")
                    if source_name_counts[identity] != 1:
                        item["_source_row_ambiguous"] = True
                    entity_floating.append(item)
                    continue
                if target_idx is None:
                    continue
                amounts = {} if _row_type(sr) == "header" else _extract_amounts(sr, width)
                if amount_cols is not None:
                    amounts = {c: v for c, v in amounts.items() if c in amount_cols}
                bucket = target_amounts.setdefault(target_idx, {})
                for col, val in amounts.items():
                    bucket[col] = bucket.get(col, Decimal("0")) + val
                entity_contrib.append({
                    "source_index": source_indexes[id(sr)],
                    "source_label": _first_cell(sr).strip(),
                    "source_table_key": sr.get("_source_table_key"),
                    "source_row_id": sr.get("_source_row_id"),
                    "source_group": group_of[id(sr)][0],
                    "source_occurrence": group_of[id(sr)][1],
                    "target_row_id": target_row_id,
                    "target_name": template_rows[target_idx].get("canonical_name", ""),
                    "amounts": {str(k): str(v) for k, v in amounts.items()},
                })

        if agg_floating_rows is not None and entity_floating:
            agg_floating_rows.append((b.entity_node_key, entity_floating))

        applied_entities.append(b.entity_node_key)
        agg_scope_entity_count += 1  # 范围内实际取到来源的企业数（agg_summary 回报「范围 N 家」）
        provenance.append({
            "entity_node_key": b.entity_node_key,
            "entity_project_id": str(b.entity_project_id),
            "contributions": entity_contrib,
            **({"inactive_optional_rows": sorted(set(inactive_optional))} if inactive_optional else {}),
        })

    # 本节点范围内读到了来源、却还没确认映射的企业（合并数会缺它们）
    bound_keys = {b.entity_node_key for b in entity_bindings if b.status in ("confirmed", "stale", "excluded")}
    unbound_entities = [
        {"node_key": leaf.node_key, "company_name": getattr(leaf, "company_name", "") or ""}
        for leaf in (scope_leaves or [])
        if leaf.node_key not in bound_keys and leaf.project_id is not None and _rows_of(leaf.project_id)
    ]
    # 完整性按“实际计入”判，不按“有 binding”判。stale binding、读不出来源，以及未绑定但
    # 来源 missing/stale/unreadable/no_source 的数据叶子都会让本次结果保持待更新；本期明确
    # not_applicable 或用户显式 excluded 才可安全按零贡献处理。
    incomplete_by_key: dict[str, dict[str, str]] = {
        b.entity_node_key: {
            "node_key": b.entity_node_key,
            "reason": "来源结构已变化，需重新确认映射",
        }
        for b in stale
    }
    applied_keys = set(applied_entities)
    for binding_item in confirmed:
        if binding_item.entity_node_key in applied_keys:
            continue
        source = sources.get(binding_item.entity_project_id)
        incomplete_by_key[binding_item.entity_node_key] = {
            "node_key": binding_item.entity_node_key,
            "reason": (getattr(source, "reason", None) if source is not None else None) or "未读到可用来源",
        }
    for leaf in scope_leaves or []:
        if leaf.project_id is None or leaf.node_key in bound_keys:
            continue
        source = sources.get(leaf.project_id)
        status = getattr(source, "status_code", "missing") if source is not None else "missing"
        if status == "not_applicable":
            continue
        incomplete_by_key[leaf.node_key] = {
            "node_key": leaf.node_key,
            "reason": (getattr(source, "reason", None) if source is not None else None) or "来源未生成或不可读",
        }
    incomplete_entities = list(incomplete_by_key.values())

    # ── 6. 读取 consol_note_data ──
    note_record = await _load_or_create_note_data(
        db, project_id, year, section_id, node_key,
    )

    # 手工保护 + locked 检查
    if section_locked(note_record):
        return {
            "status": "skipped_locked",
            "reason": "整节被锁定（cell_state=locked），不覆盖",
            "section_id": section_id,
        }

    data = dict(note_record.data) if isinstance(note_record.data, dict) else {}
    try:
        manual, locked = parse_manual_cells(data), parse_locked_cells(note_record)
        protected = protected_cells(note_record, data)
    except ProtectionMetadataError as exc:
        raise ApplyError(422, "PROTECTED_CELLS_INVALID", str(exc)) from exc
    existing_rows = data.get("rows") or []
    if existing_rows and isinstance(existing_rows[0], (list, tuple)):
        width = max(width, len(existing_rows[0]))

    from app.services.consol_note_mixed_rows import build_scoped_rows

    # ── 7. 浮动行区（平汇 / 归并） ──
    agg_region: list[dict[str, Any]] = []
    agg_summary: dict[str, Any] | None = None
    if agg_floating_rows is not None:
        from app.services.consol_note_agg_apply import (
            flatten_floating_rows,
            merge_floating_rows,
            requires_subject_code,
        )
        agg_floating_rows.sort(key=lambda entry: (entity_order.get(entry[0], len(entity_order)), entry[0]))
        flattened = flatten_floating_rows(agg_floating_rows, width=width, amount_cols=amount_cols)
        if merge_idx is not None:
            agg_region = merge_floating_rows(
                flattened, merge_column_index=merge_idx, width=width, amount_cols=amount_cols,
                require_subject_code=requires_subject_code(template_headers[merge_idx]),
            )
            # 任务 8 溯源消费：归并行 merged_from 聚合每组构成明细（确认回报「甲公司 2 行…」）
            from app.services.consol_note_agg_report_detail import merge_group_details

            agg_summary = {"mode": "by_column", "flatten_rows": len(flattened),
                           "merged_groups": len(agg_region),
                           "merge_column": str(agg_merge_column.get("header") or "").strip(),
                           "groups": merge_group_details(agg_region, name_map=_agg_entity_name)}
            if unverified := sum(bool(item["_agg_provenance"].get("_subject_unverified")) for item in agg_region):
                agg_summary["unverified_subject_rows"] = unverified
                agg_summary["subject_warning"] = f"{unverified} 条浮动明细未能证明主体身份，已分开保留"
        else:
            from app.services.consol_note_agg_report_detail import flatten_entity_counts

            agg_region = flattened
            agg_summary = {"mode": "flatten", "flatten_rows": len(flattened), "merged_groups": 0,
                           "entity_row_counts": flatten_entity_counts(agg_region, name_map=_agg_entity_name)}
        agg_summary["scope_entity_count"] = agg_scope_entity_count
        agg_summary["table_title"] = agg_table_title
        if not agg_region:
            agg_summary = {"mode": agg_floating_mode, "flatten_rows": 0, "merged_groups": 0,
                           "scope_entity_count": agg_scope_entity_count, "table_title": agg_table_title,
                           "skipped_reason": "范围内没有企业的浮动行来源，本次未写浮动行区"}

    try:
        built, floating_start = build_scoped_rows(
            [(tr.get("canonical_name", ""), tr.get("row_type")) for tr in template_rows], target_amounts,
            agg_region, width=width, protected=protected, data=data, strict=agg_enabled,
            placeholders=placeholder_rows(template_rows), table=consol_table if template_headers else None,
        )
    except AggOptionError as exc:
        raise ApplyError(exc.status, exc.code, exc.message) from exc
    new_rows, filled, kept_manual = built.rows, built.filled, built.kept
    lost_protected = remap_protected(data, note_record, manual, locked, built.old_to_new)
    headers = data.get("headers") or template_headers or ["项目"] + [f"列{c}" for c in range(1, width)]

    data["rows"] = new_rows
    data["headers"] = headers
    data["_detail_provenance"] = provenance
    if agg_summary is not None:
        # 浮动行区溯源（design §4）：独立键 _agg_provenance，不写进 _detail_provenance
        data["_agg_provenance"] = agg_region
        data["_agg_summary"] = agg_summary
        data["_agg_floating_start"] = floating_start
    else:
        data.pop("_agg_provenance", None)
        data.pop("_agg_summary", None)
        data.pop("_agg_floating_start", None)
    data["_last_write_source"] = WRITE_SOURCE
    data["_detail_entity_count"] = len(applied_entities)
    data["_detail_applied_at"] = datetime.now(timezone.utc).isoformat()

    from app.services.consol_note_trace_snapshot import detail_snapshot

    data['_source_trace'] = detail_snapshot(
        new_rows, provenance, agg_region, floating_start, kept_manual, built, template_rows,
        [{'code': 'source_incomplete', 'reason': item['reason']} for item in incomplete_entities],
    )
    note_record.data = data
    from app.services.consol_note_stale_state import (
        ConsolNoteStaleSource,
        clear_stale,
        mark_stale,
    )

    if incomplete_entities:
        mark_stale(note_record, ConsolNoteStaleSource.MAPPING_INCOMPLETE)
    else:
        clear_stale(note_record)
    note_record.updated_at = datetime.now(timezone.utc)
    # V243：来源投影
    from app.services.consol_note_source_projection import compute_source_mode, source_digest as _sd, update_source_projection

    _mode = compute_source_mode(
        "detail_mapping",
        manual_cells=manual,
        locked_cells=locked,
        previous_source=getattr(note_record, "source_mode", None),
    )
    update_source_projection(note_record, _mode, digest=_sd(data))
    await db.flush()

    manual_differs_count = sum(
        1 for item in kept_manual
        if not amount_equal(item.get("kept_value"), item.get("computed_value"))
    )
    return {
        "status": "applied",
        "section_id": section_id,
        "node_key": node_key,
        "applied_entity_count": len(applied_entities),
        "skipped_stale": [b.entity_node_key for b in stale],
        "skipped_entities": skipped_entities,
        "unbound_entities": unbound_entities,
        "incomplete_entities": incomplete_entities,
        "out_of_scope_count": len(out_of_scope),
        "filled_count": len(built.automatic_written),
        "kept_manual_count": len(kept_manual),
        "manual_differs_count": manual_differs_count,
        "filled": filled[:50],
        "kept_manual": kept_manual[:50],
        "template_row_count": len(template_rows),
        "output_row_count": len(new_rows),
        "agg_summary": agg_summary,
        "dropped_placeholders": built.dropped_placeholders,
        "lost_protected": lost_protected[:50],
        "inactive_optional_count": sum(len(p.get("inactive_optional_rows") or []) for p in provenance),
    }


# ─── 内部辅助 ────────────────────────────────────────────────────────────────


def _agg_entity_name_builder(name_by_key: dict[str, str]):
    """任务 8：node_key → 中文企业名查找（映射不到返回空串，展示层回退 node_key 本身）。"""
    def _name(entity: Any) -> str:
        return name_by_key.get(str(entity or ""), "")
    return _name


async def _scope_data_leaves(db: AsyncSession, project_id: UUID, node_key: str | None) -> list[Any] | None:
    """``node_key`` 子树内的数据叶子；``node_key`` 为空（项目级兼容行）时返回 None = 不限定。

    中间合并节点只汇总自己子树里的企业，不能把整棵树的企业都加进来。
    """
    if not node_key:
        return None
    from app.services.consol_calc_basis import data_leaves
    from app.services.consol_tree_service import build_tree, find_node_by_key

    tree = await build_tree(db, project_id)
    if tree is None:
        raise ApplyError(400, "NO_TREE", "无法构建企业树，不能按节点写入")
    node = find_node_by_key(tree, node_key)
    if node is None:
        raise ApplyError(404, "NODE_NOT_FOUND", f"节点 {node_key} 不在当前企业树中")
    return data_leaves(node)


def _first_cell(row: Any) -> str:
    """提取行标签——与 source service 同口径。"""
    from app.services.consol_note_detail_source_service import _first_cell as _fc
    return _fc(row)


def _optional_inactive(row: Any) -> bool:
    """集团下推的可选行被子企业标成「本企业不适用」（读取层带出的 ``_pushed_optional_active`` 为 False）。"""
    return isinstance(row, dict) and row.get("_pushed_optional_active") is False


def placeholder_rows(template_rows: list[Any]) -> list[int]:
    """明细模板里的「……」占位行：动态行区，或行名整段是省略号（修复前建的模板把它标成固定行）。"""
    from app.services.consol_note_detail_suggest import is_placeholder_label

    return [i for i, tr in enumerate(template_rows) if isinstance(tr, dict) and (
        tr.get("category") == "dynamic_zone" or is_placeholder_label(tr.get("canonical_name")))]


def remap_protected(data: dict, record: Any, manual: set[tuple[int, int]], locked: set[tuple[int, int]],
                    old_to_new: dict[int, int]) -> list[dict[str, Any]]:
    """手工 / 锁定坐标改写成新行号（R15：不写占位行、模板插删行后不错位）。

    所在行没写进新表的坐标不落到别的行上，回报给调用方；坐标没变时不改存储。
    """
    from app.services.consol_note_table_totals import remap_cells

    lost: list[dict[str, Any]] = []
    if manual:
        moved, gone = remap_cells(manual, old_to_new)
        if set(moved) != manual:
            data["manual_cells"] = [{"row": r, "col": c} for r, c in sorted(moved)]
        lost += [{"row": r, "col": c, "kind": "manual"} for r, c in gone]
    if locked:
        moved, gone = remap_cells(locked, old_to_new)
        if set(moved) != locked:
            record.locked_cells = [{"row_index": r, "col_index": c} for r, c in sorted(moved)]
        lost += [{"row": r, "col": c, "kind": "locked"} for r, c in gone]
    return lost


def _row_width(row: Any) -> int:
    """来源行覆盖到的列数（含第 0 列行名）。"""
    if isinstance(row, dict):
        vals = row.get("values")
        return len(vals) + 1 if isinstance(vals, (list, tuple)) else 0
    if isinstance(row, (list, tuple)):
        return len(row)
    return 0


def _extract_amounts(row: Any, width: int) -> dict[int, Decimal]:
    """来源行 → ``{合并模板列号: 金额}``。

    - 标准来源行 ``{label, values:[...]}``：``values[k]`` 是第 ``k+1`` 列（行名不在 values 里）
    - ``{label, values:{"1": v, ...}}``：键即列号
    - ``[label, v1, v2, ...]``：第 ``j`` 项是第 ``j`` 列
    """
    pairs: list[tuple[int, Any]] = []
    if isinstance(row, dict):
        vals = row.get("values")
        if isinstance(vals, dict):
            pairs = [(int(k), v) for k, v in vals.items() if str(k).isdigit()]
        elif isinstance(vals, (list, tuple)):
            pairs = [(k + 1, v) for k, v in enumerate(vals)]
    elif isinstance(row, (list, tuple)):
        pairs = [(j, v) for j, v in enumerate(row) if j >= 1]

    amounts: dict[int, Decimal] = {}
    for col, raw in pairs:
        if not 1 <= col < width:
            continue
        value = _to_decimal(raw)
        if value is not None:
            amounts[col] = value
    return amounts


async def _load_or_create_note_data(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    section_id: str,
    node_key: str | None,
) -> ConsolNoteData:
    """加载或创建 consol_note_data 行。

    node_key=None 时操作项目级兼容行（与 consol_note_formula_service.fill_by_formula 同口径）。
    """
    q = sa.select(ConsolNoteData).where(
        ConsolNoteData.project_id == project_id,
        ConsolNoteData.year == year,
        ConsolNoteData.section_id == section_id,
    )
    if node_key is not None:
        q = q.where(ConsolNoteData.node_key == node_key)
    else:
        q = q.where(ConsolNoteData.node_key.is_(None))

    record = (await db.execute(q)).scalar_one_or_none()
    if record is not None:
        return record

    record = ConsolNoteData(
        project_id=project_id,
        year=year,
        section_id=section_id,
        node_key=node_key,
        data={},
        is_stale=False,
    )
    db.add(record)
    await db.flush()
    return record
