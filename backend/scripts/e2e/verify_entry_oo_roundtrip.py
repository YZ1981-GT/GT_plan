# -*- coding: utf-8 -*-
"""通用 OnlyOffice 往返验证：在指定项目上逐入口跑 HTML → OO → HTML，产出逐入口证据。

spec: workpaper-sync-phase1-bidirectional-acceptance · Task 4 · R1.3

═══ 链路（每一步都是生产代码，无合成替身）═══
  ① 在该项目的可见底稿里取入口的已发布底稿（`working_paper_sync_entry_state`）
  ② `build_production_registry` + `bind_registration_to_target`：待裁决入口按注册预检同款
     临时 manifest 假设终裁双向（只在内存与 tmp 文件里，不改清册）
  ③ `CanonicalResolutionService.resolve(extract)` 取已发布底板与四个定义摘要
  ④ HTML 侧投影：`read_store_payload` + 取数模块投影函数，再叠加已发布底板
     （与 `store-projection` 端点同一个 `_overlay_with_published_substrate`）
  ⑤ 合成改动：契约里保护策略为 editable 的字段写入可识别的合成值；动态行表（行身份来自
     字段）补 `--synthetic-rows` 条新行，模板骨架行表只填已有骨架行；公式 / 受保护格不动
  ⑥ `adapter.materialize` → 真 OO ConvertService xlsx→xlsx 重存（复用 J1 脚本，带 JWT）
  ⑦ `adapter.extract` 抽回 → G1 等值门 `_assert_roundtrip_equivalent` → 逐字段核对：
     合成值全部回来、未改的可编辑字段不变、行身份不丢
  ⑧ 只读：该底稿 `checklist_responses` 与同步指针前后指纹一致

`--inject-fault drop_field|alter_value` 在抽回结果上故意丢 / 改一个合成字段，用来证明本工具
能报失败（该模式下证据 status 恒为 failed）。改动在投影层写入再经 materialize 落到 xlsx，
等价于 HTML 改值后进 OO、OO 保存后回读；不模拟编辑器 forcesave / callback（见需求说明）。

用法（仓库根）::

    .venv\\Scripts\\python.exe backend/scripts/e2e/verify_entry_oo_roundtrip.py \\
        --project-id <id> --entries xlsx/gt-d2-accounts-receivable --evidence-dir <dir>
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import copy
import dataclasses
import hashlib
import importlib.util
import json
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[2]
_BACKEND = _REPO / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_spec = importlib.util.spec_from_file_location("_verify_j1", _HERE / "verify_j1_oo94_roundtrip.py")
assert _spec and _spec.loader
_J1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_J1)

import sqlalchemy as sa  # noqa: E402

SCHEMA_VERSION = "entry-oo-roundtrip-evidence:v1"
FAULTS = ("none", "drop_field", "alter_value")
_ROW_NS = uuid.UUID("6f1d0c52-3c1e-4a51-9a52-77e0a1c0b0aa")
_MANIFEST = _BACKEND / "data/workpaper_sync_entry_manifest.json"
_PROBE_DIR = _REPO / "tmp_entry_oo_roundtrip"
_SKIP = object()


class RoundtripSetupError(RuntimeError):
    """入口在该项目上不具备往返前提（未发布 / 注册失败 / 非 xlsx）。"""


def evidence_file_name(entry_id: str) -> str:
    """与 `apply_pending_runtime_adjudications.roundtrip_evidence` 的取名规则一致。"""
    return entry_id.replace("/", "__") + ".json"


def synthetic_value(value_type: Any, n: int) -> Any:
    """按值类型给第 n 个字段的合成值；无法安全合成的类型返回 `_SKIP`。"""
    from app.services.workpaper_sync.contracts import ValueType as V

    if value_type is V.amount:
        return round(1000 + n * 11.11, 2)
    if value_type is V.integer:
        return 100 + n
    if value_type in (V.rate, V.ratio):
        return round(0.01 * (n % 9 + 1) + 0.0001 * n, 4)
    if value_type is V.percent_points:
        return float(n % 50) + 0.5
    if value_type is V.text:
        return f"往返{n:03d}"
    if value_type is V.date:
        return f"2025-{n % 12 + 1:02d}-15"
    if value_type is V.boolean:
        return n % 2 == 0
    return _SKIP  # enum / json / datetime：取值域由业务定，不猜


def synthesize(base: Any, contract: Any, *, synthetic_rows: int) -> tuple[Any, list[str], dict[str, Any]]:
    """在 `base` 上写入合成改动，返回 (目标投影, 改动的 stable key, 逐表说明)。"""
    from app.services.workpaper_sync.adapters.base import FieldValue
    from app.services.workpaper_sync.conflicts import ProtectionPolicy
    from app.services.workpaper_sync.contracts import ROW_UUID_PLACEHOLDER, RowIdentityKind
    from app.services.workpaper_sync.merge import ContractIndex

    index = ContractIndex(contract)
    values = dict(base.values)
    row_keys = {str(t): tuple(ids) for t, ids in (base.row_keys or {}).items()}
    mutated: list[str] = []
    tables: dict[str, Any] = {}
    counter = iter(range(1, 1_000_000))

    def editable(key: str, row_key: str | None) -> bool:
        return index.resolve(key, declared_row_key=row_key).protection_policy is ProtectionPolicy.editable

    def put(key: str, spec: Any, row_key: str | None) -> None:
        n = next(counter)
        value = synthetic_value(spec.value_type, n)
        if value is _SKIP:
            return
        old = values.get(key)
        if old is not None and old.value == value:
            value = synthetic_value(spec.value_type, n + 500)
        values[key] = FieldValue(stable_key=key, value=value, value_type=spec.value_type,
                                 mode=spec.mode, row_key=row_key)
        mutated.append(key)

    for spec in contract.all_fields():
        key = spec.stable_field_key
        if spec.row_scoped or "{" in key or not editable(key, None):
            continue
        put(key, spec, None)
    for sheet in contract.sheets:
        for table in sheet.tables:
            identity = table.row_identity
            if identity is None:
                continue
            existing = list(row_keys.get(table.table_key, ()))
            fill = existing[:synthetic_rows]
            added: list[str] = []
            if identity.kind is RowIdentityKind.field:
                for i in range(1, synthetic_rows + 1):
                    rid = str(uuid.uuid5(_ROW_NS, f"{contract.contract_id}/{table.table_key}/{i}"))
                    if rid not in existing:
                        added.append(rid)
            row_keys[table.table_key] = tuple(existing + added)
            for rid in fill + added:
                for spec in table.fields:
                    if not spec.row_scoped:
                        continue
                    key = spec.stable_field_key.replace(ROW_UUID_PLACEHOLDER, rid)
                    if "{" in key:
                        continue
                    if identity.json_pointer and spec.json_pointer == identity.json_pointer:
                        if rid in added:
                            values[key] = FieldValue(stable_key=key, value=rid, value_type=spec.value_type,
                                                     mode=spec.mode, row_key=rid)
                        continue
                    if editable(key, rid):
                        put(key, spec, rid)
            tables[table.table_key] = {
                "identity_kind": identity.kind.value,
                "existing_rows": len(existing),
                "filled_existing": len(fill),
                "added_rows": len(added),
            }
    intended = dataclasses.replace(base, values=values, row_keys=row_keys)
    return intended, mutated, tables


def inject_fault(extracted: Any, mutated: list[str], fault: str) -> Any:
    """故意改坏抽回结果（证明工具能报失败）。"""
    if fault == "none" or not mutated:
        return extracted
    key = mutated[0]
    values = dict(extracted.values)
    if fault == "drop_field":
        values.pop(key, None)
    elif fault == "alter_value" and key in values:
        old = values[key]
        bumped = old.value + 1 if isinstance(old.value, (int, float)) and not isinstance(old.value, bool) else f"{old.value}#"
        values[key] = dataclasses.replace(old, value=bumped)
    return dataclasses.replace(extracted, values=values)


def compare(intended: Any, extracted: Any, mutated: list[str]) -> list[str]:
    """逐字段核对；返回失败描述（空 = 全部回来）。"""
    from app.services.workpaper_sync.merge import ValueNormalizationError, values_equal

    failures: list[str] = []

    def same(a: Any, b: Any) -> bool:
        try:
            return values_equal(a.value, b.value, a.value_type)
        except ValueNormalizationError:
            return False

    mutated_set = set(mutated)
    for key in mutated:
        got = extracted.values.get(key)
        if got is None:
            failures.append(f"合成字段抽回缺失: {key}")
        elif not same(intended.values[key], got):
            failures.append(f"合成字段值不符: {key} 写入 {intended.values[key].value!r} 抽回 {got.value!r}")
    for key, field in intended.values.items():
        if key in mutated_set or field.is_protected:
            continue
        got = extracted.values.get(key)
        if got is None:
            if field.value not in (None, ""):
                failures.append(f"未改字段抽回缺失: {key}")
        elif not same(field, got):
            failures.append(f"未改字段值变化: {key} {field.value!r} → {got.value!r}")
    for table, rows in intended.row_keys.items():
        lost = sorted(set(rows) - set((extracted.row_keys or {}).get(table, ())))
        if lost:
            failures.append(f"表 {table} 行身份丢失 {len(lost)} 条: {lost[:3]}")
    return failures


@contextlib.contextmanager
def assumed_bidirectional(entry_id: str) -> Iterator[dict[str, Any]]:
    """待裁决入口按注册预检同款临时 manifest 假设终裁双向；已终裁入口原样。"""
    from app.services.workpaper_sync import entry_profile as EP
    from app.services.workpaper_sync.adapters.registry import DELIVERED_PER_ENTRY_CONTRACTS
    from app.services.workpaper_sync.target_bound_registration import clear_target_registration_cache

    original = json.loads(_MANIFEST.read_text(encoding="utf-8"))
    ledger = {str(row["entry_id"]): row for row in DELIVERED_PER_ENTRY_CONTRACTS}
    target = next((row for row in original["entries"] if row["entry_id"] == entry_id), None)
    if target is None or entry_id not in ledger:
        raise RoundtripSetupError(f"{entry_id} 不在清册或交付登记表")
    if target.get("capability") is None:
        patched = copy.deepcopy(original)
        row = next(r for r in patched["entries"] if r["entry_id"] == entry_id)
        row.update({"capability": "bidirectional", "adjudication_state": "terminal",
                    "adjudication_source": "pending_runtime_probe",
                    "adapter_id": str(ledger[entry_id]["contract_id"])})
        for key in ("capability_verdict_stage", "capability_target", "capability_target_blocked_by"):
            row.pop(key, None)
        assumed = True
    else:
        patched, assumed = original, False
    _PROBE_DIR.mkdir(parents=True, exist_ok=True)
    probe = _PROBE_DIR / f"manifest_{uuid.uuid4().hex}.json"
    probe.write_text(json.dumps(patched, ensure_ascii=False) + "\n", encoding="utf-8")
    old_path = EP.ENTRY_MANIFEST_PATH
    EP.ENTRY_MANIFEST_PATH = probe
    EP.load_entry_manifest.cache_clear()
    clear_target_registration_cache()
    try:
        yield {"manifest": patched, "assumed_bidirectional": assumed}
    finally:
        EP.ENTRY_MANIFEST_PATH = old_path
        EP.load_entry_manifest.cache_clear()
        clear_target_registration_cache()
        probe.unlink(missing_ok=True)


async def _target(session: Any, *, project_id: uuid.UUID, entry_id: str) -> Any:
    from app.services.workpaper_sync.projection_target_resolution import TARGET_VISIBILITY_SQL

    return (await session.execute(sa.text(
        "SELECT s.wp_id, wi.wp_code FROM working_paper_sync_entry_state s "
        "JOIN working_paper wp ON wp.id = s.wp_id JOIN wp_index wi ON wi.id = wp.wp_index_id "
        "JOIN projects p ON p.id = wp.project_id "
        f"WHERE s.entry_id = :e AND wp.project_id = :p AND {TARGET_VISIBILITY_SQL} "
        "ORDER BY wp.created_at, s.wp_id LIMIT 1"
    ), {"e": entry_id, "p": str(project_id)})).first()


async def _fingerprint(session: Any, *, wp_id: Any, entry_id: str) -> dict[str, Any]:
    store = (await session.execute(sa.text(
        "SELECT count(*), md5(coalesce(string_agg(row_to_json(c)::text, '|' ORDER BY c.id), '')) "
        "FROM checklist_responses c WHERE c.wp_id = :w"
    ), {"w": str(wp_id)})).one()
    pointer = (await session.execute(sa.text(
        "SELECT s.current_representation_id::text, s.representation_generation, w.content_revision "
        "FROM working_paper_sync_entry_state s JOIN working_paper w ON w.id = s.wp_id "
        "WHERE s.wp_id = :w AND s.entry_id = :e"
    ), {"w": str(wp_id), "e": entry_id})).one()
    return {"store_rows": int(store[0]), "store_md5": store[1],
            "representation_id": pointer[0], "generation": int(pointer[1]), "revision": int(pointer[2])}


async def _store_projection(session: Any, *, registration: Any, wp_id: Any) -> tuple[Any, str]:
    from app.services.workpaper_sync.adapters.base import Projection
    from app.services.workpaper_sync.store_projection_response import (
        StoreProjectionNotBackedError,
        read_store_payload,
        resolve_store_projection_provider,
    )

    contract = registration.contract
    try:
        provider = resolve_store_projection_provider(str(registration.adapter_id))
        read = await read_store_payload(session=session, wp_id=wp_id, provider=provider)
    except StoreProjectionNotBackedError:
        empty = Projection(contract_id=contract.contract_id, semantic_version=contract.semantic_version,
                           document_type=contract.document_type, values={}, row_keys={})
        return empty, "not_store_backed"
    build = provider.build_combined_store_projection if read.multi else provider.build_store_projection
    return build(read.payload, contract=contract), ("empty" if read.empty else "present")


async def verify_entry(session: Any, *, report: dict[str, Any], project_id: uuid.UUID, entry_id: str,
                       synthetic_rows: int, fault: str, keep_dir: Path | None) -> dict[str, Any]:
    """逐步把结论写进调用方给的 `report`：中途抛错时已取到的摘要仍留在证据里。"""
    from app.services.workpaper_sync.adapters.registry import build_production_registry
    from app.services.workpaper_sync.canonical_paths import BACKEND_ROOT
    from app.services.workpaper_sync.content_mutation import ContentMutationService
    from app.services.workpaper_sync.models import BundleSlot
    from app.services.workpaper_sync.resolution import (
        CanonicalArtifactRepository,
        CanonicalResolutionService,
        ResolutionIntent,
    )
    from app.services.workpaper_sync.store_projection_response import _overlay_with_published_substrate
    from app.services.workpaper_sync.target_bound_registration import bind_registration_to_target

    target = await _target(session, project_id=project_id, entry_id=entry_id)
    if target is None:
        raise RoundtripSetupError("该项目上没有这条入口的已发布底稿（先发布首版）")
    wp_id = target.wp_id
    report.update(wp_id=str(wp_id), wp_code=target.wp_code)
    before = await _fingerprint(session, wp_id=wp_id, entry_id=entry_id)
    with assumed_bidirectional(entry_id) as probe:
        report["assumed_bidirectional"] = probe["assumed_bidirectional"]
        registry = build_production_registry(manifest=probe["manifest"])
        registration = await bind_registration_to_target(
            session=session, registry=registry, entry_id=entry_id, wp_id=wp_id)
        contract = registration.contract
        if contract.document_type != "xlsx":
            raise RoundtripSetupError(f"document_type={contract.document_type}，本期只验 xlsx")
        resolver = CanonicalResolutionService(session, CanonicalArtifactRepository(BACKEND_ROOT))
        resolution = await resolver.resolve(intent=ResolutionIntent.extract, project_id=project_id,
                                            wp_id=wp_id, entry_id=entry_id)
        store_projection, store_state = await _store_projection(
            session, registration=registration, wp_id=wp_id)
        base, overlaid = await _overlay_with_published_substrate(
            resolution=resolver, project_id=project_id, wp_id=wp_id, entry_id=entry_id,
            registration=registration, store_projection=store_projection)
        intended, mutated, tables = synthesize(base, contract, synthetic_rows=synthetic_rows)
        report.update(
            adapter_id=str(registration.adapter_id), store=store_state, overlay_applied=bool(overlaid),
            definitions={"representation_id": str(resolution.representation_id),
                         "generation": resolution.representation_generation,
                         "bundle_sha256": resolution.bundle.bundle_sha256,
                         "authority_model": resolution.bundle.authority_model_definition_sha256,
                         **{s.value: resolution.bundle.slots[s].slot_digest for s in BundleSlot}},
            base_field_count=len(base.values), mutated_field_count=len(mutated),
            mutated_fields_sample=mutated[:20], tables=tables,
        )
        if not mutated:
            report.update(status="failed", failures=["没有可写入的可编辑字段（往返为空，不算通过）"])
            return report
        with tempfile.TemporaryDirectory(prefix="entry-oo-rt-") as tmp:
            mat, oo = Path(tmp) / "materialized.xlsx", Path(tmp) / "oo.xlsx"
            materialized = registration.adapter.materialize(
                substrate=resolution.artifact_path, projection=intended, output=mat, contract=contract)
            # 骨架槽位复用退役的身份只在本次反读里豁免保留门（同 ContentMutationService 提交路径）
            retired = tuple(getattr(materialized, "retired_row_identities", ()) or ())
            report["retired_skeleton_rows"] = len(retired)
            response = _J1.oo_resave(mat, oo)
            if keep_dir is not None:
                keep_dir.mkdir(parents=True, exist_ok=True)
                stem = evidence_file_name(entry_id)[:-5]
                (keep_dir / f"{stem}.materialized.xlsx").write_bytes(mat.read_bytes())
                (keep_dir / f"{stem}.oo.xlsx").write_bytes(oo.read_bytes())
            raw = (registration.adapter.extract(artifact=oo, contract=contract, retired_row_identities=retired)
                   if retired else registration.adapter.extract(artifact=oo, contract=contract))
            extracted = inject_fault(raw, mutated, fault)
        report["onlyoffice_convert"] = {"end": bool(response.get("endConvert")), "percent": response.get("percent")}
        failures: list[str] = []
        try:
            ContentMutationService._assert_roundtrip_equivalent(  # type: ignore[arg-type]
                None, intended=intended, extracted=extracted, contract=contract)
        except Exception as exc:  # noqa: BLE001 - 等值门失败要进证据
            failures.append(f"等值门失败 {type(exc).__name__}: {str(exc)[:600]}")
        failures.extend(compare(intended, extracted, mutated))
    after = await _fingerprint(session, wp_id=wp_id, entry_id=entry_id)
    if after != before:
        failures.append(f"只读被破坏：前 {before} 后 {after}")
    report.update(fingerprint=after, read_only=after == before, failures=failures[:50],
                  failure_count=len(failures), status="passed" if not failures else "failed")
    return report


async def run(*, project_id: uuid.UUID, entries: list[str], evidence_dir: Path,
              synthetic_rows: int, fault: str, keep_dir: Path | None) -> int:
    from app.core.database import async_session

    common = {"schema_version": SCHEMA_VERSION, "source_commit": _J1._git_commit(),
              "onlyoffice": _J1._onlyoffice_version()}
    evidence_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    async with async_session() as session:
        for entry_id in entries:
            report: dict[str, Any] = {"entry_id": entry_id, "project_id": str(project_id), "fault": fault}
            try:
                await verify_entry(session, report=report, project_id=project_id, entry_id=entry_id,
                                   synthetic_rows=synthetic_rows, fault=fault, keep_dir=keep_dir)
            except Exception as exc:  # noqa: BLE001 - 单条失败如实记录，继续下一条
                await session.rollback()
                report.update(status="failed", error_type=type(exc).__name__,
                              error_code=str(getattr(exc, "error_code", "") or ""),
                              failures=[str(exc)[:800]], failure_count=1)
            report = {**common, **report, "generated_at": datetime.now(timezone.utc).isoformat()}
            path = evidence_dir / evidence_file_name(entry_id)
            path.write_bytes((json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True,
                                         default=str) + "\n").encode("utf-8"))
            failed += report["status"] != "passed"
            head = report["failures"][0][:160] if report.get("failures") else ""
            print(f"[{report['status']}] {entry_id} mutated={report.get('mutated_field_count', 0)} {head}", flush=True)
    digest = hashlib.sha256("".join(sorted(entries)).encode()).hexdigest()[:12]
    print(f"合计 {len(entries)} 条，失败 {failed} 条（entries#{digest}）")
    return 0 if failed == 0 else 1


def _entries(text: str) -> list[str]:
    items = [part.strip() for part in text.split(",") if part.strip()]
    if not items:
        raise argparse.ArgumentTypeError("--entries 不能为空")
    return list(dict.fromkeys(items))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project-id", required=True, type=uuid.UUID)
    parser.add_argument("--entries", required=True, type=_entries, help="逗号分隔的 entry_id")
    parser.add_argument("--evidence-dir", required=True, type=Path)
    parser.add_argument("--synthetic-rows", type=int, default=2)
    parser.add_argument("--inject-fault", choices=FAULTS, default="none")
    parser.add_argument("--keep-dir", type=Path, default=None, help="保留 materialize / OO 产物")
    args = parser.parse_args(argv)
    if args.synthetic_rows < 1:
        parser.error("--synthetic-rows 至少为 1")
    return asyncio.run(run(project_id=args.project_id, entries=args.entries, evidence_dir=args.evidence_dir,
                           synthetic_rows=args.synthetic_rows, fault=args.inject_fault, keep_dir=args.keep_dir))


if __name__ == "__main__":
    raise SystemExit(main())
