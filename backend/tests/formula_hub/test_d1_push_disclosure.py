"""D1 公式推送：附注主表读审定表、披露表子表从 D1 底稿取数（spec formula-hub-data-chain-closure R5/R6）。

复用 ``test_formula_push_batch_e_note`` 的 SQLite 真 ORM 环境（国企 / 上市 D1 底稿 + mock 取数）。
"""
from __future__ import annotations

import json as _json
import uuid

import pytest
import sqlalchemy as sa

from app.services.formula_push.bindings.tier_a import _d1_note_rows_from_entries
from tests._formula_push_env import base_entries
from tests.test_formula_push_batch_e_note import (  # noqa: F401  夹具按名注入
    NOTE_COLS_SOE,
    _d1_cat_rows_json,
    _make_cat_row,
    _seed_d1_entries,
    env_soe,
)


def test_d1_note_rows_follow_adjudication_override():
    """审定表上人工录入的 AJE（逐格四态 S2）进附注主表 —— 原先只读 D1-2 明细，这笔调整丢失。"""
    entries = {
        "D1-cat-rows": _d1_cat_rows_json([
            _make_cat_row("fixed-bank", "银行承兑汇票", prior_unadj=1000, cur_increase=500),
        ]),
        "D1-adj-rows": _json.dumps([{
            "rowId": "gross-bank", "label": "银行承兑汇票", "source": "tb",
            "prior-unadj": 1000, "prior-aje": 0, "prior-rje": 0,
            "current-unadj": 1500, "current-aje": 80, "current-rje": 0,
            "derivedSnapshot": {"prior-unadj": 1000, "prior-aje": 0, "prior-rje": 0,
                                "current-unadj": 1500, "current-aje": 0, "current-rje": 0},
        }]),
    }
    rows = _d1_note_rows_from_entries(entries)
    assert rows[0]["end_balance"] == 1580.0


def test_d1_note_rows_unclassified_bad_debt_keeps_total_tied_to_d14():
    """D1-4 明细行判不出票据种类（D1-2 有两种票据有余额）：逐种类坏账 / 账面价值不写、给出原因；合计行写 D1-4 合计，
    账面价值合计 = 余额合计 − D1-4 坏账（与报表一致）。原先逐种类写 0、合计坏账 0，账面价值比报表多出整笔坏账（重药安徽实测）。"""
    entries = {
        "D1-cat-rows": _d1_cat_rows_json([
            _make_cat_row("fixed-bank", "银行承兑汇票", prior_unadj=1000.1, cur_increase=500),
            _make_cat_row("fixed-commercial", "商业承兑汇票", prior_unadj=0.1, cur_increase=0.2),
        ]),
        "D1-bd-portfolio-rows": _json.dumps([{"rowId": "fixed-portfolio", "label": "按组合计提", "priorUnadjusted": 30,
                                              "currentProvision": 20}]),
    }
    rows = _d1_note_rows_from_entries(entries)
    by_label = {r["note_label"]: r for r in rows}
    bank = by_label["银行承兑汇票"]
    assert bank["end_balance"] == 1500.1 and bank["end_balance_resolved"] is True
    assert bank["end_provision_resolved"] is False and "未计入按票据种类小计" in bank["end_provision_reason"]
    assert bank["end_book_value_resolved"] is False
    assert by_label["商业承兑汇票"]["end_balance"] == 0.3  # 按分取整（原先写进 0.30000000000000004 这类浮点尾数）
    total = by_label["合计"]
    assert total["match_total"] is True
    assert (total["end_balance"], total["end_provision"], total["end_book_value"]) == (1500.4, 50.0, 1450.4)
    assert (total["prior_balance"], total["prior_provision"], total["prior_book_value"]) == (1000.2, 30.0, 970.2)
    # 选了票据种类后对得上 ⇒ 逐种类照常写、不出合计行
    entries["D1-bd-portfolio-rows"] = _json.dumps([{"rowId": "fixed-portfolio", "label": "按组合计提", "noteType": "银行承兑汇票",
                                                    "priorUnadjusted": 30, "currentProvision": 20}])
    rows = _d1_note_rows_from_entries(entries)
    assert "合计" not in {r["note_label"] for r in rows}
    bank = next(r for r in rows if r["note_label"] == "银行承兑汇票")
    assert (bank["end_provision"], bank["end_book_value"], bank["end_provision_resolved"]) == (50.0, 1450.1, True)


def test_d1_note_rows_fall_back_to_disclosure_summary():
    """审定表没有数 → 取披露表手工 / 导入的主表（按项目附注模板那一版）。"""
    entries = {"D1-disc-listed-top-summary-rows": _json.dumps([
        {"rowId": "cat-bank", "category": "银行承兑汇票", "endBalance": 10, "endProvision": 1, "endBookValue": 9,
         "priorBalance": 0, "priorProvision": 0, "priorBookValue": 0},
    ])}
    assert _d1_note_rows_from_entries(entries, "soe") == []
    rows = _d1_note_rows_from_entries(entries, "listed")
    assert [(r["note_label"], r["end_balance"], r["end_book_value"]) for r in rows] == [("银行承兑汇票", 10.0, 9.0)]


# ── D1 披露表子表从 D1 底稿取数（spec formula-hub-data-chain-closure R6） ─────────


async def _d1_items(env) -> dict[str, str]:
    async with env.factory() as db:
        rows = (await db.execute(sa.text(
            "SELECT item_id, remark FROM checklist_responses WHERE wp_id = :w AND item_id LIKE 'D1-disc-%'"
        ), {"w": str(env.d1_wp_id)})).all()
    return {r[0]: r[1] for r in rows}


_D1_PLEDGE = _json.dumps([
    {"id": "p1", "noteType": "银行承兑汇票", "pledgeAmount": 300},
    {"id": "p2", "noteType": "商业承兑汇票", "pledgeAmount": 40},
], ensure_ascii=False)


@pytest.mark.asyncio
async def test_d1_disclosure_subtable_pushed_then_manual_kept(env_soe):  # noqa: F811  夹具按参数名注入
    """国企项目：D1-12 有质押行 ⇒ 推送写国企版披露表「期末已质押」；不写上市版；用户改过后不再覆盖。"""
    await env_soe.seed_entries(base_entries())
    await _seed_d1_entries(env_soe, cat_rows=[_make_cat_row("fixed-bank", "银行承兑汇票", prior_unadj=1000)], bd_rows=[])
    async with env_soe.factory() as db:
        await db.execute(sa.text(
            "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
            "VALUES (:id, :p, :w, 'D1-pledge-rows', :r, :t)"
        ), {"id": str(uuid.uuid4()), "p": str(env_soe.pid), "w": str(env_soe.d1_wp_id), "r": _D1_PLEDGE,
            "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()

    result = await env_soe.push(codes=["D1"])
    items = await _d1_items(env_soe)
    pledged = _json.loads(items["D1-disc-soe-pledged-rows"])
    assert [(r["category"], r["pledgedAmount"]) for r in pledged] == [("银行承兑票据", 300), ("商业承兑票据", 40)]
    assert not any(k.startswith("D1-disc-listed-") for k in items), "国企项目不写上市版披露表"
    # 来源底稿没数据的子表不写（宁缺勿造），跳过原因可见
    assert "D1-disc-soe-endorsed-rows" not in items
    by_rule = {i.rule_id: i for i in result.items}
    assert by_rule["D1.disc.soe.pledged"].action == "write"
    assert by_rule["D1.disc.soe.endorsed"].action == "skipped" and "D1-8" in by_rule["D1.disc.soe.endorsed"].reason
    assert "上市" in by_rule["D1.disc.listed.pledged"].reason

    # 用户在披露表改了这张表 ⇒ 下次推送保留人工值（manual）
    manual = _json.dumps([{**pledged[0], "pledgedAmount": 999}, pledged[1]], ensure_ascii=False)
    async with env_soe.factory() as db:
        await db.execute(sa.text(
            "UPDATE checklist_responses SET remark = :r WHERE wp_id = :w AND item_id = 'D1-disc-soe-pledged-rows'"
        ), {"r": manual, "w": str(env_soe.d1_wp_id)})
        await db.commit()
    again = await env_soe.push(codes=["D1"])
    assert (await _d1_items(env_soe))["D1-disc-soe-pledged-rows"] == manual
    item = next(i for i in again.items if i.rule_id == "D1.disc.soe.pledged")
    assert (item.action, item.state) == ("keep_manual", "manual")


@pytest.mark.asyncio
async def test_d1_disclosure_subtable_rewrites_when_source_changes(env_soe):  # noqa: F811  夹具按参数名注入
    """没被人改过的子表跟随来源底稿；语义相同（键序不同）不算改动、不重写。"""
    await env_soe.seed_entries(base_entries())
    await _seed_d1_entries(env_soe, cat_rows=[_make_cat_row("fixed-bank", "银行承兑汇票", prior_unadj=1000)], bd_rows=[])
    async with env_soe.factory() as db:
        await db.execute(sa.text(
            "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
            "VALUES (:id, :p, :w, 'D1-pledge-rows', :r, :t)"
        ), {"id": str(uuid.uuid4()), "p": str(env_soe.pid), "w": str(env_soe.d1_wp_id), "r": _D1_PLEDGE,
            "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()
    await env_soe.push(codes=["D1"])
    second = await env_soe.push(codes=["D1"])
    assert next(i for i in second.items if i.rule_id == "D1.disc.soe.pledged").action == "unchanged"

    async with env_soe.factory() as db:
        await db.execute(sa.text(
            "UPDATE checklist_responses SET remark = :r WHERE wp_id = :w AND item_id = 'D1-pledge-rows'"
        ), {"r": _json.dumps([{"id": "p1", "noteType": "银行承兑汇票", "pledgeAmount": 500}], ensure_ascii=False),
            "w": str(env_soe.d1_wp_id)})
        await db.commit()
    third = await env_soe.push(codes=["D1"])
    assert next(i for i in third.items if i.rule_id == "D1.disc.soe.pledged").action == "write"
    pledged = _json.loads((await _d1_items(env_soe))["D1-disc-soe-pledged-rows"])
    assert [r["pledgedAmount"] for r in pledged] == [500, 0]


@pytest.mark.asyncio
async def test_d1_note_main_inserts_dynamic_category_row(env_soe):  # noqa: F811  夹具按参数名注入
    """D1-2 有模板外的票据种类（信用证）⇒ 附注主表补这一行（在合计前），合计含它；原先跳过且合计漏数。"""
    await env_soe.seed_entries(base_entries())
    await _seed_d1_entries(env_soe, cat_rows=[
        _make_cat_row("fixed-bank", "银行承兑汇票", prior_unadj=100, cur_increase=20),
        _make_cat_row("dynamic-tb-1", "信用证", prior_unadj=55),
    ], bd_rows=[])
    await env_soe.add_note("八、4", {
        "_source": "workpaper",
        "_sub_table_columns": {"应收票据分类": NOTE_COLS_SOE},
        "sub_table_data": {"应收票据分类": [
            {"label": "银行承兑汇票", "end_balance": 0, "end_provision": 0, "end_book_value": 0,
             "prior_balance": 0, "prior_provision": 0, "prior_book_value": 0},
            {"label": "合计", "is_total": True, "end_balance": 0, "end_provision": 0, "end_book_value": 0,
             "prior_balance": 0, "prior_provision": 0, "prior_book_value": 0},
        ]},
    }, title="应收票据")
    await env_soe.push(codes=["D1"])
    rows = (await env_soe.note("八、4")).table_data["sub_table_data"]["应收票据分类"]
    assert [r["label"] for r in rows] == ["银行承兑汇票", "信用证", "合计"]
    total = rows[-1]
    assert (total["end_balance"], total["prior_balance"]) == (175, 155)


@pytest.mark.asyncio
async def test_note_stage_false_pushes_workpaper_only(env_soe):  # noqa: F811  夹具按参数名注入
    """附注刷新准备阶段 ``note_stage=False``：底稿规则照推（披露子表写入），附注一格不写（复盘 D1 缺陷 3）。"""
    await env_soe.seed_entries(base_entries())
    await _seed_d1_entries(env_soe, cat_rows=[_make_cat_row("fixed-bank", "银行承兑汇票", prior_unadj=100)], bd_rows=[])
    async with env_soe.factory() as db:
        await db.execute(sa.text(
            "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
            "VALUES (:id, :p, :w, 'D1-pledge-rows', :r, :t)"
        ), {"id": str(uuid.uuid4()), "p": str(env_soe.pid), "w": str(env_soe.d1_wp_id), "r": _D1_PLEDGE,
            "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()
    blank = {"label": "银行承兑汇票", "end_balance": 0, "end_provision": 0, "end_book_value": 0,
             "prior_balance": 0, "prior_provision": 0, "prior_book_value": 0}
    await env_soe.add_note("八、4", {"_source": "workpaper", "_sub_table_columns": {"应收票据分类": NOTE_COLS_SOE},
                                     "sub_table_data": {"应收票据分类": [blank]}}, title="应收票据")
    result = await env_soe.push(codes=["D1"], note_stage=False)
    assert "D1-disc-soe-pledged-rows" in await _d1_items(env_soe)
    assert result.note_sections == [] and not [i for i in result.items if i.stage == "note"]
    assert (await env_soe.note("八、4")).table_data["sub_table_data"]["应收票据分类"][0]["end_balance"] == 0
    await env_soe.push(codes=["D1"])
    assert (await env_soe.note("八、4")).table_data["sub_table_data"]["应收票据分类"][0]["end_balance"] == 100
