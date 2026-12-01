"""I 类取数与报表同口径：报表公式在用时按公式取科目，公式为空的行才用本项目报表行映射。

四表入库后 ``account_mapping`` 把客户科目归一为标准科目，``report_line_mapping`` 再把
标准科目归到本项目的报表行（带加减方向）。报表生成只按 ``report_config`` 公式取数，试算表按
报表行汇总也是「有公式按公式、公式为空才按行名用映射补位」。I 类同此口径：「其他非流动资产」
四准则公式为空 ⇒ A 项目挂 1922、B 项目挂 1901 + 1922 都按映射取；有公式的行（如研发费用
``TB('6604')``）即使项目映射另挂了营业外收入 / 财务费用，也按公式取，映射差异只诊断。

判据：
- 公式在用：段取公式认领的码；映射与公式不一致 ⇒ ``project_mapping_differs_from_formula`` 诊断；
- 公式为空：有可用映射的段取映射码，``resolved_from='report_line_mapping'``；有标准科目的段
  映射码也要按科目名认领（名称 / 方向不符不入账），没有标准科目的段（I5）全收；
- 报表行身份恒取 ``report_config``（映射的行编号是种子编号，不是报表行次）；
- 只读本项目、已确认、未删除、对应报表类型、行名属于本循环的行；
- 同一标准码既加又减 ⇒ 该码不用（方向不可判）；
- 命中两条以上不同的本循环报表行 ⇒ 整体不用映射（不猜），退回 ``report_config`` / 段兜底；
- 映射方向与段不符（如累计摊销被标成加项）⇒ 该码不认，段按原链路解析；
- 查询失败 fail-open，且（PostgreSQL 上）不把调用方事务拖成 aborted。

真 SQLite + 真 ORM 行 + 真 ``resolve_i_cycle_accounts``（不 mock 查询）。SQLite 上
``account_chart`` / ``account_mapping`` 的原生 SQL 不命中（UUID 存 32 位十六进制、
``= ANY`` 是 PG 写法），科目名走平台静态标准科目表，原始码退回标准码前缀 —— 与本文件
要守的映射选择无关。

spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/
"""
from __future__ import annotations

import asyncio
import os
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.audit_platform_models import (
    ReportLineMapping,
    ReportLineMappingType,
    ReportType,
)
from app.models.base import Base
from app.models.report_models import FinancialReportType, ReportConfig
from app.services.four_table import i_cycle_project_mapping as project_mapping
from app.services.four_table.i_cycle_accounts import (
    I_CYCLE_EXPECTED_NAMES,
    RESOLVED_FROM_PROJECT_MAPPING,
    SEGMENT_AMORTIZATION,
    SEGMENT_COST,
    SEGMENT_EXPENSE,
    SEGMENT_IMPAIRMENT,
    resolve_i_cycle_accounts,
)
from app.services.four_table.i_cycle_project_mapping import (
    load_confirmed_project_report_accounts,
)
from app.services.four_table.report_line_accounts import RESOLVED_FROM_FALLBACK

_PID = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000016a1")
_OTHER_PID = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000016a2")

_BS = ReportType.balance_sheet
_IS = ReportType.income_statement


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[ReportLineMapping.__table__, ReportConfig.__table__],
            )
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _ctx(session, project_id=_PID):
    return SimpleNamespace(db=session, project_id=project_id, year=2025)


def _mapping(code, line_code, line_name, *, sign="add", report_type=_BS,
             confirmed=True, deleted=False, project_id=_PID):
    return ReportLineMapping(
        id=uuid.uuid4(),
        project_id=project_id,
        standard_account_code=code,
        report_type=report_type,
        report_line_code=line_code,
        report_line_name=line_name,
        report_line_level=1,
        mapping_sign=sign,
        mapping_type=ReportLineMappingType.manual,
        is_confirmed=confirmed,
        is_deleted=deleted,
    )


def _report_row(row_code, row_name, formula, *, report_type=FinancialReportType.balance_sheet):
    return ReportConfig(
        id=uuid.uuid4(),
        report_type=report_type,
        row_number=1,
        row_code=row_code,
        row_name=row_name,
        indent_level=1,
        formula=formula,
        applicable_standard="listed_standalone",
        is_total_row=False,
        is_deleted=False,
    )


async def _seed(session, *rows):
    session.add_all(rows)
    await session.flush()


def _kinds(diagnostics):
    return [d.get("kind") for d in diagnostics]


# ─────────────────────────────────────────────────────────────────────────────
# 读取：只认本项目已确认、未删除、对应报表类型、属于本循环的行
# ─────────────────────────────────────────────────────────────────────────────


async def test_only_confirmed_live_rows_of_this_project_and_report_type_are_read(db):
    await _seed(
        db,
        _mapping("1922", "BS-037", "其他非流动资产"),
        _mapping("1901", "BS-037", "其他非流动资产", confirmed=False),
        _mapping("1903", "BS-037", "其他非流动资产", deleted=True),
        _mapping("1904", "BS-037", "其他非流动资产", project_id=_OTHER_PID),
        _mapping("1905", "IS-099", "其他非流动资产", report_type=_IS),
        _mapping("2241", "BS-050", "其他应付款"),
    )
    rows, diagnostics = await load_confirmed_project_report_accounts(
        _ctx(db), "I5", I_CYCLE_EXPECTED_NAMES["I5"]
    )
    assert [row.standard_code for row in rows] == ["1922"]
    assert rows[0].report_line_code == "BS-037"
    assert rows[0].sign == 1
    assert diagnostics == []


async def test_semantic_name_match_ignores_whitespace(db):
    await _seed(db, _mapping("6604", "IS-006", " 其中： 研发 费用 ", report_type=_IS))
    rows, _ = await load_confirmed_project_report_accounts(
        _ctx(db), "I6", I_CYCLE_EXPECTED_NAMES["I6"]
    )
    assert [row.standard_code for row in rows] == ["6604"]


async def test_same_code_added_and_subtracted_is_dropped(db):
    await _seed(
        db,
        _mapping("1801", "BS-035", "长期待摊费用", sign="add"),
        _mapping("1801", "BS-035", "长期待摊费用", sign="subtract"),
        _mapping("180101", "BS-035", "长期待摊费用"),
    )
    rows, diagnostics = await load_confirmed_project_report_accounts(
        _ctx(db), "I4", I_CYCLE_EXPECTED_NAMES["I4"]
    )
    assert [row.standard_code for row in rows] == ["180101"]
    conflict = next(d for d in diagnostics if d["kind"] == "ambiguous_project_mapping_sign")
    assert conflict["standard_codes"] == ["1801"]


async def test_duplicate_rows_are_read_once(db):
    await _seed(
        db,
        _mapping("1922", "BS-037", "其他非流动资产"),
        _mapping("1922", "BS-037", "其他非流动资产"),
    )
    rows, diagnostics = await load_confirmed_project_report_accounts(
        _ctx(db), "I5", I_CYCLE_EXPECTED_NAMES["I5"]
    )
    assert [row.standard_code for row in rows] == ["1922"]
    assert _kinds(diagnostics) == ["duplicate_project_mapping"]


async def test_two_distinct_cycle_lines_are_ambiguous_and_not_used(db):
    await _seed(
        db,
        _mapping("1922", "BS-037", "其他非流动资产"),
        _mapping("1923", "BS-051", "其他非流动资产"),
    )
    rows, diagnostics = await load_confirmed_project_report_accounts(
        _ctx(db), "I5", I_CYCLE_EXPECTED_NAMES["I5"]
    )
    assert rows == []
    ambiguous = next(d for d in diagnostics if d["kind"] == "ambiguous_project_report_lines")
    assert [line["report_line_code"] for line in ambiguous["lines"]] == ["BS-037", "BS-051"]

    # 解析层不猜：I5 没有兜底码，结果是「本项目无此科目」而不是任取一行
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I5")
    assert accounts.standard_of(SEGMENT_COST) == []
    assert accounts.resolved_from == RESOLVED_FROM_FALLBACK
    assert "ambiguous_project_report_lines" in _kinds(accounts.diagnostics)


async def test_unknown_cycle_returns_diagnostic(db):
    rows, diagnostics = await load_confirmed_project_report_accounts(_ctx(db), "I9", ())
    assert rows == []
    assert diagnostics == [{"kind": "unknown_i_cycle", "wp_code": "I9"}]


async def test_query_failure_fails_open_with_diagnostic():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    try:
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:  # 未建 report_line_mapping 表
            rows, diagnostics = await load_confirmed_project_report_accounts(
                _ctx(session), "I4", I_CYCLE_EXPECTED_NAMES["I4"]
            )
            assert rows == []
            assert _kinds(diagnostics) == ["project_mapping_query_failed"]
            accounts = await resolve_i_cycle_accounts(_ctx(session), "I4")
            assert accounts.standard_of(SEGMENT_COST) == ["1801"]
            assert accounts.resolved_from == RESOLVED_FROM_FALLBACK
    finally:
        await engine.dispose()


# ─────────────────────────────────────────────────────────────────────────────
# 解析：公式优先；公式为空才用映射（按段校验名称与方向）
# ─────────────────────────────────────────────────────────────────────────────


async def test_i5_formula_empty_uses_project_mapping(db):
    """四准则「其他非流动资产」公式为空（现状）⇒ 按本项目映射取数；报表行身份仍是报表行次。"""
    await _seed(
        db,
        _report_row("BS-037", "其他非流动资产", None),
        _mapping("1922", "BS-050", "其他非流动资产"),  # 映射种子编号 ≠ 报表行次
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I5")
    assert accounts.standard_of(SEGMENT_COST) == ["1922"]
    assert accounts.segment(SEGMENT_COST).resolved_from == RESOLVED_FROM_PROJECT_MAPPING
    assert accounts.resolved_from == RESOLVED_FROM_PROJECT_MAPPING
    assert (accounts.row_code, accounts.row_name) == ("BS-037", "其他非流动资产")
    assert accounts.formula is None
    assert accounts.mapping_signs == {"1922": 1}
    assert accounts.signed_codes == [("1922", 1)]
    assert accounts.report_lines == (
        {"report_line_code": "BS-050", "report_line_name": "其他非流动资产", "report_type": "balance_sheet"},
    )
    payload = accounts.as_dict()
    assert payload["mapping_source"] == RESOLVED_FROM_PROJECT_MAPPING
    assert payload["gross_standard"] == ["1922"]


async def test_formula_in_effect_wins_and_mapping_difference_is_only_reported(db):
    """报表按公式取数 ⇒ 底稿也按公式；项目映射另挂的码只出诊断，不进取数。"""
    await _seed(
        db,
        _report_row("BS-037", "其他非流动资产", "TB('1911','期末余额')"),
        _mapping("1922", "BS-037", "其他非流动资产"),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I5")
    assert accounts.standard_of(SEGMENT_COST) == []
    assert accounts.resolved_from == RESOLVED_FROM_FALLBACK
    assert accounts.formula == "TB('1911','期末余额')"
    assert accounts.mapping_signs == {} and accounts.report_lines == ()
    differs = [d for d in accounts.diagnostics if d["kind"] == "project_mapping_differs_from_formula"]
    assert len(differs) == 1
    assert [i["code"] for i in differs[0]["mapping_only"]] == ["1922"]
    assert [i["code"] for i in differs[0]["formula_only"]] == ["1911"]
    assert differs[0]["row_code"] == "BS-037"


async def test_i6_mapping_with_foreign_codes_does_not_change_formula_amount_source(db):
    """宜宾实测形态：研发费用行映射挂了营业外收入 / 财务费用 + 6604 —— 报表只取 6604，底稿也只取 6604。"""
    await _seed(
        db,
        _report_row("IS-006", "研发费用", "TB('6604','本期发生额')",
                    report_type=FinancialReportType.income_statement),
        _mapping("5301", "IS-024", "研发费用", report_type=_IS),
        _mapping("5603", "IS-024", "研发费用", report_type=_IS),
        _mapping("6604", "IS-024", "研发费用", report_type=_IS),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I6")
    assert accounts.standard_of(SEGMENT_EXPENSE) == ["6604"]
    assert accounts.resolved_from == "report_config"
    assert accounts.row_code == "IS-006"
    differs = next(d for d in accounts.diagnostics if d["kind"] == "project_mapping_differs_from_formula")
    assert [i["code"] for i in differs["mapping_only"]] == ["5301", "5603"]
    assert differs["formula_only"] == []
    assert differs["lines"] == [{"report_line_code": "IS-024", "report_line_name": "研发费用",
                                 "report_type": "income_statement"}]


async def test_mapping_identical_to_formula_gives_no_diagnostic(db):
    await _seed(
        db,
        _report_row("BS-032", "无形资产", "TB('1701','期末余额') - TB('1702','期末余额') - TB('1703','期末余额')"),
        _mapping("1701", "BS-045", "无形资产"),
        _mapping("1702", "BS-045", "无形资产", sign="subtract"),
        _mapping("1703", "BS-045", "无形资产", sign="subtract"),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I1")
    assert accounts.resolved_from == "report_config"
    assert accounts.row_code == "BS-032", "报表行身份取报表行次，不取映射种子编号 BS-045"
    assert not [d for d in accounts.diagnostics if str(d.get("kind", "")).startswith("project_mapping")]


async def test_i5_without_mapping_stays_absent(db):
    """反向对照：同一份 report_config（TB('1911')）在没有项目映射时取不到任何科目。"""
    await _seed(db, _report_row("BS-037", "其他非流动资产", "TB('1911','期末余额')"))
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I5")
    assert accounts.standard_of(SEGMENT_COST) == []
    assert accounts.resolved_from == RESOLVED_FROM_FALLBACK
    assert accounts.mapping_signs == {}


async def test_i5_formula_code_is_taken_when_the_account_exists(db):
    """I5 没有标准科目：公式码不看名称是否叫「其他非流动资产」，科目表里有名称即按公式取（与报表同数）。

    医疗器械本项目公式 ``TB('1922','期末余额')``（1922 = 特准储备物资）实测即此形态；这里用静态表里
    有名称的 1901 代替（SQLite 不读项目科目表）。
    """
    await _seed(db, _report_row("BS-037", "其他非流动资产", "TB('1901','期末余额')"))
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I5")
    assert accounts.standard_of(SEGMENT_COST) == ["1901"]
    assert accounts.segment(SEGMENT_COST).resolved_from == "report_config"
    assert not [d for d in accounts.diagnostics if d.get("kind") == "unclaimed"]


async def test_i5_keeps_every_project_code_on_the_line(db):
    await _seed(
        db,
        _mapping("1922", "BS-037", "其他非流动资产"),
        _mapping("1901", "BS-037", "其他非流动资产"),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I5")
    assert accounts.standard_of(SEGMENT_COST) == ["1901", "1922"]


async def test_i1_three_segments_follow_mapping_signs(db):
    await _seed(
        db,
        _mapping("1701", "BS-032", "无形资产"),
        _mapping("1702", "BS-032", "无形资产", sign="subtract"),
        _mapping("1703", "BS-032", "无形资产", sign="subtract"),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I1")
    assert accounts.standard_of(SEGMENT_COST) == ["1701"]
    assert accounts.standard_of(SEGMENT_AMORTIZATION) == ["1702"]
    assert accounts.standard_of(SEGMENT_IMPAIRMENT) == ["1703"]
    assert {s.segment: s.resolved_from for s in accounts.segments} == {
        SEGMENT_COST: RESOLVED_FROM_PROJECT_MAPPING,
        SEGMENT_AMORTIZATION: RESOLVED_FROM_PROJECT_MAPPING,
        SEGMENT_IMPAIRMENT: RESOLVED_FROM_PROJECT_MAPPING,
    }
    assert accounts.signed_codes == [("1701", 1), ("1702", -1), ("1703", -1)]


async def test_i1_wrong_sign_is_rejected_and_segment_keeps_its_own_chain(db):
    await _seed(
        db,
        _mapping("1701", "BS-032", "无形资产"),
        _mapping("1702", "BS-032", "无形资产", sign="add"),  # 累计摊销标成加项 ⇒ 不认
        _mapping("1703", "BS-032", "无形资产", sign="subtract"),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I1")
    mismatch = [d for d in accounts.diagnostics if d["kind"] == "project_mapping_sign_mismatch"]
    assert [(d["code"], d["expected_segment"]) for d in mismatch] == [("1702", SEGMENT_AMORTIZATION)]
    amortization = accounts.segment(SEGMENT_AMORTIZATION)
    assert amortization.standard == ["1702"]
    assert amortization.resolved_from == RESOLVED_FROM_FALLBACK
    assert "1702" not in accounts.mapping_signs
    assert accounts.sign_of("1702") == -1, "段兜底的备抵科目仍按减项"


async def test_i6_reads_income_statement_line_only(db):
    await _seed(
        db,
        _mapping("6604", "IS-006", "研发费用", report_type=_IS),
        _mapping("6602", "IS-005", "管理费用", report_type=_IS),
        _mapping("1704", "BS-033", "研发费用", report_type=_BS),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I6")
    assert accounts.standard_of(SEGMENT_EXPENSE) == ["6604"]
    assert accounts.resolved_from == RESOLVED_FROM_PROJECT_MAPPING
    assert accounts.row_code == "IS-006"


async def test_single_segment_rejects_subtract_mapping(db):
    """公式为空时用映射：有标准科目的段（I2 开发支出）映射码也要名称对得上、方向是加项。"""
    await _seed(
        db,
        _mapping("1704", "BS-033", "开发支出"),
        _mapping("5301", "BS-033", "开发支出", sign="subtract"),  # 研发支出：名称对得上、方向不对
        _mapping("1705", "BS-033", "开发支出"),                   # 科目表无此码：名称取不到
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I2")
    assert accounts.standard_of(SEGMENT_COST) == ["1704"]
    mismatch = [d for d in accounts.diagnostics if d["kind"] == "project_mapping_sign_mismatch"]
    assert [d["code"] for d in mismatch] == ["5301"]
    unclaimed = [d for d in accounts.diagnostics if d["kind"] == "project_mapping_unclaimed"]
    assert [d["code"] for d in unclaimed] == ["1705"]


async def test_single_segment_with_standard_account_rejects_foreign_names(db):
    """公式为空时用映射：研发费用行挂的财务费用（6603）不得算进 I6。"""
    await _seed(
        db,
        _mapping("6604", "IS-024", "研发费用", report_type=_IS),
        _mapping("6603", "IS-024", "研发费用", report_type=_IS),
    )
    accounts = await resolve_i_cycle_accounts(_ctx(db), "I6")
    assert accounts.standard_of(SEGMENT_EXPENSE) == ["6604"]
    assert [d["code"] for d in accounts.diagnostics if d["kind"] == "project_mapping_unclaimed"] == ["6603"]


# ─────────────────────────────────────────────────────────────────────────────
# PostgreSQL：查询失败不得把调用方事务拖成 aborted
# ─────────────────────────────────────────────────────────────────────────────


async def _legacy_load_without_savepoint(ctx) -> None:
    """修复前的写法（不进 SAVEPOINT）—— 只作反向对照，证明夹具复现了 aborted。"""
    try:
        await ctx.db.execute(sa.select(ReportLineMapping).where(ReportLineMapping.project_id == ctx.project_id))
    except Exception:  # noqa: BLE001
        pass


async def _pg_scenario(url: str, *, use_production: bool) -> bool:
    """在回滚事务里让映射查询失败，返回之后同一事务里 ``SELECT 1`` 是否还能执行。不写库。"""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                session = AsyncSession(bind=conn, expire_on_commit=False)
                # 只在本事务内把 search_path 指向不存在的 schema ⇒ report_line_mapping 解析失败
                await session.execute(sa.text("SET LOCAL search_path TO tmp_icycle_no_such_schema"))
                ctx = _ctx(session, uuid.uuid4())
                if use_production:
                    rows, diagnostics = await load_confirmed_project_report_accounts(
                        ctx, "I5", I_CYCLE_EXPECTED_NAMES["I5"]
                    )
                    assert rows == []
                    assert _kinds(diagnostics) == ["project_mapping_query_failed"]
                else:
                    await _legacy_load_without_savepoint(ctx)
                try:
                    return (await session.execute(sa.text("SELECT 1"))).scalar() == 1
                except Exception:  # noqa: BLE001 — InFailedSQLTransaction
                    return False
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.pg_only
def test_pg_query_failure_does_not_abort_caller_transaction():
    url = os.environ.get("DATABASE_URL", "")
    legacy_ok, production_ok = asyncio.run(_run_both(url))
    assert legacy_ok is False, "反向对照没复现 aborted：夹具无效，正向断言就是空转"
    assert production_ok is True, "映射查询失败后调用方事务进入 aborted，后续取数会全部连带失败"


async def _run_both(url: str) -> tuple[bool, bool]:
    return (
        await _pg_scenario(url, use_production=False),
        await _pg_scenario(url, use_production=True),
    )


def test_module_reads_mapping_inside_savepoint():
    """源码级兜底：SQLite 测不出 aborted，至少钉住查询仍在 ``begin_nested`` 里。"""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(project_mapping.load_confirmed_project_report_accounts))
    nested = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncWith)
        and any(
            isinstance(item.context_expr, ast.Call)
            and getattr(item.context_expr.func, "attr", "") == "begin_nested"
            for item in node.items
        )
    ]
    assert nested, "load_confirmed_project_report_accounts 的查询不在 SAVEPOINT 里"
    executes = [
        node for node in ast.walk(nested[0])
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "execute"
    ]
    assert executes, "SAVEPOINT 里没有执行映射查询"
