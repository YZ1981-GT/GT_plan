"""D1 单体隔离基准（spec consol-note-d1-refresh-integrity 任务 1；非测试模块，供任务 4 / 5 / 13 复用）。

沿用 :func:`tests._formula_push_env.make_env` 的 SQLite 真 ORM 环境（projects / disclosure_notes + 裸表
wp_index / working_paper / checklist_responses），另建 trial_balance。金额取建议书第一节【测试】安徽 2025 样本。

基准事实（``BASELINE_FACTS``）：年度 2025、国企单体模板、公司 001、试算表 1121 与 1231-01 两行、D1 底稿一张、
附注 八、4 三张表（主表、期末与期初分类表）、审定表一个人工保护格、资产负债表 BS-005 应收票据一行（= 试算表净额）。四表数据集版本、科目映射和调整审批状态
不在本夹具内造：试算表行直接给审定数；调整审批的六种情形见 ``tests/test_trial_balance.py``（任务 2）。

变体：
* ``sample``：主表准备 4,010,000 / 3,800,000，分类表与试算表准备 1,162,288.03 / 3,037,132.25 ⇒ 主表−分类账面价值
  期末 −2,847,711.97、期初 −762,867.75；试算表 = 分类表、D1-1 = 主表。
* ``consistent``：三方一致（分类表与试算表准备改为主表口径）。
* ``no_business``：附注章节 ``is_empty``（本期无业务）。
* ``zero``：附注、试算表、D1 全为 0（已记录的零值）；加 ``zero_confirmed=True`` = 编制人已勾选「本期确认无业务」。
* ``missing``：有附注，但没有试算表行、资产负债表行，也没有 D1 底稿（缺数）。
"""
from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.models.audit_platform_models import AccountCategory, TrialBalance
from app.models.core import Project
from app.models.report_models import ContentType, DisclosureNote, FinancialReport, FinancialReportType, NoteStatus
from tests._formula_push_env import YEAR, make_env

SECTION = "八、4"
MAIN = "应收票据分类"
END = "按坏账准备计提方法分类披露应收票据（期末数）"
OPENING = "按坏账准备计提方法分类披露应收票据（续：期初数）"
#: 审定表人工保护格（D1-1 原值 · 银行承兑汇票 · 期末审计调整）：存储值 ≠ 快照 ⇒ 页面与推送都按人工值显示
PROTECTED_CELL = ("gross-bank", "current-aje")
#: 资产负债表应收票据行次（报表引擎已存结果 financial_report）
BS_ROW = "BS-005"
PROTECTED_VALUE = 1000.0

BASELINE_FACTS: dict[str, Any] = {
    "year": YEAR, "template_type": "soe", "report_scope": "standalone", "company_code": "001",
    "tb_codes": ("1121", "1231-01"), "wp_code": "D1", "note_section": SECTION,
    "note_tables": (MAIN, END, OPENING), "protected_cell": PROTECTED_CELL,
    "not_in_fixture": ("四表数据集版本", "科目映射", "调整审批状态（见 tests/test_trial_balance.py）"),
}

_D = Decimal
_SAMPLE = {
    "gross": (_D("131550200.96"), _D("20209198.18")),          # 期初、期末原值（三方相同）
    "main_provision": (_D("3800000.00"), _D("4010000.00")),    # 主表 / D1-1
    "category_provision": (_D("3037132.25"), _D("1162288.03")),  # 分类表 / 试算表 1231-01
}


def note_table_data(main_values: dict, end_values: dict, opening_values: dict) -> dict:
    """国企 八、4 三张表，各一行合计（与 tests/test_deliverable_note_consistency._d1_note_data 同形）。"""
    metrics = [("balance", "账面余额"), ("provision", "坏账准备"), ("book_value", "账面价值")]
    columns = [{"key": "label", "label": "类别", "is_label": True},
               *[{"key": k, "label": label, "kind": "amount"} for k, label in metrics]]
    return {
        "_source": "workpaper",
        "_sub_table_columns": {
            MAIN: [{"key": "label", "label": "票据种类", "is_label": True},
                   *[{"key": f"{p}_{k}", "label": label, "kind": "amount", "group": period}
                     for p, period in (("end", "期末数"), ("prior", "期初数")) for k, label in metrics]],
            END: columns, OPENING: columns,
        },
        "sub_table_data": {
            MAIN: [{"label": "合计", "is_total": True, **main_values}],
            END: [{"label": "合计", "is_total": True, **end_values}],
            OPENING: [{"label": "合计", "is_total": True, **opening_values}],
        },
    }


def _amounts(variant: str) -> tuple[tuple[_D, _D], tuple[_D, _D], tuple[_D, _D]]:
    if variant == "zero":
        z = (_D("0"), _D("0"))
        return z, z, z
    gross, main = _SAMPLE["gross"], _SAMPLE["main_provision"]
    category = main if variant == "consistent" else _SAMPLE["category_provision"]
    return gross, main, category


def baseline_note(variant: str) -> dict:
    """金额存成定点字符串（与样本 ``_two_period_sample`` 同形，避免二进制浮点误差）。"""
    (g0, g1), (m0, m1), (c0, c1) = _amounts(variant)
    s = str
    return note_table_data(
        {"end_balance": s(g1), "end_provision": s(m1), "end_book_value": s(g1 - m1),
         "prior_balance": s(g0), "prior_provision": s(m0), "prior_book_value": s(g0 - m0)},
        {"balance": s(g1), "provision": s(c1), "book_value": s(g1 - c1)},
        {"balance": s(g0), "provision": s(c0), "book_value": s(g0 - c0)},
    )


def baseline_d1_entries(variant: str, *, protected: bool = False) -> dict[str, str]:
    """D1 底稿条目：D1-2 票种行驱动原值，审定表 bd-bank 行给坏账（= 主表口径）。

    ``protected=True`` 时给 ``PROTECTED_CELL`` 写人工值并留派生快照 0（S2 = 人工覆盖）。
    """
    (g0, g1), (m0, m1), _c = _amounts(variant)
    cat = [{"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": float(g0),
            "currentIncrease": 0, "currentDecrease": float(g0 - g1), "currentAje": 0, "currentRje": 0}]
    gross_row: dict[str, Any] = {"rowId": "gross-bank", "label": "银行承兑汇票", "source": "detail"}
    if protected:
        gross_row[PROTECTED_CELL[1]] = PROTECTED_VALUE
        gross_row["derivedSnapshot"] = {PROTECTED_CELL[1]: 0}
    adj = [gross_row, {"rowId": "bd-bank", "label": "银行承兑汇票", "source": "manual",
                       "prior-unadj": float(m0), "current-unadj": float(m1)}]
    return {"D1-cat-rows": json.dumps(cat, ensure_ascii=False),
            "D1-adj-rows": json.dumps(adj, ensure_ascii=False)}


def zero_confirmation_entry(confirmed: bool = True) -> dict[str, str]:
    """D1-1「本期确认无业务（金额为 0）」条目（D-2；键与形状同前端 d1ZeroConfirmation.ts）。"""
    from app.services.d1_note_export_confirmation import D1_ZERO_CONFIRMED_ITEM

    return {D1_ZERO_CONFIRMED_ITEM: json.dumps(
        {"confirmed": confirmed, "confirmedBy": "编制人甲", "confirmedAt": "2026-12-15T10:00:00Z"},
        ensure_ascii=False)}


@asynccontextmanager
async def d1_world(monkeypatch, variant: str = "sample", *, protected: bool = False, zero_confirmed: bool = False):
    """隔离世界：项目（国企单体）+ 试算表 + D1 底稿与条目 + 附注 八、4。yield ``Env``（多了 ``d1_wp_id``）。

    ``zero_confirmed=True`` 另写 D1-1「本期确认无业务」勾选（任一变体都可，非零变体即「确认与金额矛盾」）。
    """
    from app.services.report_freshness import CALC_VERSION

    async with make_env(monkeypatch, extra_tables=(TrialBalance.__table__, FinancialReport.__table__)) as e:
        (g0, g1), _m, (c0, c1) = _amounts(variant)
        async with e.factory() as db:
            # ORM 更新：SQLite 下 UUID 列存 32 位无连字符，裸 SQL 用 str(uuid) 匹配不上
            await db.execute(sa.update(Project).where(Project.id == e.pid).values(
                template_type="soe", report_scope="standalone", amount_unit="yuan"))
            if variant != "missing":
                for code, category, ending, opening in (("1121", AccountCategory.asset, g1, g0),
                                                        ("1231-01", AccountCategory.asset, c1, c0)):
                    db.add(TrialBalance(project_id=e.pid, year=YEAR, company_code="001",
                                        standard_account_code=code, account_name=code, account_category=category,
                                        unadjusted_amount=ending, aje_adjustment=_D("0"), rje_adjustment=_D("0"),
                                        wp_adjustment=_D("0"), audited_amount=ending, opening_balance=opening))
                # 报表引擎已存结果：资产负债表应收票据 = 试算表 1121 − 1231-01（当前计算版本、未过期）
                db.add(FinancialReport(project_id=e.pid, year=YEAR, report_type=FinancialReportType.balance_sheet,
                                       row_code=BS_ROW, row_name="应收票据", current_period_amount=g1 - c1,
                                       prior_period_amount=g0 - c0, calc_version=CALC_VERSION, is_stale=False))
            db.add(DisclosureNote(project_id=e.pid, year=YEAR, note_section=SECTION, section_title="应收票据",
                                  content_type=ContentType.table, table_data=baseline_note(variant),
                                  status=NoteStatus.draft, is_empty=variant == "no_business"))
            e.d1_wp_id = None
            if variant != "missing":
                idx, wp = uuid.uuid4(), uuid.uuid4()
                await db.execute(sa.text("INSERT INTO wp_index (id, project_id, wp_code) VALUES (:i, :p, 'D1')"),
                                 {"i": str(idx), "p": str(e.pid)})
                await db.execute(sa.text("INSERT INTO working_paper (id, project_id, wp_index_id) VALUES (:w, :p, :i)"),
                                 {"w": str(wp), "p": str(e.pid), "i": str(idx)})
                e.d1_wp_id = wp
            await db.commit()
        if e.d1_wp_id is not None:
            e.wp_id = e.d1_wp_id  # Env.seed_entries 写 self.wp_id
            await e.seed_entries({**baseline_d1_entries(variant, protected=protected),
                                  **(zero_confirmation_entry() if zero_confirmed else {})})
        yield e
