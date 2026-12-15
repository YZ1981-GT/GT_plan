"""附注导出确认编排，下载入口仅核 D1，交付中心继续核就绪度。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.d1_note_export_confirmation import (
    D1NoteExportSnapshot,
    capture_d1_note_export_snapshot,
    confirmation_error,
    confirmation_matches,
    make_confirmation_token,
    note_export_gate_digest,
)
from app.services.deliverable_note_consistency import check_note_consistency


@dataclass(frozen=True)
class ConfirmedNoteExport:
    snapshot: D1NoteExportSnapshot
    consistency: dict[str, Any]
    requires_confirmation: bool


async def prepare_confirmed_note_export(
    db: AsyncSession,
    *,
    project_id: UUID,
    user_id: UUID,
    year: int,
    entrypoint: str,
    confirmation_token: str | None,
    selected_sections: list[str] | None = None,
    skip_empty: bool = False,
    include_readiness: bool = False,
    require_confirmation: bool = True,
) -> ConfirmedNoteExport:
    snapshot = await capture_d1_note_export_snapshot(
        db, project_id=project_id, year=year, entrypoint=entrypoint,
        selected_sections=selected_sections, skip_empty=skip_empty,
    )
    if include_readiness:
        consistency = await check_note_consistency(
            db, project_id, year, selected_sections=selected_sections,
            d1_export_snapshot=snapshot,
        )
    else:
        consistency = {
            "consistent": not snapshot.d1_findings,
            "never_synced": [], "stale": [], "d1_findings": snapshot.d1_findings,
        }
    gate_digest = note_export_gate_digest(consistency)
    matched = confirmation_matches(
        snapshot, project_id=project_id, user_id=user_id, year=year,
        entrypoint=entrypoint, confirmation_token=confirmation_token,
        selected_sections=selected_sections, skip_empty=skip_empty, gate_digest=gate_digest,
    )
    needs_confirmation = not matched and (not consistency["consistent"] or confirmation_token is not None)
    if needs_confirmation and require_confirmation:
        raise confirmation_error(
            snapshot, project_id=project_id, user_id=user_id, year=year,
            entrypoint=entrypoint, confirmation_token=confirmation_token,
            selected_sections=selected_sections, skip_empty=skip_empty,
            gate_digest=gate_digest, consistency=consistency,
        )
    if needs_confirmation:
        consistency = dict(consistency)
        consistency["confirmation_token"] = make_confirmation_token(
            snapshot, user_id=user_id, year=year, entrypoint=entrypoint,
            selected_sections=selected_sections, skip_empty=skip_empty, gate_digest=gate_digest,
        )
    return ConfirmedNoteExport(snapshot, consistency, needs_confirmation)
