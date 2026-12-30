"""C 类裁剪按项目数据给建议（spec trim-refresh-sampling-defect-closure R4 / T6）。"""
from __future__ import annotations

import pytest

from app.services import c_class_trim_hints as hints_mod
from app.services.c_class_trim_hints import TrimHints, build_hints
from app.services.trim_subject_scope import STATE_NO_DATA, STATE_UNKNOWN, STATE_WITH_DATA, SubjectEvidence, TbRow


def _ev(**states: str) -> dict[str, SubjectEvidence]:
    return {code: SubjectEvidence(code, state, "", "four_table") for code, state in states.items()}


def _tb(*rows: tuple[str, str, float, float]) -> list[TbRow]:
    return [TbRow(code, name, closing, opening) for code, name, closing, opening in rows]


def test_short_term_loan_keeps_credit_report_and_l1_specials():
    h = build_hints(_ev(L1=STATE_WITH_DATA, L3=STATE_NO_DATA, L4=STATE_UNKNOWN), [], None)
    assert set(h.keep) == {"E1-18", "E1-19", "L1-5", "L1-6"}
    assert "短期借款" in h.keep["E1-18"] and "利息测算" in h.keep["L1-5"]


def test_all_loans_listed_in_credit_report_reason():
    h = build_hints(_ev(L1=STATE_WITH_DATA, L3=STATE_WITH_DATA, L4=STATE_WITH_DATA), [], None)
    assert {"L3-5", "L3-6", "L3-7", "L4-5", "L4-6", "L4-8"} <= set(h.keep)
    assert "短期借款、长期借款、应付债券" in h.keep["E1-19"]


INVENTORY = (("1406", "库存商品", 800.0, 700.0), ("1407", "发出商品", 200.0, 0.0),
             ("1416", "存货跌价准备", 50.0, 40.0), ("1408", "商品进销差价", 30.0, 0.0))


def test_inventory_at_materiality_keeps_valuation_tests():
    h = build_hints(_ev(F2=STATE_WITH_DATA), _tb(*INVENTORY), 1000.0)
    assert set(h.keep) == {"F2-38", "F2-39", "F2-40"}
    # 存货 = 库存商品 + 发出商品（不含跌价准备、进销差价）
    assert "存货期末 1,000.00 元" in h.keep["F2-38"]
    assert h.notes == []


def test_inventory_below_materiality_no_hint():
    h = build_hints(_ev(F2=STATE_WITH_DATA), _tb(*INVENTORY), 1000.01)
    assert h.keep == {} and h.notes == []


def test_inventory_without_materiality_only_notes():
    h = build_hints(_ev(F2=STATE_WITH_DATA), _tb(*INVENTORY), None)
    assert h.keep == {}
    assert len(h.notes) == 1 and "未录入整体重要性" in h.notes[0] and "1,000.00" in h.notes[0]


def test_no_inventory_balance_no_note():
    h = build_hints({}, _tb(("1416", "存货跌价准备", 50.0, 40.0), ("1406", "库存商品", 0.0, 0.0)), None)
    assert h.keep == {} and h.notes == []


def test_production_tables_need_production_accounts():
    tb = _tb(*INVENTORY, ("5001", "生产成本", 10.0, 0.0))
    h = build_hints(_ev(F2=STATE_WITH_DATA), tb, 100.0)
    assert {"F2-41", "F2-42", "F2-43", "F2-44"} <= set(h.keep) and "生产成本" in h.keep["F2-41"]
    assert not {"F2-41"} & set(build_hints(_ev(F2=STATE_WITH_DATA), _tb(*INVENTORY), 100.0).keep)


def test_inventory_children_not_double_counted():
    tb = _tb(("1406", "库存商品", 500.0, 0.0), ("140601", "库存商品", 300.0, 0.0), ("140602", "库存商品", 200.0, 0.0))
    h = build_hints(_ev(F2=STATE_WITH_DATA), tb, 500.0)
    assert "存货期末 500.00 元" in h.keep["F2-38"]
    assert build_hints(_ev(F2=STATE_WITH_DATA), tb, 500.01).keep == {}


def test_provision_keeps_k5_specials():
    assert set(build_hints(_ev(K5=STATE_WITH_DATA), [], None).keep) == {"K5-4", "K5-5"}
    assert build_hints(_ev(K5=STATE_NO_DATA), [], None).keep == {}


def test_impairment_by_account_name():
    tb = _tb(("1512", "长期股权投资减值准备", 4790.0, 2840.0), ("1603", "固定资产减值准备", 0.0, 0.0),
             ("1703-01", "无形资产减值准备-软件", 0.0, 12.0))
    h = build_hints({}, tb, None)
    assert set(h.keep) == {"G7-17", "I1-12"}
    assert "期初 2,840.00 元、期末 4,790.00 元" in h.keep["G7-17"]


def test_all_zero_only_for_decided_accounts():
    h = build_hints(_ev(D5=STATE_NO_DATA, D2=STATE_WITH_DATA, D7=STATE_UNKNOWN), [], None)
    assert h.all_zero == {"D5": True, "D2": False}


# ── plan_view 接线 ────────────────────────────────────────────────────────────

from tests.c_class_trim.test_service import world  # noqa: E402,F401 — 复用同一测试世界


@pytest.fixture
def fake_hints(monkeypatch):
    holder: dict[str, TrimHints | None] = {"value": None}

    async def fake(db, project_id):
        return holder["value"]

    monkeypatch.setattr(hints_mod, "load_trim_hints", fake)
    return holder


async def _plan(w):
    from app.services import c_class_trim_service as svc

    async with w["factory"]() as s:
        return await svc.plan_view(s, w["pid"])


def _sheets(plan) -> dict[str, dict]:
    return {s["key"]: s for c in plan["cycles"] for a in c["accounts"] for s in a["sheets"]}


@pytest.mark.asyncio
async def test_plan_view_applies_keep_hints(world, fake_hints):  # noqa: F811
    from app.services.c_class_trim_profile import load_profile

    locked = next(k for k, item in load_profile().items.items() if item.locked and item.kind == "sheet")
    fake_hints["value"] = TrimHints(keep={"L1-5": "短期借款有余额", locked: "不该生效"},
                                    all_zero={"D5": True, "D2": False}, notes=["未录入整体重要性"])
    plan = await _plan(world)
    sheets = _sheets(plan)
    assert sheets["L1-5"]["keep_hint"] == "短期借款有余额" and sheets["L1-5"]["default_trim"] is False
    assert sheets["L1-6"]["keep_hint"] is None and sheets["L1-6"]["default_trim"] is True
    assert sheets[locked]["keep_hint"] is None
    accounts = {a["code"]: a for c in plan["cycles"] for a in c["accounts"]}
    assert accounts["D5"]["all_zero"] is True and accounts["D2"]["all_zero"] is False
    assert accounts["E1"]["all_zero"] is None
    assert plan["hints"] == {"available": True, "notes": ["未录入整体重要性"]}


@pytest.mark.asyncio
async def test_plan_view_without_hints_keeps_profile_defaults(world, fake_hints):  # noqa: F811
    plan = await _plan(world)
    assert plan["hints"] == {"available": False, "notes": []}
    assert _sheets(plan)["L1-5"]["default_trim"] is True and _sheets(plan)["L1-5"]["keep_hint"] is None


@pytest.mark.asyncio
async def test_load_trim_hints_failure_returns_none(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(hints_mod, "_project_year", boom)
    assert await hints_mod.load_trim_hints(object(), "p") is None


@pytest.mark.asyncio
async def test_load_trim_hints_reads_trial_balance(world):  # noqa: F811
    """不打桩：试算表有短期借款余额、库存商品达到重要性、长期股权投资减值准备 ⇒ 对应建议。"""
    from decimal import Decimal

    from app.models.audit_platform_models import AccountCategory, Materiality, TrialBalance

    rows = [("2001", "短期借款", AccountCategory.liability, "500"), ("1406", "库存商品", AccountCategory.asset, "900"),
            ("1512", "长期股权投资减值准备", AccountCategory.asset, "30")]
    async with world["factory"]() as s:
        for code, name, cat, amount in rows:
            s.add(TrialBalance(project_id=world["pid"], year=2025, company_code="001", standard_account_code=code,
                               account_name=name, account_category=cat, unadjusted_amount=Decimal(amount),
                               audited_amount=Decimal(amount), opening_balance=Decimal("0")))
        s.add(Materiality(project_id=world["pid"], year=2025, benchmark_type="revenue",
                          benchmark_amount=Decimal("10000"), overall_percentage=Decimal("5"),
                          overall_materiality=Decimal("800"), performance_ratio=Decimal("50"),
                          performance_materiality=Decimal("400"), trivial_ratio=Decimal("5"),
                          trivial_threshold=Decimal("40")))
        await s.commit()
    async with world["factory"]() as s:
        h = await hints_mod.load_trim_hints(s, world["pid"])
    assert h is not None
    assert {"E1-18", "E1-19", "L1-5", "L1-6", "F2-38", "F2-39", "F2-40", "G7-17"} <= set(h.keep)
    assert "达到整体重要性 800.00 元" in h.keep["F2-38"]
    assert h.all_zero.get("L1") is False and h.all_zero.get("L3") is True
