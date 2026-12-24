"""检查表计算过程入值来源库单测（spec checklist-value-provenance 4.2）。

三段：
1. 夹具对拍（D1-9 贴息 / D1-15 ECL）——后端逐函数移植的输出与前端 vitest 用真函数生成的
   `tests/fixtures/checklist_value_parity_d1.json` 逐值一致（含 ÷365 / days=0 / rate=0 / 缺日期边界）；
2. 组记录单测——合计行跳过 / 缺字段宁缺勿造 / D1-13 例外率聚合 / D5-4 ceil / D6-6 三分母；
3. 落库（SQLite 真 ORM）——save 建记录、同批幂等 upsert、prune 清掉本次不再产生的旧键。
"""
from __future__ import annotations

import json
import pathlib
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# SQLite 兼容 JSONB（先于模型导入）
SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

from app.models.base import Base  # noqa: E402
from app.models.formula_value_models import (  # noqa: E402
    FormulaValueProvenance,
    FormulaValueRun,
)
from app.services.formula_hub import checklist_value_sources as cvs  # noqa: E402
from app.services.formula_hub.value_provenance import wp_value_key  # noqa: E402

FIXTURE_PATH = pathlib.Path(__file__).parent.parent / "fixtures" / "checklist_value_parity_d1.json"

WP = uuid.UUID("00000000-0000-0000-0000-00000000c0de")


def _resp(**items) -> dict:
    """构造 checklist_responses 形状：{item_id: {remark: <行JSON>, conclusion: None}}。"""
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


def _by_key(recs):
    return {r[0]: r for r in recs}


# ── 1. 夹具对拍 ──────────────────────────────────────────────────────────────


@pytest.fixture
def parity_fixture():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


class TestChecklistParity:
    """验证后端 compute 与前端公式引擎输出逐值一致。"""

    def test_d1_interest_parity(self, parity_fixture):
        """D1-9: backend computed values match frontend calcDiscountInterest (÷365)."""
        rows = [
            {"rowId": "parity-i1", "rowType": "dynamic", "noteType": "银行承兑汇票",
             "faceValue": 1000000, "faceRate": 0.036, "issueDate": "2025-01-01",
             "maturityDate": "2025-07-02", "maturityValue": 1036000,
             "discountDate": "2025-04-02", "discountRate": 0.036, "bookedInterest": 8000},
            {"rowId": "parity-i2", "rowType": "dynamic", "noteType": "商业承兑汇票",
             "faceValue": 500000, "faceRate": 0.04, "issueDate": "2025-02-01",
             "maturityDate": "2025-08-03", "maturityValue": 510000,
             "discountDate": "2025-05-03", "discountRate": 0.04, "bookedInterest": 5041.1},
            {"rowId": "parity-i3-zero-days", "rowType": "dynamic", "noteType": "测试-零天数",
             "faceValue": 100000, "faceRate": 0.05, "issueDate": "2025-01-01",
             "maturityDate": "2025-06-01", "maturityValue": 105000,
             "discountDate": "2025-06-01", "discountRate": 0.05, "bookedInterest": 0},
            {"rowId": "parity-i4-zero-rate", "rowType": "dynamic", "noteType": "测试-零利率",
             "faceValue": 200000, "faceRate": 0, "issueDate": "2025-01-01",
             "maturityDate": "2025-12-31", "maturityValue": 200000,
             "discountDate": "2025-03-01", "discountRate": 0, "bookedInterest": 0},
            {"rowId": "parity-i5-missing-date", "rowType": "dynamic", "noteType": "测试-缺日期",
             "faceValue": 300000, "faceRate": 0.06, "issueDate": "",
             "maturityDate": "", "maturityValue": 300000,
             "discountDate": "", "discountRate": 0.06, "bookedInterest": 1000},
            {"rowId": "parity-i6-round3", "rowType": "dynamic", "noteType": "测试-第三位小数",
             "faceValue": 333333, "faceRate": 0.0445, "issueDate": "2025-01-01",
             "maturityDate": "2025-09-19", "maturityValue": 348149,
             "discountDate": "2025-04-20", "discountRate": 0.0445, "bookedInterest": 1234.56},
        ]
        responses = {"D1-interest-rows": {"remark": json.dumps(rows), "conclusion": None}}
        recs = cvs.records(WP, responses, "D1")
        rec_map = {r[0]: r[1] for r in recs}

        fixture_data = parity_fixture["D1-interest-rows"]
        for row_id, expected in fixture_data.items():
            for field, exp_value in expected.items():
                key = f"wp:{WP}:D1-interest-rows:{row_id}:{field}"
                assert key in rec_map, f"Missing key: {key}"
                actual = rec_map[key]
                # 契约：后端 round 到 2 位；夹具是全精度值 ⇒ 精确相等（不放容差——
                # parity-i6 6177.162772... 的 round 结果与全精度值必须可区分，容差断言曾放过
                # 「后端删掉 round()」的变异，即 mutation 4 存活）
                assert actual == round(exp_value, 2), \
                       f"{key}: expected exact round({exp_value}, 2)={round(exp_value, 2)}, got {actual}"

    def test_d1_ecl_parity(self, parity_fixture):
        """D1-15 ECL: shouldProvision / difference match frontend calculateShouldProvision."""
        rows_individual = [
            {"id": "parity-eci1", "debtor": "客户A", "balance": 1000000,
             "lossRate": 0.25, "actualProvision": 200000},
        ]
        rows_portfolio = [
            {"id": "parity-ecp1", "debtor": "组合1", "balance": 500000,
             "lossRate": 0.20, "actualProvision": 80000},
            {"id": "parity-ecp2", "debtor": "组合2", "balance": 400000,
             "lossRate": 0.25, "actualProvision": 100000},
            {"id": "parity-ec-zero", "debtor": "零余额", "balance": 0,
             "lossRate": 0.10, "actualProvision": 0},
        ]
        responses = _resp(**{
            "D1-ecl-individual-rows": rows_individual,
            "D1-ecl-portfolio-rows": rows_portfolio,
        })
        recs = cvs.records(WP, responses, "D1")
        rec_map = {r[0]: r[1] for r in recs}

        for item_key in ("D1-ecl-individual-rows", "D1-ecl-portfolio-rows"):
            fixture_data = parity_fixture.get(item_key, {})
            for row_id, expected in fixture_data.items():
                for field, exp_value in expected.items():
                    key = f"wp:{WP}:{item_key}:{row_id}:{field}"
                    assert key in rec_map, f"Missing key: {key}"
                    actual = rec_map[key]
                    # 契约：后端 round 到 2 位 ⇒ 精确相等（同 test_d1_interest_parity 的说明）
                    assert actual == round(exp_value, 2), \
                           f"{key}: expected exact round({exp_value}, 2)={round(exp_value, 2)}, got {actual}"


# ── 2. 组记录单测 ──────────────────────────────────────────────────────────────


class TestChecklistRecords:
    """records() 纯函数单测（无 DB）。"""

    def test_normal_rows_produce_records(self):
        """Normal rows produce expected number of records."""
        rows = [
            {"rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 100,
             "discountRate": 0.05, "maturityDate": "2025-06-01", "discountDate": "2025-03-01",
             "bookedInterest": 1},
            {"rowId": "r2", "noteType": "商业承兑汇票", "faceValue": 200,
             "discountRate": 0.06, "maturityDate": "2025-07-01", "discountDate": "2025-04-01",
             "bookedInterest": 2},
        ]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        # Each row → 3 fields (discountDays, calculatedInterest, difference)
        assert len([r for r in recs if ":_aggregate:" not in r[0]]) == 6
        # 另有 D1-9 合计 6 个值（spec formula-center-generalization-and-coverage C9）
        assert len([r for r in recs if ":D1-interest-rows:_aggregate:" in r[0]]) == 6

    def test_summary_rows_skipped(self):
        """Rows with rowType='summary' or rowId='summary-total' are skipped."""
        rows = [
            {"rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 100,
             "discountRate": 0.05, "maturityDate": "2025-06-01", "discountDate": "2025-03-01",
             "bookedInterest": 0},
            {"rowId": "summary-total", "rowType": "summary", "noteType": "合计",
             "faceValue": 100, "discountRate": 0, "maturityDate": "2025-06-01",
             "discountDate": "2025-03-01", "bookedInterest": 0},
        ]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        # Only 1 row (non-summary) × 3 fields = 3（合计 _aggregate 另记，按页面口径全部行参与）
        assert len([r for r in recs if ":_aggregate:" not in r[0]]) == 3
        assert all("summary-total" not in r[0] for r in recs)

    def test_missing_date_records_zero_days(self):
        """Row with missing dates → days=0, chain still recorded (parity-i5 口径)."""
        rows = [
            {"rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 100,
             "discountRate": 0.05, "maturityDate": "", "discountDate": "2025-03-01",
             "bookedInterest": 0},
        ]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        rec_map = _by_key(recs)
        days_key = wp_value_key(WP, "D1-interest-rows", "r1", "discountDays")
        assert days_key in rec_map and rec_map[days_key][1] == 0.0
        # 利息 = 100 × 0.05 × 0 / 365 = 0（算了、结果是 0，仍记）
        interest_key = wp_value_key(WP, "D1-interest-rows", "r1", "calculatedInterest")
        assert rec_map[interest_key][1] == 0.0

    def test_no_row_id_skipped(self):
        """Row without rowId/id → not recorded (key not unique)."""
        rows = [{"noteType": "银行承兑汇票", "faceValue": 100,
                 "discountRate": 0.05, "maturityDate": "2025-06-01",
                 "discountDate": "2025-03-01", "bookedInterest": 0}]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        # 逐行值不记；合计（页面无主键的行同样参与合计）只有 _aggregate 键
        assert [r[0] for r in recs if ":_aggregate:" not in r[0]] == []

    def test_unknown_wp_code_returns_empty(self):
        """Unknown wp_code → []."""
        recs = cvs.records(WP, {}, "D99")
        assert recs == []

    def test_d1_13_aggregate(self):
        """D1-13 sampling exception rate computed correctly."""
        rows = [
            {"id": "v1", "existenceCheck": "未核实", "accuracyCheck": "一致",
             "appropriatenessCheck": "恰当", "amount": 1000},
            {"id": "v2", "existenceCheck": "已核实", "accuracyCheck": "金额不一致",
             "appropriatenessCheck": "恰当", "amount": 2000},
            {"id": "v3", "existenceCheck": "已核实", "accuracyCheck": "一致",
             "appropriatenessCheck": "不恰当", "amount": 3000},
        ]
        responses = _resp(**{"D1-sampling-vouching-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        rec_map = _by_key(recs)
        # checked_total = 1000+2000+3000 = 6000
        # existence: 1000/6000 ≈ 0.1667
        # accuracy: 2000/6000 ≈ 0.3333
        # appropriateness: 3000/6000 = 0.5
        item = "D1-sampling-vouching-rows"
        ex_key = wp_value_key(WP, item, "_aggregate", "existenceExceptionRate")
        acc_key = wp_value_key(WP, item, "_aggregate", "accuracyExceptionRate")
        app_key = wp_value_key(WP, item, "_aggregate", "appropriatenessExceptionRate")
        assert ex_key in rec_map and abs(rec_map[ex_key][1] - round(1000/6000, 4)) < 1e-4
        assert acc_key in rec_map and abs(rec_map[acc_key][1] - round(2000/6000, 4)) < 1e-4
        assert app_key in rec_map and abs(rec_map[app_key][1] - 0.5) < 1e-4
        # 容差原子来自 D1-sampling-tolerable-rate（默认 0.05）
        assert any(a["kind"] == "CROSS_SHEET" for a in rec_map[ex_key][2])

    def test_d1_13_zero_total_not_recorded(self):
        """D1-13 with checked_total=0 → no aggregate records (宁缺勿造)."""
        rows = [
            {"id": "v1", "existenceCheck": "不适用", "accuracyCheck": "不适用",
             "appropriatenessCheck": "不适用", "amount": 1000},
        ]
        responses = _resp(**{"D1-sampling-vouching-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        item = "D1-sampling-vouching-rows"
        agg = {r[0].rsplit(":", 1)[-1]: r[1] for r in recs if "_aggregate" in r[0] and item in r[0]}
        # 例外率不记；已核对笔数 / 金额是算出来的 0，照记
        assert agg == {"checkedCount": 0.0, "checkedAmountTotal": 0.0}

    def test_d6_6_aggregate_three_denominators(self):
        """D6-6 uses three different denominators (debit/credit/endAudited)."""
        d62_rows = [
            {"debitAmount": 500000, "creditAmount": 300000, "endAudited": 800000},
        ]
        block1_rows = [
            {"debitAmount": 100000, "creditAmount": 50000},
        ]
        block2_rows = [
            {"creditAmount": 200000},
        ]
        responses = _resp(**{
            "D6-2-rows": d62_rows,
            "D6-6-block1-rows": block1_rows,
            "D6-6-block2-rows": block2_rows,
        })
        recs = cvs.records(WP, responses, "D6")
        rec_map = _by_key(recs)
        # 本期借方: 100000 / 500000 = 0.2
        debit_key = wp_value_key(WP, "D6-6-block1-rows", "_aggregate", "ratio_本期借方")
        assert debit_key in rec_map and abs(rec_map[debit_key][1] - 0.2) < 1e-4
        # 本期贷方: 50000 / 300000 ≈ 0.1667
        credit_key = wp_value_key(WP, "D6-6-block1-rows", "_aggregate", "ratio_本期贷方")
        assert credit_key in rec_map and abs(rec_map[credit_key][1] - round(50000/300000, 4)) < 1e-4
        # 期后结转: 200000 / 800000 = 0.25
        carry_key = wp_value_key(WP, "D6-6-block2-rows", "_aggregate", "ratio_期后结转")
        assert carry_key in rec_map and abs(rec_map[carry_key][1] - 0.25) < 1e-4

    def test_d6_6_zero_denominator_skipped(self):
        """D6-6 direction with denominator ≤ 0 → not recorded."""
        d62_rows = [
            {"debitAmount": 0, "creditAmount": 0, "endAudited": 0},
        ]
        responses = _resp(**{
            "D6-2-rows": d62_rows,
            "D6-6-block1-rows": [],
            "D6-6-block2-rows": [],
        })
        recs = cvs.records(WP, responses, "D6")
        assert recs == []

    def test_d5_4_ceil_days(self):
        """D5-4 uses ceil for remaining days (unlike D1-9 which doesn't)."""
        # 1.5 days difference → D5-4 ceil = 2, D1-9 would keep 1.5
        rows = [
            {"rowId": "fv1", "itemName": "票据A", "faceValue": 1000000,
             "discountRate": 0.05, "measurementDate": "2025-01-01",
             "maturityDate": "2025-01-03"},  # 2 days
        ]
        responses = _resp(**{"D5-4-rows": rows})
        recs = cvs.records(WP, responses, "D5")
        rec_map = _by_key(recs)
        days_key = wp_value_key(WP, "D5-4-rows", "fv1", "remainingDays")
        assert days_key in rec_map
        assert rec_map[days_key][1] == 2  # ceil(2) = 2

    def test_d5_4_empty_date_records_zero_chain(self):
        """D5-4 空/非法日期 → 天数 0、整条链仍记（前端 calcRemainingDays 空日期返 0 且
        recalcFairValueRow 不跳过行；与 D1-9 parity-i5 同口径，不再整行跳过）。"""
        rows = [
            {"rowId": "fv-empty", "itemName": "票据-空日期", "faceValue": 100000,
             "discountRate": 0.05, "measurementDate": "", "maturityDate": ""},
        ]
        responses = _resp(**{"D5-4-rows": rows})
        recs = cvs.records(WP, responses, "D5")
        rec_map = _by_key(recs)
        days_key = wp_value_key(WP, "D5-4-rows", "fv-empty", "remainingDays")
        interest_key = wp_value_key(WP, "D5-4-rows", "fv-empty", "discountInterest")
        fv_key = wp_value_key(WP, "D5-4-rows", "fv-empty", "fairValue")
        assert days_key in rec_map and rec_map[days_key][1] == 0.0  # ceil(0)=0
        # 贴现利息 = 100000 × 0.05 × 0 / 365 = 0（算了、结果是 0，仍记）
        assert interest_key in rec_map and rec_map[interest_key][1] == 0.0
        # 公允价值 = 票面 − 0 = 100000
        assert fv_key in rec_map and rec_map[fv_key][1] == 100000.0

    def test_d5_4_partial_day_ceil(self):
        """D5-4 ceil: 1.5 days → 2 (验证 ceil 语义)."""
        # Use a half-day offset: maturity at noon vs measurement at midnight
        rows = [
            {"rowId": "fv1", "itemName": "票据B", "faceValue": 500000,
             "discountRate": 0.04, "measurementDate": "2025-03-01T00:00:00",
             "maturityDate": "2025-03-02T12:00:00"},  # 1.5 days
        ]
        responses = _resp(**{"D5-4-rows": rows})
        recs = cvs.records(WP, responses, "D5")
        rec_map = _by_key(recs)
        days_key = wp_value_key(WP, "D5-4-rows", "fv1", "remainingDays")
        assert days_key in rec_map
        assert rec_map[days_key][1] == 2  # ceil(1.5) = 2

    def test_d1_9_no_ceil_days(self):
        """D1-9 does NOT ceil: 91 days stays 91 (integer date diff)."""
        rows = [
            {"rowId": "i1", "noteType": "银行承兑汇票", "faceValue": 1000000,
             "discountRate": 0.036, "maturityDate": "2025-07-02",
             "discountDate": "2025-04-02", "bookedInterest": 8000},
        ]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        rec_map = _by_key(recs)
        days_key = wp_value_key(WP, "D1-interest-rows", "i1", "discountDays")
        assert days_key in rec_map
        # 91 days (Apr 2 → Jul 2 = 91 days), not ceiled
        assert rec_map[days_key][1] == 91

    def test_prune_prefixes_d1(self):
        """prune_prefixes for D1 includes all checklist items."""
        prefixes = cvs.prune_prefixes(WP, "D1")
        assert f"wp:{WP}:D1-interest-rows:" in prefixes
        assert f"wp:{WP}:D1-ecl-individual-rows:" in prefixes
        assert f"wp:{WP}:D1-ecl-portfolio-rows:" in prefixes
        assert f"wp:{WP}:D1-writeoff-reversal-rows:" in prefixes
        assert f"wp:{WP}:D1-writeoff-writeoff-rows:" in prefixes
        assert f"wp:{WP}:D1-sampling-vouching-rows:" in prefixes

    def test_prune_prefixes_d6(self):
        """prune_prefixes for D6 includes D6-2-rows and D6-6 blocks."""
        prefixes = cvs.prune_prefixes(WP, "D6")
        assert f"wp:{WP}:D6-6-block1-rows:" in prefixes
        assert f"wp:{WP}:D6-6-block2-rows:" in prefixes

    def test_specs_registry_completeness(self):
        """SPECS has entries for D1, D5, D6."""
        assert "D1" in cvs.SPECS
        assert "D5" in cvs.SPECS
        assert "D6" in cvs.SPECS  # D6 has empty list (aggregate only)
        # 钉条目集合而不是条数（2026-12-13 D1-12 质押检查加入逐行规格；D1-5 / D1-7 走聚合器）
        assert [s.item for s in cvs.SPECS["D1"]] == [
            "D1-interest-rows", "D1-ecl-individual-rows", "D1-ecl-portfolio-rows",
            "D1-writeoff-reversal-rows", "D1-writeoff-writeoff-rows", "D1-pledge-rows",
        ]
        assert len(cvs.SPECS["D5"]) == 1  # D5-4 only


# ── 3. 落库 / prune / 幂等（SQLite 真 ORM） ────────────────────────────────────

_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
_FACTORY = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)
_TABLES = [FormulaValueRun.__table__, FormulaValueProvenance.__table__]


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    async with _ENGINE.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all, tables=_TABLES)
        await conn.run_sync(Base.metadata.create_all, tables=_TABLES)
    async with _FACTORY() as session:
        yield session


@pytest.mark.asyncio
class TestChecklistSave:
    """Test save + prune + idempotency with SQLite."""

    async def test_save_creates_records(self, db_session):
        """save() creates provenance records in the DB."""
        rows = [
            {"rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 100000,
             "discountRate": 0.05, "maturityDate": "2025-06-01",
             "discountDate": "2025-03-01", "bookedInterest": 100},
        ]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        assert len(recs) > 0

        pid = uuid.uuid4()
        count = await cvs.save(db_session, pid, 2025, WP, recs, None, "D1")
        await db_session.commit()
        assert count == len(recs)

        # Verify records exist
        result = await db_session.execute(sa.select(sa.func.count()).select_from(FormulaValueProvenance))
        assert result.scalar_one() == count

    async def test_idempotent_upsert(self, db_session):
        """Calling save() twice with same records doesn't duplicate (upsert)."""
        rows = [
            {"rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 200000,
             "discountRate": 0.04, "maturityDate": "2025-07-01",
             "discountDate": "2025-04-01", "bookedInterest": 200},
        ]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        pid = uuid.uuid4()

        await cvs.save(db_session, pid, 2025, WP, recs, None, "D1")
        await db_session.commit()
        count1 = (await db_session.execute(sa.select(sa.func.count()).select_from(FormulaValueProvenance))).scalar_one()

        # Save again with same records
        await cvs.save(db_session, pid, 2025, WP, recs, None, "D1")
        await db_session.commit()
        count2 = (await db_session.execute(sa.select(sa.func.count()).select_from(FormulaValueProvenance))).scalar_one()

        assert count1 == count2  # upsert, not duplicate

    async def test_prune_removes_stale(self, db_session):
        """prune_stale removes keys not in the keep set."""
        pid = uuid.uuid4()
        # Manually insert a stale key（走生产 d2_value_sources.save 通道，identity 与检查表记录器同源）
        stale_key = wp_value_key(WP, "D1-interest-rows", "old-row", "discountDays")
        # 检查表记录器不拥有的条目（D1-8 背书贴现区；D1-pledge-rows 自 2026-12-13 起已归检查表记录器）
        foreign_key = f"wp:{WP}:D1-endorse-discount-rows:x:amount"
        stale_rec = (stale_key, 999.0, [], "旧检查表行 · 贴息天数", "checklist_compute:D1-interest-rows")
        foreign_rec = (foreign_key, 1.0, [], "底稿表间关联 · 质押", "table_linkage")
        await cvs.save(db_session, pid, 2025, WP, [stale_rec], None, "D1")
        from app.services.formula_hub.d2_value_sources import save as d2_save

        await d2_save(db_session, pid, 2025, WP, [foreign_rec], None, wp_code="D1")
        await db_session.commit()

        # Verify both exist
        result = await db_session.execute(sa.select(sa.func.count()).select_from(FormulaValueProvenance))
        assert result.scalar_one() == 2

        # Prune with empty keep set (only checklist prefixes)
        removed = await cvs.prune_stale(db_session, pid, 2025, WP, set(), "D1")
        await db_session.commit()
        assert removed == 1  # Only the stale checklist key removed

        # Foreign key survives
        remaining = (await db_session.execute(
            sa.select(FormulaValueProvenance.value_key)
        )).scalars().all()
        assert foreign_key in remaining
        assert stale_key not in remaining

    async def test_save_and_prune_end_to_end(self, db_session):
        """save_and_prune writes current records and removes stale ones."""
        pid = uuid.uuid4()
        # First pass: save with one row
        rows_v1 = [
            {"rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 100000,
             "discountRate": 0.05, "maturityDate": "2025-06-01",
             "discountDate": "2025-03-01", "bookedInterest": 100},
            {"rowId": "r2", "noteType": "商业承兑汇票", "faceValue": 200000,
             "discountRate": 0.04, "maturityDate": "2025-07-01",
             "discountDate": "2025-04-01", "bookedInterest": 200},
        ]
        responses_v1 = _resp(**{"D1-interest-rows": rows_v1})
        await cvs.save_and_prune(db_session, pid, 2025, WP, responses_v1, None, "D1")
        await db_session.commit()

        keys_v1 = set((await db_session.execute(
            sa.select(FormulaValueProvenance.value_key)
        )).scalars().all())
        assert any("r1" in k for k in keys_v1)
        assert any("r2" in k for k in keys_v1)

        # Second pass: only r1 remains (r2 deleted from the checklist)
        rows_v2 = [rows_v1[0]]
        responses_v2 = _resp(**{"D1-interest-rows": rows_v2})
        await cvs.save_and_prune(db_session, pid, 2025, WP, responses_v2, None, "D1")
        await db_session.commit()

        keys_v2 = set((await db_session.execute(
            sa.select(FormulaValueProvenance.value_key)
        )).scalars().all())
        assert any("r1" in k for k in keys_v2)
        assert not any("r2" in k for k in keys_v2)

    async def test_empty_responses_no_records(self, db_session):
        """Empty responses → save returns 0, no DB records."""
        pid = uuid.uuid4()
        recs = cvs.records(WP, {}, "D1")
        assert recs == []
        count = await cvs.save(db_session, pid, 2025, WP, recs, None, "D1")
        assert count == 0

    async def test_save_uses_checklist_source_id(self, db_session):
        """The definition identity uses wp_checklist:{wp_code} as source_id."""
        rows = [
            {"rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 50000,
             "discountRate": 0.03, "maturityDate": "2025-05-01",
             "discountDate": "2025-02-01", "bookedInterest": 50},
        ]
        responses = _resp(**{"D1-interest-rows": rows})
        recs = cvs.records(WP, responses, "D1")
        pid = uuid.uuid4()
        await cvs.save(db_session, pid, 2025, WP, recs, None, "D1")
        await db_session.commit()

        # Check that the provenance envelope has the right source_id
        row = (await db_session.execute(
            sa.select(FormulaValueProvenance).limit(1)
        )).scalar_one()
        prov = row.provenance
        # Navigate to the applied attempt's definition_ref
        assert "applied_attempt" in prov or "current" in prov
        # The definition_ref.id should be wp_checklist:D1
        attempt = prov.get("applied_attempt") or prov.get("current")
        if attempt and "definition_ref" in attempt:
            assert attempt["definition_ref"]["id"] == "wp_checklist:D1"


@pytest.mark.asyncio
async def test_save_and_prune_skips_prune_when_actual_write_count_is_short(monkeypatch):
    """来源写入少于计划数时，旧值必须保留，不能把一次局部失败扩大为数据丢失。"""
    rows = [{
        "rowId": "r1", "noteType": "银行承兑汇票", "faceValue": 100000,
        "discountRate": 0.05, "maturityDate": "2025-06-01",
        "discountDate": "2025-03-01", "bookedInterest": 100,
    }]
    responses = _resp(**{"D1-interest-rows": rows})
    planned = cvs.records(WP, responses, "D1")
    assert planned
    pruned: list[bool] = []

    async def short_write(_db, _project, _year, _wp, records, _actor, _code):
        return len(records) - 1

    async def should_not_prune(*_args, **_kwargs):
        pruned.append(True)
        return 0

    monkeypatch.setattr(cvs, "save", short_write)
    monkeypatch.setattr(cvs, "prune_stale", should_not_prune)
    written = await cvs.save_and_prune(object(), uuid.uuid4(), 2025, WP, responses, None, "D1")
    assert written == len(planned) - 1
    assert pruned == []
