"""后端集成测试：通用抽凭引擎完整流程

测试场景：
1. 完整流程：seed → extract（5种方法）→ fill → history → undo
2. 阶段隔离：预审填充 → 切年审 → 预审行不被覆盖 + 年审排除预审凭证号
3. 版本对比：两次抽凭 → compare → 验证 added/removed/retained
4. 种子复现：同参数同种子两次调用结果相同
5. 排除去重：第一次抽凭 → 第二次排除已抽凭证
6. 安全隔离：项目A数据不可被项目B查询

**Validates: Requirements 3.1, 3.2, 5.3, 6.3, 6.4, 13.1, 13.4**
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import app.routers.voucher_sampling as _vs_module
from app.core.database import get_db
from app.deps import get_current_user
from app.models.base import UserRole
from app.routers.voucher_sampling import router
from app.services.ledger_sampling_service import StatsResult



# ─── Constants ────────────────────────────────────────────────────────────────

_USER_ID = uuid.uuid4()
_PROJECT_A_ID = uuid.uuid4()
_PROJECT_B_ID = uuid.uuid4()
_WORKPAPER_ID = uuid.uuid4()
_LOG_ID_1 = uuid.uuid4()
_LOG_ID_2 = uuid.uuid4()


@pytest.fixture(autouse=True)
def _bypass_extract_auth():
    """抽凭端点服务端授权（Req8）在这些流程测试中默认放行；授权本身由 test_voucher_sampling_auth 覆盖。"""
    with patch(
        "app.routers.voucher_sampling._authorize_and_validate_extract",
        new=AsyncMock(return_value=None),
    ):
        yield


@pytest.fixture(autouse=True)
def _bypass_undo_auth():
    """撤销端点的鉴权与阶段规则在这些流程测试中放行；规则本身由 test_voucher_undo_authz 用真 ORM 行覆盖。"""
    with patch("app.routers.voucher_sampling._authorize_undo", new=AsyncMock(return_value=None)):
        yield


@pytest.fixture(autouse=True)
def _workpapers_belong_to_project_a():
    """抽凭历史 / 对比要底稿只读权且底稿属于路径项目（spec project-pid-path-authz-coverage）。这些流程测试里的底稿
    都属于项目 A：只把「查底稿所属项目 + 成员级别」换成返回 A，「属于路径项目」的比较照常执行；
    成员级判权由 test_pid_path_authz_endpoints.py 用真 ORM 行覆盖。"""
    with patch("app.routers.voucher_sampling.authorize_wp_read", new=AsyncMock(return_value=_PROJECT_A_ID)):
        yield


@pytest.fixture(autouse=True)
def _stub_population_reconcile():
    """总体完整性核对取数在这些流程测试中显式打桩为「不可用」。

    不打桩时它会拿 AsyncMock 会话真去查库、靠异常走降级分支（并留下协程未等待告警）——
    结果碰巧一样，但测的是意外路径。核对本身由 test_sampling_population_reconcile*.py 覆盖。
    """
    from app.services.sampling_population_reconcile import PopulationReconcileFacts

    with patch(
        "app.routers.voucher_sampling.resolve_population_reconcile",
        new=AsyncMock(return_value=PopulationReconcileFacts(available=False)),
    ):
        yield


@pytest.fixture(autouse=True)
def _stub_final_population():
    """年审口径（任务 15）在这些流程测试中打桩为「不适用」（本底稿没有预审工作）。

    不打桩时它会拿 AsyncMock 会话去读项目阶段而 500。口径本身由 test_sampling_phase_pg.py（真库）
    与 test_sampling_final_population.py 覆盖。
    """
    with patch("app.routers.voucher_sampling.resolve_final_population", new=AsyncMock(return_value=None)):
        yield


# ─── Fake User ────────────────────────────────────────────────────────────────


class _FakeUser:
    id = _USER_ID
    username = "审计助理王五"
    role = UserRole.auditor


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _legacy_exclusions(extracted=(), preliminary=()):
    """旧测试的「已抽凭证号 / 预审凭证号」桩接到 collect_exclusions：旧日志只有凭证号 → 按凭证号排除。

    收集器的真实口径（凭证键 / 分录指纹 / 旧日志兼容）由 test_voucher_sampling_exclusion.py 用真 ORM 行覆盖；
    这里只验证端点把收集器给出的排除原样交给 LedgerQueryFilters。
    """
    from app.services.voucher_sampling_exclusion import SamplingExclusions

    async def _collect(db, **kw):
        nos = list(extracted) if kw.get("exclude_extracted") else []
        if kw.get("phase") == "final":
            nos += [n for n in preliminary if n not in nos]
        return SamplingExclusions(voucher_nos=nos, legacy=bool(nos))

    return AsyncMock(side_effect=_collect)


def _project_a_log() -> MagicMock:
    """记在项目 A、项目 A 底稿上的抽凭日志行（对比两条记录都须属于路径项目，再按所在底稿判只读权）。"""
    record = MagicMock()
    record.project_id = _PROJECT_A_ID
    record.workpaper_id = _WORKPAPER_ID
    return record


def _make_app() -> tuple[FastAPI, AsyncMock]:
    """Create minimal FastAPI app with voucher_sampling router and mocked deps."""
    app = FastAPI()
    app.include_router(router)

    mock_db = AsyncMock()

    async def _override_db():
        yield mock_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: _FakeUser()
    return app, mock_db


def _make_ledger_rows(
    count: int,
    start_date: date | None = None,
    prefix: str = "1122",
    debit_base: int = 1000,
    credit_base: int = 500,
) -> list[dict]:
    """Generate fake ledger row dicts as returned by execute_with_stats.

    Each item has realistic fields matching tb_ledger structure.
    """
    if start_date is None:
        start_date = date(2025, 1, 15)
    items = []
    for i in range(count):
        items.append({
            "id": str(uuid.uuid4()),
            "voucher_date": (start_date + timedelta(days=i % 30)).isoformat(),
            "voucher_no": f"记-2025-{1000 + i:04d}",
            "account_code": f"{prefix}01",
            "account_name": f"应收账款-客户{chr(65 + i % 26)}",
            "voucher_type": "记" if i % 3 == 0 else ("收" if i % 3 == 1 else "付"),
            "debit_amount": str(Decimal(f"{(i + 1) * debit_base}.00"))
            if i % 2 == 0
            else None,
            "credit_amount": str(Decimal(f"{(i + 1) * credit_base}.00"))
            if i % 2 != 0
            else None,
            "counterpart_account": "600101",
            "summary": f"销售收入-客户{chr(65 + i % 26)}第{i + 1}笔",
            "entry_seq": i + 1,
            "accounting_period": (i % 12) + 1,
            "preparer": "张三",
            "company_code": "001",
            "currency_code": "CNY",
        })
    return items


def _make_stats(rows: list[dict]) -> StatsResult:
    """Build a realistic StatsResult matching execute_with_stats full-population aggregates.

    P0 修复后 voucher-extract 以 stats（全量聚合）为总体口径，测试须提供真实
    StatsResult 而非 MagicMock，否则 population_count / 覆盖率断言会取到 MagicMock。
    """
    def _num(v: object) -> Decimal:
        return Decimal(str(v)) if v is not None else Decimal("0")

    debit = sum((_num(r.get("debit_amount")) for r in rows), Decimal("0"))
    credit = sum((_num(r.get("credit_amount")) for r in rows), Decimal("0"))
    amount = sum(
        (
            max(abs(_num(r.get("debit_amount"))), abs(_num(r.get("credit_amount"))))
            for r in rows
        ),
        Decimal("0"),
    )
    return StatsResult(
        total_count=len(rows),
        debit_total=debit,
        credit_total=credit,
        amount_total=amount,
        by_voucher_type={},
        truncated=False,
    )


def _make_extract_request(
    workpaper_id: uuid.UUID = _WORKPAPER_ID,
    method: str = "random",
    sampling_params: dict | None = None,
    random_seed: int | None = 42,
    phase: str = "preliminary",
    account_codes: list[str] | None = None,
    exclude_extracted: bool = True,
    year: int = 2025,
) -> dict:
    """Build a standard voucher-extract request payload."""
    if sampling_params is None:
        sampling_params = {"sample_size": 10}
    return {
        "sampling_method": method,
        "sampling_params": sampling_params,
        "random_seed": random_seed,
        "phase": phase,
        "filters": {
            "account_codes": account_codes or ["1122"],
            "period_range": list(range(1, 13)),
            "amount_min": "0",
            "amount_max": None,
            "direction_filter": "all",
            "voucher_type_filter": [],
            "summary_keyword": "",
            "exclude_extracted": exclude_extracted,
        },
        "workpaper_id": str(workpaper_id),
        "year": year,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# TestVoucherSamplingFullFlow: 完整流程集成测试（5种方法 + fill + undo）
# ═══════════════════════════════════════════════════════════════════════════════


class TestVoucherSamplingFullFlow:
    """完整流程集成测试：5种抽样方法 → fill → history → undo

    **Validates: Requirements 3.1, 3.2, 13.1**
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize('method', ['mus', 'random'])
    async def test_large_line_extract_uses_selected_ids_only(self, method):
        app, db = _make_app()
        db.get_bind = MagicMock()
        db.get_bind.return_value.dialect.name = 'postgresql'
        sample = _make_ledger_rows(2)
        stats = _make_stats(sample)
        stats.total_count = 10001
        stats.truncated = True
        ids = [row['id'] for row in sample]
        with patch('app.routers.voucher_sampling.LedgerSamplingService') as service, patch(
            'app.routers.voucher_sampling.collect_exclusions', new=_legacy_exclusions(extracted=[], preliminary=[]),
        ):
            service.build_ledger_query = AsyncMock(return_value=MagicMock())
            service.execute_with_stats = AsyncMock(return_value=([], stats))
            service.select_line_ids = AsyncMock(return_value=(ids, 42))
            service.fetch_by_unit_ids = AsyncMock(return_value=sample)
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
                resp = await client.post(f'/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract',
                                         json=_make_extract_request(method=method))
            assert resp.status_code == 200, resp.text
            assert resp.json()['stats']['population_count'] == 10001
            assert resp.json()['seed_used'] == 42
            assert service.fetch_by_unit_ids.await_args.args[-1] == ids
            service.locate_sampling_units.assert_not_called()

    @pytest.mark.asyncio
    async def test_random_sampling_extract(self):
        """POST /voucher-extract method=random → 返回正确样本量和统计

        seed=42, sample_size=10, population=30 → items=10, coverage stats present
        """
        app, mock_db = _make_app()
        population = _make_ledger_rows(30)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(method="random", sampling_params={"sample_size": 10}),
                )
                assert resp.status_code == 200
                data = resp.json()
                assert data["stats"]["sample_count"] == 10
                assert data["stats"]["population_count"] == 30
                assert data["seed_used"] == 42
                assert data["truncated"] is False
                assert len(data["items"]) == 10
                # 每个 item 必须来自 population
                pop_nos = {r["voucher_no"] for r in population}
                for item in data["items"]:
                    assert item["voucher_no"] in pop_nos

    @pytest.mark.asyncio
    async def test_stratified_sampling_extract(self):
        """POST /voucher-extract method=stratified → 按分层返回样本"""
        app, mock_db = _make_app()
        # 制造一组金额有梯度的 population
        population = _make_ledger_rows(40, debit_base=500, credit_base=300)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(
                        method="stratified",
                        sampling_params={
                            "strata": [
                                {"lower_bound": "0", "upper_bound": "5000", "sample_size": 3},
                                {"lower_bound": "5001", "upper_bound": "50000", "sample_size": 5},
                            ]
                        },
                    ),
                )
                assert resp.status_code == 200
                data = resp.json()
                # 样本量 <= 配置总量
                assert data["stats"]["sample_count"] <= 8
                assert data["stats"]["population_count"] == 40

    @pytest.mark.asyncio
    async def test_specific_item_sampling_extract(self):
        """POST /voucher-extract method=specific_item → 返回 >= 阈值的全部凭证"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(20, debit_base=2000, credit_base=1000)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(
                        method="specific_item",
                        sampling_params={"materiality_threshold": "10000"},
                    ),
                )
                assert resp.status_code == 200
                data = resp.json()
                # 验证所有返回 item 的金额 >= 10000
                for item in data["items"]:
                    debit = Decimal(item["debit_amount"]) if item.get("debit_amount") else Decimal("0")
                    credit = Decimal(item["credit_amount"]) if item.get("credit_amount") else Decimal("0")
                    assert max(debit, credit) >= Decimal("10000")

    @pytest.mark.asyncio
    async def test_systematic_sampling_extract(self):
        """POST /voucher-extract method=systematic → 等距抽样按间隔选取"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(50)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(
                        method="systematic",
                        sampling_params={"start_point": 1, "interval": 5},
                    ),
                )
                assert resp.status_code == 200
                data = resp.json()
                # start=1, interval=5, population=50 → indices 0,5,10,...45 → 10笔
                assert data["stats"]["sample_count"] == 10

    @pytest.mark.asyncio
    async def test_mus_sampling_extract(self):
        """POST /voucher-extract method=mus → MUS累积金额抽样"""
        app, mock_db = _make_app()
        # 正金额 population
        population = _make_ledger_rows(30, debit_base=3000, credit_base=2000)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(
                        method="mus",
                        sampling_params={"mus_sample_size": 8},
                    ),
                )
                assert resp.status_code == 200
                data = resp.json()
                # MUS 样本量大约等于 mus_sample_size（±1）
                assert abs(data["stats"]["sample_count"] - 8) <= 2
                assert data["seed_used"] == 42


# ═══════════════════════════════════════════════════════════════════════════════
# TestVoucherSamplingFillAndUndo: 填充日志 + 撤销恢复
# ═══════════════════════════════════════════════════════════════════════════════


class TestVoucherSamplingFillAndUndo:
    """填充日志记录 + 撤销恢复测试

    **Validates: Requirements 6.4, 13.1**
    """

    @pytest.mark.asyncio
    async def test_history_returns_voucher_sampling_records(self):
        """GET /voucher-history → 仅返回 extraction_type='voucher_sampling' 记录"""
        app, mock_db = _make_app()

        # Mock DB query result
        mock_record = MagicMock()
        mock_record.id = _LOG_ID_1
        mock_record.created_at = MagicMock()
        mock_record.created_at.isoformat = MagicMock(return_value="2025-06-01T10:00:00")
        mock_record.user_id = _USER_ID
        mock_record.extraction_type = "voucher_sampling"
        mock_record.extraction_criteria = {
            "sampling_method": "random",
            "sampling_params": {"sample_size": 10},
            "random_seed": 42,
            "phase": "preliminary",
            "coverage_stats": {"count_rate": "33.33", "amount_rate": "45.67"},
        }
        mock_record.total_matched = 30
        mock_record.filled_count = 10
        mock_record.fill_mode = "append"
        mock_record.is_undone = False

        mock_result = MagicMock()
        mock_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[mock_record])))
        mock_db.execute = AsyncMock(return_value=mock_result)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-history",
                params={"wp_id": str(_WORKPAPER_ID)},
            )
            assert resp.status_code == 200
            history = resp.json()
            assert len(history) == 1
            assert history[0]["id"] == str(_LOG_ID_1)
            assert history[0]["extraction_type"] == "voucher_sampling"
            assert history[0]["is_undone"] is False
            assert history[0]["filled_count"] == 10

    @pytest.mark.asyncio
    async def test_undo_marks_is_undone_and_returns_before_data(self):
        """POST /voucher-undo → 标记 is_undone=True + 返回 before_data"""
        app, mock_db = _make_app()

        before_data_snapshot = [
            {"voucher_no": "记-2025-0001", "debit_amount": "5000.00"},
            {"voucher_no": "记-2025-0002", "credit_amount": "3000.00"},
        ]

        # Mock: 加载目标记录
        mock_record = MagicMock()
        mock_record.id = _LOG_ID_1
        mock_record.workpaper_id = _WORKPAPER_ID
        mock_record.extraction_type = "voucher_sampling"
        mock_record.is_undone = False
        mock_record.before_data = before_data_snapshot
        mock_record.created_at = MagicMock()

        # Mock: 最新非 undone 记录查询
        mock_latest = MagicMock()
        mock_latest.id = _LOG_ID_1  # 是最新的

        # Mock DB executions: first call = load record, second call = latest check
        mock_result_1 = MagicMock()
        mock_result_1.scalar_one_or_none = MagicMock(return_value=mock_record)
        mock_result_2 = MagicMock()
        mock_result_2.scalar_one_or_none = MagicMock(return_value=mock_latest)

        mock_db.execute = AsyncMock(side_effect=[mock_result_1, mock_result_2])
        mock_db.flush = AsyncMock()
        mock_db.commit = AsyncMock()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-undo",
                params={"log_id": str(_LOG_ID_1)},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["success"] is True
            assert data["before_data"] == before_data_snapshot
            # 验证 is_undone 被设置
            assert mock_record.is_undone is True

    @pytest.mark.asyncio
    async def test_undo_non_latest_fails(self):
        """POST /voucher-undo 非最新记录 → 400 错误"""
        app, mock_db = _make_app()

        mock_record = MagicMock()
        mock_record.id = _LOG_ID_1
        mock_record.workpaper_id = _WORKPAPER_ID
        mock_record.extraction_type = "voucher_sampling"
        mock_record.is_undone = False

        # 最新记录不是当前操作的 log_id
        mock_latest = MagicMock()
        mock_latest.id = _LOG_ID_2  # 不同ID

        mock_result_1 = MagicMock()
        mock_result_1.scalar_one_or_none = MagicMock(return_value=mock_record)
        mock_result_2 = MagicMock()
        mock_result_2.scalar_one_or_none = MagicMock(return_value=mock_latest)

        mock_db.execute = AsyncMock(side_effect=[mock_result_1, mock_result_2])

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-undo",
                params={"log_id": str(_LOG_ID_1)},
            )
            assert resp.status_code == 400
            assert "仅可撤销最近一次操作" in resp.json()["detail"]


# ═══════════════════════════════════════════════════════════════════════════════
# TestVoucherSamplingPhaseIsolation: 预审/年审阶段隔离
# ═══════════════════════════════════════════════════════════════════════════════


class TestVoucherSamplingPhaseIsolation:
    """阶段隔离：年审排除预审凭证号，预审行不被覆盖

    **Validates: Requirements 5.3**
    """

    @pytest.mark.asyncio
    async def test_final_phase_excludes_preliminary_voucher_nos(self):
        """phase='final' 时自动追加预审已抽凭证号到排除列表

        验证收集器给出的预审排除被传入 LedgerQueryFilters.exclude_voucher_nos
        """
        app, mock_db = _make_app()
        population = _make_ledger_rows(20)
        preliminary_nos = ["记-2025-1000", "记-2025-1001", "记-2025-1002"]

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=preliminary_nos),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(phase="final"),
                )
                assert resp.status_code == 200

                # 验证 build_ledger_query 的 filters 参数包含预审凭证号
                call_args = MockService.build_ledger_query.call_args
                filters_arg = call_args[0][3]  # 4th positional: LedgerQueryFilters
                assert "记-2025-1000" in filters_arg.exclude_voucher_nos
                assert "记-2025-1001" in filters_arg.exclude_voucher_nos
                assert "记-2025-1002" in filters_arg.exclude_voucher_nos

    @pytest.mark.asyncio
    async def test_preliminary_phase_does_not_exclude_preliminary_nos(self):
        """phase='preliminary' 时不自动追加预审排除"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(20)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=["should-not-appear"]),
        ) as mock_get_prelim:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(phase="preliminary"),
                )
                assert resp.status_code == 200

                # 预审阶段：收集器按预审调用（不叠加预审排除）
                assert mock_get_prelim.await_args.kwargs["phase"] == "preliminary"
                filters_arg = MockService.build_ledger_query.call_args[0][3]
                assert "should-not-appear" not in filters_arg.exclude_voucher_nos

    @pytest.mark.asyncio
    async def test_phase_isolation_preliminary_then_final(self):
        """预审填充后切年审 → 预审已抽凭证号被排除 + 新结果不含预审凭证

        模拟完整流程：预审抽凭 → 年审抽凭时排除预审结果。
        """
        app, mock_db = _make_app()
        full_population = _make_ledger_rows(40)
        preliminary_extracted = [full_population[i]["voucher_no"] for i in range(10)]

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=preliminary_extracted, preliminary=preliminary_extracted),
        ) as mock_excl:
            # 年审查询的 population 应是排除预审凭证后的子集
            final_population = [
                r for r in full_population if r["voucher_no"] not in preliminary_extracted
            ]
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(final_population, _make_stats(final_population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(
                        phase="final",
                        sampling_params={"sample_size": 5},
                    ),
                )
                assert resp.status_code == 200
                data = resp.json()

                # 验证返回的样本不包含预审凭证号
                result_nos = {item["voucher_no"] for item in data["items"]}
                for prelim_no in preliminary_extracted:
                    assert prelim_no not in result_nos


# ═══════════════════════════════════════════════════════════════════════════════
# TestVoucherSamplingCompare: 版本对比
# ═══════════════════════════════════════════════════════════════════════════════


class TestVoucherSamplingCompare:
    """版本对比：两次抽凭 → compare → 验证 added/removed/retained

    **Validates: Requirements 6.3**
    """

    @pytest.mark.asyncio
    async def test_compare_two_extractions(self):
        """POST /voucher-compare → 返回正确的 added/removed/retained

        log_a 凭证号: {A, B, C, D}
        log_b 凭证号: {B, C, E, F}
        expected: added={E,F}, removed={A,D}, retained={B,C}
        """
        app, mock_db = _make_app()

        mock_record_a = _project_a_log()
        mock_record_a.extraction_criteria = {
            "filled_voucher_nos": ["记-A", "记-B", "记-C", "记-D"]
        }
        mock_record_a.before_data = None

        mock_record_b = _project_a_log()
        mock_record_b.extraction_criteria = {
            "filled_voucher_nos": ["记-B", "记-C", "记-E", "记-F"]
        }
        mock_record_b.before_data = None

        mock_result_a = MagicMock()
        mock_result_a.scalar_one_or_none = MagicMock(return_value=mock_record_a)
        mock_result_b = MagicMock()
        mock_result_b.scalar_one_or_none = MagicMock(return_value=mock_record_b)

        mock_db.execute = AsyncMock(side_effect=[mock_result_a, mock_result_b])

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-compare",
                json={
                    "log_id_a": str(_LOG_ID_1),
                    "log_id_b": str(_LOG_ID_2),
                },
            )
            assert resp.status_code == 200
            data = resp.json()

            assert set(data["added"]) == {"记-E", "记-F"}
            assert set(data["removed"]) == {"记-A", "记-D"}
            assert set(data["retained"]) == {"记-B", "记-C"}
            assert data["added_count"] == 2
            assert data["removed_count"] == 2
            assert data["retained_count"] == 2

    @pytest.mark.asyncio
    async def test_compare_nonexistent_record_fails(self):
        """POST /voucher-compare 记录不存在 → 404（别的项目的记录同样 404，不暴露它是否存在；原先不存在报 400，
        spec project-pid-path-authz-coverage 与撤销的「别的项目按不存在」对齐）"""
        app, mock_db = _make_app()

        mock_result_a = MagicMock()
        mock_result_a.scalar_one_or_none = MagicMock(return_value=None)
        mock_result_b = MagicMock()
        mock_result_b.scalar_one_or_none = MagicMock(return_value=None)

        mock_db.execute = AsyncMock(side_effect=[mock_result_a, mock_result_b])

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-compare",
                json={
                    "log_id_a": str(uuid.uuid4()),
                    "log_id_b": str(uuid.uuid4()),
                },
            )
            assert resp.status_code == 404
            assert "对比记录不存在" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_compare_identical_extractions(self):
        """对比两次完全相同的抽凭 → added=[], removed=[], retained=全集"""
        app, mock_db = _make_app()
        same_nos = ["记-2025-0001", "记-2025-0002", "记-2025-0003"]

        mock_record_a = _project_a_log()
        mock_record_a.extraction_criteria = {"filled_voucher_nos": same_nos}
        mock_record_a.before_data = None

        mock_record_b = _project_a_log()
        mock_record_b.extraction_criteria = {"filled_voucher_nos": same_nos}
        mock_record_b.before_data = None

        mock_result_a = MagicMock()
        mock_result_a.scalar_one_or_none = MagicMock(return_value=mock_record_a)
        mock_result_b = MagicMock()
        mock_result_b.scalar_one_or_none = MagicMock(return_value=mock_record_b)

        mock_db.execute = AsyncMock(side_effect=[mock_result_a, mock_result_b])

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-compare",
                json={
                    "log_id_a": str(_LOG_ID_1),
                    "log_id_b": str(_LOG_ID_2),
                },
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["added"] == []
            assert data["removed"] == []
            assert set(data["retained"]) == set(same_nos)


# ═══════════════════════════════════════════════════════════════════════════════
# TestVoucherSamplingSeedReproducibility: 种子复现
# ═══════════════════════════════════════════════════════════════════════════════


class TestVoucherSamplingSeedReproducibility:
    """同参数同种子两次调用结果相同

    **Validates: Requirements 3.2, 13.4**
    """

    @pytest.mark.asyncio
    async def test_same_seed_same_result(self):
        """同参数同种子两次调用 → 结果完全相同（items 和 seed_used 一致）"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(50)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                req = _make_extract_request(
                    method="random",
                    sampling_params={"sample_size": 15},
                    random_seed=12345,
                )

                # 第一次调用
                resp1 = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=req,
                )
                assert resp1.status_code == 200
                data1 = resp1.json()

                # 第二次调用（同参数同种子）
                resp2 = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=req,
                )
                assert resp2.status_code == 200
                data2 = resp2.json()

                # 验证结果完全相同
                assert data1["seed_used"] == data2["seed_used"] == 12345
                assert data1["items"] == data2["items"]
                assert data1["stats"] == data2["stats"]

    @pytest.mark.asyncio
    async def test_different_seed_different_result(self):
        """不同种子 → 结果大概率不同"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(100)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                req1 = _make_extract_request(
                    method="random",
                    sampling_params={"sample_size": 10},
                    random_seed=111,
                )
                req2 = _make_extract_request(
                    method="random",
                    sampling_params={"sample_size": 10},
                    random_seed=999,
                )

                resp1 = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=req1,
                )
                resp2 = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=req2,
                )
                data1 = resp1.json()
                data2 = resp2.json()

                # 不同种子在大 population 中极大概率产生不同结果
                nos_1 = [i["voucher_no"] for i in data1["items"]]
                nos_2 = [i["voucher_no"] for i in data2["items"]]
                assert nos_1 != nos_2, "Different seeds should produce different results"


# ═══════════════════════════════════════════════════════════════════════════════
# TestVoucherSamplingExcludeDedup: 排除去重
# ═══════════════════════════════════════════════════════════════════════════════


class TestVoucherSamplingExcludeDedup:
    """第一次抽凭 → 第二次排除已抽凭证

    **Validates: Requirements 3.2, 13.4**
    """

    @pytest.mark.asyncio
    async def test_exclude_previously_extracted_vouchers(self):
        """exclude_extracted=True → 已抽凭证号被传入 exclude_voucher_nos"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(20)
        previously_extracted = ["记-2025-1000", "记-2025-1001", "记-2025-1002"]

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=previously_extracted, preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(exclude_extracted=True),
                )
                assert resp.status_code == 200

                # 验证 filters 中的 exclude_voucher_nos
                call_args = MockService.build_ledger_query.call_args
                filters_arg = call_args[0][3]
                for no in previously_extracted:
                    assert no in filters_arg.exclude_voucher_nos

    @pytest.mark.asyncio
    async def test_exclude_disabled_no_filtering(self):
        """exclude_extracted=False → 不查询已抽凭证，exclude_voucher_nos 为空"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(20)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=["should-not-appear"], preliminary=[]),
        ) as mock_get_extracted:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(exclude_extracted=False),
                )
                assert resp.status_code == 200

                # 关掉 exclude_extracted 时收集器按「不排除」调用
                assert mock_get_extracted.await_args.kwargs["exclude_extracted"] is False

                # exclude_voucher_nos 应为空
                call_args = MockService.build_ledger_query.call_args
                filters_arg = call_args[0][3]
                assert filters_arg.exclude_voucher_nos == []

    @pytest.mark.asyncio
    async def test_final_phase_merges_both_exclude_sources(self):
        """phase='final' + exclude_extracted=True → 合并两个来源的排除凭证号（去重）"""
        app, mock_db = _make_app()
        population = _make_ledger_rows(30)

        # 已抽凭证号（来自历史日志）
        extracted_nos = ["记-2025-1000", "记-2025-1001"]
        # 预审已抽凭证号（来自 preliminary phase 记录）
        preliminary_nos = ["记-2025-1001", "记-2025-1002"]  # 注意 1001 重复

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=extracted_nos, preliminary=preliminary_nos),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(population, _make_stats(population))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(phase="final", exclude_extracted=True),
                )
                assert resp.status_code == 200

                call_args = MockService.build_ledger_query.call_args
                filters_arg = call_args[0][3]
                exclude_set = set(filters_arg.exclude_voucher_nos)

                # 合并去重后应包含: 1000, 1001, 1002
                assert "记-2025-1000" in exclude_set
                assert "记-2025-1001" in exclude_set
                assert "记-2025-1002" in exclude_set
                # 不应有重复
                assert len(filters_arg.exclude_voucher_nos) == len(exclude_set)


# ═══════════════════════════════════════════════════════════════════════════════
# TestVoucherSamplingSecurityIsolation: 安全隔离
# ═══════════════════════════════════════════════════════════════════════════════


class TestVoucherSamplingSecurityIsolation:
    """项目A数据不可被项目B查询

    **Validates: Requirements 13.4**
    """

    @pytest.mark.asyncio
    async def test_cross_project_isolation(self):
        """Project A 的抽凭查询使用 project A 的 ID，Project B 同理

        验证 build_ledger_query 被调用时携带正确的 project_id。
        """
        app, mock_db = _make_app()
        items_a = _make_ledger_rows(10)

        with patch(
            "app.routers.voucher_sampling.LedgerSamplingService"
        ) as MockService, patch(
            "app.routers.voucher_sampling.collect_exclusions",
            new=_legacy_exclusions(extracted=[], preliminary=[]),
        ) as mock_excl:
            MockService.build_ledger_query = AsyncMock(return_value=MagicMock())
            MockService.execute_with_stats = AsyncMock(
                return_value=(items_a, _make_stats(items_a))
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # 查询 Project A
                resp_a = await client.post(
                    f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-extract",
                    json=_make_extract_request(),
                )
                assert resp_a.status_code == 200

                # 验证 build_ledger_query 的 project_id 参数
                call_args_a = MockService.build_ledger_query.call_args
                # build_ledger_query(db, pid, year, filters) — pid 是第2个位置参数
                assert call_args_a[0][1] == _PROJECT_A_ID

                # 重置 mock，查询 Project B
                MockService.build_ledger_query.reset_mock()
                items_b = _make_ledger_rows(0)
                MockService.execute_with_stats = AsyncMock(
                    return_value=(items_b, _make_stats(items_b))
                )

                resp_b = await client.post(
                    f"/api/projects/{_PROJECT_B_ID}/sampling/voucher-extract",
                    json=_make_extract_request(),
                )
                assert resp_b.status_code == 200
                assert len(resp_b.json()["items"]) == 0

                # 验证 Project B 调用使用了 B 的 ID
                call_args_b = MockService.build_ledger_query.call_args
                assert call_args_b[0][1] == _PROJECT_B_ID

    @pytest.mark.asyncio
    async def test_history_scoped_to_workpaper(self):
        """GET /voucher-history 查询通过 workpaper_id 过滤，不泄露其他底稿数据"""
        app, mock_db = _make_app()

        mock_record = MagicMock()
        mock_record.id = _LOG_ID_1
        mock_record.created_at = MagicMock()
        mock_record.created_at.isoformat = MagicMock(return_value="2025-06-01T10:00:00")
        mock_record.user_id = _USER_ID
        mock_record.extraction_type = "voucher_sampling"
        mock_record.extraction_criteria = {"sampling_method": "random"}
        mock_record.total_matched = 20
        mock_record.filled_count = 10
        mock_record.fill_mode = "append"
        mock_record.is_undone = False

        mock_result = MagicMock()
        mock_result.scalars = MagicMock(
            return_value=MagicMock(all=MagicMock(return_value=[mock_record]))
        )
        mock_db.execute = AsyncMock(return_value=mock_result)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 查询指定底稿
            resp = await client.get(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-history",
                params={"wp_id": str(_WORKPAPER_ID)},
            )
            assert resp.status_code == 200
            history = resp.json()
            assert len(history) == 1

            # 查询其他底稿（mock 返回空）
            mock_result_empty = MagicMock()
            mock_result_empty.scalars = MagicMock(
                return_value=MagicMock(all=MagicMock(return_value=[]))
            )
            mock_db.execute = AsyncMock(return_value=mock_result_empty)

            other_wp_id = uuid.uuid4()
            resp2 = await client.get(
                f"/api/projects/{_PROJECT_A_ID}/sampling/voucher-history",
                params={"wp_id": str(other_wp_id)},
            )
            assert resp2.status_code == 200
            assert resp2.json() == []
