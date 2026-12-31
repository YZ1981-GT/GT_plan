"""K1-2 没填坏账准备时，K1-1 坏账准备未审数按试算表 1231-03 列示（spec trim-review-residual-fixes R2）。

真库：7 个有 K1 的项目，K1-2 明细从辅助余额导入、每户坏账准备都是占位 0，统一刷新把 0 推进 K1-1（状态 auto、
推送值 0），6 个项目试算表 1231-03 有数（华氏 256,991.24、医疗器械 6,175,325.43 …）。
"""
from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa

from app.services.formula_push.bindings import k1 as k1_mod
from app.services.formula_push.bindings.k1 import K1Sources, _baddebt_values, _detail_rows
from app.services.formula_push.sources import FormulaSources, TbAuditedSnapshot
from tests._formula_push_env import Env, make_env

PROVISION = 256991.24


def _rows(*provisions: float) -> str:
    return json.dumps([
        {"id": f"d{i}", "endBalance": 1000 * (i + 1), "badDebtProvision": p, "stage": 1}
        for i, p in enumerate(provisions)
    ])


# ─── 纯函数 ──────────────────────────────────────────────────────────────────


def test_no_detail_provision_lists_trial_balance_unadjusted_in_aging_portfolio() -> None:
    agg = _detail_rows({"K1-2-detail-rows": _rows(0, 0, 0)})
    values, warning = _baddebt_values(agg, PROVISION)
    assert values == (0.0, PROVISION, 0.0, 0.0)
    assert "1231-03" in warning and "256,991.24" in warning


def test_any_detail_provision_keeps_the_detail_sum() -> None:
    agg = _detail_rows({"K1-2-detail-rows": _rows(0, 12.5, 0)})
    assert _baddebt_values(agg, PROVISION) == ((0.0, 12.5, 0.0, 0.0), None)


@pytest.mark.parametrize("unadjusted", [None, 0.0])
def test_no_trial_balance_provision_keeps_the_detail_sum(unadjusted) -> None:
    agg = _detail_rows({"K1-2-detail-rows": _rows(0, 0)})
    assert _baddebt_values(agg, unadjusted) == ((0.0, 0.0, 0.0, 0.0), None)


# ─── 推送引擎（SQLite 内存库，真实规则）──────────────────────────────────────


@pytest_asyncio.fixture
async def env(monkeypatch):
    async with make_env(monkeypatch) as e:
        k1_idx, k1_wp = uuid.uuid4(), uuid.uuid4()
        async with e.factory() as db:
            await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'K1')"),
                             {"i": str(k1_idx), "p": str(e.pid)})
            await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                             {"w": str(k1_wp), "p": str(e.pid), "i": str(k1_idx)})
            await db.commit()
        e.k1_wp_id = k1_wp
        tb = TbAuditedSnapshot(tb_data={
            "1221": {"期末余额": Decimal("6000"), "年初余额": Decimal("0"), "本期发生额": Decimal("6000")},
            "1231-03": {"期末余额": Decimal(str(PROVISION)), "年初余额": Decimal("0"),
                        "本期发生额": Decimal(str(PROVISION))},
        }, available=True, company_codes=("001",))
        e.provision_unadjusted = PROVISION

        async def fake_load(db, project_id, year, wp_id):
            return K1Sources(formula=FormulaSources(tb=tb), provision_unadjusted=e.provision_unadjusted)

        # 替换模块级取数函数（不替换 K1Binding.load_sources）：真实 load_sources 会把未审数缓存给告警用
        monkeypatch.setattr(k1_mod, "load_k1_sources", fake_load)
        yield e


async def _seed(env: Env, entries: dict[str, str]) -> None:
    async with env.factory() as db:
        for item, remark in entries.items():
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :t)"
            ), {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.k1_wp_id), "i": item, "r": remark,
                "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()


async def _entries(env: Env) -> dict[str, str]:
    async with env.factory() as db:
        rows = (await db.execute(sa.text("SELECT item_id, remark FROM checklist_responses WHERE wp_id = :w"),
                                 {"w": str(env.k1_wp_id)})).all()
    return {r[0]: r[1] for r in rows}


async def _push(env: Env):
    return await env.push(trigger="WORKPAPER_SAVED", wp_id=env.k1_wp_id, codes={"K1"})


@pytest.mark.asyncio
async def test_placeholder_zero_provision_is_replaced_by_trial_balance_and_warned(env):
    # 状态照真库：上一轮已把 0 推进 K1-1（当前值 = 上次推送值 0 ⇒ 本轮照常改写）
    await _seed(env, {"K1-2-detail-rows": _rows(0, 0, 0)})
    env.provision_unadjusted = None
    await _push(env)
    assert (await _entries(env))["K1-1-baddebt-r1-unadj"] == "0", "对照：试算表没有坏账准备时照旧按明细"

    env.provision_unadjusted = PROVISION
    result = await _push(env)
    saved = await _entries(env)
    assert saved["K1-1-baddebt-r1-unadj"] == "256991.24"
    assert [saved[f"K1-1-baddebt-r{i}-unadj"] for i in (0, 2, 3)] == ["0", "0", "0"]
    assert saved["K1-1-audited-baddebt"] == "256991.24"
    assert saved["K1-1-receivable-r1-unadj"] == "6000", "原值照旧按明细汇总"
    assert any("K1-2 明细没填坏账准备" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_filled_detail_provision_wins_over_trial_balance(env):
    await _seed(env, {"K1-2-detail-rows": _rows(10, 20, 0)})
    result = await _push(env)
    saved = await _entries(env)
    assert saved["K1-1-baddebt-r1-unadj"] == "30"
    assert not any("K1-2 明细没填坏账准备" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_manual_provision_is_kept(env):
    """审计员手填过（来源不明的非空值）照 editable 三态保留待确认，不被试算表覆盖。"""
    await _seed(env, {"K1-2-detail-rows": _rows(0, 0), "K1-1-baddebt-r1-unadj": "500"})
    result = await _push(env)
    assert (await _entries(env))["K1-1-baddebt-r1-unadj"] == "500"
    actions = {i.addr_id.rsplit("/", 1)[-1]: i.action for i in result.items if i.rule_id.startswith("K1.detail_combo.")}
    assert actions["K1-1-baddebt-r1-unadj"] == "keep_pending"
