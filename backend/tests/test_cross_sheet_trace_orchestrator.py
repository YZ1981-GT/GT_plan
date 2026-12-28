"""跨 sheet 解析器同步契约回归测试。

``CrossSheetResolver.resolve`` 保持**同步纯 BFS**（公式字符串 BFS + snapshot cell 提取 + 环检测 / 深度截断），
不在同步上下文内 ``await`` / ``asyncio.run``；在已运行的事件循环中调用不得抛 "event loop is already running"。
生产调用方是 ``wp_formula`` 与 ``wp_formula_eval_service``。原异步编排器与 ``cross-sheet-trace`` 接口
无前端调用，已于 2026-12-28 删除。
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import os
from pathlib import Path

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-unit-tests")

import pytest

from app.services.custom_query.cross_sheet_resolver import (
    CrossSheetResolver,
    _cell_ref_to_indices,
    cross_sheet_resolver,
)


def _snapshot_with_formula(sheet_name: str, cell_ref: str, formula: str) -> dict:
    """Build a parsed_data snapshot where sheet!cell holds a given formula."""
    row_idx, col_idx = _cell_ref_to_indices(cell_ref)
    assert row_idx is not None and col_idx is not None
    return {
        "univer_snapshot": {
            "sheets": [
                {
                    "name": sheet_name,
                    "cellData": {str(row_idx): {str(col_idx): {"f": formula}}},
                }
            ]
        }
    }


# ─── 1. 同步纯函数契约（不在同步上下文内 await / asyncio.run）─────────────────


def test_resolver_resolve_is_synchronous_not_coroutine():
    """CrossSheetResolver.resolve 必须是同步方法（非 coroutine function）。"""
    assert not inspect.iscoroutinefunction(CrossSheetResolver.resolve)


def test_resolver_resolve_source_has_no_await_or_asyncio_run():
    """回归守卫：同步 BFS 方法体内不得出现 `await` 或 `asyncio.run(`。

    异步 IO 只允许存在于 orchestrator 的 await 中；同步纯 BFS 若内联 await /
    asyncio.run 会在运行 loop 抛错（防回归标注的 async pitfall）。
    """
    src = inspect.getsource(CrossSheetResolver.resolve)
    assert "await " not in src, "sync BFS resolve() must not contain `await`"
    assert "asyncio.run(" not in src, "sync BFS resolve() must not call asyncio.run"


def test_resolver_resolve_pure_bfs_without_event_loop():
    """纯同步上下文（无 running loop）下 resolve() 正常返回 BFS 链。"""
    snap = _snapshot_with_formula("Sheet1", "A1", "=Sheet2!B2")
    resp = cross_sheet_resolver.resolve(snap, "Sheet1", "A1", max_depth=3)
    # root(Sheet1!A1) → referenced(Sheet2!B2)
    assert len(resp.chain) == 2
    assert resp.chain[0].uri == "Sheet1!A1"
    assert resp.chain[1].uri == "Sheet2!B2"
    assert resp.chain[0].resolve_missed is True  # 无 catalog → snapshot fallback


@pytest.mark.asyncio
async def test_resolver_resolve_inside_running_loop_does_not_raise():
    """核心 pitfall 守卫：在已运行的事件循环中调用同步 resolve() 不得抛错。

    `_sync_resolve` 探测到 running loop → 返回 None（降级 snapshot fallback），
    绝不 `asyncio.run` / `await` 于同步上下文，故不产生 "event loop is already
    running" RuntimeError。
    """
    assert asyncio.get_running_loop() is not None  # 确认处于运行的 loop 中
    snap = _snapshot_with_formula("审定表", "A2", "=明细表!E100")
    # 直接同步调用（不 await）——不得抛异常
    resp = cross_sheet_resolver.resolve(snap, "审定表", "A2", max_depth=3)
    assert len(resp.chain) == 2
    for node in resp.chain:
        assert node.resolve_missed is True  # running loop → 全部降级 fallback


# ─── 2. BFS 只有一份 ─────────────────────────────────────────────────────────


def test_resolver_has_single_bfs():
    """结构判据：返回 RefChainResponse 的方法只有 ``resolve`` 一个（防复制出第二份 BFS）。"""
    src = Path(inspect.getsourcefile(CrossSheetResolver)).read_text(encoding="utf-8")
    cls = next(n for n in ast.walk(ast.parse(src))
               if isinstance(n, ast.ClassDef) and n.name == "CrossSheetResolver")
    bfs_methods = [
        n.name for n in cls.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        and isinstance(n.returns, ast.Name) and n.returns.id == "RefChainResponse"
    ]
    assert bfs_methods == ["resolve"], f"CrossSheetResolver 有多份 BFS：{bfs_methods}"
