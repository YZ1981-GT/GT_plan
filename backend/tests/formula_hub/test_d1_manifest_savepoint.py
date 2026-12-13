"""D1 公式中心：页签清册读取进保存点（spec d1-formula-center-value-and-binding-closure 任务 12.4，R10.1 / R10.2，
design C8「savepoint」、Error Handling「页签清册读取抛数据库错误」）。

SQLite 真会话（aiosqlite in-memory）。清册替身在会话上先插一行标记、再执行一条必错 SQL：

- 服务层入口 ``build_for_wp`` 不抛、返回降级清单（每条 ``degraded: true``）；
- 清册替身运行时会话处在保存点内（``in_nested_transaction()``）；
- 回滚只到保存点：替身插的标记行被撤、调用方事务里此前插的标记行还在，同一会话随后 ``SELECT 1`` 可执行。

SQLite 不会像 PG 那样在语句出错后把整个事务置为 aborted，所以「后续查询可执行」在 SQLite 上去掉保存点也成立；
能区分有无保存点的判据是上面两条（保存点标志 + 只撤替身那一行）。对照用例在内存里把 ``load_snapshot`` 源码去掉
保存点后 exec 成变异模块，跑同一场景，断言这两条判据都翻转。

另一条用例钉住清册调用链里既有的恢复分支（``wp_render_config`` Step 4b 与 ``resolve_package_sheets`` 在查询失败时
``await db.rollback()``）：保存点内调 ``session.rollback()`` 会回滚整个外层事务（SQLAlchemy 2.0 语义，与改动前相同），
退出保存点不抛错，``load_snapshot`` 后续读取照常完成。
"""
from __future__ import annotations

import sys
import types
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.services.formula_hub import d1_formula_instance as fi

WP_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
PROJECT_ID = uuid.UUID("99999999-8888-7777-6666-555555555555")
ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})

_WRAPPED = (
    "    async with db.begin_nested():\n"
    "        sheets = await (sheet_loader or manifest_sheet_codes)(db, wp_id)\n"
)
_UNWRAPPED = "    sheets = await (sheet_loader or manifest_sheet_codes)(db, wp_id)\n"


@pytest.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.execute(sa.text("CREATE TABLE marks (tag TEXT)"))
        # load_snapshot 清册之后的读取：checklist_responses（原生 SQL）与 projects.audit_year（无行 ⇒ 年度 None，
        # 值来源 / 运行记录不读库）
        await conn.execute(sa.text(
            "CREATE TABLE checklist_responses (wp_id TEXT, item_id TEXT, remark TEXT, conclusion TEXT, updated_at TEXT)"))
        await conn.execute(sa.text("CREATE TABLE projects (id TEXT, audit_year INTEGER)"))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _marks(db) -> list[str]:
    return sorted((await db.execute(sa.text("SELECT tag FROM marks"))).scalars().all())


async def _failing_manifest_scenario(module, factory) -> dict:
    """清册替身：记保存点标志 → 插标记行 → 必错 SQL。返回观测值，供正向用例与变异对照共用。"""
    seen: dict = {}

    async def broken_loader(db, _wp_id):
        seen["in_nested"] = db.in_nested_transaction()
        await db.execute(sa.text("INSERT INTO marks VALUES ('loader')"))
        await db.execute(sa.text("SELECT * FROM no_such_table"))
        raise AssertionError("必错 SQL 没有抛错")

    meta = fi.load_meta()
    async with factory() as db:
        await db.execute(sa.text("INSERT INTO marks VALUES ('caller')"))
        out = await module.build_for_wp(db, WP_ID, PROJECT_ID, meta_entries=meta, sheet_loader=broken_loader)
        select_one = (await db.execute(sa.text("SELECT 1"))).scalar_one()
        marks = await _marks(db)
    return {"out": out, "meta": meta, "in_nested": seen.get("in_nested"), "select_one": select_one, "marks": marks}


async def test_manifest_db_error_degrades_and_session_stays_usable(factory):
    obs = await _failing_manifest_scenario(fi, factory)

    out, meta = obs["out"], obs["meta"]
    assert len(out) == len(meta) and out and all(e["degraded"] is True for e in out)
    assert out == fi.degraded_entries(meta)
    assert obs["in_nested"] is True, "清册读取须在保存点内执行（R10.1）"
    assert obs["select_one"] == 1, "清册读取失败后同一会话须仍能查询（R10.2）"
    assert obs["marks"] == ["caller"], "回滚只到保存点：清册替身的写入撤销，调用方事务里的写入保留"


async def test_mutant_without_savepoint_is_caught(factory):
    """对照：内存里去掉清册读取的保存点后，保存点标志与「只撤替身那一行」两条判据都翻转。"""
    src = Path(fi.__file__).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert src.count(_WRAPPED) == 1, "load_snapshot 的清册读取不再是「保存点包一行」的形状，变异靶点须同步更新"
    name = "app.services.formula_hub._d1_formula_instance_mutant_12_4"
    mutant = types.ModuleType(name)
    mutant.__file__ = fi.__file__
    sys.modules[name] = mutant
    try:
        exec(compile(src.replace(_WRAPPED, _UNWRAPPED), fi.__file__, "exec"), mutant.__dict__)
        obs = await _failing_manifest_scenario(mutant, factory)
    finally:
        sys.modules.pop(name, None)

    assert all(e["degraded"] is True for e in obs["out"])  # 降级本身不靠保存点（build_for_wp 的 except）
    assert obs["in_nested"] is False
    assert obs["marks"] == ["caller", "loader"], "无保存点时替身写入不会被撤（PG 下此时整个事务已 aborted）"


async def test_render_config_recovery_rollback_inside_savepoint(factory):
    """清册调用链既有的恢复分支在保存点内调 ``session.rollback()``：退出保存点不抛、后续读取照常。"""
    calls: list[bool] = []

    async def loader_with_recovery_rollback(db, _wp_id):
        calls.append(db.in_nested_transaction())
        await db.execute(sa.text("INSERT INTO marks VALUES ('loader')"))
        await db.rollback()  # 同 wp_render_config Step 4b / resolve_package_sheets 的 except 分支
        return ALL_SHEETS

    meta = [e for e in fi.load_meta() if e.get("expand") != fi.EXPAND_AGING]  # 账龄段读取与本用例无关
    async with factory() as db:
        await db.execute(sa.text("INSERT INTO marks VALUES ('caller')"))
        snap = await fi.load_snapshot(db, WP_ID, PROJECT_ID, meta, sheet_loader=loader_with_recovery_rollback)
        marks = await _marks(db)
        assert (await db.execute(sa.text("SELECT 1"))).scalar_one() == 1

    assert calls == [True]
    assert snap.sheets == ALL_SHEETS and snap.values == {}
    # session.rollback() 回滚整个外层事务（含调用方的写入）——改动前同样如此，保存点不改变该行为
    assert marks == []


async def test_aging_config_db_error_degrades_only_aging_entry(factory, monkeypatch):
    """账龄配置读取进保存点（F11 方案 A）：``projects`` 表缺列 ⇒ 读整行项目必错。只回滚保存点，
    按账龄段展开的条目回退 degraded，其余条目照常展开；调用方写入保留、同一会话可继续查询。"""
    from app.services import aging_config_service as acs

    real = acs.get_effective_segments
    seen: dict = {}

    async def spy(project_id, subject, db):
        seen["in_nested"] = db.in_nested_transaction()
        await db.execute(sa.text("INSERT INTO marks VALUES ('aging')"))
        return await real(project_id, subject, db)  # projects 只有 id / audit_year 两列 ⇒ 必错

    async def all_sheets(_db, _wp_id):
        return ALL_SHEETS

    monkeypatch.setattr(acs, "get_effective_segments", spy)
    meta = fi.load_meta()
    async with factory() as db:
        await db.execute(sa.text("INSERT INTO marks VALUES ('caller')"))
        out = await fi.build_for_wp(db, WP_ID, PROJECT_ID, meta_entries=meta, sheet_loader=all_sheets)
        assert (await db.execute(sa.text("SELECT 1"))).scalar_one() == 1
        marks = await _marks(db)

    assert seen == {"in_nested": True}, "账龄配置须在保存点内读取"
    assert marks == ["caller"], "回滚只到保存点：账龄读取里的写入撤销，调用方写入保留"
    degraded = [e["id"] for e in out if e.get("degraded")]
    assert degraded == ["D1:附注上市:note.soe-portfolio-aging"], degraded
    assert any("instance_key" in e for e in out), "其余按票据种类展开的条目照常展开"
