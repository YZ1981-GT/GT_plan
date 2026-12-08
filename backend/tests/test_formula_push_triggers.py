"""公式推送事件触发（任务 11）：事件 → run；科目相交判定；只跑被保存的底稿；失败不冒泡；注册防重复。

spec: chain-closure-phase2-formula-push-engine · design §八 · 需求 2.1 / 2.2
「引擎写入不发 WORKPAPER_SAVED」由 test_formula_push_engine::test_engine_writes_never_publish_workpaper_saved 守卫。
"""
from __future__ import annotations

import types
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_schemas import EventPayload, EventType
from app.services.formula_push import triggers
from app.services.formula_push.engine import PushActionError

PID = uuid.uuid4()
WP = uuid.uuid4()


@pytest.fixture
def calls(monkeypatch):
    got: list[tuple] = []

    async def fake_push(project_id, year, trigger, *, wp_id=None, codes=None):
        normalized_codes = tuple(sorted(codes)) if codes is not None else None
        got.append((project_id, year, trigger, wp_id, normalized_codes))

    monkeypatch.setattr(triggers, "_push", fake_push)

    async def no_lookup(project_id, wp_id):
        return None

    monkeypatch.setattr(triggers, "_lookup_wp_code", no_lookup)
    return got


@pytest.fixture
def enq(monkeypatch):
    """TB 事件现在只入队耐久 headless 任务：记录入队 / 唤醒 / 即时推送 / 失败通知。"""
    import app.core.database as database
    from app.core import worker_wakeup
    from app.services import note_headless_refresh_executor as executor

    rec = types.SimpleNamespace(enqueued=[], woken=[], pushed=[], failed=[], result={"job_id": "j1", "created": True})

    async def fake_enqueue(db, project_id, year, *, actor_id=None, source_event=None):
        rec.enqueued.append((project_id, year, source_event))
        if isinstance(rec.result, BaseException):
            raise rec.result
        return rec.result

    async def fake_push(*a, **kw):
        rec.pushed.append((a, kw))

    async def fake_failed(project_id, year, trigger, exc):
        rec.failed.append((project_id, year, trigger, str(exc)))

    async def not_consolidated(project_id, **kw):
        return False

    monkeypatch.setattr(executor, "enqueue_headless_refresh", fake_enqueue)
    class _Sess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def commit(self):
            return None

    monkeypatch.setattr(database, "async_session", lambda: _Sess())
    monkeypatch.setattr(worker_wakeup, "wake_worker", lambda name: rec.woken.append(name))
    monkeypatch.setattr(triggers, "_push", fake_push)
    monkeypatch.setattr(triggers, "_notify_failed", fake_failed)
    monkeypatch.setattr(triggers, "_is_consolidated_project", not_consolidated)
    return rec



def tb(codes=None, year=2025, pid=PID) -> EventPayload:
    return EventPayload(event_type=EventType.TRIAL_BALANCE_UPDATED, project_id=pid, year=year, account_codes=codes)


def saved(wp_code="E1", wp_id=WP, year=2025) -> EventPayload:
    extra = {"wp_code": wp_code, "trigger": "checklist_response_save", "item_ids": ["E1-adj-cash-note"]}
    if wp_id is not None:
        extra["wp_id"] = str(wp_id)
    return EventPayload(event_type=EventType.WORKPAPER_SAVED, project_id=PID, year=year, extra=extra)


@pytest.mark.asyncio
@pytest.mark.parametrize("codes, fires, must_include", [
    (None, True, None), ([], True, None),                         # 全量重算
    (["1002"], True, {"E1"}), (["1001.01"], True, {"E1"}),
    (["6601", "1012.03"], True, {"E1"}),
    (["6601", "2202"], True, {"F4", "K8"}),  # 6601→F4（存货）, 2202→K8（应付职工薪酬）
    (["10"], False, None), (["01001"], False, None),
])
async def test_trial_balance_updated_fires_only_when_cash_accounts_touched(enq, codes, fires, must_include):
    """现行行为（f469b5257）：TB 事件一律入队一个全量 headless 任务，不再按科目前缀决定是否入队；
    科目前缀只决定 ``_matching_codes`` 会选中哪些 binding（``fires`` = 选中了 binding 或是全量重算）。"""
    await triggers.on_trial_balance_updated(tb(codes))
    assert len(enq.enqueued) == 1
    assert enq.pushed == [], "入队成功后不再即时 _push"
    selected = triggers._matching_codes(codes)
    if must_include is None:
        if fires:
            assert not selected, "全量重算没有选中集合"
    else:
        assert must_include <= selected, f"应至少包含 {must_include}，实得 {selected}"
    assert fires == (not codes or bool(selected)), f"binding 选中结果与预期不符：{selected}"


@pytest.mark.asyncio
async def test_trial_balance_updated_passes_only_matching_binding_codes():
    # K1 已永久注册（account_prefixes = ('1221', '1231-03')）；验证科目前缀过滤逻辑。
    codes = triggers._matching_codes(["1001", "1221.01"])
    assert "E1" in codes and "K1" in codes
    codes2 = triggers._matching_codes(["1001"])
    assert "E1" in codes2 and "K1" not in codes2
    assert triggers._matching_codes(["9999"]) == set()


@pytest.mark.asyncio
async def test_trial_balance_updated_empty_codes_preserve_full_rebuild_compatibility(enq):
    await triggers.on_trial_balance_updated(tb([]))
    assert enq.enqueued == [(PID, 2025, "TRIAL_BALANCE_UPDATED")]
    assert enq.woken == ["platform_job_worker"]
    assert enq.pushed == [] and enq.failed == []


@pytest.mark.asyncio
async def test_trial_balance_updated_without_year_is_not_guessed(enq):
    await triggers.on_trial_balance_updated(tb(year=None))
    assert enq.enqueued == [] and enq.pushed == [], "缺年度不猜（不 `or 2025`）"


@pytest.mark.asyncio
async def test_trial_balance_enqueue_error_falls_back_to_immediate_push(enq):
    """入队失败（result.error）回退到即时 formula_push，不静默丢失。"""
    enq.result = {"error": "manifest 过期"}
    await triggers.on_trial_balance_updated(tb(["1002"]))
    assert enq.woken == []
    assert [a[:3] for a, _ in enq.pushed] == [(PID, 2025, "TRIAL_BALANCE_UPDATED")]


@pytest.mark.asyncio
async def test_trial_balance_enqueue_exception_falls_back_to_immediate_push(enq):
    enq.result = RuntimeError("boom")
    await triggers.on_trial_balance_updated(tb(None))
    assert enq.woken == []
    assert [a[:3] for a, _ in enq.pushed] == [(PID, 2025, "TRIAL_BALANCE_UPDATED")]


@pytest.mark.asyncio
async def test_trial_balance_skips_consolidated_project(enq, monkeypatch):
    async def yes(project_id, **kw):
        return True

    monkeypatch.setattr(triggers, "_is_consolidated_project", yes)
    await triggers.on_trial_balance_updated(tb(None))
    assert enq.enqueued == []



@pytest.mark.asyncio
@pytest.mark.parametrize("wp_owned, index_owned, wp_deleted, index_deleted, expected", [
    (True, True, False, False, "K1-1"),
    (False, True, False, False, None),
    (True, False, False, False, None),
    (False, False, False, False, None),
    (True, True, True, False, None),
    (True, True, False, True, None),
], ids=["active", "foreign-paper", "foreign-index", "foreign-both", "deleted-paper", "deleted-index"])
async def test_lookup_wp_code_enforces_project_and_soft_delete(
    monkeypatch, wp_owned, index_owned, wp_deleted, index_deleted, expected,
):
    import app.core.database as database

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        project_id, other_project, wp_id, index_id = (uuid.uuid4() for _ in range(4))
        async with engine.begin() as conn:
            await conn.execute(sa.text(
                "CREATE TABLE wp_index (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, "
                "wp_code TEXT NOT NULL, is_deleted BOOLEAN NOT NULL DEFAULT 0)"
            ))
            await conn.execute(sa.text(
                "CREATE TABLE working_paper (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, "
                "wp_index_id TEXT NOT NULL, is_deleted BOOLEAN NOT NULL DEFAULT 0)"
            ))
            await conn.execute(sa.text(
                "INSERT INTO wp_index (id, project_id, wp_code, is_deleted) "
                "VALUES (:id, :pid, 'K1-1', :deleted)"
            ), {"id": str(index_id), "pid": str(project_id if index_owned else other_project),
                "deleted": index_deleted})
            await conn.execute(sa.text(
                "INSERT INTO working_paper (id, project_id, wp_index_id, is_deleted) "
                "VALUES (:id, :pid, :index_id, :deleted)"
            ), {"id": str(wp_id), "pid": str(project_id if wp_owned else other_project),
                "index_id": str(index_id), "deleted": wp_deleted})
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        monkeypatch.setattr(database, "async_session", factory)
        assert await triggers._lookup_wp_code(project_id, wp_id) == expected
        assert await triggers._lookup_wp_code(project_id, uuid.uuid4()) is None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_workpaper_saved_runs_only_that_e1_workpaper(calls):
    await triggers.on_workpaper_saved(saved())
    assert calls == [(PID, 2025, "WORKPAPER_SAVED", WP, ("E1",))]


@pytest.mark.asyncio
async def test_workpaper_saved_normalizes_registered_subcode(monkeypatch, calls):
    # K1 已永久注册，K1-1 归到主编码 K1
    await triggers.on_workpaper_saved(saved(wp_code="K1-1"))
    assert len(calls) == 1
    _, _, _, _, codes = calls[0]
    assert codes == ("K1",)


@pytest.mark.asyncio
async def test_workpaper_saved_looks_up_missing_code_and_normalizes_subcode(monkeypatch, calls):
    # K1 已永久注册；测试 wp_code 缺失时的反查路径
    async def lookup(project_id, wp_id):
        assert (project_id, wp_id) == (PID, WP)
        return "K1-1"

    monkeypatch.setattr(triggers, "_lookup_wp_code", lookup)
    await triggers.on_workpaper_saved(saved(wp_code=None))
    assert len(calls) == 1
    _, _, _, _, codes = calls[0]
    assert codes == ("K1",)


@pytest.mark.asyncio
async def test_workpaper_saved_ignores_unregistered_subcode(calls):
    # Z9 未注册 → Z9-1 保存不触发推送
    await triggers.on_workpaper_saved(saved(wp_code="Z9-1"))
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("event", [saved(wp_code="Z9"), saved(wp_code=None), saved(wp_id=None), saved(year=None)])
async def test_workpaper_saved_ignores_other_or_incomplete_events(calls, event):
    await triggers.on_workpaper_saved(event)
    assert calls == []


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.mark.asyncio
async def test_push_failure_does_not_propagate_and_notifies_sync_failed(monkeypatch):
    """事件是上游提交后的副作用：推送失败不冒泡（否则打断重算 / 保存链），并推 sync.failed 可见降级。"""
    import app.core.database as database
    from app.services.event_bus import event_bus
    from app.services.formula_push import engine

    notified: list[EventPayload] = []

    async def boom(db, **kw):
        raise RuntimeError("四表取数失败")

    async def capture(payload):
        notified.append(payload)

    monkeypatch.setattr(database, "async_session", lambda: _FakeSession())
    monkeypatch.setattr(engine, "run_and_commit", boom)
    monkeypatch.setattr(event_bus, "_notify_sse", capture)
    await triggers._push(PID, 2025, "TRIAL_BALANCE_UPDATED")  # 不抛
    [evt] = notified
    assert evt.event_type == EventType.SYNC_FAILED and evt.extra["handler"] == "公式推送"
    assert "四表取数失败" in evt.extra["error"] and evt.extra["retry_endpoint"].endswith("/formula-push/run")


@pytest.mark.asyncio
async def test_business_refusal_is_not_reported_as_failure(monkeypatch):
    import app.core.database as database
    from app.services.event_bus import event_bus
    from app.services.formula_push import engine

    notified: list = []

    async def refuse(db, **kw):
        raise PushActionError("项目不存在或已删除")

    async def capture(payload):
        notified.append(payload)

    monkeypatch.setattr(database, "async_session", lambda: _FakeSession())
    monkeypatch.setattr(engine, "run_and_commit", refuse)
    monkeypatch.setattr(event_bus, "_notify_sse", capture)
    await triggers._push(PID, 2025, "TRIAL_BALANCE_UPDATED")
    assert notified == []


def test_register_subscribes_both_events_once():
    class Bus:
        def __init__(self):
            self.subs: list[tuple] = []

        def subscribe(self, event_type, handler):
            self.subs.append((event_type, handler))

    bus = Bus()
    triggers.register_formula_push_handlers(bus)
    triggers.register_formula_push_handlers(bus)  # 再注册一次（subscribe 不去重 ⇒ 须自防）
    assert bus.subs == [
        (EventType.TRIAL_BALANCE_UPDATED, triggers.on_trial_balance_updated),
        (EventType.WORKPAPER_SAVED, triggers.on_workpaper_saved),
    ]


def test_startup_registers_formula_push_handlers():
    """注册点在启动任务 register_phase_handlers（startup_registry，与审批重算 handler 同处；
    lifespan 执行它）—— 漏注册则事件驱动整条断。逐项调用断言见 test_startup_registry。"""
    import ast
    import inspect

    from app.core import startup_registry

    tree = ast.parse(inspect.getsource(startup_registry._task_register_phase_handlers))
    names = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "register_formula_push_handlers" in names


# ── Tier A 科目前缀联动（Task 10 · 需求 B10） ──────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("account_code, expected_code", [
    ("6001",  "D4"),   # D4 主营业务收入
    ("6051",  "D4"),   # D4 其他业务收入
    ("1121",  "D1"),   # D1 应收票据
    ("1122",  "D2"),   # D2 应收账款
    ("6604",  "I6"),   # I6 研发费用（原写 6602，那是管理费用、属 K9）
    ("1701",  "I1"),   # I1 无形资产原值
    ("1703",  "I1"),   # I1 无形资产减值准备（原 binding 写映射码 1703B，试算表标准码改了也不触发）
    ("6115",  "H10"),  # H10 资产处置损益
    ("1631",  "H5"),   # H5 油气资产
    # R1（spec formula-fetch-and-wp-generation-defect-closure）：以下科目原先改了试算表也不会触发对应底稿的推送
    ("1606",  "H6"),   # H6 固定资产清理（原 binding 1606B）
    ("1641",  "H8"),   # H8 使用权资产（双族之一；原 binding 1901 待处理财产损溢）
    ("1651",  "H8"),   # H8 使用权资产（双族之二）
    ("2601",  "H9"),   # H9 租赁负债（双族之一；原 binding 2802 不存在）
    ("2651",  "H9"),   # H9 租赁负债（双族之二）
    ("1704",  "I2"),   # I2 开发支出
    ("1506",  "G6"),   # G6 其他债权投资（原 binding 1503 可供出售金融资产）
    ("1507",  "G8"),   # G8 其他权益工具投资（原 binding 1503）
    ("2705",  "J2"),   # J2 长期应付职工薪酬（原 binding 2611，该码不存在）
    ("4201",  "M3"),   # M3 库存股（原 binding 4002 资本公积）
    ("4002",  "M4"),   # M4 资本公积（原 binding 4101 盈余公积）
    ("4101",  "M5"),   # M5 盈余公积（原 binding 4103 本年利润）
    ("4301",  "M7"),   # M7 专项储备（原 binding 4201 库存股）
    ("4003",  "M9"),   # M9 其他综合收益（原 binding 4401 其他权益工具）
    ("4401",  "M10"),  # M10 其他权益工具（原 binding 4501，该码不存在）
    ("1231-03", "K1"),  # K1 其他应收款坏账准备
])
async def test_tier_a_tb_updated_selects_correct_binding(enq, account_code, expected_code):
    """试算表更新指定科目码时，对应 Tier A binding 被选中，且事件入队。"""
    await triggers.on_trial_balance_updated(tb([account_code]))
    assert len(enq.enqueued) == 1
    codes = triggers._matching_codes([account_code])
    assert expected_code in codes, f"科目码 {account_code} 应选中 {expected_code}，实得 {codes}"


@pytest.mark.asyncio
@pytest.mark.parametrize("account_code, not_expected", [
    ("6602", "I6"),   # 管理费用不是研发费用
    ("1901", "H8"),   # 待处理财产损溢不是使用权资产
    ("1901", "I5"),   # 也不是其他非流动资产（I5 没有标准科目，不取试算表）
    ("2205", "H9"),   # 合同负债不是租赁负债
    ("2602", "H9"),   # 未确认融资费用另列，不并进租赁负债
    ("1503", "G6"),   # 旧准则可供出售金融资产要人工拆分，不自动归入其他债权投资
    ("1503", "G8"),   # 也不自动归入其他权益工具投资
    ("4002", "M3"),   # 资本公积不是库存股
    ("4103", "M5"),   # 本年利润不是盈余公积
    ("4301", "M8"),   # 专项储备不是一般风险准备（M8 没有标准科目）
    ("2801", "L7"),   # 预计负债（K5）不是其他非流动负债（L7 没有标准科目）
    ("1231-02", "K1"),  # 应收账款的坏账准备不进其他应收款
    ("1231-01", "K1"),  # 应收票据的坏账准备不进其他应收款
])
async def test_retired_wrong_codes_do_not_select_binding(account_code, not_expected):
    """R1 改正前 binding / 公式写错的科目：改了试算表不得再选中那张底稿（旧码只会推别的科目的数）。"""
    selected = triggers._matching_codes([account_code])
    assert not_expected not in selected, f"科目码 {account_code} 不应选中 {not_expected}，实得 {selected}"


@pytest.mark.asyncio
async def test_tier_a_unrelated_code_selects_no_binding():
    """无关科目码（9999）不选中任何 binding（入队的全量任务照常跑，见 f469b5257）。"""
    assert triggers._matching_codes(["9999"]) == set(), "科目码 9999 不应命中任何 binding"


@pytest.mark.asyncio
async def test_tier_a_full_rebuild_fires(enq):
    """试算表全量重算（无科目码）时，照常入队。"""
    await triggers.on_trial_balance_updated(tb(None))
    assert len(enq.enqueued) == 1
    assert triggers._matching_codes(None) is None, "全量重算没有选中集合"


@pytest.mark.asyncio
@pytest.mark.parametrize("changed, expect_enqueue", [
    (["D1-disc-movement-rows"], True),
    (["D1-adj-rows"], False),
    ([], False),
], ids=["disc-written", "other-item", "nothing"])
async def test_workpaper_saved_disclosure_write_enqueues_note_refresh(enq, monkeypatch, changed, expect_enqueue):
    """推送写了披露子表 ⇒ 同次推送的附注读的是写前值，排一次附注离屏刷新（复盘 D1 缺陷 3）。"""
    async def push_with_result(*a, **kw):
        enq.pushed.append((a, kw))
        return types.SimpleNamespace(changed_items=changed)

    monkeypatch.setattr(triggers, "_push", push_with_result)
    await triggers.on_workpaper_saved(saved(wp_code="D1"))
    assert len(enq.pushed) == 1
    assert enq.enqueued == ([(PID, 2025, "WORKPAPER_SAVED")] if expect_enqueue else [])
    assert enq.woken == (["platform_job_worker"] if expect_enqueue else [])


@pytest.mark.asyncio
async def test_enqueue_note_refresh_failure_is_swallowed(enq):
    enq.result = RuntimeError("队列不可用")
    assert await triggers.enqueue_note_refresh(PID, 2025, actor_id=None, source_event="WORKPAPER_SAVED") is False
    enq.result = {"job_id": None, "error": "找不到授权主体"}
    assert await triggers.enqueue_note_refresh(PID, 2025, actor_id=None, source_event="WORKPAPER_SAVED") is False
    assert enq.woken == []
