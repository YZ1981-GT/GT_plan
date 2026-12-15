"""合并附注明细来源扫描、结构指纹、建议与预览 service（Phase 2 Task 8~14）。

spec: consol-note-detail-template-and-mapping

纯函数不依赖 DB 的部分放模块顶层；需要 DB 的放 async 函数。
Service 只 flush 不 commit。
"""
from __future__ import annotations

import hashlib
import json
import logging
import secrets
from datetime import datetime, timezone
from typing import Any, Sequence
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_mapping_models import (
    ConsolNoteMappingBinding,
    ConsolNoteMappingRule,
    ConsolNoteTemplateBinding,
)
from app.models.report_models import DisclosureNote
from app.services.consol_note_detail_suggest import (  # 建议算法拆出；本模块重新导出以兼容原导入路径
    is_auto_confirmable,
    suggest_template_rows,
)
from app.services.consol_note_standalone_reader import SourceTable
from app.services.note_template_type_resolver import resolve_active_note_template_types

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# 1. 行标签提取（复用 consol_note_formula_service 口径）
# ═══════════════════════════════════════════════════════════════════════════════


def _first_cell(row: Any) -> str:
    """提取行标签——兼容 list 和 dict 两种行形态。"""
    if isinstance(row, dict):
        return str(row.get("label") or row.get("name") or "")
    if isinstance(row, (list, tuple)) and row:
        return str(row[0] or "")
    return ""


def source_occurrence(row: Any, fallback: int) -> int:
    """来源行的同名出现序号：读取层带出的 ``_occurrence``（R11）；没有（旧调用方 / 测试构造的行）⇒ 调用方按顺序数的值。"""
    value = row.get("_occurrence") if isinstance(row, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else fallback


def source_group(row: Any, fallback: str, fallback_occurrence: int) -> tuple[str, int]:
    """来源行的（分组, 组内同名序号）：读取层带出的 ``_group`` / ``_group_occurrence``；没有 ⇒ 调用方现算的值。"""
    group = row.get("_group") if isinstance(row, dict) else None
    occurrence = row.get("_group_occurrence") if isinstance(row, dict) else None
    if not isinstance(group, str):
        return fallback, fallback_occurrence
    ok = isinstance(occurrence, int) and not isinstance(occurrence, bool) and occurrence >= 0
    return group, occurrence if ok else fallback_occurrence


def _row_type(row: Any) -> str:
    """行类型：声明了合计 / 小计用声明，只有行名时按 ``note_total_terms.label_row_type``（以「小计」结尾 = 小计）。"""
    from app.services.note_total_terms import label_row_type

    if isinstance(row, dict):
        rt = str(row.get("row_type", "data")).strip()
        if rt in ("total", "subtotal"):
            return rt
        if rt in ("header", "header_label", "title", "section_header"):
            return "header"
        if rt not in ("data", ""):
            # 非标准类型（如 header）——不做标签推导，直接归为 data
            return "data"
        return label_row_type(row.get("label"))
    if isinstance(row, (list, tuple)) and row:
        return label_row_type(row[0])
    return "data"


def _row_numbers(row: Any) -> list[float]:
    """来源行里的数值（标准来源行 ``values`` 或 ``[label, v1, ...]``），跳过空 / 非数值。"""
    if isinstance(row, dict):
        raw = row.get("values")
        cells = list(raw) if isinstance(raw, (list, tuple)) else []
    elif isinstance(row, (list, tuple)):
        cells = list(row[1:])
    else:
        cells = []
    out: list[float] = []
    for v in cells:
        if v is None or isinstance(v, bool):
            continue
        try:
            out.append(float(str(v).replace(",", "")))
        except ValueError:
            continue
    return out


def _stable_key(row: Any) -> str:
    """提取稳定行键（row_id / item_id），没有则返回空串。"""
    if isinstance(row, dict):
        for key in ("row_id", "item_id", "id", "uuid"):
            val = row.get(key)
            if val and str(val).strip():
                return str(val).strip()
    return ""


# ═══════════════════════════════════════════════════════════════════════════════
# 2. 结构指纹（R2.1 / D§三）
# ═══════════════════════════════════════════════════════════════════════════════


def extract_source_rows(rows: list[Any]) -> list[dict[str, str]]:
    """从 table_data.rows 提取结构信息（不含金额）。

    返回 ``[{label, row_type, key, occurrence, group, group_occurrence}]``（``occurrence`` = 同名行出现序号，从 0 起；
    ``group`` / ``group_occurrence`` = 同名行所在分组与组内序号，读取层带出，没有时按 ``consol_note_row_groups`` 现算；
    三者均是映射 selector，参与结构指纹）；集团下推的行另带 ``_pushed_row_id``。
    """
    from app.services.consol_note_row_groups import row_groups

    kept = [row for row in rows if _row_type(row) != "header"]
    fallback_groups = row_groups([_first_cell(r).strip() for r in kept], [_row_type(r) for r in kept])
    items: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    occurrences: dict[str, int] = {}
    for row, (fallback_group, fallback_group_occ) in zip(kept, fallback_groups):
        label = _first_cell(row).strip()
        rt = _row_type(row)
        sk = _stable_key(row)
        if not sk:
            count = seen.get(label, 0)
            seen[label] = count + 1
            sk = f"{label}#{count}"
        occurrence = source_occurrence(row, occurrences.get(label, 0))
        occurrences[label] = occurrences.get(label, 0) + 1
        group, group_occ = source_group(row, fallback_group, fallback_group_occ)
        item = {"label": label, "row_type": rt, "key": sk, "occurrence": occurrence,
                "group": group, "group_occurrence": group_occ}
        pushed = row.get("_pushed_row_id") if isinstance(row, dict) else None
        if pushed:  # 集团下推的行：带行身份进指纹与建议（exact_id）
            item["_pushed_row_id"] = str(pushed)
        items.append(item)
    return items


#: v2 只排除下推行身份；分组/出现序是映射 selector 的组成部分，必须进指纹。
_NOT_IN_FINGERPRINT = frozenset({"_pushed_row_id"})
#: v1 曾排除 selector 字段。部署 v2 后继续双读，避免所有存量绑定被误判 stale。
_V1_NOT_IN_FINGERPRINT = frozenset({"_pushed_row_id", "occurrence", "group", "group_occurrence"})


def _source_structure_hash(section_id: str, rows: list[Any], excluded_keys: frozenset[str]) -> str:
    items = [{k: v for k, v in item.items() if k not in excluded_keys} for item in extract_source_rows(rows)]
    # 数据行按 label 排序；同名行维持原顺序，使 selector 次序变化进入 v2 指纹。
    data_items = [item for item in items if item.get("row_type") == "data"]
    other_items = [item for item in items if item.get("row_type") != "data"]
    data_items.sort(key=lambda item: item.get("label", ""))
    payload = json.dumps(
        {"section_id": section_id, "items": data_items + other_items},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_source_structure_hash_v1(section_id: str, rows: list[Any]) -> str:
    """计算旧版结构指纹，仅用于存量规则和绑定的兼容读取。"""
    return _source_structure_hash(section_id, rows, _V1_NOT_IN_FINGERPRINT)


def compute_source_structure_hash(section_id: str, rows: list[Any]) -> str:
    """计算 v2 来源结构指纹，包含映射 selector 依赖的出现序与分组。"""
    return _source_structure_hash(section_id, rows, _NOT_IN_FINGERPRINT)


def group_entities_by_structure(
    entities: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """按 v2 指纹分组，并携带该组可兼容读取的 v1 指纹。"""
    groups: dict[str, dict[str, Any]] = {}
    for entity in entities:
        current_hash = entity["hash"]
        if current_hash not in groups:
            groups[current_hash] = {
                "hash": current_hash,
                "legacy_hashes": set(),
                "section_id": entity["section_id"],
                "source_rows": extract_source_rows(entity["rows"]),
                "entities": [],
            }
        legacy_hash = entity.get("legacy_hash")
        if legacy_hash and legacy_hash != current_hash:
            groups[current_hash]["legacy_hashes"].add(legacy_hash)
        groups[current_hash]["entities"].append({
            "node_key": entity["node_key"],
            "project_id": str(entity["project_id"]),
            "company_name": entity.get("company_name", ""),
        })
    result = list(groups.values())
    for group in result:
        group["legacy_hashes"] = sorted(group["legacy_hashes"])
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# 3. 来源读取（R2.1 / D§五.4 preview 前置）
# ═══════════════════════════════════════════════════════════════════════════════


async def resolve_section_template_type(db: AsyncSession, consol_project_id: UUID) -> str:
    """合并项目附注模板口径（soe / listed）——章节映射与合并模板表都按它取。"""
    from app.services.consol_note_formula_service import resolve_note_template_type

    return await resolve_note_template_type(db, consol_project_id)


def standalone_note_filter(standalone_section: str, standalone_title: str) -> Any:
    """单体附注里与合并章节对应的章节：按章节号，取不到按章节标题。

    子企业附注模板可能与合并口径不同（国企集团含上市子公司：上市版货币资金是「五、1」不是「八、1」）。
    """
    conditions = [DisclosureNote.note_section == standalone_section]
    if standalone_title:
        conditions.append(DisclosureNote.section_title == standalone_title)
    return sa.or_(*conditions)


#: 同一企业命中多节时逐行喂给 ``prefer_standalone_note`` 的次序（后写覆盖先写）
_STANDALONE_NOTE_ORDER = (DisclosureNote.sort_order.desc().nullsfirst(), DisclosureNote.updated_at)


def prefer_standalone_note(held: Any, row: Any, standalone_section: str) -> Any:
    """同一企业命中多节时留哪一节：按号命中优先于按标题命中，同号以最近更新为准；同标题多节取文档里靠前的。

    拉数（``load_source_tables``）与下推（``load_standalone_note``）共用 —— 读的与写的是同一节。
    """
    if held is None or row.note_section == standalone_section or held.note_section != standalone_section:
        return row
    return held


async def load_standalone_note(
    db: AsyncSession, project_id: UUID, year: int, standalone_section: str, standalone_title: str,
) -> DisclosureNote | None:
    """一家企业单体附注里与合并章节对应的那一节（ORM 对象，下推写入用；取舍与拉数相同）。"""
    notes = (await db.execute(
        sa.select(DisclosureNote).where(
            DisclosureNote.project_id == project_id,
            DisclosureNote.year == year,
            standalone_note_filter(standalone_section, standalone_title),
            DisclosureNote.is_deleted == sa.false(),
        ).order_by(*_STANDALONE_NOTE_ORDER)
    )).scalars().all()
    held = None
    for note in notes:
        held = prefer_standalone_note(held, note, standalone_section)
    return held


async def load_source_tables(
    db: AsyncSession,
    project_ids: Sequence[UUID],
    section_id: str,
    year: int,
    *,
    template_type: str,
    consol_project_id: UUID | None = None,
) -> dict[UUID, SourceTable]:
    """批量读取各企业单体附注里与合并章节 ``section_id`` 对应的表（一次查询）。

    给了 ``consol_project_id`` 时先查该合并项目在明细对应工作台确认的表对应（``consol_note_table_mapping``），
    有就只读那一张表（spec consol-note-mapping-workbench R7），否则照旧自动认表。

    合并章节号先经章节映射换成单体章节号与子表名（如 五-1-1 → 八、1「货币资金」）——
    单体附注里根本没有「五-1-1」这个章节号。读的是单体附注页面实际显示的表
    （``consol_note_standalone_reader``），按合并模板列对齐。没读到的企业带中文原因。
    """
    from app.services.consol_note_formula_service import find_table
    from app.services.consol_note_section_mapping import resolve_mapping_entry
    from app.services.consol_note_standalone_reader import read_source_table

    ids = list(dict.fromkeys(pid for pid in project_ids if pid is not None))
    if not ids:
        return {}
    entry = resolve_mapping_entry(template_type, section_id)
    standalone_section = (entry or {}).get("standalone_note_section")
    if not standalone_section:
        reason = "合并特有章节，没有对应的单体附注" if entry else f"章节映射未覆盖 {section_id}"
        return {pid: SourceTable(reason=reason, status="no_source") for pid in ids}
    standalone_title = str(entry.get("standalone_section_title") or "").strip()

    # 每家来源企业按自己的附注模板口径识别标题行。生成、底稿拉取与合并来源统一读
    # wizard basic_info；projects.template_type 不再参与本链路运行时判定。
    resolved_variants = await resolve_active_note_template_types(db, ids)
    source_variants = {
        pid: ("listed" if "listed" in str(value or "").lower() else "soe")
        for pid, value in resolved_variants.items()
    }

    notes = (await db.execute(
        sa.select(
            DisclosureNote.project_id, DisclosureNote.note_section, DisclosureNote.table_data,
            DisclosureNote.is_empty, DisclosureNote.section_title,
            DisclosureNote.is_stale, DisclosureNote.stale_source,
            DisclosureNote.last_sync_source,
        )
        .where(
            DisclosureNote.project_id.in_(ids),
            DisclosureNote.year == year,
            standalone_note_filter(standalone_section, standalone_title),
            DisclosureNote.is_deleted == sa.false(),
        )
        .order_by(*_STANDALONE_NOTE_ORDER)
    )).all()
    by_project: dict[UUID, Any] = {}
    for row in notes:
        by_project[row.project_id] = prefer_standalone_note(by_project.get(row.project_id), row, standalone_section)

    consol_table = find_table(template_type, section_id)
    forced = await confirmed_table_choices(db, consol_project_id, year, section_id) if consol_project_id else {}
    out: dict[UUID, SourceTable] = {}
    for pid in ids:
        note = by_project.get(pid)
        if note is None:
            out[pid] = SourceTable(reason=f"单体附注未生成章节 {standalone_section}", status="missing")
        elif note.is_empty:
            out[pid] = SourceTable(reason=f"单体附注 {standalone_section} 标为本期无此情形", status="not_applicable")
        elif bool(getattr(note, "is_stale", False)):
            source = str(getattr(note, "stale_source", None) or "上游数据")
            out[pid] = SourceTable(
                reason=f"单体附注 {standalone_section} 因{source}变化而待刷新，请先在该单体项目执行附注刷新",
                status="stale",
            )
        else:
            std = source_variants.get(pid, template_type)
            # R16 / ADR-12：跨口径按三件套定位；缺三件套 fail closed
            cross_source = (entry.get("standalone_source_by_std") or {}).get(std) if std != template_type else None
            if std != template_type and not cross_source:
                # 旧映射只有 standalone_table_name_by_std（表名）：按旧字段兼容
                old_cross_name = (entry.get("standalone_table_name_by_std") or {}).get(std)
                if old_cross_name:
                    cross_source = {"table_name": old_cross_name}
            if std != template_type and not cross_source:
                out[pid] = SourceTable(
                    reason=f"跨口径（{std}）无对应的单体章节映射，无法拉取",
                    status="no_source",
                )
                continue
            use_table_name = cross_source["table_name"] if cross_source else (
                entry.get("standalone_table_name"))
            out[pid] = read_source_table(
                note.table_data,
                consol_table=consol_table,
                table_name=use_table_name,
                title=entry.get("consol_title"),
                section_title=note.section_title,
                std=std,
                consol_section_id=section_id,
                standalone_section=note.note_section,
                source_provenance=note.last_sync_source,
                forced_table=forced.get(pid),
            )
    return out


async def confirmed_table_choices(
    db: AsyncSession, consol_project_id: UUID, year: int, section_id: str,
) -> dict[UUID, tuple[str, int, str]]:
    """合并项目某合并表在工作台确认的表对应：``{来源企业项目 id: (表名比较键, 同名第几张, 表名)}``。"""
    from app.models.consol_note_workbench_models import ConsolNoteTableMapping

    query = sa.select(ConsolNoteTableMapping).where(
        ConsolNoteTableMapping.project_id == consol_project_id,
        ConsolNoteTableMapping.year == year,
        ConsolNoteTableMapping.consol_section_id == section_id,
        ConsolNoteTableMapping.is_active == sa.true(),
        ConsolNoteTableMapping.confirmed_at.is_not(None),
    )
    try:
        # 保存点隔离：V287 未落库（开发服务器热重载不跑迁移）时退回自动认表，不能让整条拉数事务失效
        async with db.begin_nested():
            rows = (await db.execute(query)).scalars().all()
    except sa.exc.SQLAlchemyError as exc:
        logger.warning("读取工作台表对应失败，按自动认表处理 project=%s section=%s：%s", consol_project_id, section_id, exc)
        return {}
    return {r.entity_project_id: (r.source_table_key, int(r.source_table_ordinal), r.source_table_name or "")
            for r in rows}


async def scan_all_entities(
    db: AsyncSession,
    *,
    consol_project_id: UUID,
    section_id: str,
    year: int,
    template_type: str | None = None,
    tree: Any = None,
) -> list[dict[str, Any]]:
    """扫描企业树全部数据叶子的来源，返回含 hash 与读取状态的实体列表（``tree`` 传入已建好的企业树可省一次重建）。

    没读到来源行的企业（未生成 / 本期无此情形 / 读不出表）``rows`` 为空，由调用方
    决定是否参与分组；读取状态在 ``source_status``。
    """
    from app.services.consol_calc_basis import data_leaves
    from app.services.consol_tree_service import build_tree

    if tree is None:
        tree = await build_tree(db, consol_project_id)
    if tree is None:
        return []
    if template_type is None:
        template_type = await resolve_section_template_type(db, consol_project_id)

    leaves = [leaf for leaf in data_leaves(tree) if leaf.project_id is not None]
    sources = await load_source_tables(
        db, [leaf.project_id for leaf in leaves], section_id, year, template_type=template_type,
        consol_project_id=consol_project_id,
    )
    entities: list[dict[str, Any]] = []
    for leaf in leaves:
        source = sources.get(leaf.project_id)
        # R15 / ADR-11：只有 usable（status=found）的来源行才参与映射与 apply；
        # unreadable（金额列全未匹配）保留诊断但行置空，与 missing / not_applicable 同口径。
        usable = source is not None and source.usable
        rows = source.rows if usable else []
        entities.append({
            "node_key": leaf.node_key,
            "project_id": leaf.project_id,
            "company_name": getattr(leaf, "company_name", "") or "",
            "section_id": section_id,
            "rows": rows,
            "hash": compute_source_structure_hash(section_id, rows),
            "legacy_hash": compute_source_structure_hash_v1(section_id, rows),
            "source_status": source.to_status() if source is not None else {"status": "missing"},
        })
    return entities


# ═══════════════════════════════════════════════════════════════════════════════
# 5. Preview（R4.1 / D§四）
# ═══════════════════════════════════════════════════════════════════════════════


async def preview_detail_refresh(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    year: int,
    tree: Any = None,
) -> dict[str, Any]:
    """预览明细刷新——只读，不写数据，生成 preview_token。

    返回 ``{preview_token, section_id, year, groups, stale_entities, suggestions, template_binding}``
    """
    # 1. 扫描来源（只有读到来源行的企业参与分组与映射；其余在 entity_sources 里说明原因）
    scanned = await scan_all_entities(
        db, consol_project_id=project_id, section_id=section_id, year=year, tree=tree,
    )
    source_rows_by_entity = {
        e["node_key"]: extract_source_rows(e["rows"])
        for e in scanned if e.get("rows")
    }
    entities = [e for e in scanned if e["rows"]]
    entity_sources = _entity_source_report(scanned)
    groups = group_entities_by_structure(entities)

    # 2. 读取当前模板绑定
    binding = (await db.execute(
        sa.select(ConsolNoteTemplateBinding).where(
            ConsolNoteTemplateBinding.project_id == project_id,
            ConsolNoteTemplateBinding.section_id == section_id,
        )
    )).scalar_one_or_none()

    template_version_id: str | None = None
    template_rows: list[dict[str, Any]] = []
    if binding is not None:
        template_version_id = str(binding.template_version_id)
        from app.models.consol_note_mapping_models import ConsolNoteDetailTemplateVersion
        version = (await db.execute(
            sa.select(ConsolNoteDetailTemplateVersion).where(
                ConsolNoteDetailTemplateVersion.id == binding.template_version_id,
            )
        )).scalar_one_or_none()
        if version is not None and isinstance(version.rows, list):
            template_rows = version.rows

    # 3. 检测 stale 绑定（只读——标记在返回值中，不写数据库；实际 stale 标记在 confirm/apply 阶段）
    bindings_by_key = {
        b.entity_node_key: b
        for b in (await db.execute(
            sa.select(ConsolNoteMappingBinding).where(
                ConsolNoteMappingBinding.project_id == project_id,
                ConsolNoteMappingBinding.section_id == section_id,
            )
        )).scalars().all()
    }
    stale_entities: list[dict[str, Any]] = []
    for entity in entities:
        existing_binding = bindings_by_key.get(entity["node_key"])
        if existing_binding is not None:
            accepted_hashes = {entity["hash"], entity["legacy_hash"]}
            if existing_binding.bound_source_hash not in accepted_hashes:
                stale_entities.append({
                    "node_key": entity["node_key"],
                    "company_name": entity.get("company_name", ""),
                    "old_hash": existing_binding.bound_source_hash,
                    "new_hash": entity["hash"],
                    "status": "stale",
                })

    # 4. 读取历史映射
    history: list[dict[str, Any]] = []
    rules: list[Any] = []
    if template_version_id:
        rules = (await db.execute(
            sa.select(ConsolNoteMappingRule).where(
                ConsolNoteMappingRule.project_id == project_id,
                ConsolNoteMappingRule.section_id == section_id,
                ConsolNoteMappingRule.is_active == sa.true(),
            )
        )).scalars().all()
        for rule in rules:
            for m in (rule.mappings if isinstance(rule.mappings, list) else []):
                history.append({**m, "source_structure_hash": rule.source_structure_hash})

    # 5. 生成建议
    suggestions = suggest_template_rows(
        groups,
        existing_template_rows=template_rows,
        history_mappings=history,
    )

    # 5.5 标记可自动确认的建议（下推行 / 精确 / 别名 / 通用别名 / 历史，且有目标行）；其余都要人工看一眼
    for s in suggestions:
        s["auto_confirmable"] = is_auto_confirmable(s)
    # 6. 为每组标注映射状态
    for group in groups:
        group_hash = group["hash"]
        accepted_rule_hashes = {group_hash, *group.get("legacy_hashes", [])}
        # v2 规则优先；尚未升级的 v1 规则继续可读。
        existing_rule = next(
            (rule for rule in (rules if template_version_id else []) if rule.source_structure_hash == group_hash),
            None,
        )
        if existing_rule is None:
            existing_rule = next(
                (
                    rule for rule in (rules if template_version_id else [])
                    if rule.source_structure_hash in accepted_rule_hashes
                ),
                None,
            )
        if existing_rule is not None and str(existing_rule.template_version_id) == str(template_version_id):
            # 旧单表弹窗也必须回显已确认的浮动决定，否则重新确认会把浮动改回固定。
            from app.services.consol_note_mapping_rule_service import _matching_source_indexes
            group_rows = group["source_rows"]
            by_index = {i for m in existing_rule.mappings if m.get("mapping_action") == "float"
                        for i in _matching_source_indexes(m, group_rows)}
            for suggestion in suggestions:
                if suggestion.get("source_structure_hash") != group_hash:
                    continue
                indexes = _matching_source_indexes(suggestion, group_rows)
                if indexes and all(i in by_index for i in indexes):
                    suggestion.update(mapping_action="float", suggested_target=None, confidence=1.0,
                                      match_type="history", auto_confirmable=True)
                elif by_index.intersection(indexes):
                    # 混有同名固定行时让旧弹窗停在复核，避免覆盖部分浮动决定。
                    suggestion.update(suggested_target=None, auto_confirmable=False)
        group["has_rule"] = existing_rule is not None
        group["rule_id"] = str(existing_rule.id) if existing_rule else None
        # 所有企业都绑定到该规则且非 stale，才算整组已确认。
        stale_keys = {se["node_key"] for se in stale_entities}
        group["all_confirmed"] = (
            existing_rule is not None
            and all(
                entity["node_key"] not in stale_keys
                and (binding := bindings_by_key.get(entity["node_key"])) is not None
                and binding.status == "confirmed"
                and binding.rule_id == existing_rule.id
                for entity in group["entities"]
            )
        )

    auto_confirmable_count = sum(1 for s in suggestions if s["auto_confirmable"])
    needs_review_count = len(suggestions) - auto_confirmable_count

    # 7. 生成 preview_token
    token_data = {
        "project_id": str(project_id),
        "section_id": section_id,
        "year": year,
        "entity_hashes": {e["node_key"]: e["hash"] for e in entities},
        "template_version_id": template_version_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    preview_token = hashlib.sha256(
        json.dumps(token_data, sort_keys=True).encode()
    ).hexdigest()[:32] + secrets.token_hex(8)

    return {
        "preview_token": preview_token,
        "project_id": str(project_id),
        "section_id": section_id,
        "year": year,
        "template_version_id": template_version_id,
        "template_rows": template_rows,
        "groups": groups,
        "stale_entities": stale_entities,
        "suggestions": suggestions,
        "auto_confirmable_count": auto_confirmable_count,
        "needs_review_count": needs_review_count,
        "entity_count": len(entities),
        "group_count": len(groups),
        "stale_count": len(stale_entities),
        # 每家企业的来源读取状态（含未参与映射的企业及原因、未对上的列）
        "entity_sources": entity_sources,
        "missing_count": sum(1 for s in entity_sources if s["status"] != "found"),
        # 内部字段只供自动映射/并发校验；HTTP 预览路由过滤下划线键。
        "_token_data": token_data,
        "_source_rows_by_entity": source_rows_by_entity,
    }


def _entity_source_report(scanned: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """扫描结果 → 前端可读的逐企业来源状态。"""
    return [
        {
            "node_key": e["node_key"],
            "project_id": str(e["project_id"]),
            "company_name": e.get("company_name", ""),
            **(e.get("source_status") or {"status": "missing"}),
        }
        for e in scanned
    ]


async def suggest_template_for_section(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    year: int,
    tree: Any = None,
) -> dict[str, Any]:
    """模板行建议：以合并附注模板该表的行（顺序 / 行类型）为骨架，标出每行在子企业来源里出现的频率与金额；
    行的取舍与位置见 ``consol_note_detail_order.suggest_detail_rows``（别名 / 账龄档并进模板行，来源独有的明细行按来源
    位置放、替换紧跟的「……」占位行）。

    明细模板与合并附注模板同行序，「按公式填入」与明细映射写的才是同一批行。
    合并模板缺该表时退回按来源频率排序。
    """
    from app.services.consol_note_detail_order import suggest_detail_rows
    from app.services.consol_note_formula_service import find_table

    template_type = await resolve_section_template_type(db, project_id)
    scanned = await scan_all_entities(
        db, consol_project_id=project_id, section_id=section_id, year=year,
        template_type=template_type, tree=tree,
    )
    entities = [e for e in scanned if e["rows"]]
    groups = group_entities_by_structure(entities)
    return {
        "section_id": section_id,
        "entity_count": len(entities),
        "group_count": len(groups),
        "suggested_rows": suggest_detail_rows(find_table(template_type, section_id) or {},
                                              [entity["rows"] for entity in entities]),
        "entity_sources": _entity_source_report(scanned),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 上年同集团项目映射匹配（V200 spec: consol-note-mapping-reuse-and-reference-push）
# ═══════════════════════════════════════════════════════════════════════════════


async def find_previous_year_rules(
    db: AsyncSession,
    *,
    consol_project_id: UUID,
    section_id: str,
    source_structure_hash: str,
) -> list[dict[str, Any]]:
    """查找同集团上年项目的确认过的映射规则。

    ⚠ projects 表无 client_id 字段，按双条件定位同集团：
    1. 主条件：projects.client_name 精确匹配（同一审计客户名称相同）
    2. 辅条件：projects.ultimate_company_code 非空且一致（最终控制方代码）
    两个条件取 OR。

    步骤：
    1. 读当前项目的 client_name + ultimate_company_code
    2. 查满足双条件的其他合并项目，按 audit_period_end DESC 排序
    3. 在上年项目中查 section_id + source_structure_hash 匹配的 active rule

    返回 ``[{source_label, suggested_target, confidence, match_type}]``
    格式与 suggest_template_rows 的 suggestions 兼容，可直接传入 previous_year_suggestions。
    """
    from app.models.core import Project
    from app.models.consol_note_mapping_models import ConsolNoteMappingRule

    # 1. 读当前项目信息
    current = (await db.execute(
        sa.select(Project.client_name, Project.ultimate_company_code).where(
            Project.id == consol_project_id
        )
    )).one_or_none()
    if current is None:
        return []

    client_name, ultimate_code = current.client_name, current.ultimate_company_code

    # 2. 查同集团其他合并项目
    conditions = [
        Project.id != consol_project_id,
        Project.is_deleted == sa.false(),
    ]
    # 双条件 OR：client_name 或 ultimate_company_code
    or_clauses = [Project.client_name == client_name]
    if ultimate_code:
        or_clauses.append(
            sa.and_(
                Project.ultimate_company_code.isnot(None),
                Project.ultimate_company_code == ultimate_code,
            )
        )
    conditions.append(sa.or_(*or_clauses))

    peer_projects = (await db.execute(
        sa.select(Project.id).where(*conditions)
        .order_by(Project.audit_period_end.desc().nullslast())
        .limit(10)  # 性能限制：只查最近 10 个项目
    )).scalars().all()

    if not peer_projects:
        return []

    # 3. 查上年项目中匹配的 active rule
    rules = (await db.execute(
        sa.select(ConsolNoteMappingRule).where(
            ConsolNoteMappingRule.project_id.in_(peer_projects),
            ConsolNoteMappingRule.section_id == section_id,
            ConsolNoteMappingRule.source_structure_hash == source_structure_hash,
            ConsolNoteMappingRule.is_active == sa.true(),
        ).order_by(ConsolNoteMappingRule.confirmed_at.desc().nullslast())
        .limit(1)
    )).scalars().all()

    if not rules:
        return []

    rule = rules[0]
    mappings = rule.mappings if isinstance(rule.mappings, list) else []

    # 转换为 suggestions 格式
    suggestions: list[dict[str, Any]] = []
    for m in mappings:
        sl = str(m.get("source_label", "")).strip()
        target_row_id = m.get("target_row_id")
        if not sl or not target_row_id:
            continue
        if m.get("mapping_action") == "ignore":
            continue
        suggestions.append({
            "source_label": sl,
            "suggested_target": {
                "target_row_id": target_row_id,
                "canonical_name": m.get("canonical_name"),
            },
            "confidence": 0.88,
            "match_type": "previous_year",
            "candidates": [],
        })

    return suggestions
