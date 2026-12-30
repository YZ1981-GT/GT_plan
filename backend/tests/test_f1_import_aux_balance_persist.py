"""F1-2 从辅助余额归集：``persist=False`` 只归集不写库（spec page-4xx-and-open-without-write R2）。

打开底稿时前端自动取数带 persist=false，归集结果放进内存，F1-2 第一次编辑时整表保存；
按钮「从辅助余额表导入」不带参数，照旧写库。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import app.routers.wp_render_strategies._f1_import_export as mod


class _Rows:
    def __init__(self, rows):
        self._rows = list(rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _Session:
    async def execute(self, stmt, params=None):
        return _Rows([SimpleNamespace(project_id=uuid4(), audit_year=2025)])


def _setup(monkeypatch, existing):
    store = {mod._SHEET_ITEM_ID["F1-2"]: list(existing)}

    async def _segments(db, wp_id):
        return [SimpleNamespace(label="1年以内", key="within1")]

    async def _aggregate(db, project_id, year, segments):
        rows = [{"rowId": "a", "customerName": "甲公司"}, {"rowId": "b", "customerName": "乙公司"}]
        return rows, "供应商", 2

    async def _load(db, wp_id, item_id, field="remark"):
        return list(store.get(item_id, []))

    async def _upsert(db, wp_id, item_id, rows, field="remark", **kw):
        store[item_id] = list(rows)

    monkeypatch.setattr(mod, "_resolve_f1_segments", _segments)
    monkeypatch.setattr(mod, "aggregate_f1_detail_rows_from_aux", _aggregate)
    monkeypatch.setattr(mod, "load_json_rows", _load)
    monkeypatch.setattr(mod, "upsert_json_rows", _upsert)
    return store


def test_persist_false_returns_merged_rows_without_writing(monkeypatch):
    item = mod._SHEET_ITEM_ID["F1-2"]
    store = _setup(monkeypatch, [{"rowId": "m", "customerName": "甲公司", "endBalance": 9}])
    out = asyncio.run(mod.f1_import_aux_balance(wp_id=str(uuid4()), persist=False, db=_Session(), current_user=None))
    assert out["persisted"] is False
    assert out["imported_count"] == 1
    assert [r["customerName"] for r in out["merged_rows"]] == ["甲公司", "乙公司"]
    assert store[item] == [{"rowId": "m", "customerName": "甲公司", "endBalance": 9}]  # 没写库


def test_default_persists(monkeypatch):
    item = mod._SHEET_ITEM_ID["F1-2"]
    store = _setup(monkeypatch, [])
    out = asyncio.run(mod.f1_import_aux_balance(wp_id=str(uuid4()), db=_Session(), current_user=None))
    assert out["persisted"] is True
    assert "merged_rows" not in out
    assert [r["customerName"] for r in store[item]] == ["甲公司", "乙公司"]
