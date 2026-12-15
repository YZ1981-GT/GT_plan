"""D1 隔离基准自洽（spec consol-note-d1-refresh-integrity 任务 1）。

全部走生产读取链（不替换 load_d1_cross_sources / find_wp_ids / _read_responses / load_tb_audited）：
SQLite 真表 → capture_d1_note_export_snapshot → 主表−分类表核对 + 试算表 / D1-1 / 资产负债表同期对照。
"""
from __future__ import annotations

from uuid import uuid4

from app.services import d1_note_export_confirmation as service
from app.services.d1_note_table_consistency import ATTRIBUTION_REASON
from app.services.formula_hub import linkage_d1
from app.services.formula_hub.d1_disclosure_extract import adjudication_totals
from tests._d1_baseline import (
    BASELINE_FACTS,
    PROTECTED_CELL,
    PROTECTED_VALUE,
    YEAR,
    d1_world,
    zero_confirmation_entry,
)


async def _snapshot(env):
    async with env.factory() as db:
        return await service.capture_d1_note_export_snapshot(db, project_id=env.pid, year=YEAR, entrypoint="baseline")


def _book(findings, comparison=None):
    return {f["period"]: f for f in findings if f.get("comparison") == comparison and f["metric"] == "账面价值"}


async def test_sample_detects_both_period_gaps_and_attributes_them(monkeypatch):
    async with d1_world(monkeypatch, "sample") as env:
        snap = await _snapshot(env)
    main = _book(snap.d1_findings)
    assert {p: f["difference"] for p, f in main.items()} == {"期末": "-2847711.97", "期初": "-762867.75"}
    assert all(f["reason"] == ATTRIBUTION_REASON for f in main.values())
    # 三组同期对照都一致（试算表 = 分类表、D1-1 = 主表、资产负债表 = 试算表），不产出
    assert not [f for f in snap.d1_findings if f.get("comparison")]


async def test_consistent_sample_has_no_findings(monkeypatch):
    async with d1_world(monkeypatch, "consistent") as env:
        snap = await _snapshot(env)
    assert snap.d1_applicable and snap.d1_findings == []


async def test_no_business_section_is_not_checked(monkeypatch):
    async with d1_world(monkeypatch, "no_business") as env:
        snap = await _snapshot(env)
    assert snap.d1_findings == []


async def test_zero_values_are_not_gaps_but_empty_d1_1_is_reported(monkeypatch):
    """全零：附注与试算表零值一致不报差额；D1-1 全零在审定表里与「还没填」无法区分，按缺数报（现状口径）。"""
    async with d1_world(monkeypatch, "zero") as env:
        snap = await _snapshot(env)
    assert not [f for f in snap.d1_findings if f["status"] == "difference"]
    unknown = [f for f in snap.d1_findings if f["status"] == "unknown"]
    assert {f["comparison"] for f in unknown} == {"d1_1_vs_main"}
    assert all("D1-1 审定表还没有数" in f["reason"] for f in unknown)


async def test_zero_confirmed_d1_1_takes_part_as_zero(monkeypatch):
    """D-2：编制人勾选「本期确认无业务」后，D1-1 全零是已确认值，与主表 0 一致，不再报「还没有数」。"""
    async with d1_world(monkeypatch, "zero", zero_confirmed=True) as env:
        snap = await _snapshot(env)
    assert snap.d1_applicable and snap.d1_findings == []


async def test_zero_confirmed_with_amounts_is_flagged_not_cleared(monkeypatch):
    """勾了无业务但审定表有金额：照常按金额比较（D1-1 = 主表不报差额），另出一条矛盾提示；标记不被清除。"""
    async with d1_world(monkeypatch, "sample", zero_confirmed=True) as env:
        snap = await _snapshot(env)
        entries = await env.entries()
    conflict = [f for f in snap.d1_findings if f.get("comparison") == "d1_1_zero_confirmed"]
    assert len(conflict) == 1 and conflict[0]["status"] == "unknown"
    assert "确认无业务" in conflict[0]["reason"] and "有金额" in conflict[0]["reason"]
    assert not [f for f in snap.d1_findings if f.get("comparison") == "d1_1_vs_main"]
    assert '"confirmed": true' in entries[service.D1_ZERO_CONFIRMED_ITEM]


async def test_zero_confirmation_change_invalidates_confirmation(monkeypatch):
    """改确认标记 ⇒ 摘要变、已发令牌失效（金额相同的有数项目也一样：标记本身进摘要）。"""
    import sqlalchemy as sa

    for variant in ("zero", "sample"):
        async with d1_world(monkeypatch, variant) as env:
            first = await _snapshot(env)
            user = uuid4()
            token = service.make_confirmation_token(first, user_id=user, year=YEAR, entrypoint="baseline")
            await env.seed_entries(zero_confirmation_entry(True))
            second = await _snapshot(env)
            async with env.factory() as db:
                await db.execute(sa.text("UPDATE checklist_responses SET remark = :r WHERE item_id = :i"),
                                 {"r": zero_confirmation_entry(False)[service.D1_ZERO_CONFIRMED_ITEM],
                                  "i": service.D1_ZERO_CONFIRMED_ITEM})
                await db.commit()
            third = await _snapshot(env)
        assert len({first.digest, second.digest}) == 2, variant
        assert third.digest == first.digest, variant  # 取消勾选 = 回到未确认
        assert not service.confirmation_matches(second, project_id=env.pid, user_id=user, year=YEAR,
                                                entrypoint="baseline", confirmation_token=token)


async def test_missing_tb_and_workpaper_are_unknown_not_zero(monkeypatch):
    async with d1_world(monkeypatch, "missing") as env:
        snap = await _snapshot(env)
    unknown = {(f["comparison"], f["period"]): f["reason"] for f in snap.d1_findings if f.get("comparison")}
    assert set(unknown) == {(c, p) for c in ("tb_vs_category", "d1_1_vs_main", "bs_vs_tb") for p in ("期末", "期初")}
    assert all("本年度试算表没有数据" in r for (c, _p), r in unknown.items() if c == "tb_vs_category")
    assert all("项目没有 D1 底稿" in r for (c, _p), r in unknown.items() if c == "d1_1_vs_main")
    assert all("报表未生成" in r for (c, _p), r in unknown.items() if c == "bs_vs_tb")
    # 证据不全不归因
    assert all("reason" not in f for f in _book(snap.d1_findings).values())


async def test_protected_cell_keeps_manual_value_after_upstream_change(monkeypatch):
    async with d1_world(monkeypatch, "sample", protected=True) as env:
        async with env.factory() as db:
            responses = await linkage_d1._read_responses(db, env.d1_wp_id)
        row, field = PROTECTED_CELL
        assert linkage_d1.resolve_cell(responses, row, field, 0.0, linkage_d1.read_adj_rows(responses)) == "S2"
        assert adjudication_totals(responses)["gross"]["bank"]["currentAje"] == PROTECTED_VALUE
        # 上游派生变为 500（D1-2 录了 AJE）⇒ S4：人工值仍保留
        upstream = dict(responses)
        cat = linkage_d1._json_array(responses, "D1-cat-rows")
        cat[0]["currentAje"] = 500
        import json

        upstream["D1-cat-rows"] = {**responses["D1-cat-rows"], "remark": json.dumps(cat, ensure_ascii=False)}
        assert linkage_d1.resolve_cell(upstream, row, field, 500.0, linkage_d1.read_adj_rows(upstream)) == "S4"
        assert adjudication_totals(upstream)["gross"]["bank"]["currentAje"] == PROTECTED_VALUE


async def test_tb_change_invalidates_confirmation_through_real_loaders(monkeypatch):
    async with d1_world(monkeypatch, "sample") as env:
        first = await _snapshot(env)
        user = uuid4()
        token = service.make_confirmation_token(first, user_id=user, year=YEAR, entrypoint="baseline")
        async with env.factory() as db:
            import sqlalchemy as sa

            from app.models.audit_platform_models import TrialBalance

            await db.execute(sa.update(TrialBalance).where(TrialBalance.standard_account_code == "1231-01")
                             .values(audited_amount=TrialBalance.audited_amount + 1))
            await db.commit()
        second = await _snapshot(env)
    assert second.digest != first.digest
    assert not service.confirmation_matches(second, project_id=env.pid, user_id=user, year=YEAR,
                                            entrypoint="baseline", confirmation_token=token)
    tb = [f for f in second.d1_findings if f.get("comparison") == "tb_vs_category" and f["period"] == "期末"]
    assert tb and tb[0]["difference"] == "-1.00"


def test_baseline_facts_declare_what_is_not_in_the_fixture():
    assert BASELINE_FACTS["year"] == 2025 and BASELINE_FACTS["tb_codes"] == ("1121", "1231-01")
    assert "调整审批状态（见 tests/test_trial_balance.py）" in BASELINE_FACTS["not_in_fixture"]
