"""附注公式失败运行记录必须跨调用方回滚存活（spec formula-explainability-and-operability-closure R4）。

改造前 ``execute_with_run`` 的 except 分支只把原事务里那条 run 标 failed 再 ``flush``；调用方随后
回滚，记录一起消失 —— 这正是真库 ``note_formula_run`` 里 failed 恒为 0 的原因（2026-12-01 现查：
2,460 次运行，partial 1,734 / succeeded 726 / **failed 0**），"为什么这节算不出来"查无实据。

判据必须是**真实事务行为**：先在一个会话里让执行体抛异常、再真回滚，然后**另开会话**查。
只断言"函数被调用过"测不出跨事务持久性（mock 永远是绿的）。

运行方式：由 ``tmp_formula_explain/probes/run_r4.py`` 建一次性 PG 库后执行，零污染共享库。
无可用 PG 时整文件跳过（而不是静默变绿）。
"""
from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
import sqlalchemy as sa

pytestmark = pytest.mark.skipif(
    not os.environ.get("GT_R4_DURABILITY_DB"),
    reason="需要一次性 PG 库；由 tmp_formula_explain/probes/run_r4.py 提供 GT_R4_DURABILITY_DB",
)

TRIGGER = "manual"


@pytest_asyncio.fixture(autouse=True)
async def _dispose_shared_engine():
    """每个用例后释放全局连接池。

    🔴 必须有：pytest-asyncio 给每个用例一个新事件循环，而 ``async_session()`` 用的是模块级
    全局 engine —— 池里缓存着上一个用例循环里建的连接，下一个用例拿到它就报
    ``Event loop is closed`` / ``'NoneType' object has no attribute 'send'``（本文件实测：
    用例 A 通过、B 与 C 全挂在 ``_advisory_lock`` 的取连接阶段）。
    """
    yield
    from app.core.database import engine

    await engine.dispose()


async def _boom(*_args, **_kwargs):
    raise RuntimeError("故意失败：附注公式执行体崩了")


def _case_section() -> str:
    """每个用例一个独立章节号，避免用例间互相看见对方的记录。"""
    return f"五、R4-{uuid.uuid4().hex[:8]}"


async def _run_rows(section: str):
    """另开会话查该章节的运行记录 —— 跨事务可见性是本判据的核心。"""
    from app.core.database import async_session
    from app.models.note_formula_models import NoteFormulaRun

    async with async_session() as db:
        return (await db.execute(
            sa.select(NoteFormulaRun).where(NoteFormulaRun.note_section == section)
        )).scalars().all()


@pytest.mark.asyncio
async def test_failed_run_survives_caller_rollback() -> None:
    """用例 A：执行体抛异常 + 调用方回滚 ⇒ 仍恰有 1 条 failed，且带错误摘要。"""
    from app.core.database import async_session
    from app.services.note_formula_provenance import execute_with_run

    section, pid, year = _case_section(), uuid.uuid4(), 2025
    async with async_session() as db:
        with pytest.raises(RuntimeError, match="故意失败"):
            await execute_with_run(
                _boom, db, pid, year, section,
                affected_addr_ids=None, cross_data=None, regenerate=False,
                triggered_by=None, trigger=TRIGGER,
            )
        await db.rollback()  # 调用方的真实行为：异常后回滚

    rows = await _run_rows(section)
    failed = [r for r in rows if r.status == "failed"]
    assert len(failed) == 1, (
        f"回滚后应恰留 1 条 failed，实得 {len(failed)} 条（全部状态：{[r.status for r in rows]}）"
    )
    assert "RuntimeError" in (failed[0].error_summary or ""), "失败记录必须带错误摘要"
    assert failed[0].failed_count == 1
    assert failed[0].finished_at is not None, "失败记录必须收尾（finished_at 非空）"
    assert failed[0].trigger == TRIGGER and failed[0].year == year


@pytest.mark.asyncio
async def test_caller_commit_still_yields_single_failed_run() -> None:
    """用例 B：执行体抛异常 + 调用方提交 ⇒ failed 仍恰 1 条（原事务那条留作 running，不计 failed）。"""
    from app.core.database import async_session
    from app.services.note_formula_provenance import execute_with_run

    section, pid, year = _case_section(), uuid.uuid4(), 2025
    async with async_session() as db:
        with pytest.raises(RuntimeError, match="故意失败"):
            await execute_with_run(
                _boom, db, pid, year, section,
                affected_addr_ids=None, cross_data=None, regenerate=False,
                triggered_by=None, trigger=TRIGGER,
            )
        await db.commit()  # 少见但合法：调用方选择保留已提交的部分工作

    rows = await _run_rows(section)
    failed = [r for r in rows if r.status == "failed"]
    assert len(failed) == 1, (
        f"不得出现两条 failed，实得 {len(failed)} 条（全部状态：{[r.status for r in rows]}）"
    )
    assert all(r.status in {"failed", "running"} for r in rows), (
        f"原事务那条只应留作 running，实得 {[r.status for r in rows]}"
    )


@pytest.mark.asyncio
async def test_recording_failure_never_masks_original_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用例 C：留痕自身崩了也不能替换原异常（否则真正的失败原因被掩盖）。"""
    from app.core.database import async_session
    from app.services import note_formula_provenance as svc

    def _broken_session(*_args, **_kwargs):
        raise OSError("留痕用的连接池挂了")

    monkeypatch.setattr("app.core.database.async_session", _broken_session)

    section, pid, year = _case_section(), uuid.uuid4(), 2025
    async with async_session() as db:
        # 原异常必须原样上抛：类型 RuntimeError、消息是执行体的，而不是 OSError
        with pytest.raises(RuntimeError, match="故意失败"):
            await svc.execute_with_run(
                _boom, db, pid, year, section,
                affected_addr_ids=None, cross_data=None, regenerate=False,
                triggered_by=None, trigger=TRIGGER,
            )
        await db.rollback()


@pytest.mark.asyncio
async def test_record_run_failure_reports_outcome() -> None:
    """``record_run_failure`` 返回是否写成功，供诊断；成功路径必须真落库。"""
    from app.services.note_formula_provenance import record_run_failure

    section, pid, year = _case_section(), uuid.uuid4(), 2025
    ok = await record_run_failure(
        project_id=pid, year=year, note_section=section, trigger=TRIGGER,
        triggered_by=None, error=RuntimeError("直接调用留痕"),
        superseded_run_id=uuid.uuid4(),
    )
    assert ok is True
    rows = await _run_rows(section)
    assert len(rows) == 1 and rows[0].status == "failed"
    assert "随调用方事务回滚" in (rows[0].error_summary or ""), "应写明原记录随回滚消失"
