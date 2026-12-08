# -*- coding: utf-8 -*-
"""重发布工具：批量取目标 + `--check` 真的不落库。

spec: workpaper-sync-online-edit-availability-closure · R2

🔴 2026-12-08 首版 `--check` 用「发布完再 `session.rollback()`」，而发布链内部
`ContentMutationService.commit` 自己 commit ⇒ 12 份真实底稿被真的重发布。
本文件第二例在真 PG 上复现「被调方自己 commit」并断言预演仍整体回滚。
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import uuid
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fix" / "republish_entry_from_template.py"


def _load():
    spec = importlib.util.spec_from_file_location("republish_entry_from_template", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


M = _load()


def test_targets_are_stale_and_unbound_only_deduped_and_filterable():
    report = {"items": [
        {"entry_id": "xlsx/a", "wp_id": "w1", "state": "stale", "client": "重庆和平药房"},
        {"entry_id": "xlsx/a", "wp_id": "w1", "state": "stale", "client": "重庆和平药房"},
        {"entry_id": "xlsx/b", "wp_id": "w2", "state": "unbound", "client": "重药控股安徽"},
        {"entry_id": "xlsx/c", "wp_id": "w3", "state": "current", "client": "重药控股安徽"},
        {"entry_id": "xlsx/d", "wp_id": "w4", "state": "not_offered", "client": "重药控股安徽"},
        {"entry_id": "xlsx/e", "wp_id": "w5", "state": "no_contract", "client": "重药控股安徽"},
    ]}
    assert M.targets_from_report(report) == [
        ("xlsx/a", "w1", "重庆和平药房"), ("xlsx/b", "w2", "重药控股安徽")]
    # 逐批放行：按客户名子串只取一批
    assert M.targets_from_report(report, client_filter="安徽") == [("xlsx/b", "w2", "重药控股安徽")]


@pytest.mark.pg_only
def test_check_scope_rolls_back_even_when_callee_commits():
    table = f"tmp_republish_scope_probe_{uuid.uuid4().hex[:8]}"

    async def go() -> bool:
        import sqlalchemy as sa

        engine = M._engine()
        try:
            async with M._session_scope(engine, apply=False) as session:
                await session.execute(sa.text(f"CREATE TABLE {table} (x int)"))
                await session.execute(sa.text(f"INSERT INTO {table} VALUES (1)"))
                # 与 ContentMutationService.commit 同形：被调方自己 commit
                await session.commit()
                await session.execute(sa.text(f"INSERT INTO {table} VALUES (2)"))
                await session.commit()
            async with engine.connect() as conn:
                return bool((await conn.execute(
                    sa.text("SELECT to_regclass(:t) IS NOT NULL"), {"t": table})).scalar_one())
        finally:
            async with engine.begin() as conn:
                await conn.execute(sa.text(f"DROP TABLE IF EXISTS {table}"))
            await engine.dispose()

    assert asyncio.run(go()) is False, "预演里被调方 commit 后，外层回滚必须连它一起撤掉"
