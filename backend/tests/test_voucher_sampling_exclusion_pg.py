"""已抽排除与凭证上下文 × 真实账套（spec voucher-identity-writeback-and-audit-phase 任务 5，pg_only）

只读真实账；写入（回填日志、重导数据集、登记行）只在回滚事务里做。

1. 医疗器械银行存款（1002）整张凭证抽样单位 8,910 个（按凭证键；只按号是 692 个）；按单位取回的是整张凭证在
   过滤范围内的分录。
2. 预审批次按分录指纹排除：回滚事务里写一条预审回填日志（四川物流 FY-0012 的一笔银行存款分录），年审抽样不勾
   「排除已抽」也排除它；把整套账复制到新数据集并激活（新行 id、改过摘要）后仍排除新行。
3. 同号别月凭证不被排除：四川物流全年「0003」有几十张凭证，按凭证键只排 2025-01-07 FY-0003；旧日志只有凭证号时
   按号整张排除全部「0003」并标 legacy。
4. 凭证上下文：FY-0012 的样本行带整张凭证分录（5 行）与分录指纹；辅助明细账补全、登记表三个查询在真库上不报错。

项目或底稿缺失时跳过（数据依赖），不当作通过。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models.audit_platform_models import TbLedger, WorkpaperExtractionLog
from app.models.dataset_models import DatasetStatus, LedgerDataset
from app.models.workpaper_models import SampledVoucher
from app.services.dataset_service import DatasetService
from app.services.ledger_sampling_service import (
    LedgerQueryFilters,
    LedgerSamplingService,
    enrich_items_with_aux_party,
    enrich_voucher_context,
)
from app.services.sampled_voucher_queries import (
    cross_workpaper_duplicate_vouchers,
    project_level_extracted_vouchers,
    project_sampling_coverage,
)
from app.services.voucher_identity import VoucherKey, fingerprint_lines
from app.services.voucher_sampling_exclusion import collect_exclusions
from tests._voucher_real_projects import project_by_name, skip_if_voucher_type_lost

pytestmark = pytest.mark.pg_only

YEAR = 2025
#: 项目名片段（项目会删除重建，按名字找）
SICHUAN_NAME, MEDICAL_NAME = "四川物流", "医疗器械"
TBL = TbLedger.__table__
SNAPSHOT = json.loads(
    (Path(__file__).parent / "fixtures" / "voucher_real_ledger_vectors.json").read_text(encoding="utf-8")
)["counts_snapshot"]


@pytest.fixture
async def pg():
    if not str(settings.DATABASE_URL).startswith("postgresql"):
        pytest.skip("需要真实 PostgreSQL")
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
    await engine.dispose()


async def _active_ds(db: AsyncSession, name: str, *, needs_voucher_type: bool = True) -> tuple[uuid.UUID, uuid.UUID]:
    pid = await project_by_name(db, name)
    ds = await DatasetService.get_active_dataset_id(db, pid, YEAR)
    if ds is None:
        pytest.skip(f"{name} 没有 {YEAR} 年 active 数据集")
    if needs_voucher_type:
        await skip_if_voucher_type_lost(db, ds, name)
    return pid, ds


async def _a_workpaper(db: AsyncSession, pid: uuid.UUID) -> uuid.UUID:
    wp = (await db.execute(sa.text("SELECT id FROM working_paper WHERE project_id = :p LIMIT 1"), {"p": pid})).scalar()
    if wp is None:
        pytest.skip(f"{pid} 没有底稿，回填日志无处挂")
    return wp


async def _voucher_rows(db: AsyncSession, ds: uuid.UUID, vdate: date, vtype: str, no: str) -> list:
    return (await db.execute(
        sa.select(TBL).where(TBL.c.dataset_id == ds, TBL.c.voucher_date == vdate, TBL.c.voucher_type == vtype,
                             TBL.c.voucher_no == no, TBL.c.is_deleted == sa.false())
        .order_by(TBL.c.account_code, TBL.c.id)
    )).mappings().all()


async def _log(db: AsyncSession, pid: uuid.UUID, wp: uuid.UUID, criteria: dict) -> uuid.UUID:
    user = (await db.execute(sa.text("SELECT id FROM users ORDER BY created_at LIMIT 1"))).scalar()
    if user is None:
        pytest.skip("库里没有用户，回填日志的 user_id 外键无处指")
    log_id = uuid.uuid4()
    db.add(WorkpaperExtractionLog(
        id=log_id, project_id=pid, workpaper_id=wp, user_id=user, extraction_type="voucher_sampling",
        extraction_criteria=criteria, total_matched=1, filled_count=1, fill_mode="append",
    ))
    await db.flush()
    return log_id


async def _query(db, pid, *, start: date, end: date, accounts: list[str], ex=None):
    filters = LedgerQueryFilters(date_start=start, date_end=end, account_codes=accounts,
                                 **(ex.filter_kwargs() if ex else {}))
    return await LedgerSamplingService.build_ledger_query(db, pid, YEAR, filters)


async def _ids(db, query) -> set[uuid.UUID]:
    sub = query.subquery()
    return set((await db.execute(sa.select(sub.c.id))).scalars().all())


async def test_medical_bank_whole_voucher_units_by_key(pg):
    medical, _ = await _active_ds(pg, MEDICAL_NAME, needs_voucher_type=False)
    query = await _query(pg, medical, start=date(2025, 1, 1), end=date(2025, 12, 31), accounts=["1002"])
    units = await LedgerSamplingService.locate_sampling_units(pg, query, unit="voucher")
    # 2026-12-29 凭证字回填后现算（回填前凭证字被「账簿类型」顶掉，同日同号不同字的凭证并成一张，只数到 8,592）
    snap = SNAPSHOT["医疗器械_1002"]
    assert len(units) == len({u["unit_id"] for u in units}) == snap["n_key"] == 8910
    assert len({u["voucher_no"] for u in units}) == snap["n_no"]  # 只按号会并成 692 张
    # 取回一个单位 = 该凭证在过滤范围（1002）内的全部分录，且都属于这一张凭证
    unit = units[len(units) // 2]
    lines = await LedgerSamplingService.fetch_by_unit_ids(pg, query, "voucher", [unit["unit_id"]])
    vk = VoucherKey.from_str(unit["unit_id"])
    assert lines and all(VoucherKey.from_row(x, year=YEAR) == vk for x in lines)
    assert all(x["account_code"].startswith("1002") for x in lines)


async def test_preliminary_excluded_by_fingerprint_even_after_reimport(pg):
    sichuan, old_ds = await _active_ds(pg, SICHUAN_NAME)
    wp = await _a_workpaper(pg, sichuan)
    rows = await _voucher_rows(pg, old_ds, date(2025, 1, 20), "FY", "0012")
    assert len(rows) == 5
    fps = dict(zip((r["id"] for r in rows), fingerprint_lines(rows)))
    bank = [r for r in rows if r["account_code"] == "1002"]
    sampled, other = sorted(bank, key=lambda r: r["credit_amount"])[::-1]  # 抽了贷 2,000 那笔，1,680 没抽
    await _log(pg, sichuan, wp, {"phase": "preliminary", "filled_line_fps": [fps[sampled["id"]]],
                                 "filled_voucher_keys": [VoucherKey.from_row(sampled).to_str()]})

    async def remaining() -> tuple[set[uuid.UUID], object]:
        ex = await collect_exclusions(pg, project_id=sichuan, year=YEAR, workpaper_id=wp,
                                      extraction_type="voucher_sampling", sampling_unit="ledger_line",
                                      exclude_extracted=False, phase="final")
        query = await _query(pg, sichuan, start=date(2025, 1, 1), end=date(2025, 1, 31), accounts=["1002"], ex=ex)
        return await _ids(pg, query), ex

    left, ex = await remaining()
    assert sampled["id"] not in left and other["id"] in left and ex.legacy is False

    # 重导：整套账复制到新数据集（新行 id、摘要改过），旧数据集 superseded、新数据集 active
    new_ds = (await DatasetService.create_staged(pg, sichuan, YEAR, source_type="import")).id
    cols = [c.name for c in TBL.columns]
    src = TBL.alias("src")
    exprs = [
        sa.func.gen_random_uuid() if n == "id"
        else sa.literal(new_ds, type_=TBL.c.dataset_id.type) if n == "dataset_id"
        else sa.func.concat(src.c.summary, "（重导后改过）") if n == "summary"
        else src.c[n]
        for n in cols
    ]
    await pg.execute(sa.insert(TBL).from_select(
        cols, sa.select(*exprs).where(src.c.dataset_id == old_ds, src.c.is_deleted == sa.false())))
    lds = LedgerDataset.__table__
    await pg.execute(sa.update(lds).where(lds.c.id == old_ds).values(status=DatasetStatus.superseded))
    await pg.execute(sa.update(lds).where(lds.c.id == new_ds).values(status=DatasetStatus.active,
                                                                    activated_at=sa.func.now()))
    assert await DatasetService.get_active_dataset_id(pg, sichuan, YEAR) == new_ds

    new_rows = await _voucher_rows(pg, new_ds, date(2025, 1, 20), "FY", "0012")
    new_sampled = next(r for r in new_rows if r["account_code"] == "1002" and r["credit_amount"] == sampled["credit_amount"])
    left, ex = await remaining()
    assert ex.line_ids == [str(new_sampled["id"])] and ex.unresolved_line_fps == 0
    new_bank = {r["id"] for r in new_rows if r["account_code"] == "1002"}
    assert new_sampled["id"] not in left and (new_bank - {new_sampled["id"]}) <= left
    assert not ({r["id"] for r in rows} & left)  # 旧数据集的行不再在抽样框里


async def test_same_number_other_vouchers_are_not_excluded(pg):
    sichuan, ds = await _active_ds(pg, SICHUAN_NAME)
    wp = await _a_workpaper(pg, sichuan)
    fy = await _voucher_rows(pg, ds, date(2025, 1, 7), "FY", "0003")
    assert len(fy) == 2
    all_0003 = set((await pg.execute(sa.select(TBL.c.id).where(
        TBL.c.dataset_id == ds, TBL.c.voucher_no == "0003", TBL.c.is_deleted == sa.false()))).scalars().all())
    assert len(all_0003) > 10  # 全年几十张「0003」

    async def left_0003(criteria: dict):
        log_id = await _log(pg, sichuan, wp, criteria)
        ex = await collect_exclusions(pg, project_id=sichuan, year=YEAR, workpaper_id=wp,
                                      extraction_type="voucher_sampling", sampling_unit="voucher",
                                      exclude_extracted=True)
        query = await _query(pg, sichuan, start=date(2025, 1, 1), end=date(2025, 12, 31), accounts=[], ex=ex)
        left = (await _ids(pg, query)) & all_0003
        await pg.execute(sa.delete(WorkpaperExtractionLog).where(WorkpaperExtractionLog.id == log_id))
        return left, ex

    left, ex = await left_0003({"filled_voucher_keys": [VoucherKey.from_row(fy[0]).to_str()]})
    assert left == all_0003 - {r["id"] for r in fy} and ex.legacy is False
    left, ex = await left_0003({"filled_voucher_nos": ["0003"]})
    assert left == set() and ex.legacy is True  # 旧口径：凭证号整张排除，连带全年同号凭证


@pytest.mark.parametrize('method', ['random', 'mus'])
async def test_compact_line_selection_matches_canonical(pg, method):
    from decimal import Decimal
    from app.services.voucher_sampling_algorithms import SamplingParams, execute_sampling

    values = [(None, None), (-5, 1), (0, 0), (3, -900), (0, 7), (0, 0), (4, 5)]
    query = sa.union_all(*[
        sa.select(sa.literal(uuid.UUID(int=i)).label('id'), sa.literal('同号').label('voucher_no'),
                  sa.literal(date(2025, 1, 1)).label('voucher_date'),
                  sa.literal(debit, sa.Numeric).label('debit_amount'),
                  sa.literal(credit, sa.Numeric).label('credit_amount'))
        for i, (debit, credit) in reversed(list(enumerate(values, 1)))
    ])
    units = await LedgerSamplingService.locate_sampling_units(pg, query)
    population = [{'id': u['unit_id'], 'debit_amount': str(u['greatest_amount'])} for u in units]
    total = sum(u['greatest_amount'] for u in units)
    for seed in (0, 812, None):
        for size in (1, 5, 30):
            params = SamplingParams(sample_size=size, mus_sample_size=size)
            ids, used = await LedgerSamplingService.select_line_ids(pg, query, method, params, seed, len(units), total)
            if seed is not None:
                assert used == seed
            expected = execute_sampling(method, population, params, used)
            assert ids == [item['id'] for item in expected.items]
    with pytest.raises(ValueError, match='总体'):
        await LedgerSamplingService.select_line_ids(pg, query, method, params, 812, len(units) - 1, total)
    if method == 'mus':
        with pytest.raises(ValueError, match='总体'):
            await LedgerSamplingService.select_line_ids(pg, query, method, params, 812, len(units), total + Decimal('0.01'))


@pytest.mark.parametrize('weights,start,expected', [
    ([0, 0, 0], 0, []),
    ([0, 5, 0, 5], 0, [1, 2, 4]),
    ([0, 5, 0, 5], 5, [2, 4]),
    ([1, 0, 9, 0], 1, [1, 3]),
])
async def test_compact_mus_exact_boundary(pg, monkeypatch, weights, start, expected):
    from decimal import Decimal
    from app.services.voucher_sampling_algorithms import SamplingParams

    monkeypatch.setattr('random.Random.uniform', lambda self, low, high: float(start))
    query = sa.union_all(*[
        sa.select(sa.literal(uuid.UUID(int=i)).label('id'), sa.literal('A').label('voucher_no'),
                  sa.literal(date(2025, 1, 1)).label('voucher_date'),
                  sa.literal(weight, sa.Numeric).label('debit_amount'), sa.literal(0, sa.Numeric).label('credit_amount'))
        for i, weight in enumerate(weights, 1)
    ])
    ids, _ = await LedgerSamplingService.select_line_ids(
        pg, query, 'mus', SamplingParams(mus_sample_size=2), 812, len(weights), Decimal(sum(weights)))
    assert ids == [str(uuid.UUID(int=i)) for i in expected]


async def test_line_frame_breaks_date_and_voucher_ties_before_limit(pg):
    query = sa.union_all(*[
        sa.select(sa.literal(uuid.UUID(int=i)).label('id'), sa.literal('同号').label('voucher_no'),
                  sa.literal(date(2025, 1, 1)).label('voucher_date'), sa.literal(1).label('debit_amount'),
                  sa.literal(0).label('credit_amount')) for i in (3, 2, 1)
    ])
    units = await LedgerSamplingService.locate_sampling_units(pg, query, max_units=2)
    assert [u['unit_id'] for u in units] == [str(uuid.UUID(int=i)) for i in (1, 2)]


async def test_large_sampling_frame_aggregates_once_without_fetching_discarded_rows(pg):
    from decimal import Decimal
    from unittest.mock import patch

    query = sa.union_all(*[
        sa.select(sa.literal(kind, sa.String).label('voucher_type'),
                  sa.literal(debit, sa.Numeric).label('debit_amount'),
                  sa.literal(credit, sa.Numeric).label('credit_amount'))
        for kind, debit, credit in [('FY', Decimal('-21.10'), None), ('FY', 0, 4), (None, 2, -7), ('未分类', None, None)]
    ])
    with patch.object(pg, 'execute', wraps=pg.execute) as execute:
        items, stats = await LedgerSamplingService.execute_with_stats(
            pg, query, page=1, page_size=3, max_total=3, skip_truncated_rows=True)
        assert execute.await_count == 1
    assert items == [] and stats.truncated and stats.total_count == 4
    assert stats.by_voucher_type == {'FY': 2, '未分类': 2}
    assert (stats.debit_total, stats.credit_total, stats.amount_total) == (Decimal('-19.10'), -3, Decimal('32.10'))


async def test_voucher_context_and_aux_party_on_real_ledger(pg, caplog):
    sichuan, ds = await _active_ds(pg, SICHUAN_NAME)
    rows = await _voucher_rows(pg, ds, date(2025, 1, 20), "FY", "0012")
    query = await _query(pg, sichuan, start=date(2025, 1, 20), end=date(2025, 1, 20), accounts=["1002"])
    items, _ = await LedgerSamplingService.execute_with_stats(pg, query, page=1, page_size=500)
    items = [it for it in items if it["voucher_no"] == "0012" and it["voucher_type"] == "FY"]
    assert len(items) == 2
    with caplog.at_level(logging.WARNING):
        await enrich_items_with_aux_party(pg, sichuan, YEAR, items)
        await enrich_voucher_context(pg, sichuan, YEAR, items)
    assert not [r for r in caplog.records if "补全失败" in r.getMessage()], "补全在真库上报错（被 fail-open 吞成 WARNING）"
    fps = dict(zip((str(r["id"]) for r in rows), fingerprint_lines(rows)))
    vk = VoucherKey.from_row(rows[0]).to_str()
    for it in items:
        assert it["voucher_key"] == vk and it["side"] == "C" and it["line_fp"] == fps[it["id"]]
        assert sorted(e["line_fp"] for e in it["voucher_entries"]) == sorted(fps.values())  # 只有这一张的 5 行
        assert "party_name" in it and "party_ambiguous" in it


async def test_registry_queries_by_key_on_real_db(pg):
    sichuan, ds = await _active_ds(pg, SICHUAN_NAME)
    wp = await _a_workpaper(pg, sichuan)
    fy = VoucherKey.from_row((await _voucher_rows(pg, ds, date(2025, 1, 7), "FY", "0003"))[0])
    zz = VoucherKey.from_row((await _voucher_rows(pg, ds, date(2025, 1, 7), "ZZ", "0003"))[0])
    feb = VoucherKey.from_row((await _voucher_rows(pg, ds, date(2025, 2, 5), "ZZ", "0003"))[0])

    def reg(vk: VoucherKey, wp_id) -> SampledVoucher:
        return SampledVoucher(id=uuid.uuid4(), project_id=sichuan, year=YEAR, voucher_no=vk.voucher_no,
                              voucher_date=vk.date_value, company_code=vk.company_code, voucher_type=vk.voucher_type,
                              working_paper_id=wp_id, batch_id=uuid.uuid4(), phase="preliminary")

    pg.add_all([reg(fy, wp), reg(fy, None), reg(feb, None),
                SampledVoucher(id=uuid.uuid4(), project_id=sichuan, year=YEAR, voucher_no="0046",
                               working_paper_id=None, batch_id=uuid.uuid4())])  # 旧行：只有号
    await pg.flush()
    keys, legacy_nos = await project_level_extracted_vouchers(pg, sichuan, YEAR)
    assert {fy, feb} <= set(keys) and zz not in keys and "0046" in legacy_nos
    dups = await cross_workpaper_duplicate_vouchers(pg, project_id=sichuan, year=YEAR, voucher_keys=[fy, zz],
                                                    exclude_workpaper_id=wp)
    # 同日同号的 ZZ-0003 没被别处抽过；FY-0003 被「未挂底稿」的引擎登记抽过（本底稿自己的不算）
    assert [(d["voucher_key"], d["legacy"], d["batch_count"]) for d in dups] == [(fy.to_str(), False, 1)]
    dup_cov = (await project_sampling_coverage(pg, sichuan, YEAR))["duplicated"]
    assert all(d["voucher_key"] != zz.to_str() for d in dup_cov)
