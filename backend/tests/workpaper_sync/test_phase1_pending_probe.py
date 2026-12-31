# -*- coding: utf-8 -*-
"""第一期 T1 批 A（任务 6）修的几处工具 / 平台缺陷（spec workpaper-sync-phase1-bidirectional-acceptance）。

① 待裁决入口发不出首版：lane 裁决 L4 对 capability 为空恒 undecided，而裁决要等四步全过 ⇒
   首版发布 / 按模板重发加 `--assume-pending-bidirectional`（与注册预检同款临时清册，只认【测试】项目）。
② 首版宿主把 `adapter_stale` 落进兜底格「词表要扩」，诊断只写「lane 裁决为 undecided」。
③ sibling 对齐先按 excel_name 配 sheet：I5-2 一张 Excel sheet 拆成两个契约 sheet，第二区落到第一区。
④ 结构预检把 UUID 列里的样式空格（`<c r="R34" s="65"/>`）当身份行，刚发布的 I5 被判过期。
不连库：项目判据用替身 session，宿主 CLI 用替身 runner。
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
for path in (BACKEND, BACKEND / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _pending_bidirectional_probe as P  # noqa: E402
from app.services.workpaper_sync import entry_profile as EP  # noqa: E402
from app.services.workpaper_sync import projection_lane_registry as REG  # noqa: E402

PENDING = "xlsx/gt-k10-other-income"  # 待裁决、目标双向（K10 本身被 OOXML 门拦，此处只用它的清册行）


def _load(relative: str, name: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, BACKEND / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


first_pub = _load("scripts/fix/fix_projection_first_publication.py", "_t6_first_pub")
rehash = _load("scripts/fix/fix_projection_representation_rehash.py", "_t6_rehash")
republish = _load("scripts/fix/republish_entry_from_template.py", "_t6_republish")


def _manifest(**row: Any) -> dict[str, Any]:
    return {"entries": [{"entry_id": "xlsx/x", "independent_entry": True, **row}]}


class TestPatchedManifest:
    def test_pending_bidirectional_target_is_patched_like_readiness(self) -> None:
        original = _manifest(capability=None, adjudication_state="pending",
                             capability_target="bidirectional", capability_verdict_stage="s",
                             capability_target_blocked_by=["BP-1"])
        patched, assumed = P.patched_manifest(original, "xlsx/x", contract_id="x.c")
        row = patched["entries"][0]
        assert assumed and original["entries"][0]["capability"] is None  # 原清册不动
        assert row == {"entry_id": "xlsx/x", "independent_entry": True, "capability": "bidirectional",
                       "adjudication_state": "terminal", "adjudication_source": "pending_runtime_probe",
                       "adapter_id": "x.c"}

    def test_terminal_bidirectional_is_untouched(self) -> None:
        original = _manifest(capability="bidirectional", adjudication_state="terminal")
        assert P.patched_manifest(original, "xlsx/x", contract_id="x.c") == (original, False)

    @pytest.mark.parametrize("row", [
        {"capability": None, "capability_target": "html_to_oo"},
        {"capability": None},
        {"capability": "unreachable"},
    ])
    def test_other_shapes_are_rejected(self, row: dict[str, Any]) -> None:
        with pytest.raises(P.PendingProbeError):
            P.patched_manifest(_manifest(**row), "xlsx/x", contract_id="x.c")
        with pytest.raises(P.PendingProbeError):
            P.patched_manifest(_manifest(**row), "xlsx/missing", contract_id="x.c")


class _Result:
    def __init__(self, value: Any) -> None:
        self.value = value

    def first(self) -> Any:
        return self.value


class _Session:
    def __init__(self, row: Any) -> None:
        self.row = row

    async def execute(self, *_a: Any, **_k: Any) -> _Result:
        return _Result(self.row)


def test_only_live_test_projects_pass() -> None:
    name = "【测试】底稿双向同步验收有限公司_2025"
    assert asyncio.run(P.assert_test_project(_Session((name, False)), "pid")) == name
    for row in (("重庆和平药房_2025", False), ("【测试】已删除_2025", True), None):
        with pytest.raises(P.PendingProbeError):
            asyncio.run(P.assert_test_project(_Session(row), "pid"))


def test_cli_probe_disabled_is_a_noop_and_enabled_swaps_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    async def _verify(project_id: Any = None, *, wp_id: Any = None) -> str:
        seen.append((project_id, wp_id))
        return "【测试】x"

    monkeypatch.setattr(P, "verify_test_project", _verify)
    before = EP.ENTRY_MANIFEST_PATH
    with P.cli_probe(False, entry_id=None) as probe:
        assert probe is None and EP.ENTRY_MANIFEST_PATH == before
    assert REG.adjudicate_lane(PENDING) is REG.LaneVerdict.undecided
    with P.cli_probe(True, entry_id=PENDING, project_id="pid") as probe:
        assert probe == {"entry_id": PENDING, "assumed_bidirectional": True}
        assert EP.ENTRY_MANIFEST_PATH != before
        assert REG.adjudicate_lane(PENDING) is REG.LaneVerdict.projection
    assert EP.ENTRY_MANIFEST_PATH == before and seen == [("pid", None)]
    assert REG.adjudicate_lane(PENDING) is REG.LaneVerdict.undecided
    for kwargs in ({"entry_id": None, "project_id": "pid"}, {"entry_id": PENDING}):
        with pytest.raises(P.PendingProbeError), P.cli_probe(True, **kwargs):
            pass
    assert len(seen) == 1  # 参数不全时不去查库


def test_lane_diagnosis_names_l4_and_the_flag() -> None:
    text = P.lane_diagnosis(REG, PENDING, REG.adjudicate_lane(PENDING))
    assert "L4" in text and P.CLI_FLAG in text
    assert P.report_fields(None) == {}
    assert P.report_fields({"assumed_bidirectional": True}) == {"assumed_pending_bidirectional": True}


class TestFirstPublicationHost:
    def test_adapter_stale_has_its_own_settlement(self) -> None:
        from app.services.workpaper_sync.adapters.registry import StaleAdapterError

        assert first_pub._ERROR_CODE_TO_STATE["adapter_stale"] == "blocked_definition_drift"
        assert "fix_task76_provision_projection_definitions" in first_pub._STATE_UNBLOCK_OWNER[
            "blocked_definition_drift"]
        settlement = first_pub.EntrySettlement(entry_id="xlsx/x")
        first_pub._settle_exception(settlement, StaleAdapterError("digest 不一致"), phase="loader/adapter")
        assert settlement.state == "blocked_definition_drift"

    def test_cli_rejects_probe_without_scope(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[Any] = []

        async def _runner(**kwargs: Any) -> list:
            calls.append(kwargs)
            return []

        monkeypatch.setattr(first_pub, "run_check", _runner)
        assert first_pub.main(["--check", P.CLI_FLAG]) == 2
        assert first_pub.main(["--check", P.CLI_FLAG, "--entry", PENDING]) == 2
        assert calls == []

    def test_cli_runs_inside_the_probe(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        verdicts: list[Any] = []

        async def _verify(project_id: Any = None, *, wp_id: Any = None) -> str:
            return "【测试】x"

        async def _runner(**kwargs: Any) -> list:
            verdicts.append(REG.adjudicate_lane(kwargs["only_entry"]))
            return []

        monkeypatch.setattr(P, "verify_test_project", _verify)
        monkeypatch.setattr(first_pub, "run_check", _runner)
        out = tmp_path / "fp.json"
        pid = "11111111-2222-3333-4444-555555555555"
        argv = ["--check", "--entry", PENDING, "--project-id", pid, "--json", str(out)]
        assert first_pub.main([*argv, P.CLI_FLAG]) == 0
        assert json.loads(out.read_text(encoding="utf-8"))["assumed_pending_bidirectional"] is True
        assert first_pub.main(argv) == 0
        assert "assumed_pending_bidirectional" not in json.loads(out.read_text(encoding="utf-8"))
        assert verdicts == [REG.LaneVerdict.projection, REG.LaneVerdict.undecided]


def test_republish_probe_requires_a_test_workpaper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["republish", "--from-report", "nope.json", "--check", P.CLI_FLAG])
    assert republish.main() == 2


def test_sibling_alignment_prefers_sheet_key_over_excel_name() -> None:
    from app.services.workpaper_sync import phase5_i5_other_noncurrent_assets as I5
    from app.services.workpaper_sync.projection_first_publication import _align_specs_to_sibling_tables

    contract = I5.load_contract_from_disk()
    names = {s.excel_name for s in contract.sheets}
    assert len(names) == 1 and len(contract.sheets) == 2  # 同一张 Excel sheet 拆成两个契约 sheet
    primary = types.SimpleNamespace(table_key=I5.ROWS_TABLE_KEY)
    pairs = _align_specs_to_sibling_tables(provider=I5, contract=contract, primary=primary)
    assert [(spec.table_name, table.table_key) for spec, table in pairs] == [
        ("GT_I52I_ROWS", "other_noncurrent_impairment_rows")
    ]


def test_uuid_last_row_ignores_styled_empty_cells() -> None:
    xml = (
        '<sheetData><row r="11"><c r="R11" t="inlineStr"><is><t>GTROW-I52G-0011</t></is></c></row>'
        '<row r="20"><c r="R20" t="inlineStr"><is><t>GTROW-I52G-0020</t></is></c>'
        '<c r="S20" t="inlineStr"><is><t>x</t></is></c></row>'
        '<row r="33"><c r="R33" s="65"/><c r="S33" t="inlineStr"><is><t>GTROW-I52I-0033</t></is></c></row>'
        '<row r="34"><c r="R34" s="65"/><c r="S34"><v>1</v></c></row></sheetData>'
    ).encode("utf-8")
    assert rehash._managed_uuid_last_row(xml, column="R") == 20
    assert rehash._managed_uuid_last_row(xml, column="S") == 34
    assert rehash._managed_uuid_last_row(b"<sheetData/>", column="R") is None
