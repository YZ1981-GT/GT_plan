"""B60-1 工时表 Excel 导出导入三态端点（spec b60-hour-budget-excel-roundtrip）。

- GET  /api/b60-hour-budget/{wp_id}/export-template  权威模板（不带数据）
- GET  /api/b60-hour-budget/{wp_id}/export-data      权威模板 + 工时行
- POST /api/b60-hour-budget/{wp_id}/import-data      按隐藏 J 列认行合并回工时行（multipart）

``wp_id`` 必须是 B60-1 自己的底稿。注册时自动挂 ``dedicated_wp_gate``（可见性、写动作、编辑锁；
导出命中「不写底稿」规则不查锁）。业务在 ``app.services.b60_hour_budget_io``。
"""
from __future__ import annotations

from io import BytesIO
from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user
from app.models.core import User

router = APIRouter(prefix="/api/b60-hour-budget", tags=["B60-1 工时表"])


def _xlsx(content: bytes, kind: str) -> StreamingResponse:
    from app.services.b60_hour_budget_io import XLSX_MIME, download_name

    return StreamingResponse(
        BytesIO(content),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(download_name(kind))}"},
    )


def _http_error(exc: Exception) -> HTTPException:
    from app.services.b60_hour_budget_io import B601NotFound

    return HTTPException(404 if isinstance(exc, B601NotFound) else 400, str(exc))


@router.get("/{wp_id}/export-template")
async def b601_export_template(
    wp_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """B60-1 工时表空白模板（隐藏 J 列带模板行身份）。"""
    from app.services.b60_hour_budget_io import B601NotFound, export_template

    try:
        content = await export_template(db, wp_id)
    except (B601NotFound, ValueError) as exc:
        raise _http_error(exc) from exc
    return _xlsx(content, "模板")


@router.get("/{wp_id}/export-data")
async def b601_export_data(
    wp_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """B60-1 工时表当前数据（行身份写在隐藏 J 列，导入时按它认回原行）。"""
    from app.services.b60_hour_budget_io import B601NotFound, export_data

    try:
        content = await export_data(db, wp_id)
    except (B601NotFound, ValueError) as exc:
        raise _http_error(exc) from exc
    return _xlsx(content, "数据")


@router.post("/{wp_id}/import-data")
async def b601_import_data(
    wp_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """导入 B60-1 工时表：按 J 列认行合并，文件里没有的行保留；结构不对返回 400 且不写库。"""
    from app.services.b60_hour_budget_io import B601NotFound, import_data

    content = await file.read()
    try:
        stats = await import_data(db, wp_id, content)
    except (B601NotFound, ValueError) as exc:
        raise _http_error(exc) from exc
    await db.commit()
    return {
        "ok": True,
        "written": stats.written,
        "total": stats.total,
        "updated": stats.updated,
        "added": stats.added,
        "kept": stats.kept,
        "warnings": stats.warnings,
    }
