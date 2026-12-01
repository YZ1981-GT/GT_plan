"""公式传播的人工重试与死信重投（spec formula-explainability-and-operability-closure R5）。

改造前公式定义改完、下游联动失败时，用户只能重新保存一遍公式或者等后台 worker 重放 ——
界面上既没有"重试"也没有死信处理入口，而 `FormulaPropagationStatus` 一见 `failed` 就停止轮询，
于是后台重试成功后界面还停在旧失败态。

两个动作都**复用既有唯一派发口**，不自写第二套投递：

* 重试 = 对 `status='failed'` 的公式域耐久事件直接调 `ImportEventOutboxService.publish_one`。
  🔴 **不预先把 status 改回 pending**：`publish_one` 本身接受任何非 published 的行，并在成功时
  标 published / 失败时标 failed 且 `attempt_count += 1`（现读实证）。手工改状态等于绕过它的
  状态机，还会让人工反复重试绕开 `max_attempts` 保护。
* 死信重投 = 读未处理 DLQ 行 → 用原 payload `enqueue` 一条新的公式域事件 → 标 DLQ 已处理。
  不就地复活 DLQ 行（它已脱离 outbox 状态机）。

`FORMULA_CONFIG_CHANGED` 属 `GATED_FANOUT_EVENT_TYPES`：派发失败时 `abort_fanout` 已归还派发权，
所以重试能重新抢到；若此前其实已派发成功（只是状态没写上），`begin_fanout` 判已消费 ⇒ `_deliver`
返回 ``False`` **不重复刷下游**，而 `publish_one` 仍把这条行收敛成 ``published``（终态正确）。

事务边界（现读 `ImportEventOutboxService._deliver`）：派发口内部会 `db.commit()`
（`_release_locks_before_deliver`，为避开 handler 独立会话与本事务的环形等待）。因此**逐条重试
各自落库**，一条失败不会把前面成功的条目一起回滚；本模块结尾只 `flush`，审计那条由路由提交。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Iterable, Sequence

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_schemas import EventType
from app.models.dataset_models import EventOutboxDLQ, ImportEventOutbox, OutboxStatus
from app.services.formula_settings.errors import FormulaSettingError, NotFound
# `_filters` 自带 `payload.origin == ORIGIN` 的条件 ⇒ 本模块不再单独引 ORIGIN（引了也用不上）
from app.services.formula_settings.propagation_status import _filters

logger = logging.getLogger(__name__)

#: 一次重试最多处理多少条（防止把整窗失败一次性全推，压垮下游）
MAX_RETRY_BATCH = 50


def _as_uuid_set(values: Iterable[Any] | None) -> set[uuid.UUID]:
    if not values:
        return set()
    out: set[uuid.UUID] = set()
    for value in values:
        try:
            out.add(value if isinstance(value, uuid.UUID) else uuid.UUID(str(value)))
        except (TypeError, ValueError):
            raise FormulaSettingError(f"事件编号格式无效：{value}") from None
    return out


async def _own_failed_rows(
    db: AsyncSession, project_id: uuid.UUID, wanted: set[uuid.UUID],
) -> list[ImportEventOutbox]:
    """本项目公式域 ``failed`` 行；指定了 id 就取交集。

    过滤条件复用 :func:`propagation_status._filters`（project_id + event_type + payload.origin），
    与状态面板同一口径 —— 用户在面板上看到的失败条目，正是这里能重试的条目。
    """
    rows = (await db.execute(
        sa.select(ImportEventOutbox).where(
            *_filters(ImportEventOutbox, project_id, year=None, domain=None,
                      publish_token=None, outbox_id=None),
            ImportEventOutbox.status == OutboxStatus.failed,
        ).order_by(ImportEventOutbox.created_at.asc())
    )).scalars().all()
    if not wanted:
        return list(rows[:MAX_RETRY_BATCH])
    by_id = {row.id: row for row in rows}
    missing = sorted(str(item) for item in wanted - set(by_id))
    if missing:
        # 🔴 显式拒绝而不是静默跳过：被拒的 id 可能属于别的项目，静默跳过会让调用方以为重试了
        raise NotFound(f"这些事件不属于本项目的待重试公式联动：{'、'.join(missing)}")
    return [by_id[item] for item in sorted(wanted, key=lambda i: by_id[i].created_at or 0)]


def _receipt_of(row: ImportEventOutbox) -> dict[str, Any]:
    payload = row.payload if isinstance(row.payload, dict) else {}
    return {
        "outbox_id": str(row.id),
        "domain": payload.get("domain") or "",
        "year": row.year,
        "attempt_count": int(row.attempt_count or 0),
        "status": row.status.value if isinstance(row.status, OutboxStatus) else str(row.status),
        "last_error": row.last_error,
    }


async def retry_failed(
    db: AsyncSession,
    project_id: uuid.UUID,
    *,
    outbox_ids: Sequence[Any] | None = None,
    user_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """重投本项目失败的公式联动事件；返回逐条结果。

    单条失败不阻断其余条目（派发口自带提交边界，见模块 docstring）；本函数自身只 `flush`。
    """
    targets = await _own_failed_rows(db, project_id, _as_uuid_set(outbox_ids))
    if not targets:
        return {"project_id": str(project_id), "requested": 0, "succeeded": 0, "failed": 0, "items": []}

    from app.services.import_event_outbox_service import ImportEventOutboxService

    items: list[dict[str, Any]] = []
    succeeded = 0
    for row in targets:
        outbox_id = row.id
        try:
            ok = await ImportEventOutboxService.publish_one(db, outbox_id)
        except Exception as exc:  # noqa: BLE001 — 单条失败不阻断其余条目
            logger.warning("公式联动人工重试失败 project=%s outbox=%s", project_id, outbox_id,
                           exc_info=True)
            items.append({"outbox_id": str(outbox_id), "ok": False, "error": str(exc)[:500]})
            continue
        # publish_one 已按结果写 status / attempt_count / last_error；重读以回报真实状态
        refreshed = await ImportEventOutboxService.get(db, outbox_id)
        succeeded += int(ok)
        items.append({**(_receipt_of(refreshed) if refreshed is not None
                         else {"outbox_id": str(outbox_id)}), "ok": bool(ok)})
    await db.flush()
    result = {
        "project_id": str(project_id), "requested": len(targets),
        "succeeded": succeeded, "failed": len(targets) - succeeded, "items": items,
    }
    await _audit(db, project_id=project_id, user_id=user_id,
                 action="formula.propagation_retried", details=result)
    return result


async def requeue_dead_letters(
    db: AsyncSession,
    project_id: uuid.UUID,
    *,
    dlq_ids: Sequence[Any] | None = None,
    user_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """把本项目未处理的公式域死信重新入队为新的耐久事件，并标记死信已处理。"""
    wanted = _as_uuid_set(dlq_ids)
    rows = (await db.execute(
        sa.select(EventOutboxDLQ).where(
            *_filters(EventOutboxDLQ, project_id, year=None, domain=None,
                      publish_token=None, outbox_id=None),
            EventOutboxDLQ.resolved_at.is_(None),
        ).order_by(EventOutboxDLQ.moved_to_dlq_at.asc())
    )).scalars().all()
    if wanted:
        by_id = {row.id: row for row in rows}
        missing = sorted(str(item) for item in wanted - set(by_id))
        if missing:
            raise NotFound(f"这些死信不属于本项目的未处理公式联动：{'、'.join(missing)}")
        rows = [by_id[item] for item in wanted]
    rows = list(rows[:MAX_RETRY_BATCH])
    if not rows:
        return {"project_id": str(project_id), "requeued": 0, "items": []}

    from app.services.workpaper_sync.outbox import DurableEventOutboxService

    items: list[dict[str, Any]] = []
    for row in rows:
        publication = await DurableEventOutboxService.enqueue(
            db, event_type=EventType.FORMULA_CONFIG_CHANGED, project_id=project_id,
            year=row.year, payload=dict(row.payload or {}), remember=True,
        )
        row.resolved_at = sa.func.now()
        row.resolved_by = user_id
        items.append({"dlq_id": str(row.id), "outbox_id": str(publication.outbox_id),
                      "year": row.year, "failure_reason": row.failure_reason})
    await db.flush()
    result = {"project_id": str(project_id), "requeued": len(items), "items": items}
    await _audit(db, project_id=project_id, user_id=user_id,
                 action="formula.dead_letter_requeued", details=result)
    return result


async def _audit(db: AsyncSession, *, project_id: uuid.UUID, user_id: uuid.UUID | None,
                 action: str, details: dict[str, Any]) -> None:
    """写审计（谁、对哪个项目、动了多少条）；留痕失败不阻断业务动作。"""
    from app.services.audit_log_helper import append_audit_log

    try:
        await append_audit_log(db, {
            "user_id": user_id, "project_id": project_id, "action": action,
            "resource_type": "formula_propagation", "resource_id": str(project_id),
            "details": {k: v for k, v in details.items() if k != "items"} | {
                "item_count": len(details.get("items") or []),
                "outbox_ids": [str(i.get("outbox_id")) for i in (details.get("items") or [])][:50],
            },
        })
    except Exception:  # noqa: BLE001 — 审计写入失败不能让重试动作回滚
        logger.warning("公式联动重试审计写入失败 project=%s action=%s", project_id, action,
                       exc_info=True)
