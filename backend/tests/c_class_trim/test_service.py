"""C 类一键裁剪服务（spec c-class-one-click-trim R2 / R3）：SQLite 真 ORM + 真实粗裁 preview / apply。

- 默认勾选执行：表级记录写入；整行全裁的程序行走粗裁（理由码 c_class_simplified），已生成底稿进回收站；
  其他原因裁掉的程序行与它管的表锁定、不动；
- 同一请求重试不重复写；摘要不符 409；理由为空 422；A 类 409、撤销不受分类限制；
- 部分恢复只恢复那一行；子程序表随组；锁定键请求了也不进目标。
"""
from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

import app.models  # noqa: E402, F401
from app.models.base import Base, ProjectStatus  # noqa: E402
from app.models.core import Project  # noqa: E402
from app.models.procedure_models import ProcedureInstance, WorkpaperSheetTrim  # noqa: E402
from app.models.workpaper_models import WorkingPaper, WpIndex, WpSourceType, WpStatus  # noqa: E402
from app.services import c_class_trim_service as svc  # noqa: E402
from app.services.c_class_trim_profile import load_profile  # noqa: E402

pytestmark = pytest.mark.asyncio
REASON = "C 类业务按简化方案裁剪"
ROWS = (("D1", "D", "execute"), ("D2-1至D2-4", "D", "execute"), ("D2-5", "D", "execute"),
        ("D2-6至D2-13", "D", "execute"), ("D4-22至D4-32", "D", "execute"), ("D5", "D", "not_applicable"),
        ("E1-14至E1-15", "E", "execute"))


async def _make_world(category: str | None):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(sa.text("CREATE TABLE checklist_responses (id TEXT PRIMARY KEY, project_id TEXT, "
                                   "wp_id TEXT NOT NULL, item_id TEXT, updated_by TEXT)"))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    project = Project(id=uuid.uuid4(), name="【测试】C类一键裁剪", client_name="【测试】C类一键裁剪",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025,
                      business_category=category)
    async with factory() as s:
        s.add(project)
        await s.flush()
        for code in ("D2", "D2-5", "E1-14"):
            idx = WpIndex(project_id=project.id, wp_code=code, wp_name=f"底稿{code}", audit_cycle=code[0],
                          status=WpStatus.not_started)
            s.add(idx)
            await s.flush()
            s.add(WorkingPaper(project_id=project.id, wp_index_id=idx.id, file_path="",
                               source_type=WpSourceType.template, file_version=1))
        for code, cycle, status in ROWS:
            s.add(ProcedureInstance(
                project_id=project.id, audit_cycle=cycle, procedure_code=code, procedure_name=f"程序{code}",
                status=status, wp_code=code,
                skip_reason="自动裁剪：该科目在试算平衡表中无数据" if status != "execute" else None,
                suggestion_state={"reason_code": "no_data"} if status != "execute" else None))
        await s.commit()
    return engine, {"factory": factory, "pid": project.id, "user": uuid.uuid4()}


@pytest.fixture
async def world():
    engine, w = await _make_world("C")
    yield w
    await engine.dispose()


def _defaults() -> list[str]:
    return sorted(k for k, item in load_profile().items.items() if item.trim)


async def _preview(w, keys, reason=REASON) -> dict:
    async with w["factory"]() as s:
        out = await svc.preview(s, w["pid"], actor_user_id=w["user"], trim_keys=keys, reason=reason)
        await s.commit()
    return out


async def _apply(w, keys, pv, *, reason=REASON, request_id=None, digest=None) -> dict:
    async with w["factory"]() as s:
        try:
            out = await svc.apply(
                s, w["pid"], actor_user_id=w["user"], trim_keys=keys, reason=reason,
                plan_digest=digest or pv["plan_digest"],
                preview_id=uuid.UUID(pv["preview_id"]) if pv["preview_id"] else None,
                request_id=request_id or uuid.uuid4().hex)
        except Exception:
            await s.rollback()
            raise
        await s.commit()
    return out


async def _state(w) -> dict:
    async with w["factory"]() as s:
        rows = {r.procedure_code: r for r in (await s.execute(
            sa.select(ProcedureInstance).where(ProcedureInstance.project_id == w["pid"]))).scalars()}
        trims = (await s.execute(sa.select(WorkpaperSheetTrim).where(WorkpaperSheetTrim.project_id == w["pid"])))\
            .scalars().all()
        idx = {i.wp_code: i.is_deleted for i in (await s.execute(
            sa.select(WpIndex).where(WpIndex.project_id == w["pid"]))).scalars()}
    return {"rows": rows, "active": {t.trim_key for t in trims if not t.is_deleted},
            "deleted": [t for t in trims if t.is_deleted], "idx": idx}


async def test_plan_view_marks_defaults_and_locks(world):
    async with world["factory"]() as s:
        plan = await svc.plan_view(s, world["pid"])
    assert plan["classification"]["eligible"] is True and plan["applied"]["count"] == 0
    accounts = {a["code"]: a for c in plan["cycles"] for a in c["accounts"]}
    d2 = {x["key"]: x for x in accounts["D2"]["sheets"]}
    assert d2["D2-5"]["default_trim"] is True and d2["D2-5"]["trimmed"] is False and not d2["D2-5"]["locked"]
    assert d2["D2-1"]["locked"] and d2["D2A"]["locked"] and d2["附注上市"]["locked"]
    d5 = {x["key"]: x for x in accounts["D5"]["sheets"]}
    assert d5["D5-2"]["trimmed"] is True and d5["D5-2"]["locked"] and "程序行 D5" in d5["D5-2"]["lock_reason"]
    assert [r["key"] for r in accounts["K8"]["program_rows"]] == ["K8A#6", "K8A#10", "K8A#13"]


async def _generated(w) -> set[str]:
    async with w["factory"]() as s:
        plan = await svc.plan_view(s, w["pid"])
    return {a["code"] for c in plan["cycles"] for a in c["accounts"] if a["generated"]}


async def _status(w) -> dict:
    async with w["factory"]() as s:
        return await svc.status_view(s, w["pid"])


async def test_plan_marks_generated_accounts_and_status_follows_records(world):
    async with world["factory"]() as s:  # 编码按科目归并：K10-1 归 K10 不归 K1，程序表册 I1A 归 I1
        for code in ("K10-1", "I1A"):
            idx = WpIndex(project_id=world["pid"], wp_code=code, wp_name=f"底稿{code}", audit_cycle=code[0],
                          status=WpStatus.not_started)
            s.add(idx)
            await s.flush()
            s.add(WorkingPaper(project_id=world["pid"], wp_index_id=idx.id, file_path="",
                               source_type=WpSourceType.template, file_version=1))
        await s.commit()
    assert await _generated(world) == {"D2", "E1", "K10", "I1"}
    assert await _status(world) == {"active": False}
    keys = _defaults()
    await _apply(world, keys, await _preview(world, keys))
    assert await _status(world) == {"active": True}
    assert await _generated(world) == {"D2", "K10", "I1"}  # E1 只生成了 E1-14，已随整行裁剪进回收站
    await _apply(world, [], await _preview(world, [], reason=""), reason="")
    assert await _status(world) == {"active": False}  # 撤销后不再算有生效的 C 类裁剪


async def test_default_apply_writes_sheet_trims_and_trims_full_rows(world):
    keys = _defaults()
    pv = await _preview(world, keys)
    assert {r["code"] for r in pv["rows_to_trim"]} == {"D2-5", "D4-22至D4-32", "E1-14至E1-15"}
    assert set(pv["recycle_preview"]["to_recycle"]) == {"D2-5", "E1-14"}
    assert "D5-4" not in pv["sheets_to_trim"]  # D5 整科目已因无数据裁掉 ⇒ 锁定
    res = await _apply(world, keys, pv)
    st = await _state(world)
    assert res["sheets_trimmed"] == len(pv["sheets_to_trim"]) and "D4-22A" in st["active"]
    assert st["rows"]["D2-5"].status == "not_applicable"
    assert st["rows"]["D2-5"].suggestion_state["reason_code"] == "c_class_simplified"
    assert st["rows"]["D2-5"].skip_reason == REASON
    assert st["rows"]["D2-6至D2-13"].status == "execute" and st["rows"]["D1"].status == "execute"
    assert st["rows"]["D5"].suggestion_state["reason_code"] == "no_data"  # 其他原因的裁剪不动
    assert st["idx"]["D2-5"] is True and st["idx"]["E1-14"] is True and st["idx"]["D2"] is False
    assert "K8A#6" in st["active"] and "D2-7" not in st["active"] and "D1-1" not in st["active"]


async def test_retry_same_request_is_idempotent(world):
    keys = _defaults()
    pv = await _preview(world, keys)
    await _apply(world, keys, pv, request_id="req-1")
    before = await _state(world)
    again = await _apply(world, keys, pv, request_id="req-1")
    after = await _state(world)
    assert again["sheets_trimmed"] == 0 and again["rows_trimmed"] == []
    assert after["active"] == before["active"] and len(after["deleted"]) == 0


async def test_revert_restores_only_c_class_trims(world):
    keys = _defaults()
    await _apply(world, keys, await _preview(world, keys))
    pv = await _preview(world, [], reason="")
    assert {r["code"] for r in pv["rows_to_restore"]} == {"D2-5", "D4-22至D4-32", "E1-14至E1-15"}
    await _apply(world, [], pv, reason="")
    st = await _state(world)
    assert st["active"] == set() and all(t.deleted_by == world["user"] for t in st["deleted"])
    assert st["rows"]["D2-5"].status == "execute" and st["idx"]["D2-5"] is False and st["idx"]["E1-14"] is False
    assert st["rows"]["D5"].status == "not_applicable"


async def test_partial_uncheck_restores_that_row(world):
    keys = _defaults()
    await _apply(world, keys, await _preview(world, keys))
    rest = [k for k in keys if k != "D2-5"]
    pv = await _preview(world, rest)
    assert [r["code"] for r in pv["rows_to_restore"]] == ["D2-5"] and pv["sheets_to_restore"] == ["D2-5"]
    assert pv["rows_to_trim"] == [] and pv["sheets_to_trim"] == []
    await _apply(world, rest, pv)
    st = await _state(world)
    assert st["rows"]["D2-5"].status == "execute" and "D2-5" not in st["active"]
    assert st["rows"]["E1-14至E1-15"].status == "not_applicable"


async def test_subprogram_follows_group_and_locked_keys_ignored(world):
    keys = [k for k in _defaults() if k != "D4-23"] + ["D1-1", "D2A", "D5-2"]
    pv = await _preview(world, keys)
    assert "D4-22A" not in pv["sheets_to_trim"] and "D4-24" in pv["sheets_to_trim"]
    assert not {"D1-1", "D2A", "D5-2"} & set(pv["sheets_to_trim"])
    assert "D4-22至D4-32" not in {r["code"] for r in pv["rows_to_trim"]}


async def test_subprogram_restored_when_group_member_unchecked(world):
    keys = _defaults()
    await _apply(world, keys, await _preview(world, keys))
    assert "D4-22A" in (await _state(world))["active"]
    rest = [k for k in keys if k != "D4-23"]
    pv = await _preview(world, rest)
    assert pv["sheets_to_restore"] == ["D4-22A", "D4-23"] and pv["sheets_to_trim"] == []
    assert [r["code"] for r in pv["rows_to_restore"]] == ["D4-22至D4-32"]
    await _apply(world, rest, pv)
    st = await _state(world)
    assert not {"D4-22A", "D4-23"} & st["active"] and "D4-24" in st["active"]
    assert st["rows"]["D4-22至D4-32"].status == "execute"


async def test_apply_writes_one_operation_log_per_change(world, monkeypatch):
    from unittest.mock import AsyncMock

    log = AsyncMock()
    monkeypatch.setattr(type(svc.audit_logger), "log_action", log)
    keys = _defaults()
    pv = await _preview(world, keys)
    await _apply(world, keys, pv, request_id="req-log")
    assert log.await_count == 1
    kw = log.await_args.kwargs
    assert kw["action"] == svc.ACTION_APPLIED and kw["project_id"] == world["pid"] and kw["request_id"] == "req-log"
    assert set(kw["details"]["trimmed_keys"]) == set(pv["sheets_to_trim"] + pv["program_rows_to_trim"])
    assert set(kw["details"]["rows_trimmed"]) == {"D2-5", "D4-22至D4-32", "E1-14至E1-15"}
    await _apply(world, keys, pv, request_id="req-log")  # 同一请求重试：没有变化，不再记
    assert log.await_count == 1
    log.side_effect = RuntimeError("队列不可用")  # 日志写失败不影响撤销
    await _apply(world, [], await _preview(world, [], reason=""), reason="")
    assert log.await_count == 2 and "D4-22A" in log.await_args.kwargs["details"]["restored_keys"]
    assert (await _state(world))["active"] == set()


async def test_stale_preview_after_other_apply_is_rejected(world):
    """两人基于同一现状各自预览：A 先执行，B 再按旧预览执行 ⇒ 409。

    B 的确认框是按执行前的现状算的，没有「恢复 K8A#6」这一项；放行就等于替 B 恢复了 A 刚裁的专项行（R3.4）。"""
    keys_a = _defaults()
    keys_b = [k for k in keys_a if k != "K8A#6"]
    pv_a = await _preview(world, keys_a)
    pv_b = await _preview(world, keys_b)
    await _apply(world, keys_a, pv_a)
    with pytest.raises(HTTPException) as ei:
        await _apply(world, keys_b, pv_b)
    assert ei.value.status_code == 409 and ei.value.detail["error"] == svc.PLAN_CHANGED
    assert "K8A#6" in (await _state(world))["active"]


async def test_same_selection_applied_by_two_users_second_is_noop(world):
    """另一人已经做了同样的修改：现状就是目标，后执行的一方无变化成功（不报 409、不重复写）。"""
    keys = _defaults()
    pv1 = await _preview(world, keys)
    pv2 = await _preview(world, keys)
    await _apply(world, keys, pv1)
    before = await _state(world)
    again = await _apply(world, keys, pv2)
    after = await _state(world)
    assert again["sheets_trimmed"] == 0 and again["rows_trimmed"] == [] and again["active_count"] == len(before["active"])
    assert after["active"] == before["active"] and len(after["deleted"]) == 0


async def test_digest_mismatch_and_empty_reason(world):
    keys = _defaults()
    pv = await _preview(world, keys)
    with pytest.raises(HTTPException) as ei:
        await _apply(world, keys[1:], pv)
    assert ei.value.status_code == 409 and ei.value.detail["error"] == svc.PLAN_CHANGED
    with pytest.raises(HTTPException) as ei:
        await _preview(world, keys, reason="  ")
    assert ei.value.status_code == 422
    assert (await _state(world))["active"] == set()


async def test_a_class_cannot_trim_but_can_revert():
    engine, w = await _make_world("A1")
    try:
        with pytest.raises(HTTPException) as ei:
            await _preview(w, _defaults())
        assert ei.value.status_code == 409 and ei.value.detail["error"] == svc.NOT_ELIGIBLE
        async with w["factory"]() as s:
            s.add(WorkpaperSheetTrim(project_id=w["pid"], trim_key="D1-6", kind="sheet", account_code="D1",
                                     reason=REASON))
            await s.commit()
        pv = await _preview(w, [], reason="")
        assert pv["sheets_to_restore"] == ["D1-6"]
        await _apply(w, [], pv, reason="")
        assert (await _state(w))["active"] == set()
    finally:
        await engine.dispose()


async def test_unclassified_project_cannot_trim_but_can_revert():
    """R5：未填质控业务分类不能执行 C 类裁剪（以前按 C 类放行）；撤销照常。"""
    engine, w = await _make_world(None)
    try:
        async with w["factory"]() as s:
            plan = await svc.plan_view(s, w["pid"])
        assert plan["classification"]["eligible"] is False and plan["classification"]["defaulted"] is True
        assert "未填写质控业务分类" in plan["classification"]["message"]
        with pytest.raises(HTTPException) as ei:
            await _preview(w, _defaults())
        assert ei.value.status_code == 409 and ei.value.detail["error"] == svc.NOT_ELIGIBLE
        assert "未填写质控业务分类" in ei.value.detail["message"]
        async with w["factory"]() as s:
            s.add(WorkpaperSheetTrim(project_id=w["pid"], trim_key="D1-6", kind="sheet", account_code="D1",
                                     reason=REASON))
            await s.commit()
        pv = await _preview(w, [], reason="")
        await _apply(w, [], pv, reason="")
        assert (await _state(w))["active"] == set()
    finally:
        await engine.dispose()


async def _set_parent(w, category, scenario="normal", name="【测试】上级合并项目"):
    parent = Project(id=uuid.uuid4(), name=name, client_name=name, status=ProjectStatus.execution,
                     template_type="soe", report_scope="consolidated", audit_year=2025,
                     business_category=category, scenario=scenario)
    async with w["factory"]() as s:
        s.add(parent)
        await s.flush()
        await s.execute(sa.update(Project).where(Project.id == w["pid"]).values(parent_project_id=parent.id))
        await s.commit()


async def _parent_warning(w):
    async with w["factory"]() as s:
        return (await svc.plan_view(s, w["pid"]))["classification"]["parent_warning"]


@pytest.mark.parametrize("category, scenario, expect", [
    ("A", "listed", ["A 类", "上市公司年审", "集团审计指令"]),
    ("A1", "normal", ["A1 类"]),
    ("B", "ipo", ["IPO 申报"]),
])
async def test_parent_a_class_or_capital_market_warns(world, category, scenario, expect):
    await _set_parent(world, category, scenario)
    warning = await _parent_warning(world)
    assert warning and all(text in warning for text in expect) and "【测试】上级合并项目" in warning
    async with world["factory"]() as s:  # 只提醒不阻断
        assert (await svc.plan_view(s, world["pid"]))["classification"]["eligible"] is True


@pytest.mark.parametrize("category", ["C", "B2", None])
async def test_parent_without_a_class_or_capital_market_no_warning(world, category):
    await _set_parent(world, category)
    assert await _parent_warning(world) is None


async def test_no_parent_no_warning(world):
    assert await _parent_warning(world) is None
