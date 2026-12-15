"""合并附注明细映射规则模板（spec consol-note-mapping-workbench 任务 6 / R5）。

共享范围：``personal`` 仅自己；``team`` 所属合并项目（``owner_project_id``）的成员可见，成员在自己参与的
其他合并项目里也能引用（引用 = 作为预设套到工作台，不落库）。修改、删除只限所有者或管理员。
成员判定复用公式模板的 ``Viewer``（``project_users`` 未删除行），与公式模板共享口径一致。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_mapping_models import TEMPLATE_TYPES
from app.models.consol_note_workbench_models import (
    MAPPING_TEMPLATE_SHARE_SCOPES,
    SHARE_SCOPE_LABELS,
    ConsolNoteMappingTemplate,
)
from app.services.consol_note_workbench_service import WorkbenchError

__all__ = ["build_payload", "create_template", "delete_template", "get_visible_template", "list_templates",
           "template_to_dict", "update_template"]

_TEXT_LIMIT = 500


async def _viewer(db: AsyncSession, user: Any):
    from app.services.formula_settings.template_access import Viewer

    return await Viewer.load(db, user)


def _can_view(viewer: Any, tpl: ConsolNoteMappingTemplate) -> bool:
    if tpl.is_deleted:
        return False
    if viewer.admin or tpl.owner_user_id == viewer.user.id:
        return True
    return tpl.share_scope == "team" and tpl.owner_project_id in viewer.member_projects


def _can_manage(viewer: Any, tpl: ConsolNoteMappingTemplate) -> bool:
    return viewer.admin or tpl.owner_user_id == viewer.user.id


def template_to_dict(tpl: ConsolNoteMappingTemplate, viewer: Any | None = None) -> dict[str, Any]:
    payload = tpl.payload if isinstance(tpl.payload, dict) else {}
    return {
        "id": str(tpl.id), "name": tpl.name, "description": tpl.description,
        "template_type": tpl.template_type, "consol_parent": tpl.consol_parent,
        "share_scope": tpl.share_scope, "share_scope_label": SHARE_SCOPE_LABELS.get(tpl.share_scope, tpl.share_scope),
        "owner_user_id": str(tpl.owner_user_id) if tpl.owner_user_id else None,
        "owner_project_id": str(tpl.owner_project_id) if tpl.owner_project_id else None,
        "version": tpl.version,
        "table_mapping_count": len(payload.get("table_mappings") or []),
        "row_mapping_count": len(payload.get("row_mappings") or []),
        "can_manage": _can_manage(viewer, tpl) if viewer is not None else False,
        "updated_at": tpl.updated_at.isoformat() if tpl.updated_at else None,
    }


def _text(value: Any) -> str:
    return str(value or "").strip()[:_TEXT_LIMIT]


def build_payload(table_mappings: list[dict[str, Any]], row_mappings: list[dict[str, Any]],
                  targets: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """工作台当前对应 → 模板内容：去掉企业维度，同一（合并表, 单体表名, 行选择器）只留一条。

    ``targets`` 给出时用服务端模板行补目标行名（引用到别的项目时按行名回落），不信任客户端给的行名。
    """
    from app.services.consol_note_workbench_source import normalize_table_key

    names = {(sid, r["target_row_id"]): r["canonical_name"]
             for sid, t in (targets or {}).items() for r in t.get("template_rows") or []}
    tables: dict[tuple[str, str], dict[str, Any]] = {}
    for m in table_mappings:
        key = (_text(m.get("consol_section_id")), normalize_table_key(m.get("source_table_key")))
        if all(key):
            tables.setdefault(key, {"consol_section_id": key[0], "source_table_key": key[1],
                                    "source_table_name": _text(m.get("source_table_name"))})
    rows: dict[tuple, dict[str, Any]] = {}
    for r in row_mappings:
        action = r.get("mapping_action")
        if action not in ("map", "map_merge", "ignore", "float"):
            continue
        sid, table_key = _text(r.get("consol_section_id")), normalize_table_key(r.get("source_table_key"))
        group = r.get("source_group") if isinstance(r.get("source_group"), str) else ""
        key = (sid, table_key, _text(r.get("source_label")), group[:_TEXT_LIMIT], int(r.get("source_group_occurrence") or 0))
        if not (sid and table_key and key[2]) or key in rows:
            continue
        target = _text(r.get("target_row_id")) if action in ("map", "map_merge") else ""
        rows[key] = {
            "consol_section_id": sid, "source_table_key": table_key, "source_label": key[2],
            "source_group": key[3], "source_group_occurrence": key[4],
            "mapping_action": "map" if action == "map_merge" else action,
            "target_row_id": target or None,
            "target_canonical_name": names.get((sid, target)) or _text(r.get("target_canonical_name")) or None,
            **({"ignore_reason": _text(r.get("ignore_reason")) or "模板规则：忽略"} if action == "ignore" else {}),
        }
    return {"table_mappings": list(tables.values()), "row_mappings": list(rows.values())}


async def list_templates(db: AsyncSession, user: Any, *, template_type: str | None = None,
                         consol_parent: str | None = None) -> list[dict[str, Any]]:
    viewer = await _viewer(db, user)
    q = sa.select(ConsolNoteMappingTemplate).where(ConsolNoteMappingTemplate.is_deleted == sa.false())
    if template_type:
        q = q.where(ConsolNoteMappingTemplate.template_type == template_type)
    if consol_parent:
        q = q.where(ConsolNoteMappingTemplate.consol_parent == consol_parent)
    rows = (await db.execute(q.order_by(ConsolNoteMappingTemplate.updated_at.desc()))).scalars().all()
    return [template_to_dict(t, viewer) for t in rows if _can_view(viewer, t)]


async def get_visible_template(db: AsyncSession, user: Any, template_id: UUID) -> ConsolNoteMappingTemplate:
    tpl = await db.get(ConsolNoteMappingTemplate, template_id)
    if tpl is None or not _can_view(await _viewer(db, user), tpl):
        raise WorkbenchError(404, "TEMPLATE_NOT_FOUND", "规则模板不存在或无权查看")
    return tpl


def _check_fields(*, name: str | None = None, template_type: str | None = None, share_scope: str | None = None) -> None:
    if name is not None and not name.strip():
        raise WorkbenchError(422, "TEMPLATE_NAME_REQUIRED", "模板名称不能为空")
    if template_type is not None and template_type not in TEMPLATE_TYPES:
        raise WorkbenchError(422, "INVALID_TEMPLATE_TYPE", "附注口径须为国企版或上市版")
    if share_scope is not None and share_scope not in MAPPING_TEMPLATE_SHARE_SCOPES:
        raise WorkbenchError(422, "INVALID_SHARE_SCOPE", "共享范围须为「仅自己」或「本项目组」")


async def create_template(
    db: AsyncSession, *, user: Any, project_id: UUID, name: str, description: str | None, template_type: str,
    consol_parent: str, share_scope: str, payload: dict[str, Any],
) -> dict[str, Any]:
    """保存为模板（路由已校验该合并项目 edit 权限）；所属项目记为当前合并项目。"""
    _check_fields(name=name, template_type=template_type, share_scope=share_scope)
    if not (payload.get("table_mappings") or payload.get("row_mappings")):
        raise WorkbenchError(422, "EMPTY_TEMPLATE", "当前没有可保存的对应关系")
    now = datetime.now(timezone.utc)
    tpl = ConsolNoteMappingTemplate(
        name=name.strip()[:200], description=_text(description) or None, template_type=template_type,
        consol_parent=consol_parent[:128], share_scope=share_scope, owner_user_id=user.id,
        owner_project_id=project_id, payload=payload, version=1, created_by=user.id, updated_by=user.id,
        created_at=now, updated_at=now,
    )
    db.add(tpl)
    await db.flush()
    return template_to_dict(tpl, await _viewer(db, user))


async def update_template(db: AsyncSession, *, user: Any, template_id: UUID, changes: dict[str, Any]) -> dict:
    viewer = await _viewer(db, user)
    tpl = await db.get(ConsolNoteMappingTemplate, template_id)
    if tpl is None or not _can_view(viewer, tpl):
        raise WorkbenchError(404, "TEMPLATE_NOT_FOUND", "规则模板不存在或无权查看")
    if not _can_manage(viewer, tpl):
        raise WorkbenchError(403, "TEMPLATE_FORBIDDEN", "只有模板创建人或管理员可以修改该模板")
    _check_fields(name=changes.get("name"), share_scope=changes.get("share_scope"))
    if changes.get("share_scope") == "team" and tpl.owner_project_id is None:
        raise WorkbenchError(422, "TEAM_OWNER_REQUIRED", "该模板没有所属合并项目，不能设为本项目组可见")
    if changes.get("name") is not None:
        tpl.name = changes["name"].strip()[:200]
    if "description" in changes:
        tpl.description = _text(changes.get("description")) or None
    if changes.get("share_scope") is not None:
        tpl.share_scope = changes["share_scope"]
    if changes.get("payload") is not None:
        tpl.payload, tpl.version = changes["payload"], tpl.version + 1
    tpl.updated_by, tpl.updated_at = user.id, datetime.now(timezone.utc)
    await db.flush()
    return template_to_dict(tpl, viewer)


async def delete_template(db: AsyncSession, *, user: Any, template_id: UUID) -> None:
    """软删除（与平台「删除先进回收站」口径一致：保留行，只置 is_deleted）。"""
    viewer = await _viewer(db, user)
    tpl = await db.get(ConsolNoteMappingTemplate, template_id)
    if tpl is None or not _can_view(viewer, tpl):
        raise WorkbenchError(404, "TEMPLATE_NOT_FOUND", "规则模板不存在或无权查看")
    if not _can_manage(viewer, tpl):
        raise WorkbenchError(403, "TEMPLATE_FORBIDDEN", "只有模板创建人或管理员可以删除该模板")
    tpl.is_deleted, tpl.updated_by, tpl.updated_at = True, user.id, datetime.now(timezone.utc)
    await db.flush()
