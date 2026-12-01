"""底稿公式求值的 errors 必须被消费（spec formula-explainability-and-operability-closure R3）。

`evaluate_wp_formula_expression` 返回 ``tuple[Decimal, list[str]]``，其中 Decimal 在取数失败时
是**占位 0**。安全完全取决于调用方是否判 ``errors`` —— 忘判就把「取不到数」写成 0。

本守卫做三件事：

1. **静态**：AST 扫 ``backend/app``，找出直接调 ``evaluate_wp_formula_expression`` 的函数，
   要求 errors 在同一函数体内被消费；不满足的以棘轮清单冻结（只许变短）。
2. **行为**：断言安全入口 ``evaluate_wp_formula_value`` 在 errors 非空时返回 ``None``
   —— 静态扫描看不出"返回值语义对不对"，只有真调一次才知道。
3. **契约**：两个入口的关键字参数集合必须一致（新增参数漏同步会打红）。

为什么判据是「errors 变量有 Load 引用」而不是正则找 ``if errors``：消费形态至少六种
（``if`` 条件 / ``extend`` / ``join`` / 并入返回值 / 作实参传出 / f-string），正则穷举必漏；
而"被读过"是这六种的公共必要条件。
"""
from __future__ import annotations

import ast
import inspect
from decimal import Decimal
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[2] / "app"
TARGET = "evaluate_wp_formula_expression"
SAFE_TARGET = "evaluate_wp_formula_value"

#: 已登记的未消费调用点（棘轮，只许变短）。格式 ``"相对路径::函数名"``。
#: 空集 = 当前全部调用方都消费了 errors。新增调用方若漏判，本守卫会打红并要求改代码而非加白。
_UNCONSUMED_BASELINE: frozenset[str] = frozenset()


class _CallSite:
    __slots__ = ("rel_path", "func_name", "consumed", "reason")

    def __init__(self, rel_path: str, func_name: str, consumed: bool, reason: str) -> None:
        self.rel_path = rel_path
        self.func_name = func_name
        self.consumed = consumed
        self.reason = reason

    @property
    def key(self) -> str:
        return f"{self.rel_path}::{self.func_name}"


def _is_target_call(node: ast.AST) -> bool:
    """``evaluate_wp_formula_expression(...)``：裸名字调用或属性调用（``mod.evaluate_...``）。"""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == TARGET
    if isinstance(func, ast.Attribute):
        return func.attr == TARGET
    return False


def _own_walk(func_node: ast.AST):
    """遍历函数体，但**不进入嵌套函数 / lambda**。

    🔴 必须这样：用 ``ast.walk`` 会让外层函数把内层 ``_eval`` 的调用也算成自己的，于是
    「外层没判 errors」被「内层判了」掩盖 —— 判据会稀释（实测 5 个调用方里 2 个是这样的重复
    计数）。嵌套函数自己会作为独立调用方被扫到，不会漏。
    """
    stack = list(ast.iter_child_nodes(func_node))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _error_names_from_assign(func_node: ast.AST) -> set[str]:
    """函数体里 ``value, errors = await evaluate_...(...)`` 的第二个解包目标名。"""
    names: set[str] = set()
    for node in _own_walk(func_node):
        if not isinstance(node, ast.Assign):
            continue
        value = node.value
        if isinstance(value, ast.Await):
            value = value.value
        if not _is_target_call(value):
            continue
        for target in node.targets:
            if isinstance(target, ast.Tuple) and len(target.elts) >= 2:
                second = target.elts[1]
                if isinstance(second, ast.Name):
                    names.add(second.id)
    return names


def _returns_target_directly(func_node: ast.AST) -> bool:
    """``return await evaluate_...(...)``：errors 原样交给上层，算已消费。"""
    for node in _own_walk(func_node):
        if not isinstance(node, ast.Return) or node.value is None:
            continue
        value = node.value
        if isinstance(value, ast.Await):
            value = value.value
        if _is_target_call(value):
            return True
    return False


def _name_is_read(func_node: ast.AST, name: str) -> bool:
    """``name`` 在函数体内出现过 ``Load`` 上下文的引用（= 被读过）。"""
    return any(
        isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)
        for node in _own_walk(func_node)
    )


def _enclosing_functions(tree: ast.AST) -> list[ast.AST]:
    out: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(node)
    return out


def _scan() -> list[_CallSite]:
    """扫 ``backend/app`` 下所有直接调用 TARGET 的函数，判定 errors 是否被消费。"""
    sites: list[_CallSite] = []
    for path in sorted(APP_ROOT.rglob("*.py")):
        try:
            tree = ast.parse(path.read_bytes(), filename=str(path))
        except SyntaxError:
            continue
        rel = str(path.relative_to(APP_ROOT.parents[1])).replace("\\", "/")
        for func in _enclosing_functions(tree):
            if not any(_is_target_call(n) for n in _own_walk(func)):
                continue
            # 求值器自己的定义体 / 安全入口内部的转发调用不算外部调用方
            if func.name in {TARGET, SAFE_TARGET}:
                continue
            if _returns_target_directly(func):
                sites.append(_CallSite(rel, func.name, True, "errors 原样返回给上层"))
                continue
            names = _error_names_from_assign(func)
            if not names:
                sites.append(_CallSite(rel, func.name, False, "求值结果未按 (value, errors) 解包"))
                continue
            read = {n for n in names if _name_is_read(func, n)}
            if read == names:
                sites.append(_CallSite(rel, func.name, True, f"errors 变量被读取：{sorted(read)}"))
            else:
                sites.append(_CallSite(
                    rel, func.name, False, f"errors 变量未被读取：{sorted(names - read)}"))
    return sites


def test_scan_finds_call_sites() -> None:
    """反向自检：扫描器必须真的扫到调用点 —— 分母为空时下面的判据会恒绿。"""
    sites = _scan()
    assert sites, "扫不到任何 evaluate_wp_formula_expression 调用方，判据恒绿"
    assert len(sites) >= 2, f"调用方只有 {len(sites)} 个，疑似扫描口径收窄：{[s.key for s in sites]}"


def test_all_call_sites_consume_errors() -> None:
    """每个调用方都必须消费 errors；未消费的必须在棘轮清单里。"""
    unconsumed = {s.key: s.reason for s in _scan() if not s.consumed}
    unexpected = {k: v for k, v in unconsumed.items() if k not in _UNCONSUMED_BASELINE}
    assert not unexpected, (
        "这些调用方拿到了求值器的占位 0 却没有消费 errors（会把「取不到数」写成 0）：\n"
        + "\n".join(f"  {k} —— {v}" for k, v in sorted(unexpected.items()))
        + "\n请改调 evaluate_wp_formula_value（取不到数返回 None），而不是把它加进棘轮清单。"
    )


def test_baseline_has_no_stale_entries() -> None:
    """棘轮不得虚高：清单里的每一项都必须确实扫得到且确实未消费。"""
    unconsumed = {s.key for s in _scan() if not s.consumed}
    stale = sorted(_UNCONSUMED_BASELINE - unconsumed)
    assert not stale, f"棘轮清单里这些项已不再是未消费状态，请从清单删除：{stale}"


def test_safe_and_raw_entries_share_keyword_contract() -> None:
    """安全入口与原入口的关键字参数集合必须一致（新增参数漏同步即打红）。"""
    from app.services.wp_formula_eval_service import (
        evaluate_wp_formula_expression,
        evaluate_wp_formula_value,
    )

    def _kwargs(fn) -> set[str]:
        return {
            name for name, p in inspect.signature(fn).parameters.items()
            if p.kind is inspect.Parameter.KEYWORD_ONLY
        }

    raw, safe = _kwargs(evaluate_wp_formula_expression), _kwargs(evaluate_wp_formula_value)
    assert raw == safe, (
        f"两个入口的关键字参数不一致：原入口独有 {sorted(raw - safe)}，"
        f"安全入口独有 {sorted(safe - raw)}"
    )


@pytest.mark.asyncio
async def test_safe_entry_returns_none_when_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """行为判据：errors 非空 ⇒ 安全入口返回 None，不把占位值交出去。

    静态扫描看不出返回值语义对不对；这里替换掉**被调的那一层**（原入口），
    断言安全入口自己的收口行为。
    """
    from app.services import wp_formula_eval_service as svc

    async def _fake(_db, **_kwargs):
        # 模拟真实失败形态：求值器给占位 0 + 非空 errors
        return Decimal("0"), ["TB('1001','期末余额')：取不到数"]

    monkeypatch.setattr(svc, "evaluate_wp_formula_expression", _fake)
    value, errors = await svc.evaluate_wp_formula_value(
        None, project_id=None, year=2025, expression="TB('1001','期末余额')")
    assert value is None, "errors 非空时安全入口仍交出了可写入的值"
    assert errors == ["TB('1001','期末余额')：取不到数"], "errors 必须原样传出供调用方展示"


@pytest.mark.asyncio
async def test_safe_entry_passes_through_legitimate_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """合法的 0（无 errors）必须照常返回 —— 否则会把「真为零」误判成「取不到」。"""
    from app.services import wp_formula_eval_service as svc

    async def _fake(_db, **_kwargs):
        return Decimal("0"), []

    monkeypatch.setattr(svc, "evaluate_wp_formula_expression", _fake)
    value, errors = await svc.evaluate_wp_formula_value(
        None, project_id=None, year=2025, expression="TB('1001','期末余额')")
    assert value == Decimal("0"), "无 errors 的 0 是合法取数结果，不能被当成失败"
    assert errors == []
