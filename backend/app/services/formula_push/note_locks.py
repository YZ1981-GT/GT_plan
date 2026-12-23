"""公式推送写附注时的章节锁序（engine 的伴生模块，spec formula-push-note-lock-and-diagnosability R1）。

🔴 推送原先只持项目级 ``formula_push:{pid}:{year}`` 咨询锁，章节行直接 ``SELECT … FOR UPDATE``，
在 :mod:`app.services.disclosure.note_section_lock_order` 协议之外 ⇒ 与附注公式执行器 / 离屏刷新
并发时两边持有集相交、获取时机相反，PG 判 ShareLock 死锁。2026-12-22 重药安徽实测：单日 14 张底稿
（D3/F1/F2/G2/G3/G4/G7/H2/H3/I1/K1/K6/K8/L4）推送整张回滚，死锁 SQL 正是 ``SELECT disclosure_notes.*``，
对手方 ``note_formula_run`` 的时刻完全重合（01:45:42 对 01:45:42.438）。

锁序：项目级 ``formula_push`` → 章节级 ``note_section``（排序去重）→ 行锁。
附注侧写者（执行器 / sync / stale）只取后两层、不反向等项目级锁，故不成环。
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import sqlalchemy as sa


def note_sections_of(rules: Sequence[Any], template_type: str | None) -> list[str]:
    """本次要写的附注章节号（note 阶段规则按模板类型声明的那个；空值剔除，不去重交给取锁方）。"""
    if not template_type:
        return []
    return [
        section for rule in rules if getattr(rule, "stage", None) == "note"
        for section in (rule.target.sections.get(template_type),)
        if section
    ]


async def acquire_for_rules(db: Any, project_id: UUID, year: int, rules: Sequence[Any], sources: Any) -> int:
    """进 note 阶段前**整批**取章节 advisory 锁；返回取到的锁数（无 note 规则 ⇒ 0）。

    **必须整批、必须在逐规则循环之前**：逐条在推送单章节时取会退化成「规则声明序」，两个推送之间、
    推送与底稿同步之间顺序仍可能相反，照样成环（同附注批量编排「进循环前整批取锁」的理由）。
    """
    from app.services.disclosure.note_section_lock_order import acquire_section_locks

    sections = note_sections_of(rules, getattr(sources, "template_type", None))
    if not sections:
        return 0
    return await acquire_section_locks(db, project_id, year, sections)


async def relock_section(db: Any, project_id: UUID, year: int, section: str) -> Any:
    """章节号动态定位命中后：补取该章节 advisory 锁，再按协议取行锁读回该行。

    定位查询本身不取行锁（它只为按标题找出真实章节号，``LIKE`` 会命中多行、锁定顺序不定）；
    真实章节号不在 :func:`acquire_for_rules` 那批里，故在这里补一把再取行锁。事务级锁幂等，
    此刻尚未持有该章节行锁，补取不与已持有的 advisory 成环。
    """
    from app.models.report_models import DisclosureNote
    from app.services.disclosure.note_section_lock_order import acquire_section_locks

    await acquire_section_locks(db, project_id, year, [section])
    return (await db.execute(
        sa.select(DisclosureNote).where(
            DisclosureNote.project_id == project_id,
            DisclosureNote.year == year,
            DisclosureNote.note_section == section,
            DisclosureNote.is_deleted == sa.false(),
        ).with_for_update()
    )).scalar_one_or_none()
