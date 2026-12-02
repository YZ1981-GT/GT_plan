"""报表生成 SQL 收口守卫（2026-12-02，spec 平台提速三项之建议 1）。

三处修复各配一条可伪证断言 + 正对照：
1. TB 前缀取数改为「一次读全 + 内存筛」⇒ ReportFormulaParser 一个实例的 _get_tb_rows_prefix
   至多触发 1 次试算表查询（原每科目一次，重药安徽一次生成 222 条）；
2. ROW 引用判定在写入前统一判 ⇒ 求值循环内不再触发判定器（原每行新引用都会先把已改行
   flush 进库，一次生成 92 次）；
3. 求值循环 no_autoflush ⇒ 循环内不发生隐式 flush（原 36 次，网络慢时每次 40 ms 往返）。
"""
from __future__ import annotations

import inspect
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.services import report_engine as RE

ENGINE_SRC = Path(RE.__file__).read_text(encoding="utf-8")


def test_tb_prefix_query_is_batched_per_parser() -> None:
    """一个解析器实例只读一次试算表：不同前缀共享同一批行。"""
    class FakeResult:
        def scalars(self):
            return self

        def all(self):
            return []

    session = AsyncMock()
    session.execute = AsyncMock(return_value=FakeResult())
    parser = RE.ReportFormulaParser(session, __import__("uuid").uuid4(), 2025)
    import asyncio

    asyncio.run(parser._get_tb_rows_prefix("1002"))
    asyncio.run(parser._get_tb_rows_prefix("1401"))
    asyncio.run(parser._get_tb_rows_prefix("6001"))
    assert session.execute.await_count == 1, (
        f"前缀取数触发了 {session.execute.await_count} 次查询 —— 批量读取被改回逐前缀查询"
    )


def test_all_tb_rows_query_is_deterministic() -> None:
    """全量读取必须带确定排序：否则内存前缀筛选的行序随计划漂，leaf_total 结果不稳定。"""
    q = "sa.select(TrialBalance).where"
    src = ENGINE_SRC[ENGINE_SRC.index("async def _all_tb_rows"):]
    assert ".order_by(TrialBalance.standard_account_code" in src, "_all_tb_rows 丢了排序"


def test_row_ref_check_runs_before_write_loop() -> None:
    """ROW 判定必须在 generate_all_reports 写入循环之前统一执行（防逐行 flush）。"""
    gen = ENGINE_SRC[ENGINE_SRC.index("async def generate_all_reports"):]
    gen = gen[:gen.index("async def _resolve_row_refs_via_acnr")]
    pre = gen.index("for config in (c for rows in configs.values() for c in rows):")
    loop = gen.index("for report_type in _TYPE_ORDER:")
    assert pre < loop, "ROW 统一判定不在写入循环之前"


def test_generate_report_loop_disables_autoflush() -> None:
    """求值循环必须包在 no_autoflush 里（逐行隐式 flush 在慢网络上每次 40 ms 往返）。"""
    body = ENGINE_SRC[ENGINE_SRC.index("async def _generate_report"):]
    body = body[:body.index("await self.db.flush()")]
    assert "with self.db.no_autoflush:" in body, "求值循环没有关闭自动 flush"
    assert "async with self.db.no_autoflush" not in body, "no_autoflush 是同步上下文管理器，不能用 async with"


def test_sum_tb_range_cached_per_parser() -> None:
    """同一区间的 SUM_TB 宽集合按区间缓存（不缓存时每行重复发同一条区间查询）。"""
    assert "self._tb_range_cache" in ENGINE_SRC
