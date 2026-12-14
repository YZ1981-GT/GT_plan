"""读取层按工作台确认的表对应强制选表（spec consol-note-mapping-workbench 任务 4 / R7）。"""
from __future__ import annotations

from app.services.consol_note_standalone_reader import forced_table_index, read_source_table
from app.services.consol_note_workbench_source import normalize_table_key, table_identity_keys

CONSOL = {"headers": ["项目", "期末余额", "上年年末余额"], "rows": [["1年以内"], ["合计"]]}
TABLES = {"_tables": [
    {"name": "（1）按账龄披露应收账款", "headers": ["账龄", "期末余额", "上年年末余额"],
     "rows": [["1年以内", "100", "80"], ["合计", "100", "80"]]},
    {"name": "账龄明细（补充）", "headers": ["账龄", "期末余额", "上年年末余额"],
     "rows": [["1年以内", "7", "6"], ["合计", "7", "6"]]},
    {"name": "账龄明细（补充）", "headers": ["账龄", "期末余额", "上年年末余额"],
     "rows": [["1年以内", "9", "8"], ["合计", "9", "8"]]},
]}


def test_identity_keys_ordinal_and_fallback_names():
    keys = table_identity_keys(TABLES["_tables"] + [{"rows": []}, "非表格"], section_title="应收账款")
    assert keys[1] == (normalize_table_key("账龄明细（补充）"), 0)
    assert keys[2] == (normalize_table_key("账龄明细（补充）"), 1)
    assert keys[3] == (normalize_table_key("应收账款"), 0), "无名表按章节标题取名"
    assert keys[4] == (None, 0)


def test_auto_choice_reads_named_table_without_forced():
    src = read_source_table(TABLES, consol_table=CONSOL, table_name="（1）按账龄披露应收账款", section_title="应收账款")
    assert src.usable and src.rows[0]["values"][0] == 100


def test_forced_table_overrides_auto_choice():
    forced = (normalize_table_key("账龄明细（补充）"), 1, "账龄明细（补充）")
    assert forced_table_index(TABLES["_tables"], forced) == 2
    src = read_source_table(TABLES, consol_table=CONSOL, table_name="（1）按账龄披露应收账款",
                            section_title="应收账款", forced_table=forced)
    assert src.usable and src.table_choice == "workbench"
    assert src.table_name == "账龄明细（补充）" and src.rows[0]["values"][0] == 9


def test_forced_table_gone_is_stale_not_fallback():
    forced = (normalize_table_key("已删掉的表"), 0, "已删掉的表")
    src = read_source_table(TABLES, consol_table=CONSOL, table_name="（1）按账龄披露应收账款",
                            section_title="应收账款", forced_table=forced)
    assert src.status_code == "stale" and not src.usable and not src.rows
    assert "已删掉的表" in src.reason and "工作台" in src.reason


async def test_confirmed_choices_missing_table_falls_back_without_breaking_session():
    """V287 未落库（热重载不跑迁移）：返回空、会话仍可用，拉数照旧自动认表。"""
    import uuid

    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.services.consol_note_detail_source_service import confirmed_table_choices

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with async_sessionmaker(engine, class_=AsyncSession)() as db:
        assert await confirmed_table_choices(db, uuid.uuid4(), 2025, "五-5-1") == {}
        assert (await db.execute(sa.text("SELECT 1"))).scalar() == 1
    await engine.dispose()


async def test_confirmed_choices_reads_only_active_confirmed_rows():
    import uuid
    from datetime import datetime, timezone

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.models.consol_note_workbench_models import ConsolNoteTableMapping
    from app.services.consol_note_detail_source_service import confirmed_table_choices

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: ConsolNoteTableMapping.__table__.create(c))
    pid, a, b, c = (uuid.uuid4() for _ in range(4))
    now = datetime.now(timezone.utc)

    def row(entity, key, **kw):
        return ConsolNoteTableMapping(project_id=pid, year=2025, consol_section_id="五-5-1", entity_node_key=str(entity),
                                      entity_project_id=entity, source_table_key=key, source_table_name=key, **kw)

    async with async_sessionmaker(engine, class_=AsyncSession)() as db:
        db.add_all([row(a, "k1", source_table_ordinal=1, confirmed_at=now), row(b, "k2"),
                    row(c, "k3", confirmed_at=now, is_active=False)])
        await db.commit()
        assert await confirmed_table_choices(db, pid, 2025, "五-5-1") == {a: ("k1", 1, "k1")}
        assert await confirmed_table_choices(db, pid, 2025, "五-5-2") == {}
    await engine.dispose()
