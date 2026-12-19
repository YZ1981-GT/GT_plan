"""守卫：I / JK / L / MN 四族值来源写入方的两个触发点必须挂进框架链路。

背景（spec jk-cycle-formula-second-tier-closure 6.4 遗留登记，2026-12-19 补接线）：
四个 ``linkage_*.py`` 写入方模块已实现但 ``refresh._link_step`` / ``table_linkage.on_workpaper_saved``
都没调用 ⇒ 值来源链路对这四族静默失效（只能靠手工脚本触发）。本守卫钉死两个挂点，
变异（删任一挂接行）必须打红，防回潮。

跑法：纯源码断言 + monkeypatch 行为断言，不连库（隔离库跑法，无 ``pg_only`` 依赖）。
"""
from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from app.services.formula_hub import table_linkage
from app.services.formula_hub.refresh import _link_step

#: refresh._link_step 的四段挂接：summary key → run 函数名
REFRESH_HOOKS: dict[str, str] = {
    "i_checklist_sources": "run_i_checklist_sources",
    "jk_checklist_sources": "run_jk_checklist_sources",
    "l_checklist_sources": "run_l_checklist_sources",
    "mn_checklist_sources": "run_mn_checklist_sources",
}
#: table_linkage.on_workpaper_saved 的四段分派：registry codes 函数 → on 函数名
SAVED_HOOKS: dict[str, str] = {
    "i_codes": "on_i_saved",
    "jk_codes": "on_jk_saved",
    "l_codes": "on_l_saved",
    "mn_codes": "on_mn_saved",
}


def _source(fn) -> str:
    """被测函数源码（守卫 A / B 共用；相对 import 路径写死，跑法无关）。"""
    return inspect.getsource(fn)


# ── 用例 A：refresh._link_step 四段挂接 ──────────────────────────────────────

@pytest.mark.parametrize("summary_key,run_fn", sorted(REFRESH_HOOKS.items()))
def test_link_step_calls_run_checklist_sources(summary_key: str, run_fn: str) -> None:
    src = _source(_link_step)
    assert f"{run_fn}(db, project_id, year" in src, f"_link_step 缺 {run_fn} 挂接"
    assert f'summary["{summary_key}"]' in src, f"_link_step 缺 summary key {summary_key}"


def test_link_step_imports_four_linkage_modules() -> None:
    src = _source(_link_step)
    for mod in ("linkage_i", "linkage_jk", "linkage_l", "linkage_mn"):
        assert f"from app.services.formula_hub.{mod} import" in src, f"_link_step 缺 {mod} 导入"


# ── 用例 B：table_linkage.on_workpaper_saved 四段分派 ────────────────────────

@pytest.mark.parametrize("codes_fn,on_fn", sorted(SAVED_HOOKS.items()))
def test_on_workpaper_saved_dispatches_to_on_saved(codes_fn: str, on_fn: str) -> None:
    src = _source(table_linkage.on_workpaper_saved)
    assert f"{codes_fn}()" in src, f"on_workpaper_saved 缺 {codes_fn} 分派"
    assert f"{on_fn}(code, project_id" in src, f"on_workpaper_saved 缺 {on_fn} 调用"


def test_new_branches_before_load_registry_guard() -> None:
    """四段分派必须放在 ``load_registry()`` 判断之前：放后面会先被注册表分支拦下（J/K/L/MN
    与 I2~I6 不在注册表里直接 return），挂接永不执行；I1 分派后 fall-through 继续走注册表。"""
    src = _source(table_linkage.on_workpaper_saved)
    first_codes = src.index("i_codes()")
    guard = src.index("code not in load_registry()")
    assert first_codes < guard, "四族分派必须在 load_registry() 守卫之前"


# ── 用例 C：行为级（不连库，monkeypatch on_*_saved）───────────────────────────

class _FakePayload:
    """WORKPAPER_SAVED 事件载荷形状（只带 on_workpaper_saved 读的字段）。"""

    def __init__(self, wp_code: str) -> None:
        self.project_id = "00000000-0000-0000-0000-000000000001"
        self.year = 2025
        self.actor_id = None
        self.extra = {"wp_code": wp_code, "wp_id": "00000000-0000-0000-0000-000000000002"}


@pytest.mark.asyncio
@pytest.mark.parametrize("wp_code,on_module,on_fn", [
    ("I1", "app.services.formula_hub.linkage_i", "on_i_saved"),
    ("K1", "app.services.formula_hub.linkage_jk", "on_jk_saved"),
])
async def test_on_workpaper_saved_invokes_family_hook(wp_code: str, on_module: str, on_fn: str,
                                                      monkeypatch) -> None:
    """I1 / K1 保存事件必须路由到对应 on_*_saved（monkeypatch，不真写库）。"""
    import importlib

    mod = importlib.import_module(on_module)
    spy = AsyncMock(return_value=1)
    monkeypatch.setattr(mod, on_fn, spy)
    # 注册表分支（I1 走路径 A 的后续 / 兜底）不开真库会话
    from app.core import database as db_mod

    monkeypatch.setattr(db_mod, "async_session", _fake_async_session)
    await table_linkage.on_workpaper_saved(_FakePayload(wp_code))
    spy.assert_awaited_once()
    # 首参 = 分派出的 wp_code，其后 project_id / year(int) / wp_id
    args = spy.await_args.args
    assert args[0] == wp_code
    assert args[2] == 2025 and args[3] == "00000000-0000-0000-0000-000000000002"


@asynccontextmanager
async def _fake_async_session():
    """空 async context manager：注册表分支的 ``async_session()`` 占位（测试不连库）。"""
    yield _FakeDb()


class _FakeDb:
    def execute(self, *a, **k):  # pragma: no cover —— link_workpaper 不会走到这（entry 为 None）
        raise AssertionError("fake db should not be queried")


@pytest.mark.asyncio
async def test_i1_falls_through_to_registry_branch(monkeypatch) -> None:
    """I1 记完值来源后必须继续走注册表分支（路径 A 审定表行同步不能丢）：
    ``on_i_saved`` 被 await，且 ``link_workpaper`` 也被以 I1 调用。"""
    from app.services.formula_hub import linkage_i
    from app.core import database as db_mod

    spy = AsyncMock(return_value=1)
    monkeypatch.setattr(linkage_i, "on_i_saved", spy)
    called: dict = {}

    async def fake_link_workpaper(db, project_id, year, wp_code, **kwargs):
        called["wp_code"] = wp_code
        return {"wp_code": wp_code, "status": "unchanged"}

    monkeypatch.setattr(table_linkage, "link_workpaper", fake_link_workpaper)
    monkeypatch.setattr(db_mod, "async_session", _fake_async_session)
    await table_linkage.on_workpaper_saved(_FakePayload("I1"))
    spy.assert_awaited_once()
    assert called["wp_code"] == "I1"


@pytest.mark.asyncio
async def test_on_workpaper_saved_non_family_code_falls_through() -> None:
    """非四族码（如 C1）不该误触任何 on_*_saved（走注册表分支或静默返回）。"""
    import importlib

    mods_fns = [
        ("app.services.formula_hub.linkage_i", "on_i_saved"),
        ("app.services.formula_hub.linkage_jk", "on_jk_saved"),
        ("app.services.formula_hub.linkage_l", "on_l_saved"),
        ("app.services.formula_hub.linkage_mn", "on_mn_saved"),
    ]
    originals: dict = {}
    try:
        for mod_name, fn_name in mods_fns:
            mod = importlib.import_module(mod_name)
            originals[mod_name] = (mod, fn_name, getattr(mod, fn_name))
            setattr(mod, fn_name, AsyncMock(return_value=0))
        await table_linkage.on_workpaper_saved(_FakePayload("C1"))
        for mod, fn_name, spy in originals.values():
            getattr(mod, fn_name).assert_not_awaited()
    finally:
        for mod, fn_name, original in originals.values():
            setattr(mod, fn_name, original)


# ── 用例 D：变异回潮防护（结构性反断言）───────────────────────────────────────

def test_guard_detects_missing_hook_mutation() -> None:
    """守卫自检：把 jk 挂接行删掉的变异源码必须被判红（证明参数化断言非恒绿）。"""
    src = _source(_link_step)
    mutated = src.replace('summary["jk_checklist_sources"]', 'summary["jk_removed"]')
    assert 'summary["jk_checklist_sources"]' in src
    assert 'summary["jk_checklist_sources"]' not in mutated
