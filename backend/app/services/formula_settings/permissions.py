"""公式全局设置权限判定（ADR-CNS-02）。

公式设置中心与合并附注旧端点共用同一个 admin 判断函数，
避免两处各写一份角色名单导致口径漂移。

🔴 2026-12-06：本函数曾是「同逻辑两份实现」之一（另一处是
``template_access.is_admin``，差异仅在多处理了 ``role is None``）。两份独立代码
意味着「同一判据写了两份、改一份另一份不变」—— 因此本函数改为**委托**
``template_access.is_admin``，保留原名供既有调用方（``routers/formula_settings.py``
的 ``_is_admin``、``routers/consol_note_formulas.py``）不变。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.core import User


def can_edit_global(user: "User") -> bool:
    """当前用户是否有全局公式写权限（= admin）。

    唯一判定实现在 :func:`app.services.formula_settings.template_access.is_admin`。
    """
    from app.services.formula_settings.template_access import is_admin

    return is_admin(user)
