"""D1 附注子表勾稽与资产负债表同期对照（spec consol-note-d1-refresh-integrity 任务 5 / R2.1、R2.2）。

在 ``tests._d1_baseline.d1_world``（SQLite 真表、生产读取链）上把附注 八、4 补齐为完整子表（表名、列键同
``d1NoteSectionMap.ts`` 与国企附注模板），断言：
- 单项 / 组合明细合计 = 分类表「按单项 / 按组合计提坏账准备」行（F4-4、F4-5）；
- 坏账准备变动表期末 / 期初 = 主表坏账准备合计（F4-6、F4-6a）；
- 重要核销合计 ≤ 本期实际核销（F4-24）；
- 一致样本 0 误报；表在但缺合计 / 缺行 / 缺金额报 unknown；表被排除或不在附注里不报；
- 输入在已存附注里 ⇒ 改值即改确认摘要；旧路径（不带导出快照）与快照给出同一组结论；
- 资产负债表应收票据（报表引擎已存结果）vs 试算表 1121−1231-01：一致不报，不同报差额，过期 / 行名不符报 unknown。
"""
from __future__ import annotations

import copy
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.models.report_models import DisclosureNote, FinancialReport
from app.services import d1_note_export_confirmation as service
from app.services.d1_note_table_consistency import check_d1_note_related_tables
from app.services.deliverable_note_consistency import check_note_consistency
from tests._d1_baseline import END, OPENING, SECTION, YEAR, baseline_note, d1_world

INDIVIDUAL = "按单项计提坏账准备的应收票据"
PORTFOLIO = "按组合计提坏账准备的应收票据"
MOVEMENT = "本期计提、收回或转回的应收票据坏账准备情况"
WRITEOFF_TOTAL = "本期实际核销的应收票据"
WRITEOFF_DETAIL = "重要的应收票据核销情况"
_D = Decimal


def _cols(*keys):
    return [{"key": "label", "label": "项目", "is_label": True}, *[{"key": k, "label": k} for k in keys]]


def _add(td, name, keys, rows):
    td["_sub_table_columns"][name] = _cols(*keys)
    td["sub_table_data"][name] = rows


def full_soe_note(variant: str) -> dict:
    """基准附注 + 分类表单项 / 组合行 + 单项、组合、变动、核销四类子表，彼此一致（各表合计照基准不变）。"""
    td = baseline_note(variant)
    single = {END: (_D("1000000.00"), _D("500000.00")), OPENING: (_D("2000000.00"), _D("1000000.00"))}
    for name in (END, OPENING):
        total = td["sub_table_data"][name][-1]
        bal, prov = single[name]
        rest_bal, rest_prov = _D(total["balance"]) - bal, _D(total["provision"]) - prov
        td["sub_table_data"][name] = [
            {"label": "按单项计提坏账准备", "balance": str(bal), "provision": str(prov), "book_value": str(bal - prov)},
            {"label": "按组合计提坏账准备", "balance": str(rest_bal), "provision": str(rest_prov),
             "book_value": str(rest_bal - rest_prov)},
            total,
        ]
    end_portfolio = td["sub_table_data"][END][1]
    _add(td, INDIVIDUAL, ("balance", "provision"), [
        {"label": "甲公司", "balance": "1000000.00", "provision": "500000.00"},
        {"label": "合计", "balance": "1000000.00", "provision": "500000.00", "is_total": True}])
    _add(td, PORTFOLIO, ("balance", "provision"), [
        {"label": "商业承兑汇票小计：", "balance": "0", "provision": "0", "is_total": True},
        {"label": "银行承兑汇票小计：", "balance": end_portfolio["balance"], "provision": end_portfolio["provision"],
         "is_total": True},
        {"label": "1年以内", "balance": end_portfolio["balance"], "provision": end_portfolio["provision"]},
        {"label": "合计", "balance": end_portfolio["balance"], "provision": end_portfolio["provision"], "is_total": True}])
    main = td["sub_table_data"]["应收票据分类"][0]
    _add(td, MOVEMENT, ("prior_balance", "provision", "end_balance"), [
        {"label": "合计", "prior_balance": main["prior_provision"], "provision": "0", "end_balance": main["end_provision"],
         "is_total": True}])
    _add(td, WRITEOFF_TOTAL, ("amount",), [{"label": "实际核销的应收票据", "amount": "30000.00"}])
    _add(td, WRITEOFF_DETAIL, ("amount",), [
        {"label": "乙公司", "amount": "20000.00"}, {"label": "丙公司", "amount": "10000.00"},
        {"label": "合计", "amount": "30000.00", "is_total": True}])
    return td


def _total(td, name):
    return td["sub_table_data"][name][-1]


async def _set_note(env, td):
    async with env.factory() as db:
        await db.execute(sa.update(DisclosureNote).where(DisclosureNote.project_id == env.pid)
                         .values(table_data=td))
        await db.commit()


async def _snapshot(env):
    async with env.factory() as db:
        return await service.capture_d1_note_export_snapshot(db, project_id=env.pid, year=YEAR, entrypoint="t5b")


def _related(findings):
    keep = {"individual_vs_class", "portfolio_vs_class", "movement_vs_main", "writeoff_detail_vs_total"}
    return [f for f in findings if f.get("comparison") in keep]


async def test_consistent_full_note_has_no_findings(monkeypatch):
    async with d1_world(monkeypatch, "consistent") as env:
        await _set_note(env, full_soe_note("consistent"))
        snap = await _snapshot(env)
    assert snap.d1_findings == []


async def test_sample_full_note_keeps_main_category_gap_and_adds_nothing(monkeypatch):
    async with d1_world(monkeypatch, "sample") as env:
        await _set_note(env, full_soe_note("sample"))
        snap = await _snapshot(env)
    assert [f for f in snap.d1_findings if f.get("comparison")] == []
    gaps = {(f["period"], f["metric"]): f["difference"] for f in snap.d1_findings}
    assert gaps[("期末", "账面价值")] == "-2847711.97" and gaps[("期初", "账面价值")] == "-762867.75"


async def test_related_differences_are_reported_in_cents(monkeypatch):
    td = full_soe_note("sample")
    _total(td, INDIVIDUAL)["provision"] = "499000.00"
    _total(td, MOVEMENT)["end_balance"] = "4000000.00"
    _total(td, WRITEOFF_DETAIL)["amount"] = "40000.00"
    before = copy.deepcopy(td)
    async with d1_world(monkeypatch, "sample") as env:
        await _set_note(env, td)
        snap = await _snapshot(env)
    got = {(f["comparison"], f["period"], f["metric"]): (f["main_amount"], f["category_amount"], f["difference"])
           for f in _related(snap.d1_findings)}
    assert got == {
        ("individual_vs_class", "期末", "坏账准备"): ("499000.00", "500000.00", "-1000.00"),
        ("movement_vs_main", "期末", "坏账准备"): ("4000000.00", "4010000.00", "-10000.00"),
        ("writeoff_detail_vs_total", "本期", "核销金额"): ("40000.00", "30000.00", "10000.00"),
    }
    writeoff, = [f for f in snap.d1_findings if f.get("comparison") == "writeoff_detail_vs_total"]
    assert writeoff["status"] == "difference" and writeoff["reason"] == "重要核销合计超过本期实际核销金额"
    assert writeoff["category_table"] == "本期实际核销的应收票据「实际核销的应收票据」行"
    assert td == before  # 只读


def test_important_writeoff_below_total_is_not_a_finding():
    td = full_soe_note("sample")
    _total(td, WRITEOFF_DETAIL)["amount"] = "20000.00"
    assert check_d1_note_related_tables(td, "soe", SECTION) == []


def test_missing_total_row_value_or_class_row_is_unknown_not_zero():
    td = full_soe_note("sample")
    td["sub_table_data"][INDIVIDUAL].pop()                       # 单项表没有合计行
    _total(td, PORTFOLIO)["provision"] = None                    # 组合表合计坏账准备没填
    td["sub_table_data"][END] = [r for r in td["sub_table_data"][END] if r["label"] != "按组合计提坏账准备"]
    findings = check_d1_note_related_tables(td, "soe", SECTION)
    reasons = {(f["comparison"], f["metric"]): f["reason"] for f in findings}
    assert all(f["status"] == "unknown" and f["difference"] is None for f in findings)
    assert reasons == {
        ("individual_vs_class", "账面余额"): f"{INDIVIDUAL}：缺少合计行",
        ("individual_vs_class", "坏账准备"): f"{INDIVIDUAL}：缺少合计行",
        ("portfolio_vs_class", "账面余额"): f"{END}：缺少「按组合计提坏账准备」行",
        ("portfolio_vs_class", "坏账准备"): f"{PORTFOLIO}：缺少有效合计金额；{END}：缺少「按组合计提坏账准备」行",
    }


def test_excluded_or_absent_tables_are_not_applicable():
    td = full_soe_note("sample")
    _total(td, MOVEMENT)["end_balance"] = "1.00"
    _total(td, WRITEOFF_DETAIL)["amount"] = "99999.00"
    td["_export_disabled_sub_tables"] = [MOVEMENT]
    del td["sub_table_data"][WRITEOFF_TOTAL]
    assert check_d1_note_related_tables(td, "soe", SECTION) == []
    # 旧形态 _tables（不经投影、表上没有 export_enabled）：只靠排除清单；同名表重复 ⇒ unknown（不是不适用）
    legacy = {"_tables": [{"name": n, "columns": td["_sub_table_columns"].get(n, []),
                           "rows": [{"label": r.get("label"), "values": [r.get(c["key"]) for c in
                                                                          td["_sub_table_columns"][n][1:]],
                                     "is_total": bool(r.get("is_total"))} for r in rows]}
                          for n, rows in td["sub_table_data"].items()],
              "_export_disabled_sub_tables": [MOVEMENT]}
    legacy["_tables"].append(copy.deepcopy(next(t for t in legacy["_tables"] if t["name"] == INDIVIDUAL)))
    findings = check_d1_note_related_tables(legacy, "soe", SECTION)
    assert [f["comparison"] for f in findings] == ["individual_vs_class"] * 2
    assert all(f["status"] == "unknown" and "多张同名表" in f["reason"] for f in findings)


def _listed_note() -> dict:
    """上市 五、4：单项明细两期、银承 / 商承组合表、变动表（行式）、分类表含信用证（无组合表，不比）。"""
    td = {"_source": "workpaper", "_sub_table_columns": {}, "sub_table_data": {}}
    _add(td, "应收票据", ("end_provision", "prior_provision"), [
        {"label": "合计", "end_provision": "130", "prior_provision": "60", "is_total": True}])
    for name, rows in (("按坏账计提方法分类（期末余额）", (("A公司", 100, 50), ("银行承兑汇票", 1000, 40),
                                                     ("商业承兑汇票", 500, 30), ("信用证", 200, 10))),
                       ("按坏账计提方法分类（续：上年年末余额）", (("A公司", 80, 20), ("银行承兑汇票", 900, 30),
                                                         ("商业承兑汇票", 300, 10), ("信用证", 0, 0)))):
        (_d, sb, sp), *portfolio = rows
        _add(td, name, ("balance", "provision"), [
            {"label": "按单项计提坏账准备", "balance": sb, "provision": sp}, {"label": "其中："},
            {"label": "A公司", "balance": sb, "provision": sp},
            {"label": "按组合计提坏账准备【注意：与会计政策中披露的组合保持一致】",
             "balance": sum(r[1] for r in portfolio), "provision": sum(r[2] for r in portfolio)},
            {"label": "其中："}, *[{"label": n, "balance": b, "provision": p} for n, b, p in portfolio],
            {"label": "合计", "balance": sb + sum(r[1] for r in portfolio),
             "provision": sp + sum(r[2] for r in portfolio), "is_total": True}])
    for name, (b, p) in (("按单项计提坏账准备的应收票据（期末余额）", (100, 50)),
                         ("按单项计提坏账准备的应收票据（续：上年年末余额）", (80, 20))):
        _add(td, name, ("balance", "provision"), [{"label": "合计", "balance": b, "provision": p, "is_total": True}])
    for kind, values in (("银行承兑汇票", (1000, 40, 900, 30)), ("商业承兑汇票", (500, 30, 300, 10))):
        _add(td, f"组合计提项目：{kind}", ("end_balance", "end_provision", "prior_balance", "prior_provision"), [
            {"label": "合计", **dict(zip(("end_balance", "end_provision", "prior_balance", "prior_provision"), values)),
             "is_total": True}])
    _add(td, "本期计提、收回或转回的坏账准备情况", ("amount",), [
        {"label": "上年年末数", "amount": 60}, {"label": "本期计提", "amount": 70},
        {"label": "期末数", "amount": 130, "is_total": True}])
    return td


def test_listed_variant_compares_per_note_type_and_both_periods():
    td = _listed_note()
    assert check_d1_note_related_tables(td, "listed", "五、4") == []
    td["sub_table_data"]["组合计提项目：银行承兑汇票"][0]["prior_provision"] = 31
    td["sub_table_data"]["本期计提、收回或转回的坏账准备情况"][0]["amount"] = 61
    got = {(f["comparison"], f["period"], f["metric"]): (f["main_table"], f["category_table"], f["difference"])
           for f in check_d1_note_related_tables(td, "listed", "五、4")}
    assert got == {
        ("portfolio_vs_class", "期初", "坏账准备"): (
            "组合计提项目：银行承兑汇票", "按坏账计提方法分类（续：上年年末余额）「银行承兑汇票」行", "1.00"),
        ("movement_vs_main", "期初", "坏账准备"): (
            "本期计提、收回或转回的坏账准备情况「上年年末数」行", "应收票据", "1.00"),
    }


def test_listed_detail_table_without_rows_is_unfilled_not_zero():
    """C2（任务 13 隔离集团实测）：上市组合明细表一行明细都没有、只有合计行且为 0 ⇒ 报「明细未填写」，不当成已记录的 0。

    修复前报 −1,000.00 / −40.00 等「差额」，看起来像组合明细与分类表对不上；R2.2 要求缺分配依据时说明原因、不以零补缺。
    """
    td = _listed_note()
    bank = "组合计提项目：银行承兑汇票"
    td["sub_table_data"][bank] = [{"label": "合计", "end_balance": 0, "end_provision": 0, "prior_balance": 0,
                                   "prior_provision": 0, "is_total": True}]
    findings = [f for f in check_d1_note_related_tables(td, "listed", "五、4") if f["main_table"] == bank]
    assert {(f["period"], f["metric"]) for f in findings} == {
        ("期末", "账面余额"), ("期末", "坏账准备"), ("期初", "账面余额"), ("期初", "坏账准备")}
    assert all(f["status"] == "unknown" and f["difference"] is None and f["main_amount"] is None
               and f["reason"] == f"{bank}：明细未填写（没有录入金额的明细行，合计为 0）" for f in findings)
    # 有明细行（哪怕录的是 0）就是已填写，照常比出差额
    td["sub_table_data"][bank].insert(0, {"label": "1年以内", "end_balance": 0, "end_provision": 0,
                                          "prior_balance": 0, "prior_provision": 0})
    filled = [f for f in check_d1_note_related_tables(td, "listed", "五、4") if f["main_table"] == bank]
    assert {f["status"] for f in filled} == {"difference"}
    assert {(f["period"], f["metric"]): f["difference"] for f in filled}[("期末", "账面余额")] == "-1000.00"


async def test_related_table_change_invalidates_confirmation_digest(monkeypatch):
    td = full_soe_note("sample")
    async with d1_world(monkeypatch, "sample") as env:
        await _set_note(env, td)
        first = await _snapshot(env)
        changed = copy.deepcopy(td)
        _total(changed, MOVEMENT)["end_balance"] = "4010000.01"
        await _set_note(env, changed)
        second = await _snapshot(env)
    assert second.digest != first.digest
    assert service.note_export_gate_digest({"d1_findings": second.d1_findings}) != \
        service.note_export_gate_digest({"d1_findings": first.d1_findings})
    mv, = [f for f in second.d1_findings if f.get("comparison") == "movement_vs_main"]
    assert mv["difference"] == "0.01"


async def test_legacy_path_without_snapshot_gives_same_findings(monkeypatch):
    td = full_soe_note("sample")
    _total(td, INDIVIDUAL)["balance"] = "999999.99"
    async with d1_world(monkeypatch, "sample") as env:
        await _set_note(env, td)
        snap = await _snapshot(env)
        async with env.factory() as db:
            legacy = await check_note_consistency(db, env.pid, YEAR)
    assert legacy["d1_findings"] == snap.d1_findings
    assert [f["comparison"] for f in _related(legacy["d1_findings"])] == ["individual_vs_class"]


async def _set_bs(env, **values):
    async with env.factory() as db:
        await db.execute(sa.update(FinancialReport).where(FinancialReport.project_id == env.pid).values(**values))
        await db.commit()


def _bs(findings):
    return {f["period"]: f for f in findings if f.get("comparison") == "bs_vs_tb"}


async def test_balance_sheet_row_is_compared_with_tb_net(monkeypatch):
    async with d1_world(monkeypatch, "sample") as env:
        assert _bs((await _snapshot(env)).d1_findings) == {}
        await _set_bs(env, current_period_amount=_D("19046900.15"))
        bs = _bs((await _snapshot(env)).d1_findings)
        assert set(bs) == {"期末"}
        assert (bs["期末"]["main_amount"], bs["期末"]["category_amount"], bs["期末"]["difference"]) == (
            "19046900.15", "19046910.15", "-10.00")
        await _set_bs(env, is_stale=True)
        stale = _bs((await _snapshot(env)).d1_findings)
        await _set_bs(env, is_stale=False, row_name="交易性金融资产")
        renamed = _bs((await _snapshot(env)).d1_findings)
    assert set(stale) == {"期末", "期初"} and all(
        f["status"] == "unknown" and "已过期（已标记待重算）" in f["reason"] for f in stale.values())
    assert all("不是应收票据" in f["reason"] for f in renamed.values())


# ─── 模板模式 Word 读回（真实 soe_standalone.docx） ─────────────────────────────────────────

_SOE_TEMPLATE = Path(__file__).resolve().parents[1] / "data" / "audit_report_templates" / "disclosure_notes" \
    / "soe_standalone.docx"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _word_tables(data: bytes) -> list[list[list[str]]]:
    """全部表格（含内容控件里的）→ 行 → 单元格文字。"""
    import zipfile
    from io import BytesIO

    from lxml import etree

    with zipfile.ZipFile(BytesIO(data)) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    return [[["".join(t.text or "" for t in tc.iter(_W + "t")) for tc in tr.iter(_W + "tc")]
             for tr in tbl.iter(_W + "tr")] for tbl in root.iter(_W + "tbl")]


async def _export_template(monkeypatch, td, *, unit="yuan", divisor=1):
    """模板模式导出单个 八、4（真实 soe_standalone.docx）→ ``(Word 全部表格, 导出元数据)``。"""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    import app.services.note_word_exporter as nwe

    note = SimpleNamespace(id=None, project_id=None, year=YEAR, note_section=SECTION, section_title="应收票据",
                           account_name=None, content_type=None, table_data=td, text_content=None,
                           source_template="soe", status="draft", sort_order=None, is_deleted=False, is_empty=False,
                           is_stale=False, section_id=None)
    result = MagicMock()
    result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[note])))
    db = MagicMock(execute=AsyncMock(return_value=result))
    monkeypatch.setattr("app.services.export_unit_policy_resolver.resolve_export_policy",
                        AsyncMock(return_value=SimpleNamespace(unit=unit, divisor=divisor)))
    buf, meta = await nwe.NoteWordExporter(db).export_with_meta(
        nwe.UUID(int=1), YEAR, template_type="soe", report_scope="standalone", sections=[SECTION], mode="template")
    return _word_tables(buf.getvalue()), meta


def _soe_tables(tables):
    """按表头认出 八、4 三张表：主表（首格「票据种类」）、期末 / 期初分类表（首格「类别」+ 期间）。"""
    head = lambda t: "".join(t[0]) if t and t[0] else ""  # noqa: E731
    main, = [t for t in tables if t and t[0] and t[0][0] == "票据种类"]
    classes = [t for t in tables if t and t[0] and t[0][0] == "类别" and ("期末" in head(t) or "期初" in head(t))]
    end, = [t for t in classes if "期末" in head(t)]
    opening, = [t for t in classes if "期初" in head(t)]
    return main, end, opening


def _total_row(rows):
    return next(r for r in rows if r and "".join(r[0].split()) == "合计")


@pytest.mark.skipif(not _SOE_TEMPLATE.exists(), reason="真实附注模板缺失")
@pytest.mark.parametrize(("unit", "divisor", "expected"), [
    ("yuan", 1, ("16,199,198.18", "127,750,200.96", "19,046,910.15", "128,513,068.71")),
    ("wan", 10000, ("1,619.92", "12,775.02", "1,904.69", "12,851.31")),
])
async def test_template_mode_word_reads_back_saved_two_period_nets(monkeypatch, unit, divisor, expected):
    """模板模式与程序化模式读回同一组两期净额（主表 / 期末分类表 / 期初分类表合计行的账面价值），不改已存附注。

    主表只有合计行（不再补明细行绕过：D-5 修复后模板模式与程序化模式同样出具「只有合计行且合计有数」的表）。
    """
    td = full_soe_note("sample")
    before = copy.deepcopy(td)
    tables, meta = await _export_template(monkeypatch, td, unit=unit, divisor=divisor)
    assert meta.kept_codes == [SECTION]
    main, end, opening = _soe_tables(tables)
    assert [r for r in main[2:] if r and r[0]] == [_total_row(main)]  # 主表确实只有合计行
    got = (_total_row(main)[3], _total_row(main)[6], _total_row(end)[3], _total_row(opening)[3])
    assert got == expected
    assert td == before


@pytest.mark.skipif(not _SOE_TEMPLATE.exists(), reason="真实附注模板缺失")
async def test_template_mode_keeps_tables_with_only_a_total_row(monkeypatch):
    """D-5 复现：基准附注原样（三张表都只有合计行、合计有金额）走模板模式导出 ⇒ 八、4 保留，三张表合计读回。

    修复前模板模式把这三张表判为空表、整节不出具（程序化模式照出）：列定义没写 ``format``（基准夹具写的是
    ``kind``）时，空表判定把合计行的数当文本列内容不看。
    """
    td = baseline_note("sample")
    before = copy.deepcopy(td)
    tables, meta = await _export_template(monkeypatch, td)
    assert meta.kept_codes == [SECTION]
    main, end, opening = _soe_tables(tables)
    assert _total_row(main)[1:] == ["20,209,198.18", "4,010,000.00", "16,199,198.18",
                                    "131,550,200.96", "3,800,000.00", "127,750,200.96"]
    assert _total_row(end)[1:] == ["20,209,198.18", "1,162,288.03", "19,046,910.15"]
    assert _total_row(opening)[1:] == ["131,550,200.96", "3,037,132.25", "128,513,068.71"]
    assert td == before
