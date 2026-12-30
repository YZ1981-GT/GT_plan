# -*- coding: utf-8 -*-
"""科目有无数据判定 —— 真实 PostgreSQL 只读回归（spec procedure-trim-generation-delegation-chain 需求 1）。

重药安徽（2006 版码作标准码）H3 投资性房地产 1521 审定 7,689,744.44 曾被判「无数据」自动裁剪；
和平药房 2024（标准码映射进平台标准表：使用权资产 1641、其他综合收益 3102）验证另一种科目表写法。

依赖真实账套：按项目名找项目（不写死 UUID），并直接查 ``trial_balance`` 确认数据前提（不经被测函数，
否则会掩盖「误判为无数据」这个回归本身）；前提不满足时带原因跳过。两个项目各一例，互不连带。

用例自建引擎、结束即释放：应用全局连接池里的连接绑定创建它的事件循环，跨用例复用会撞
「Event loop is closed」/「'NoneType' object has no attribute 'send'」（用了全局池的用例还会把坏连接留给后面
的用例）。只读，结尾 rollback。
"""
from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import settings
from app.services.procedure_trim_scope import resolve_subject_data_availability
from tests._voucher_real_projects import project_by_name

pytestmark = pytest.mark.pg_only

ANHUI_NAME = "重药控股安徽有限公司_2025"
# 和平药房 2024 项目已软删除（在回收站），2024 年试算表仍在 ⇒ 连回收站一起找
HEPING_2024_NAME = "重庆和平药房连锁有限责任公司_2024"


def _located(ev: dict) -> set[str]:
    return {c for s in ev["slots"] for c in s["standard_codes"]}


async def _require_tb_codes(db, project_id, year: int, codes: tuple[str, ...], who: str) -> None:
    """数据前提：这些标准科目在该年度试算表上有非零余额，否则跳过。直接读 trial_balance。"""
    present = set((await db.execute(sa.text(
        "SELECT DISTINCT standard_account_code FROM trial_balance "
        "WHERE project_id = :p AND year = :y AND NOT coalesce(is_deleted, false) "
        "AND standard_account_code = ANY(:c) "
        "AND (coalesce(audited_amount, 0) <> 0 OR coalesce(unadjusted_amount, 0) <> 0)"),
        {"p": project_id, "y": year, "c": list(codes)})).scalars())
    missing = sorted(set(codes) - present)
    if missing:
        pytest.skip(f"{who} {year} 年试算表缺少 {missing} 的非零余额（数据依赖：只在有该真实账套的库上有意义）")


async def _availability(needle: str, year: int, codes: tuple[str, ...], who: str, *,
                        include_deleted: bool = False) -> dict:
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    try:
        async with AsyncSession(engine) as db:
            try:
                pid = await project_by_name(db, needle, include_deleted=include_deleted)
                await _require_tb_codes(db, pid, year, codes, who)
                return await resolve_subject_data_availability(db, pid, year)
            finally:
                await db.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_anhui_2006_codes_as_standard_codes():
    anhui = await _availability(ANHUI_NAME, 2025, ("1521",), "重药安徽")

    # 重药安徽（2006 版码作标准码）：H3 有数据（曾被误裁），按名称定位到 1521
    assert anhui["tb_empty"] is False
    assert "H3" in anhui["subject_with_data"]
    assert anhui["evidence"]["H3"]["closing"] >= 7689744.44
    assert "1521" in _located(anhui["evidence"]["H3"])
    for code in ("H1", "F2", "F4", "M2"):  # 有余额的科目不得落到无数据（F2：库存商品 1.59 亿）
        assert code in anhui["subject_with_data"], code


@pytest.mark.asyncio
async def test_heping_2024_platform_standard_codes():
    heping = await _availability(HEPING_2024_NAME, 2024, ("1641", "3102"), "和平药房",
                                 include_deleted=True)

    # 和平药房 2024（标准码映射进平台标准表）：使用权资产在 1641、其他综合收益在 3102。
    # 旧码表把 H8 写成 1901、M9 写成 4103，两张底稿都会被判无数据。
    assert heping["tb_empty"] is False
    assert "H8" in heping["subject_with_data"]
    assert "1641" in _located(heping["evidence"]["H8"])
    assert "M9" in heping["subject_with_data"]
    assert "3102" in _located(heping["evidence"]["M9"])
