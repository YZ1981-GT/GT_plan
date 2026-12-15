"""附注 Word 导出端点。"""
from __future__ import annotations

import logging
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user
from app.models.core import Project, User
from app.models.note_export_schemas import NoteWordExportRequest
from app.routers.deliverable import _guard_action
from app.services.deliverable_permissions import DeliverableAction
from app.services.formula_management.delivery_export import content_disposition_attachment
from app.services.note_export_confirmation_api import prepare_confirmed_note_export
from app.services.note_section_catalog import normalize_report_scope, normalize_template_type

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects/{project_id}/notes", tags=["note-export"])


class ExportWordRequest(NoteWordExportRequest):
    """Word 导出请求参数。"""

    year: int = Field(..., description="年度")
    template_type: str = Field("soe", description="模板类型 (soe/listed)")


@router.post("/export-word")
async def export_word(
    project_id: UUID,
    body: ExportWordRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """先返回当前版本勾稽预览，令牌确认后下载该版本 Word。"""
    await _guard_action(db, current_user, project_id, DeliverableAction.export)
    if body.template_type not in ("soe", "listed"):
        raise HTTPException(status_code=400, detail={"message": "template_type 必须是 soe 或 listed", "message_en": "template_type must be 'soe' or 'listed'"})

    confirmation = await prepare_confirmed_note_export(
        db, project_id=project_id, user_id=current_user.id, year=body.year,
        entrypoint="project-notes-export", confirmation_token=body.confirmation_token,
        selected_sections=body.sections, skip_empty=body.skip_empty,
    )
    snapshot = confirmation.snapshot
    project = snapshot.project
    from app.services.note_word_exporter import NoteWordExporter

    exporter = NoteWordExporter(db)
    try:
        output = await exporter.export(
            project_id=project_id,
            year=body.year,
            template_type=normalize_template_type(project.template_type),
            report_scope=normalize_report_scope(project.report_scope),
            sections=body.sections,
            skip_empty=body.skip_empty,
            flatten_formulas=True,
            preloaded_notes=snapshot.notes if normalize_report_scope(project.report_scope) == "standalone" else None,
            unit_policy=snapshot.unit_policy,
        )
    except Exception as e:
        logger.exception("Word export failed for project %s", project_id)
        raise HTTPException(status_code=500, detail=f"Word export failed: {str(e)}")

    company_short = _get_company_short_name(project)
    filename = sanitize_export_filename(f"{company_short}_{body.year}年度财务报表附注.docx")
    disposition = content_disposition_attachment(filename, ascii_fallback="note_export.docx")
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": disposition, "Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    )


def _get_company_short_name(project: Project) -> str:
    """Get company short name from project config."""
    if project.wizard_state and isinstance(project.wizard_state, dict):
        short_name = project.wizard_state.get("company_short_name")
        if short_name:
            return short_name
    name = project.client_name or project.name or "未知公司"
    chinese_chars = re.findall(r'[\u4e00-\u9fff]', name)
    if len(chinese_chars) <= 6:
        return name
    return "".join(chinese_chars[:4])


def sanitize_export_filename(filename: str) -> str:
    """Replace special characters in filename."""
    return re.sub(r'[/\\:*?"<>|]', '_', filename)
