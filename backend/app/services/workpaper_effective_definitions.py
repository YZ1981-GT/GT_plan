"""底稿有效定义读取的跨域窄接口。

四表提取只依赖这个中立 facade，不反向依赖公式治理域；具体优先级与停用语义仍由
``formula_settings.wp_effective`` 唯一实现。函数内延迟导入也避免启动期形成环。
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


async def effective_cell_definitions(
    db: AsyncSession,
    project_id: UUID,
    wp_id: UUID,
    *,
    include_disabled: bool = False,
) -> tuple[Any, list[Any]]:
    """读取底稿单元格有效定义；返回形状与公式治理实现保持一致。"""
    from app.services.formula_settings.wp_effective import effective_cell_formulas

    return await effective_cell_formulas(
        db,
        project_id,
        wp_id,
        include_disabled=include_disabled,
    )
