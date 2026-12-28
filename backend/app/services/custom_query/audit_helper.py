"""高级查询审计策略 — advanced-query-module Task 15.4（R14.3 / R14.4）。

- **导出 (export)**：每次记录（不节流）。
- **查询执行 (query_execution)**：按 **60s 窗口**节流为 1 条
  （复用 ``audit_throttle.should_record``，``window_seconds=60``）。
- **查询被拒 (rejected)**：按错误码映射动作名逐次记录。

回写与跨 sheet 溯源接口已于 2026-12-28 删除，对应的 ``record_writeback`` /
``record_cross_sheet_trace`` 随之删除。

设计约束：
- 所有函数**吞异常**（记 ``logger.warning`` 后返回），审计失败不得阻塞主请求。
- 消费既有出口：``audit_logger_enhanced.audit_logger.log_action``（异步队列落库 +
  哈希链）与 ``audit_throttle.should_record``（Redis SET NX EX 分布式节流），不重写。

Requirements: 14.3, 14.4
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.services.audit_logger_enhanced import audit_logger
from app.services.audit_throttle import should_record

logger = logging.getLogger("audit_platform.advanced_query.audit")

# ─── 常量 ────────────────────────────────────────────────────────────────────

# 查询执行审计节流窗口（design §Components 11：60s 窗口聚合为 1 条，R14.4）
QUERY_EXECUTION_THROTTLE_WINDOW_SECONDS = 60

# 操作类型标识
# 查询执行节流键使用的动作名（**非敏感**，故会被 should_record 节流）
ACTION_QUERY_EXECUTE = "custom_query.execute"

# 结果标识
RESULT_SUCCESS = "success"
RESULT_FAILED = "failed"


# ─── 内部辅助 ────────────────────────────────────────────────────────────────


def _utc_second_timestamp() -> str:
    """UTC 秒级时间戳 ISO 字符串（R14.3「UTC 时间戳，精确到秒」）。"""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


async def _log_unthrottled(
    *,
    user_id: UUID | str,
    action: str,
    object_type: str,
    object_id: UUID | str | None,
    project_id: UUID | str | None,
    details: dict[str, Any],
) -> bool:
    """逐次记录一条审计（不节流）。审计失败吞异常并返回 False。"""
    try:
        await audit_logger.log_action(
            user_id=user_id,
            action=action,
            object_type=object_type,
            object_id=object_id,
            project_id=project_id,
            details=details,
        )
        return True
    except Exception as exc:  # noqa: BLE001 — 审计失败不阻塞主请求
        logger.warning("advanced-query audit log failed (action=%s): %s", action, exc)
        return False


# ─── 导出审计（不节流，advanced-query-linkage-closure R8.4）─────────────────────

#: 业务视图与构建器的「导出全部」共用的审计动作名
ACTION_EXPORT = "custom_query.export"


async def record_export(
    *,
    user_id: UUID | str,
    project_id: UUID | str | None,
    details: dict[str, Any],
) -> bool:
    """每次导出记一条审计（操作者、项目、数据源、行数，R8.4；**不节流**）。审计失败只记 WARNING，不影响下载。"""
    return await _log_unthrottled(
        user_id=user_id,
        action=ACTION_EXPORT,
        object_type="custom_query",
        object_id=None,
        project_id=project_id,
        details={"operation": ACTION_EXPORT, "occurred_at": _utc_second_timestamp(), **details},
    )


# ─── 查询执行审计（60s 窗口节流，R14.4）──────────────────────────────────────


async def record_query_execution(
    *,
    redis: Any | None,
    user_id: UUID | str,
    source: str,
    filters: dict[str, Any],
    details: dict[str, Any],
    action: str = ACTION_QUERY_EXECUTE,
    project_id: UUID | str | None = None,
    object_type: str = "custom_query",
    object_id: UUID | str | None = None,
    window_seconds: int = QUERY_EXECUTION_THROTTLE_WINDOW_SECONDS,
) -> bool:
    """查询执行审计：同一 ``(user_id, source, filters)`` 在 ``window_seconds``（默认
    60s）窗口内聚合为 **1 条**（R14.4）。

    节流判定复用 ``audit_throttle.should_record``（Redis SET NX EX；Redis 不可用时
    降级为全部记录）。节流键的动作名固定用非敏感的 ``custom_query.execute``（确保
    参与节流），落库审计的动作类型标签由 ``action`` 决定（缺省 ``custom_query.execute``；
    批量执行端点 ``custom_query.batch_execute`` 已随 advanced-query-linkage-closure 任务 6 删除）。

    Args:
        redis:    Redis 客户端（None → should_record 降级为全部记录）。
        user_id:  操作者。
        source:   查询数据源标识（节流键组成）。
        filters:  查询过滤条件（节流键组成）。
        details:  审计明细（落库 details 字段）。
        action:   落库审计动作类型标签（默认 ``custom_query.execute``）。
        window_seconds: 节流窗口（默认 60s）。

    Returns:
        本次是否实际记录了审计（False = 被节流窗口聚合跳过 / 审计失败）。
    """
    try:
        record = await should_record(
            redis=redis,
            user_id=str(user_id),
            source=source,
            filters=filters,
            action=ACTION_QUERY_EXECUTE,  # 非敏感 → 参与节流
            window_seconds=window_seconds,
        )
    except Exception as exc:  # noqa: BLE001 — 节流判定失败不阻塞主请求（保守：不记录）
        logger.warning("advanced-query throttle check failed (source=%s): %s", source, exc)
        return False

    if not record:
        return False

    return await _log_unthrottled(
        user_id=user_id,
        action=action,
        object_type=object_type,
        object_id=object_id,
        project_id=project_id,
        details=details,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 拒绝类审计（advanced-query-hardening-wiring-closure R5.5 / R12.3）
# ─────────────────────────────────────────────────────────────────────────────
#: 查询被时间预算掐断
ACTION_QUERY_TIMEOUT = "custom_query.timeout"
#: 查询保护未能在数据库侧启用
ACTION_QUERY_GUARD_UNAVAILABLE = "custom_query.guard_unavailable"
#: 查询变换失败，未返回降级明细
ACTION_QUERY_TRANSFORM_FAILED = "custom_query.transform_failed"
#: 查询因复杂度预算被拒（JOIN 条数 / 分组维度 / 聚合个数超限）
ACTION_QUERY_BUDGET_DENIED = "custom_query.budget_denied"
#: 查询因 PII 字段无权被拒
ACTION_PII_DENIED = "custom_query.pii_denied"

#: error_code → 审计动作名。归属拒绝由 ``OwnershipGuard._audit_denied`` 记
#: ``advanced_query.ownership_denied``，不在此表内（避免同一事件记两条）。
REJECTION_ACTION_BY_ERROR_CODE: dict[str, str] = {
    "QUERY_TIMEOUT": ACTION_QUERY_TIMEOUT,
    "QUERY_GUARD_UNAVAILABLE": ACTION_QUERY_GUARD_UNAVAILABLE,
    "QUERY_TRANSFORM_FAILED": ACTION_QUERY_TRANSFORM_FAILED,
    "COMPLEXITY_BUDGET_EXCEEDED": ACTION_QUERY_BUDGET_DENIED,
    "PII_FIELD_FORBIDDEN": ACTION_PII_DENIED,
    # 构建器人员表角色门（advanced-query-linkage-closure 任务 9）：与 PII 列越权同一处置（走权限申请）
    "TABLE_ROLE_FORBIDDEN": ACTION_PII_DENIED,
}


def resolve_rejection_action(error_code: str | None) -> str | None:
    """把 error_code 映射为可区分的审计动作名；未登记的返回 None（不记审计）。

    要求「可区分」而非统一记一条「查询失败」：超时、预算超限、PII 越权三者的
    处置完全不同（前者要加筛选、中者要拆查询、后者要走权限申请），审计里混成
    一个动作名等于没记。
    """
    if not error_code:
        return None
    return REJECTION_ACTION_BY_ERROR_CODE.get(str(error_code))


async def record_query_rejected(
    *,
    user_id: UUID | str,
    error_code: str | None,
    source: str | None = None,
    project_id: UUID | str | None = None,
    details: dict[str, Any] | None = None,
) -> bool:
    """记录一条查询被拒审计（**不节流**）。

    不节流的理由：这类事件本身就是异常信号，60s 窗口内的重复尝试恰恰是需要被看见
    的模式（例如反复试探无权项目、反复提交超预算查询）。

    审计写入失败**不得**掩盖原始错误响应 —— 故全程吞异常并只返回布尔结果，
    调用方在 except 分支里调用它，原异常照常上抛（R5.5）。
    """
    action = resolve_rejection_action(error_code)
    if action is None:
        return False
    payload: dict[str, Any] = {
        "error_code": str(error_code),
        "recorded_at": _utc_second_timestamp(),
    }
    if source:
        payload["source"] = source
    if details:
        payload.update(details)
    try:
        return await _log_unthrottled(
            user_id=user_id,
            action=action,
            object_type="custom_query",
            object_id=None,
            project_id=project_id,
            details=payload,
        )
    except Exception as exc:  # noqa: BLE001 — 审计失败不掩盖原始错误
        logger.warning("查询拒绝审计写入失败（非致命）: %s", exc)
        return False
