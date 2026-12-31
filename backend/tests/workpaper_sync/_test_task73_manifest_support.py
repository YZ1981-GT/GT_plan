# -*- coding: utf-8 -*-
"""Task 73 守卫的共用常量与独立推导。

从 `test_task73_entry_profile_manifest.py` 拆出（行数门），两份测试文件共用：

* `test_task73_entry_profile_manifest.py`：字段、digest、反重言式、源码事实、生成器 fail-closed；
* `test_task73_cross_rules_real_manifest.py`：RG-15/16/17 跑在真实 manifest 上、闭合门消费漂移。

文件名不以 `test_` 开头，pytest 不收集（同目录 `_test_task43_workbook_helpers.py` 同做法）。
夹具留在各测试文件里：从这里导入夹具会让 ruff 在每个用到它的形参处报 F811。
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

_REPO = Path(__file__).resolve().parents[3]
_BACKEND = _REPO / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
os.environ.setdefault("DB_DISABLE_SSL", "True")

from app.services.workpaper_sync import entry_profile as EP  # noqa: E402
from app.services.workpaper_sync import entry_source_facts as F  # noqa: E402
from app.services.workpaper_sync.adapters import registry as RG  # noqa: E402

_MANIFEST_PATH = _BACKEND / "data" / "workpaper_sync_entry_manifest.json"
_OVERLAY_PATH = _BACKEND / "data" / "workpaper_sync_entry_overlay.json"
_GENERATOR_PATH = _BACKEND / "scripts" / "gen" / "generate_workpaper_sync_manifest.py"
_CLOSURE_PATH = _BACKEND / "scripts" / "check" / "check_workpaper_sync_closure.py"
_V151 = _BACKEND / "migrations" / "V151__workpaper_sync_content_application_bundle_scope.sql"
_FRONTEND_PROJECTION = (
    _REPO
    / "audit-platform"
    / "frontend"
    / "src"
    / "components"
    / "workpaper"
    / "sync"
    / "workpaperSyncManifest.generated.ts"
)


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _observer(entry: dict[str, Any]) -> RG.ObservedEntryFacts:
    return RG.ObservedEntryFacts(
        descriptor=F.observe_descriptor_facts(entry), room=F.observe_room_facts(entry)
    )


def _is_supplemental(entry: dict[str, Any]) -> bool:
    """overlay `supplemental_entries` 加进来的逻辑 entry：没有自己的挂载点，profile 借源 entry。"""
    return (entry.get("profile_source") or {}).get("kind") == "supplemental_entry"


def _independent_adjudicated(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """已有终态裁决的独立 entry（capability 非 None、非 unreachable）。

    2026-11-01（`eaa655686`）起独立 entry 可以停在 `adjudication_state=pending`、
    `capability=None`：`build_report` 把它们记进 `unadjudicated`，不做 profile ↔ 终态比对。
    本文件独立重算 RG-15/16/17 时必须同口径，否则 `capability_of(None)` 直接抛错。
    """
    return [
        entry
        for entry in manifest["entries"]
        if entry.get("independent_entry")
        and entry.get("capability") is not None
        and entry.get("capability") != "unreachable"
    ]


def _observable_independent(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """能直接观察源码事实的独立 entry：不含 unreachable，也不含补充 entry（无挂载点）。

    待裁决 entry 保留在内：它们有真实挂载点，观察器照样要能产出事实。
    """
    return [
        entry
        for entry in manifest["entries"]
        if entry.get("independent_entry")
        and entry.get("capability") != "unreachable"
        and not _is_supplemental(entry)
    ]


def _pending_ids(manifest: dict[str, Any]) -> set[str]:
    return {
        entry["entry_id"]
        for entry in manifest["entries"]
        if entry.get("independent_entry") and entry.get("capability") is None
    }


def _assert_supplemental_entries_stay_pending(manifest: dict[str, Any]) -> list[str]:
    """补充 entry 不参与源码事实观察；它们必须如实停在待裁决，且确实没有挂载点。"""
    supplemental = [entry for entry in manifest["entries"] if _is_supplemental(entry)]
    for entry in supplemental:
        assert entry["mounts"] == [], f"{entry['entry_id']}: 补充 entry 不应复制物理挂载点"
        assert entry["capability"] is None, entry["entry_id"]
        assert entry["adjudication_state"] == "pending", entry["entry_id"]
    return [entry["entry_id"] for entry in supplemental]


def _mtime_coupled_observer(entry: dict[str, Any]) -> RG.ObservedEntryFacts:
    """descriptor 合规 + room 事实带 mtime 耦合的**合成**观察器。

    用途只有一个：单独证明 RG-17 还在 `build_report` 里被调用。真实数据上 RG-15/16/17
    今天都是 0 条（已裁决 entry 全是合规的 bidirectional），漂移集合等式对「某一层被摘掉」
    失效 —— 摘掉也不会改变报告。喂一份非合规的合成 room 事实就能把这条覆盖补回来，
    而且**不需要生产存在缺陷**。RG-15/16 的同类覆盖见各自用例里的合成反例。
    """
    capability = EP.capability_of(entry)
    room_model = EP.RoomModel(entry["room_model"])
    return RG.ObservedEntryFacts(
        descriptor=EP.DescriptorFacts(
            mode=EP.DescriptorMode(capability.value), exposes_mode_switch=False
        ),
        room=EP.RoomFacts(
            shared_doc_key=room_model is EP.RoomModel.shared,
            doc_key_includes_mtime=True,
            participant_lease=room_model is not EP.RoomModel.none,
        ),
    )


def _layered_drift(
    manifest: dict[str, Any],
) -> tuple[dict[str, str], dict[str, set[str]], int]:
    """独立重算「`build_report` 应当报出的 profile 漂移」，按 RG-15 → RG-16 → RG-17 分层。

    刻意**不读** `report.profile_drift`：本函数是那个值的独立期望来源。逐 entry 取**首个**
    失败层（与 `build_report` 的短路顺序一致），所以三个分桶互斥、`reasons` 里的消息可与
    报告逐字比对 —— 某一层被摘掉、多出一层、或规则先后顺序变了都会打红。

    返回 `(reasons, layers, evaluated)`；`evaluated` 供非空性判据用（判据的非空性必须
    落在「评估了多少条」，不能落在「有多少条红」）。
    """
    reasons: dict[str, str] = {}
    layers: dict[str, set[str]] = {"rg15": set(), "rg16": set(), "rg17": set()}
    evaluated = 0
    for entry in _independent_adjudicated(manifest):
        entry_id = entry["entry_id"]
        evaluated += 1
        profile = EP.extract_entry_profile(entry)
        capability = EP.capability_of(entry)
        try:
            EP.assert_profile_consistent_with_capability(profile, capability)
        except EP.EntryProfileDriftError as exc:
            layers["rg15"].add(entry_id)
            reasons[entry_id] = str(exc)
            continue
        descriptor = F.observe_descriptor_facts(entry)
        assert descriptor is not None, (
            f"{entry_id}: 可达 entry 观察不出 descriptor —— `build_report` 会走它自己那条"
            "「产不出 descriptor 事实」的 raise，本推导的分层就与报告对不上了"
        )
        try:
            EP.assert_profile_consistent_with_descriptor(profile, capability, descriptor)
        except EP.EntryProfileDriftError as exc:
            layers["rg16"].add(entry_id)
            reasons[entry_id] = str(exc)
            continue
        try:
            EP.assert_profile_consistent_with_room(profile, F.observe_room_facts(entry))
        except EP.EntryProfileDriftError as exc:
            layers["rg17"].add(entry_id)
            reasons[entry_id] = str(exc)
    return reasons, layers, evaluated


def _synthetic_profile(room_model: EP.RoomModel) -> EP.EntryProfile:
    """构造一条**合成** profile。RG-17 的分支只看 `room_model`，其余字段给稳定占位。

    刻意不从真实 manifest 取：分支存活性判据不得依赖真实数据当下的取值 —— 那正是
    「守卫要求生产保持破损」的来源。
    """
    profile_id = f"synthetic.rg17.{room_model.value}.v1"
    return EP.EntryProfile(
        entry_id=f"synthetic/rg17-{room_model.value}",
        editability=EP.Editability.editable,
        room_model=room_model,
        scenario_profile=EP.ScenarioProfile(
            profile_id=profile_id, payload={"profile_id": profile_id}
        ),
    )
