# -*- coding: utf-8 -*-
"""通用往返验证工具的纯函数（spec workpaper-sync-phase1-bidirectional-acceptance Task 4）。

真 OO 往返本身在 D2 应收明细上实跑（证据 `tmp_wpsync_phase1/rt_probe`），这里钉住
合成改动、逐字段核对、故障注入与证据取名四件事，不连库、不调 OO。
"""
from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[2]
_SCRIPT = _BACKEND / "scripts/e2e/verify_entry_oo_roundtrip.py"
_APPLY = _BACKEND / "scripts/fix/apply_pending_runtime_adjudications.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


V = _load(_SCRIPT, "_verify_entry_oo_roundtrip_under_test")


@pytest.fixture(scope="module")
def contract():
    from app.services.workpaper_sync.contracts import load_contract

    return load_contract("d2.receivable_detail")


def _empty(contract):
    from app.services.workpaper_sync.adapters.base import Projection

    return Projection(contract_id=contract.contract_id, semantic_version=contract.semantic_version,
                      document_type=contract.document_type, values={}, row_keys={})


def test_evidence_name_matches_the_overlay_writer():
    """取名规则必须与写 overlay 的脚本读证据时一致，否则证据永远「缺文件」。"""
    import shutil
    import uuid

    apply = _load(_APPLY, "_apply_pending_runtime_adjudications_for_naming")
    entry = "xlsx/j3/gt-j3-share-based-payment"
    # 写 overlay 的脚本只认仓库内的证据 ⇒ 临时目录建在仓库根的 tmp_ 下（已 gitignore）
    directory = _BACKEND.parent / f"tmp_test_verify_entry_oo_roundtrip_{uuid.uuid4().hex[:8]}"
    directory.mkdir()
    try:
        (directory / V.evidence_file_name(entry)).write_text(
            json.dumps({"entry_id": entry, "status": "passed"}), encoding="utf-8")
        ref, reason = apply.roundtrip_evidence(directory, entry)
        assert reason is None and ref
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def test_synthetic_values_cover_types_and_skip_business_domains():
    from app.services.workpaper_sync.contracts import ValueType as T
    from app.services.workpaper_sync.merge import normalize_value

    for value_type in (T.amount, T.integer, T.rate, T.ratio, T.percent_points, T.text, T.date, T.boolean):
        value = V.synthetic_value(value_type, 7)
        assert value is not V._SKIP
        normalize_value(value, value_type)  # 合成值本身必须是该类型的合法值
    for value_type in (T.enum, T.json, T.datetime):
        assert V.synthetic_value(value_type, 7) is V._SKIP


def test_synthesize_fills_only_editable_fields_and_adds_rows(contract):
    from app.services.workpaper_sync.conflicts import ProtectionPolicy
    from app.services.workpaper_sync.merge import ContractIndex

    intended, mutated, tables = V.synthesize(_empty(contract), contract, synthetic_rows=2)
    assert mutated, "空投影上也必须写出可编辑字段，否则往返为空"
    index = ContractIndex(contract)
    for key in mutated:
        field = intended.values[key]
        assert index.resolve(key, declared_row_key=field.row_key).protection_policy is ProtectionPolicy.editable
    dynamic = [t for s in contract.sheets for t in s.tables if t.row_identity is not None]
    assert dynamic
    for table in dynamic:
        assert tables[table.table_key]["added_rows"] == 2
        assert len(intended.row_keys[table.table_key]) == 2
    # 同输入两次合成结果一致（行身份确定、可复现）
    again, mutated_again, _ = V.synthesize(_empty(contract), contract, synthetic_rows=2)
    assert mutated_again == mutated and again.row_keys == intended.row_keys


def test_synthesize_leaves_protected_static_cells_alone():
    """静态区里公式 / 受保护格不写（G12 静态区同时有可编辑格与公式格）。"""
    from app.services.workpaper_sync.conflicts import ProtectionPolicy
    from app.services.workpaper_sync.contracts import load_contract
    from app.services.workpaper_sync.merge import ContractIndex

    g12 = load_contract("g12.net_hedge_detail")
    index = ContractIndex(g12)
    static = [f.stable_field_key for f in g12.all_fields() if not f.row_scoped and "{" not in f.stable_field_key]
    protected = {k for k in static if index.resolve(k).protection_policy is not ProtectionPolicy.editable}
    assert protected and set(static) - protected
    intended, mutated, _ = V.synthesize(_empty(g12), g12, synthetic_rows=1)
    assert set(static) - protected <= set(mutated)
    assert not protected & set(mutated)
    assert not protected & set(intended.values)


def test_synthesize_keeps_existing_rows_and_changes_their_values(contract):
    first, mutated, _ = V.synthesize(_empty(contract), contract, synthetic_rows=1)
    second, mutated2, tables = V.synthesize(first, contract, synthetic_rows=1)
    for table, info in tables.items():
        assert info["existing_rows"] == 1 and info["added_rows"] == 0
        assert second.row_keys[table] == first.row_keys[table]
    changed = [k for k in mutated2 if k in first.values and second.values[k].value != first.values[k].value]
    assert changed, "已有行的可编辑字段必须换成新值，否则测不出改值"


def test_compare_accepts_identical_and_reports_each_defect(contract):
    intended, mutated, _ = V.synthesize(_empty(contract), contract, synthetic_rows=1)
    assert V.compare(intended, intended, mutated) == []
    dropped = V.inject_fault(intended, mutated, "drop_field")
    assert any("抽回缺失" in f for f in V.compare(intended, dropped, mutated))
    altered = V.inject_fault(intended, mutated, "alter_value")
    assert any("值不符" in f for f in V.compare(intended, altered, mutated))
    table = next(iter(intended.row_keys))
    lost_rows = dataclasses.replace(intended, row_keys={**intended.row_keys, table: ()})
    assert any("行身份丢失" in f for f in V.compare(intended, lost_rows, mutated))


def test_compare_flags_untouched_editable_field_changes(contract):
    """未改的可编辑字段被往返改掉也要报（不只看合成字段）。"""
    intended, mutated, _ = V.synthesize(_empty(contract), contract, synthetic_rows=1)
    keep = mutated[0]
    others = mutated[1:]
    changed = V.inject_fault(intended, [keep], "alter_value")
    assert any("未改字段值变化" in f for f in V.compare(intended, changed, others))


def test_no_fault_mode_returns_extract_untouched(contract):
    intended, mutated, _ = V.synthesize(_empty(contract), contract, synthetic_rows=1)
    assert V.inject_fault(intended, mutated, "none") is intended


def test_assumed_bidirectional_patches_pending_only_and_restores():
    from app.services.workpaper_sync import entry_profile as EP

    manifest = json.loads(V._MANIFEST.read_text(encoding="utf-8"))
    from app.services.workpaper_sync.adapters.registry import DELIVERED_PER_ENTRY_CONTRACTS

    ledger = {str(r["entry_id"]) for r in DELIVERED_PER_ENTRY_CONTRACTS}
    pending = next(r["entry_id"] for r in manifest["entries"]
                   if r.get("capability") is None and r["entry_id"] in ledger)
    terminal = next(r["entry_id"] for r in manifest["entries"]
                    if r.get("capability") == "bidirectional" and r["entry_id"] in ledger)
    old = EP.ENTRY_MANIFEST_PATH
    with V.assumed_bidirectional(pending) as probe:
        row = next(r for r in probe["manifest"]["entries"] if r["entry_id"] == pending)
        assert probe["assumed_bidirectional"] is True
        assert row["capability"] == "bidirectional" and row["adjudication_state"] == "terminal"
        assert EP.ENTRY_MANIFEST_PATH != old
    assert EP.ENTRY_MANIFEST_PATH == old
    with V.assumed_bidirectional(terminal) as probe:
        assert probe["assumed_bidirectional"] is False
        assert probe["manifest"] == manifest
    assert json.loads(V._MANIFEST.read_text(encoding="utf-8")) == manifest, "不得改动磁盘清册"
    with pytest.raises(V.RoundtripSetupError):
        with V.assumed_bidirectional("xlsx/not-a-real-entry"):
            pass
