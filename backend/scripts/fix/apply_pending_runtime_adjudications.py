"""把同时通过 runtime probe 与 representation 预检的 pending entry 写入 overlay。

批准集合严格取 `runtime_ready ∩ already_consistent`。单独通过 adapter/contract 注册、
但冻结结构或 ``_GT_SYNC`` 坐标漂移的条目必须保持 pending。该动作只终裁静态
capability 并登记两份 evidence；browser/OnlyOffice acceptance 仍为空，不得据此宣称
bidirectional_verified。

可选参数（不传时取原先那两份证据，经 resolve_spec_dir 定位，spec 归档后仍可用）：
  --runtime-evidence / --preflight-evidence  指定注册预检与结构预检报告
  --roundtrip-evidence-dir  逐入口往返证据目录：每条批准的入口都要有
      `<目录>/<entry_id 的 / 换成 __>.json` 且 status 为 passed，否则该入口不批准；
      通过的入口 evidence_patch.browser_case 指向该文件

宿主接线时先写进 overlay 的待裁决占位（`capability=bidirectional`、`adapter_id` 为空、无证据）
在裁决时被整行替换；已终裁的行仍按原规则：只有本脚本以往写的同一裁决可换证据，其余报错。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parents[3]
_BACKEND = ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.core.spec_docs import resolve_spec_dir  # noqa: E402

OVERLAY_PATH = ROOT / "backend/data/workpaper_sync_entry_overlay.json"
MANIFEST_PATH = ROOT / "backend/data/workpaper_sync_entry_manifest.json"
_LEGACY_SPEC = "workpaper-html-onlyoffice-bidirectional-writeback-closure"
_RUNTIME_EVIDENCE_NAME = "evidence/phase4-pending-runtime-adjudication-batch1.json"
_PREFLIGHT_EVIDENCE_NAME = "evidence/phase4-representation-preflight.json"
# 默认证据仍是那两份文件；spec 已归档到 `_archive/`，经 resolve_spec_dir 定位。
_LEGACY_SPEC_DIR = resolve_spec_dir(
    _LEGACY_SPEC, require_files=[_RUNTIME_EVIDENCE_NAME, _PREFLIGHT_EVIDENCE_NAME]
)
RUNTIME_EVIDENCE_PATH = _LEGACY_SPEC_DIR / _RUNTIME_EVIDENCE_NAME
PREFLIGHT_EVIDENCE_PATH = _LEGACY_SPEC_DIR / _PREFLIGHT_EVIDENCE_NAME
#: 本脚本以往写进 overlay 的引用（spec 归档前的 active 路径）；默认模式下仍算本脚本的受管行。
_LEGACY_RUNTIME_EVIDENCE_REFS = frozenset({
    f".kiro/specs/{_LEGACY_SPEC}/{_RUNTIME_EVIDENCE_NAME}",
    f".kiro/specs/{_LEGACY_SPEC}/evidence/phase4-pending-runtime-readiness.json",
})
PRECEDENCE = (
    "GtOnlyOfficeSheet", "OnlyOfficeWordDialog", "WorkpaperWordEditor",
    "WorkpaperSyncEditorHost",
)


class ApplyAdjudicationError(RuntimeError):
    pass


def repo_ref(path: Path) -> str:
    """证据文件的仓库相对 posix 路径；仓库外的文件不能当 overlay 证据。"""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError as exc:
        raise ApplyAdjudicationError(f"evidence must live inside the repository: {path}") from exc


RUNTIME_EVIDENCE_REF = repo_ref(RUNTIME_EVIDENCE_PATH)
PREFLIGHT_EVIDENCE_REF = repo_ref(PREFLIGHT_EVIDENCE_PATH)
_MANAGED_RUNTIME_EVIDENCE_REFS = frozenset({
    RUNTIME_EVIDENCE_REF, *_LEGACY_RUNTIME_EVIDENCE_REFS,
})


class EvidenceConfig(NamedTuple):
    """一次裁决用到的证据；全部取默认时行为与加参数前一致。

    用 NamedTuple 而不是 dataclass：既有测试按文件路径加载本脚本、不登记 sys.modules，
    dataclass 会在类定义时报错。
    """

    runtime_path: Path = RUNTIME_EVIDENCE_PATH
    preflight_path: Path = PREFLIGHT_EVIDENCE_PATH
    roundtrip_dir: Path | None = None

    @property
    def runtime_ref(self) -> str:
        return repo_ref(self.runtime_path)

    @property
    def preflight_ref(self) -> str:
        return repo_ref(self.preflight_path)

    @property
    def uses_default_runtime(self) -> bool:
        return self.runtime_path.resolve() == RUNTIME_EVIDENCE_PATH.resolve()

    @property
    def managed_refs(self) -> frozenset[str]:
        # 受管行 = 由本次 runtime 证据裁决出的行；换了证据就不撤回以往批次的行
        if self.uses_default_runtime:
            return _MANAGED_RUNTIME_EVIDENCE_REFS
        return frozenset({self.runtime_ref})

    @property
    def replaceable_refs(self) -> frozenset[str]:
        # 同一裁决换新证据：允许覆盖本脚本以往批次写的行（不传参时与 managed_refs 相同）
        return self.managed_refs | _MANAGED_RUNTIME_EVIDENCE_REFS


DEFAULT_CONFIG = EvidenceConfig()


def load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ApplyAdjudicationError(f"JSON root must be object: {path}")
    return value


def roundtrip_evidence(directory: Path, entry_id: str) -> tuple[str | None, str | None]:
    """逐入口往返证据，返回 ``(引用, 不通过的原因)``；缺文件、读不出、未 passed 都不通过。"""
    path = directory / (entry_id.replace("/", "__") + ".json")
    if not path.is_file():
        return None, f"missing roundtrip evidence {path.name}"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"unreadable roundtrip evidence {path.name}: {type(exc).__name__}"
    if not isinstance(report, dict) or report.get("status") != "passed":
        status = report.get("status") if isinstance(report, dict) else None
        return None, f"roundtrip evidence {path.name} status={status!r}"
    if "entry_id" in report and report["entry_id"] != entry_id:
        return None, f"roundtrip evidence {path.name} is for {report['entry_id']!r}"
    return repo_ref(path), None


def primary_component(entry: dict[str, Any]) -> str:
    components = {str(row.get("component") or "") for row in entry.get("mounts") or []}
    for component in PRECEDENCE:
        if component in components:
            return component
    raise ApplyAdjudicationError(
        f"entry {entry['entry_id']} has no supported physical mount component"
    )


def expected_rows(
    config: EvidenceConfig | None = None, *, withheld: list[str] | None = None
) -> list[dict[str, Any]]:
    """批准集合；`withheld` 收集因往返证据不通过而未批准的入口。"""
    config = config or DEFAULT_CONFIG
    runtime_ref, preflight_ref = config.runtime_ref, config.preflight_ref
    manifest = load(MANIFEST_PATH)
    runtime_evidence = load(config.runtime_path)
    preflight_evidence = load(config.preflight_path)
    if preflight_evidence.get("mode") != "check":
        raise ApplyAdjudicationError(
            "representation preflight must be a read-only --check report"
        )

    by_id = {str(row["entry_id"]): row for row in manifest["entries"]}
    preflight_by_id = {
        str(row["entry_id"]): row for row in preflight_evidence.get("entries") or []
    }
    runtime_ready = [
        row
        for row in runtime_evidence.get("results") or []
        if row.get("verdict") == "runtime_ready"
    ]
    missing_preflight = sorted(
        str(row["entry_id"])
        for row in runtime_ready
        if str(row["entry_id"]) not in preflight_by_id
    )
    if missing_preflight:
        raise ApplyAdjudicationError(
            "runtime-ready entries missing representation preflight: "
            + ", ".join(missing_preflight)
        )

    rows = []
    for result in runtime_ready:
        entry_id = str(result["entry_id"])
        if preflight_by_id[entry_id].get("state") != "already_consistent":
            continue
        entry = by_id.get(entry_id)
        already_applied = (
            entry is not None
            and entry.get("capability") == "bidirectional"
            and entry.get("adapter_id") == result.get("adapter_id")
        )
        if entry is None or (entry.get("capability") is not None and not already_applied):
            raise ApplyAdjudicationError(
                f"runtime-ready entry {entry_id} is absent or has a conflicting terminal verdict"
            )
        if entry.get("html_counterpart_verdict") != "exists":
            raise ApplyAdjudicationError(
                f"runtime-ready entry {entry_id} lacks an HTML counterpart"
            )
        browser_case = None
        if config.roundtrip_dir is not None:
            browser_case, problem = roundtrip_evidence(config.roundtrip_dir, entry_id)
            if problem is not None:
                if withheld is not None:
                    withheld.append(f"{entry_id}: {problem}")
                continue
        rows.append({
            "file_glob": entry["host_path"],
            "component": primary_component(entry),
            "html_store": (
                entry["html_store"]
                if entry.get("html_store") not in {None, "", "unresolved"}
                else "projection_contract"
            ),
            "canonical_resolver": "workpaper_sync_published_representation",
            "adapter_id": result["adapter_id"],
            "capability": "bidirectional",
            "migration_state": "adapter_registered",
            "reason": (
                f"{entry_id} 同时通过 {runtime_ref} 的 provider/bundle/"
                f"contract/registry 判据与 {preflight_ref} 的冻结结构及"
                " _GT_SYNC 坐标一致性判据；"
                + (f"OnlyOffice ConvertService 往返证据 {browser_case} 已通过；" if browser_case else "")
                + "真实 OnlyOffice required scenarios 仍待执行。"
            ),
            "evidence_patch": {
                "review_status": "runtime_registration_verified",
                "contract_test": runtime_ref,
                "representation_preflight": preflight_ref,
                "browser_case": browser_case,
                "legacy_reasons": ["real_onlyoffice_acceptance_pending"],
            },
        })
    if not rows:
        raise ApplyAdjudicationError(
            "runtime-ready and representation-consistent intersection is empty"
        )
    return sorted(rows, key=lambda row: (row["file_glob"], row["component"]))


def row_key(row: dict[str, Any]) -> tuple[str, str]:
    return str(row.get("file_glob") or ""), str(row.get("component") or "")


def _is_managed_runtime_row(
    row: dict[str, Any], managed_refs: frozenset[str] = _MANAGED_RUNTIME_EVIDENCE_REFS
) -> bool:
    contract_test = str(
        (row.get("evidence_patch") or {}).get("contract_test") or ""
    )
    return contract_test in managed_refs


def check(
    overlay: dict[str, Any],
    expected: list[dict[str, Any]],
    config: EvidenceConfig | None = None,
) -> list[str]:
    managed_refs = (config or DEFAULT_CONFIG).managed_refs
    actual = {row_key(row): row for row in overlay.get("overrides") or []}
    expected_by_key = {row_key(row): row for row in expected}
    errors = []
    for key, row in expected_by_key.items():
        if key not in actual:
            errors.append(f"missing override {key}")
        elif actual[key] != row:
            errors.append(f"drifted override {key}")
    unexpected = sorted(
        row_key(row)
        for row in overlay.get("overrides") or []
        if _is_managed_runtime_row(row, managed_refs) and row_key(row) not in expected_by_key
    )
    errors.extend(f"unsafe stale runtime override {key}" for key in unexpected)
    return errors


def _review_note(config: EvidenceConfig, *, approved: int, removed: int) -> str:
    if config == DEFAULT_CONFIG:
        return (
            f"2026-11-01 runtime pending 双判据更正：{approved} 条 entry 同时通过 "
            f"{config.runtime_ref} 与 {config.preflight_ref} 后终裁 capability；"
            f"撤回 {removed} 条仅通过 registry probe、但 representation 不自洽的旧裁决；"
            "browser evidence 仍为空。"
        )
    roundtrip = config.roundtrip_dir
    return (
        f"runtime pending 裁决：{approved} 条 entry 同时通过 {config.runtime_ref} 与 "
        f"{config.preflight_ref}"
        + (f" 及 {repo_ref(roundtrip)} 下的逐入口往返证据" if roundtrip is not None else "")
        + f" 后终裁 capability；撤回 {removed} 条不再满足判据的旧裁决"
        + ("。" if roundtrip is not None else "；browser evidence 仍为空。")
    )


def is_pending_placeholder(existing: dict[str, Any], row: dict[str, Any]) -> bool:
    """`capability=bidirectional` 而 `adapter_id` 为空、且没登记过证据的 override：生成器把它记成 pending
    （只为宿主挂点给出 html_store / 理由），等裁决时由本脚本补全；终裁行（有 adapter_id）不算。"""
    return (
        row_key(existing) == row_key(row)
        and existing.get("capability") == row.get("capability") == "bidirectional"
        and not existing.get("adapter_id")
        and not (existing.get("evidence_patch") or {}).get("contract_test")
    )


def apply(
    overlay: dict[str, Any],
    expected: list[dict[str, Any]],
    config: EvidenceConfig | None = None,
) -> dict[str, Any]:
    config = config or DEFAULT_CONFIG
    managed_refs = config.managed_refs
    expected_keys = {row_key(row) for row in expected}
    original = list(overlay.get("overrides") or [])
    removed = [
        row
        for row in original
        if _is_managed_runtime_row(row, managed_refs) and row_key(row) not in expected_keys
    ]
    overrides = [
        row
        for row in original
        if not (_is_managed_runtime_row(row, managed_refs) and row_key(row) not in expected_keys)
    ]
    by_key = {row_key(row): index for index, row in enumerate(overrides)}
    for row in expected:
        key = row_key(row)
        if key in by_key:
            existing = overrides[by_key[key]]
            if existing != row:
                same_adjudication = all(
                    existing.get(field) == row.get(field)
                    for field in ("file_glob", "component", "adapter_id", "capability")
                )
                old_ref = str(
                    (existing.get("evidence_patch") or {}).get("contract_test") or ""
                )
                if (same_adjudication and old_ref in config.replaceable_refs) or (
                    is_pending_placeholder(existing, row)
                ):
                    overrides[by_key[key]] = row
                else:
                    raise ApplyAdjudicationError(
                        f"existing reviewed override differs for {key}; manual re-review required"
                    )
            continue
        overrides.append(row)
    overlay["overrides"] = overrides
    note = _review_note(config, approved=len(expected), removed=len(removed))
    basis = str(overlay.get("review_basis") or "")
    if note not in basis:
        overlay["review_basis"] = f"{basis} || {note}" if basis else note
    return overlay


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--runtime-evidence", type=Path, default=None)
    parser.add_argument("--preflight-evidence", type=Path, default=None)
    parser.add_argument("--roundtrip-evidence-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        config = EvidenceConfig(
            runtime_path=args.runtime_evidence or RUNTIME_EVIDENCE_PATH,
            preflight_path=args.preflight_evidence or PREFLIGHT_EVIDENCE_PATH,
            roundtrip_dir=args.roundtrip_evidence_dir,
        )
        if config.roundtrip_dir is not None and not config.roundtrip_dir.is_dir():
            raise ApplyAdjudicationError(
                f"roundtrip evidence directory not found: {config.roundtrip_dir}"
            )
        overlay = load(OVERLAY_PATH)
        withheld: list[str] = []
        expected = expected_rows(config, withheld=withheld)
        for line in withheld:
            print(f"[WITHHELD] {line}")
        errors = check(overlay, expected, config)
        if args.check:
            if errors:
                print("[FAIL] " + "; ".join(errors))
                return 1
            print(f"[OK] runtime-ready overrides={len(expected)}")
            return 0
        updated = apply(overlay, expected, config)
        OVERLAY_PATH.write_text(
            json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"[OK] applied runtime-ready overrides={len(expected)}")
        return 0
    except ApplyAdjudicationError as exc:
        print(f"[FAIL] {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
