"""Wave 0 red-baseline guards for false HTML/OnlyOffice bidirectionality."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

_REPO = Path(__file__).resolve().parents[2]
_GENERATOR = _REPO / "backend" / "scripts" / "gen" / "generate_workpaper_sync_legacy_baseline.py"
_CLOSURE = _REPO / "backend" / "scripts" / "check" / "check_workpaper_sync_closure.py"
_MANIFEST = _REPO / "backend" / "data" / "workpaper_sync_entry_manifest.json"
_BASELINE = _REPO / "backend" / "data" / "workpaper_sync_legacy_baseline.json"
_FRONTEND = (
    _REPO
    / "audit-platform"
    / "frontend"
    / "src"
    / "components"
    / "workpaper"
    / "sync"
    / "workpaperSyncLegacyBaseline.generated.ts"
)


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def facts() -> tuple[ModuleType, ModuleType, dict, dict]:
    generator = _load_module("workpaper_sync_legacy_generator", _GENERATOR)
    closure = _load_module("workpaper_sync_closure_guard", _CLOSURE)
    manifest = json.loads(_MANIFEST.read_text(encoding="utf-8"))
    baseline = generator.build_baseline(manifest)
    return generator, closure, manifest, baseline


def test_legacy_characterization_and_frontend_projection_are_current(
    facts: tuple[ModuleType, ModuleType, dict, dict],
) -> None:
    generator, _, _, expected = facts
    assert json.loads(_BASELINE.read_text(encoding="utf-8")) == expected
    assert _BASELINE.read_text(encoding="utf-8") == generator.render_json(expected)
    assert _FRONTEND.read_text(encoding="utf-8") == generator.render_frontend(expected)


def test_every_open_independent_entry_has_explicit_failure_reasons(
    facts: tuple[ModuleType, ModuleType, dict, dict],
) -> None:
    _, _, _, baseline = facts
    open_entries = [
        entry
        for entry in baseline["entries"]
        if entry["independent_entry"] and entry["capability"] != "unreachable"
    ]
    assert open_entries
    # manifest 经 reviewed overlay 演进出 4 条 bidirectional entry（d2/d4/g7/h1），它们已交付
    # adapter（missing_adapter=False），但仍是 open debt（reason_codes 非空、缺 durable
    # forcesave ack）。原判据对**每个** open entry 都断言 missing_adapter=True，冻结了「全平台
    # 迁移前所有 entry 都缺 adapter」的旧假设 ⇒ 命中已交付 adapter 的 bidirectional 时红。
    single_adapter_debt = 0
    delivered_adapter = 0
    for entry in open_entries:
        # 核心不变式（对所有 open entry 恒成立，不弱化）：每个 open debt 都有显式失败理由、
        # 且都还没有 durable forcesave ack —— 即没有被静默 allowlist。
        assert entry["reason_codes"], entry["entry_id"]
        assert entry["flags"]["no_durable_forcesave_ack"], entry["entry_id"]
        # missing_adapter 按 capability 分情形（比原判据更强：锁死 adapter 交付状态与 capability 一致）
        if entry["capability"] == "bidirectional":
            delivered_adapter += 1
            assert not entry["flags"]["missing_adapter"], (
                f"{entry['entry_id']} 是 bidirectional 却仍标 missing_adapter "
                "⇒ adapter 交付状态与 capability 裁决脱钩"
            )
            # 已交付 adapter 但仍 open：失败理由不能空（此处必含非 adapter 的债务码）
            assert "missing_adapter" not in entry["reason_codes"], entry["entry_id"]
        else:
            single_adapter_debt += 1
            assert entry["flags"]["missing_adapter"], entry["entry_id"]
    assert single_adapter_debt, "没有仍缺 adapter 的 single-capability open entry ⇒ 判据退化"
    assert delivered_adapter, (
        "没有已交付 adapter 的 bidirectional open entry ⇒ 无法证明分情形判据的双侧都活着"
    )


def test_single_mode_switch_debt_has_source_line_evidence(
    facts: tuple[ModuleType, ModuleType, dict, dict],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generator, _, _, baseline = facts
    debts = [entry for entry in baseline["entries"] if entry["flags"]["single_mode_switch_visible"]]
    # 真实清册里这类债已清零（单模式宿主不再显示切换）；统计与逐条证据仍要对得上
    assert baseline["stats"]["single_mode_switch_visible_count"] == len(debts)
    for entry in debts:
        evidence = entry["ui_characterization"]["evidence"]
        assert evidence, entry["entry_id"]
        assert all(item["file"].endswith(".vue") and item["line"] > 0 for item in evidence)

    # 判据本身要活着：单模式宿主一出现切换控件就记成债，且带 .vue 行号；双向宿主不算
    monkeypatch.setattr(
        generator, "_read_source",
        lambda _rel: "<template>\n  <el-segmented v-model=\"mode\" />\n</template>\n",
    )
    probe = {
        "entry_id": "xlsx/probe", "host_path": "src/Probe.vue", "document_type": "xlsx",
        "capability": "single_html", "migration_state": None, "independent_entry": True, "mounts": [],
    }
    single = generator._entry_characterization(probe)
    assert single["flags"]["single_mode_switch_visible"]
    assert [(e["file"], e["line"]) for e in single["ui_characterization"]["evidence"]] == [("src/Probe.vue", 2)]
    both = generator._entry_characterization({**probe, "capability": "bidirectional"})
    assert not both["flags"]["single_mode_switch_visible"]


def test_bidirectional_without_adapter_is_a_blocking_failure(
    facts: tuple[ModuleType, ModuleType, dict, dict],
) -> None:
    _, closure, manifest, baseline = facts
    changed = copy.deepcopy(manifest)
    target = next(entry for entry in changed["entries"] if entry["independent_entry"])
    target["capability"] = "bidirectional"
    target["adapter_id"] = None

    issues = closure.evaluate_closure(changed, baseline)
    assert target["entry_id"] in issues["bidirectional_without_adapter"]
    assert target["entry_id"] in issues["bidirectional_without_contract_evidence"]
    assert target["entry_id"] in issues["bidirectional_without_browser_evidence"]


def test_wave0_closure_baseline_is_intentionally_red_not_allowlisted(
    facts: tuple[ModuleType, ModuleType, dict, dict],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, closure, manifest, baseline = facts
    # main() 还会连库收集运行时 registry 事实；本例只验退出码语义，换成不连库的静态事实
    async def _static_registry_facts(m: dict) -> dict:
        return closure.build_registry_facts(m)

    monkeypatch.setattr(closure, "_collect_runtime_registry_facts", _static_registry_facts)
    issues = closure.evaluate_closure(manifest, baseline)
    assert any(issues.values())
    assert issues["legacy_fake_bidirectional"]
    assert issues["missing_forcesave_command"]
    assert issues["missing_durable_callback_ack"]
    assert closure.main([]) == 1
    assert closure.main(["--expect-open-debt"]) == 0


def test_comment_only_tokens_do_not_create_false_ui_evidence(
    facts: tuple[ModuleType, ModuleType, dict, dict],
) -> None:
    generator, _, _, _ = facts
    source = "<!-- <el-segmented /> -->\n// dualMode\n/* callbackAck */\nconst live = 1\n"
    stripped = generator.strip_source_comments(source)
    assert "el-segmented" not in stripped
    assert "dualMode" not in stripped
    assert "callbackAck" not in stripped
    assert "const live = 1" in stripped
