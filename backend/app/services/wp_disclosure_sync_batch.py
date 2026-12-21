"""底稿披露多章节同步的事务编排。

锁序（spec note-stale-concurrency-deadlock-closure R2.3）：进入循环前**整批**按章节字符串
排序取 advisory 锁。原因：``sync_from_workpaper`` 自身只在单章节入口取本章锁，批量路径若靠
循环内逐个取，取锁顺序就变成 ``items`` 的给定顺序——两个批量事务各带交叉章节集合时又会成环
（design §1.3 环型 2 的批量×批量变体）。整批一次排序取锁把这条路径也纳入全平台锁序；
单章节入口的锁保留（事务级 advisory 重复取同一把是幂等的）。
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import User
from app.services.disclosure.note_section_lock_order import acquire_section_locks


async def run_sync_batch_from_workpaper(
    db: AsyncSession,
    project_id: UUID,
    *,
    wp_id: UUID,
    current_standard: str,
    items: list[dict[str, Any]],
    user: User,
    year: int | None = None,
    propagation_origin: Literal["user_edit", "system_recompute"] = "user_edit",
    require_all_applied: bool = False,
    sync_one: Callable[..., Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """多章节一次事务同步；严格模式下任何语义性 no-op 也整批回滚。"""
    if not items:
        raise ValueError("items 不能为空")

    # 批量锁序：整批按章节排序取 advisory 锁，与 items 给定顺序解耦。
    # 年度此时尚未解析（各项目口径在 sync_one 内部派生），key 的 year 用调用方传入值；
    # 无环性只要求「同一批事务对同一章节集合的取锁序列全序一致」，整批一次排序即满足。
    await acquire_section_locks(
        db,
        project_id,
        year,
        [str(item.get("section_id") or "") for item in items],
    )

    results: list[dict[str, Any]] = []
    try:
        for item in items:
            section_id = str(item.get("section_id") or "").strip()
            sheet_name = str(item.get("sheet_name") or "").strip()
            if not section_id or not sheet_name:
                raise ValueError("每个 item 必须包含 section_id 与 sheet_name")
            sub_table_data = item.get("sub_table_data") or {}
            if not isinstance(sub_table_data, dict):
                raise ValueError(f"section {section_id} 的 sub_table_data 必须为对象")
            sub_table_columns = item.get("columns")
            if sub_table_columns is not None and not isinstance(sub_table_columns, dict):
                raise ValueError(f"section {section_id} 的 columns 必须为对象")
            owner_key = item.get("owner_key")
            replace_owned_tables = bool(item.get("replace_owned_tables", False))
            if replace_owned_tables and not str(owner_key or "").strip():
                raise ValueError(
                    f"section {section_id} 启用 replace_owned_tables 时必须提供 owner_key"
                )
            result = await sync_one(
                db,
                project_id,
                wp_id=wp_id,
                sheet_name=sheet_name,
                section_id=section_id,
                sub_table_data=sub_table_data,
                current_standard=current_standard,
                user=user,
                year=year,
                sub_table_columns=sub_table_columns,
                propagation_origin=propagation_origin,
                owner_key=owner_key,
                replace_owned_tables=replace_owned_tables,
                commit=False,
            )
            if "skipped_reason" in result:
                # 项目没有审计年度、载荷也没带年度：单章节端点回 422（R3）；批量原先把它当成功汇总 ⇒ 读 results[-1]["synced_at"]
                # KeyError、对外 500（L3 国企 / G7 走批量）。抛 ValueError ⇒ 整批回滚、路由回 422 中文原因
                # （spec note-pull-followup-closure R1 实施中发现，与 R3 同口径）
                raise ValueError(f"附注未同步：{result['skipped_reason']}")
            if require_all_applied:
                if result.get("blocked_by_manual_override"):
                    raise ValueError(f"附注 {section_id} 被整节人工覆盖保护拦截")
                if result.get("skipped") and result.get("reason") == "section_not_applicable_to_report_scope":
                    # 章节本来就不属于本项目口径（如单体项目的「子公司基本情况」）：不是失败，也不能因它让同批其他章节整批回滚
                    results.append(result)
                    continue
                if result.get("skipped"):
                    # 写入归属拒绝接管时 reason 是代码，中文原因在 blocked_writes（spec formula-writer-ownership-and-stale §13）
                    reason = next((str(b["reason"]) for b in result.get("blocked_writes") or [] if b.get("reason")),
                                  None) or str(result.get("reason") or "章节不适用")
                    raise ValueError(f"附注 {section_id} 未同步：{reason}")
                unresolved = [
                    str(name) for name in (result.get("row_scope_unresolved") or [])
                    if str(name)
                ]
                if unresolved:
                    reasons = result.get("row_scope_unresolved_reasons") or {}
                    detail = "、".join(
                        f"{name}（{reasons[name]}）" if reasons.get(name) else name
                        for name in unresolved
                    )
                    raise ValueError(f"附注 {section_id} 分段同步未写入：{detail}")
            results.append(result)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {
        "success": True,
        "sections_synced": len(results),
        "rows_synced": sum(int(item.get("rows_synced") or 0) for item in results),
        "texts_synced": sum(int(item.get("texts_synced") or 0) for item in results),
        # spec note-formula-disclosure-chain-closure R4：批量摘要汇总「被底稿同步接管的公式推送章节」，
        # 前端/离屏链无需逐条翻 results 即可发现通道竞争（逐章明细仍在 results[i] 里）
        "overridden_formula_sections": sorted({
            sec for item in results for sec in (item.get("overridden_formula_sections") or [])
        }),
        "results": results,
        "synced_at": results[-1]["synced_at"] if results else datetime.now(timezone.utc).isoformat(),
    }
