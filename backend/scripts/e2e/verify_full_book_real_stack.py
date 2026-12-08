# -*- coding: utf-8 -*-
"""整册真栈只读体检：materialize → extract → 反读覆盖 → G1 往返等值 → 受管区外不变。

spec: workpaper-sync-online-edit-availability-closure · R1.2（由 D1 / D4 两份专用脚本合并而来，
原 spec d1-sync-row-table-engine-and-d1-coverage Tasks 25~29 的整册门仍由本脚本承担）

═══ 与生产同一条链 ═══

* 注册：`entry_scoped_registration.prepare_entry_only` + `target_bound_registration.
  bind_registration_to_target`（与 `wp_sync_router._registration` 相同，按目标底稿现绑）。
  准备不成时回落 `registry.register_from_manifest()`（同 router 冷路径）。
* store 载荷与投影：`store_projection_response.read_store_payload` +
  `store_materialize._server_projection`（与「在线编辑」入口 `materialize-from-store` 相同）。
* materialize / extract / `verify_unmanaged_regions` 调注册出来的 adapter；G1 用
  `ContentMutationService._assert_roundtrip_equivalent`（生产提交前那一道）。

🔴 `before` 用真实 substrate 字节，不用权威模板：`verify_unmanaged_regions` 问的是「这一次
materialize 有没有动不该动的字节」，参照系必须是这一次的输入。
🔴 只读：每个底稿一个 session，结束 rollback；产物写临时目录，不进正式 artifact 目录。
🔴 provider 不是 store-backed（没有 `STORE_ITEM_ID` / `build_store_projection`）的入口记
「未覆盖 + 原因」，不静默跳过。

用法（仓库根，需要 PG，不需要后端进程）::

    python backend/scripts/e2e/verify_full_book_real_stack.py --entry xlsx/gt-d1-notes-receivable \\
        --wp-id 68c7740e-dc48-4787-a788-2e77f8560673
    python backend/scripts/e2e/verify_full_book_real_stack.py --all-current --report fresh.json \\
        --json full_book.json

`--report` 是 `verify_bidirectional_roundtrip.py --pg --json` 的输出，取其中 `state=current` 的版本。

退出码：0 = 全部通过；1 = 有失败；2 = 参数错误。「未覆盖」不算失败，但逐条列出。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover
        pass

_REPO = Path(__file__).resolve().parents[3]
_BACKEND = _REPO / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
os.environ.setdefault("DB_DISABLE_SSL", "True")


#: 结果状态：通过 / 失败 / 未覆盖（流程不适用于该入口，附原因）。
RESULT_STATES = ("pass", "fail", "uncovered")


@dataclass
class BookResult:
    entry_id: str
    wp_id: str
    project_id: str = ""
    client: str = ""
    state: str = "fail"
    stage: str = ""
    error_code: str = ""
    message: str = ""
    timings: dict[str, float] = field(default_factory=dict)
    facts: dict[str, object] = field(default_factory=dict)


class _Stop(Exception):
    """某一步失败或不适用：带上阶段与状态，由调用方写进结果。"""

    def __init__(self, stage: str, message: str, *, state: str = "fail", code: str = "") -> None:
        super().__init__(message)
        self.stage, self.state, self.code = stage, state, code


def _err(exc: BaseException) -> str:
    return str(getattr(exc, "error_code", "") or type(exc).__name__)


def _odd_store_kinds(provider: object) -> tuple[str, ...]:
    """受管行表 spec 里不是 rows / dict 形态的（投影会静默跳过它们 ⇒ 该区被写空）。"""
    specs_fn = getattr(provider, "managed_row_table_specs", None)
    if not callable(specs_fn):
        return ()
    from app.services.workpaper_sync.phase5_row_table_sheet import StoreKind

    odd = []
    for s in specs_fn():
        kind = getattr(s, "store_kind", None)
        if kind not in (StoreKind.rows, StoreKind.dict):
            odd.append(f"{getattr(s, 'store_item_id', '?')}({kind})")
    return tuple(odd)


async def _register(session, entry_id: str, wp_id: uuid.UUID):
    """与 `wp_sync_router._registration` 相同：按目标底稿准备并现绑注册。"""
    from app.services.workpaper_sync.adapters.registry import build_production_registry
    from app.services.workpaper_sync.entry_scoped_registration import prepare_entry_only
    from app.services.workpaper_sync.target_bound_registration import bind_registration_to_target

    registry = build_production_registry()
    if not await prepare_entry_only(session=session, registry=registry, entry_id=entry_id, wp_id=wp_id):
        await registry.register_from_manifest(session=session)
    return await bind_registration_to_target(
        session=session, registry=registry, entry_id=entry_id, wp_id=wp_id
    )


async def _check(session, res: BookResult) -> None:
    from app.services.workpaper_sync.content_mutation import ContentMutationService
    from app.services.workpaper_sync.resolution import (
        CanonicalArtifactRepository,
        CanonicalResolutionService,
        ResolutionIntent,
    )
    from app.services.workpaper_sync.store_materialize import _server_projection
    from app.services.workpaper_sync.store_projection_response import (
        StoreProjectionNotBackedError,
        read_store_payload,
        resolve_store_projection_provider,
    )

    wp_id, pid = uuid.UUID(res.wp_id), uuid.UUID(res.project_id)
    # ① 注册（按目标底稿现绑）
    try:
        registration = await _register(session, res.entry_id, wp_id)
    except Exception as exc:  # noqa: BLE001 —— 体检如实报告
        raise _Stop("register", str(exc), code=_err(exc)) from exc
    contract = registration.contract
    if contract is None:
        raise _Stop("register", "注册结果没有 approved contract", code="contract_missing")
    # ② 当前版本的真实 substrate
    resolver = CanonicalResolutionService(session, CanonicalArtifactRepository(_BACKEND))
    try:
        resolution = await resolver.resolve(
            intent=ResolutionIntent.extract, project_id=pid, wp_id=wp_id, entry_id=res.entry_id
        )
    except Exception as exc:  # noqa: BLE001
        raise _Stop("resolve", str(exc), code=_err(exc)) from exc
    substrate = resolution.artifact_path
    if not substrate.is_file():
        raise _Stop("resolve", f"substrate 文件不存在: {substrate}", code="substrate_missing")
    res.facts["generation"] = resolution.representation_generation
    # ③ 与「在线编辑」入口同一份 store 载荷与投影
    try:
        provider = resolve_store_projection_provider(str(registration.adapter_id))
        read = await read_store_payload(session=session, wp_id=wp_id, provider=provider)
    except StoreProjectionNotBackedError as exc:
        raise _Stop("store", f"provider 不是 store-backed：{exc}", state="uncovered") from exc
    odd = _odd_store_kinds(provider)
    if odd:
        raise _Stop("store", f"受管 spec 不是 rows/dict 形态，投影会把它们写空: {odd}",
                    code="odd_store_kind")
    try:
        projection = await _server_projection(
            session=session, resolution=resolver, registration=registration, provider=provider,
            read=read, project_id=pid, wp_id=wp_id, entry_id=res.entry_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise _Stop("projection", str(exc), code=_err(exc)) from exc
    res.facts.update(store_empty=read.empty, values=len(projection.values),
                     tables=len(projection.row_keys))
    adapter = registration.adapter
    with tempfile.TemporaryDirectory(prefix="full-book-") as tmp:
        output = Path(tmp) / "materialized.xlsx"
        # ④ 整册 materialize
        t0 = time.perf_counter()
        try:
            result = adapter.materialize(
                substrate=substrate, projection=projection, output=output, contract=contract
            )
        except Exception as exc:  # noqa: BLE001
            raise _Stop("materialize", str(exc), code=_err(exc)) from exc
        res.timings["materialize"] = round(time.perf_counter() - t0, 2)
        # ⑤ extract 反读
        t1 = time.perf_counter()
        try:
            extracted = adapter.extract(artifact=output, contract=contract)
        except Exception as exc:  # noqa: BLE001
            raise _Stop("extract", str(exc), code=_err(exc)) from exc
        res.timings["extract"] = round(time.perf_counter() - t1, 2)
        # ⑤b 反读面必须覆盖输入面（多受管 sheet 漏传 sibling_bindings 时会整体退化成单表）
        #    只比契约里带行身份的表：静态表（D4 汇总 / 矩阵）extract 不出行清单，值是否反读到
        #    由下面的 G1 逐字段比对负责。🔴 不能改成「projection 有行才比」—— 真实 store 常为空，
        #    那样 K1 漏兄弟 binding（反读缺 writeoff）这类缺陷就看不见了
        row_identity_tables = {
            str(t.table_key) for s in contract.sheets for t in s.tables if t.row_identity is not None
        }
        row_tables = set(projection.row_keys) & row_identity_tables
        missing = sorted(row_tables - set(extracted.row_keys))
        if missing:
            raise _Stop("coverage", f"反读缺 {len(missing)}/{len(row_tables)} 张行表: {missing[:6]}",
                        code="extract_table_missing")
        # ⑤c G1 往返等值（生产提交前同一道门，双向集合判等）
        try:
            ContentMutationService._assert_roundtrip_equivalent(
                None, intended=projection, extracted=extracted, contract=contract  # type: ignore[arg-type]
            )
        except Exception as exc:  # noqa: BLE001
            raise _Stop("roundtrip", str(exc), code=_err(exc)) from exc
        # ⑥ 受管区外不变（before = 真实 substrate）
        t2 = time.perf_counter()
        try:
            report = adapter.verify_unmanaged_regions(
                before=substrate, after=output, contract=contract,
                row_shift=getattr(result, "row_shift", None),
                total_formula_rows=getattr(result, "total_formula_rows", ()),
                propagation=getattr(result, "workbook_row_change", None),
                per_table_shift=getattr(result, "per_table_shift", None),
            )
        except Exception as exc:  # noqa: BLE001
            raise _Stop("unmanaged", str(exc), code=_err(exc)) from exc
        res.timings["verify"] = round(time.perf_counter() - t2, 2)
        if not bool(getattr(report, "equivalent", False)):
            raise _Stop("unmanaged", f"受管区外字节被改动: {report}", code="unmanaged_region_drift")
    res.state = "pass"


async def check_one(entry_id: str, wp_id: str) -> BookResult:
    """一个「底稿 × 入口」：独立 session，结束一律 rollback（只读）。"""
    import sqlalchemy as sa
    from app.core.database import async_session

    res = BookResult(entry_id=entry_id, wp_id=wp_id)
    async with async_session() as session:
        try:
            row = (await session.execute(sa.text(
                "SELECT w.project_id::text AS pid, p.client_name FROM working_paper w "
                "JOIN projects p ON p.id = w.project_id WHERE w.id = :wp"), {"wp": wp_id})).first()
            if row is None:
                raise _Stop("lookup", "底稿不存在", code="wp_missing")
            res.project_id, res.client = row.pid, row.client_name or ""
            await _check(session, res)
        except _Stop as stop:
            res.state, res.stage, res.error_code, res.message = stop.state, stop.stage, stop.code, str(stop)[:600]
        finally:
            await session.rollback()
    return res


def targets_from_report(report: dict) -> list[tuple[str, str]]:
    """体检报告里 `state=current` 的「入口 × 底稿」（去重保序）。"""
    seen: dict[tuple[str, str], None] = {}
    for item in report.get("items", []):
        if item.get("state") == "current":
            seen[(str(item["entry_id"]), str(item["wp_id"]))] = None
    return list(seen)


def summarize(results: list[BookResult]) -> dict:
    by_state = {s: sum(1 for r in results if r.state == s) for s in RESULT_STATES}
    by_stage: dict[str, int] = {}
    for r in results:
        if r.state == "fail":
            key = f"{r.stage}:{r.error_code}"
            by_stage[key] = by_stage.get(key, 0) + 1
    return {"total": len(results), "by_state": by_state, "fail_by_stage": by_stage,
            "items": [asdict(r) for r in results]}


async def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--entry")
    parser.add_argument("--wp-id")
    parser.add_argument("--all-current", action="store_true", help="对 --report 里全部有效版本执行")
    parser.add_argument("--report", help="verify_bidirectional_roundtrip.py --pg --json 的输出")
    parser.add_argument("--json", dest="json_path", help="把结果写成 JSON")
    args = parser.parse_args(argv)

    if args.all_current:
        if not args.report:
            print("❌ --all-current 需要 --report")
            return 2
        targets = targets_from_report(json.loads(Path(args.report).read_text(encoding="utf-8")))
    elif args.entry and args.wp_id:
        targets = [(args.entry, str(uuid.UUID(args.wp_id)))]
    else:
        print("❌ 需要 --entry 与 --wp-id，或 --all-current --report")
        return 2

    results = []
    for n, (entry_id, wp_id) in enumerate(targets, 1):
        r = await check_one(entry_id, wp_id)
        results.append(r)
        mark = {"pass": "✅", "fail": "❌", "uncovered": "⏭"}[r.state]
        tail = "" if r.state == "pass" else f" [{r.stage}:{r.error_code}] {r.message[:160]}"
        print(f"[{n}/{len(targets)}] {mark} {r.client} {entry_id} wp={wp_id[:8]} {r.timings}{tail}", flush=True)

    summary = summarize(results)
    s = summary["by_state"]
    print(f"\n整册真栈体检：{summary['total']} 个（通过 {s['pass']} / 失败 {s['fail']} / 未覆盖 {s['uncovered']}）")
    for key, cnt in sorted(summary["fail_by_stage"].items(), key=lambda kv: -kv[1]):
        print(f"  失败 {key}: {cnt}")
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(summary, ensure_ascii=False, indent=1, default=str),
                                        encoding="utf-8")
        print(f"结果已写入 {args.json_path}")
    return 1 if s["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
