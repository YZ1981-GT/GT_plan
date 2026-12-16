# -*- coding: utf-8 -*-
"""推广科目实例清单开关 + 旧目录退役（spec formula-center-subject-rollout，D4 起共用一份）。

逐科目断言：

- 旧目录退役：``wp_surfaced_*.CATALOG`` / ``CYCLE_SHEET_FORMULAS`` 无该科目键，``{C}_NO_COMPUTATION_SHEETS`` 已从路由模块删除
  （登记在 ``subject_guard_registry.{C}_NO_COMPUTATION``），共用页签登记保留且与 ``SUBJECTS[{C}].shared_sheets`` 一致；
- 开关：默认值含该科目，``instance_on`` 为真；
- 开关含（默认）：``_build_surfaced_formulas`` 出实例条目（id 带 ``{C}:`` 前缀、互不重复），GET 不触发刷新 / 写入；
- 开关不含（一键回退）：出元数据原样（``static_entries``，不带值 / 实例键 / degraded）；
- 页签清册里认不出本科目子表 ⇒ 整份元数据原样带 ``degraded``（三级回退第二级）。
"""
from __future__ import annotations

import importlib
import types
import uuid

import pytest

import app.routers.wp_formula as wp_formula_router
from app.core.config import Settings, settings
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS
from app.services.formula_hub import formula_instance as gi
from app.services.formula_hub.formula_subjects import SUBJECTS

#: 推广科目 → (路由目录模块, 共用页签登记名, 页签清册里全部可识别页签)
ROLLED_OUT = {
    "D4": ("app.routers.wp_surfaced_d", "D4_SHARED_SHEETS",
           {"D4A", *(f"D4-{i}" for i in range(1, 37)), "D4-22A", "D4-31T", "附注上市", "附注国企"}),
    "D5": ("app.routers.wp_surfaced_d", "D5_SHARED_SHEETS", {"D5A", "D5-1", "D5-2", "D5-3", "D5-4", "附注上市", "附注国企"}),
    "D6": ("app.routers.wp_surfaced_d", "D6_SHARED_SHEETS",
           {"D6A", *(f"D6-{i}" for i in range(1, 10)), "附注上市", "附注国企"}),
    "D7": ("app.routers.wp_surfaced_d", "D7_SHARED_SHEETS",
           {"D7A", *(f"D7-{i}" for i in range(1, 8)), "附注上市", "附注国企"}),
}
WP_ID = uuid.UUID("d4d5d6d7-0000-0000-0000-000000000001")
PROJECT_ID = uuid.UUID("99999999-8888-7777-6666-555555555555")
CODES = sorted(ROLLED_OUT)
_VALUE_FIELDS = {"value_key", "current_value", "current_values", "value_summary", "value_unit",
                 "instance_key", "check_status", "degraded"}


def _wp():
    return types.SimpleNamespace(id=WP_ID, project_id=PROJECT_ID)


class _Nested:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


class _FakeDB:
    """只提供保存点（清册 / 年度读取都包在 begin_nested 里）；任何真实查询都不该发生。"""

    def begin_nested(self):
        return _Nested()

    async def execute(self, *_a, **_k):
        raise AssertionError("本组用例不读库")


@pytest.mark.parametrize("code", CODES)
def test_static_catalog_retired(code):
    module_path, shared_name, _sheets = ROLLED_OUT[code]
    module = importlib.import_module(module_path)
    assert code not in module.CATALOG
    assert code not in CYCLE_SHEET_FORMULAS
    assert not hasattr(module, f"{code}_NO_COMPUTATION_SHEETS")
    from tests.formula_management import subject_guard_registry as reg

    assert getattr(reg, f"{code}_NO_COMPUTATION"), f"{code} 的「无计算」登记应在 subject_guard_registry"
    assert getattr(module, shared_name) == {"附注国企": "附注上市"}
    assert SUBJECTS[code].shared_sheets == f"{module_path}:{shared_name}"


@pytest.mark.parametrize("code", CODES)
def test_switch_default_includes_subject(code):
    assert code in Settings.model_fields["FORMULA_INSTANCE_SUBJECTS"].default.split(",")
    assert gi.instance_on(code) is True


@pytest.fixture
def wired(monkeypatch):
    """_resolve_wp_code 返回指定科目；页签清册给该科目全部页签；刷新 / 写入入口被调即失败。"""
    from app.services.formula_hub import refresh, refresh_executor, refresh_jobs, table_linkage
    from app.services.formula_push import engine

    for mod, name in ((refresh, "run_refresh"), (refresh_jobs, "enqueue_refresh"),
                      (refresh_jobs, "retry_failed_steps"), (refresh_executor, "execute_formula_hub_refresh"),
                      (engine, "run"), (engine, "run_and_commit"), (table_linkage, "run_linkage")):
        async def boom(*_a, __name=name, **_k):
            raise AssertionError(f"GET /formulas 不得调用 {__name}")

        monkeypatch.setattr(mod, name, boom)

    def setup(code: str, sheets: frozenset[str] | None = None):
        async def fake_code(_db, _wp):
            return code

        async def manifest(_db, _wp_id, _spec):
            if sheets is None:
                return frozenset(ROLLED_OUT[code][2])
            if not sheets:
                raise LookupError("页签清册里没有可识别的子表")
            return sheets

        monkeypatch.setattr(wp_formula_router, "_resolve_wp_code", fake_code)
        monkeypatch.setattr(gi, "manifest_sheet_codes", manifest)

        async def run() -> list[dict]:
            return await wp_formula_router._build_surfaced_formulas(_FakeDB(), _wp())

        return run

    return setup


async def _no_db_reads(monkeypatch):
    async def year(_db, _pid):
        return None

    monkeypatch.setattr(gi, "_project_year", year)


@pytest.mark.parametrize("code", CODES)
async def test_switch_on_serves_instance_entries(code, wired, monkeypatch):
    await _no_db_reads(monkeypatch)
    run = wired(code)
    rows = await run()
    meta = gi.load_meta(gi.meta_path(code))
    assert rows and all(r["id"].startswith(f"{code}:") for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)
    assert not any(r.get("degraded") for r in rows), "清册读到时不该回退 degraded"
    # 两版附注共用一份条目 ⇒ 实例条数 ≤ 元数据条数 × 表数
    assert len(rows) <= sum(len(m["sheets"]) for m in meta)


@pytest.mark.parametrize("code", CODES)
async def test_switch_off_serves_meta_as_is(code, wired, monkeypatch):
    monkeypatch.setattr(settings, "FORMULA_INSTANCE_SUBJECTS", "D1,D2,D3")
    rows = await wired(code)()
    meta = gi.load_meta(gi.meta_path(code))
    assert rows == gi.static_entries(SUBJECTS[code], meta)
    assert rows and not any(_VALUE_FIELDS & r.keys() for r in rows)


@pytest.mark.parametrize("code", CODES)
async def test_unreadable_manifest_degrades_whole_list(code, wired, monkeypatch):
    await _no_db_reads(monkeypatch)
    rows = await wired(code, frozenset())()
    meta = gi.load_meta(gi.meta_path(code))
    assert rows == gi.degraded_entries(SUBJECTS[code], meta)
    assert rows and all(r["degraded"] is True for r in rows)


@pytest.mark.parametrize("code", CODES)
async def test_instance_list_filters_to_sheets_in_manifest(code, wired, monkeypatch):
    """清册只给审定表一页 ⇒ 只出挂在审定表节点上的条目（附注条目归审定表节点，但附注页不在清册里就不出）。"""
    await _no_db_reads(monkeypatch)
    rows = await wired(code, frozenset({f"{code}-1"}))()
    assert rows and {r["row_code"] for r in rows} == {f"{code}-1"}
    meta = gi.load_meta(gi.meta_path(code))
    expected = [m["id"] for m in meta if f"{code}-1" in m["sheets"]]
    assert sorted(r["id"].split(":", 2)[2] for r in rows) == sorted(expected)
