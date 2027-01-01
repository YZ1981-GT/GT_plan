"""第一期验收（spec workpaper-sync-phase1-bidirectional-acceptance）裁决落地后的清册不变量。

判据落在**生成后的 manifest** 上：凭本 spec 证据终裁或补证据的入口，三份证据（注册预检 runtime_ready 且
adapter 相同、结构预检 already_consistent、真实 OnlyOffice 往返 passed）必须都在且与清册一致；第一期清单里
没拿到这三份证据的入口必须仍是 pending，并且在本 spec 的阻断证据里写明剩余工作。手工改 overlay 绕过
`apply_pending_runtime_adjudications.py` 时，只有这里会打红。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[3]
SPEC = ".kiro/specs/workpaper-sync-phase1-bidirectional-acceptance"
EVIDENCE = REPO / SPEC / "evidence"
MANIFEST = REPO / "backend/data/workpaper_sync_entry_manifest.json"
PHASE1 = REPO / "backend/data/workpaper_sync_phase1_entries.json"


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _entries() -> dict[str, dict[str, Any]]:
    return {str(row["entry_id"]): row for row in _load(MANIFEST)["entries"]}


def _phase1_ids() -> list[str]:
    return [entry for group in _load(PHASE1)["groups"].values() for entry in group]


def _is_phase1_ref(ref: object) -> bool:
    return isinstance(ref, str) and ref.startswith(f"{SPEC}/evidence/")


def _preflight_states(path: Path) -> dict[str, str]:
    """结构预检证据两种形态都认：fix_projection_representation_rehash 的 --check 原始报告，
    或任务 5~11 汇总的 {entry_id: {rc, state}}。原始报告必须是只读的 --check。"""
    report = _load(path)
    if isinstance(report.get("entries"), list):
        assert report.get("mode") == "check", f"{path.name} 不是只读 --check 报告"
        return {str(row["entry_id"]): str(row.get("state")) for row in report["entries"]}
    results = report.get("results")
    assert isinstance(results, dict), f"{path.name} 不是结构预检证据"
    return {str(key): str((value or {}).get("state")) for key, value in results.items()}


def _phase1_adjudicated() -> dict[str, dict[str, Any]]:
    return {
        entry_id: row
        for entry_id, row in _entries().items()
        if _is_phase1_ref((row.get("evidence") or {}).get("contract_test"))
    }


def evidence_problems(entry_id: str, row: dict[str, Any]) -> list[str]:
    """一条带本 spec 证据的 manifest 行，三份证据逐项核对；返回不成立的判据。"""
    evidence = row.get("evidence") or {}
    problems: list[str] = []
    if row.get("capability") != "bidirectional" or row.get("adjudication_state") != "terminal":
        problems.append(f"capability={row.get('capability')} state={row.get('adjudication_state')}")
    if not row.get("adapter_id"):
        problems.append("adapter_id 为空")
    runtime_path = REPO / str(evidence.get("contract_test"))
    if not runtime_path.is_file():
        return [*problems, f"注册预检证据不存在: {evidence.get('contract_test')}"]
    result = next(
        (r for r in _load(runtime_path).get("results") or [] if r.get("entry_id") == entry_id), None
    )
    if result is None or result.get("verdict") != "runtime_ready":
        problems.append(f"注册预检不是 runtime_ready: {None if result is None else result.get('verdict')}")
    elif result.get("adapter_id") != row.get("adapter_id"):
        problems.append(f"adapter 与注册预检不符: {row.get('adapter_id')} vs {result.get('adapter_id')}")
    preflight = evidence.get("representation_preflight")
    if not _is_phase1_ref(preflight) or not (REPO / str(preflight)).is_file():
        problems.append(f"结构预检证据不在本 spec: {preflight}")
    elif _preflight_states(REPO / str(preflight)).get(entry_id) != "already_consistent":
        problems.append("结构预检不是 already_consistent")
    case = evidence.get("browser_case")
    if not _is_phase1_ref(case) or not (REPO / str(case)).is_file():
        problems.append(f"往返证据不在本 spec: {case}")
    else:
        report = _load(REPO / str(case))
        if report.get("status") != "passed" or report.get("entry_id", entry_id) != entry_id:
            problems.append(f"往返证据未通过: status={report.get('status')} entry={report.get('entry_id')}")
    return problems


def test_phase1_adjudicated_entries_carry_all_three_evidence() -> None:
    adjudicated = _phase1_adjudicated()
    assert len(adjudicated) >= 45, f"带本 spec 证据的入口只有 {len(adjudicated)} 条（名义双向 26 + T1 19）"
    offenders = {
        entry_id: problems
        for entry_id, row in sorted(adjudicated.items())
        if (problems := evidence_problems(entry_id, row))
    }
    assert not offenders, f"证据与清册不一致，必须退回 pending：{offenders}"


def test_phase1_list_is_either_evidenced_or_honestly_pending() -> None:
    """第一期清单里每条入口：要么带本 spec 三份证据终裁，要么仍 pending 且阻断项非空。"""
    entries = _entries()
    adjudicated = _phase1_adjudicated()
    bad = {}
    for entry_id in _phase1_ids():
        row = entries.get(entry_id)
        if row is None:
            bad[entry_id] = "清册里没有"
        elif entry_id in adjudicated:
            continue
        elif row.get("capability") is not None:
            bad[entry_id] = f"已终裁 {row.get('capability')} 却没有本 spec 的证据"
        elif not row.get("capability_target_blocked_by"):
            bad[entry_id] = "pending 但阻断项为空"
    assert not bad, bad


def _blocked_evidence_remaining_work() -> dict[str, list[str]]:
    """本 spec 阻断证据里逐入口写明的剩余工作（`remaining_work` / `unblock`）。"""
    found: dict[str, list[str]] = {}
    for path in sorted(EVIDENCE.glob("*blocked*.json")):
        report = _load(path)
        rows = report.get("entries") if isinstance(report.get("entries"), list) else [report]
        for row in rows:
            entry_id = row.get("entry_id")
            work = row.get("remaining_work") or row.get("unblock") or []
            if isinstance(work, str):
                work = [work]
            if entry_id:
                found.setdefault(str(entry_id), []).extend(str(item) for item in work if str(item).strip())
    return found


def test_phase1_pending_entries_name_concrete_remaining_work() -> None:
    """R3.3：本期修不完的入口保持待裁决，剩余工作逐条写在本 spec 的阻断证据里。"""
    entries = _entries()
    pending = [
        entry_id for entry_id in _phase1_ids()
        if entry_id in entries and entries[entry_id].get("capability") is None
    ]
    assert pending, "第一期清单里没有 pending 入口 —— 判据会在空集上恒真"
    work = _blocked_evidence_remaining_work()
    missing = [entry_id for entry_id in pending if not work.get(entry_id)]
    assert not missing, f"以下 pending 入口没有在阻断证据里写剩余工作：{missing}"


def assert_empty_pending_branch_is_explained(
    manifest_slice: dict[str, Any], *, manifest_entries: list[dict[str, Any]] | None = None
) -> None:
    """「未注册 adapter」分母为 0 只在每条 entry 都已终裁时成立。

    直接 return 会让「slice 把 adapter_id 填满、manifest 没有复核 overlay」变绿。
    带本 spec 证据的走三份证据；更早的 canary 必须在生产账本里 adapter_registered。
    """
    if manifest_entries is None:
        manifest_entries = list(_entries().values())
    by_id = {str(row["entry_id"]): row for row in manifest_entries}
    from app.services.workpaper_sync.adapters import registry as adapter_registry

    ledger = {row["entry_id"]: row for row in adapter_registry.DELIVERED_PER_ENTRY_CONTRACTS}
    for entry in manifest_slice["independent_entries"]:
        entry_id = str(entry["entry_id"])
        src = by_id[entry_id]
        assert entry.get("adapter_id"), f"{entry_id} 被当成已注册，slice 却没有 adapter_id"
        assert src.get("adapter_id") == entry.get("adapter_id"), entry_id
        assert src.get("migration_state") == "adapter_registered", entry_id
        assert src.get("capability") == "bidirectional", entry_id
        assert src.get("adjudication_source") == "reviewed_overlay", entry_id
        ref = (src.get("evidence") or {}).get("contract_test")
        if _is_phase1_ref(ref):
            problems = evidence_problems(entry_id, src)
            assert not problems, f"{entry_id} 以第一期证据终裁但不成立：{problems}"
        else:
            assert entry_id in ledger, (
                f"{entry_id} 既没有本期证据，也不在交付账本 ⇒ 空分母没有出处"
            )


def assert_named_entries_landed(
    pending_ids: list[str], by_id: dict[str, dict[str, Any]], landed: tuple[str, ...]
) -> None:
    """点名的入口必须已经终裁且三份证据成立；未点名的 pending 不许悄悄出现。"""
    pending = set(pending_ids)
    assert not pending & set(landed), f"已落地入口退回 pending：{sorted(pending & set(landed))}"
    for entry_id in landed:
        src = by_id[entry_id]
        assert src.get("migration_state") == "adapter_registered", entry_id
        assert src.get("adjudication_source") == "reviewed_overlay", entry_id
        assert src.get("capability") == "bidirectional", entry_id
        problems = evidence_problems(entry_id, src)
        assert not problems, f"{entry_id} 终裁但第一期证据不成立：{problems}"
    assert not pending, f"出现未点名的 pending {sorted(pending)} —— 增减都要改判据"


def assert_histogram_only_promotes_pending(reported: dict[str, int], live: dict[str, int]) -> None:
    """磁盘报告可以落后于现算，但只允许 pending 减少、bidirectional 等量增加。"""
    for key in (set(reported) | set(live)) - {"pending", "bidirectional"}:
        assert reported.get(key, 0) == live.get(key, 0), (key, reported, live)
    promoted = live.get("bidirectional", 0) - reported.get("bidirectional", 0)
    released = reported.get("pending", 0) - live.get("pending", 0)
    assert promoted == released >= 0, (reported, live)


@pytest.mark.parametrize(
    "mutate, expect",
    [
        (lambda row: row.update(adapter_id="x.other"), "adapter 与注册预检不符"),
        (lambda row: row["evidence"].update(browser_case=None), "往返证据不在本 spec"),
        (lambda row: row["evidence"].update(representation_preflight=None), "结构预检证据不在本 spec"),
        (lambda row: row.update(capability=None, adjudication_state="pending"), "capability=None"),
    ],
)
def test_evidence_problems_rejects_each_missing_piece(mutate, expect) -> None:
    entry_id, row = next(iter(sorted(_phase1_adjudicated().items())))
    assert evidence_problems(entry_id, row) == []
    broken = json.loads(json.dumps(row))
    mutate(broken)
    assert any(expect in problem for problem in evidence_problems(entry_id, broken))


def test_empty_pending_branch_rejects_an_unreviewed_flip() -> None:
    """删掉 reviewed_overlay 断言后，手改来源仍被算作已解释 ⇒ 本例打红。"""
    slice_path = REPO / "backend/data/workpaper_sync_d_cycle_manifest_slice.json"
    manifest_slice = _load(slice_path)
    entries = json.loads(json.dumps(list(_entries().values())))
    target = next(row for row in entries if row["entry_id"] == "xlsx/gt-d3-prepaid-accounts")
    target["adjudication_source"] = "hand_edit"
    with pytest.raises(AssertionError, match="reviewed_overlay"):
        assert_empty_pending_branch_is_explained(manifest_slice, manifest_entries=entries)


def test_named_landed_entries_reject_a_return_to_pending() -> None:
    entry_id = "xlsx/gt-h2-construction-in-progress"
    by_id = {entry_id: _entries()[entry_id]}
    with pytest.raises(AssertionError, match="退回 pending"):
        assert_named_entries_landed([entry_id], by_id, (entry_id,))


def test_histogram_lag_rejects_a_drop_or_another_bucket() -> None:
    with pytest.raises(AssertionError):
        assert_histogram_only_promotes_pending(
            {"bidirectional": 5, "pending": 1}, {"bidirectional": 4, "pending": 2}
        )
    with pytest.raises(AssertionError):
        assert_histogram_only_promotes_pending(
            {"bidirectional": 1, "pending": 1, "single_onlyoffice": 3},
            {"bidirectional": 2, "pending": 1, "single_onlyoffice": 2},
        )
