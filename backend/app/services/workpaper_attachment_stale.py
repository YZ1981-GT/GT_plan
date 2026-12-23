"""底稿关联附件 — stale 失效信息（Req6）。

spec: attachment-workpaper-linkage-convergence Task 6.1

分级：
  - definite：该底稿作为 source 的 evidence_refs 已 inactive，或关联附件侧 ref 已 inactive，
    或关联附件已有更新版本而本底稿仍关联旧版本（读取时现算，见 ``_superseded_attachments``）
  - conservative：仅 working_paper.prefill_stale（无明确 ref 失效行）
fail-open：查询失败返回 None（不附加 stale_info）。
"""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_SOURCE_TYPES_WP = ("working_paper", "wp", "workpaper")
_SAFE_ID = re.compile(r"^[0-9a-fA-F-]{36}$")


def _sql_in_strings(values: list[str]) -> str:
    """仅允许 UUID 形态字符串，拼成 ``('a','b')``；空则 ``(NULL)``（永不命中）。"""
    cleaned = [v for v in values if isinstance(v, str) and _SAFE_ID.match(v)]
    if not cleaned:
        return "(NULL)"
    return "(" + ",".join(f"'{v}'" for v in cleaned) + ")"


async def build_stale_info(
    db: AsyncSession,
    *,
    wp_id: UUID,
    attachment_ids: list[str],
    wp_meta: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """构造 additive ``stale_info``；无失效时返回 has_stale=false；失败返回 None。

    ``wp_meta`` 可选（``AttachmentService._resolve_wp_meta``），避免重复查 WorkingPaper。
    """
    try:
        from app.models.core import Project
        from app.models.workpaper_models import WorkingPaper

        if wp_meta is not None and wp_meta.get("project_id") is not None:
            project_id = wp_meta["project_id"]
            prefill_stale = bool(wp_meta.get("prefill_stale"))
            audit_year = wp_meta.get("audit_year")
        else:
            row = (
                await db.execute(
                    sa.select(
                        WorkingPaper.project_id,
                        WorkingPaper.prefill_stale,
                        Project.audit_year,
                    )
                    .join(Project, Project.id == WorkingPaper.project_id)
                    .where(WorkingPaper.id == wp_id)
                )
            ).first()
            if row is None:
                return {
                    "has_stale": False,
                    "level": None,
                    "items": [],
                    "project_id": None,
                }
            project_id, prefill_stale, audit_year = row[0], bool(row[1]), row[2]

        items: list[dict[str, Any]] = []

        try:
            items.extend(
                await _inactive_refs_from_wp(
                    db,
                    project_id=project_id,
                    audit_year=audit_year,
                    wp_id=wp_id,
                )
            )
            if attachment_ids:
                items.extend(
                    await _inactive_refs_to_attachments(
                        db,
                        project_id=project_id,
                        audit_year=audit_year,
                        attachment_ids=attachment_ids,
                    )
                )
        except Exception:
            logger.warning(
                "event=awp_stale_refs_query_fail_open wp_id=%s",
                wp_id,
                exc_info=True,
            )

        if attachment_ids:
            try:
                items.extend(await _superseded_attachments(db, attachment_ids))
            except Exception:
                logger.warning(
                    "event=awp_stale_superseded_fail_open wp_id=%s",
                    wp_id,
                    exc_info=True,
                )

        seen: set[str] = set()
        deduped: list[dict[str, Any]] = []
        for it in items:
            key = f"{it.get('kind')}:{it.get('id')}"
            if key in seen:
                continue
            seen.add(key)
            deduped.append(it)

        has_definite = len(deduped) > 0
        if has_definite:
            return {
                "has_stale": True,
                "level": "definite",
                "items": deduped[:50],
                "project_id": str(project_id),
            }
        if prefill_stale:
            return {
                "has_stale": True,
                "level": "conservative",
                "items": [
                    {
                        "kind": "prefill",
                        "id": str(wp_id),
                        "reason": "prefill_stale",
                        "label": "底稿预填/依赖已标脏（保守提示）",
                    }
                ],
                "project_id": str(project_id),
            }
        return {
            "has_stale": False,
            "level": None,
            "items": [],
            "project_id": str(project_id),
        }
    except Exception:
        logger.warning("event=awp_stale_fail_open wp_id=%s", wp_id, exc_info=True)
        return None


async def _superseded_attachments(db: AsyncSession, attachment_ids: list[str]) -> list[dict[str, Any]]:
    """本底稿关联的附件已有更新版本，而本底稿没有关联到最新版本。

    旧版本链里新版本 / 版本回退都是同链新行，底稿的关联仍挂在旧行上（``attachment.version_replaced``
    事件写进治理事件箱，但事件箱没有消费者），所以在读取时现算。同链 = 同项目 + 同文件名 + 同
    reference（含空值），与 ``AttachmentService._resolve_version_chain`` 同口径。
    """
    from sqlalchemy.orm import aliased

    from app.models.attachment_models import Attachment

    valid = [UUID(v) for v in attachment_ids if isinstance(v, str) and _SAFE_ID.match(v)]
    linked = set(valid)
    # 只对查询截断：底稿附件视图每次读取都现算，IN 列表封顶 100 控制开销（与 _inactive_refs_to_attachments
    # 同上限）；「新版本是否也已关联」要按全部关联判，否则第 101 个起的新版本不算已关联、旧版本被误报
    ids = valid[:100]
    if not ids:
        return []
    newer = aliased(Attachment)
    same_chain = sa.and_(
        newer.project_id == Attachment.project_id,
        newer.file_name == Attachment.file_name,
        sa.or_(
            sa.and_(newer.reference_id.is_(None), Attachment.reference_id.is_(None)),
            newer.reference_id == Attachment.reference_id,
        ),
        sa.or_(
            sa.and_(newer.reference_type.is_(None), Attachment.reference_type.is_(None)),
            newer.reference_type == Attachment.reference_type,
        ),
        newer.version > Attachment.version,
        newer.is_deleted == sa.false(),
    )
    rows = (
        await db.execute(
            sa.select(Attachment.id, Attachment.file_name, Attachment.version, newer.id, newer.version)
            .join(newer, same_chain)
            .where(Attachment.id.in_(ids), Attachment.is_deleted == sa.false())
        )
    ).all()
    latest: dict[UUID, tuple[str, int, UUID, int]] = {}
    for old_id, name, version, new_id, new_version in rows:
        current = latest.get(old_id)
        if current is None or new_version > current[3]:
            latest[old_id] = (name, version, new_id, new_version)
    return [
        {
            "kind": "attachment",
            "id": str(old_id),
            "reason": "attachment_superseded",
            "label": f"关联附件「{name}」已有第 {new_version} 版，本底稿仍关联第 {version} 版，请核对是否改为关联新版本",
        }
        for old_id, (name, version, new_id, new_version) in latest.items()
        if new_id not in linked
    ]


async def _inactive_refs_from_wp(
    db: AsyncSession,
    *,
    project_id: UUID,
    audit_year: int | None,
    wp_id: UUID,
) -> list[dict[str, Any]]:
    """query_refs_from_source 语义：source=底稿 且 status=inactive。"""
    # source_type 为固定白名单，非用户输入
    stype_sql = "(" + ",".join(f"'{t}'" for t in _SOURCE_TYPES_WP) + ")"
    year_clause = "AND audit_year = :yr" if audit_year is not None else ""
    params: dict[str, Any] = {"pid": str(project_id), "sid": str(wp_id)}
    if audit_year is not None:
        params["yr"] = int(audit_year)

    rows = (
        await db.execute(
            sa.text(
                f"""
                SELECT id, evidence_type, evidence_id, label, status
                FROM evidence_refs
                WHERE project_id = :pid
                  {year_clause}
                  AND source_type IN {stype_sql}
                  AND source_id = :sid
                  AND status = 'inactive'
                ORDER BY created_at DESC
                LIMIT 30
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "kind": "evidence_ref",
            "id": str(r["id"]),
            "evidence_id": str(r["evidence_id"]),
            "evidence_type": r["evidence_type"],
            "reason": "ref_inactive",
            "label": r["label"] or "证据引用已失效",
        }
        for r in rows
    ]


async def _inactive_refs_to_attachments(
    db: AsyncSession,
    *,
    project_id: UUID,
    audit_year: int | None,
    attachment_ids: list[str],
) -> list[dict[str, Any]]:
    eids_sql = _sql_in_strings(attachment_ids[:100])
    if eids_sql == "(NULL)":
        return []
    year_clause = "AND audit_year = :yr" if audit_year is not None else ""
    params: dict[str, Any] = {"pid": str(project_id)}
    if audit_year is not None:
        params["yr"] = int(audit_year)

    rows = (
        await db.execute(
            sa.text(
                f"""
                SELECT id, evidence_type, evidence_id, label, status
                FROM evidence_refs
                WHERE project_id = :pid
                  {year_clause}
                  AND evidence_id IN {eids_sql}
                  AND status = 'inactive'
                ORDER BY created_at DESC
                LIMIT 30
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "kind": "evidence_ref",
            "id": str(r["id"]),
            "evidence_id": str(r["evidence_id"]),
            "evidence_type": r["evidence_type"],
            "reason": "attachment_ref_inactive",
            "label": r["label"] or "关联附件证据引用已失效",
        }
        for r in rows
    ]
