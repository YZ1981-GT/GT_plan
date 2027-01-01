"""第一期验收工具限定项目（spec workpaper-sync-phase1-bidirectional-acceptance 任务 2）。

四个脚本加了「只挑某个项目的底稿 / 指定证据路径」的参数，发布数据只写【测试】项目。
本文件不连库：用替身 session 记下执行的 SQL 与参数，证明

* 传 `--project-id` 时，挑目标底稿的 SQL 带项目条件、参数是该项目；
* 不传时 SQL 与参数和改动前一样；
* 写 overlay 脚本按参数取证据、往返证据缺失或未通过时该入口不批准。
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import types
import uuid
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
_CHECK_DIR = BACKEND / "scripts" / "check"
if str(_CHECK_DIR) not in sys.path:
    sys.path.insert(0, str(_CHECK_DIR))

from app.services.workpaper_sync import projection_target_resolution as TR  # noqa: E402


def _load(relative: str, name: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, BACKEND / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # 含 dataclass 的模块须先登记
    spec.loader.exec_module(module)
    return module


first_pub = _load("scripts/fix/fix_projection_first_publication.py", "_p1_first_pub")
rehash = _load("scripts/fix/fix_projection_representation_rehash.py", "_p1_rehash")
readiness = _load("scripts/check/check_pending_entry_runtime_readiness.py", "_p1_readiness")
adjud = _load("scripts/fix/apply_pending_runtime_adjudications.py", "_p1_adjud")

PID = uuid.UUID("11111111-2222-3333-4444-555555555555")
OTHER_PID = uuid.UUID("99999999-8888-7777-6666-555555555555")


class _Result:
    def __init__(self, value: Any) -> None:
        self._value = value

    def first(self) -> Any:
        return self._value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _RecordingSession:
    """记下每次 execute 的 SQL 文本与参数，按顺序返回预设值。"""

    def __init__(self, *values: Any) -> None:
        self.values = list(values)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, statement: Any, params: Any = None) -> _Result:
        self.calls.append((str(statement), dict(params or {})))
        return _Result(self.values.pop(0) if self.values else None)

    async def rollback(self) -> None:
        return None


class _SessionCM:
    def __init__(self, session: Any) -> None:
        self.session = session

    async def __aenter__(self) -> Any:
        return self.session

    async def __aexit__(self, *exc: Any) -> bool:
        return False


class _DummyEngine:
    async def dispose(self) -> None:
        return None


def _session_factory(session: Any):
    def _maker(*_args: Any, **_kwargs: Any):
        return lambda: _SessionCM(session)

    return _maker


def _recorder(store: list, value: Any = None):
    async def _inner(*args: Any, **kwargs: Any) -> Any:
        store.append(kwargs)
        return value

    return _inner


# ═══════════════════════════════════════════════════════════════════════════
# 1. 首版发布宿主
# ═══════════════════════════════════════════════════════════════════════════


class TestFirstPublicationProjectPin:
    def test_target_sql_restricts_to_project(self) -> None:
        session = _RecordingSession(None)
        asyncio.run(first_pub._resolve_target(
            session, wp_codes=["H1"], store_item_id="H1-8-rows", project_id=PID
        ))
        sql, params = session.calls[0]
        assert "AND wp.project_id = :pid" in sql
        assert params["pid"] == str(PID)
        assert TR.TARGET_VISIBILITY_SQL in sql

    def test_target_sql_unchanged_without_project(self) -> None:
        session = _RecordingSession(None)
        asyncio.run(first_pub._resolve_target(
            session, wp_codes=["H1"], store_item_id="H1-8-rows"
        ))
        sql, params = session.calls[0]
        assert "project_id = :pid" not in sql
        assert params == {"codes": ["H1"], "item_id": "H1-8-rows"}

    def test_no_target_diagnosis_counts_within_project(self) -> None:
        session = _RecordingSession(types.SimpleNamespace(hidden=0))
        text = asyncio.run(first_pub._no_target_diagnosis(
            session, wp_codes=["H1"], project_id=PID
        ))
        sql, params = session.calls[0]
        assert "AND wp.project_id = :pid" in sql and params["pid"] == str(PID)
        assert str(PID) in text and "没有存活底稿" in text

    def test_no_target_diagnosis_unchanged_without_project(self) -> None:
        session = _RecordingSession(types.SimpleNamespace(hidden=0))
        text = asyncio.run(first_pub._no_target_diagnosis(session, wp_codes=["H1"]))
        sql, params = session.calls[0]
        assert "pid" not in params and "project_id = :pid" not in sql
        assert text == "裁决码族 ['H1'] 下没有存活底稿，无目标可发布"

    def _patch_runner(self, monkeypatch: pytest.MonkeyPatch) -> tuple[list, list]:
        from app.services.workpaper_sync import projection_lane_registry as REG

        targets: list = []
        diagnoses: list = []
        monkeypatch.setattr(first_pub, "_engine", lambda: _DummyEngine())
        monkeypatch.setattr(
            first_pub, "async_sessionmaker", _session_factory(_RecordingSession())
        )
        monkeypatch.setattr(first_pub, "_build_plan_rows", lambda **_k: [{
            "entry_id": "xlsx/gt-test", "contract_id": "c1", "provider": object(),
            "wp_codes": ("T1",), "store_item_id": "t-rows",
        }])
        monkeypatch.setattr(REG, "adjudicate_lane", lambda _e: REG.LaneVerdict.projection)
        monkeypatch.setattr(first_pub, "_resolve_target", _recorder(targets))
        monkeypatch.setattr(
            first_pub, "_no_target_diagnosis", _recorder(diagnoses, "无目标")
        )
        return targets, diagnoses

    @pytest.mark.parametrize("runner", ["run_check", "run_apply"])
    def test_runner_threads_project(self, monkeypatch, runner: str) -> None:
        targets, diagnoses = self._patch_runner(monkeypatch)
        results = asyncio.run(getattr(first_pub, runner)(project_id=PID))
        assert [call["project_id"] for call in targets] == [PID]
        assert [call["project_id"] for call in diagnoses] == [PID]
        assert results[0].state == "blocked_lane_undecided"

    @pytest.mark.parametrize("runner", ["run_check", "run_apply"])
    def test_runner_default_has_no_project(self, monkeypatch, runner: str) -> None:
        targets, _ = self._patch_runner(monkeypatch)
        asyncio.run(getattr(first_pub, runner)())
        assert [call["project_id"] for call in targets] == [None]

    def test_cli_passes_project(self, monkeypatch, tmp_path: Path) -> None:
        seen: list = []
        monkeypatch.setattr(first_pub, "run_check", _recorder(seen, []))
        out = tmp_path / "fp.json"
        assert first_pub.main(["--check", "--project-id", str(PID), "--json", str(out)]) == 0
        assert first_pub.main(["--check"]) == 0
        assert [call["project_id"] for call in seen] == [PID, None]
        assert json.loads(out.read_text(encoding="utf-8"))["project_id"] == str(PID)


# ═══════════════════════════════════════════════════════════════════════════
# 2. 结构一致性预检宿主
# ═══════════════════════════════════════════════════════════════════════════


def _current(project_id: Any) -> dict[str, Any]:
    return {
        "representation_id": "r1", "wp_id": "w1", "generation": 1,
        "structure_hash": "a" * 64, "content_version_id": "cv1",
        "relative_path": "storage/x.xlsx", "artifact_sha256": "b" * 64,
        "project_id": project_id,
    }


class TestRehashProjectPin:
    def test_current_representation_restricts_to_project(self) -> None:
        row = ("r1", "w1", 1, "a" * 64, "cv1", "storage/x.xlsx", "b" * 64, PID)
        session = _RecordingSession("r1", row)
        current = asyncio.run(rehash._current_representation(
            session, entry_id="xlsx/gt-test", project_id=PID
        ))
        sql, params = session.calls[0]
        assert "wp.project_id = :pid" in sql and params["pid"] == str(PID)
        assert TR.TARGET_VISIBILITY_SQL in sql
        assert TR.VISIBLE_REPRESENTATION_ORDER_SQL in sql
        assert current is not None and current["project_id"] == PID

    def test_current_representation_default_delegates(self, monkeypatch) -> None:
        seen: list = []
        monkeypatch.setattr(
            TR, "resolve_visible_current_representation_id", _recorder(seen, None)
        )
        session = _RecordingSession()
        assert asyncio.run(
            rehash._current_representation(session, entry_id="xlsx/gt-test")
        ) is None
        assert seen == [{"entry_id": "xlsx/gt-test"}]
        assert session.calls == []

    def test_process_entry_threads_project(self, monkeypatch) -> None:
        seen: list = []
        monkeypatch.setattr(rehash, "_current_representation", _recorder(seen, None))
        monkeypatch.setattr(rehash.importlib, "import_module", lambda _m: object())
        row = {"entry_id": "xlsx/gt-test", "contract_id": "c1", "provider_module": "p"}
        out = asyncio.run(rehash._process_entry(
            _RecordingSession(), row=row, apply=False, project_id=PID
        ))
        assert out.state == "not_published_use_first_publication_host"
        assert seen[0]["project_id"] == PID

    def test_process_entry_rejects_other_project(self, monkeypatch) -> None:
        monkeypatch.setattr(
            rehash, "_current_representation", _recorder([], _current(OTHER_PID))
        )
        monkeypatch.setattr(rehash.importlib, "import_module", lambda _m: object())
        row = {"entry_id": "xlsx/gt-test", "contract_id": "c1", "provider_module": "p"}
        with pytest.raises(rehash.RehashHostError):
            asyncio.run(rehash._process_entry(
                _RecordingSession(), row=row, apply=True, project_id=PID
            ))

    def test_run_and_cli_thread_project(self, monkeypatch) -> None:
        seen: list = []
        monkeypatch.setattr(rehash, "create_async_engine", lambda *a, **k: _DummyEngine())
        monkeypatch.setattr(rehash, "async_sessionmaker", _session_factory(_RecordingSession()))
        monkeypatch.setattr(rehash, "_plan_rows", lambda: [
            {"entry_id": "xlsx/gt-test", "contract_id": "c1", "provider_module": "p"}
        ])

        async def _fake(session, *, row, apply, project_id=None):
            seen.append(project_id)
            return rehash.EntryOutcome(
                entry_id=row["entry_id"], contract_id="c1", state="already_consistent"
            )

        monkeypatch.setattr(rehash, "_process_entry", _fake)
        report = asyncio.run(rehash.run(apply=False, only_entry=None, project_id=PID))
        assert seen == [PID] and report["project_id"] == str(PID)
        default = asyncio.run(rehash.run(apply=False, only_entry=None))
        assert seen[-1] is None and "project_id" not in default
        assert rehash.main(["--check", "--project-id", str(PID)]) == 0
        assert seen[-1] == PID


# ═══════════════════════════════════════════════════════════════════════════
# 3. 注册预检
# ═══════════════════════════════════════════════════════════════════════════

_ORIGINAL_WP_SQL = (
    "SELECT wp_id FROM working_paper_sync_entry_state "
    "WHERE entry_id=:entry_id ORDER BY wp_id LIMIT 1"
)


def _manifest() -> dict[str, Any]:
    return {
        "manifest_digest": "m", "source_digest": "s",
        "entries": [
            {"entry_id": "xlsx/pending-a", "independent_entry": True, "capability": None},
            {"entry_id": "xlsx/pending-unlisted", "independent_entry": True, "capability": None},
            {"entry_id": "xlsx/terminal-b", "independent_entry": True,
             "capability": "bidirectional", "adjudication_state": "terminal",
             "adjudication_source": "overlay", "adapter_id": "b.contract"},
            {"entry_id": "xlsx/inherited", "independent_entry": False, "capability": None},
        ],
    }


_LEDGER = {
    "xlsx/pending-a": {"contract_id": "a.contract"},
    "xlsx/terminal-b": {"contract_id": "b.contract"},
    "xlsx/inherited": {"contract_id": "i.contract"},
}


class TestReadinessProjectPin:
    def test_wp_sql_unchanged_without_project(self) -> None:
        session = _RecordingSession(None)
        asyncio.run(readiness.select_wp_id(session, entry_id="xlsx/pending-a"))
        assert session.calls == [(_ORIGINAL_WP_SQL, {"entry_id": "xlsx/pending-a"})]

    def test_wp_sql_restricts_to_visible_project(self) -> None:
        session = _RecordingSession(None)
        asyncio.run(readiness.select_wp_id(
            session, entry_id="xlsx/pending-a", project_id=PID
        ))
        sql, params = session.calls[0]
        assert "wp.project_id = :pid" in sql and params["pid"] == str(PID)
        assert TR.TARGET_VISIBILITY_SQL in sql
        assert "JOIN projects p ON p.id = wp.project_id" in sql
        assert "JOIN wp_index wi ON wi.id = wp.wp_index_id" in sql

    def test_candidates(self) -> None:
        ids = lambda rows: [row["entry_id"] for row in rows]  # noqa: E731
        assert ids(readiness.select_candidates(_manifest(), _LEDGER)) == ["xlsx/pending-a"]
        assert ids(readiness.select_candidates(
            _manifest(), _LEDGER, include_terminal=True
        )) == ["xlsx/pending-a", "xlsx/terminal-b"]
        assert ids(readiness.select_candidates(
            _manifest(), _LEDGER, entries=["xlsx/terminal-b"], include_terminal=True
        )) == ["xlsx/terminal-b"]
        with pytest.raises(readiness.ReadinessProbeError, match="terminal-b"):
            readiness.select_candidates(_manifest(), _LEDGER, entries=["xlsx/terminal-b"])
        with pytest.raises(readiness.ReadinessProbeError, match="no-such"):
            readiness.select_candidates(_manifest(), _LEDGER, entries=["xlsx/no-such"])

    def _patch_collect(self, monkeypatch, tmp_path: Path) -> dict[str, list]:
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")
        seen: dict[str, list] = {"wp": [], "registry": [], "bind": []}
        monkeypatch.setattr(readiness, "MANIFEST", manifest_path)
        monkeypatch.setattr(readiness, "TMP", tmp_path / "probe")
        monkeypatch.setattr(readiness, "PROBE_MANIFEST", tmp_path / "probe" / "m.json")
        monkeypatch.setattr(
            readiness, "DELIVERED_PER_ENTRY_CONTRACTS",
            [{"entry_id": k, **v} for k, v in _LEDGER.items()],
        )
        monkeypatch.setattr(readiness, "async_session", lambda: _SessionCM(_RecordingSession()))

        async def _wp(session, *, entry_id, project_id=None):
            seen["wp"].append(project_id)
            return uuid.uuid4()

        def _registry(*, manifest):
            seen["registry"].append(manifest)
            return object()

        async def _bind(*, session, registry, entry_id, wp_id):
            seen["bind"].append(entry_id)
            return types.SimpleNamespace(
                adapter_id=_LEDGER[entry_id]["contract_id"],
                bundle=types.SimpleNamespace(bundle_sha256="f" * 64),
            )

        monkeypatch.setattr(readiness, "select_wp_id", _wp)
        monkeypatch.setattr(readiness, "build_production_registry", _registry)
        monkeypatch.setattr(readiness, "bind_registration_to_target", _bind)
        return seen

    def test_collect_pins_project_and_binds_terminal_unpatched(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        seen = self._patch_collect(monkeypatch, tmp_path)
        report = asyncio.run(readiness.collect(
            project_id=PID, entries=["xlsx/pending-a", "xlsx/terminal-b"],
            include_terminal=True,
        ))
        assert seen["wp"] == [PID, PID]
        assert seen["bind"] == ["xlsx/pending-a", "xlsx/terminal-b"]
        by_id = [
            {row["entry_id"]: row for row in manifest["entries"]}
            for manifest in seen["registry"]
        ]
        assert by_id[0]["xlsx/pending-a"]["adjudication_source"] == "pending_runtime_probe"
        assert by_id[1]["xlsx/terminal-b"] == _manifest()["entries"][2]
        assert report["project_id"] == str(PID)
        assert report["entries_filter"] == ["xlsx/pending-a", "xlsx/terminal-b"]
        assert report["counts"] == {"runtime_ready": 2}

    def test_collect_default_report_shape(self, monkeypatch, tmp_path: Path) -> None:
        seen = self._patch_collect(monkeypatch, tmp_path)
        report = asyncio.run(readiness.collect())
        assert seen["wp"] == [None] and seen["bind"] == ["xlsx/pending-a"]
        assert sorted(report) == sorted([
            "schema_version", "manifest_digest", "source_digest", "candidate_count",
            "counts", "database_mutated", "real_onlyoffice_executed", "meaning", "results",
        ])

    def test_output_path_for_write_and_check(self, monkeypatch, tmp_path: Path) -> None:
        report = {"counts": {"runtime_ready": 1}, "results": []}
        seen: list = []
        monkeypatch.setattr(readiness, "collect", _recorder(seen, report))
        # 默认输出换成临时文件：--output 若被忽略，写的是它而不是归档 spec 的证据
        monkeypatch.setattr(readiness, "OUTPUT", tmp_path / "default_out.json")
        out = tmp_path / "evidence" / "readiness.json"
        argv = ["--project-id", str(PID), "--entries", "xlsx/a, xlsx/b", "--output", str(out)]
        assert asyncio.run(readiness.run(["--write", *argv])) == 0
        assert json.loads(out.read_text(encoding="utf-8")) == report
        assert asyncio.run(readiness.run(["--check", *argv])) == 0
        out.write_text("{}\n", encoding="utf-8")
        assert asyncio.run(readiness.run(["--check", *argv])) == 1
        assert seen[0] == {
            "project_id": PID, "entries": ["xlsx/a", "xlsx/b"], "include_terminal": False,
        }

    def test_unknown_entries_fail(self, monkeypatch, tmp_path: Path) -> None:
        self._patch_collect(monkeypatch, tmp_path)
        monkeypatch.setattr(readiness, "OUTPUT", tmp_path / "default_out.json")
        out = tmp_path / "r.json"
        assert asyncio.run(readiness.run(
            ["--write", "--entries", "xlsx/no-such", "--output", str(out)]
        )) == 2
        assert not out.exists()


# ═══════════════════════════════════════════════════════════════════════════
# 4. 写 overlay
# ═══════════════════════════════════════════════════════════════════════════

_HOST = "audit-platform/frontend/src/components/workpaper/Gt{}.vue"


def _adjud_world(tmp_path: Path, monkeypatch) -> dict[str, Path]:
    """仓库根换成 tmp_path：证据引用按「仓库相对路径」算，夹具文件也在这个根下。"""
    tmp_path = tmp_path.resolve()  # Windows 临时目录可能是 8.3 短名，与 resolve() 后的路径对不上
    monkeypatch.setattr(adjud, "ROOT", tmp_path)
    entries = []
    results = []
    preflight = []
    for name, capability, adapter in (
        ("A", None, None), ("B", None, None), ("C", None, None), ("D", None, None),
        ("T", "bidirectional", "t.contract"),
    ):
        entry_id = f"xlsx/gt-{name.lower()}"
        entries.append({
            "entry_id": entry_id, "host_path": _HOST.format(name), "capability": capability,
            "adapter_id": adapter, "html_counterpart_verdict": "exists",
            "html_store": "projection_contract",
            "mounts": [{"component": "GtOnlyOfficeSheet"}],
        })
        results.append({
            "entry_id": entry_id, "verdict": "runtime_ready",
            "adapter_id": adapter or f"{name.lower()}.contract",
        })
        preflight.append({"entry_id": entry_id, "state": "already_consistent"})
    paths = {
        "manifest": tmp_path / "backend/data/manifest.json",
        "runtime": tmp_path / "evidence/phase1/runtime.json",
        "preflight": tmp_path / "evidence/phase1/preflight.json",
        "roundtrip": tmp_path / "evidence/phase1/roundtrip",
        "overlay": tmp_path / "backend/data/overlay.json",
    }
    for path in paths.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    paths["roundtrip"].mkdir(parents=True, exist_ok=True)
    paths["manifest"].write_text(json.dumps({"entries": entries}), encoding="utf-8")
    paths["runtime"].write_text(json.dumps({"results": results}), encoding="utf-8")
    paths["preflight"].write_text(
        json.dumps({"mode": "check", "entries": preflight}), encoding="utf-8"
    )
    for name, body in (
        ("a", {"entry_id": "xlsx/gt-a", "status": "passed"}),
        ("c", {"entry_id": "xlsx/gt-c", "status": "failed"}),
        ("d", {"entry_id": "xlsx/gt-other", "status": "passed"}),
        ("t", {"status": "passed"}),
    ):
        (paths["roundtrip"] / f"xlsx__gt-{name}.json").write_text(
            json.dumps(body), encoding="utf-8"
        )
    paths["overlay"].write_text(json.dumps({"overrides": []}), encoding="utf-8")
    monkeypatch.setattr(adjud, "MANIFEST_PATH", paths["manifest"])
    monkeypatch.setattr(adjud, "OVERLAY_PATH", paths["overlay"])
    return paths


def _config(paths: dict[str, Path], *, roundtrip: bool) -> Any:
    return adjud.EvidenceConfig(
        runtime_path=paths["runtime"], preflight_path=paths["preflight"],
        roundtrip_dir=paths["roundtrip"] if roundtrip else None,
    )


class TestAdjudicationEvidencePaths:
    def test_defaults_resolve_after_archiving(self) -> None:
        for path, ref in (
            (adjud.RUNTIME_EVIDENCE_PATH, adjud.RUNTIME_EVIDENCE_REF),
            (adjud.PREFLIGHT_EVIDENCE_PATH, adjud.PREFLIGHT_EVIDENCE_REF),
        ):
            assert path.is_file(), f"默认证据不存在: {path}"
            assert "\\" not in ref and (ROOT / ref).resolve() == path.resolve()
        legacy = (
            ".kiro/specs/workpaper-html-onlyoffice-bidirectional-writeback-closure/"
            "evidence/phase4-pending-runtime-adjudication-batch1.json"
        )
        assert legacy in adjud._MANAGED_RUNTIME_EVIDENCE_REFS

    def test_custom_evidence_refs_are_the_files_used(self, tmp_path, monkeypatch) -> None:
        paths = _adjud_world(tmp_path, monkeypatch)
        rows = adjud.expected_rows(_config(paths, roundtrip=False))
        assert len(rows) == 5
        for row in rows:
            patch = row["evidence_patch"]
            assert patch["contract_test"] == "evidence/phase1/runtime.json"
            assert patch["representation_preflight"] == "evidence/phase1/preflight.json"
            assert patch["browser_case"] is None
            assert "evidence/phase1/runtime.json" in row["reason"]

    def test_roundtrip_dir_gates_each_row(self, tmp_path, monkeypatch) -> None:
        paths = _adjud_world(tmp_path, monkeypatch)
        withheld: list[str] = []
        rows = adjud.expected_rows(_config(paths, roundtrip=True), withheld=withheld)
        by_host = {row["file_glob"]: row for row in rows}
        assert sorted(by_host) == [_HOST.format("A"), _HOST.format("T")]
        assert by_host[_HOST.format("A")]["evidence_patch"]["browser_case"] == (
            "evidence/phase1/roundtrip/xlsx__gt-a.json"
        )
        assert [line.split(":")[0] for line in withheld] == [
            "xlsx/gt-b", "xlsx/gt-c", "xlsx/gt-d",
        ]

    def test_roundtrip_all_missing_fails_closed(self, tmp_path, monkeypatch) -> None:
        paths = _adjud_world(tmp_path, monkeypatch)
        for file in paths["roundtrip"].iterdir():
            file.unlink()
        with pytest.raises(adjud.ApplyAdjudicationError, match="intersection is empty"):
            adjud.expected_rows(_config(paths, roundtrip=True))

    def test_terminal_entry_must_match_adapter(self, tmp_path, monkeypatch) -> None:
        paths = _adjud_world(tmp_path, monkeypatch)
        runtime = json.loads(paths["runtime"].read_text(encoding="utf-8"))
        runtime["results"][-1]["adapter_id"] = "t.other"
        paths["runtime"].write_text(json.dumps(runtime), encoding="utf-8")
        with pytest.raises(adjud.ApplyAdjudicationError, match="conflicting terminal"):
            adjud.expected_rows(_config(paths, roundtrip=False))

    def test_custom_batch_only_withdraws_its_own_rows(self, tmp_path, monkeypatch) -> None:
        paths = _adjud_world(tmp_path, monkeypatch)
        config = _config(paths, roundtrip=True)
        expected = adjud.expected_rows(config)
        legacy_ref = sorted(adjud._LEGACY_RUNTIME_EVIDENCE_REFS)[0]
        legacy_other = {
            "file_glob": "legacy/host.vue", "component": "GtOnlyOfficeSheet",
            "adapter_id": "l.contract", "capability": "bidirectional",
            "evidence_patch": {"contract_test": legacy_ref},
        }
        legacy_same = {**expected[0], "evidence_patch": {"contract_test": legacy_ref}}
        stale_own = {
            "file_glob": _HOST.format("B"), "component": "GtOnlyOfficeSheet",
            "adapter_id": "b.contract", "capability": "bidirectional",
            "evidence_patch": {"contract_test": "evidence/phase1/runtime.json"},
        }
        overlay = {"overrides": [legacy_other, legacy_same, stale_own]}
        updated = adjud.apply(overlay, expected, config)
        assert legacy_other in updated["overrides"]
        assert stale_own not in updated["overrides"]
        assert expected[0] in updated["overrides"]
        assert adjud.check(updated, expected, config) == []
        assert "evidence/phase1/roundtrip" in updated["review_basis"]

    def _placeholder(self, row: dict) -> dict:
        return {
            "file_glob": row["file_glob"], "component": row["component"],
            "html_store": "projection_contract", "adapter_id": None, "capability": "bidirectional",
            "migration_state": "adapter_registered", "reason": "宿主接线时的待裁决占位",
        }

    def test_pending_placeholder_is_finalized(self, tmp_path, monkeypatch) -> None:
        """宿主接线时写的占位（bidirectional、adapter 为空、无证据）裁决时整行换成裁决行。"""
        paths = _adjud_world(tmp_path, monkeypatch)
        config = _config(paths, roundtrip=True)
        expected = adjud.expected_rows(config)
        target = next(row for row in expected if row["file_glob"] == _HOST.format("A"))
        placeholder = self._placeholder(target)
        updated = adjud.apply({"overrides": [placeholder]}, expected, config)
        assert target in updated["overrides"] and placeholder not in updated["overrides"]
        assert adjud.check(updated, expected, config) == []

    @pytest.mark.parametrize("patch", [
        {"adapter_id": "a.other"},  # 已终裁为别的 adapter
        {"capability": "single_onlyoffice"},  # 已终裁为别的能力
        {"evidence_patch": {"contract_test": "evidence/other/runtime.json"}},  # 登记过别的证据
    ])
    def test_non_placeholder_conflict_still_needs_review(self, tmp_path, monkeypatch, patch) -> None:
        paths = _adjud_world(tmp_path, monkeypatch)
        config = _config(paths, roundtrip=True)
        expected = adjud.expected_rows(config)
        target = next(row for row in expected if row["file_glob"] == _HOST.format("A"))
        existing = {**self._placeholder(target), **patch}
        with pytest.raises(adjud.ApplyAdjudicationError, match="manual re-review"):
            adjud.apply({"overrides": [existing]}, expected, config)

    def test_cli_args(self, tmp_path, monkeypatch) -> None:
        paths = _adjud_world(tmp_path, monkeypatch)
        argv = [
            "--runtime-evidence", str(paths["runtime"]),
            "--preflight-evidence", str(paths["preflight"]),
            "--roundtrip-evidence-dir", str(paths["roundtrip"]),
        ]
        assert adjud.main(["--check", *argv]) == 1
        assert adjud.main(["--apply", *argv]) == 0
        assert adjud.main(["--check", *argv]) == 0
        overlay = json.loads(paths["overlay"].read_text(encoding="utf-8"))
        cases = sorted(row["evidence_patch"]["browser_case"] for row in overlay["overrides"])
        assert cases == [
            "evidence/phase1/roundtrip/xlsx__gt-a.json",
            "evidence/phase1/roundtrip/xlsx__gt-t.json",
        ]
        missing_dir = ["--roundtrip-evidence-dir", str(tmp_path / "nope")]
        assert adjud.main(["--check", *argv[:4], *missing_dir]) == 2
