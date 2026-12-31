"""只读验证 pending entry 在假设终裁 bidirectional 后能否通过真实目标注册。

不会修改 manifest、overlay 或数据库。探针把 patched manifest 放仓库根 tmp 目录，逐 entry
绑定一张现有 current representation；结果用于决定哪些 entry 可进入 reviewed 终裁，不能
替代真实 OnlyOffice scenario evidence。

可选参数（第一期验收用，不传时行为与报告逐字不变）：
  --project-id  只在该项目的可见底稿上挑绑定目标
  --entries     逗号分隔的 entry_id，只探这些（不在候选集里的直接报错）
  --include-terminal  已终裁 bidirectional 的入口也纳入（不改 capability，只绑定）
  --output      报告写到该路径（--check 时与它比对），默认仍是归档 spec 的证据文件
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import sys
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import sqlalchemy as sa

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.database import async_session
from app.services.workpaper_sync import entry_profile as EP
from app.services.workpaper_sync.adapters.registry import (
    DELIVERED_PER_ENTRY_CONTRACTS,
    build_production_registry,
)
from app.services.workpaper_sync.projection_target_resolution import (
    TARGET_VISIBILITY_SQL,
)
from app.services.workpaper_sync.target_bound_registration import (
    bind_registration_to_target,
    clear_target_registration_cache,
)

MANIFEST = BACKEND / "data/workpaper_sync_entry_manifest.json"
TMP = ROOT / "tmp_workpaper_sync_runtime_probe"
PROBE_MANIFEST = TMP / "pending_probe_manifest.json"

# spec 目录经 resolve_spec_dir 解析（归档后回退 `_archive/`），见
# tests/test_spec_dir_archive_resilience.py 的门禁要求：check 脚本不得写死 active spec 路径。
from _spec_dir import resolve_spec_dir  # noqa: E402

SPEC_DIR = resolve_spec_dir(
    "workpaper-html-onlyoffice-bidirectional-writeback-closure",
    require_files=["evidence/phase4-pending-runtime-readiness.json"],
)
OUTPUT = SPEC_DIR / "evidence/phase4-pending-runtime-readiness.json"

#: 不限定项目时的绑定目标查询（原样保留，不看项目与可见性）。
_WP_SQL = (
    "SELECT wp_id FROM working_paper_sync_entry_state "
    "WHERE entry_id=:entry_id ORDER BY wp_id LIMIT 1"
)
#: 限定项目时：只挑该项目里底稿 / 项目 / 索引行都可见的那张（可见性取生产模块常量）。
_PROJECT_WP_SQL = (
    "SELECT s.wp_id FROM working_paper_sync_entry_state s "
    "JOIN working_paper wp ON wp.id = s.wp_id "
    "JOIN wp_index wi ON wi.id = wp.wp_index_id "
    "JOIN projects p ON p.id = wp.project_id "
    f"WHERE s.entry_id=:entry_id AND {TARGET_VISIBILITY_SQL} AND wp.project_id = :pid "
    "ORDER BY s.wp_id LIMIT 1"
)


class ReadinessProbeError(RuntimeError):
    """参数与清册对不上（例如 --entries 里有不在候选集的入口）。"""


def _is_terminal_bidirectional(row: dict[str, Any]) -> bool:
    return (
        row.get("capability") == "bidirectional"
        and row.get("adjudication_state") == "terminal"
    )


def select_candidates(
    manifest: dict[str, Any],
    ledger: dict[str, Any],
    *,
    entries: list[str] | None = None,
    include_terminal: bool = False,
) -> list[dict[str, Any]]:
    """候选入口：pending（capability 为空）且在交付登记表里；可选纳入已终裁双向、按清单收窄。"""
    candidates = [
        row for row in manifest["entries"]
        if row.get("independent_entry") and row["entry_id"] in ledger
        and (
            row.get("capability") is None
            or (include_terminal and _is_terminal_bidirectional(row))
        )
    ]
    if entries is None:
        return candidates
    wanted = set(entries)
    known = {str(row["entry_id"]) for row in candidates}
    missing = [entry_id for entry_id in dict.fromkeys(entries) if entry_id not in known]
    if missing:
        raise ReadinessProbeError(
            "--entries 里这些入口不在候选集（不在清册 / 不在交付登记表 / 已终裁但没加 "
            "--include-terminal）: " + ", ".join(missing)
        )
    return [row for row in candidates if str(row["entry_id"]) in wanted]


async def select_wp_id(session: Any, *, entry_id: str, project_id: Any = None) -> Any:
    """挑该入口的绑定目标底稿；`project_id` 为空时用原查询。"""
    if project_id is None:
        statement, params = _WP_SQL, {"entry_id": entry_id}
    else:
        statement = _PROJECT_WP_SQL
        params = {"entry_id": entry_id, "pid": str(project_id)}
    return (await session.execute(sa.text(statement), params)).scalar_one_or_none()


async def collect(
    *,
    project_id: Any = None,
    entries: list[str] | None = None,
    include_terminal: bool = False,
) -> dict[str, Any]:
    original = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ledger = {str(row["entry_id"]): row for row in DELIVERED_PER_ENTRY_CONTRACTS}
    pending = select_candidates(
        original, ledger, entries=entries, include_terminal=include_terminal
    )
    results: list[dict[str, Any]] = []
    old_path = EP.ENTRY_MANIFEST_PATH
    TMP.mkdir(parents=True, exist_ok=True)
    try:
        async with async_session() as session:
            for source in pending:
                entry_id = str(source["entry_id"])
                wp_id = await select_wp_id(
                    session, entry_id=entry_id, project_id=project_id
                )
                if wp_id is None:
                    results.append({
                        "entry_id": entry_id,
                        "verdict": "no_current_representation",
                    })
                    continue
                patched = copy.deepcopy(original)
                target = next(
                    row for row in patched["entries"] if row["entry_id"] == entry_id
                )
                # 已终裁双向的入口不改 capability，只按现有清册绑定
                if target.get("capability") is None:
                    target.update({
                        "capability": "bidirectional",
                        "adjudication_state": "terminal",
                        "adjudication_source": "pending_runtime_probe",
                        "adapter_id": str(ledger[entry_id]["contract_id"]),
                    })
                    for key in (
                        "capability_verdict_stage", "capability_target",
                        "capability_target_blocked_by",
                    ):
                        target.pop(key, None)
                PROBE_MANIFEST.write_text(
                    json.dumps(patched, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                EP.ENTRY_MANIFEST_PATH = PROBE_MANIFEST
                EP.load_entry_manifest.cache_clear()
                clear_target_registration_cache()
                registry = build_production_registry(manifest=patched)
                try:
                    registration = await bind_registration_to_target(
                        session=session,
                        registry=registry,
                        entry_id=entry_id,
                        wp_id=wp_id,
                    )
                except Exception as exc:  # 每条失败必须继续形成完整清册
                    results.append({
                        "entry_id": entry_id,
                        "verdict": "failed",
                        "error_type": type(exc).__name__,
                        "error_code": str(getattr(exc, "error_code", "")),
                        "message": str(exc)[:800],
                    })
                else:
                    results.append({
                        "entry_id": entry_id,
                        "verdict": "runtime_ready",
                        "adapter_id": registration.adapter_id,
                        "bundle_sha256": registration.bundle.bundle_sha256,
                    })
    finally:
        EP.ENTRY_MANIFEST_PATH = old_path
        EP.load_entry_manifest.cache_clear()
        clear_target_registration_cache()
        PROBE_MANIFEST.unlink(missing_ok=True)
    counts = Counter(row["verdict"] for row in results)
    report: dict[str, Any] = {
        "schema_version": "pending-entry-runtime-readiness:v1",
        "manifest_digest": original.get("manifest_digest"),
        "source_digest": original.get("source_digest"),
        "candidate_count": len(pending),
        "counts": dict(sorted(counts.items())),
        "database_mutated": False,
        "real_onlyoffice_executed": False,
        "meaning": "runtime_ready 只证明目标 representation 上 adapter/bundle/contract 可注册，不等于验收完成",
        "results": results,
    }
    if project_id is not None:
        report["project_id"] = str(project_id)
    if entries is not None:
        report["entries_filter"] = list(dict.fromkeys(entries))
    if include_terminal:
        report["include_terminal"] = True
    return report


def _display(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def _parse_entries(text: str) -> list[str]:
    entries = [part.strip() for part in text.split(",") if part.strip()]
    if not entries:
        raise argparse.ArgumentTypeError("--entries 不能为空")
    return entries


async def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    parser.add_argument("--project-id", type=uuid.UUID, default=None)
    parser.add_argument("--entries", type=_parse_entries, default=None)
    parser.add_argument("--include-terminal", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    output = args.output if args.output is not None else OUTPUT
    try:
        report = await collect(
            project_id=args.project_id,
            entries=args.entries,
            include_terminal=args.include_terminal,
        )
    except ReadinessProbeError as exc:
        print(f"[FAIL] {exc}")
        return 2
    rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.check:
        actual = output.read_text(encoding="utf-8") if output.is_file() else None
        if actual != rendered:
            print(f"[FAIL] stale: {_display(output)}")
            return 1
        print(f"[OK] pending runtime projection {report['counts']}")
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"[OK] wrote {_display(output)} {report['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
