"""批量导入导出写到科目主底稿（spec trim-review-residual-fixes R3）。

页签编码按 ``wp_index`` 解析：D2-6、H1-3 等同组件子底稿会解析到子底稿自己的 id ⇒ 导出读子底稿（空包）、导入写子底稿
（页面打开转主底稿后看不到，还让子底稿判为分叉、不再转）。
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.acnr import manifest as manifest_mod
from app.services.bulk_tab import bulk_import_service as svc
from app.services.bulk_tab.import_plan import AlignedItem, ImportPlan, align
from app.services.bulk_tab.single_tab_adapter import TabImportResult
from app.services.bulk_tab.snapshot_guard import AtomicityMode, SnapshotRecord

SUB, HOST = str(uuid.uuid4()), str(uuid.uuid4())


# ─── manifest：页签目标改主底稿 ─────────────────────────────────────────────


def _patch_manifest(monkeypatch, host_result):
    monkeypatch.setattr(manifest_mod, "list_sheets", lambda **_k: [{
        "sheet_code": "D2-6", "parent_wp_code": "D2", "addr_id": "D2/D2-6",
        "import_export": {"enabled": True, "api_prefix": "d2", "item_id": "D2-vc-current-rows", "import_order": 5},
    }])

    async def _resolve(**_k):
        return SimpleNamespace(found=True, wp_id=uuid.UUID(SUB), jump_route="/x")

    monkeypatch.setattr(manifest_mod, "resolve_instance", _resolve)

    async def _host(_db, wp_id):
        if isinstance(host_result, Exception):
            raise host_result
        return host_result

    import app.services.wp_account_host as host_mod
    monkeypatch.setattr(host_mod, "host_workpaper_id", _host)


@pytest.mark.asyncio
async def test_sub_workpaper_sheet_targets_the_account_host(monkeypatch) -> None:
    _patch_manifest(monkeypatch, uuid.UUID(HOST))
    [entry] = await manifest_mod.list_import_export(AsyncMock(), uuid.uuid4(), "D")
    assert entry["wp_id"] == HOST
    assert entry["resolved_wp_id"] == SUB


@pytest.mark.asyncio
async def test_host_lookup_failure_falls_back_to_the_resolved_workpaper(monkeypatch) -> None:
    _patch_manifest(monkeypatch, RuntimeError("db down"))
    [entry] = await manifest_mod.list_import_export(AsyncMock(), uuid.uuid4(), "D")
    assert entry["wp_id"] == SUB == entry["resolved_wp_id"]


# ─── align：旧包（记的是子底稿 id）仍能导入 ─────────────────────────────────


def _topo(**extra):
    return [{"sheet_code": "D2-6", "wp_id": HOST, "api_prefix": "d2", **extra}]


def _files(declared):
    return [{"sheet_code": "D2-6", "wp_id": declared, "zip_path": "D/D2/D2-6.xlsx"}]


def test_old_package_with_sub_workpaper_id_aligns_to_the_host() -> None:
    plan = align(_files(SUB), _topo(resolved_wp_id=SUB), ["D/D2/D2-6.xlsx"])
    assert plan.binding_conflicts == []
    assert plan.items[0].wp_id == HOST


@pytest.mark.parametrize("declared", [str(uuid.uuid4())])
def test_unrelated_workpaper_id_is_still_a_binding_conflict(declared) -> None:
    plan = align(_files(declared), _topo(resolved_wp_id=SUB), ["D/D2/D2-6.xlsx"])
    assert plan.binding_conflicts == ["D2-6"]


# ─── 同一主底稿多页签：一张失败整张回滚，已成功的如实改报 ────────────────────


class _Reader:
    def get_file(self, _path):
        return b"xlsx"


@pytest.mark.asyncio
async def test_failed_sheet_rolls_back_the_shared_host_and_reports_earlier_sheets(monkeypatch) -> None:
    plan = ImportPlan(items=[
        AlignedItem(sheet_code="D2-6", wp_id=HOST, api_prefix="d2", zip_path="a.xlsx", status=""),
        AlignedItem(sheet_code="D2-7", wp_id=HOST, api_prefix="d2", zip_path="b.xlsx", status=""),
        AlignedItem(sheet_code="E1-2", wp_id=SUB, api_prefix="e1", zip_path="c.xlsx", status=""),
    ])
    results = {"D2-6": TabImportResult(status="success", rows_imported=3),
               "D2-7": TabImportResult(status="failed", errors=["格式不对"]),
               "E1-2": TabImportResult(status="success", rows_imported=1)}

    async def _import_tab(_db, _wp, _prefix, code, _bytes, _strategy):
        return results[code]

    async def _snapshot(_db, wp_ids, **_k):
        return [SnapshotRecord(wp_id=w, snapshot_id=uuid.uuid4()) for w in wp_ids]

    rolled = []

    async def _rollback_single(_db, snap, **_k):
        rolled.append(str(snap.wp_id))

    async def _statuses(_db, _ids):
        return {}

    monkeypatch.setattr(svc, "import_tab", _import_tab)
    monkeypatch.setattr(svc.SnapshotGuard, "snapshot", staticmethod(_snapshot))
    monkeypatch.setattr(svc.SnapshotGuard, "rollback_single", staticmethod(_rollback_single))
    monkeypatch.setattr(svc, "_get_wp_statuses", _statuses)
    report = svc.ImportReport()
    await svc._execute(AsyncMock(), str(uuid.uuid4()), _Reader(), plan, report, strategy="overwrite",
                       user=None, atomicity=AtomicityMode.PER_SHEET, progress=None, preflight=None)

    assert rolled == [HOST]
    by_code = {s.sheet_code: s for s in report.sheets}
    assert by_code["D2-6"].status == "failed", "同一主底稿已回滚，不能再报成功"
    assert "D2-7 导入失败，已随整张底稿回滚" in by_code["D2-6"].errors[-1]
    assert by_code["D2-7"].status == "failed"
    assert by_code["E1-2"].status == "success", "别的底稿不受影响"
