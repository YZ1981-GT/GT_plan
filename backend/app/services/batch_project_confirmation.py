"""批量建项自引用确认与集团树范围校验（从 ``batch_project_execution`` 分出）。"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Project
from app.services import batch_project_workbook as workbook_io


def _stale_plan_error(detail: str) -> HTTPException:
    return HTTPException(status_code=409, detail=detail)


from app.services.batch_project_types import project_year as _project_year


class BatchApplyRequest(BaseModel):
    validation_id: UUID
    idempotency_key: str
    confirmed_self_reference_codes: list[str] = Field(default_factory=list)

    @field_validator("confirmed_self_reference_codes", mode="after")
    @classmethod
    def _normalize_confirmation_codes(cls, values: list[str]) -> list[str]:
        from app.services.uscc_validator import normalize_uscc_input

        return sorted({
            normalized
            for value in values
            if (normalized := normalize_uscc_input(value)) is not None
        })


def required_self_reference_codes(dependencies: dict[str, Any]) -> set[str]:
    raw = dependencies.get("self_reference_confirmations", [])
    if not isinstance(raw, list):
        raise _stale_plan_error("预校验计划确认清单无效，请重新预校验")
    required: set[str] = set()
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("company_code"), str):
            raise _stale_plan_error("预校验计划确认清单无效，请重新预校验")
        code = item["company_code"].strip().upper()
        if not code:
            raise _stale_plan_error("预校验计划确认清单无效，请重新预校验")
        required.add(code)
    return required


def assert_self_reference_confirmations(
    dependencies: dict[str, Any], confirmed_codes: list[str] | None,
) -> list[str]:
    """确认请求必须与计划要求集合完全相等，缺项和多项都拒绝。"""
    required = required_self_reference_codes(dependencies)
    provided = {str(code).strip().upper() for code in (confirmed_codes or []) if str(code).strip()}
    if provided != required:
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "BATCH_GROUP_RELATION_CONFIRMATION_MISMATCH",
                "message": "集团关系确认清单与预校验计划不一致，请逐项确认后重试",
                "missing_codes": sorted(required - provided),
                "unexpected_codes": sorted(provided - required),
            },
        )
    return sorted(required)


async def assert_template_root_scope(
    db: AsyncSession,
    *,
    dependencies: dict[str, Any],
    rows: list[workbook_io.ParsedRow],
) -> None:
    """执行前再确认当前集团树导出模板没有被改造成跨集团更新入口。"""
    raw_root_id = dependencies.get("template_root_project_id")
    if raw_root_id in (None, ""):
        return
    try:
        root_project_id = UUID(str(raw_root_id))
    except (TypeError, ValueError) as exc:
        raise _stale_plan_error("预校验计划的集团来源已变化，请重新预校验") from exc
    from app.core.database import set_rls_context
    await set_rls_context(db, root_project_id)
    root = await db.get(Project, root_project_id)
    if root is None or root.is_deleted or (root.report_scope or "standalone") != "consolidated":
        raise _stale_plan_error("预校验计划的集团来源已变化，请重新预校验")
    from app.services.consol_tree_service import build_tree, iter_nodes
    tree = await build_tree(db, root_project_id)
    if tree is None:
        raise _stale_plan_error("预校验计划的集团来源已变化，请重新预校验")
    member_ids = {node.project_id for node in iter_nodes(tree) if node.project_id is not None}
    root_code = (root.company_code or "").strip()
    for row in rows:
        if row.action == "skip":
            continue
        if (
            row.audit_year != _project_year(root)
            or row.ultimate_company_code != root_code
            or (row.action == "update" and row.project_id not in member_ids)
        ):
            raise _stale_plan_error("预校验计划的集团来源已变化，请重新预校验")
