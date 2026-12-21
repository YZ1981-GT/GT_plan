"""附注章节级 advisory 锁序协议（spec note-stale-concurrency-deadlock-closure R2.1/R2.3）。

全平台附注写者共用一把锁序：命名空间 ``0x6E6F7465``（b"note" 字面）+ key
``note_section:{project_id}:{year}:{section}``，与 ``note_section_write_kernel`` 完全一致。
**按章节字符串排序**逐把取锁 ⇒ 任意两个事务的取锁序列全序可比，不可能成环。

为什么必须有这个共享模块（design §1.3 环型 2 的修法）：
批量 stale 写（``stale_state``）走 id 序行锁、advisory 已统一（R2.1）；但单章节底稿同步
事务是「按调用方给定顺序逐行 ``SELECT FOR UPDATE`` + 写 table_data」，它在 advisory 协议外，
与批量事务交错时两边持有集相交、获取时机相反 ⇒ PG 判 ShareLock 死锁
（2026-12-21 实测单轮 3 次，八、6 / 八、16）。修法不是改行锁序，而是让 sync 事务在取任何
行锁之前先按同一协议把本批章节的 advisory 锁全拿到手——这样它与 stale 批量写、与另一个
sync 事务都串行化，行锁怎么交错都不会成环。

调用方约定：事务级锁（``pg_advisory_xact_lock``），commit / rollback 自动释放，不需要解。
"""
from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

#: 与 ``note_section_write_kernel._ADVISORY_NAMESPACE`` 同值（0x6E6F7465 = b"note"）。
#: 复制而非 import：write_kernel 是写入内核，锁序模块被它和 stale_state 双方依赖，
#: 反向 import 会成环（design §2 D1 的依赖方向约束）。改这里必须同步改 write_kernel。
ADVISORY_NAMESPACE = 0x6E6F7465

#: advisory 锁 SQL（参数化，key 不进 SQL 文本）
_ADVISORY_SQL = "SELECT pg_advisory_xact_lock(:ns, hashtext(:key))"


def _section_key(project_id: UUID | str, year: int | None, section: str) -> str:
    return f"note_section:{project_id}:{year}:{section}"


def dialect_is_pg(db) -> bool:
    """session 方言判定；无 ``bind``（测试替身/代理）时按非 PG 处理。

    与 ``note_section_write_kernel._dialect_name`` 同一口径。
    """
    bind = getattr(db, "bind", None)
    dialect = getattr(bind, "dialect", None)
    return getattr(dialect, "name", "") == "postgresql"


async def acquire_section_locks(
    db: AsyncSession,
    project_id: UUID | str,
    year: int | None,
    sections: Sequence[str],
) -> int:
    """按章节字符串排序逐把取章节级 advisory 锁；返回实际取到的锁数。

    非 PG 方言（SQLite 测试库无 advisory 概念）no-op 返回 0，与写入内核一致。
    ``sections`` 允许含空串/重复项：空串跳过（key 无意义），重复项去重（同一把锁重复取
    在事务级是幂等的，但排序列表里去掉更省一次往返）。
    """
    unique = sorted({str(s).strip() for s in sections if str(s).strip()})
    if not unique or not dialect_is_pg(db):
        return 0
    for section in unique:
        await db.execute(
            sa.text(_ADVISORY_SQL),
            {"ns": ADVISORY_NAMESPACE, "key": _section_key(project_id, year, section)},
        )
    return len(unique)


__all__ = [
    "ADVISORY_NAMESPACE",
    "acquire_section_locks",
    "dialect_is_pg",
]
