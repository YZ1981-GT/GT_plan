"""D1 写入方新增的合计 / 小计 / 逐行审定 / 附注来源记录（spec formula-center-generalization-and-coverage 任务 8.1，C9 B 类）。

- 纯函数：每个新值按页面口径手算比对（D1-1 净值 / 小计 / 变动额、D1-2 / D1-4 逐行审定与合计、本期净计提、按票据种类小计、
  D1-9 / D1-15 / D1-16 / D1-8 合计、D1-13 已核对笔数 / 金额、附注①②⑤⑥⑦⑧）；表里没有行不记，有行的 0 也记；
- SQLite 真 ORM：三个写入方 ``save`` 落库后新键都在；旧键（不再产生）被各自的清理前缀删掉，别的记录器的键不动。
"""
from __future__ import annotations

import json
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.services.formula_hub import checklist_value_sources as cvs  # 先主模块再伴生模块（循环导入顺序）
from app.services.formula_hub import checklist_aggregates  # noqa: F401,I001
from app.services.formula_hub import d1_note_value_sources as nvs
from app.services.formula_hub import d1_value_sources as vs

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

WP = uuid.UUID("00000000-0000-0000-0000-0000000081d1")
PID = uuid.UUID("00000000-0000-0000-0000-0000000081aa")


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


_CAT = [
    {"rowId": "fixed-bank", "category": "银行承兑汇票", "isFixed": True, "priorUnadjusted": 100, "priorAje": 0,
     "priorRje": 0, "currentIncrease": 80, "currentDecrease": 30, "currentAje": 5, "currentRje": 0},
    {"rowId": "fixed-commercial", "category": "商业承兑汇票", "isFixed": True, "priorUnadjusted": 0,
     "currentIncrease": 0, "currentDecrease": 0},
]
_BD = [{"rowId": "fixed-portfolio", "label": "按组合计提", "noteType": "银行承兑汇票", "priorUnadjusted": 10,
        "currentProvision": 4, "currentReversal": 1, "currentRecovery": 2}]
BASE = _resp(**{
    "D1-cat-rows": _CAT, "D1-bd-portfolio-rows": _BD,
    "D1-pledge-rows": [{"rowId": "p1", "noteType": "银行承兑汇票", "noteAmount": 100, "pledgeAmount": 70}],
    "D1-interest-rows": [
        {"rowId": "i1", "faceValue": 1000, "discountRate": 0.0365, "discountDate": "2025-01-01",
         "maturityDate": "2025-03-02", "bookedInterest": 6},
        {"rowId": "i2", "faceValue": 2000, "discountRate": 0.0365, "discountDate": "2025-01-01",
         "maturityDate": "2025-01-11", "bookedInterest": 3}],
    "D1-ecl-portfolio-rows": [{"id": "e1", "balance": 1000, "lossRate": 0.05, "actualProvision": 40}],
    "D1-ecl-individual-rows": [{"id": "e2", "balance": 200, "lossRate": 0.5, "actualProvision": 100}],
    "D1-writeoff-reversal-rows": [{"id": "r1", "reversalAmount": 10, "priorProvisionAmount": 20},
                                  {"id": "r2", "reversalAmount": 5}],
    "D1-writeoff-writeoff-rows": [{"id": "w1", "writeoffAmount": 7}],
    "D1-endorse-discount-rows": [{"rowId": "d1", "billAmount": 300, "isDerecognized": "否"},
                                 {"rowId": "d2", "billAmount": 100, "isDerecognized": "是"}],
    "D1-endorse-transfer-rows": [{"rowId": "t1", "billAmount": 200}],
    "D1-sampling-vouching-rows": [{"rowId": "s1", "amount": 100, "existenceCheck": "未核实"},
                                  {"rowId": "s2", "amount": 50, "existenceCheck": "不适用"},
                                  {"rowId": "s3", "amount": 30, "accuracyCheck": "一致"}],
})


def _values(records) -> dict[str, float]:
    keys = [r[0] for r in records]
    assert len(keys) == len(set(keys)), "同一批记录里键重复"
    return {r[0].split(":", 2)[2]: r[1] for r in records}


def test_adjudication_summary_net_subtotal_and_change():
    v = _values(vs.summary_records(WP, BASE))
    # 原值银承：期初审定 100、期末未审 150 + AJE 5 = 155；坏账银承：期末未审 10 + 4 − 2 − 1 = 11
    assert v["D1-adj-summary:net-bank:prior-aud"] == 90 and v["D1-adj-summary:net-bank:current-aud"] == 144
    assert v["D1-adj-summary:net-bank:current-aje"] == 5 and v["D1-adj-summary:net-bank:change"] == 54
    assert v["D1-adj-summary:net-commercial:current-aud"] == 0  # 展开的种类 0 也记
    assert v["D1-adj-summary:total-gross:current-aud"] == 155 and v["D1-adj-summary:total-bd:current-unadj"] == 11
    assert v["D1-adj-summary:total-net:current-aud"] == 144 and v["D1-adj-summary:total-net:change"] == 54
    assert v["D1-adj-rows:gross-bank:change"] == 55 and v["D1-adj-rows:bd-bank:change"] == 1
    assert {k.rsplit(":", 1)[-1] for k in v if k.startswith("D1-adj-summary:total-gross:")} == {
        f"{p}-{q}" for p in ("prior", "current") for q in ("unadj", "aje", "rje", "aud")} | {"change", "change-rate"}


def test_detail_rows_audited_totals_net_provision_and_note_types():
    v = _values(vs.detail_total_records(WP, BASE))
    assert v["D1-cat-rows:fixed-bank:prior-aud"] == 100 and v["D1-cat-rows:fixed-bank:current-aud"] == 155
    assert v["D1-cat-rows:fixed-commercial:current-aud"] == 0
    assert v["D1-cat-rows:_aggregate:current-unadj"] == 150 and v["D1-cat-rows:_aggregate:current-aud"] == 155
    assert v["D1-bd-portfolio-rows:fixed-portfolio:current-aud"] == 11
    assert v["D1-bd-total:_aggregate:prior-aud"] == 10 and v["D1-bd-total:_aggregate:current-aud"] == 11
    assert v["D1-bd-total:_aggregate:net-provision"] == 3  # 本期计提 4 − |本期转回 1|（收回不计）
    assert v["D1-bd-notetype:bank:current-unadj"] == 11 and v["D1-bd-notetype:commercial:current-aud"] == 0
    # 没有 D1-4 行 ⇒ 坏账小计 / 净计提 / 按种类小计都不记
    only_cat = _values(vs.detail_total_records(WP, _resp(**{"D1-cat-rows": _CAT})))
    assert not any(k.startswith(("D1-bd-total:", "D1-bd-notetype:")) for k in only_cat)


def test_checklist_totals_follow_page_formulas():
    v = _values(cvs.records(WP, BASE, "D1"))
    agg = "_aggregate"
    # D1-9：60 天 × 1000 × 3.65% ÷ 365 = 6；10 天 × 2000 × 3.65% ÷ 365 = 2
    assert {f: v[f"D1-interest-rows:{agg}:{f}"] for f in ("noteAmountTotal", "interestTotal", "bookInterestTotal",
                                                           "differenceTotal", "diffCount", "maxAbsDiff")} == {
        "noteAmountTotal": 3000, "interestTotal": 8, "bookInterestTotal": 9, "differenceTotal": -1,
        "diffCount": 1, "maxAbsDiff": 1}
    assert {f: v[f"D1-ecl-total:{agg}:{f}"] for f in ("shouldProvision", "actualProvision", "difference")} == {
        "shouldProvision": 150, "actualProvision": 140, "difference": 10}
    assert {f: v[f"D1-writeoff-total:{agg}:{f}"] for f in ("reversalTotal", "priorProvisionTotal", "writeoffTotal")} \
        == {"reversalTotal": 15, "priorProvisionTotal": 20, "writeoffTotal": 7}
    assert {f: v[f"D1-endorse-total:{agg}:{f}"] for f in (
        "discountTotal", "discountNotDerecognized", "endorseTransferTotal")} == {
        "discountTotal": 400, "discountNotDerecognized": 300, "endorseTransferTotal": 200}
    assert v[f"D1-sampling-vouching-rows:{agg}:checkedCount"] == 2
    assert v[f"D1-sampling-vouching-rows:{agg}:checkedAmountTotal"] == 130
    # 没有行的表不记合计
    empty = _values(cvs.records(WP, _resp(**{"D1-pledge-rows": [{"rowId": "p1", "pledgeAmount": 1}]}), "D1"))
    assert not any(k.startswith(("D1-interest-rows:", "D1-ecl-total:", "D1-writeoff-total:", "D1-endorse-total:"))
                   for k in empty)


def test_note_records_only_for_project_template():
    # 分类表只在全部按组合计提时取数（有 D1-15 单项余额 ⇒ 不取数、不记）
    assert not any(":D1-note-class-" in r[0] for r in nvs.records(WP, BASE, "soe"))
    portfolio_only = {**BASE, **_resp(**{"D1-ecl-individual-rows": []})}
    soe = _values(nvs.records(WP, portfolio_only, "soe"))
    assert soe["D1-note-category-summary:cat-bank:endBalance"] == 155
    assert soe["D1-note-category-summary:cat-bank:endBookValue"] == 144
    assert soe["D1-note-class-end-rows:class-end-portfolio-bank:ratio"] == 1
    assert soe["D1-note-class-end-rows:class-end-portfolio-bank:lossRate"] == round(11 / 155, 4)
    assert soe["D1-note-class-end-rows:class-end-individual:lossRate"] == 0  # 余额 0 ⇒ safeDivide 取 0
    assert soe["D1-note-movement-rows:mv-portfolio:endBalance"] == 11
    assert soe["D1-note-movement-rows:mv-total:endBalance"] == 11
    assert soe["D1-note-pledged-rows:_aggregate:pledgedAmount"] == 70
    # 背书或贴现表 = 贴现区 + 背书区：未终止确认 300 + 背书区 200；终止确认 100
    assert soe["D1-note-endorsed-rows:_aggregate:notDerecognizedAmount"] == 500
    assert soe["D1-note-endorsed-rows:_aggregate:derecognizedAmount"] == 100
    # D1-4「其他」+3：变动表「其他」按减项轧差为 −3，期末 = 10 + 4 − 3 − 0 − 0 − (−3) = 14，与 D1-4 期末一致
    other = _values(nvs.records(WP, _resp(**{"D1-cat-rows": _CAT, "D1-bd-portfolio-rows": [{**_BD[0], "currentOther": 3}]}),
                                "soe"))
    assert other["D1-note-movement-rows:mv-portfolio:endBalance"] == 14
    listed = _values(nvs.records(WP, BASE, "listed"))
    assert "D1-note-movement-rows:mv-portfolio:endBalance" not in listed  # 上市变动表只有合计行
    assert listed["D1-note-movement-rows:mv-total:endBalance"] == 11
    assert nvs.records(WP, BASE, None) == [] and nvs.records(WP, BASE, "other") == []


def test_new_labels_have_no_field_identifiers():
    import re

    recs = (vs.summary_records(WP, BASE) + vs.detail_total_records(WP, BASE) + cvs.records(WP, BASE, "D1")
            + nvs.records(WP, BASE, "soe"))
    allowed = {"AJE", "RJE", "ECL"}
    bad = [r[3] for r in recs if set(re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", r[3])) - allowed]
    assert bad == []


# ── SQLite 真 ORM：save + prune ──────────────────────────────────────────────────


@pytest.fixture
async def factory():
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: FormulaValueRun.__table__.create(c))
        await conn.run_sync(lambda c: FormulaValueProvenance.__table__.create(c))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _keys(db) -> set[str]:
    from app.models.formula_value_models import FormulaValueProvenance as P

    return set((await db.execute(sa.select(P.value_key))).scalars().all())


async def _save_all(db, responses) -> None:
    await vs.save(db, PID, 2025, WP, responses, None)
    await cvs.save_and_prune(db, PID, 2025, WP, responses, None, "D1")
    await nvs.save(db, PID, 2025, WP, responses, None, template_type="soe")
    await db.commit()


@pytest.mark.asyncio
async def test_save_writes_new_keys_and_prunes_stale(factory, monkeypatch):
    from app.core.config import settings
    from app.services.formula_hub import d1_adjustment_bringin as bringin
    from app.services.formula_hub.value_provenance import upsert_values

    async def no_groups(*_a, **_k):
        return []

    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False)
    monkeypatch.setattr(bringin, "load_approved_groups", no_groups)
    k = lambda tail: f"wp:{WP}:{tail}"  # noqa: E731
    new = {k(t) for t in ("D1-adj-summary:total-net:current-aud", "D1-adj-rows:gross-bank:change",
                          "D1-cat-rows:fixed-bank:current-aud", "D1-bd-total:_aggregate:net-provision",
                          "D1-bd-notetype:bank:current-aud", "D1-interest-rows:_aggregate:diffCount",
                          "D1-ecl-total:_aggregate:difference", "D1-writeoff-total:_aggregate:writeoffTotal",
                          "D1-endorse-total:_aggregate:discountTotal", "D1-sampling-vouching-rows:_aggregate:checkedCount",
                          "D1-note-category-summary:cat-bank:endBalance", "D1-note-pledged-rows:_aggregate:pledgedAmount")}
    async with factory() as db:
        await _save_all(db, BASE)
        assert new <= await _keys(db)
        stale = {k(t) for t in ("D1-adj-summary:net-gone:current-aud", "D1-bd-total:_aggregate:bogus",
                                "D1-bd-notetype:gone:current-aud", "D1-ecl-total:_aggregate:bogus",
                                "D1-writeoff-total:_aggregate:bogus", "D1-endorse-total:_aggregate:bogus",
                                "D1-note-movement-rows:mv-gone:endBalance", "D1-note-class-end-rows:x:ratio")}
        foreign = k("D1-other-rows:x:amount")  # 不归这三个记录器
        await upsert_values(db, PID, 2025, None, [(key, 1, {}) for key in (*stale, foreign)])
        await db.commit()
        # 再保存一次，且 D1-8 两区删光 ⇒ 贴现背书合计与附注背书合计不再产生
        trimmed = {**BASE, **_resp(**{"D1-endorse-discount-rows": [], "D1-endorse-transfer-rows": []})}
        await _save_all(db, trimmed)
        keys = await _keys(db)
        assert not stale & keys and foreign in keys
        assert not any(":D1-endorse-total:" in key or ":D1-note-endorsed-rows:" in key for key in keys)
        assert k("D1-note-pledged-rows:_aggregate:pledgedAmount") in keys and k("D1-ecl-total:_aggregate:difference") in keys
