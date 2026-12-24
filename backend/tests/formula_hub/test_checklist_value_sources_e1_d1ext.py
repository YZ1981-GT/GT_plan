# -*- coding: utf-8 -*-
"""检查表值来源扩展单测 — E1 货币资金 + D1 补全（D1-5 / D1-7 / D1-12），2026-12-13。

四段：
1. E1 组记录：E1-2 现金明细（期末原币 / 折算 / 审定）、E1-6 余额调节（明细数组与旧汇总字段两种形态）；
2. D1 扩展：D1-5 借贷平衡（严格 < 0.005、AJE/RJE 归类、旧格式行迁移）、D1-7 备查簿 Q~W
   （旧状态值归一、截止日空白按前端口径）、D1-12 质押比例（分母 = D1-1 净值审定，可下钻到审定格）；
3. 挂钩：统一刷新 ``_link_step`` 与保存事件都接上了 E1（防「写了没接上」的假绿）；
4. 落库（SQLite 真 ORM）：E1 底稿读条目 → 写来源 → 幂等 → 删行后清旧键。

口径逐函数移植自前端权威实现（文件内 docstring 标了权威函数名）。
"""
from __future__ import annotations

import json
import pathlib
import uuid

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON  # 先于模型导入

from app.models.base import Base  # noqa: E402
from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun  # noqa: E402
from app.services.formula_hub import checklist_value_sources as cvs  # noqa: E402
from app.services.formula_hub import linkage_e1  # noqa: E402
from app.services.formula_hub.d1_value_sources import adj_value_key  # noqa: E402

WP = uuid.UUID("00000000-0000-0000-0000-00000000e1e1")
SRC_DIR = pathlib.Path(__file__).resolve().parents[2] / "app" / "services" / "formula_hub"


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


def _values(recs) -> dict:
    """``{条目:行:字段: 值}``（去掉 ``wp:{wp}:`` 前缀）。"""
    return {r[0].split(":", 2)[-1]: r[1] for r in recs}


# ── 1. E1 ─────────────────────────────────────────────────────────────────────


class TestE1Records:
    def test_cash_detail_fx_chain(self):
        """E1-2：期末原币 = 期初 + 增加 − 减少；折算 = 原币 × 汇率；审定 = 折算 + 调整 × 汇率。"""
        vals = _values(cvs.records(WP, _resp(**{"E1-cash-detail-rows": [
            {"id": "usd", "currency": "美元", "opening": 100, "increase": 50, "decrease": 30, "fxRate": 7.1,
             "adjustment": -2},
            {"id": "rmb", "currency": "人民币", "opening": 1000.004, "increase": 0, "decrease": 0, "fxRate": 1,
             "adjustment": 0},
        ]}), "E1"))
        assert vals["E1-cash-detail-rows:usd:endingFc"] == 120.0
        assert vals["E1-cash-detail-rows:usd:endingRmb"] == 852.0
        assert vals["E1-cash-detail-rows:usd:auditedRmb"] == 837.8          # 852 + (−2 × 7.1)
        assert vals["E1-cash-detail-rows:rmb:endingRmb"] == 1000.0           # round 2 位

    def test_cash_detail_missing_fx_rate_is_zero(self):
        """汇率缺失：前端 deserialize 用 parseNum(r.fxRate) ⇒ 0，折算与审定都是 0（不按 1 猜）。"""
        vals = _values(cvs.records(WP, _resp(**{"E1-cash-detail-rows": [
            {"id": "x", "currency": "欧元", "opening": 10, "increase": 0, "decrease": 0},
        ]}), "E1"))
        assert vals["E1-cash-detail-rows:x:endingFc"] == 10.0
        assert vals["E1-cash-detail-rows:x:endingRmb"] == 0.0

    def test_reconciliation_item_arrays(self):
        """E1-6：企业侧 = 账面 + 银收企未收 − 银付企未付；银行侧 = 对账单 + 企收银未收 − 企付银未付。"""
        recs = cvs.records(WP, _resp(**{"E1-reconciliation-rows": [{
            "id": "acc1", "accountNo": "6222-01", "bookBalance": 1000, "statementBalance": 1250,
            "bankReceivedCompanyUnreceivedItems": [{"amount": 300}, {"amount": 20}],
            "bankPaidCompanyUnpaidItems": [{"amount": 100}],
            "companyReceivedBankUnreceivedItems": [{"amount": 50}],
            "companyPaidBankUnpaidItems": [{"amount": 80}],
        }]}), "E1")
        vals = _values(recs)
        assert vals["E1-reconciliation-rows:acc1:reconciledBook"] == 1220.0       # 1000 + 320 − 100
        assert vals["E1-reconciliation-rows:acc1:reconciledStatement"] == 1220.0  # 1250 + 50 − 80
        assert vals["E1-reconciliation-rows:acc1:diff"] == 0.0
        assert not any("_aggregate" in r[0] for r in recs)  # 页面无表级合计 ⇒ 不记

    def test_reconciliation_legacy_summary_fields(self):
        """旧版只有汇总字段：按前端 legacyPlaceholder 迁出；|金额| ≤ 0.005 的不迁出（记 0）。"""
        vals = _values(cvs.records(WP, _resp(**{"E1-reconciliation-rows": [{
            "id": "old", "bookBalance": 500, "statementBalance": 600,
            "companyReceived": 200, "companyPaid": 0.004, "bankReceived": 0, "bankPaid": 100,
        }]}), "E1"))
        assert vals["E1-reconciliation-rows:old:reconciledBook"] == 700.0         # 0.004 不迁出
        assert vals["E1-reconciliation-rows:old:reconciledStatement"] == 500.0
        assert vals["E1-reconciliation-rows:old:diff"] == 200.0

    def test_e1_prune_prefixes(self):
        """含 E1-1 审定表行值前缀（spec e1-value-coverage-and-crosscheck R1）与
        E1-3 银行明细前缀（R2 / 任务 3，2026-12-23）—— 清旧键必须覆盖本记录器写的全部条目，
        漏登记会让改数后的旧键永远留在库里。"""
        prefixes = set(cvs.prune_prefixes(WP, "E1"))
        assert prefixes == {f"wp:{WP}:E1-cash-detail-rows:", f"wp:{WP}:E1-reconciliation-rows:",
                            f"wp:{WP}:E1-adj-rows:", f"wp:{WP}:E1-bank-detail-rows:"}


# ── 2. D1 扩展 ────────────────────────────────────────────────────────────────


class TestD1Extension:
    def test_entry_balance_strict_tolerance(self):
        """D1-5：|借 − 贷| < 0.005 才平衡（前端 BALANCE_TOLERANCE 严格小于）。"""
        def balanced(debit, credit):
            recs = cvs.records(WP, _resp(**{"D1-entry-rows": [
                {"rowId": "e1", "category": "AJE", "debitAmount": debit, "creditAmount": 0},
                {"rowId": "e2", "category": "AJE", "debitAmount": 0, "creditAmount": credit},
            ]}), "D1")
            return _values(recs)["D1-entry-rows:_aggregate:isBalanced"]
        assert balanced(0.004, 0) == 1.0
        assert balanced(0.005, 0) == 0.0        # 严格小于：恰好 0.005 不平衡（≤ 会判平衡）
        assert balanced(100.006, 100) == 0.0
        # 注：100.005 − 100 在 IEEE 双精度下是 0.00499999…，前端 JS 同样判平衡，两侧一致

    def test_entry_category_and_legacy_rows(self):
        """AJE/RJE 归类按 mapCategory；旧格式行按 migrateLegacyRow 拆成借 / 贷行，只计入合计、不记行级。"""
        recs = cvs.records(WP, _resp(**{"D1-entry-rows": [
            {"rowId": "e1", "category": "AJE", "accountName": "应收票据", "debitAmount": 100, "creditAmount": 0},
            {"rowId": "e2", "category": "账项调整", "accountName": "坏账准备", "debitAmount": 0, "creditAmount": 100},
            {"rowId": "e3", "category": "RJE", "accountName": "应收账款", "debitAmount": 50, "creditAmount": 50},
            {"rowId": "old1", "type": "RJE", "amount": 30, "debitAccount": "应收票据"},
            {"type": "AJE", "amount": 10, "debitAccount": "X", "creditAccount": "Y"},
        ]}), "D1")
        vals = _values(recs)
        assert vals["D1-entry-rows:_aggregate:debitTotal"] == 190.0    # 100 + 50 + 30 + 10
        assert vals["D1-entry-rows:_aggregate:creditTotal"] == 160.0   # 100 + 50 + 10
        assert vals["D1-entry-rows:_aggregate:balanceDiff"] == 30.0
        assert vals["D1-entry-rows:_aggregate:isBalanced"] == 0.0
        assert vals["D1-entry-rows:_aggregate:ajeTotal"] == 220.0      # 100 + 100 + 10 + 10
        assert vals["D1-entry-rows:_aggregate:rjeTotal"] == 80.0       # 50 + 30
        assert vals["D1-entry-rows:e1:debitAmount"] == 100.0
        assert not any(":old1:" in k for k in vals)                   # 旧行 id 前端会重新生成 ⇒ 不记行级

    def test_memo_q_to_w(self):
        """D1-7：Q 收到年 < 截止年 ⇒ 票面额；S/T/U 按状态（旧值「已背书」归一为「背书」）；W 看到期 / 流转日。"""
        memo = {"bankRows": [{"rowId": "m1", "noteNumber": "N1", "amount": 1000, "receivedDate": "2024-11-01",
                              "status": "已背书", "maturityDate": "2026-03-01", "transferDate": "2025-06-01"}],
                "commercialRows": [{"rowId": "m2", "amount": 500, "receivedDate": "2025-02-01", "status": "贴现",
                                    "maturityDate": "2025-10-01", "transferDate": "2025-03-01"}]}
        vals = _values(cvs.records(WP, _resp(**{"D1-memo-rows": memo, "D1-memo-cutoff-date": "2025-12-31"}), "D1"))
        assert vals["D1-memo-rows:m1:beginningBalance"] == 1000.0
        assert vals["D1-memo-rows:m1:currentReceived"] == 0.0
        assert vals["D1-memo-rows:m1:currentEndorsed"] == 1000.0
        assert vals["D1-memo-rows:m1:endingBalance"] == 0.0
        assert vals["D1-memo-rows:m1:unexpiredEndorsedDiscounted"] == 1000.0   # 到期 2026-03 ≥ 截止，流转 < 到期
        assert vals["D1-memo-rows:m2:beginningBalance"] == 0.0
        assert vals["D1-memo-rows:m2:currentReceived"] == 500.0
        assert vals["D1-memo-rows:m2:currentDiscounted"] == 500.0
        assert vals["D1-memo-rows:m2:unexpiredEndorsedDiscounted"] == 0.0      # 到期早于截止

    def test_memo_blank_cutoff_follows_frontend(self):
        """截止日期空白：前端 YEAR(空白) = 1900、memoDateKey(空白) = 0 ⇒ 年初余额 0，W 只看流转 < 到期。"""
        memo = {"bankRows": [{"rowId": "m1", "amount": 800, "receivedDate": "2024-05-01", "status": "背书",
                              "maturityDate": "2025-03-01", "transferDate": "2025-01-10"}], "commercialRows": []}
        vals = _values(cvs.records(WP, _resp(**{"D1-memo-rows": memo}), "D1"))
        assert vals["D1-memo-rows:m1:beginningBalance"] == 0.0
        assert vals["D1-memo-rows:m1:unexpiredEndorsedDiscounted"] == 800.0

    def test_pledge_ratio_denominator_drills_to_adjudication(self):
        """D1-12：质押比例 = 质押合计 ÷ D1-1 净值期末审定；分母原子指向 D1-1 各种类审定格。"""
        resp = _resp(**{
            "D1-pledge-rows": [{"rowId": "p1", "drawer": "甲公司", "noteAmount": 1000, "pledgeAmount": 700}],
            "D1-adj-rows": [{"rowId": "gross-bank", "label": "银行承兑汇票", "current-unadj": 2000},
                            {"rowId": "bd-bank", "label": "银行承兑汇票", "current-unadj": 800}],
        })
        recs = cvs.records(WP, resp, "D1")
        vals = _values(recs)
        assert vals["D1-pledge-rows:_aggregate:pledgeAmountTotal"] == 700.0
        assert vals["D1-pledge-rows:_aggregate:pledgeRatio"] == round(700 / 1200, 4)   # 净值 2000 − 800
        assert vals["D1-pledge-rows:_aggregate:isPledgeWarning"] == 1.0                 # > 0.5
        ratio = next(r for r in recs if r[0].endswith(":pledgeRatio"))
        refs = {a["source_ref"] for a in ratio[2]}
        assert adj_value_key(WP, "gross", "bank", "current", "aud") in refs
        assert adj_value_key(WP, "bd", "bank", "current", "aud") in refs

    def test_pledge_ratio_skipped_without_adjudication(self):
        """D1-1 没数据：前端显示 N/A ⇒ 比例与预警都不记，合计照记。"""
        vals = _values(cvs.records(WP, _resp(**{"D1-pledge-rows": [
            {"rowId": "p1", "noteAmount": 1000, "pledgeAmount": 700}]}), "D1"))
        assert vals["D1-pledge-rows:_aggregate:noteAmountTotal"] == 1000.0
        assert "D1-pledge-rows:_aggregate:pledgeRatio" not in vals
        assert "D1-pledge-rows:_aggregate:isPledgeWarning" not in vals

    def test_d1_prune_prefixes_cover_new_items(self):
        prefixes = set(cvs.prune_prefixes(WP, "D1"))
        for item in ("D1-entry-rows", "D1-memo-rows", "D1-pledge-rows", "D1-interest-rows"):
            assert f"wp:{WP}:{item}:" in prefixes, item


def test_e1_backend_port_anchored_to_frontend_code():
    """后端 E1 移植依赖的前端算式还在（前端改了算式 ⇒ 这里红，提醒同步改 _compute_e1_*）。

    E1-2 / E1-6 的 recalcRow 不导出，没法像 D1 那样用 vitest 真函数生成对拍夹具 ⇒ 改钉源码片段。
    """
    wp = SRC_DIR.parents[2].parent / "audit-platform/frontend/src/components/workpaper/composables"
    norm = lambda s: "".join(s.split())  # noqa: E731
    anchors = {
        "useE1CashDetail.ts": ["constendingFc=calcCashBalance(row.opening,row.increase,row.decrease)",
                               "constendingRmb=calcFxConvert(endingFc,row.fxRate)",
                               "constauditedRmb=endingRmb+calcFxConvert(row.adjustment,row.fxRate)"],
        "useE1Reconciliation.ts": ["constcompanyReceived=sumItems(row.bankReceivedCompanyUnreceivedItems)",
                                   "constbankPaid=sumItems(row.companyPaidBankUnpaidItems)",
                                   "diff:reconciledBook-reconciledStatement",
                                   "if(Math.abs(parsed)<=TOLERANCE)return[]"],
        "useD1Adjustment.ts": ["constBALANCE_TOLERANCE=0.005",
                               "Math.abs(balanceDiff.value)<BALANCE_TOLERANCE"],
    }
    for name, frags in anchors.items():
        code = norm((wp / name).read_text(encoding="utf-8"))
        for frag in frags:
            assert frag in code, f"{name} 不再含「{frag}」——后端 checklist_value_sources 的移植要跟着改"


# ── 3. 挂钩 ───────────────────────────────────────────────────────────────────


class TestWiring:
    def test_refresh_link_step_runs_e1(self):
        source = (SRC_DIR / "refresh.py").read_text(encoding="utf-8")
        body = source[source.index("async def _link_step"):source.index("async def _runtime_step")]
        assert "run_e1_checklist_sources" in body

    def test_workpaper_saved_has_e1_branch(self):
        source = (SRC_DIR / "table_linkage.py").read_text(encoding="utf-8")
        body = source[source.index("async def on_workpaper_saved"):source.index("async def _refresh_notes_if_linked")]
        assert 'code == "E1"' in body and "on_e1_saved" in body
        # E1 分支必须在「不在注册表就返回」之前，否则永远走不到
        assert body.index("on_e1_saved") < body.index("code not in load_registry()")


# ── 4. 落库（SQLite 真 ORM） ────────────────────────────────────────────────────

_ENGINE = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
_FACTORY = async_sessionmaker(_ENGINE, class_=AsyncSession, expire_on_commit=False)
_TABLES = [FormulaValueRun.__table__, FormulaValueProvenance.__table__]


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    async with _ENGINE.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all, tables=_TABLES)
        await conn.run_sync(Base.metadata.create_all, tables=_TABLES)
        await conn.execute(sa.text("DROP TABLE IF EXISTS checklist_responses"))
        await conn.execute(sa.text("CREATE TABLE checklist_responses (wp_id TEXT, item_id TEXT, remark TEXT, "
                                   "conclusion TEXT, updated_at TEXT)"))
    async with _FACTORY() as session:
        yield session


async def _put(db, item: str, value) -> None:
    await db.execute(sa.text("DELETE FROM checklist_responses WHERE wp_id = :wp AND item_id = :item"),
                     {"wp": str(WP), "item": item})
    await db.execute(sa.text("INSERT INTO checklist_responses (wp_id, item_id, remark) VALUES (:wp, :item, :r)"),
                     {"wp": str(WP), "item": item, "r": json.dumps(value, ensure_ascii=False)})


async def _keys(db, pid) -> set[str]:
    rows = (await db.execute(sa.select(FormulaValueProvenance.value_key)
                             .where(FormulaValueProvenance.project_id == pid))).scalars().all()
    return set(rows)


@pytest.mark.asyncio
class TestE1Persistence:
    async def test_save_idempotent_and_prune(self, db_session):
        pid = uuid.uuid4()
        await _put(db_session, "E1-cash-detail-rows", [
            {"id": "a", "currency": "人民币", "opening": 1, "increase": 2, "decrease": 0, "fxRate": 1},
            {"id": "b", "currency": "美元", "opening": 1, "increase": 0, "decrease": 0, "fxRate": 7},
        ])
        await _put(db_session, "E1-adj-total-1001", "123")   # 非检查表条目：读进来也不产生记录
        first = await linkage_e1.save_e1_checklist_sources(db_session, pid, 2025, WP)
        assert first == 6
        keys = await _keys(db_session, pid)
        assert f"wp:{WP}:E1-cash-detail-rows:a:endingRmb" in keys
        again = await linkage_e1.save_e1_checklist_sources(db_session, pid, 2025, WP)
        assert again == 6 and await _keys(db_session, pid) == keys      # 幂等
        await _put(db_session, "E1-cash-detail-rows", [
            {"id": "a", "currency": "人民币", "opening": 1, "increase": 2, "decrease": 0, "fxRate": 1}])
        await linkage_e1.save_e1_checklist_sources(db_session, pid, 2025, WP)
        remaining = await _keys(db_session, pid)
        assert not any(":E1-cash-detail-rows:b:" in k for k in remaining)  # 删掉的行旧键被清
        assert f"wp:{WP}:E1-cash-detail-rows:a:endingFc" in remaining

    async def test_empty_workpaper_writes_nothing(self, db_session):
        assert await linkage_e1.save_e1_checklist_sources(db_session, uuid.uuid4(), 2025, WP) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(("health_status", "expected_status"), [("fresh", "linked"), ("stale", "failed")])
async def test_project_rebuild_reports_health_instead_of_false_success(monkeypatch, db_session,
                                                                        health_status, expected_status):
    pid = uuid.uuid4()

    async def find(_db, project_id):
        assert project_id == pid
        return [WP]

    async def save(_db, project_id, year, wp_id, _actor):
        assert (project_id, year, wp_id) == (pid, 2025, WP)
        return 3

    async def health(_db, wp_id, project_id, year):
        assert (wp_id, project_id, year) == (WP, pid, 2025)
        return {"status": health_status, "text": "E1 值来源待刷新" if health_status == "stale" else "已同步"}

    monkeypatch.setattr(linkage_e1, "find_e1_wp_ids", find)
    monkeypatch.setattr(linkage_e1, "save_e1_checklist_sources", save)
    monkeypatch.setattr(linkage_e1, "_source_health", health)
    result = await linkage_e1.run_e1_checklist_sources(db_session, pid, 2025)
    assert result["status"] == expected_status
    assert result["sources_written"] == 3
    if expected_status == "failed":
        assert "待刷新" in result["reason"]


class _IndependentSession:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("health_status", "expected"), [("fresh", 4), ("stale", None)])
async def test_on_e1_saved_commits_only_when_health_is_current(monkeypatch, health_status, expected):
    from app.core import database

    session = _IndependentSession()

    async def save(*_args):
        return 4

    async def health(*_args):
        return {"status": health_status, "reason": "过期"}

    monkeypatch.setattr(database, "async_session", lambda: session)
    monkeypatch.setattr(linkage_e1, "save_e1_checklist_sources", save)
    monkeypatch.setattr(linkage_e1, "_source_health", health)
    result = await linkage_e1.on_e1_saved(uuid.uuid4(), 2025, WP)
    assert result == expected
    assert (session.commits, session.rollbacks) == ((1, 0) if health_status == "fresh" else (0, 1))


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "commit_count", "rollback_count"), [
    ("linked", 1, 0), ("skipped", 1, 0), ("failed", 0, 1),
])
async def test_post_push_project_rebuild_uses_independent_transaction(monkeypatch, status, commit_count, rollback_count):
    from app.core import database

    session = _IndependentSession()

    async def run(*_args, **_kwargs):
        return {"wp_code": "E1", "status": status, "sources_written": 2}

    monkeypatch.setattr(database, "async_session", lambda: session)
    monkeypatch.setattr(linkage_e1, "run_e1_checklist_sources", run)
    result = await linkage_e1.rebuild_e1_sources(uuid.uuid4(), 2025)
    assert result["status"] == status
    assert (session.commits, session.rollbacks) == (commit_count, rollback_count)
