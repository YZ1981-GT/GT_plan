"""子编码底稿打开时转到科目主底稿（spec trim-refresh-sampling-defect-closure R3）。

GET /api/workpapers/{wp_id}/account-host — 只读：应否转到主底稿、定位哪张页签、子底稿有没有会因此看不到的数据。
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import authorize_wp_read, get_current_user
from app.models.core import User
from app.services.wp_account_host import resolve_account_host

router = APIRouter(prefix="/api/workpapers", tags=["wp-account-host"])


@router.get("/{wp_id}/account-host")
async def get_account_host(
    wp_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await authorize_wp_read(db, current_user, wp_id)
    info = await resolve_account_host(db, wp_id)
    if info is None:
        raise HTTPException(status_code=404, detail="底稿不存在")
    if info.host_wp_id and not info.blocked:
        try:  # 看不到主底稿（委派可见范围）⇒ 不转，照常打开子底稿
            await authorize_wp_read(db, current_user, UUID(info.host_wp_id))
        except HTTPException:
            info.host_wp_id, info.sheet, info.tab = None, None, None
            info.message = f"没有科目主底稿 {info.host_wp_code} 的查看权限，按本底稿打开"
    return info.as_dict()
