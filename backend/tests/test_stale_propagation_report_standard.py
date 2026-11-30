"""依赖图传播写报表过期：只标本项目准则下的行次。

缺陷（2026-11-30 【测试】安徽 soe 单体实测）：图键 ``REPORT:{行次}:{准则}:{报表类型}`` 写库时只取行次，
listed / soe 合并的依赖边把 soe 单体的 BS-042 / BS-053 标过期 —— 报表重算后约 1 秒又被标回，
交付件出具门禁「报表行已过期」永远过不去。
"""
from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager

import pytest

from app.services import stale_propagation_engine as spe
from app.services.stale_propagation_engine import _report_targets


def test_report_targets_drop_other_standards():
    uris = [
        "REPORT:BS-042:listed_standalone:balance_sheet",
        "REPORT:BS-053:soe_consolidated:balance_sheet",
        "REPORT:BS-053:soe_standalone:balance_sheet",
        "REPORT:BS-027::",
    ]
    codes, pairs = _report_targets(uris, "soe_standalone")
    assert codes == ["BS-027"]
    assert pairs == {"balance_sheet": {"BS-053"}}


def test_report_targets_unknown_standard_marks_by_code():
    """准则取不到：退回按行次标（宁可多标不漏标），且不按报表类型拆。"""
    codes, pairs = _report_targets(
        ["REPORT:BS-042:listed_standalone:balance_sheet", "REPORT:IS-001:soe_standalone:income_statement"], None)
    assert codes == ["BS-042", "IS-001"] and pairs == {}


class _Result:
    rowcount = 1


class _FakeSession:
    def __init__(self, log):
        self.log = log

    async def execute(self, stmt, params=None):
        self.log.append((str(stmt), params))
        return _Result()

    @asynccontextmanager
    async def begin_nested(self):
        yield

    async def commit(self):
        self.log.append(("COMMIT", None))

    async def rollback(self):
        self.log.append(("ROLLBACK", None))


def _run(monkeypatch, uris, standard):
    log: list = []

    @asynccontextmanager
    async def factory():
        yield _FakeSession(log)

    async def fake_standard(_session, _pid):
        return standard

    monkeypatch.setattr(spe, "async_session_factory", factory)
    monkeypatch.setattr(spe, "_project_report_standard", fake_standard)
    engine = spe.StalePropagationEngine.__new__(spe.StalePropagationEngine)
    counts = asyncio.run(engine._mark_stale_by_uri(uris, uuid.uuid4(), 2025))
    return counts, [(s, p) for s, p in log if p is not None]


def test_mark_stale_skips_other_standard_rows(monkeypatch):
    counts, stmts = _run(monkeypatch, [
        "REPORT:BS-042:listed_standalone:balance_sheet",
        "REPORT:BS-053:soe_consolidated:balance_sheet",
    ], "soe_standalone")
    assert stmts == [] and counts["report"] == 0


def test_mark_stale_same_standard_by_type(monkeypatch):
    counts, stmts = _run(monkeypatch, [
        "REPORT:BS-053:soe_standalone:balance_sheet",
        "REPORT:BS-027::",
    ], "soe_standalone")
    assert counts["report"] == 2
    by_type = [p for s, p in stmts if "report_type" in s]
    plain = [p for s, p in stmts if "report_type" not in s]
    assert [p["codes"] for p in plain] == [["BS-027"]]
    assert [(p["rtype"], p["codes"]) for p in by_type] == [("balance_sheet", ["BS-053"])]


@pytest.mark.parametrize("standard", [None])
def test_mark_stale_unknown_standard_keeps_old_behavior(monkeypatch, standard):
    counts, stmts = _run(monkeypatch, ["REPORT:BS-042:listed_standalone:balance_sheet"], standard)
    assert [p["codes"] for _, p in stmts] == [["BS-042"]] and counts["report"] == 1


def test_on_change_skip_modules_filters_targets():
    """报表重算后发的 REPORT_ROW_CHANGED：只标下游底稿 / 附注，报表行不标回过期。"""
    from unittest.mock import AsyncMock

    engine = spe.StalePropagationEngine.__new__(spe.StalePropagationEngine)
    engine.__dict__.update(
        _graph={"REPORT:BS-027::": ["REPORT:BS-053:soe_standalone:balance_sheet", "NOTE:八、1"]},
        _reverse_graph={}, _identity_index={}, _identity_version=None, _degraded=False, _loaded=True,
    )
    engine._mark_stale_by_uri = AsyncMock(return_value={"wp": 0, "report": 0, "note": 1, "deliverable": 0})
    engine._notify_frontend = AsyncMock()
    engine._write_audit_log = AsyncMock()
    pid = "00000000-0000-0000-0000-000000000001"

    asyncio.run(engine.on_change("REPORT:BS-027::", pid, 2025, skip_modules=frozenset({"REPORT"})))
    assert engine._mark_stale_by_uri.await_args.args[0] == ["NOTE:八、1"]

    engine._mark_stale_by_uri.reset_mock()
    asyncio.run(engine.on_change("REPORT:BS-027::", pid, 2025))
    assert engine._mark_stale_by_uri.await_args.args[0] == [
        "REPORT:BS-053:soe_standalone:balance_sheet", "NOTE:八、1"]


def test_report_row_changed_handler_skips_report_module():
    """接线：_impl 里 REPORT_ROW_CHANGED 的处理函数必须带 skip_modules={'REPORT'}（AST，不靠文本）。"""
    import ast
    from pathlib import Path

    src = (Path(spe.__file__).parent / "event_handlers" / "_impl.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "_stale_engine_on_report_row_changed")
    calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "on_change"]
    assert calls, "处理函数里找不到 on_change 调用"
    kw = {k.arg: k.value for k in calls[0].keywords}
    assert "skip_modules" in kw and "REPORT" in ast.unparse(kw["skip_modules"])
