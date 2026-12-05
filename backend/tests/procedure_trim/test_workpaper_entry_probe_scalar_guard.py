"""探测 SQL 对 JSON 标量 parsed_data 的容错（2026-12-05 真库 `cannot delete from scalar` 让事务 aborted，
连带裁剪判据查询 InFailedSQLTransactionError）。"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest
import sqlalchemy as sa

_BACKEND = Path(__file__).resolve().parents[2]
_PROBE = _BACKEND / "app" / "services" / "workpaper_entry_probe.py"


def test_probe_sql_guards_jsonb_typeof():
    """`parsed_data - text[]` 必须只在 jsonb_typeof='object' 分支里出现（标量 / 数组 / null 不再撞运算符）。"""
    src = _PROBE.read_text("utf-8")
    m = re.search(r"jsonb_typeof\(wp\.parsed_data\)(?:(?!\n\s*\n).*?)(?:ELSE|END)", src, re.S)
    assert m, "探测 SQL 没有 jsonb_typeof 分流"
    block = m.group(0)
    assert block.count("WHEN 'object'") == 1 and "parsed_data - string_to_array" in block, \
        "剥键运算必须在 object 分支内"
    assert block.count("WHEN 'array'") == 1 and "jsonb_array_length" in block, "数组形态按非空数组判有录入"


@pytest.mark.pg_only
def test_probe_sql_runs_against_scalar_rows_pg():
    """真库把一条 parsed_data 换成 JSON 标量 null 再跑探测 SQL：不报 cannot delete from scalar；用后复原。"""
    from app.core.database import async_session
    from app.services.workpaper_entry_probe import _PROBE_SQL, SYSTEM_PARSED_DATA_KEYS

    async def main():
        async with async_session() as db:
            wid = (await db.execute(sa.text(
                "select wp.id from working_paper wp join wp_index wi on wi.id = wp.wp_index_id "
                "where wp.is_deleted = false and wi.is_deleted = false "
                "and jsonb_typeof(wp.parsed_data) = 'object' limit 1",
            ))).scalar()
            assert wid, "库里没有 parsed_data 为对象的底稿，无法构造标量反例"
            pid = (await db.execute(sa.text(
                "select wi.project_id from working_paper wp join wp_index wi on wi.id = wp.wp_index_id "
                "where wp.id = CAST(:i as uuid)",
            ).bindparams(i=str(wid)))).scalar()
            orig = (await db.execute(sa.text(
                "select parsed_data from working_paper where id = CAST(:i as uuid)",
            ).bindparams(i=str(wid)))).scalar()
            try:
                await db.execute(sa.text(
                    "update working_paper set parsed_data = 'null'::jsonb where id = CAST(:i as uuid)",
                ).bindparams(i=str(wid)))
                await db.commit()
                rows = (await db.execute(
                    sa.text(_PROBE_SQL).bindparams(sa.bindparam("codes", expanding=True)),
                    {"pid": str(pid), "sys_keys": ",".join(SYSTEM_PARSED_DATA_KEYS), "codes": ["D1", "E1"]},
                )).fetchall()
                await db.commit()
                assert isinstance(rows, list)
            finally:
                await db.execute(sa.text(
                    "update working_paper set parsed_data = CAST(:o as jsonb) where id = CAST(:i as uuid)",
                ).bindparams(i=str(wid), o=str(orig)))
                await db.commit()

    asyncio.run(main())
