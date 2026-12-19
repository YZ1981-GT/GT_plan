"""D1 隔离样本逐表端到端核对（spec consol-note-d1-refresh-integrity 任务 4）。

在任务 1 的隔离基准（``tests._d1_baseline.d1_world``，SQLite 真表）上补一组代表性条目（两类票种原值、D1-3 客户、
D1-4 单项与组合、D1-5 分录、D1-7 备查簿、D1-8 贴现背书、D1-9 贴息、D1-10 监盘、D1-11 关联方、D1-12 质押、
D1-13 抽凭、D1-15 ECL、D1-16 转回与核销，外加 D1-10 / D1-14 的人工结论），然后全程走生产链路：

``linkage_d1.link_d1``（审定表同步 + CAS 写回 + 三个值来源记录器落库）→ 公式推送 ``run_and_commit``（真跑，
运行记录 ``detail.checks`` 由 ``d1_disclosure_extract.subject_checks`` 产出，含试算表勾稽）→
``d1_formula_instance.build_for_wp``（读页签 / 实例事实 / 值来源 / 运行记录）。

每张表核：实例条目覆盖元数据该表全部 id；值来源键与值；关键结果与手算一致（明细合计 = 审定表、单项 + 组合 =
坏账合计、转回 / 核销差异）；无计算表（D1A、D1-14）登记为无计算；人工结论与人工覆盖格在重算后不变。

只替换两处外部依赖：已审批调整分录组（本夹具不造调整表，返回空）与四表种子开关（关）。
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
import sqlalchemy as sa

from app.core.config import settings
from app.models.base import Base
from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
from app.routers.wp_surfaced_d1 import D1_NO_COMPUTATION_SHEETS, D1_SHARED_SHEETS
from app.services.formula_hub import d1_adjustment_bringin as bringin
from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import linkage_d1
from app.services.formula_hub.d1_value_bindings import CHECK_BINDINGS, REALTIME
from tests._d1_baseline import PROTECTED_CELL, PROTECTED_VALUE, YEAR, d1_world

# ── 样本 ────────────────────────────────────────────────────────────────────────
#
# 基准 sample 变体已有：D1-2 银行承兑（期初 131,550,200.96 → 期末 20,209,198.18）、审定表 bd-bank 人工坏账
# 3,800,000 / 4,010,000、gross-bank 期末 AJE 人工 1,000（protected=True）。下面补商业承兑与其余各表。

BANK_PRIOR, BANK_DECREASE = 131550200.96, 111341002.78       # 期末 20,209,198.18
COM_PRIOR, COM_INC, COM_DEC, COM_AJE = 500000.0, 300000.0, 200000.0, 10000.0  # 期末未审 600,000 / 审定 610,000


def _j(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


CAT_ROWS = [
    {"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": BANK_PRIOR, "currentIncrease": 0,
     "currentDecrease": BANK_DECREASE, "currentAje": 0, "currentRje": 0},
    {"rowId": "fixed-commercial", "category": "商业承兑汇票", "priorUnadjusted": COM_PRIOR, "currentIncrease": COM_INC,
     "currentDecrease": COM_DEC, "currentAje": COM_AJE, "currentRje": 0},
]
#: D1-4：单项（期初 30,000 + 计提 20,000 − 核销 8,000 = 42,000）与组合（20,000 + 10,000 − 转回 5,000 = 25,000），都是商承
BD_INDIVIDUAL = [{"rowId": "bd-ind-1", "label": "应收丙公司", "noteType": "商业承兑汇票", "priorUnadjusted": 30000,
                  "currentProvision": 20000, "currentWriteOff": 8000}]
BD_PORTFOLIO = [{"rowId": "bd-pf-1", "label": "商业承兑汇票组合", "noteType": "商业承兑汇票", "priorUnadjusted": 20000,
                 "currentProvision": 10000, "currentReversal": 5000}]

EXTRA_ENTRIES: dict[str, str] = {
    # D1-3 按客户：两户合计 = D1-2 合计（期初审定 132,050,200.96 / 期末审定 20,819,198.18）
    "D1-cust-rows": _j([
        {"rowId": "cust-a", "customerName": "甲公司", "priorUnadjusted": BANK_PRIOR, "currentDecrease": BANK_DECREASE},
        {"rowId": "cust-b", "customerName": "乙公司", "priorUnadjusted": COM_PRIOR, "currentIncrease": COM_INC,
         "currentDecrease": COM_DEC, "currentAje": COM_AJE},
    ]),
    "D1-bd-individual-rows": _j(BD_INDIVIDUAL),
    "D1-bd-portfolio-rows": _j(BD_PORTFOLIO),
    # D1-5：一借一贷 10,000，均为 AJE ⇒ 借贷平衡、AJE 合计 = Σ max(借, 贷) = 20,000
    "D1-entry-rows": _j([
        {"rowId": "en-1", "category": "AJE", "accountName": "应收票据", "debitAmount": 10000, "creditAmount": 0},
        {"rowId": "en-2", "category": "AJE", "accountName": "主营业务收入", "debitAmount": 0, "creditAmount": 10000},
    ]),
    # D1-7：上年收到已背书 300,000（年初余额 300,000、期末未到期背书 300,000）；本年收到质押 150,000
    "D1-memo-rows": _j({
        "bankRows": [{"rowId": "memo-1", "noteNumber": "N001", "amount": 300000, "receivedDate": "2024-06-01",
                      "status": "背书", "maturityDate": "2026-03-01", "transferDate": "2025-11-01", "isPledged": "否"}],
        "commercialRows": [{"rowId": "memo-2", "noteNumber": "N002", "amount": 150000, "receivedDate": "2025-03-01",
                            "status": "未到期", "maturityDate": "2026-02-01", "isPledged": "是"}],
    }),
    "D1-memo-cutoff-date": "2025-12-31",
    # D1-8：贴现 80,000（未终止确认）、背书 300,000
    "D1-endorse-discount-rows": _j([{"rowId": "dc-1", "billAmount": 80000, "isDerecognized": "否"}]),
    "D1-endorse-transfer-rows": _j([{"rowId": "tr-1", "billAmount": 300000}]),
    # D1-9：200,000 × 3.65% × 60 ÷ 365 = 1,200；账面 1,180 ⇒ 差异 20
    "D1-interest-rows": _j([{"rowId": "int-1", "noteType": "商业承兑汇票", "faceValue": 200000, "discountRate": 0.0365,
                             "discountDate": "2025-11-01", "maturityDate": "2025-12-31", "bookedInterest": 1180}]),
    # D1-10：两张票监盘合计 = D1-1 原值期末审定合计（含 gross-bank 人工 AJE 1,000）
    "D1-inventory-rows": _j([{"rowId": "inv-1", "amount": 20210198.18}, {"rowId": "inv-2", "amount": 610000}]),
    # D1-11：期初 100,000 + 借 50,000 − 贷 30,000 = 120,000，坏账 6,000 ⇒ 账面价值 114,000
    "D1-rp-rows": _j([{"rowId": "rp-1", "partyName": "关联方丁公司", "openingBalance": 100000, "debitOccurrence": 50000,
                       "creditOccurrence": 30000, "badDebtProvision": 6000, "postHonored": 20000}]),
    "D1-pledge-rows": _j([{"rowId": "pl-1", "drawer": "乙公司", "noteAmount": 150000, "pledgeAmount": 150000}]),
    # D1-13：两笔已核对 400,000，其中 100,000 未核实 ⇒ 存在性例外 25% > 5%
    "D1-sampling-vouching-rows": _j([
        {"rowId": "sv-1", "amount": 300000, "creditAmount": 100000, "existenceCheck": "已核实",
         "accuracyCheck": "一致", "appropriatenessCheck": "恰当"},
        {"rowId": "sv-2", "amount": 100000, "creditAmount": 0, "existenceCheck": "未核实",
         "accuracyCheck": "一致", "appropriatenessCheck": "恰当"},
    ]),
    # D1-15：单项 100,000 × 42% = 42,000、组合 500,000 × 5% = 25,000；实际计提与 D1-4 同名行一致
    "D1-ecl-individual-rows": _j([{"id": "ecl-1", "debtor": "应收丙公司", "balance": 100000, "lossRate": 0.42,
                                   "actualProvision": 42000}]),
    "D1-ecl-portfolio-rows": _j([{"id": "ecl-2", "debtor": "商业承兑汇票组合", "balance": 500000, "lossRate": 0.05,
                                  "actualProvision": 25000}]),
    # D1-16：转回 5,000（原计提 20,000）= D1-4 本期转回；核销 8,000 = D1-4 本期核销
    "D1-writeoff-reversal-rows": _j([{"id": "rv-1", "unitName": "商业承兑汇票组合", "reversalAmount": 5000,
                                      "priorProvisionAmount": 20000}]),
    "D1-writeoff-writeoff-rows": _j([{"id": "wo-1", "unitName": "应收丙公司", "writeoffAmount": 8000}]),
}

#: 人工结论（item → (remark, conclusion)）：D1-10 监盘结论 / 说明、D1-14 段落与结论、D1-1 审定表结论
MANUAL_CONCLUSIONS: dict[str, tuple[str | None, str | None]] = {
    "D1-inventory-recon-conclusion": (None, "相符"),
    "D1-inventory-conclusion": ("监盘未见异常，账实相符。", None),
    "D1-policy-overview-left": ("按信用风险特征组合计提。", None),
    "D1-policy-change-flag": (None, "否"),
    "D1-policy-conclusion": ("政策与上年一致。", "合理"),
    "D1-adj-rows": (None, "审定表结论：经审计调整后可以确认"),  # 被 link_d1 重写 remark 的条目也带人工结论
}


# ── 世界 ────────────────────────────────────────────────────────────────────────


async def _upsert(env, item: str, *, remark: str | None = None, conclusion: str | None = None,
                  keep_remark: bool = False) -> None:
    async with env.factory() as db:
        hit = (await db.execute(sa.text("SELECT id FROM checklist_responses WHERE wp_id = :w AND item_id = :i"),
                                {"w": str(env.wp_id), "i": item})).first()
        if hit:
            sets = "conclusion = :c" + ("" if keep_remark else ", remark = :r")
            await db.execute(sa.text(f"UPDATE checklist_responses SET {sets} WHERE id = :id"),
                             {"c": conclusion, "r": remark, "id": hit[0]})
        else:
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, conclusion, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :c, :t)"
            ), {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.wp_id), "i": item, "r": remark,
                "c": conclusion, "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()


async def seed_sample(env) -> None:
    """在基准世界上补本文件的样本（D1-2 换成两类票种；其余条目新增；人工结论写 conclusion / remark）。"""
    await _upsert(env, linkage_d1.CAT_ROWS_KEY, remark=_j(CAT_ROWS))
    await env.seed_entries(EXTRA_ENTRIES)
    for item, (remark, conclusion) in MANUAL_CONCLUSIONS.items():
        await _upsert(env, item, remark=remark, conclusion=conclusion, keep_remark=item == linkage_d1.ADJ_ROWS_KEY)
    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[FormulaValueRun.__table__, FormulaValueProvenance.__table__]))
        await db.commit()


def isolate_external(monkeypatch) -> None:
    """本夹具不造调整分录表、不开四表种子：已审批分录组返回空、种子开关关（其余全走生产实现）。"""
    async def no_groups(*_a, **_k):
        return []

    monkeypatch.setattr(bringin, "load_approved_groups", no_groups)
    monkeypatch.setattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False, raising=False)


async def link(env) -> dict[str, Any]:
    """统一刷新的「底稿表间关联」一步：审定表同步 + CAS 写回 + 值来源三个记录器落库。"""
    async with env.factory() as db:
        result = await linkage_d1.link_d1(db, env.pid, YEAR, env.wp_id)
        await db.commit()
    return result


ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})


async def build_instances(env) -> list[dict[str, Any]]:
    async def sheets(_db, _wp):
        return ALL_SHEETS

    async with env.factory() as db:
        return await fi.build_for_wp(db, env.wp_id, env.pid, sheet_loader=sheets)


async def values_of(env) -> dict[str, Any]:
    async with env.factory() as db:
        return await fi._read_wp_values(db, env.pid, YEAR, env.wp_id)


async def _rows(env) -> dict[str, tuple[str | None, str | None]]:
    async with env.factory() as db:
        rows = (await db.execute(sa.text("SELECT item_id, remark, conclusion FROM checklist_responses WHERE wp_id = :w"),
                                 {"w": str(env.wp_id)})).all()
    return {r[0]: (r[1], r[2]) for r in rows}


@dataclass
class Sample:
    env: Any
    before: dict[str, tuple[str | None, str | None]]
    link_result: dict[str, Any]
    push_result: Any
    values: dict[str, Any]       # 值来源（键去掉 ``wp:{wp_id}:`` 前缀）
    raw_values: dict[str, Any]   # 值来源原键
    entries: dict[str, dict[str, Any]]
    checks: dict[str, dict[str, Any]]


async def _observe(env) -> tuple[dict[str, Any], dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    raw = await values_of(env)
    prefix = f"wp:{env.wp_id}:"
    entries = {e["id"]: e for e in await build_instances(env)}
    run = (await env.runs())[-1]
    checks = {c["check_id"]: c for c in run.detail.get("checks", ())}
    return {k.removeprefix(prefix): v for k, v in raw.items()}, raw, entries, checks


@pytest.fixture
async def sample(monkeypatch):
    async with d1_world(monkeypatch, "sample", protected=True) as env:
        await seed_sample(env)
        isolate_external(monkeypatch)
        before = await _rows(env)
        link_result = await link(env)
        push_result = await env.push(codes=["D1"])
        values, raw, entries, checks = await _observe(env)
        yield Sample(env, before, link_result, push_result, values, raw, entries, checks)


# ── 期望值（手算；样本数见上方注释） ───────────────────────────────────────────────

GROSS_BANK_END = 20209198.18            # 131,550,200.96 − 111,341,002.78
GROSS_TOTAL_AUD = 20820198.18           # 银承 20,209,198.18 + 人工 AJE 1,000 + 商承审定 610,000
BD_TOTAL_AUD = 4077000.0                # 银承人工 4,010,000 + 商承（D1-4 单项 42,000 + 组合 25,000）
NET_TOTAL_AUD = 16743198.18             # 20,820,198.18 − 4,077,000

#: 表 → {值来源键（去前缀）: 手算值}
EXPECTED_VALUES: dict[str, dict[str, float]] = {
    "D1-1": {
        "D1-adj-rows:gross-bank:prior-unadj": 131550200.96,
        "D1-adj-rows:gross-bank:current-unadj": GROSS_BANK_END,
        "D1-adj-rows:gross-bank:current-aje": PROTECTED_VALUE,         # 人工覆盖格（S2）
        "D1-adj-rows:gross-bank:current-aud": 20210198.18,
        "D1-adj-rows:gross-commercial:current-unadj": 600000,           # 500,000 + 300,000 − 200,000
        "D1-adj-rows:gross-commercial:current-aje": 10000,
        "D1-adj-rows:gross-commercial:current-aud": 610000,
        "D1-adj-rows:gross-commercial:change": 110000,                  # 610,000 − 500,000
        "D1-adj-rows:gross-commercial:change-rate": 0.22,
        "D1-adj-rows:bd-bank:prior-unadj": 3800000,                     # 人工坏账，D1-4 银承为 0 也不跟随
        "D1-adj-rows:bd-bank:current-unadj": 4010000,
        "D1-adj-rows:bd-commercial:prior-unadj": 50000,                 # D1-4 期初 30,000 + 20,000
        "D1-adj-rows:bd-commercial:current-unadj": 67000,               # D1-4 期末 42,000 + 25,000
        "D1-adj-summary:net-commercial:current-aud": 543000,            # 610,000 − 67,000
        "D1-adj-summary:total-gross:current-aud": GROSS_TOTAL_AUD,
        "D1-adj-summary:total-bd:current-aud": BD_TOTAL_AUD,
        "D1-adj-summary:total-net:current-aud": NET_TOTAL_AUD,
        "D1-adj-summary:total-net:prior-aud": 128200200.96,             # 132,050,200.96 − 3,850,000
    },
    "D1-2": {
        "D1-cat-rows:fixed-bank:row": GROSS_BANK_END,
        "D1-cat-rows:fixed-commercial:row": 600000,
        "D1-cat-rows:fixed-commercial:current-aud": 610000,
        "D1-cat-rows:_aggregate:prior-unadj": 132050200.96,
        "D1-cat-rows:_aggregate:current-unadj": 20809198.18,
        "D1-cat-rows:_aggregate:current-aud": 20819198.18,
    },
    "D1-3": {
        "D1-cust-rows:cust-b:current-balance": 600000,
        "D1-cust-rows:cust-b:current-aud": 610000,
        "D1-cust-rows:_aggregate:prior-aud": 132050200.96,
        "D1-cust-rows:_aggregate:current-aud": 20819198.18,
    },
    "D1-4": {
        "D1-bd-individual-rows:bd-ind-1:row": 42000,                    # 30,000 + 20,000 − 8,000
        "D1-bd-portfolio-rows:bd-pf-1:row": 25000,                      # 20,000 + 10,000 − 5,000
        "D1-bd-total:_aggregate:prior-unadj": 50000,
        "D1-bd-total:_aggregate:current-unadj": 67000,
        "D1-bd-total:_aggregate:current-aud": 67000,
        "D1-bd-total:_aggregate:net-provision": 25000,                  # 本期计提 30,000 − |转回 5,000|
        "D1-bd-notetype:commercial:current-unadj": 67000,
        "D1-bd-notetype:bank:current-unadj": 0,
    },
    "D1-5": {
        "D1-entry-rows:_aggregate:debitTotal": 10000, "D1-entry-rows:_aggregate:creditTotal": 10000,
        "D1-entry-rows:_aggregate:balanceDiff": 0, "D1-entry-rows:_aggregate:isBalanced": 1,
        "D1-entry-rows:_aggregate:ajeTotal": 20000, "D1-entry-rows:_aggregate:rjeTotal": 0,
    },
    "D1-7": {
        "D1-memo-rows:memo-1:beginningBalance": 300000,                 # 2024 年收到 < 截止年 2025
        "D1-memo-rows:memo-1:currentEndorsed": 300000,
        "D1-memo-rows:memo-1:endingBalance": 0,
        "D1-memo-rows:memo-1:unexpiredEndorsedDiscounted": 300000,      # 到期 2026-03-01 ≥ 截止、流转 < 到期
        "D1-memo-rows:memo-2:currentReceived": 150000,
        "D1-memo-rows:memo-2:endingBalance": 150000,
        "D1-memo-rows:memo-2:unexpiredEndorsedDiscounted": 0,
    },
    "D1-8": {
        "D1-endorse-total:_aggregate:discountTotal": 80000,
        "D1-endorse-total:_aggregate:discountNotDerecognized": 80000,
        "D1-endorse-total:_aggregate:endorseTransferTotal": 300000,
    },
    "D1-9": {
        "D1-interest-rows:int-1:discountDays": 60,
        "D1-interest-rows:int-1:calculatedInterest": 1200,              # 200,000 × 3.65% × 60 ÷ 365
        "D1-interest-rows:int-1:difference": 20,
        "D1-interest-rows:_aggregate:diffCount": 1,
    },
    "D1-10": {"D1-inventory-rows:_aggregate:sumAmount": GROSS_TOTAL_AUD},
    "D1-11": {
        "D1-rp-rows:rp-1:closingBalance": 120000,                       # 100,000 + 50,000 − 30,000
        "D1-rp-rows:rp-1:bookValue": 114000,
        "D1-rp-rows:_aggregate:postHonored": 20000,
    },
    "D1-12": {
        "D1-pledge-rows:_aggregate:noteAmountTotal": 150000,
        "D1-pledge-rows:_aggregate:pledgeRatio": round(150000 / NET_TOTAL_AUD, 4),
        "D1-pledge-rows:_aggregate:isPledgeWarning": 0,
    },
    "D1-13": {
        "D1-sampling-vouching-rows:_aggregate:checkedCount": 2,
        "D1-sampling-vouching-rows:_aggregate:checkedAmountTotal": 400000,
        "D1-sampling-vouching-rows:_aggregate:existenceExceptionRate": 0.25,   # 100,000 ÷ 400,000
        "D1-sampling-vouching-rows:_aggregate:debitInspectionRatio": 1.3333,   # 400,000 ÷ D1-2 本期增加 300,000
        "D1-sampling-vouching-rows:_aggregate:creditInspectionRatio": 0.0009,  # 100,000 ÷ 111,541,002.78
    },
    "D1-15": {
        "D1-ecl-individual-rows:ecl-1:shouldProvision": 42000,          # 100,000 × 42%
        "D1-ecl-individual-rows:ecl-1:pulledFromD14": 42000,            # D1-4「应收丙公司」期末审定
        "D1-ecl-portfolio-rows:ecl-2:pulledFromD14": 25000,
        "D1-ecl-total:_aggregate:shouldProvision": 67000,
        "D1-ecl-total:_aggregate:difference": 0,
    },
    "D1-16": {
        "D1-writeoff-reversal-rows:rv-1:reversalAmount": 5000,
        "D1-writeoff-total:_aggregate:reversalTotal": 5000,
        "D1-writeoff-total:_aggregate:priorProvisionTotal": 20000,
        "D1-writeoff-total:_aggregate:writeoffTotal": 8000,
    },
    "附注国企": {
        "D1-note-category-summary:cat-commercial:endBalance": 610000,
        "D1-note-category-summary:cat-commercial:endProvision": 67000,
        "D1-note-category-summary:cat-commercial:endBookValue": 543000,
        "D1-note-category-summary:cat-bank:endProvision": 4010000,      # 附注跟审定表人工值
        "D1-note-movement-rows:mv-total:endBalance": 67000,
        "D1-note-pledged-rows:_aggregate:pledgedAmount": 150000,
        "D1-note-endorsed-rows:_aggregate:notDerecognizedAmount": 380000,  # 贴现未终止 80,000 + 背书 300,000
    },
}

#: 勾稽标识 → (ok, diff)：来自真跑推送的运行记录
EXPECTED_CHECKS: dict[str, tuple[bool, float | None]] = {
    "d1.provision_gap": (False, 4010000.0),           # 审定表坏账 4,077,000 − D1-4 67,000（银承坏账是人工值）
    "d1.prior_adjustment_not_rolled": (True, 0.0),
    "d1.writeoff_d14_vs_d16": (True, 0.0),            # D1-16 核销 8,000 − D1-4 核销 8,000
    "d1.gross_vs_d1_2": (True, 0.0),
    "d1.tb_check_current": (False, -2303711.97),      # 16,743,198.18 − (20,209,198.18 − 1,162,288.03)
    "d1.tb_check_prior": (False, -312867.75),         # 128,200,200.96 − (131,550,200.96 − 3,037,132.25)
    "d1.note_type_vs_subtotal": (True, 0.0),
    "d1.ecl_vs_d1_4": (True, 0.0),
    "d1.sampling_exceeds_tolerance": (False, None),   # 存在性例外 25% > 5%
    "d1.reversal_vs_d1_4": (True, 0.0),               # D1-16 转回 5,000 − D1-4 转回 5,000
    "d1.writeoff_vs_provision": (True, -22000.0),     # 核销 8,000 − 计提 30,000
    "d1.customer_vs_category": (True, 0.0),
    "d1.inventory_vs_book": (True, 0.0),              # 监盘 20,820,198.18 = 原值期末审定合计（到分）
    "d1.related_party_vs_adjudication": (True, -20700198.18),  # 120,000 − 20,820,198.18：关联方合计未超过原值合计（D-4）
    "d1.pledge_vs_memo": (True, 0.0),
    "d1.ecl_actual_vs_d1_4": (True, 0.0),
    "d1.reversal_exceeds_provision": (True, None),
    # 2026-12-16 136df2b0e D1 样板缺口修复：移植 3 条 REALTIME 勾稽到后端（备查簿核对 / 未到期背书贴现终止确认 / ECL 超重要性）；
    # 本 fixtures 的备查簿期末差异 −20,359,198.18（与 D1-2 明细账有差）、未到期分桶无差异
    "d1.memo_vs_ledger": (False, -20359198.18),
    "d1.unexpired_vs_derecognition": (True, 0.0),
}

META = fi.load_meta()
D1_SHEETS = ("D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企")
EXPANSIONS = {"noteType": ("bank", "commercial", "unclassified"),
              "agingSegment": ("within1", "y1to2", "y2to3", "y3to4", "y4to5", "over5")}


def _expected_ids(meta: dict[str, Any]) -> list[str]:
    sheet = D1_SHARED_SHEETS.get(meta["sheets"][0], meta["sheets"][0])
    keys = EXPANSIONS.get(meta.get("expand") or "", (None,))
    return [fi.stable_id(sheet, meta["id"], k) for k in keys]


def _has_value(e: dict[str, Any]) -> bool:
    return any(k in e for k in ("current_value", "current_values", "value_summary", "check_status"))


# ── 逐表：实例 / 来源 / 数值 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("sheet", D1_SHEETS)
async def test_sheet_instances_cover_meta_or_registered_no_computation(sample, sheet):
    metas = [m for m in META if sheet in m["sheets"]]
    if sheet in D1_NO_COMPUTATION_SHEETS:
        assert not metas, f"{sheet} 登记为无计算，元数据却有条目"
        assert not [i for i in sample.entries if f":{sheet}:" in i]
        return
    assert metas, f"{sheet} 既没有元数据条目，也没有登记为无计算（漏登记）"
    for meta in metas:
        for expected in _expected_ids(meta):
            assert expected in sample.entries, f"{sheet} 缺实例条目 {expected}"
            assert not sample.entries[expected].get("degraded")


def test_all_instances_unique_and_not_degraded(sample):
    expected = [i for meta in META for i in _expected_ids(meta)]
    assert sorted(sample.entries) == sorted(expected)
    assert not any(e.get("degraded") for e in sample.entries.values())


@pytest.mark.parametrize("sheet", list(EXPECTED_VALUES))
def test_sheet_value_sources_match_hand_computation(sample, sheet):
    for key, expected in EXPECTED_VALUES[sheet].items():
        assert key in sample.values, f"{sheet} 缺值来源 {key}"
        assert sample.values[key] == pytest.approx(expected, abs=0.005), key


def test_instance_values_read_back_from_value_sources(sample):
    """实例条目带的值 = 值来源库里同键的值（single / parts 两种形状）；没有值的条目各有说明，不造值。"""
    for e in sample.entries.values():
        if "value_key" in e:
            assert e["current_value"] == sample.raw_values[e["value_key"]], e["id"]
        for part in e.get("current_values") or ():
            assert part["value"] == sample.raw_values.get(part["value_key"]), e["id"]
    empty = {i: e.get("value_hint", {}).get("text") for i, e in sample.entries.items() if not _has_value(e)}
    expected_empty = {}
    for meta in META:
        for i in _expected_ids(meta):
            if i.endswith(":unclassified"):
                expected_empty[i] = "无未识别行"
            elif meta["id"] in REALTIME:
                expected_empty[i] = "页面计算"
    # 存在单项计提 ⇒ 分类表取数函数不取数、需手工填写；国企④组合明细没有账龄明细也没有分类表 ⇒ 宁缺勿造
    expected_empty.update({fi.stable_id("附注上市", "note.class-derived-columns"): "无记录",
                           fi.stable_id("附注上市", "note.soe-portfolio-subtotals"): "无记录"})
    assert empty == expected_empty


def test_key_instance_values(sample):
    e = sample.entries
    single = {
        "D1:D1-1:d1-1.gross-from-d1-2:bank": GROSS_BANK_END,
        "D1:D1-1:d1-1.gross-from-d1-2:commercial": 600000,
        "D1:D1-1:d1-1.bad-debt-from-d1-4:bank": 4010000,      # 人工值
        "D1:D1-1:d1-1.bad-debt-from-d1-4:commercial": 67000,  # 单项 42,000 + 组合 25,000
        "D1:D1-4:d1-4.net-provision": 25000,
        "D1:D1-5:d1-5.balance-check": 1,
        "D1:D1-8:d1-8.discount-not-derecognized": 80000,
        "D1:D1-10:d1-10.count-total": GROSS_TOTAL_AUD,
        "D1:D1-10:d1-10.book-balance": GROSS_TOTAL_AUD,
        "D1:D1-12:d1-12.pledge-warning": 0,
    }
    for i, v in single.items():
        assert e[i]["current_value"] == pytest.approx(v, abs=0.005), i
    parts = {
        "D1:D1-2:d1-2.total": [132050200.96, 20809198.18, 20819198.18],
        "D1:D1-3:d1-3.subtotal": [132050200.96, 20809198.18, 20809198.18, 20819198.18],
        "D1:D1-4:d1-4.subtotal": [50000, 67000, 67000],
        "D1:D1-4:d1-4.note-type-subtotal:commercial": [50000, 67000, 67000],
        "D1:D1-15:d1-15.total": [67000, 67000, 0],
        "D1:D1-16:d1-16.totals": [5000, 20000, 8000],
    }
    for i, v in parts.items():
        assert [p["value"] for p in e[i]["current_values"]] == pytest.approx(v, abs=0.005), i
    rows = {"D1:D1-1:d1-1.audited": 4, "D1:D1-2:d1-2.current-unadjusted": 2, "D1:D1-4:d1-4.current-unadjusted": 2,
            "D1:D1-9:d1-9.discount-interest": 1, "D1:D1-15:d1-15.pull-from-d1-4": 2}
    for i, n in rows.items():
        assert e[i]["value_summary"]["count"] == n, i


# ── 跨表勾稽：明细 = 审定表、单项 + 组合 = 坏账合计、转回 / 核销差异 ─────────────────────


def test_detail_totals_equal_adjudication(sample):
    v = sample.values
    # D1-2 合计期末未审 = 审定表原值小计期末未审；逐种类 = 审定表该种类
    assert v["D1-cat-rows:_aggregate:current-unadj"] == pytest.approx(v["D1-adj-summary:total-gross:current-unadj"])
    for slug, row in (("bank", "fixed-bank"), ("commercial", "fixed-commercial")):
        assert v[f"D1-cat-rows:{row}:row"] == pytest.approx(v[f"D1-adj-rows:gross-{slug}:current-unadj"])
    # D1-3 合计 = D1-2 合计（期初 / 期末审定）
    for f in ("prior-aud", "current-aud"):
        assert v[f"D1-cust-rows:_aggregate:{f}"] == pytest.approx(v[f"D1-cat-rows:_aggregate:{f}"])
    # 单项 + 组合 = D1-4 小计 = 按种类小计 = 审定表商承坏账（商承没有人工覆盖，跟随 D1-4）
    total = v["D1-bd-individual-rows:bd-ind-1:row"] + v["D1-bd-portfolio-rows:bd-pf-1:row"]
    assert total == v["D1-bd-total:_aggregate:current-unadj"] == v["D1-bd-notetype:commercial:current-unadj"] \
        == v["D1-adj-rows:bd-commercial:current-unadj"] == 67000
    # 审定表坏账合计 = 银承人工 + 商承跟随
    assert v["D1-adj-summary:total-bd:current-aud"] == 4010000 + total


def test_push_run_checks_match_hand_computation(sample):
    assert {k: (c["ok"], c["diff"]) for k, c in sample.checks.items()} == EXPECTED_CHECKS
    # 基线上不产出的勾稽：``d1.exceeds_materiality`` 属三态宁缺勿造——fixture 无「重要性水平」响应键
    # （``_materiality_threshold`` 遍历 key 含 materiality 的正值，取不到即不产出；见 d1_extra_checks）。
    # 显式登记，缺一条或突然多产出一条都打红。
    absent = set(CHECK_BINDINGS.values()) - set(sample.checks)
    assert absent == {"d1.exceeds_materiality"}, absent
    for meta_id, check_id in CHECK_BINDINGS.items():
        if check_id in absent:
            continue
        status = sample.entries[fi.stable_id(next(m for m in META if m["id"] == meta_id)["sheets"][0], meta_id)]
        assert status["check_status"]["ok"] == EXPECTED_CHECKS[check_id][0], meta_id
        assert status["check_status"]["diff"] == EXPECTED_CHECKS[check_id][1], meta_id


def test_check_messages_agree_with_verdict(sample):
    """一致的勾稽文字不写「不一致」（D1-16 核销曾两种情形共用一句「不一致」）；对不上的仍是告警原文。"""
    for c in sample.checks.values():
        if c["ok"]:
            assert "不一致" not in c["message"], c
    assert sample.checks["d1.writeoff_d14_vs_d16"]["message"] == "D1-4 本期核销 8,000.00 与 D1-16 核销区合计 8,000.00 一致"
    assert sample.push_result.warnings == [
        "D1：审定表坏账准备期末 4,077,000.00 与 D1-4 坏账准备合计 67,000.00 不一致（审定表坏账准备被人工改过），"
        "附注主表坏账准备按此列示，请在 D1-4 明细行选择票据种类"]


def test_inventory_check_compares_to_the_cent():
    """D1-10 / D1-11：审定表期末未审是浮点算出的（20,209,198.179999992），金额到分相同时判一致；差 1 分仍判不一致。"""
    from app.services.formula_hub import d1_extra_checks as x

    adj = [{"rowId": "gross-bank", "label": "银行承兑汇票", "source": "manual", "current-unadj": 131550200.96 - 111341002.78}]
    base = {linkage_d1.ADJ_ROWS_KEY: {"remark": _j(adj)}}
    for amount, ok in ((GROSS_BANK_END, True), (GROSS_BANK_END + 0.01, False)):
        responses = {**base, x.INVENTORY_ITEM: {"remark": _j([{"amount": amount}])},
                     x.RP_ITEM: {"remark": _j([{"openingBalance": amount}])}}
        got = {c["check_id"]: c["ok"] for c in x.extra_checks(responses)}
        assert got == {x.CHECK_INVENTORY: ok, x.CHECK_RELATED_PARTY: ok}, amount


def test_related_party_check_only_flags_excess_over_book():
    """D-4：D1-11 关联方合计 ≤ D1-1 原值期末审定合计即一致（关联方票据只是一部分），超出 1 分判不一致；差额仍是合计 − 原值。"""
    from app.services.formula_hub import d1_extra_checks as x

    adj = [{"rowId": "gross-bank", "label": "银行承兑汇票", "source": "manual", "current-unadj": 1000.0}]
    base = {linkage_d1.ADJ_ROWS_KEY: {"remark": _j(adj)}}
    for amount, ok, word in ((1000.01, False, "超过"), (1000.0, True, "未超过"), (999.99, True, "未超过"),
                             (120.0, True, "未超过"), (1000.004, True, "未超过")):
        responses = {**base, x.RP_ITEM: {"remark": _j([{"openingBalance": amount}])}}
        (c,) = [c for c in x.extra_checks(responses) if c["check_id"] == x.CHECK_RELATED_PARTY]
        assert c["ok"] is ok, amount
        assert c["diff"] == pytest.approx(amount - 1000.0, abs=0.005), amount  # 运行记录的差额按分取整
        assert f"D1-11 关联方合计期末余额 {amount:,.2f} {word} D1-1 原值期末审定合计 1,000.00" == c["message"], amount
        assert "不一致" not in c["message"]


# ── 人工结论与人工覆盖格：重算不覆盖 ────────────────────────────────────────────────


async def test_manual_conclusions_and_overrides_survive_relink_and_push(sample):
    env = sample.env
    written = set(sample.link_result["written"]) | set(sample.push_result.summary()["changed_items"])
    assert sample.link_result["status"] == "linked"
    for _ in range(2):  # 再关联两次 + 再推送一次：结论 / 人工值 / 值来源都不变
        assert (await link(env))["status"] == "unchanged"
    await env.push(codes=["D1"])
    after = await _rows(env)
    for item, (remark, conclusion) in MANUAL_CONCLUSIONS.items():
        assert after[item][1] == conclusion, item
        if item != linkage_d1.ADJ_ROWS_KEY:
            assert after[item][0] == remark, item
    # 关联 / 推送没写的条目原样（remark 与 conclusion 都不变）
    for item, pair in sample.before.items():
        if item not in written:
            assert after[item] == pair, item
    rows = {r["rowId"]: r for r in linkage_d1.deserialize_rows(after[linkage_d1.ADJ_ROWS_KEY][0])}
    row, field = PROTECTED_CELL
    assert rows[row][field] == PROTECTED_VALUE                      # 人工 AJE 1,000 未被派生 0 覆盖
    assert rows["bd-bank"]["current-unadj"] == 4010000             # 人工坏账未被 D1-4 银承 0 覆盖
    assert rows["bd-commercial"]["current-unadj"] == 67000          # 无人工值的格跟随 D1-4
    values, *_rest = await _observe(env)
    assert values == sample.values
