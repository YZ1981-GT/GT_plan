"""D-3：D1-1 审定表有明细的票据种类，未审数跟随明细（spec consol-note-d1-refresh-integrity 待决策 D-3）。

用户 2026-12-15 拍板：有明细的种类（原值 = D1-2 有该种类的行；坏账 = D1-4 有归入该种类的非零明细行），未审数一律
取明细、不再接受人工覆盖；人工只能改审计调整 / 重分类调整两列，以及没有明细的种类。存量人工未审数改为跟随明细，
旧值留在行上 ``replacedManual``，关联结果 ``notices`` 中文提示一次，再关联不重复。

隔离世界 = ``tests._d1_baseline.d1_world("sample", protected=True)``（SQLite 真表），全程走 ``linkage_d1.link_d1``。
"""
from __future__ import annotations

import json
from typing import Any

import pytest
import sqlalchemy as sa

from app.core.config import settings
from app.services.formula_hub import d1_adjustment_bringin as bringin
from app.services.formula_hub import linkage_d1 as m
from app.services.formula_hub.d1_disclosure_extract import adjudication_totals
from tests._d1_baseline import PROTECTED_CELL, PROTECTED_VALUE, YEAR, d1_world

GROSS_BANK_END = 20209198.18  # D1-2 银承期末未审：131,550,200.96 − 111,341,002.78
MANUAL_GROSS = 12345.0        # 人工改过的原值期末未审（≠ 明细）
MANUAL_BD_COM = 1.0           # 人工改过的商承坏账期末未审（D1-4 有商承明细 ⇒ 跟随）
BD_COM_END = 67000.0          # D1-4 商承：单项 30,000 + 20,000 − 8,000；组合 20,000 + 10,000 − 5,000
BD_INDIVIDUAL = [{"rowId": "bd-ind-1", "label": "应收丙公司", "noteType": "商业承兑汇票", "priorUnadjusted": 30000,
                  "currentProvision": 20000, "currentWriteOff": 8000}]
BD_PORTFOLIO = [{"rowId": "bd-pf-1", "label": "商业承兑汇票组合", "noteType": "商业承兑汇票", "priorUnadjusted": 20000,
                 "currentProvision": 10000, "currentReversal": 5000}]


def _isolate(monkeypatch) -> None:
    async def no_groups(*_a, **_k):
        return []

    monkeypatch.setattr(bringin, "load_approved_groups", no_groups)
    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False, raising=False)


async def _set_remark(env, item: str, remark: str) -> None:
    async with env.factory() as db:
        hit = (await db.execute(sa.text("SELECT id FROM checklist_responses WHERE wp_id = :w AND item_id = :i"),
                                {"w": str(env.wp_id), "i": item})).first()
        assert hit, item
        await db.execute(sa.text("UPDATE checklist_responses SET remark = :r WHERE id = :id"), {"r": remark, "id": hit[0]})
        await db.commit()


async def _rows(env) -> dict[str, dict[str, Any]]:
    return {r["rowId"]: r for r in m.deserialize_rows((await env.entries())[m.ADJ_ROWS_KEY])}


async def _link(env) -> dict[str, Any]:
    async with env.factory() as db:
        result = await m.link_d1(db, env.pid, YEAR, env.wp_id)
        await db.commit()
    return result


@pytest.fixture
async def world(monkeypatch):
    """基准 sample（gross-bank 期末 AJE 人工 1,000、bd-bank 人工坏账）+ 商承 D1-4 明细 + 两格人工未审数。"""
    async with d1_world(monkeypatch, "sample", protected=True) as env:
        _isolate(monkeypatch)
        await env.seed_entries({"D1-bd-individual-rows": json.dumps(BD_INDIVIDUAL, ensure_ascii=False),
                                "D1-bd-portfolio-rows": json.dumps(BD_PORTFOLIO, ensure_ascii=False)})
        adj = m.deserialize_rows((await env.entries())[m.ADJ_ROWS_KEY])
        by_id = {r["rowId"]: r for r in adj}
        by_id["gross-bank"]["current-unadj"] = MANUAL_GROSS
        adj.append({"rowId": "bd-commercial", "label": "商业承兑汇票", "source": "manual", "current-unadj": MANUAL_BD_COM})
        raw = json.loads(m.serialize_rows(adj, {}))
        raw[0]["derivedSnapshot"] = {PROTECTED_CELL[1]: 0}  # manual 行的快照 serialize 不写；保留基准原样
        await _set_remark(env, m.ADJ_ROWS_KEY, json.dumps(raw, ensure_ascii=False))
        yield env


async def test_detail_slugs_follow_code_judgement(world):
    """有明细判定：原值看 D1-2 是否有该种类的行；坏账看 D1-4 是否有归入该种类的非零行（银承固定行全 0 小计不算）。"""
    async with world.factory() as db:
        responses = await m._read_responses(db, world.wp_id)
    slugs = m.detail_slugs(responses)
    assert slugs == {"gross": {"bank"}, "bd": {"commercial"}}
    assert "bank" in m.read_bad_debt_by_note_type(responses)  # 派生里有银承（全 0）但不算有明细
    # 关联前读取就已按明细显示（页面 / 附注推送 / 披露表同一入口）
    t = adjudication_totals(responses)
    assert t["gross"]["bank"]["currentUnadjusted"] == pytest.approx(GROSS_BANK_END)
    assert t["provision"]["commercial"]["currentUnadjusted"] == pytest.approx(BD_COM_END)
    assert t["provision"]["bank"]["currentUnadjusted"] == 4010000  # 银承坏账没有明细：人工值照用


async def test_manual_unadj_replaced_kept_and_noticed_once(world):
    first = await _link(world)
    rows = await _rows(world)
    bank, com, bd_bank = rows["gross-bank"], rows["bd-commercial"], rows["bd-bank"]
    # 有明细的种类：未审数跟随明细，旧人工值保留在行上
    assert bank["current-unadj"] == pytest.approx(GROSS_BANK_END)
    assert bank[m.REPLACED_KEY] == {"current-unadj": MANUAL_GROSS}
    assert com["current-unadj"] == pytest.approx(BD_COM_END)
    assert com[m.REPLACED_KEY] == {"current-unadj": MANUAL_BD_COM}
    # 调整列人工值保留（基准保护格 = 原值银承期末 AJE）
    row, field = PROTECTED_CELL
    assert rows[row][field] == PROTECTED_VALUE
    # 没有明细的种类（银承坏账，D1-4 没有银承行）：人工值保留，不记旧值
    assert (bd_bank["prior-unadj"], bd_bank["current-unadj"]) == (3800000, 4010000)
    assert m.REPLACED_KEY not in bd_bank
    # 运行记录：每格一句中文提示
    assert first["status"] == "linked"
    assert first["notices"] == [
        "D1-1 审定表原值·银行承兑汇票·期末未审：原人工值 12,345.00 已改为跟随 D1-2 明细 20,209,198.18"
        "（原值保留在审定表行上，可在 D1-1 查看）",
        "D1-1 审定表坏账准备·商业承兑汇票·期末未审：原人工值 1.00 已改为跟随 D1-4 明细 67,000.00"
        "（原值保留在审定表行上，可在 D1-1 查看）",
    ]
    # 再关联：不再改写、不重复提示，旧值仍在
    second = await _link(world)
    assert second["status"] == "unchanged" and "notices" not in second
    again = await _rows(world)
    assert again["gross-bank"][m.REPLACED_KEY] == {"current-unadj": MANUAL_GROSS}
    assert again["bd-commercial"][m.REPLACED_KEY] == {"current-unadj": MANUAL_BD_COM}


async def test_reentered_manual_value_is_replaced_and_noticed_again(world):
    """跟随后又被写入人工未审数（如 OO 回写 / 导入）⇒ 下次关联再替换、旧值更新为最近一次、再提示一次。"""
    await _link(world)
    adj = json.loads((await world.entries())[m.ADJ_ROWS_KEY])
    for r in adj:
        if r["rowId"] == "gross-bank":
            r["current-unadj"] = 777.0
    await _set_remark(world, m.ADJ_ROWS_KEY, json.dumps(adj, ensure_ascii=False))
    result = await _link(world)
    assert len(result["notices"]) == 1 and "原人工值 777.00" in result["notices"][0]
    assert (await _rows(world))["gross-bank"][m.REPLACED_KEY] == {"current-unadj": 777.0}


def test_replaced_manual_round_trips_and_drops_bad_values():
    raw = json.dumps([{"rowId": "gross-bank", "label": "x", "source": "manual", "current-unadj": 5,
                       m.REPLACED_KEY: {"current-unadj": 9, "bad": "x", "none": None}}])
    rows = m.deserialize_rows(raw)
    assert rows[0][m.REPLACED_KEY] == {"current-unadj": 9}
    assert json.loads(m.serialize_rows(rows, {}))[0][m.REPLACED_KEY] == {"current-unadj": 9}


# ── D-3 收尾：D1-2 金额全 0 的骨架行不算有明细（2026-12-15） ─────────────────────────────
#
# 实证：D1-2 页面任一格编辑都会把三个固定行（含全 0 骨架）整表落库、新增行先落一条全 0 行；种子 / OO 回写也按
# 三个固定行写。按「有行」算 ⇒ 只填审定表的项目人工未审数被改成 0。改为「该种类有任一非零录入金额才算」，
# 全 0 + 审定表人工未审数非零 ⇒ 勾稽 d1.gross_vs_d1_2 判不一致并逐种类写明，不静默。

ZERO_BANK = {"rowId": "fixed-bank", "category": "银行承兑汇票", "isFixed": True, "priorUnadjusted": 0, "priorAje": 0,
             "priorRje": 0, "currentIncrease": 0, "currentDecrease": 0, "currentAje": 0, "currentRje": 0}
SKELETON_MANUAL = 12345.0


@pytest.fixture
async def skeleton_world(monkeypatch):
    """D1-2 银承只有全 0 行（另有全 0 商承 / 财务公司骨架），审定表银承人工未审数期初、期末各 12,345。"""
    async with d1_world(monkeypatch, "sample") as env:
        _isolate(monkeypatch)
        cat = [ZERO_BANK, {**ZERO_BANK, "rowId": "fixed-finance", "category": "财务公司承兑汇票"},
               {**ZERO_BANK, "rowId": "fixed-commercial", "category": "商业承兑汇票"}]
        await _set_remark(env, m.CAT_ROWS_KEY, json.dumps(cat, ensure_ascii=False))
        adj = json.loads((await env.entries())[m.ADJ_ROWS_KEY])
        for r in adj:
            if r["rowId"] == "gross-bank":
                r.update({"source": "manual", "prior-unadj": SKELETON_MANUAL, "current-unadj": SKELETON_MANUAL})
                r.pop("derivedSnapshot", None)
        await _set_remark(env, m.ADJ_ROWS_KEY, json.dumps(adj, ensure_ascii=False))
        yield env


def test_gross_detail_slugs_need_nonzero_amount():
    cat = [ZERO_BANK, {**ZERO_BANK, "rowId": "", "category": "银行承兑", "currentAje": 3},
           {**ZERO_BANK, "rowId": "fixed-commercial", "category": "商业承兑汇票"}]
    responses = {m.CAT_ROWS_KEY: {"remark": json.dumps(cat, ensure_ascii=False)}}
    assert m.gross_detail_slugs(responses) == {"bank"}  # 银承两行任一非零即算；商承只有全 0 行不算
    assert set(m.read_category_amounts(responses)) == {"bank", "commercial"}  # 派生值仍有（全 0）
    only_zero = {m.CAT_ROWS_KEY: {"remark": json.dumps([ZERO_BANK])}}
    assert m.detail_slugs(only_zero)["gross"] == set()


async def test_zero_skeleton_keeps_manual_unadj_and_flags_check(skeleton_world):
    from app.services.formula_hub import d1_disclosure_extract as dx

    result = await _link(skeleton_world)
    bank = (await _rows(skeleton_world))["gross-bank"]
    # 人工未审数保留、不记旧值、不出替换提示
    assert (bank["prior-unadj"], bank["current-unadj"]) == (SKELETON_MANUAL, SKELETON_MANUAL)
    assert m.REPLACED_KEY not in bank
    assert "notices" not in result
    entries = await skeleton_world.entries()
    responses = {k: {"remark": v, "conclusion": None} for k, v in entries.items()}
    assert dx.skeleton_manual_conflicts(responses) == [
        {"slug": "bank", "label": "银行承兑汇票", "prior": SKELETON_MANUAL, "current": SKELETON_MANUAL}]
    check = next(c for c in dx.subject_checks(entries, None) if c["check_id"] == dx.CHECK_GROSS_VS_D1_2)
    assert check["ok"] is False and check["diff"] == SKELETON_MANUAL
    assert check["message"] == (
        "审定表原值小计期末未审 12,345.00 与 D1-2 合计期末未审 0.00 不一致（银行承兑汇票在 D1-2 只有金额全为 0 的行，"
        "审定表未审数期初 12,345.00、期末 12,345.00未跟随明细，请在 D1-2 补录该种类金额或核对审定表）")


def test_gross_vs_d1_2_flags_skeleton_even_when_totals_match():
    """合计碰巧相等（只有期初人工值）也判不一致：期末差额为 0，但银承在 D1-2 只有全 0 行、审定表期初却有数。"""
    from app.services.formula_hub import d1_disclosure_extract as dx

    adj = [{"rowId": "gross-bank", "label": "银行承兑汇票", "source": "manual", "prior-unadj": 50}]
    entries = {m.CAT_ROWS_KEY: json.dumps([ZERO_BANK]), m.ADJ_ROWS_KEY: json.dumps(adj)}
    check = next(c for c in dx.subject_checks(entries, None) if c["check_id"] == dx.CHECK_GROSS_VS_D1_2)
    assert check["ok"] is False and check["diff"] == 0
    assert "期初 50.00、期末 0.00未跟随明细" in check["message"]
    # 审定表该种类也是 0 ⇒ 一致、不带说明
    ok = next(c for c in dx.subject_checks({m.CAT_ROWS_KEY: json.dumps([ZERO_BANK])}, None)
              if c["check_id"] == dx.CHECK_GROSS_VS_D1_2)
    assert ok["ok"] is True and "未跟随明细" not in ok["message"]
