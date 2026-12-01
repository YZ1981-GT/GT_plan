"""发布记录与公式历史的翻页（spec formula-explainability-and-operability-closure R7）。

改造前两处都只能看「最近一页」：发布记录固定取 100 条、公式历史固定取 200 条，
都没有翻页入口 —— 更早的记录在界面上**完全不存在**，而用户看到的是一张「完整」的表。
对以留痕为生命线的模块，这等于「看不见就等于没发生」。

两处分页方式故意不同，依据各自的过滤位置：

* 发布记录 = **游标**。非 admin 的可见性规则④（模板）在 Python 里逐条判定，
  SQL 的 OFFSET 作用在过滤**前**的行上 ⇒ 第二页会跳过或重复不定数量的可见记录。
  本文件 `test_cursor_paging_does_not_skip_or_duplicate_for_non_admin` 正是钉这一条。
* 公式历史 = **limit + offset**。过滤全在 SQL 里，OFFSET 口径正确；返回体保持裸数组
  （唯一消费方是公式历史页，改信封是破坏性变更、收益只有一个总数）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
import sqlalchemy as sa
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.core.database import get_db
from app.deps import get_current_user
from app.models.formula_setting_models import FormulaPublish
from app.routers import formula_settings as fs_router

from ._env import add_project, add_user, make_db

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
PUBLISHES = "/api/formula-settings/publishes"


def _pub(*, minutes: int, scope: str, visible: bool, source_project: uuid.UUID,
         published_at: datetime | None = None) -> FormulaPublish:
    """``visible=True`` → 已发布的全局记录（规则①，人人可见）；
    ``False`` → 别人项目的「应用到指定项目」（规则③不命中 ⇒ 非 admin 不可见）。"""
    common = dict(id=uuid.uuid4(), domain="report", scope=scope,
                  published_at=published_at if published_at is not None else T0 + timedelta(minutes=minutes))
    if visible:
        return FormulaPublish(target="global", status="published", source="global_edit", **common)
    return FormulaPublish(target="projects", status="published", source="apply_to_projects",
                          source_project_id=source_project, summary={"changed_projects": []}, **common)


@pytest_asyncio.fixture
async def api():
    """10 条发布记录：按时间倒序交替「可见 / 不可见」（非 admin 视角）。

    ``scope`` 每次随机：快照库 ``formula_publish`` 虽然现在是 0 行，查询仍带 scope 隔离，
    将来有数据时本文件的期望集合不会漂移（与 ``_publish_fixtures`` 同一手法）。
    """
    scope = f"pg_scope_{uuid.uuid4().hex[:8]}"
    async with make_db() as factory:
        async with factory() as db:
            other = await add_project(db, "别人的项目")
            users = {"root": await add_user(db, "root", "admin"),
                     "member": await add_user(db, "member", "auditor")}
            # minutes 越大越新；倒序即 10,9,…,1。偶数 minutes 可见、奇数不可见 ⇒ 可见 5 条
            for minutes in range(1, 11):
                db.add(_pub(minutes=minutes, scope=scope, visible=minutes % 2 == 0, source_project=other))
            await db.commit()

        app = FastAPI()
        app.include_router(fs_router.router)
        who: dict = {"u": None}

        async def _db():
            async with factory() as s:
                yield s

        async def _user():
            if who["u"] is None:
                raise HTTPException(status_code=401, detail="未登录")
            return who["u"]

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = _user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            yield {"c": client, "scope": scope, "factory": factory,
                   "as": lambda n: who.update(u=users[n] if n else None)}


async def _page(api, *, limit: int, cursor: str | None = None, identity: str = "root"):
    api["as"](identity)
    params = {"scope": api["scope"], "limit": limit, "domain": "report"}
    if cursor:
        params["cursor"] = cursor
    resp = await api["c"].get(PUBLISHES, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _walk_all(api, *, limit: int, identity: str) -> list[str]:
    """按游标翻到底，返回逐页拼起来的 id 列表（含重复，便于断言不重复）。"""
    ids: list[str] = []
    cursor: str | None = None
    for _ in range(20):  # 安全上限：防判据写错时死循环
        body = await _page(api, limit=limit, cursor=cursor, identity=identity)
        ids.extend(item["id"] for item in body["items"])
        cursor = body["next_cursor"]
        if not cursor:
            return ids
    raise AssertionError("翻页没有终止，next_cursor 一直非空")


# ── 发布记录：游标翻页（R7.1）──────────────────────────────────────────────


async def test_first_page_gives_cursor_and_last_page_does_not(api):
    body = await _page(api, limit=4)
    assert len(body["items"]) == 4
    assert body["next_cursor"], "拿满一页就该给游标，否则界面无从知道还有更早的记录"
    # 末页：10 条按 4/4/2 分三页
    tail = await _page(api, limit=4, cursor=body["next_cursor"])
    last = await _page(api, limit=4, cursor=tail["next_cursor"])
    assert len(last["items"]) == 2
    assert last["next_cursor"] is None, "不足一页就是到底了，不能再给游标"


async def test_admin_cursor_paging_covers_every_record_exactly_once(api):
    ids = await _walk_all(api, limit=3, identity="root")
    assert len(ids) == len(set(ids)) == 10, "admin 翻页应不重不漏覆盖全部 10 条"
    async with api["factory"]() as db:
        expected = [str(r) for r in (await db.execute(
            sa.select(FormulaPublish.id).where(FormulaPublish.scope == api["scope"])
            .order_by(FormulaPublish.published_at.desc(), FormulaPublish.id.desc()))).scalars()]
    assert ids == expected, "顺序必须仍是 (published_at, id) 倒序"


async def test_cursor_paging_does_not_skip_or_duplicate_for_non_admin(api):
    """🔴 关键判据：非 admin 的可见性在 Python 里过滤，用 OFFSET 翻页必然错位。

    10 条里只有 5 条对该用户可见。逐页游标翻到底必须恰好得到这 5 条、不重不漏。
    """
    ids = await _walk_all(api, limit=2, identity="member")
    assert len(ids) == len(set(ids)), f"翻页出现重复条目：{ids}"
    one_shot = await _page(api, limit=200, identity="member")
    assert ids == [item["id"] for item in one_shot["items"]], "逐页结果必须与一次取全完全一致"
    assert len(ids) == 5, "该用户只应看到 5 条可见记录"


async def test_bad_cursor_is_rejected_not_silently_ignored(api):
    """坏游标静默当第一页会让用户看到「点下一页又回到开头」，分不清是没有更多还是参数坏了。"""
    api["as"]("root")
    for bad in ["abc", "2026-12-01T08:00:00+00:00", "not-a-time|" + str(uuid.uuid4()), "|"]:
        resp = await api["c"].get(PUBLISHES, params={"scope": api["scope"], "cursor": bad})
        assert resp.status_code == 400, f"{bad!r} 应被拒：{resp.text}"
        assert resp.json()["detail"]["code"] == "bad_cursor"


async def test_cursor_guard_against_missing_published_at_is_unreachable_by_schema():
    """端点在末条缺 ``published_at`` 时不给游标 —— 这条分支靠 schema 保证不可达，这里把它钉住。

    为什么留着这个防御：拼出 ``"None|<id>"`` 的游标会让下一次请求 400，用户看到的是
    「点下一页报错」。代价只是一个 and 条件。

    为什么现实中进不去：``formula_publish.published_at`` 是 **NOT NULL**（``_now_col()``），
    候选记录也带发布时间。谁把这列改成可空，本用例就会红 —— 那时必须回头确认
    「不给游标」是不是仍然是对的处置（否则候选记录之后的页会整段取不到）。
    """
    assert FormulaPublish.__table__.c.published_at.nullable is False


@pytest.mark.parametrize("limit", [0, 201])
async def test_limit_is_bounded(api, limit):
    api["as"]("root")
    resp = await api["c"].get(PUBLISHES, params={"scope": api["scope"], "limit": limit})
    assert resp.status_code == 422, "limit 必须有上下界，否则一个请求就能把连接池打满"


# ── 公式历史：limit + offset（R7.2）────────────────────────────────────────


HISTORY = "/api/formula-audit-log/{pid}/{year}"


@pytest_asyncio.fixture
async def history_api():
    """同一项目同一年度 5 条 ``formula.changed`` 留痕（ts 递增），外加 1 条别的年度。"""
    from app.models.audit_log_models import AuditLogEntry
    from app.models.core import Department

    async with make_db(extra_models=(Department,)) as factory:
        async with factory() as db:
            pid = await add_project(db, "历史翻页")
            user = await add_user(db, "root", "admin")
            for i in range(5):
                db.add(AuditLogEntry(
                    id=uuid.uuid4(), ts=T0 + timedelta(minutes=i), user_id=user.id,
                    action_type="formula.changed", object_type="formula_setting", object_id=None,
                    payload={"project_id": str(pid), "year": "2025", "module": "report",
                             "row_code": f"BS-00{i}", "action": "update",
                             "old_formula": "", "new_formula": f"TB('100{i}')"},
                    prev_hash="0" * 64, entry_hash=f"{i:064d}",
                ))
            db.add(AuditLogEntry(
                id=uuid.uuid4(), ts=T0, user_id=user.id, action_type="formula.changed",
                object_type="formula_setting", object_id=None,
                payload={"project_id": str(pid), "year": "2024", "module": "report",
                         "row_code": "OLD", "action": "update"},
                prev_hash="0" * 64, entry_hash="f" * 64,
            ))
            await db.commit()

        app = FastAPI()
        from app.routers import formula_audit_log as hist_router

        app.include_router(hist_router.router)

        async def _db():
            async with factory() as s:
                yield s

        async def _user():
            return user

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = _user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            yield {"c": client, "pid": pid}


async def _history(api, **params):
    resp = await api["c"].get(HISTORY.format(pid=api["pid"], year=2025), params=params)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, list), "返回体必须保持裸数组（改信封是破坏性变更）"
    return [item["row_code"] for item in body]


async def test_history_offset_pages_without_overlap(history_api):
    """offset 翻页不重不漏，且仍是 ts 倒序（最新的在前）。"""
    page1 = await _history(history_api, limit=2, offset=0)
    page2 = await _history(history_api, limit=2, offset=2)
    page3 = await _history(history_api, limit=2, offset=4)
    assert page1 == ["BS-004", "BS-003"]
    assert page2 == ["BS-002", "BS-001"]
    assert page3 == ["BS-000"], "最后一页不足 limit ⇒ 界面据此判断到底了"
    assert len(set(page1 + page2 + page3)) == 5


async def test_history_default_still_returns_newest_first_page(history_api):
    """不传分页参数时行为与改造前一致（offset 默认 0）。"""
    assert await _history(history_api) == ["BS-004", "BS-003", "BS-002", "BS-001", "BS-000"]


async def test_history_other_year_is_not_mixed_in(history_api):
    """翻页不能把别的年度的留痕带进来（offset 改了 SQL，年度过滤必须仍然生效）。"""
    everything = await _history(history_api, limit=200, offset=0)
    assert "OLD" not in everything


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 100000}, {"offset": -1}])
async def test_history_pagination_params_are_bounded(history_api, params):
    """``limit`` 原先是 ``int = 100`` **无上界**，而每条还要算 current_version（逐条查库）
    ⇒ 一个 ``limit=100000`` 的请求就能把连接池和 CPU 打满。"""
    resp = await history_api["c"].get(
        HISTORY.format(pid=history_api["pid"], year=2025), params=params)
    assert resp.status_code == 422, resp.text
