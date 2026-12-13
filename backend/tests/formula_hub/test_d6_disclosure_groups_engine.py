"""D6 披露「按组合明细」期末段推送 —— 引擎级集成（spec d6-disclosure-groups-push 任务 6）。

SQLite 真 ORM 环境跑 ``push.run_and_commit``：上市项目 + D6 底稿，D6-8 账龄组合 → 披露键。
覆盖：首次写入保留手录上年列 / 再推 unchanged / 来源变化跟随 / 人改期末段后不覆盖 / 国企项目不写。
"""
from __future__ import annotations

import json
import uuid

import pytest
import pytest_asyncio
import sqlalchemy as sa

from app.services.formula_hub import d6_disclosure_extract as x
from app.services.formula_push.bindings.k1 import K1Binding
from app.services.formula_push.bindings.note_direct import NoteDirectBinding, NoteDirectSources
from app.services.formula_push.bindings.tier_a import TierAAnchorBinding, TierASources
from app.services.formula_push.sources import FormulaSources
from tests._formula_push_env import base_entries, make_env

DISC = x.DISC_KEY
RULE = "D6.disc.listed.groups"


def _groups(*groups) -> str:
    return json.dumps([{"groupId": f"g{i}", "groupName": n, "rows": [
        {"rowId": f"r{i}{j}", "segmentKey": "", "agingBand": b, "auditedBalance": bal, "expectedProvision": p,
         "lossRate": rate, "bookBalance": 0} for j, (b, bal, p, rate) in enumerate(rows)]}
        for i, (n, rows) in enumerate(groups)], ensure_ascii=False)


SRC_V1 = _groups(("工程施工", [("1年以内", 1000, 50, 0.05), ("1-2年", 400, 40, 0.1)]),
                 ("质量保证金", [("1年以内", 200, 4, 0.02)]))


def _fixture(template_type: str):
    @pytest_asyncio.fixture
    async def env(monkeypatch):
        async with make_env(monkeypatch) as e:
            idx, wp = uuid.uuid4(), uuid.uuid4()
            async with e.factory() as db:
                await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'D6')"),
                                 {"i": str(idx), "p": str(e.pid)})
                await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                                 {"w": str(wp), "p": str(e.pid), "i": str(idx)})
                await db.commit()
            e.d6_wp_id = wp

            async def tier_a_load(self, db, project_id, year, wp_id):
                self._last_tb_data = None
                return TierASources(formula=FormulaSources(), template_type=template_type)

            async def note_direct_load(self, db, project_id, year, wp_id):
                return NoteDirectSources(formula=FormulaSources(), template_type=template_type)

            async def k1_load(self, db, project_id, year, wp_id):
                from app.services.formula_push.bindings.k1 import K1Sources
                self._last_tb_data = None
                return K1Sources(formula=FormulaSources(), template_type=template_type)

            monkeypatch.setattr(TierAAnchorBinding, "load_sources", tier_a_load)
            monkeypatch.setattr(NoteDirectBinding, "load_sources", note_direct_load)
            monkeypatch.setattr(K1Binding, "load_sources", k1_load)
            yield e
    return env


env_listed_d6 = _fixture("listed")
env_soe_d6 = _fixture("soe")


async def _put(env, item: str, remark: str) -> None:
    async with env.factory() as db:
        n = (await db.execute(sa.text("UPDATE checklist_responses SET remark=:r WHERE wp_id=:w AND item_id=:i"),
                              {"r": remark, "w": str(env.d6_wp_id), "i": item})).rowcount
        if not n:
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :t)"),
                {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.d6_wp_id), "i": item, "r": remark,
                 "t": "2026-12-12 08:00:00.000000+00:00"})
        await db.commit()


async def _get(env, item: str):
    async with env.factory() as db:
        row = (await db.execute(sa.text("SELECT remark FROM checklist_responses WHERE wp_id=:w AND item_id=:i"),
                                {"w": str(env.d6_wp_id), "i": item})).first()
    return row[0] if row else None


def _item(result, rule_id=RULE):
    return next(i for i in result.items if i.rule_id == rule_id)


def _row(groups, name, label):
    return next(r for g in groups if g["groupName"] == name for r in g["rows"] if r["label"] == label)


@pytest.mark.asyncio
async def test_first_push_keeps_manual_prior_columns_and_manual_rows(env_listed_d6):
    env = env_listed_d6
    await env.seed_entries(base_entries())
    await _put(env, x.GROUPS_KEY, SRC_V1)
    # 用户先按账龄段生成了空行并手录了上年段，另加了手工组合
    await _put(env, DISC, json.dumps([
        {"groupName": "工程施工", "rows": [
            {"rowId": "mine", "label": "1年以内", "balance": 0, "provision": 0, "lossRate": 0,
             "priorBalance": 900, "priorProvision": 45, "priorLossRate": 5}]},
        {"groupName": "手工组合", "rows": [{"rowId": "m", "label": "x", "balance": 7, "provision": 0, "lossRate": 0}]}]))
    result = await env.push(codes=["D6"])
    assert _item(result).action == "write"
    groups = json.loads(await _get(env, DISC))
    row = _row(groups, "工程施工", "1年以内")
    assert (row["rowId"], row["balance"], row["provision"], row["lossRate"]) == ("mine", 1000, 50, 0.05)
    assert (row["priorBalance"], row["priorProvision"], row["priorLossRate"]) == (900, 45, 5)
    assert _row(groups, "工程施工", "1-2年")["balance"] == 400
    assert _row(groups, "质量保证金", "1年以内")["provision"] == 4
    assert _row(groups, "手工组合", "x")["balance"] == 7


@pytest.mark.asyncio
async def test_repush_unchanged_then_follows_source_then_keeps_manual_end_edit(env_listed_d6):
    env = env_listed_d6
    await env.seed_entries(base_entries())
    await _put(env, x.GROUPS_KEY, SRC_V1)
    await env.push(codes=["D6"])
    assert _item(await env.push(codes=["D6"])).action == "unchanged"

    # 用户只改上年列：不影响后续跟随来源
    groups = json.loads(await _get(env, DISC))
    _row(groups, "工程施工", "1年以内")["priorBalance"] = 777
    await _put(env, DISC, json.dumps(groups))
    changed = json.loads(SRC_V1)
    changed[0]["rows"][0]["auditedBalance"] = 2000
    await _put(env, x.GROUPS_KEY, json.dumps(changed))
    assert _item(await env.push(codes=["D6"])).action == "write"
    groups = json.loads(await _get(env, DISC))
    row = _row(groups, "工程施工", "1年以内")
    assert (row["balance"], row["priorBalance"]) == (2000, 777)

    # 用户改了期末段：来源再变也保留人工值
    _row(groups, "工程施工", "1年以内")["balance"] = 1
    await _put(env, DISC, json.dumps(groups))
    changed[0]["rows"][0]["auditedBalance"] = 3000
    await _put(env, x.GROUPS_KEY, json.dumps(changed))
    item = _item(await env.push(codes=["D6"]))
    assert (item.action, item.state) == ("keep_manual", "manual")
    assert _row(json.loads(await _get(env, DISC)), "工程施工", "1年以内")["balance"] == 1


@pytest.mark.asyncio
async def test_no_source_is_skipped_with_reason(env_listed_d6):
    env = env_listed_d6
    await env.seed_entries(base_entries())
    item = _item(await env.push(codes=["D6"]))
    assert item.action == "skipped" and "D6-8" in item.reason
    assert await _get(env, DISC) is None


@pytest.mark.asyncio
async def test_soe_project_never_writes_listed_groups(env_soe_d6):
    env = env_soe_d6
    await env.seed_entries(base_entries())
    await _put(env, x.GROUPS_KEY, SRC_V1)
    item = _item(await env.push(codes=["D6"]))
    assert item.action == "skipped" and "国企" in item.reason
    assert await _get(env, DISC) is None
