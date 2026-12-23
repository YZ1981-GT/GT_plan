"""合并附注映射规则 CRUD、confirm_mapping 与 stale 检测 service（Phase 3 Task 15~21）。

spec: consol-note-detail-template-and-mapping

Service 只 flush 不 commit（router 层 commit）。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_mapping_models import (
    ConsolNoteDetailTemplateVersion,
    ConsolNoteMappingBinding,
    ConsolNoteMappingRule,
    ConsolNoteTemplateBinding,
)

logger = logging.getLogger(__name__)


# ─── 错误 ────────────────────────────────────────────────────────────────────


class MappingRuleError(Exception):
    def __init__(self, status: int, code: str, message: str, detail: Any = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.detail = detail


# ═══════════════════════════════════════════════════════════════════════════════
# 1. 映射规则 CRUD（Task 15）
# ═══════════════════════════════════════════════════════════════════════════════


async def create_rule(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    template_version_id: UUID,
    source_structure_hash: str,
    mappings: list[dict[str, Any]],
    confirmed_by: UUID | None = None,
) -> dict[str, Any]:
    """创建映射规则（v1）。"""
    _validate_hash(source_structure_hash)
    _validate_mappings(mappings)
    await _verify_template_version(db, template_version_id)

    rule = ConsolNoteMappingRule(
        project_id=project_id,
        section_id=section_id,
        template_version_id=template_version_id,
        source_structure_hash=source_structure_hash,
        version_number=1,
        mappings=mappings,
        confirmed_by=confirmed_by,
        confirmed_at=datetime.now(timezone.utc) if confirmed_by else None,
        is_active=True,
    )
    db.add(rule)
    await db.flush()
    return _rule_to_dict(rule)


async def upgrade_version(
    db: AsyncSession,
    rule_id: UUID,
    *,
    mappings: list[dict[str, Any]],
    confirmed_by: UUID | None = None,
) -> dict[str, Any]:
    """升版映射规则：停用旧版，创建新版。"""
    old = await _load_active_rule(db, rule_id)
    if old is None:
        raise MappingRuleError(404, "RULE_NOT_FOUND", "映射规则不存在或已停用")
    _validate_mappings(mappings)

    # 停用旧版
    old.is_active = False
    await db.flush()

    now = datetime.now(timezone.utc)
    new_rule = ConsolNoteMappingRule(
        project_id=old.project_id,
        section_id=old.section_id,
        template_version_id=old.template_version_id,
        source_structure_hash=old.source_structure_hash,
        version_number=old.version_number + 1,
        mappings=mappings,
        agg_options=old.agg_options,
        confirmed_by=confirmed_by,
        confirmed_at=now if confirmed_by else None,
        is_active=True,
    )
    db.add(new_rule)
    await db.flush()

    # 更新引用旧规则的绑定 → 指向新规则
    bindings = (await db.execute(
        sa.select(ConsolNoteMappingBinding).where(
            ConsolNoteMappingBinding.rule_id == old.id,
        )
    )).scalars().all()
    for b in bindings:
        b.rule_id = new_rule.id
    if bindings:
        await db.flush()

    return _rule_to_dict(new_rule)


async def deactivate_rule(
    db: AsyncSession,
    rule_id: UUID,
) -> dict[str, Any]:
    """停用映射规则（不物理删除）。"""
    rule = await _load_active_rule(db, rule_id)
    if rule is None:
        raise MappingRuleError(404, "RULE_NOT_FOUND", "映射规则不存在或已停用")
    rule.is_active = False
    await db.flush()
    return {"id": str(rule_id), "deactivated": True}


async def get_rule_versions(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    source_structure_hash: str | None = None,
) -> list[dict[str, Any]]:
    """获取规则版本历史（含已停用）。"""
    q = sa.select(ConsolNoteMappingRule).where(
        ConsolNoteMappingRule.project_id == project_id,
        ConsolNoteMappingRule.section_id == section_id,
    )
    if source_structure_hash:
        q = q.where(ConsolNoteMappingRule.source_structure_hash == source_structure_hash)
    q = q.order_by(ConsolNoteMappingRule.version_number.desc())
    result = await db.execute(q)
    return [_rule_to_dict(r) for r in result.scalars().all()]


async def get_active_rules(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str | None = None,
) -> list[dict[str, Any]]:
    """列出项目的活跃规则。"""
    q = sa.select(ConsolNoteMappingRule).where(
        ConsolNoteMappingRule.project_id == project_id,
        ConsolNoteMappingRule.is_active == sa.true(),
    )
    if section_id:
        q = q.where(ConsolNoteMappingRule.section_id == section_id)
    q = q.order_by(ConsolNoteMappingRule.section_id, ConsolNoteMappingRule.version_number.desc())
    result = await db.execute(q)
    return [_rule_to_dict(r) for r in result.scalars().all()]


async def get_active_rule_for_hash(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    source_structure_hash: str,
    legacy_hashes: list[str] | None = None,
) -> ConsolNoteMappingRule | None:
    """按 v2 指纹查活跃规则；没有时兼容读取给定的 v1 指纹。"""
    base = (
        ConsolNoteMappingRule.project_id == project_id,
        ConsolNoteMappingRule.section_id == section_id,
        ConsolNoteMappingRule.is_active == sa.true(),
    )
    exact = (await db.execute(
        sa.select(ConsolNoteMappingRule).where(
            *base,
            ConsolNoteMappingRule.source_structure_hash == source_structure_hash,
        ).order_by(ConsolNoteMappingRule.version_number.desc()).limit(1)
    )).scalar_one_or_none()
    if exact is not None:
        return exact
    compatible = sorted({value for value in (legacy_hashes or []) if value and value != source_structure_hash})
    if not compatible:
        return None
    return (await db.execute(
        sa.select(ConsolNoteMappingRule).where(
            *base,
            ConsolNoteMappingRule.source_structure_hash.in_(compatible),
        ).order_by(ConsolNoteMappingRule.version_number.desc()).limit(1)
    )).scalar_one_or_none()


# ═══════════════════════════════════════════════════════════════════════════════
# 2. confirm_mapping（Task 17~20）
# ═══════════════════════════════════════════════════════════════════════════════


async def confirm_mapping(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    year: int,
    template_version_id: UUID,
    source_structure_hash: str,
    mappings: list[dict[str, Any]],
    entity_node_keys: list[dict[str, Any]],
    excluded_node_keys: list[str] | None = None,
    confirmed_by: UUID | None = None,
    preview_token: str | None = None,
    current_entity_hashes: dict[str, str] | None = None,
    source_rows_by_entity: dict[str, list[dict[str, Any]]] | None = None,
    legacy_hashes: list[str] | None = None,
    agg_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """确认映射——校验 + 写规则 + 批量绑定。

    Args:
        entity_node_keys: ``[{node_key, project_id, hash}]`` 要绑定的企业列表（可另带 ``company_name`` / ``source_table``，
            只用于报错定位）
        excluded_node_keys: 排除的企业 node_key 列表
        current_entity_hashes: ``{node_key: current_hash}``，用于 409 校验
        source_rows_by_entity: 服务端现读的逐企业来源结构行；提供时校验每行恰好处理一次
        legacy_hashes: 当前 v2 结构组对应的 v1 指纹，仅用于接管存量规则
    """
    _validate_hash(source_structure_hash)
    compatible_hashes = sorted({value for value in (legacy_hashes or []) if value != source_structure_hash})
    for compatible_hash in compatible_hashes:
        _validate_hash(compatible_hash)
    _validate_mappings(mappings)
    excluded = set(excluded_node_keys or [])
    if source_rows_by_entity is not None:
        _validate_source_coverage(mappings, source_rows_by_entity, excluded)
    version = await _verify_template_version(db, template_version_id)
    row_ids = {str(r.get("target_row_id") or "") for r in (version.rows or [])}
    invalid = [str(m["target_row_id"]) for m in mappings
               if m["mapping_action"] in ("map", "map_merge") and str(m["target_row_id"]) not in row_ids]
    if invalid:
        raise MappingRuleError(400, "INVALID_TARGET_ROW", "固定映射目标行不属于当前模板，请重新选择",
                               {"target_row_ids": invalid[:20]})
    if source_rows_by_entity is not None:
        _check_total_double_claims(section_id, mappings, source_rows_by_entity, excluded, version.rows or [],
                                   {str(ent.get("node_key") or ""): ent for ent in entity_node_keys})

    # 校验模板版本与项目绑定一致
    binding = (await db.execute(
        sa.select(ConsolNoteTemplateBinding).where(
            ConsolNoteTemplateBinding.project_id == project_id,
            ConsolNoteTemplateBinding.section_id == section_id,
        )
    )).scalar_one_or_none()
    if binding is not None and str(binding.template_version_id) != str(template_version_id):
        raise MappingRuleError(
            409, "TEMPLATE_VERSION_CONFLICT",
            "模板版本已变化，请重新预览",
            {"bound": str(binding.template_version_id), "requested": str(template_version_id)},
        )

    # 校验来源结构是否在 preview 后变化（客户端辅助校验）
    # ⚠ current_entity_hashes 由客户端传入，非服务端权威值。恶意用户可伪造使校验跳过，
    # 但后果仅是自身项目数据不一致（不影响他人）。服务端权威校验在 apply 阶段的
    # preview_entity_hashes 检查中（apply 会重新读 DB 计算真实 hash）。
    if current_entity_hashes:
        for ent in entity_node_keys:
            nk = ent["node_key"]
            current = current_entity_hashes.get(nk)
            if current and current != source_structure_hash:
                raise MappingRuleError(
                    409, "SOURCE_STRUCTURE_CONFLICT",
                    f"企业 {nk} 的来源结构已变化，请重新预览",
                    {"node_key": nk, "expected": source_structure_hash, "actual": current},
                )

    # 查找或创建规则。精确 v2 命中按原语义升版；v1 兼容命中只接管本组，
    # 不能把同一 v1 指纹下、但 v2 selector 结构不同的其他企业一起迁移。
    existing = await get_active_rule_for_hash(
        db, project_id=project_id, section_id=section_id,
        source_structure_hash=source_structure_hash,
        legacy_hashes=compatible_hashes,
    )
    existing_is_legacy = existing is not None and existing.source_structure_hash != source_structure_hash
    legacy_rule = existing if existing_is_legacy else None
    now = datetime.now(timezone.utc)
    if existing is not None and not existing_is_legacy:
        # 精确 v2 升版：停用旧版，将同一 v2 规则的其他绑定迁移到新版。
        old_rule_id = existing.id
        existing.is_active = False
        await db.flush()
        rule = ConsolNoteMappingRule(
            project_id=project_id,
            section_id=section_id,
            template_version_id=template_version_id,
            source_structure_hash=source_structure_hash,
            version_number=existing.version_number + 1,
            mappings=mappings,
            # 三档汇总选项：显式给了就写，没给沿用旧规则的（升版不清空已存的汇总设置）
            agg_options=agg_options if agg_options is not None else existing.agg_options,
            confirmed_by=confirmed_by,
            confirmed_at=now,
            is_active=True,
        )
        db.add(rule)
        await db.flush()
        incoming_keys = {ent["node_key"] for ent in entity_node_keys}
        orphan_bindings = (await db.execute(
            sa.select(ConsolNoteMappingBinding).where(
                ConsolNoteMappingBinding.rule_id == old_rule_id,
            )
        )).scalars().all()
        for orphan in orphan_bindings:
            if orphan.entity_node_key not in incoming_keys:
                orphan.rule_id = rule.id
        if orphan_bindings:
            await db.flush()
    else:
        rule = ConsolNoteMappingRule(
            project_id=project_id,
            section_id=section_id,
            template_version_id=template_version_id,
            source_structure_hash=source_structure_hash,
            version_number=1,
            mappings=mappings,
            agg_options=agg_options,
            confirmed_by=confirmed_by,
            confirmed_at=now,
            is_active=True,
        )
        db.add(rule)
        await db.flush()

    # 批量绑定
    bound_count = 0
    excluded_count = 0
    for ent in entity_node_keys:
        nk = ent["node_key"]
        if nk in excluded:
            excluded_count += 1
            # 标记 excluded
            existing_binding = (await db.execute(
                sa.select(ConsolNoteMappingBinding).where(
                    ConsolNoteMappingBinding.project_id == project_id,
                    ConsolNoteMappingBinding.section_id == section_id,
                    ConsolNoteMappingBinding.entity_node_key == nk,
                )
            )).scalar_one_or_none()
            if existing_binding is not None:
                existing_binding.status = "excluded"
                await db.flush()
            continue

        entity_pid = UUID(ent["project_id"]) if isinstance(ent["project_id"], str) else ent["project_id"]
        entity_hash = ent.get("hash", source_structure_hash)

        existing_binding = (await db.execute(
            sa.select(ConsolNoteMappingBinding).where(
                ConsolNoteMappingBinding.project_id == project_id,
                ConsolNoteMappingBinding.section_id == section_id,
                ConsolNoteMappingBinding.entity_node_key == nk,
            )
        )).scalar_one_or_none()

        if existing_binding is not None:
            existing_binding.rule_id = rule.id
            existing_binding.bound_source_hash = entity_hash
            existing_binding.status = "confirmed"
            existing_binding.bound_at = now
        else:
            db.add(ConsolNoteMappingBinding(
                project_id=project_id,
                section_id=section_id,
                entity_node_key=nk,
                entity_project_id=entity_pid,
                rule_id=rule.id,
                bound_source_hash=entity_hash,
                status="confirmed",
                bound_at=now,
            ))
        bound_count += 1

    await db.flush()
    if legacy_rule is not None:
        remaining = int((await db.execute(
            sa.select(sa.func.count()).select_from(ConsolNoteMappingBinding).where(
                ConsolNoteMappingBinding.rule_id == legacy_rule.id,
            )
        )).scalar_one())
        if remaining == 0:
            legacy_rule.is_active = False
            await db.flush()

    return {
        "action": "confirmed",
        "rule_id": str(rule.id),
        "version_number": rule.version_number,
        "bound_count": bound_count,
        "excluded_count": excluded_count,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 3. stale 检测（Task 18）
# ═══════════════════════════════════════════════════════════════════════════════


async def detect_stale_bindings(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str,
    current_hashes: dict[str, str],
) -> list[dict[str, Any]]:
    """比较所有绑定的 bound_source_hash 与当前 hash，批量标记 stale。

    Args:
        current_hashes: ``{entity_node_key: current_source_structure_hash}``

    Returns:
        变为 stale 的绑定列表
    """
    bindings = (await db.execute(
        sa.select(ConsolNoteMappingBinding).where(
            ConsolNoteMappingBinding.project_id == project_id,
            ConsolNoteMappingBinding.section_id == section_id,
            ConsolNoteMappingBinding.status == "confirmed",
        )
    )).scalars().all()

    stale_list: list[dict[str, Any]] = []
    for b in bindings:
        current = current_hashes.get(b.entity_node_key)
        if current is None:
            # 企业不再在合并范围内——跳过，不标 stale。
            # 该企业的绑定在 apply 时自然不会参与汇总（只处理 confirmed 绑定 + 当前范围内的企业）。
            continue
        if current != b.bound_source_hash:
            b.status = "stale"
            stale_list.append({
                "entity_node_key": b.entity_node_key,
                "old_hash": b.bound_source_hash,
                "new_hash": current,
            })

    if stale_list:
        await db.flush()
    return stale_list


async def get_binding_status_summary(
    db: AsyncSession,
    *,
    project_id: UUID,
    section_id: str | None = None,
) -> list[dict[str, Any]]:
    """获取绑定状态汇总。"""
    q = sa.select(ConsolNoteMappingBinding).where(
        ConsolNoteMappingBinding.project_id == project_id,
    )
    if section_id:
        q = q.where(ConsolNoteMappingBinding.section_id == section_id)
    bindings = (await db.execute(q)).scalars().all()
    return [_binding_to_dict(b) for b in bindings]


# ─── 内部辅助 ────────────────────────────────────────────────────────────────


def _validate_hash(h: str) -> None:
    if not h or len(h) != 64:
        raise MappingRuleError(400, "INVALID_HASH", "source_structure_hash 必须是 64 位十六进制")
    try:
        int(h, 16)
    except ValueError:
        raise MappingRuleError(400, "INVALID_HASH", "source_structure_hash 必须是 64 位十六进制")


def _validate_mappings(mappings: list[dict[str, Any]]) -> None:
    if not isinstance(mappings, list):
        raise MappingRuleError(400, "INVALID_MAPPINGS", "mappings 必须是数组")
    valid_actions = {"map", "map_merge", "create", "ignore", "float"}
    for i, m in enumerate(mappings):
        if not isinstance(m, dict):
            raise MappingRuleError(400, "INVALID_MAPPING", f"第 {i+1} 条映射不是对象")
        action = m.get("mapping_action", "")
        if action not in valid_actions:
            raise MappingRuleError(400, "INVALID_ACTION", f"第 {i+1} 条映射 action '{action}' 无效，允许 {valid_actions}")
        if action == "ignore" and not m.get("ignore_reason"):
            raise MappingRuleError(400, "MISSING_IGNORE_REASON", f"第 {i+1} 条映射 action=ignore 必须提供 ignore_reason")
        if action in ("map", "map_merge") and not m.get("target_row_id"):
            raise MappingRuleError(400, "MISSING_TARGET", f"第 {i+1} 条映射 action={action} 必须提供 target_row_id")
        if action == "float" and m.get("target_row_id"):
            raise MappingRuleError(400, "FLOAT_HAS_TARGET", f"第 {i+1} 条映射为浮动保留，不能填写目标行")
        occurrence = m.get("source_occurrence")
        if occurrence is not None and (not isinstance(occurrence, int) or isinstance(occurrence, bool) or occurrence < 0):
            raise MappingRuleError(400, "INVALID_OCCURRENCE",
                                   f"第 {i+1} 条映射 source_occurrence 必须是从 0 起的整数（同名行的第几次出现）")
        _validate_group(i, m)


def _validate_group(i: int, m: dict[str, Any]) -> None:
    """同名行按分组取行（spec note-chain-followup-optimizations R3）：``source_group`` 是来源分组键（字符串，顶层为空串），
    ``source_group_occurrence`` 是组内第几行；与按第几次出现取行（``source_occurrence``）二选一。"""
    group, occurrence = m.get("source_group"), m.get("source_group_occurrence")
    if group is None:
        if occurrence is not None:
            raise MappingRuleError(400, "INVALID_GROUP", f"第 {i+1} 条映射给了 source_group_occurrence 却没有 source_group")
        return
    if not isinstance(group, str) or len(group) > 500:
        raise MappingRuleError(400, "INVALID_GROUP", f"第 {i+1} 条映射 source_group 必须是不超过 500 字的字符串")
    if m.get("source_occurrence") is not None:
        raise MappingRuleError(400, "INVALID_GROUP",
                               f"第 {i+1} 条映射 source_group 与 source_occurrence 只能给一个（按分组或按第几次出现取行）")
    if occurrence is not None and (not isinstance(occurrence, int) or isinstance(occurrence, bool) or occurrence < 0):
        raise MappingRuleError(400, "INVALID_GROUP", f"第 {i+1} 条映射 source_group_occurrence 必须是从 0 起的整数")


def _matching_source_indexes(mapping: dict[str, Any], rows: list[dict[str, Any]]) -> list[int]:
    """按 apply 同一 selector 语义返回命中的来源行下标。"""
    label = str(mapping.get("source_label") or "").strip()
    matched = [i for i, row in enumerate(rows) if str(row.get("label") or "").strip() == label]
    group = mapping.get("source_group")
    group_occurrence = mapping.get("source_group_occurrence")
    occurrence = mapping.get("source_occurrence")
    if isinstance(group, str):
        matched = [
            i for i in matched
            if str(rows[i].get("group") or "") == group
            and (not isinstance(group_occurrence, int) or rows[i].get("group_occurrence") == group_occurrence)
        ]
    elif isinstance(occurrence, int) and not isinstance(occurrence, bool):
        matched = [i for i in matched if rows[i].get("occurrence") == occurrence]
    if not matched and mapping.get("target_row_id"):
        target = str(mapping["target_row_id"])
        matched = [i for i, row in enumerate(rows) if str(row.get("_pushed_row_id") or "") == target]
    return matched


def _row_ref(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "label": row.get("label"),
        "occurrence": row.get("occurrence"),
        "group": row.get("group"),
        "group_occurrence": row.get("group_occurrence"),
    }


def _validate_source_coverage(
    mappings: list[dict[str, Any]],
    source_rows_by_entity: dict[str, list[dict[str, Any]]],
    excluded: set[str],
) -> None:
    """确认规则必须对每家企业的当前来源行闭合，且合并语义显式。

    结构指纹为兼容存量会忽略分组/出现序，因此这里逐企业校验真实行，防止同 hash 下规则
    只覆盖其中一种分组结构而静默漏数。
    """
    for node_key, rows in source_rows_by_entity.items():
        if node_key in excluded:
            continue
        claims: dict[int, list[int]] = {i: [] for i in range(len(rows))}
        target_sources: dict[str, set[int]] = {}
        target_actions: dict[str, set[str]] = {}
        for mapping_index, mapping in enumerate(mappings):
            action = str(mapping.get("mapping_action") or "")
            if action == "create":
                raise MappingRuleError(
                    400, "UNSUPPORTED_CREATE_MAPPING",
                    "确认映射前请先在明细模板中创建目标行；规则不能在 apply 阶段临时建行",
                    {"node_key": node_key, "mapping_index": mapping_index},
                )
            matched = _matching_source_indexes(mapping, rows)
            if not matched:
                raise MappingRuleError(
                    400, "SOURCE_SELECTOR_NOT_FOUND",
                    f"企业 {node_key} 的第 {mapping_index + 1} 条映射找不到来源行，请重新预览",
                    {"node_key": node_key, "mapping_index": mapping_index, "mapping": mapping},
                )
            for source_index in matched:
                if action == "float" and rows[source_index].get("row_type") in ("header", "total", "subtotal"):
                    raise MappingRuleError(400, "INVALID_FLOAT_ROW", "标题、合计和小计不能作为浮动明细",
                                           {"node_key": node_key, "row": _row_ref(rows[source_index])})
                claims[source_index].append(mapping_index)
            if action in {"map", "map_merge"}:
                target = str(mapping.get("target_row_id") or "")
                target_sources.setdefault(target, set()).update(matched)
                target_actions.setdefault(target, set()).add(action)

        missing = [_row_ref(rows[i]) for i, owners in claims.items() if not owners]
        duplicate = [
            {**_row_ref(rows[i]), "mapping_indexes": owners}
            for i, owners in claims.items() if len(owners) > 1
        ]
        if missing or duplicate:
            raise MappingRuleError(
                400, "SOURCE_ROWS_NOT_CLOSED",
                f"企业 {node_key} 的来源行未完整处理：漏 {len(missing)} 行、重复 {len(duplicate)} 行",
                {"node_key": node_key, "missing": missing[:20], "duplicate": duplicate[:20]},
            )
        implicit = [
            target for target, sources in target_sources.items()
            if len(sources) > 1 and target_actions.get(target) != {"map_merge"}
        ]
        if implicit:
            raise MappingRuleError(
                400, "IMPLICIT_MERGE",
                "多条来源行汇入同一目标行时必须全部选择“合并映射”",
                {"node_key": node_key, "target_row_ids": implicit[:20]},
            )


def _check_total_double_claims(
    section_id: str,
    mappings: list[dict[str, Any]],
    source_rows_by_entity: dict[str, list[dict[str, Any]]],
    excluded: set[str],
    template_rows: list[dict[str, Any]],
    entities: dict[str, dict[str, Any]],
) -> None:
    """同一企业来源表里的合计 / 小计行与它包含的行不能映射进同一目标行（R4.3；否则来源合计重复计入金额，R6.2）。

    包含关系按 ``consol_note_source_overlap.covered_rows``（合计构成逐层展开）；浮动保留不进目标行，不在此列。
    """
    from app.services.consol_note_source_overlap import covered_rows

    names = {str(r.get("target_row_id") or ""): str(r.get("canonical_name") or "") for r in template_rows}
    conflicts: list[dict[str, Any]] = []
    for node_key, rows in source_rows_by_entity.items():
        covers = covered_rows(rows) if node_key not in excluded else {}
        claimed: dict[str, set[int]] = {}
        for mapping in mappings:
            if covers and mapping.get("mapping_action") in ("map", "map_merge"):
                claimed.setdefault(str(mapping.get("target_row_id") or ""), set()).update(
                    _matching_source_indexes(mapping, rows))
        for target, indexes in claimed.items():
            for total in sorted(i for i in indexes if i in covers):
                inner = sorted(indexes & covers[total])
                if inner:
                    entity = entities.get(node_key) or {}
                    conflicts.append({
                        "node_key": node_key, "company_name": entity.get("company_name") or "",
                        "source_table": entity.get("source_table") or "", "target_row_id": target,
                        "target_name": names.get(target, ""), "total_row": _row_ref(rows[total]),
                        "covered_rows": [_row_ref(rows[i]) for i in inner],
                    })
    if not conflicts:
        return
    first = conflicts[0]
    table = f"来源表「{first['source_table']}」" if first["source_table"] else "来源表"
    inner = "、".join(f"「{row['label']}」" for row in first["covered_rows"][:3])
    more = f"（共 {len(conflicts)} 处）" if len(conflicts) > 1 else ""
    raise MappingRuleError(
        400, "SOURCE_TOTAL_DOUBLE_CLAIM",
        f"合并表 {section_id}：企业「{first['company_name'] or first['node_key']}」{table}的「{first['total_row']['label']}」"
        f"包含{inner}，它们同时映射到目标行「{first['target_name'] or first['target_row_id']}」，来源合计会重复计入金额{more}。"
        f"请把明细行改为浮动保留或映射到对应的明细目标行，或把「{first['total_row']['label']}」改为忽略",
        {"conflicts": conflicts[:20]},
    )


async def _verify_template_version(db: AsyncSession, vid: UUID) -> ConsolNoteDetailTemplateVersion:
    v = (await db.execute(
        sa.select(ConsolNoteDetailTemplateVersion).where(
            ConsolNoteDetailTemplateVersion.id == vid,
        )
    )).scalar_one_or_none()
    if v is None:
        raise MappingRuleError(404, "VERSION_NOT_FOUND", "模板版本不存在")
    return v


async def _load_active_rule(db: AsyncSession, rule_id: UUID) -> ConsolNoteMappingRule | None:
    return (await db.execute(
        sa.select(ConsolNoteMappingRule).where(
            ConsolNoteMappingRule.id == rule_id,
            ConsolNoteMappingRule.is_active == sa.true(),
        )
    )).scalar_one_or_none()


def _rule_to_dict(r: ConsolNoteMappingRule) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "project_id": str(r.project_id),
        "section_id": r.section_id,
        "template_version_id": str(r.template_version_id),
        "source_structure_hash": r.source_structure_hash,
        "version_number": r.version_number,
        "mappings": r.mappings if isinstance(r.mappings, list) else [],
        "agg_options": r.agg_options if isinstance(r.agg_options, dict) else None,
        "confirmed_by": str(r.confirmed_by) if r.confirmed_by else None,
        "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
        "is_active": r.is_active,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _binding_to_dict(b: ConsolNoteMappingBinding) -> dict[str, Any]:
    return {
        "id": str(b.id),
        "project_id": str(b.project_id),
        "section_id": b.section_id,
        "entity_node_key": b.entity_node_key,
        "entity_project_id": str(b.entity_project_id),
        "rule_id": str(b.rule_id),
        "bound_source_hash": b.bound_source_hash,
        "status": b.status,
        "bound_at": b.bound_at.isoformat() if b.bound_at else None,
    }
