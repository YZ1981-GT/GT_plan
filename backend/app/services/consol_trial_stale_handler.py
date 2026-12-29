"""P1 — 子公司试算表更新 → 母公司合并 trial stale 标记.

监听 TRIAL_BALANCE_UPDATED 事件：当某子公司 trial_balance 审定数变更时，
反向查找其所有 parent 合并项目，把对应 consol_trial 行标记 is_stale=true、正式合并报表运行标 stale，
并广播 SSE ``consol.push_stale``（合并推送结果过期，spec consol-elimination-single-source-push 需求 8.3）。

设计定位：stale 是**观测/提示**机制，不自动重算（用户决定何时重算）。
前端据 is_stale 显示"子公司数据已更新，建议重新汇总"提示 + 重算入口。
合并重算（recalculate_trial）执行后会把 is_stale 清零。

主要 API:
- handle_child_tb_updated(event) — EventBus handler
- mark_consol_trial_stale(parent_project_id, year, db) — 标记某母项目 trial stale
- register_consol_trial_stale_handler(event_bus) — 注册到 EventBus

复用 consol_note_stale_handler._find_consol_parents 的反向查找逻辑（递归向上）。
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)


async def handle_child_tb_updated(event: Any) -> None:
    """处理子公司试算表更新事件.

    当子公司 trial_balance 审定数变更（TRIAL_BALANCE_UPDATED）时：
    1. 反向查找该项目的所有 parent 合并项目（递归向上，含多级）
    2. 把每个 parent 的 consol_trial 行标记 is_stale=true

    event 字段：
      - project_id: UUID  发生变更的项目 ID（可能是子公司，也可能是母公司本身）
      - year: int

    注：若该项目无 parent（本身是顶层单体或非合并项目），_find_consol_parents
    返回空，handler 静默返回，不产生副作用。
    """
    project_id = getattr(event, "project_id", None)
    year = getattr(event, "year", None)

    if not project_id or not year:
        logger.debug("handle_child_tb_updated: missing project_id or year")
        return

    try:
        await notify_consol_parents_tb_changed(project_id, year)
    except Exception as err:
        logger.warning(
            "handle_child_tb_updated failed for project %s: %s", project_id, err
        )


async def notify_consol_parents_tb_changed(
    project_id: UUID,
    year: int,
    *,
    session_factory: Any = None,
) -> list[UUID]:
    """子企业试算表已变（且已提交）⇒ 全部上级合并项目的合并试算与正式报表运行标待更新 + 推 ``consol.push_stale``。

    事件 handler 与公式管理中心统一刷新共用（spec consol-standalone-linkage-gaps R1：统一刷新不发
    ``TRIAL_BALANCE_UPDATED``，否则公式推送订阅者会在后台再推一遍、与刷新任务的推送步骤争锁）。
    开自己的会话并提交；返回被通知的上级合并项目 id（含多级）。异常向上抛，由调用方决定怎么记。
    """
    if session_factory is None:
        from app.core.database import async_session as session_factory  # type: ignore[no-redef]
    # 复用附注 stale handler 的 parent 反向查找（递归向上）
    from app.services.consol_note_stale_handler import _find_consol_parents

    async with session_factory() as db:
        parents = await _find_consol_parents(project_id, db)
        if not parents:
            return []
        total = 0
        for parent_id in parents:
            total += await mark_consol_trial_stale(parent_id, year, db)
        # 正式合并报表运行同样按这批子企业数取数：与集团架构变化同一口径标过期（运行状态 stale ⇒
        # 页面与签字/导出不再把旧结果当正式结果，需重新「更新合并结果」）。
        from app.services.group_links import _mark_consol_reports_stale

        await _mark_consol_reports_stale(db, set(parents), year)
        await db.commit()

    # spec consol-elimination-single-source-push 需求 8.3：只标过期、不自动推送；
    # 合并页收到 consol.push_stale 后提示「子企业数据已变化，建议重新推送」
    from app.services.consol_push_service import broadcast_stale

    broadcast_stale(parents, year, project_id)
    if total > 0:
        logger.info(
            "子公司 TB 变更(项目 %s)→ 标记 %d 个合并项目 trial stale",
            project_id, len(parents),
        )
    return parents


async def mark_consol_trial_stale(
    parent_project_id: UUID,
    year: int,
    db: Any,
) -> int:
    """把某合并项目当年的 consol_trial 行标记 is_stale=true.

    Args:
        parent_project_id: 合并母项目 ID
        year: 年度
        db: AsyncSession

    Returns:
        标记为 stale 的行数（0 表示该母项目当年无 trial 行）
    """
    try:
        import sqlalchemy as sa

        from app.models.consolidation_models import ConsolTrial

        # ORM 表达式而非裸 SQL 字符串：UUID 列在 SQLite 存 32 位十六进制，拿带连字符的字符串比较永远对不上
        result = await db.execute(
            sa.update(ConsolTrial)
            .where(
                ConsolTrial.project_id == parent_project_id,
                ConsolTrial.year == year,
                ConsolTrial.is_deleted == sa.false(),
                ConsolTrial.is_stale == sa.false(),
            )
            .values(is_stale=True)
            .execution_options(synchronize_session=False)
        )
        count = result.rowcount or 0
        if count > 0:
            logger.info(
                "Marked %d consol_trial rows stale for project %s year %s",
                count, parent_project_id, year,
            )
        return count
    except Exception as err:
        logger.warning("mark_consol_trial_stale failed: %s", err)
        return 0


async def audited_digest(db: Any, project_id: UUID, year: int) -> str:
    """单体试算表审定数的摘要（合并个别数只读审定数，``consol_calc_basis_io.load_tb_rows`` 同口径）。

    单体统一刷新用它判断重算前后审定数是否真的变了：没变就不通知上级合并项目，
    否则每次刷新都会把合并试算与正式报表整体标过期（2026-12-29 真库 216 行假过期）。
    """
    import hashlib
    import json
    from decimal import Decimal

    import sqlalchemy as sa

    from app.models.audit_platform_models import TrialBalance

    rows = (await db.execute(
        sa.select(TrialBalance.standard_account_code, TrialBalance.company_code, TrialBalance.audited_amount)
        .where(
            TrialBalance.project_id == project_id,
            TrialBalance.year == year,
            TrialBalance.is_deleted == sa.false(),
        )
    )).all()
    canonical = sorted(
        (str(code or ""), str(company or ""),
         None if amount is None else str(Decimal(str(amount)).quantize(Decimal("0.01"))))
        for code, company, amount in rows
    )
    return hashlib.sha256(json.dumps(canonical, ensure_ascii=False).encode("utf-8")).hexdigest()


def register_consol_trial_stale_handler(event_bus: Any) -> None:
    """注册 consol trial stale handler 到 EventBus（监听 TRIAL_BALANCE_UPDATED）。

    在应用启动时调用。
    """
    try:
        from app.models.audit_platform_schemas import EventType

        event_bus.subscribe(EventType.TRIAL_BALANCE_UPDATED, handle_child_tb_updated)
        logger.info(
            "Registered consol_trial_stale_handler for TRIAL_BALANCE_UPDATED events"
        )
    except Exception as err:
        logger.warning("Failed to register consol_trial_stale_handler: %s", err)
