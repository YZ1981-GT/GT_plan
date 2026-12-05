"""启动引导等数据库就绪（Docker Desktop 刚启动时 PG 容器晚于后端就绪，迁移一次连不上就崩）。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "run_uvicorn.py"


def _load(monkeypatch):
    # 模块导入时会跑预引导迁移；置 GT_BOOTSTRAP_DONE 跳过
    monkeypatch.setenv("GT_BOOTSTRAP_DONE", "1")
    monkeypatch.delenv("GT_EXPECTED_CANDIDATE_TREE_OID", raising=False)
    spec = importlib.util.spec_from_file_location("_run_uvicorn_under_test", _PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeEngine:
    def __init__(self, outcomes, calls):
        self._outcomes, self._calls = outcomes, calls

    def connect(self):
        engine = self

        class _Ctx:
            async def __aenter__(self):
                engine._calls.append(1)
                out = engine._outcomes.pop(0)
                if isinstance(out, BaseException):
                    raise out

                class _Conn:
                    async def execute(self, _stmt):
                        return None

                return _Conn()

            async def __aexit__(self, *a):
                return False

        return _Ctx()

    async def dispose(self):
        return None


def _patch_engine(monkeypatch, outcomes):
    calls: list[int] = []
    import sqlalchemy.ext.asyncio as sa_async

    monkeypatch.setattr(sa_async, "create_async_engine", lambda *a, **k: _FakeEngine(outcomes, calls))
    return calls


def _refused():
    return OSError(10061, "Multiple exceptions: [Errno 10061] Connect call failed ('127.0.0.1', 5432)")


async def _no_sleep(_s):
    return None


@pytest.mark.asyncio
async def test_retries_while_refused_then_succeeds(monkeypatch):
    mod = _load(monkeypatch)
    calls = _patch_engine(monkeypatch, [_refused(), ConnectionRefusedError(), None])
    monkeypatch.setattr(mod.asyncio, "sleep", _no_sleep)
    await mod._wait_for_database("postgresql+asyncpg://u:p@127.0.0.1:5432/db")
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_non_connection_error_raises_immediately(monkeypatch):
    mod = _load(monkeypatch)
    calls = _patch_engine(monkeypatch, [ValueError("password authentication failed"), None])
    with pytest.raises(ValueError):
        await mod._wait_for_database("postgresql+asyncpg://u:p@127.0.0.1:5432/db")
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_gives_up_after_budget_with_hint(monkeypatch):
    mod = _load(monkeypatch)
    monkeypatch.setenv("GT_DB_WAIT_SECONDS", "0")
    _patch_engine(monkeypatch, [_refused()])
    with pytest.raises(RuntimeError, match="audit-postgres"):
        await mod._wait_for_database("postgresql+asyncpg://u:p@127.0.0.1:5432/db")


@pytest.mark.asyncio
async def test_skips_non_postgres(monkeypatch):
    mod = _load(monkeypatch)
    calls = _patch_engine(monkeypatch, [])
    await mod._wait_for_database("sqlite+aiosqlite:///:memory:")
    assert calls == []


def test_cleanup_module():
    sys.modules.pop("_run_uvicorn_under_test", None)
