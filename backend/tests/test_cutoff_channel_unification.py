"""截止取数通道收拢（spec voucher-sampling-subject-rules 任务 7；R4.7 后端、R4.8、R4.9、R4.14，ADR-13）。

- 截止判定 ``cutoff_status_of``：两侧日期都有按是否分处截止日两侧判；缺单据日期为「待补单据日期」、不判跨期；
- L8 截止端点：底稿只读权（非成员 403）、只读当前账套、科目经映射、统一窗口参数（兼容旧 days）、
  序时账没有单据日期 ⇒ 不再全判跨期；
- ``/sampling/cutoff-test``：每条分录带凭证键与分录指纹，给了底稿时与截止面板同口径排除已抽；
- 页面截止填充（cutoff）与一键抽凭截止表（voucher_sampling）互相排除已抽，非截止表的一键抽凭日志不参与；
- ``/sampling/cutoff-extract`` 默认前后各 5 天、默认排除结转凭证；页面截止填充登记 sampled_vouchers、撤销时软删。

SQLite 真 ORM 行 + 真实的 ``authorize_wp_read`` / ``require_project_access``；SQLite 没有 greatest()，连接时注册同义函数。
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import event
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.deps import get_current_user
from app.models.audit_platform_models import AccountMapping, MappingType, TbLedger, WorkpaperExtractionLog
from app.models.base import Base, UserRole
from app.models.core import Project, ProjectStatus, ProjectType, ProjectUser, User
from app.models.dataset_models import DatasetStatus, LedgerDataset
from app.models.workpaper_models import WorkingPaper, WpIndex, WpSourceType, WpStatus
from app.routers import l8_financial_expenses, sampling_enhanced
from app.services.ledger_sampling_service import CutoffExtractRequest
from app.services.voucher_identity import line_identities
from app.services.voucher_sampling_cutoff_params import PENDING_DOCUMENT_DATE, cutoff_status_of
from app.services.voucher_sampling_exclusion import collect_exclusions, cutoff_tables_of
from tests._test_auth_helper import FakeAuthUser

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

YEAR = 2025
END = date(2025, 12, 31)
ADMIN, READER, OUTSIDER = (uuid.uuid4() for _ in range(3))
_ROLE = {ADMIN: UserRole.admin, READER: UserRole.auditor, OUTSIDER: UserRole.auditor}
P, Q = uuid.uuid4(), uuid.uuid4()
WP_D4, WP_L8, WP_Q = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
DS_ACTIVE, DS_OLD = uuid.uuid4(), uuid.uuid4()


def _line(vdate, no, acct, debit=None, credit=None, *, dataset=DS_ACTIVE) -> TbLedger:
    return TbLedger(
        id=uuid.uuid4(), project_id=P, year=YEAR, company_code="001", voucher_date=vdate, voucher_type="记",
        voucher_no=no, account_code=acct, summary=f"摘要{no}", dataset_id=dataset,
        debit_amount=Decimal(debit) if debit else None, credit_amount=Decimal(credit) if credit else None,
    )


def _l8_lines() -> dict[str, list[TbLedger]]:
    """财务费用：客户科目 5603 经映射对到 6603；660301 是未映射的原样编码（有映射时不再取）。"""
    return {
        "记-1": [_line(date(2025, 12, 30), "1", "560301", "100"), _line(date(2025, 12, 30), "1", "1002", credit="100")],
        "记-2": [_line(date(2025, 12, 30), "2", "560301", "200", dataset=DS_OLD)],  # 旧账套
        "记-3": [_line(date(2025, 12, 26), "3", "560301", "300")],  # 截止日前 5 天
        "记-4": [_line(date(2026, 1, 2), "4", "560301", "400")],  # 截止日后
        "记-5": [_line(END, "5", "560301", "500"), _line(END, "5", "4103", credit="500")],  # 结转凭证
        "记-6": [_line(date(2025, 12, 30), "6", "660301", "600")],
    }


def _sales_lines() -> dict[str, list[TbLedger]]:
    """收入：D4 截止表的总体。"""
    return {
        "记-7": [_line(date(2025, 12, 29), "7", "6001", credit="1000"), _line(date(2025, 12, 29), "7", "1122", "1000")],
        "记-8": [_line(date(2025, 12, 30), "8", "6001", credit="2000")],
        "记-9": [_line(END, "9", "6001", credit="3000")],
    }


L8_LINES: dict[str, list[TbLedger]] = {}
SALES: dict[str, list[TbLedger]] = {}


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def _register(dbapi_conn, _rec):  # noqa: ANN001
        dbapi_conn.create_function("greatest", -1, lambda *a: max((x for x in a if x is not None), default=None))

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        for uid, role in _ROLE.items():
            session.add(User(id=uid, username=f"u{uid.hex[:8]}", email=f"{uid.hex[:8]}@test.local",
                             hashed_password="x", role=role.value))
        for pid, name in ((P, "【测试】截止通道"), (Q, "【测试】别的项目")):
            session.add(Project(id=pid, name=name, client_name="测试", project_type=ProjectType.annual,
                                status=ProjectStatus.execution, created_by=ADMIN, audit_year=YEAR,
                                audit_period_end=END))
        for pid, wp_id, code in ((P, WP_D4, "D4"), (P, WP_L8, "L8"), (Q, WP_Q, "D4")):
            idx = WpIndex(id=uuid.uuid4(), project_id=pid, wp_code=code, wp_name=code, audit_cycle=code[0],
                          status=WpStatus.not_started)
            session.add(idx)
            session.add(WorkingPaper(id=wp_id, project_id=pid, wp_index_id=idx.id, file_path="x.xlsx",
                                     source_type=WpSourceType.template, file_version=1))
        session.add(ProjectUser(project_id=P, user_id=READER, role="auditor", permission_level="readonly",
                                is_deleted=False))
        session.add_all([
            LedgerDataset(id=DS_ACTIVE, project_id=P, year=YEAR, status=DatasetStatus.active, source_type="import",
                          activated_at=datetime(2026, 1, 1)),
            LedgerDataset(id=DS_OLD, project_id=P, year=YEAR, status=DatasetStatus.superseded, source_type="import",
                          activated_at=datetime(2025, 6, 1)),
            AccountMapping(project_id=P, original_account_code="5603", original_account_name="财务费用",
                           standard_account_code="6603", mapping_type=MappingType.manual),
        ])
        # 每个测试一份新行（ORM 实例不能跨会话复用：上一会话提交过的实例再 add 不会插入）
        L8_LINES.clear(), L8_LINES.update(_l8_lines())
        SALES.clear(), SALES.update(_sales_lines())
        session.add_all([line for lines in (*L8_LINES.values(), *SALES.values()) for line in lines])
        await session.commit()
        yield session
    await engine.dispose()


def _client(db: AsyncSession, state: dict) -> AsyncClient:
    app = FastAPI()
    for module in (l8_financial_expenses, sampling_enhanced):
        app.include_router(module.router)

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: FakeAuthUser(
        user_id=state["user"], username="u", role=_ROLE[state["user"]])
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _fps(db, lines) -> dict[str, tuple[str, str]]:
    return await line_identities(db, project_id=P, year=YEAR, rows=lines)


def _log(wp_id, kind: str, criteria: dict, *, undone: bool = False) -> WorkpaperExtractionLog:
    return WorkpaperExtractionLog(
        id=uuid.uuid4(), project_id=P, workpaper_id=wp_id, user_id=ADMIN, extraction_type=kind,
        extraction_criteria=criteria, total_matched=1, filled_count=1, fill_mode="append",
        is_undone=undone, status="undone" if undone else "filled",
    )


# ─── 截止判定（R4.7）─────────────────────────────────────────────────────────


def test_cutoff_status_examples():
    assert cutoff_status_of(date(2025, 12, 30), None, END) == (PENDING_DOCUMENT_DATE, False)
    assert cutoff_status_of("2025-12-30", "2026-01-02", END) == ("可能跨期", True)
    assert cutoff_status_of("2026-01-02", "2025-12-30", END) == ("可能跨期", True)
    assert cutoff_status_of("2025-12-30", "2025-12-31", END) == ("正常", False)  # 截止日当天算期内
    assert cutoff_status_of("2026-01-02", "2026-01-05", END) == ("正常", False)
    assert cutoff_status_of("2025-12-30", "", END) == (PENDING_DOCUMENT_DATE, False)


@settings(max_examples=5, deadline=None)
@given(st.integers(-30, 30), st.one_of(st.none(), st.integers(-30, 30)))
def test_cutoff_status_property(voucher_offset, document_offset):
    """**Validates: Requirements 4.7** 缺单据日期一律待补、不判跨期；两侧都有时跨期 ⇔ 分处截止日两侧。"""
    vd = END + timedelta(days=voucher_offset)
    dd = None if document_offset is None else END + timedelta(days=document_offset)
    status, cross = cutoff_status_of(vd, dd, END)
    if dd is None:
        assert (status, cross) == (PENDING_DOCUMENT_DATE, False)
    else:
        assert cross == ((vd <= END) != (dd <= END)) and status == ("可能跨期" if cross else "正常")


def test_cutoff_extract_defaults_five_five_and_exclude_closing():
    req = CutoffExtractRequest(cutoff_date=END, account_codes=["6001"], workpaper_id=uuid.uuid4())
    assert (req.days_before, req.days_after, req.exclude_closing, req.item_id) == (5, 5, True, None)
    assert sampling_enhanced.CutoffTestRequest(account_codes=["6001"], year=YEAR).exclude_closing is True


# ─── L8 截止端点（R4.9）──────────────────────────────────────────────────────


@pytest.fixture
def l8_context(monkeypatch):
    """_get_wp_context 是 PG 原生 SQL（MAKE_DATE）；这里给同样的上下文，鉴权仍走真实 authorize_wp_read。"""
    async def _ctx(wp_id, db):
        return {"project_id": P, "year": YEAR, "report_date": END}

    monkeypatch.setattr(l8_financial_expenses, "_get_wp_context", _ctx)


async def _l8(db, user, **params):
    state = {"user": user}
    async with _client(db, state) as c:
        return await c.get(f"/api/l8-financial-expenses/{WP_L8}/cutoff-extract", params=params)


@pytest.mark.asyncio
async def test_l8_non_member_403(db, l8_context):
    resp = await _l8(db, OUTSIDER)
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_l8_active_dataset_mapping_closing_and_no_blanket_cross_period(db, l8_context):
    resp = await _l8(db, READER)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # 记-2 旧账套不读；记-5 结转凭证默认排除；记-6 未映射编码不取；1002 不是财务费用
    assert [e["voucher_no"] for e in body["entries"]] == ["3", "1", "4"]
    assert {e["account_code"] for e in body["entries"]} == {"560301"}
    assert body["cross_period_count"] == 0 and body["pending_document_count"] == 3
    assert all(e["cutoff_status"] == PENDING_DOCUMENT_DATE and e["is_cross_period"] is False
               and e["attribution_period"] == "" for e in body["entries"])
    assert [e["booking_period"] for e in body["entries"]] == ["2025-12", "2025-12", "2026-01"]
    ids = await _fps(db, [line for no in ("记-1", "记-3", "记-4") for line in L8_LINES[no]])
    assert {(e["voucher_key"], e["line_fp"]) for e in body["entries"]} <= set(ids.values())
    assert (body["days_before"], body["days_after"], body["window_side"]) == (5, 5, "both")


@pytest.mark.asyncio
async def test_l8_window_params_and_legacy_days(db, l8_context):
    nos = lambda r: [e["voucher_no"] for e in r.json()["entries"]]  # noqa: E731
    assert nos(await _l8(db, READER, days=2)) == ["1", "4"]  # 旧 days = 前后同天数：12-29 ~ 01-02
    assert nos(await _l8(db, READER, window_side="pre")) == ["3", "1"]
    assert nos(await _l8(db, READER, window_side="post", days_after=1)) == []
    assert nos(await _l8(db, READER, exclude_closing="false")) == ["3", "1", "5", "4"]


# ─── cutoff-test：凭证键 / 指纹与已抽排除（R4.8）─────────────────────────────


async def _cutoff_test(db, user, **body):
    state = {"user": user}
    payload = {"account_codes": ["6001"], "year": YEAR, "cutoff_date": "2025-12-31", "amount_threshold": 0, **body}
    async with _client(db, state) as c:
        return await c.post(f"/api/projects/{P}/sampling/cutoff-test", json=payload)


@pytest.mark.asyncio
async def test_cutoff_test_returns_identity_and_excludes_cutoff_table_samples(db):
    ids = await _fps(db, [line for lines in SALES.values() for line in lines])
    by_no = {line.voucher_no: ids[str(line.id)] for lines in SALES.values() for line in lines
             if line.account_code == "6001"}
    resp = await _cutoff_test(db, READER)
    assert resp.status_code == 200, resp.text
    assert {e["voucher_no"]: (e["voucher_key"], e["line_fp"]) for e in resp.json()["entries"]} == by_no

    # 一键抽凭写到截止表 D4-17 的样本排除；写到穿行测试 D4-14 的不排除；撤销的不排除
    db.add_all([
        _log(WP_D4, "voucher_sampling", {"item_id": "D4-17-rows", "filled_line_fps": [by_no["7"][1]]}),
        _log(WP_D4, "voucher_sampling", {"item_id": "D4-14-transactions", "filled_line_fps": [by_no["8"][1]]}),
        _log(WP_D4, "voucher_sampling", {"item_id": "D4-18-rows", "filled_line_fps": [by_no["9"][1]]}, undone=True),
    ])
    await db.commit()
    resp = await _cutoff_test(db, READER, workpaper_id=str(WP_D4))
    assert resp.status_code == 200, resp.text
    assert [e["voucher_no"] for e in resp.json()["entries"]] == ["8", "9"]
    assert resp.json()["stats"]["excluded_voucher_count"] == 1


@pytest.mark.asyncio
async def test_cutoff_test_window_side(db):
    """取侧（ADR-8，任务 8 前端对接）：pre = 截止日前 N 天~当天，post = 次日~后 M 天，默认两侧。"""
    nos = lambda r: [e["voucher_no"] for e in r.json()["entries"]]  # noqa: E731
    assert nos(await _cutoff_test(db, READER, window_side="pre", days_before=1)) == ["8", "9"]
    assert nos(await _cutoff_test(db, READER, window_side="post")) == []
    assert nos(await _cutoff_test(db, READER)) == ["7", "8", "9"]


def test_side_window_matches_plan_window():
    from app.services.voucher_sampling_cutoff_params import side_window
    assert side_window(END, 5, 3, "pre") == (date(2025, 12, 26), END)
    assert side_window(END, 5, 3, "post") == (date(2026, 1, 1), date(2026, 1, 3))
    assert side_window(END, 5, 3, "both") == (date(2025, 12, 26), date(2026, 1, 3))
    assert CutoffExtractRequest(cutoff_date=END, account_codes=["6001"], workpaper_id=uuid.uuid4()).window_side == "both"


@pytest.mark.asyncio
async def test_cutoff_test_workpaper_must_belong_to_project(db):
    assert (await _cutoff_test(db, OUTSIDER)).status_code == 403
    resp = await _cutoff_test(db, ADMIN, workpaper_id=str(WP_Q))
    assert (resp.status_code, resp.json()["detail"]) == (403, "底稿不属于该项目")


# ─── 页面截止填充与一键抽凭互相排除（R4.14，ADR-13）───────────────────────────


@pytest.mark.asyncio
async def test_page_and_batch_cutoff_exclude_each_other(db):
    ids = await _fps(db, [line for lines in SALES.values() for line in lines])
    fp = {line.voucher_no: ids[str(line.id)] for lines in SALES.values() for line in lines
          if line.account_code == "6001"}
    db.add_all([
        _log(WP_D4, "cutoff", {"filled_voucher_keys": [fp["7"][0]], "filled_line_fps": [fp["7"][1]]}),  # 页面
        _log(WP_D4, "voucher_sampling", {"item_id": "D4-17-rows", "filled_line_fps": [fp["8"][1]]}),
        _log(WP_D4, "voucher_sampling", {"item_id": "D4-14-transactions", "filled_line_fps": [fp["9"][1]]}),
    ])
    await db.commit()

    async def batch(item_ids):
        return await collect_exclusions(db, project_id=P, year=YEAR, workpaper_id=WP_D4,
                                        extraction_type="voucher_sampling", sampling_unit="ledger_line",
                                        exclude_extracted=True, cutoff_item_ids=item_ids)

    line_of = {line.voucher_no: str(line.id) for lines in SALES.values() for line in lines if line.account_code == "6001"}
    # 一键抽凭截止表：页面抽过的 记-7 也排除；非截止表（不给 cutoff_item_ids）只排除一键抽凭自己的
    assert set((await batch(["D4-17-rows"])).line_ids) == {line_of["7"], line_of["8"], line_of["9"]}
    assert set((await batch(None)).line_ids) == {line_of["8"], line_of["9"]}

    tables = await cutoff_tables_of(db, WP_D4)
    assert tables == ["D4-17-rows", "D4-18-rows"]
    page = await collect_exclusions(db, project_id=P, year=YEAR, workpaper_id=WP_D4, extraction_type="cutoff",
                                    sampling_unit="voucher", exclude_extracted=True, cutoff_item_ids=tables)
    # 页面：一键抽凭写到截止表的 记-8 排除，写到穿行测试的 记-9 不排除
    assert set(page.voucher_keys) == {fp["7"][0], fp["8"][0]}
    assert await cutoff_tables_of(db, WP_D4, "D4-14-transactions") == []
    assert await cutoff_tables_of(db, WP_L8) == ["L8-5-pre-period", "L8-5-post-period"]


@pytest.mark.asyncio
async def test_page_log_tagged_with_other_table_is_not_counted(db):
    ids = await _fps(db, SALES["记-8"])
    vk, line_fp = next(iter(ids.values()))
    db.add(_log(WP_D4, "cutoff", {"item_id": "D4-18-rows", "filled_voucher_keys": [vk], "filled_line_fps": [line_fp]}))
    await db.commit()
    ex = await collect_exclusions(db, project_id=P, year=YEAR, workpaper_id=WP_D4, extraction_type="voucher_sampling",
                                  sampling_unit="ledger_line", exclude_extracted=True, cutoff_item_ids=["D4-17-rows"])
    assert ex.line_ids == []


@pytest.mark.asyncio
async def test_voucher_extract_passes_cutoff_table_to_exclusions():
    from app.services.sampling_population_reconcile import PopulationReconcileFacts
    from app.services.voucher_sampling_exclusion import SamplingExclusions
    from tests.test_voucher_sampling_integration import (
        _make_app, _make_extract_request, _make_ledger_rows, _make_stats,
    )

    population = _make_ledger_rows(3)
    for extra, expected in (({"cutoff_item_id": "D4-17-rows"}, ["D4-17-rows"]), ({}, None)):
        app, _ = _make_app()
        req = _make_extract_request()
        req["filters"].update(extra)
        with patch("app.routers.voucher_sampling._authorize_and_validate_extract", new=AsyncMock(return_value=None)), \
                patch("app.routers.voucher_sampling.resolve_population_reconcile",
                      new=AsyncMock(return_value=PopulationReconcileFacts(available=False))), \
                patch("app.routers.voucher_sampling.resolve_final_population", new=AsyncMock(return_value=None)), \
                patch("app.routers.voucher_sampling.collect_exclusions",
                      new=AsyncMock(return_value=SamplingExclusions())) as collect, \
                patch("app.routers.voucher_sampling.LedgerSamplingService") as svc:
            svc.build_ledger_query = AsyncMock(return_value=MagicMock())
            svc.execute_with_stats = AsyncMock(return_value=(population, _make_stats(population)))
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(f"/api/projects/{uuid.uuid4()}/sampling/voucher-extract", json=req)
        assert resp.status_code == 200, resp.text
        assert collect.await_args.kwargs["cutoff_item_ids"] == expected


# ─── cutoff-extract 默认排除结转凭证；页面截止填充登记 / 撤销 sampled_vouchers ─────


@pytest.mark.asyncio
async def test_cutoff_extract_excludes_closing_by_default():
    from app.services.ledger_sampling_service import StatsResult
    from app.services.voucher_sampling_exclusion import SamplingExclusions
    from tests.test_cutoff_sampling_integration import _PROJECT_A_ID, _make_app, _make_extract_request

    stats = StatsResult(total_count=3, debit_total=Decimal("0"), credit_total=Decimal("0"), by_voucher_type={},
                        truncated=False)
    plain = StatsResult(total_count=5, debit_total=Decimal("0"), credit_total=Decimal("0"), by_voucher_type={},
                        truncated=False)
    payload = _make_extract_request()
    del payload["exclude_closing"], payload["days_after"]
    app, _ = _make_app()
    with patch("app.routers.cutoff_sampling.authorize_wp_edit", new=AsyncMock(return_value=_PROJECT_A_ID)), \
            patch("app.routers.cutoff_sampling.collect_exclusions", new=AsyncMock(return_value=SamplingExclusions())), \
            patch("app.routers.cutoff_sampling.cutoff_tables_of", new=AsyncMock(return_value=[])), \
            patch("app.routers.cutoff_sampling.resolve_effective_codes", new=AsyncMock(return_value=(["4103"], False))), \
            patch("app.routers.cutoff_sampling.LedgerSamplingService") as svc:
        svc.build_ledger_query = AsyncMock(return_value=MagicMock())
        svc.execute_with_stats = AsyncMock(side_effect=[([], stats), ([], plain)])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(f"/api/projects/{_PROJECT_A_ID}/sampling/cutoff-extract", json=payload)
    assert resp.status_code == 200, resp.text
    first = svc.build_ledger_query.await_args_list[0].args[3]
    assert first.exclude_closing_codes == ["4103"]
    assert (first.date_start, first.date_end) == (date(2025, 12, 26), date(2026, 1, 5))  # 默认前后各 5 天
    assert svc.build_ledger_query.await_args_list[1].args[3].exclude_closing_codes == []
    assert resp.json()["stats"]["closing_excluded"] == 2


@pytest.mark.asyncio
async def test_page_cutoff_fill_registers_and_undo_releases_sampled_vouchers():
    from tests.test_cutoff_sampling_integration import _PROJECT_A_ID, _make_app, _make_fill_request

    log = SimpleNamespace(batch_id=uuid.uuid4())
    app, mock_db = _make_app()
    mock_db.commit = AsyncMock()
    with patch("app.routers.cutoff_sampling.authorize_wp_edit", new=AsyncMock(return_value=_PROJECT_A_ID)), \
            patch("app.routers.cutoff_sampling.LedgerSamplingService") as svc, \
            patch("app.routers.cutoff_sampling._load_log_row", new=AsyncMock(return_value=log)), \
            patch("app.routers.cutoff_sampling.resolve_project_year", new=AsyncMock(return_value=YEAR)), \
            patch("app.routers.cutoff_sampling.register_sampling_batch", new=AsyncMock()) as batch_reg, \
            patch("app.routers.cutoff_sampling.register_sampled_vouchers", new=AsyncMock(return_value=1)) as reg, \
            patch("app.routers.cutoff_sampling.undo_sampling_registration", new=AsyncMock()) as undo_reg:
        svc.record_extraction_log = AsyncMock(return_value={"id": str(uuid.uuid4())})
        svc.undo_extraction = AsyncMock(return_value={"success": True, "before_data": []})
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(f"/api/projects/{_PROJECT_A_ID}/sampling/cutoff-fill", json=_make_fill_request())
            assert resp.status_code == 200, resp.text
            mock_db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=log.batch_id)))
            log_id, wp_id = uuid.uuid4(), _make_fill_request()["workpaper_id"]
            resp = await client.post(f"/api/projects/{_PROJECT_A_ID}/sampling/cutoff-undo",
                                     params={"log_id": str(log_id), "wp_id": wp_id})
            assert resp.status_code == 200, resp.text
    assert reg.await_args.kwargs == {"log": log, "year": YEAR}
    batch_reg.assert_not_awaited()  # 截止取数不是统计抽样，不写 sampling_records
    assert undo_reg.await_args.kwargs == {"batch_id": log.batch_id}
