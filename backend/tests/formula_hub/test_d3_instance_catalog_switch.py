# -*- coding: utf-8 -*-
"""D3 实例清单开关两用例 + 旧目录退役（spec d3-formula-center-onboarding-pilot 任务 6.3，R4.2~R4.5 / R7.1 / R7.2）。

- 开关含 D3（默认）：``_build_surfaced_formulas`` 对 D3 底稿出实例条目（id 前缀 ``D3:``）；
- 开关不含 D3（一键回退）：出元数据原样（``static_entries``，id 不带前缀、不带 ``degraded``）；
- 旧目录退役：``CATALOG`` / ``CYCLE_SHEET_FORMULAS`` 无 D3 键、``D3_NO_COMPUTATION_SHEETS`` 已从
  ``wp_surfaced_d`` 删除（登记在 ``subject_guard_registry.D3_NO_COMPUTATION``）、``D3_SHARED_SHEETS``
  保留（实例服务读）；
- ``d3_note_main.warnings`` 五场景与任务 1.2 快照 ``warn_snapshot_before.json`` 逐字一致
  （快照在仓库 tmp 目录，不在时本组用例跳过——它是采集产物不是测试夹具）。
"""
from __future__ import annotations

import json
import types
import uuid
from pathlib import Path

import pytest

import app.routers.wp_formula as wp_formula_router
from app.core.config import Settings, settings
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS
from app.services.formula_hub import formula_instance as gi
from app.services.formula_hub.formula_subjects import SUBJECTS

WP_ID = uuid.UUID("af38d218-0000-0000-0000-000000000003")
PROJECT_ID = uuid.UUID("99999999-8888-7777-6666-555555555555")
REPO = Path(__file__).resolve().parents[3]
SNAPSHOT = REPO / "tmp_d3_formula_onboarding" / "warn_snapshot_before.json"


def _wp():
    return types.SimpleNamespace(id=WP_ID, project_id=PROJECT_ID)


# ── 旧目录退役（R4.2 / R4.3）──────────────────────────────────────────────────


def test_static_catalog_retired_for_d3():
    from app.routers import wp_surfaced_d

    assert "D3" not in wp_surfaced_d.CATALOG
    assert "D3" not in CYCLE_SHEET_FORMULAS
    assert not hasattr(wp_surfaced_d, "D3_NO_COMPUTATION_SHEETS")
    # 「无计算」登记已迁守卫共享模块；共用页签声明保留（实例服务经 SUBJECTS["D3"].shared_sheets 读）
    from tests.formula_management.subject_guard_registry import D3_NO_COMPUTATION

    assert D3_NO_COMPUTATION == {"D3A": "实质性程序表：只记录程序执行状态与结论，无金额计算"}
    assert wp_surfaced_d.D3_SHARED_SHEETS == {"附注国企": "附注上市"}
    assert SUBJECTS["D3"].shared_sheets == "app.routers.wp_surfaced_d:D3_SHARED_SHEETS"


def test_switch_default_includes_d3():
    # 默认值随后续科目接入增长（D4~D7 起），这里只钉 D1~D3 仍在
    assert {"D1", "D2", "D3"} <= set(Settings.model_fields["FORMULA_INSTANCE_SUBJECTS"].default.split(","))
    assert gi.instance_on("D3") is True


# ── 开关含 / 不含 D3 两种输出（R4.4 / R4.5）───────────────────────────────────


@pytest.fixture
def wired_d3(monkeypatch):
    """_resolve_wp_code 返回 D3、页签清册给全 11 页、账龄段固定；刷新 / 写入入口被调即失败。"""
    from app.services import aging_config_service as acs
    from app.services.formula_hub import refresh, refresh_executor, refresh_jobs, table_linkage
    from app.services.formula_push import engine

    async def fake_code(_db, _wp):
        return "D3"

    async def all_sheets(_db, _wp):
        return frozenset({"directory", "D3A", *(f"D3-{i}" for i in range(1, 8)), "附注上市", "附注国企"})

    async def segments(_project_id, _subject, _db):
        return [types.SimpleNamespace(key=k, label=lab) for k, lab in
                (("within1", "1年以内"), ("y1to2", "1-2年"), ("y2to3", "2-3年"), ("over3", "3年以上"))]

    monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
    monkeypatch.setattr(acs, "get_effective_segments", segments)
    for mod, name in ((refresh, "run_refresh"), (refresh_jobs, "enqueue_refresh"),
                      (refresh_jobs, "retry_failed_steps"), (refresh_executor, "execute_formula_hub_refresh"),
                      (engine, "run"), (engine, "run_and_commit"), (table_linkage, "run_linkage")):
        async def boom(*_a, __name=name, **_k):
            raise AssertionError(f"GET /formulas 不得调用 {__name}")

        monkeypatch.setattr(mod, name, boom)

    async def run() -> list[dict]:
        return await wp_formula_router._build_surfaced_formulas(None, _wp())

    return run


async def test_switch_on_serves_instance_prefixed_ids(wired_d3, monkeypatch):
    monkeypatch.setattr(settings, "FORMULA_INSTANCE_SUBJECTS", "D1,D2,D3")
    rows = await wired_d3()
    assert rows, "开关开时 D3 应有条目"
    assert all(r["id"].startswith("D3:") for r in rows), "实例条目 id 须带 D3: 前缀"
    assert len({r["id"] for r in rows}) == len(rows)
    meta = gi.load_meta(gi.meta_path("D3"))
    assert len(rows) <= len(meta) * 8, "实例展开不得凭空多条目"


async def test_switch_off_serves_meta_as_is(wired_d3, monkeypatch):
    monkeypatch.setattr(settings, "FORMULA_INSTANCE_SUBJECTS", "D1,D2")
    rows = await wired_d3()
    meta = gi.load_meta(gi.meta_path("D3"))
    assert rows == gi.static_entries(SUBJECTS["D3"], meta)
    # 元数据原样 = 不过滤表、不展开、不带值 / 实例键 / degraded（id 仍走 stable_id，含 D3: 前缀）
    value_fields = {"value_key", "current_value", "current_values", "value_summary", "value_unit",
                    "instance_key", "check_status", "degraded"}
    assert rows and not any(value_fields & r.keys() for r in rows)


# ── warnings 五场景与 1.2 快照逐字一致（R7.1 / R7.2）──────────────────────────


@pytest.mark.skipif(not SNAPSHOT.exists(), reason="快照是任务 1.2 采集产物（tmp 目录），不在仓库夹具里")
def test_d3_note_main_warnings_match_baseline_snapshot():
    from app.services.formula_hub.d3_note_main import note_rows, warnings

    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert snap["function"] == "app.services.formula_hub.d3_note_main.warnings"
    segments = tuple(tuple(s) for s in snap["segments"])
    for name, case in snap["cases"].items():
        entries = {"D3-det-rows": case["inputs"]["entries_D3-det-rows"]}
        tb_rows = case["inputs"]["tb_rows"]
        got = warnings(entries, tb_rows, segments)
        assert got == case["warnings"], f"场景「{name}」告警与快照不一致：{got!r} != {case['warnings']!r}"
        assert len(note_rows(entries, tb_rows, segments)) == case["note_rows_count"], f"场景「{name}」附注行数变化"