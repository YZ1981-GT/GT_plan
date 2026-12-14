"""试算表分量 / 调整列来源入库（spec formula-hub-data-chain-closure R2）。

经真 ``TrialBalanceService`` 重算（SQLite 内存库），读回 ``formula_value_provenance``：
值与试算表一致、取数明细是参与汇总的叶子余额 / 已审批分录组 / 四个分量。
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.models.audit_platform_models import AdjustmentType, ReviewStatus, TrialBalance
from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
from app.services.formula_hub import value_provenance as vp
from app.services.formula_provenance import FinalValueProvenanceV1
from app.services.trial_balance_service import TrialBalanceService
from tests.test_trial_balance import _add_adj, db_session, seeded_db  # noqa: F401  夹具复用

pytestmark = pytest.mark.asyncio


async def _prov(db, pid, key: str) -> FinalValueProvenanceV1:
    row = (await db.execute(sa.select(FormulaValueProvenance).where(
        FormulaValueProvenance.project_id == pid, FormulaValueProvenance.value_key == key,
    ))).scalar_one()
    return FinalValueProvenanceV1.model_validate(row.provenance), row


async def test_full_recalc_records_all_components(db_session, seeded_db):  # noqa: F811
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="1002", account_name="银行存款",
                   debit=Decimal("700"), credit=Decimal("0"), adjustment_no="AJE-9")
    await svc.full_recalc(pid, 2025)
    await db_session.commit()

    # 未审数：1002 = 工行 35000 + 建行 22000，取数明细是两条叶子余额
    prov, row = await _prov(db_session, pid, vp.tb_value_key("001", "1002", "unadjusted"))
    assert row.value == "57000.00" or Decimal(row.value) == Decimal("57000")
    attempt = prov.applied_attempt
    assert attempt is not None and attempt.domain == "tb"
    refs = sorted(i.source_ref for i in attempt.inputs)
    assert refs == ["tb_balance:C1002", "tb_balance:C1003"]

    # 审计调整：取数明细是已审批分录组
    prov, row = await _prov(db_session, pid, vp.tb_value_key("001", "1002", "aje"))
    assert Decimal(row.value) == Decimal("700")
    assert prov.applied_attempt.domain == "adjustment"
    assert [i.kind for i in prov.applied_attempt.inputs] == ["ADJUSTMENT"]
    assert prov.applied_attempt.inputs[0].source_ref.startswith("adjustment_group:")

    # 审定数：四个分量，值 = 57000 + 700
    prov, row = await _prov(db_session, pid, vp.tb_value_key("001", "1002", "audited"))
    assert Decimal(row.value) == Decimal("57700")
    assert {i.key for i in prov.applied_attempt.inputs} == {"未审数", "重分类调整", "审计调整", "底稿调整"}
    runs = (await db_session.execute(sa.select(sa.func.count()).select_from(FormulaValueRun))).scalar_one()
    assert runs >= 3


async def test_draft_adjustment_not_in_inputs(db_session, seeded_db):  # noqa: F811
    """草稿分录不进调整列，也不进取数明细（与 recalc_adjustments 同口径）。"""
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="1001", account_name="库存现金",
                   debit=Decimal("300"), credit=Decimal("0"), adjustment_no="AJE-D",
                   review_status=ReviewStatus.draft)
    await svc.recalc_adjustments(pid, 2025, account_codes=["1001"])
    await db_session.commit()
    prov, row = await _prov(db_session, pid, vp.tb_value_key("001", "1001", "aje"))
    assert Decimal(row.value) == Decimal("0")
    assert prov.applied_attempt.inputs == []


async def test_publish_records_wp_adjustment_source(db_session, seeded_db):  # noqa: F811
    from app.services.tb_audited_writer import publish_rows

    pid = seeded_db
    await TrialBalanceService(db_session).full_recalc(pid, 2025)
    await publish_rows(db_session, pid, 2025, [{"account_code": "1001", "audited_amount": Decimal("12500")}],
                       source="audit_determination:E1")
    await db_session.commit()
    prov, row = await _prov(db_session, pid, vp.tb_value_key("001", "1001", "wp_adjustment"))
    assert Decimal(row.value) == Decimal("500")
    assert prov.applied_attempt.inputs[0].source_ref == "audit_determination:E1"
    prov, row = await _prov(db_session, pid, vp.tb_value_key("001", "1001", "audited"))
    assert Decimal(row.value) == Decimal("12500")


async def test_recorder_failure_does_not_break_recalc(db_session, seeded_db, monkeypatch):  # noqa: F811
    """来源写入失败只降级，试算表重算照常（R2.3）。"""
    pid = seeded_db

    async def boom(*_a, **_k):
        raise RuntimeError("来源写入故障")

    monkeypatch.setattr(vp, "_record", boom)
    await TrialBalanceService(db_session).full_recalc(pid, 2025)
    await db_session.commit()
    rows = (await db_session.execute(sa.select(TrialBalance).where(TrialBalance.project_id == pid))).scalars().all()
    assert {r.standard_account_code: r.unadjusted_amount for r in rows}["1002"] == Decimal("57000")


async def test_adjustment_inputs_follow_the_column_direction_and_no_negative_zero():
    """贷方科目调整列是贷方为正：分录组净额（借 − 贷）原样列出会是「-8,000 + -6,000 = 14,000」⇒ 翻成与列同号；
    对得上就不翻、对不上（口径不同）原样列出；没有调整的贷方科目不显示「-0」。（重药安徽调整分录实测发现）"""
    g = lambda v: {"kind": "ADJUSTMENT", "key": "x", "value": Decimal(v), "source_ref": "adjustment_group:x"}  # noqa: E731
    flipped = vp._directed_inputs([g("-8000"), g("-6000")], Decimal("14000.00"))
    assert [i["value"] for i in flipped] == [Decimal("8000"), Decimal("6000")]
    assert [i["value"] for i in vp._directed_inputs([g("700")], Decimal("700"))] == [Decimal("700")]
    assert [i["value"] for i in vp._directed_inputs([g("5"), g("-3")], Decimal("9"))] == [Decimal("5"), Decimal("-3")]
    assert vp._directed_inputs([], Decimal("0")) == []
    assert str(vp._dec(Decimal("-0"))) == "0" and str(vp._dec("-0.00")) == "0.00"


async def test_credit_account_adjustment_input_matches_the_column(db_session, seeded_db):  # noqa: F811
    """全量重算落库的贷方科目（2202 应付账款）调整来源：取数明细与调整列同号，合计等于列值。"""
    pid = seeded_db
    svc = TrialBalanceService(db_session)
    await svc.recalc_unadjusted(pid, 2025)
    await _add_adj(db_session, pid=pid, adj_type=AdjustmentType.aje, account_code="2202", account_name="应付账款",
                   debit=Decimal("0"), credit=Decimal("800"), adjustment_no="AJE-8")
    await svc.full_recalc(pid, 2025)
    await db_session.commit()

    prov, row = await _prov(db_session, pid, vp.tb_value_key("001", "2202", "aje"))
    inputs = prov.applied_attempt.inputs
    assert Decimal(row.value) == Decimal("800")
    assert [Decimal(str(i.value)) for i in inputs] == [Decimal("800")], "贷方科目的分录组净额要翻成列的方向"


async def test_value_key_format():
    wp = uuid.uuid4()
    assert vp.tb_value_key("001", "1122", "aje") == "adjustment:001:1122:aje"
    assert vp.tb_value_key("001", "1122", "audited") == "tb:001:1122:audited"
    assert vp.wp_value_key(wp, "H1-1-cost-rows", "row-c-房屋", "detailAmount") == f"wp:{wp}:H1-1-cost-rows:row-c-房屋:detailAmount"


async def test_source_service_returns_drillable_upstream(db_session, seeded_db):  # noqa: F811
    """统一来源查询：审定数 → 四个分量（可点开）→ 未审数 → 四表叶子（R3）。"""
    from app.services.formula_hub.source_service import SourceNotFound, get_value_source

    pid = seeded_db
    await TrialBalanceService(db_session).full_recalc(pid, 2025)
    await db_session.commit()
    audited = await get_value_source(db_session, project_id=pid, year=2025, domain="tb",
                                     key=vp.tb_value_key("001", "1002", "audited"))
    assert "银行存款" in audited["label"] and "审定数" in audited["label"]
    assert audited["unit"] is None  # 试算表值一律金额（单位只按底稿值绑定反查）
    assert {n["key"] for n in audited["upstream"]} == {
        vp.tb_value_key("001", "1002", c) for c in ("unadjusted", "rje", "aje", "wp_adjustment")}
    # 为 0 的分量（没有已审批调整 / 底稿未发布）没有可追的来源：列出但不给「继续追溯」（原先点开是 404）
    assert {n["key"] for n in audited["upstream"] if n["drillable"]} == {vp.tb_value_key("001", "1002", "unadjusted")}
    unadj = await get_value_source(db_session, project_id=pid, year=2025, domain="tb",
                                   key=vp.tb_value_key("001", "1002", "unadjusted"))
    assert sorted(n["key"] for n in unadj["upstream"]) == ["C1002", "C1003"]
    assert {n["domain"] for n in unadj["upstream"]} == {"four_table"}
    with pytest.raises(SourceNotFound):
        await get_value_source(db_session, project_id=pid, year=2025, domain="tb", key="tb:001:9999:audited")


async def test_chain_status_reports_every_stage(db_session, seeded_db):  # noqa: F811
    from app.services.formula_hub.chain_status import STAGES, chain_status

    pid = seeded_db
    await TrialBalanceService(db_session).full_recalc(pid, 2025)
    await db_session.commit()
    status = await chain_status(db_session, pid, 2025)
    stages = {s["stage"]: s for s in status["stages"]}
    assert list(stages) == list(STAGES)
    assert stages["four_table"]["count"] == 5
    assert stages["unadjusted"]["count"] >= 4 and stages["unadjusted"]["last_run"]["trigger"] == "recalc_unadjusted"
    assert all(s["available"] for s in status["stages"]), [s for s in status["stages"] if not s["available"]]
