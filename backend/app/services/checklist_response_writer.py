"""``checklist_responses`` 的窄写入契约。

项目归属只从 active ``working_paper`` 解析。实例即一次导入批次可复用的 scope；
service 只 execute/flush，事务提交由路由或编排层负责。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Final
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.request_actor import current_actor_id

UNSET: Final = object()
_WRITE_FIELDS: Final = ("remark", "conclusion", "wp_ref", "updated_by")
_SUPPORTED_DIALECTS: Final = frozenset({"postgresql", "sqlite"})
_ACTIVE_WP_SQL: Final = "SELECT project_id FROM working_paper WHERE id = :wp_id AND is_deleted = false"
#: PostgreSQL 下对底稿行加共享锁到事务结束：并发软删（UPDATE is_deleted）要等本事务提交，
#: 不会在解析之后、写入之前把底稿删掉而留下孤儿条目；先删的一方提交后本查询按新版本判为不存在。
_ACTIVE_WP_SQL_PG: Final = _ACTIVE_WP_SQL + " FOR SHARE"


class ChecklistResponseWriterError(Exception):
    """Checklist 响应写入契约错误。"""


class ChecklistResponseWorkpaperNotFound(ChecklistResponseWriterError, LookupError):
    """底稿不存在或已软删除。"""

    def __init__(self, wp_id: Any) -> None:
        self.wp_id = wp_id
        super().__init__(f"底稿不存在或已删除：{wp_id}")


class ChecklistResponseProjectMismatch(ChecklistResponseWriterError, ValueError):
    """调用方声明的项目与底稿权威归属不一致。"""

    def __init__(self, wp_id: Any, expected_project_id: Any, actual_project_id: Any) -> None:
        self.wp_id = wp_id
        self.expected_project_id = expected_project_id
        self.actual_project_id = actual_project_id
        super().__init__(f"底稿 {wp_id} 所属项目与预期项目不一致")


def _canonical_id(value: Any) -> str:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return str(value)


def _bound_id(value: Any) -> str | None:
    return None if value is None else str(value)


class ChecklistResponseWriter:
    """一个已解析底稿归属、可复用多次写入的 scope。"""

    def __init__(
        self,
        db: AsyncSession,
        *,
        wp_id: str,
        project_id: Any,
        default_updated_by: Any = UNSET,
    ) -> None:
        self._db = db
        self._wp_id = wp_id
        self._project_id = project_id
        self._default_updated_by = default_updated_by

    @property
    def wp_id(self) -> str:
        return self._wp_id

    @property
    def project_id(self) -> Any:
        return self._project_id

    @classmethod
    async def for_workpaper(
        cls,
        db: AsyncSession,
        wp_id: Any,
        *,
        expected_project_id: Any | None = None,
        updated_by: Any = UNSET,
    ) -> "ChecklistResponseWriter":
        """从 active 底稿解析权威项目；同一返回实例可连续写多个条目。

        ``updated_by`` 缺省取当前请求 / 任务上下文的操作人（``app.core.request_actor``，
        鉴权依赖登记）；后台系统写入没有操作人时不写该列。显式传 ``None`` 表示清空。
        """
        wp_id_text = str(wp_id)
        sql = _ACTIVE_WP_SQL_PG if db.get_bind().dialect.name == "postgresql" else _ACTIVE_WP_SQL
        row = (await db.execute(sa.text(sql), {"wp_id": wp_id_text})).first()
        if row is None:
            raise ChecklistResponseWorkpaperNotFound(wp_id)
        project_id = row[0]
        if expected_project_id is not None and _canonical_id(expected_project_id) != _canonical_id(project_id):
            raise ChecklistResponseProjectMismatch(wp_id, expected_project_id, project_id)
        if updated_by is UNSET:
            actor = current_actor_id()
            default_actor: Any = UNSET if actor is None else _bound_id(actor)
        else:
            default_actor = _bound_id(updated_by)
        return cls(db, wp_id=wp_id_text, project_id=project_id, default_updated_by=default_actor)

    async def upsert(
        self,
        item_id: str,
        *,
        remark: Any = UNSET,
        conclusion: Any = UNSET,
        wp_ref: Any = UNSET,
        updated_by: Any = UNSET,
    ) -> None:
        """插入或更新一个条目；未传字段保持原值，显式 ``None`` 清空字段。"""
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValueError("item_id 不能为空")
        if len(item_id) > 64:
            raise ValueError("item_id 长度不能超过 64")

        values = {
            "remark": remark,
            "conclusion": conclusion,
            "wp_ref": wp_ref,
            "updated_by": (
                self._default_updated_by
                if updated_by is UNSET and self._default_updated_by is not UNSET
                else updated_by
            ),
        }
        provided = [(name, values[name]) for name in _WRITE_FIELDS if values[name] is not UNSET]
        if not provided:
            raise ValueError("至少要写 remark、conclusion、wp_ref 或 updated_by 之一")

        dialect = self._db.get_bind().dialect.name
        if dialect not in _SUPPORTED_DIALECTS:
            raise RuntimeError(f"Checklist 响应写入不支持数据库方言：{dialect}")

        now = datetime.now(timezone.utc)
        field_names = [name for name, _value in provided]
        field_columns = ", ".join(field_names)
        field_binds = ", ".join(f":{name}" for name in field_names)
        update_assignments = [f"{name} = excluded.{name}" for name in field_names]
        update_assignments.extend(
            [
                "project_id = excluded.project_id",
                "updated_at = excluded.updated_at",
                "content_version = checklist_responses.content_version + 1",
            ]
        )

        # 动态标识符只来自模块固定白名单；固定列显式保留，方便 schema 棘轮审计。
        sql = (
            "INSERT INTO checklist_responses "
            "(id, project_id, wp_id, item_id, "
            f"{field_columns}, created_at, updated_at, content_version) "
            "VALUES (:id, :project_id, :wp_id, :item_id, "
            f"{field_binds}, :created_at, :updated_at, :content_version) "
            "ON CONFLICT (wp_id, item_id) DO UPDATE SET "
            f"{', '.join(update_assignments)}"
        )
        params: dict[str, Any] = {
            "id": str(uuid4()),
            "project_id": _bound_id(self._project_id),
            "wp_id": self._wp_id,
            "item_id": item_id,
            "created_at": now,
            "updated_at": now,
            "content_version": 1,
        }
        for name, value in provided:
            params[name] = _bound_id(value) if name == "updated_by" else value

        await self._db.execute(sa.text(sql), params)  # noqa: S608 -- 标识符均来自固定白名单
        await self._db.flush()
