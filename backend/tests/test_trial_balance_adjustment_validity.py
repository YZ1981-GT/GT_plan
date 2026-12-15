"""试算表调整列有效性测试：批准 / 撤销 / 最终处理 / 底稿来源（spec consol-note-d1-refresh-integrity 任务 2）。

从 ``test_trial_balance.py`` 拆出（该文件超 800 行门禁）；内存库、夹具与 ``_add_adj`` 沿用原文件。
"""

import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import (
    AccountCategory,
    Adjustment,
    AdjustmentType,
    ReviewStatus,
    TrialBalance,
)
from app.models.core import Project, ProjectStatus, ProjectType
from app.services.trial_balance_service import TrialBalanceService



from tests.test_trial_balance import FAKE_USER_ID, _add_adj, db_session, seeded_db  # noqa: F401 —— 夹具按名注入


# ===== 调整有效性：批准 / 撤销 / 最终处理 / 底稿来源（consol-note-d1-refresh-integrity 任务 2） =====

async def _tb_row(svc: TrialBalanceService, pid, code: str, *, year: int = 2025):
    return next(r for r in await svc.get_trial_balance(pid, year) if r.standard_account_code == code)


async def _adj_by_no(db: AsyncSession, pid, adjustment_no: str) -> Adjustment:
    return (await db.execute(sa.select(Adjustment).where(
        Adjustment.project_id == pid, Adjustment.adjustment_no == adjustment_no,
    ))).scalar_one()


@pytest.mark.asyncio
async def test_adjustment_counts_only_after_approval(db_session: AsyncSession, seeded_db):  # noqa: F811  夹具按参数名注入
    """待复核分录不计入；批准后指定科目重算即计入，审定数同步。"""
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(
        db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="1001", account_name="库存现金",
        debit=Decimal("300"), credit=Decimal("0"), adjustment_no="AJE-PENDING",
        review_status=ReviewStatus.pending_review,
    )
    await svc.recalc_adjustments(pid, 2025)
    await svc.recalc_audited(pid, 2025)
    assert (await _tb_row(svc, pid, "1001")).aje_adjustment == Decimal("0")

    (await _adj_by_no(db_session, pid, "AJE-PENDING")).review_status = ReviewStatus.approved
    await db_session.flush()
    await svc.recalc_adjustments(pid, 2025, account_codes=["1001"])
    await svc.recalc_audited(pid, 2025, account_codes=["1001"])
    row = await _tb_row(svc, pid, "1001")
    assert row.aje_adjustment == Decimal("300")
    assert row.audited_amount == Decimal("12300")


@pytest.mark.asyncio
async def test_incremental_recalc_clears_retired_credit_adjustment_and_keeps_published_component(
    db_session: AsyncSession, seeded_db  # noqa: F811  夹具按参数名注入
):
    """指定科目路径：负债类贷记 AJE 撤回审批后归零，已发布底稿分量不变。"""
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(
        db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="2202", account_name="应付账款",
        debit=Decimal("0"), credit=Decimal("1000"), adjustment_no="AJE-LIAB-RETIRE",
    )
    await svc.recalc_adjustments(pid, 2025, account_codes=["2202"])
    row = await _tb_row(svc, pid, "2202")
    assert row.aje_adjustment == Decimal("1000")  # 贷方类贷记归一为正
    row.wp_adjustment = Decimal("50")
    await svc.recalc_audited(pid, 2025, account_codes=["2202"])
    assert row.audited_amount == Decimal("9050")

    (await _adj_by_no(db_session, pid, "AJE-LIAB-RETIRE")).review_status = ReviewStatus.rejected
    await db_session.flush()
    await svc.recalc_adjustments(pid, 2025, account_codes=["2202"])
    await svc.recalc_audited(pid, 2025, account_codes=["2202"])
    row = await _tb_row(svc, pid, "2202")
    assert row.aje_adjustment == Decimal("0")
    assert row.rje_adjustment == Decimal("0")
    assert row.wp_adjustment == Decimal("50")
    assert row.audited_amount == Decimal("8050")


@pytest.mark.asyncio
async def test_full_recalc_clears_retired_revenue_rje_without_touching_other_project_or_year(
    db_session: AsyncSession, seeded_db  # noqa: F811  夹具按参数名注入
):
    """全量路径：收入类 RJE 删除后归零；其他项目、其他年度的试算表行一分不动。"""
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(
        db_session, pid=pid, adj_type=AdjustmentType.rje, account_code="6001", account_name="主营业务收入",
        debit=Decimal("0"), credit=Decimal("200"), adjustment_no="RJE-REV-RETIRE",
    )
    await svc.recalc_adjustments(pid, 2025)
    assert (await _tb_row(svc, pid, "6001")).rje_adjustment == Decimal("200")

    other = Project(
        id=uuid.uuid4(), name="试算表测试_其他项目", client_name="其他项目",
        project_type=ProjectType.annual, status=ProjectStatus.planning, created_by=FAKE_USER_ID,
    )
    db_session.add(other)
    await db_session.flush()
    foreign_rows = [
        TrialBalance(
            project_id=project_id, year=year, company_code="001", standard_account_code="6001",
            account_name="主营业务收入", account_category=AccountCategory.revenue,
            unadjusted_amount=Decimal("100"), aje_adjustment=Decimal("33"), rje_adjustment=Decimal("7"),
            wp_adjustment=Decimal("5"), audited_amount=Decimal("145"), opening_balance=Decimal("0"),
        )
        for project_id, year in ((pid, 2024), (other.id, 2025))
    ]
    db_session.add_all(foreign_rows)
    await db_session.flush()

    (await _adj_by_no(db_session, pid, "RJE-REV-RETIRE")).is_deleted = True
    await db_session.flush()
    await svc.full_recalc(pid, 2025)
    await db_session.commit()

    row = await _tb_row(svc, pid, "6001")
    assert row.rje_adjustment == Decimal("0")
    assert row.audited_amount == Decimal("100000")
    for foreign in foreign_rows:
        await db_session.refresh(foreign)
        assert (foreign.aje_adjustment, foreign.rje_adjustment, foreign.wp_adjustment, foreign.audited_amount) == (
            Decimal("33"), Decimal("7"), Decimal("5"), Decimal("145"),
        )


@pytest.mark.asyncio
async def test_workpaper_origin_adjustment_not_counted_in_aje(db_session: AsyncSession, seeded_db):  # noqa: F811  夹具按参数名注入
    """底稿来源调整由发布分量体现，不计入 AJE（防双计），已发布分量原样保留。"""
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(
        db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="1001", account_name="库存现金",
        debit=Decimal("400"), credit=Decimal("0"), adjustment_no="AJE-WP", origin="workpaper",
    )
    await _add_adj(
        db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="1001", account_name="库存现金",
        debit=Decimal("60"), credit=Decimal("0"), adjustment_no="AJE-MANUAL",
    )
    row = await _tb_row(svc, pid, "1001")
    row.wp_adjustment = Decimal("400")
    await db_session.flush()

    for codes in (None, ["1001"]):
        await svc.recalc_adjustments(pid, 2025, account_codes=codes)
        await svc.recalc_audited(pid, 2025, account_codes=codes)
        row = await _tb_row(svc, pid, "1001")
        assert row.aje_adjustment == Decimal("60")
        assert row.wp_adjustment == Decimal("400")
        assert row.audited_amount == Decimal("12460")


async def _misstatement_event(db: AsyncSession, pid, group_id, sequence: int, action: str):
    from app.models.adjustment_review_models import AdjustmentTreatmentEvent
    from app.models.audit_platform_models import MisstatementType, UnadjustedMisstatement

    misstatement_id = None
    if action == "unadjusted_misstatement":
        misstatement = UnadjustedMisstatement(
            id=uuid.uuid4(), project_id=pid, year=2025, misstatement_description="不予更正",
            affected_account_code="1001", misstatement_amount=Decimal("500"),
            misstatement_type=MisstatementType.factual, created_by=FAKE_USER_ID,
        )
        db.add(misstatement)
        await db.flush()
        misstatement_id = misstatement.id
    db.add(AdjustmentTreatmentEvent(
        id=uuid.uuid4(), project_id=pid, year=2025, entry_group_id=group_id, sequence=sequence,
        action=action, misstatement_id=misstatement_id, created_by=FAKE_USER_ID,
    ))
    await db.flush()


@pytest.mark.asyncio
async def test_unadjusted_misstatement_excluded_in_full_and_incremental_recalc(
    db_session: AsyncSession, seeded_db  # noqa: F811  夹具按参数名注入
):
    """不予更正后全量重算归零；撤销处理后指定科目重算恢复计入。"""
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(
        db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="1001", account_name="库存现金",
        debit=Decimal("500"), credit=Decimal("0"), adjustment_no="AJE-UNADJ",
    )
    await svc.recalc_adjustments(pid, 2025)
    group_id = (await _adj_by_no(db_session, pid, "AJE-UNADJ")).entry_group_id
    assert (await _tb_row(svc, pid, "1001")).aje_adjustment == Decimal("500")

    await _misstatement_event(db_session, pid, group_id, 1, "unadjusted_misstatement")
    await svc.recalc_adjustments(pid, 2025)
    await svc.recalc_audited(pid, 2025)
    row = await _tb_row(svc, pid, "1001")
    assert row.aje_adjustment == Decimal("0")
    assert row.audited_amount == Decimal("12000")

    await _misstatement_event(db_session, pid, group_id, 2, "withdraw")
    await svc.recalc_adjustments(pid, 2025, account_codes=["1001"])
    await svc.recalc_audited(pid, 2025, account_codes=["1001"])
    row = await _tb_row(svc, pid, "1001")
    assert row.aje_adjustment == Decimal("500")
    assert row.audited_amount == Decimal("12500")


@pytest.mark.asyncio
async def test_client_booked_adjustment_excluded_in_full_recalc(db_session: AsyncSession, seeded_db):  # noqa: F811  夹具按参数名注入
    """客户已入账（凭证在当前生效账套）后全量调整重算归零，审定数回到未审 + 底稿分量。"""
    from datetime import date, datetime, timezone

    from app.models.adjustment_review_models import AdjustmentClientBooking
    from app.models.audit_platform_models import TbLedger
    from app.models.dataset_models import DatasetStatus, LedgerDataset
    from app.services.voucher_identity import VoucherKey

    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(
        db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="1001", account_name="库存现金",
        debit=Decimal("500"), credit=Decimal("0"), adjustment_no="AJE-BOOKED",
    )
    await svc.recalc_adjustments(pid, 2025)
    row = await _tb_row(svc, pid, "1001")
    row.wp_adjustment = Decimal("20")
    await svc.recalc_audited(pid, 2025)
    assert (row.aje_adjustment, row.audited_amount) == (Decimal("500"), Decimal("12520"))

    dataset = LedgerDataset(
        id=uuid.uuid4(), project_id=pid, year=2025, status=DatasetStatus.active,
        source_type="import", created_by=FAKE_USER_ID,
        created_at=datetime(2025, 12, 31, tzinfo=timezone.utc),
        activated_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    db_session.add(dataset)
    await db_session.flush()
    key = VoucherKey.of(
        year=2025, company_code="001", voucher_date=date(2025, 12, 31), voucher_type="记", voucher_no="0101",
    )
    db_session.add(TbLedger(
        id=uuid.uuid4(), project_id=pid, year=2025, company_code="001",
        voucher_date=key.date_value, voucher_type=key.voucher_type, voucher_no=key.voucher_no,
        entry_seq=1, account_code="C1001", account_name="现金",
        debit_amount=Decimal("500"), credit_amount=Decimal("0"), summary="客户入账", dataset_id=dataset.id,
    ))
    group_id = (await _adj_by_no(db_session, pid, "AJE-BOOKED")).entry_group_id
    db_session.add(AdjustmentClientBooking(
        id=uuid.uuid4(), project_id=pid, year=2025, entry_group_id=group_id, action="book", sequence=1,
        voucher_keys=[key.to_str()], booked_dataset_id=dataset.id, created_by=FAKE_USER_ID,
    ))
    await db_session.flush()

    await svc.recalc_adjustments(pid, 2025)
    await svc.recalc_audited(pid, 2025)
    row = await _tb_row(svc, pid, "1001")
    assert row.aje_adjustment == Decimal("0")
    assert row.wp_adjustment == Decimal("20")
    assert row.audited_amount == Decimal("12020")
