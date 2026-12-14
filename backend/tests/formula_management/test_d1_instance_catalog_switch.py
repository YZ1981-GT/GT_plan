"""D1 公式中心接入实例公式清单 + 开关（spec d1-formula-center-instance-driven 任务 4 / 任务 9，R1.1–R1.3 / R7）。

手写目录 ``D1_CATALOG`` 已退役（任务 9），D1 只读元数据生成物 ``formula_meta/d1.json``：

- 开关默认开：D1 条目全部来自 ``d1_formula_instance``（表过滤 / 稳定 id / 当前值），契约字段齐全；
- 实例读不到 / 组装出错 ⇒ 元数据原样、每条 ``degraded``；
- 开关关（一键回退）：元数据原样（84 条、不过滤、不展开、不带当前值、不带 ``degraded``），实例一次都不读；
- 元数据读不出 ⇒ 开、关都返回空，不抛错；
- 其他循环：开关开与关输出逐条相同；D1 已不在 ``CYCLE_SHEET_FORMULAS``。
"""
from __future__ import annotations

import types
import uuid
from pathlib import Path

import pytest

import app.routers.wp_formula as wp_formula_router
from app.core.config import settings
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS
from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub.value_provenance import wp_value_key

WP_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
PROJECT_ID = uuid.UUID("99999999-8888-7777-6666-555555555555")
CONTRACT = {"id", "row_code", "row_name", "formula", "formula_category", "formula_description",
            "formula_source", "sheet_codes", "readonly"}
#: 实例里可见的表（故意不含 D1-9 / D1-16 / 附注国企，验证表过滤）
VISIBLE = frozenset({"D1", "D1A", *(f"D1-{i}" for i in range(1, 9)), *(f"D1-{i}" for i in range(10, 16)), "附注上市"})
PLEDGE_KEY = wp_value_key(str(WP_ID), "D1-pledge-rows", "_aggregate", "pledgeRatio")


async def _surfaced(monkeypatch, wp_code: str) -> list[dict]:
    async def fake_code(_db, _wp):
        return wp_code

    monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
    wp = types.SimpleNamespace(id=WP_ID, project_id=PROJECT_ID)
    return await wp_formula_router._build_surfaced_formulas(None, wp)


def _snapshot() -> fi.InstanceSnapshot:
    return fi.InstanceSnapshot(wp_id=str(WP_ID), sheets=VISIBLE, values={PLEDGE_KEY: "0.25"},
                               **fi.note_type_facts({}))


@pytest.fixture
def switch_on(monkeypatch):
    monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", True)


@pytest.fixture
def switch_off(monkeypatch):
    monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", False)


@pytest.fixture
def fake_instance(monkeypatch):
    calls: list[tuple] = []

    async def fake_load(_db, wp_id, project_id, _meta, *, sheet_loader=None):
        calls.append((wp_id, project_id))
        return _snapshot()

    monkeypatch.setattr(fi, "load_snapshot", fake_load)
    return calls


def test_switch_declared_default_on_and_wired(monkeypatch):
    assert type(settings).model_fields["D1_INSTANCE_CATALOG_ENABLED"].default is True
    src = (Path(wp_formula_router.__file__)).read_text(encoding="utf-8")
    # spec formula-center-generalization-and-coverage C6：接线改为按登记科目分派，开关经 instance_on 传给实例服务
    assert "if base in META_SUBJECTS:" in src and "surfaced_for_wp(db, wp, base)" in src, (
        "_build_surfaced_formulas 缺读元数据科目的分派接线")
    from app.services.formula_hub.formula_instance import instance_on

    for flag in (True, False):
        monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", flag)
        assert instance_on("D1") is flag, "D1 开关须传给实例服务"


def test_handwritten_catalog_retired():
    """D1 不再并入静态目录总表，也不再有手写 D1_CATALOG（防有人把手写目录加回来）。"""
    import app.routers.wp_surfaced_d1 as d1_mod

    assert "D1" not in CYCLE_SHEET_FORMULAS
    assert not hasattr(d1_mod, "D1_CATALOG")


@pytest.mark.parametrize("wp_code", ["D1", "D1-4"])
async def test_switch_on_rows_come_from_instance(monkeypatch, switch_on, fake_instance, wp_code):
    rows = await _surfaced(monkeypatch, wp_code)
    assert fake_instance == [(WP_ID, PROJECT_ID)]
    assert rows == fi.build_entries(fi.load_meta(), _snapshot())
    assert rows and all(r["id"].startswith("D1:") for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert CONTRACT <= r.keys() and r["readonly"] is True
        assert not r.get("degraded")
        # 前端 classifyFormulaRowKind：这两类来源会被归为 extraction，实例条目须仍是 surfaced
        assert not str(r["formula_source"]).startswith("四表提取") and r["formula_source"] != "Tier B 溯源"
    sheets = {r["id"].split(":")[1] for r in rows}
    assert not sheets & {"D1-9", "D1-16", "附注国企"}, "实例里不可见的表不得出条目"
    pledge = [r for r in rows if r.get("value_key") == PLEDGE_KEY]
    assert len(pledge) == 1 and pledge[0]["current_value"] == "0.25"


async def test_switch_on_instance_read_failure_returns_degraded(monkeypatch, switch_on):
    async def broken(*_a, **_k):
        raise RuntimeError("render-config 读不到")

    monkeypatch.setattr(fi, "load_snapshot", broken)
    rows = await _surfaced(monkeypatch, "D1")
    assert rows == fi.degraded_entries(fi.load_meta())
    assert rows and all(r["degraded"] is True and r["id"].startswith("D1:") for r in rows)


async def test_switch_on_assembly_failure_returns_degraded(monkeypatch, switch_on, fake_instance):
    def broken(*_a, **_k):
        raise KeyError("组装出错")

    monkeypatch.setattr(fi, "build_entries", broken)
    rows = await _surfaced(monkeypatch, "D1")
    assert rows == fi.degraded_entries(fi.load_meta()) and rows


@pytest.mark.parametrize("wp_code", ["D1", "D1-2"])
async def test_switch_off_serves_meta_as_is_and_never_reads_instance(monkeypatch, switch_off, wp_code):
    async def boom(*_a, **_k):
        raise AssertionError("开关关时不得读实例")

    monkeypatch.setattr(fi, "load_snapshot", boom)
    monkeypatch.setattr(fi, "build_for_wp", boom)
    rows = await _surfaced(monkeypatch, wp_code)
    meta = fi.load_meta()
    assert rows == fi.static_entries(meta)
    assert len(rows) == len(meta) == 84, "回退后公式中心须仍有元数据全部条目（两版附注共用一份）"
    assert {r["id"].split(":")[2] for r in rows} == {e["id"] for e in meta}
    for r in rows:
        assert CONTRACT <= r.keys() and r["readonly"] is True and r["id"].startswith("D1:")
        assert not ({"degraded", "instance_key", "current_value", "value_key", "value_unit"} & r.keys()), r["id"]


#: 开关关时每条的键集合 = 基准分支 ca30e7141（本 spec 改动前）开关关输出的键集合。新增字段（多段值 / 逐行摘要 /
#: 勾稽结果）一律不得出现在开关关的输出里（R12.2）。
BASE_OFF_KEYS = frozenset({"formula", "formula_category", "formula_description", "formula_source", "id",
                           "readonly", "row_code", "row_name", "sheet_codes", "template_ref"})
NEW_FIELDS = {"current_values", "value_summary", "check_status", "value_unit"}


class _RecordingSession:
    """只记录不应答的会话：开关关时任何一次 execute（含值来源 / 运行记录查询）都算读库。"""

    def __init__(self):
        self.statements: list[str] = []

    def begin_nested(self):
        raise AssertionError("开关关时不得开保存点读库")

    async def execute(self, stmt, params=None):
        self.statements.append(str(stmt))
        raise AssertionError(f"开关关时不得读库: {str(stmt)[:80]}")


@pytest.mark.parametrize("wp_code", ["D1", "D1-12"])
async def test_switch_off_never_reads_value_sources_and_bytes_unchanged(monkeypatch, switch_off, wp_code):
    """R12.2：开关关 ⇒ 不读值来源（``_read_wp_values`` 未调用、会话 ``execute`` 一次未调用）、不带新增字段，
    输出与改动前现状字节一致。

    字节对照基准：元数据原样 ``static_entries``（开关关的既定输出）按 ``json.dumps(sort_keys=True)`` 比，键集合钉成
    基准分支 ca30e7141 的开关关键集合 ``BASE_OFF_KEYS``。任务 7.3 执行时另用一次性脚本把基准分支的
    ``static_entries`` + 基准分支的 ``d1.json`` 与本分支开关关输出逐字节比过：82 条完全相同（元数据只改了
    ``file`` 字段，不进输出）。
    """
    import json

    called: list[tuple] = []
    original = fi._read_wp_values

    async def spy(*args, **kwargs):
        called.append(args)
        return await original(*args, **kwargs)

    monkeypatch.setattr(fi, "_read_wp_values", spy)

    async def fake_code(_db, _wp):
        return wp_code

    monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
    db = _RecordingSession()
    wp = types.SimpleNamespace(id=WP_ID, project_id=PROJECT_ID)
    rows = await wp_formula_router._build_surfaced_formulas(db, wp)

    assert called == [] and db.statements == [], "开关关时不得读值来源（也不得读运行记录）"
    assert rows and len(rows) == 84
    union = {k for r in rows for k in r}
    assert union == BASE_OFF_KEYS, sorted(union ^ BASE_OFF_KEYS)
    assert not any(NEW_FIELDS & r.keys() for r in rows)
    expected = fi.static_entries(fi.load_meta())
    assert json.dumps(rows, sort_keys=True, ensure_ascii=False) == json.dumps(expected, sort_keys=True,
                                                                              ensure_ascii=False)


@pytest.mark.parametrize("instance", [True, False])
async def test_meta_unreadable_returns_empty_not_error(monkeypatch, fake_instance, instance):
    monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", instance)

    def no_meta(*_a, **_k):
        raise FileNotFoundError("d1.json")

    monkeypatch.setattr(fi, "load_meta", no_meta)
    assert await _surfaced(monkeypatch, "D1") == []
    assert fake_instance == []


async def test_meta_content_broken_returns_empty_not_error(monkeypatch, switch_off):
    monkeypatch.setattr(fi, "load_meta", lambda *_a, **_k: [{"id": "x"}])  # 缺 sheets 以外的必备字段
    monkeypatch.setattr(fi, "_canonical_sheets", lambda *_a, **_k: ["D1-1"])
    assert await _surfaced(monkeypatch, "D1") == []


OTHER_CODES = sorted({*CYCLE_SHEET_FORMULAS.keys(), "E1", "D0-1", "I1", "D1A"} - {"D1"})


@pytest.mark.parametrize("wp_code", OTHER_CODES)
async def test_other_cycles_unaffected_by_switch(monkeypatch, fake_instance, wp_code):
    monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", False)
    off = await _surfaced(monkeypatch, wp_code)
    monkeypatch.setattr(settings, "D1_INSTANCE_CATALOG_ENABLED", True)
    assert await _surfaced(monkeypatch, wp_code) == off
    assert fake_instance == []
