# -*- coding: utf-8 -*-
"""按底稿把 entry 的在线编辑版本从权威模板重新发布一代（业务内容不变）。

spec: d2-skeleton-slot-reuse-and-writeback-speed · R3 / design §5

═══ 为什么需要 ═══

骨架槽位复用只在「新行」上生效，且永不把新行排到已有业务数据上方 ⇒ 已经发布过的底稿
（业务数据排在模板骨架之后，如重药安徽 D2-2：骨架 13~24、数据 25~524）不会被就地改形。
本工具从权威模板重新 instrument，再用当前 store 走首版发布同一条链
（``resolve_rehash_plan`` → ``stage_instrumented_substrate`` → ``publish_first_generation``），
产出新 revision / 新代际：store 行先填模板骨架行、剩余插在其后 ⇒ 业务数据从模板首行开始。

与 ``scripts/diagnose/d2_rematerialize_sibling_sheets.py`` 的区别：那个按 entry 取「第一家」
底稿的 representation；本工具必须指定 ``--wp-id``，只动这一份底稿。

═══ 契约 / 模板改过之后（spec workpaper-sync-online-edit-availability-closure R2）═══

改契约或模板后，库里 approved bundle 仍是旧 digest，直接取计划会被 `StaleAdapterError`
拒。所以第一步先用入口模块自己的 ``publish_definitions``（经 ``ReusingDefinitionPublisher``，
同 digest 复用、不同才新建）发与磁盘一致的定义，再取计划、发新一代。原先 D1 / L 循环各有
一个专用脚本做这件事，已并入本工具。

两种对象：

* 有运行时指针（``working_paper_sync_entry_state``）的版本 ⇒ ``resolve_rehash_plan``；
* 版本存在但指针缺失（体检报告 ``unbound``，界面报 ``adapter_not_registered``）⇒
  首版发布同一条链 ``resolve_plan``，发布后写上指针。

store 与「在线编辑」入口同一份 ``read_store_payload``（不传空 store）；行身份与模板骨架对不上
会在发布时报错，如实返回。

用法::

    $env:PYTHONIOENCODING='utf-8'
    .\\.venv\\Scripts\\python.exe backend/scripts/fix/republish_entry_from_template.py --wp-id <id> --entry-id <entry> --check
    .\\.venv\\Scripts\\python.exe backend/scripts/fix/republish_entry_from_template.py --from-report <体检报告> --client-filter 和平 --check --json <结果>
    .\\.venv\\Scripts\\python.exe backend/scripts/fix/republish_entry_from_template.py --from-report <体检报告> --client-filter 和平 --apply --json <结果>

``--check`` 在同一事务里把发定义、取计划、发布走完再回滚（库不变；内容寻址的定义 /
版本文件可能留在 storage 里但不被引用）。``--apply`` 逐份底稿独立事务提交；有人正在
在线编辑（未过期房间里有未过期的活跃参与者）的跳过；单份失败记入结果、继续下一份。
写真实项目前先 ``--check`` 出清单交人确认，再按 ``--client-filter`` 逐批 ``--apply``。
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
os.environ.setdefault("DB_DISABLE_SSL", "True")
if str(_BACKEND / "scripts") not in sys.path:  # 脚本共用模块（同 _census_lock）
    sys.path.append(str(_BACKEND / "scripts"))
import _pending_bidirectional_probe as _PROBE  # noqa: E402

DEFAULT_ENTRY_ID = "xlsx/gt-d2-accounts-receivable"


def _engine() -> Any:
    from app.core.config import settings

    return create_async_engine(str(settings.DATABASE_URL), poolclass=NullPool)


def _load_rehash_module() -> Any:
    path = _BACKEND / "scripts" / "fix" / "fix_projection_representation_rehash.py"
    name = "fix_projection_representation_rehash"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _provider(entry_id: str) -> Any:
    from app.services.workpaper_sync import projection_first_publication as F

    row = F._delivered_row(entry_id)
    return importlib.import_module(str(row["provider_module"]))


def _primary_spec(provider: Any) -> Any:
    specs = getattr(provider, "instrumentation_specs", None)
    if callable(specs):
        return tuple(specs())[0]
    return provider.instrumentation_spec()


def first_business_row(data: bytes, *, spec: Any) -> dict[str, Any]:
    """受管表里第一条非骨架身份的行号，以及它上方的骨架行数（只读 UUID 列）。"""
    import openpyxl

    from app.services.workpaper_sync.contracts import is_template_skeleton_identity

    from openpyxl.utils import column_index_from_string

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        ws = wb[spec.managed_sheet]
        column = column_index_from_string(spec.uuid_col)
        skeleton_above = 0
        cells = ws.iter_rows(
            min_row=spec.first_data_row, min_col=column, max_col=column, values_only=True
        )
        for row, (value,) in enumerate(cells, start=spec.first_data_row):
            identity = str(value or "").strip()
            if not identity:
                continue
            if is_template_skeleton_identity(identity):
                skeleton_above += 1
                continue
            return {"first_business_row": row, "skeleton_rows_above": skeleton_above}
        return {"first_business_row": None, "skeleton_rows_above": skeleton_above}
    finally:
        wb.close()


async def _current(session: Any, *, wp_id: str, entry_id: str) -> dict[str, Any] | None:
    row = (
        await session.execute(
            sa.text(
                "SELECT s.current_representation_id::text AS representation_id, "
                "       s.representation_generation AS generation, "
                "       w.project_id::text AS project_id, a.relative_path AS relative_path, "
                "       v.revision AS revision "
                "FROM working_paper_sync_entry_state s "
                "JOIN working_paper w ON w.id = s.wp_id "
                "JOIN working_paper_content_representation r ON r.id = s.current_representation_id "
                "JOIN working_paper_artifact a ON a.id = r.artifact_id "
                "JOIN working_paper_content_version v ON v.id = r.content_version_id "
                "WHERE s.wp_id = :wp AND s.entry_id = :entry"
            ),
            {"wp": wp_id, "entry": entry_id},
        )
    ).mappings().first()
    return dict(row) if row is not None else None


def _business_row_of_artifact(
    relative_path: str, *, spec: Any, rehash_module: Any
) -> dict[str, Any]:
    """诊断用的「当前 artifact 首条业务行」；文件不在磁盘时**不抛**。

    🔴 本工具唯一的用途就是「从权威模板重建已发布版本」，而最常见的触发场景恰恰是
    当前 artifact 文件缺失/不可读（指针指向的文件被 GC 或从未落盘）。首版在这里直接
    `read_bytes()` ⇒ `FileNotFoundError`，工具在真正需要它的那一刻崩掉。诊断信息是
    可选的，**不得**让它阻断重建 —— 但也不能静默：把缺失如实写进报告让用户看见。

    `rehash_module` 由调用方传入（`run()` 已加载一次）：本函数每次调用都重新
    `exec` 模块会重复副作用，而它的产出只是可选诊断。
    """
    try:
        path = rehash_module._artifact_path(relative_path)
        if not path.is_file():
            return {"artifact_missing": True, "artifact_path": str(path)}
        return {"artifact_missing": False, **first_business_row(path.read_bytes(), spec=spec)}
    except Exception as exc:  # noqa: BLE001 - 诊断失败不阻断重建
        return {
            "artifact_unreadable": True,
            "artifact_path": str(relative_path),
            "artifact_error": f"{type(exc).__name__}: {exc}",
        }


async def _live_editors(session: Any, *, wp_id: str, entry_id: str) -> int:
    """未过期房间里未过期的活跃参与者数（有人正在在线编辑）。"""
    return int(
        (
            await session.execute(
                sa.text(
                    "SELECT count(*) FROM working_paper_oo_participant p "
                    "JOIN working_paper_oo_room r ON r.id = p.room_id "
                    "WHERE r.wp_id = :wp AND r.entry_id = :entry "
                    "AND r.state NOT IN ('closed', 'superseded') AND r.expires_at > now() "
                    "AND p.state = 'active' AND p.expires_at > now()"
                ),
                {"wp": wp_id, "entry": entry_id},
            )
        ).scalar_one()
    )


async def _project_of(session: Any, *, wp_id: str) -> str | None:
    return (
        await session.execute(
            sa.text("SELECT project_id::text FROM working_paper WHERE id = :wp"), {"wp": wp_id}
        )
    ).scalar_one_or_none()


async def _has_unbound_representation(session: Any, *, wp_id: str, entry_id: str) -> bool:
    """有已发布版本、但运行时指针（entry_state）没有指向任何版本。"""
    return bool(
        (
            await session.execute(
                sa.text(
                    "SELECT 1 FROM working_paper_content_representation "
                    "WHERE wp_id = :wp AND entry_id = :entry LIMIT 1"
                ),
                {"wp": wp_id, "entry": entry_id},
            )
        ).first()
    )


async def _publish_definitions(session: Any, *, provider: Any, project_id: str, wp_id: str) -> dict:
    """用当前磁盘契约 / 模板发定义；同 digest 的 approved 行复用（`ReusingDefinitionPublisher`）。

    这一步就是「契约改了、旧 adapter 被 `StaleAdapterError` 拒」的解法：先让库里有与磁盘
    一致的 bundle，`resolve_plan` / `resolve_rehash_plan` 取到的才是新 bundle。
    """
    from app.services.workpaper_sync.artifacts import CanonicalArtifactRepository
    from app.services.workpaper_sync.projection_provisioning import ReusingDefinitionPublisher
    from app.services.workpaper_sync.repository import WorkpaperSyncRepository

    publish = getattr(provider, "publish_definitions", None) or getattr(
        provider, "publish_pilot_definitions", None
    )
    if not callable(publish):
        raise _Blocked(f"入口模块 {provider.__name__} 没有 publish_definitions，不能重发布定义")
    publisher = ReusingDefinitionPublisher(
        session=session,
        artifacts=CanonicalArtifactRepository(_BACKEND),
        repository=WorkpaperSyncRepository(session),
        project_id=uuid.UUID(project_id),
        wp_id=uuid.UUID(wp_id),
        source_commit="republish_entry_from_template",
    )
    defs = await publish(publisher)
    return {
        "bundle_id": str(defs.bundle_id),
        "reused_stages": list(publisher.reused_stages),
        "created_stages": list(publisher.created_stages),
    }


class _Blocked(Exception):
    pass


@contextlib.asynccontextmanager
async def _session_scope(engine: Any, *, apply: bool):
    """`--apply` 用普通会话；`--check` 把会话挂在一个外层事务的保存点上，最后整体回滚。

    🔴 ``publish_first_generation`` → ``ContentMutationService.commit`` 自己会 ``session.commit()``
    （平台唯一 commit 出口），所以「走完再 ``session.rollback()``」回滚不掉 —— 2026-12-08 首版
    预演就因此把 12 份底稿真的发布了。``join_transaction_mode="create_savepoint"`` 让那次
    commit 只释放保存点，外层事务回滚后库里不留任何行。
    """
    if apply:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            yield session
        return
    async with engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False,
                               join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


async def run(*, wp_id: str, entry_id: str, apply: bool) -> dict[str, Any]:
    """一份底稿：发定义 → 取发布计划 → 用当前 store 发新一代。`--check` 同一事务走完后回滚。"""
    from app.services.workpaper_sync import projection_first_publication as F
    from app.services.workpaper_sync.artifacts import CanonicalArtifactRepository
    from app.services.workpaper_sync.first_publication_on_demand import ensure_first_publication
    from app.services.workpaper_sync.repository import WorkpaperSyncRepository
    from app.services.workpaper_sync.resolution import CanonicalResolutionService
    from app.services.workpaper_sync.store_projection_response import (
        read_store_payload,
        resolve_store_projection_provider,
    )

    RH = _load_rehash_module()
    report: dict[str, Any] = {"entry_id": entry_id, "wp_id": wp_id, "mode": "apply" if apply else "check"}
    try:
        provider = _provider(entry_id)
    except Exception as exc:  # noqa: BLE001 —— 交付登记表没有该入口，如实报告
        report.update(status="blocked", reason=f"交付登记表找不到入口模块：{type(exc).__name__}: {exc}")
        return report
    engine = _engine()
    try:
        async with _session_scope(engine, apply=apply) as session:
            current = await _current(session, wp_id=wp_id, entry_id=entry_id)
            if current is not None:
                report["kind"] = "republish"
                project_id = str(current["project_id"])
                report["current"] = {k: current[k] for k in ("representation_id", "generation", "revision")}
                try:
                    report["current"].update(_business_row_of_artifact(
                        str(current["relative_path"]), spec=_primary_spec(provider), rehash_module=RH))
                except Exception as exc:  # noqa: BLE001 —— 诊断信息可选（static-only 入口无主受管表）
                    report["current"]["diagnose_error"] = f"{type(exc).__name__}: {exc}"
            elif await _has_unbound_representation(session, wp_id=wp_id, entry_id=entry_id):
                # 版本在、指针缺：运行时等于未发布 ⇒ 走首版发布同一条链写指针
                report["kind"] = "bind_pointer"
                project_id = str(await _project_of(session, wp_id=wp_id))
            else:
                report.update(status="blocked",
                              reason="该底稿还没有已发布的在线编辑版本（首版走首次打开自动发布）")
                return report
            report["project_id"] = project_id
            editors = await _live_editors(session, wp_id=wp_id, entry_id=entry_id)
            report["live_editors"] = editors
            if editors:
                report.update(status="blocked",
                              reason=f"有 {editors} 位用户正在在线编辑该底稿，请先关闭在线编辑再执行")
                return report
            try:
                report["definitions"] = await _publish_definitions(
                    session, provider=provider, project_id=project_id, wp_id=wp_id)
                artifacts = CanonicalArtifactRepository(_BACKEND)
                resolution = CanonicalResolutionService(session, artifacts)
                repository = WorkpaperSyncRepository(session)
                if report["kind"] == "bind_pointer":
                    # 首次打开自动发布的同一函数（准入、store 读取、空表判定都在里面）
                    outcome = await ensure_first_publication(
                        session=session, resolution=resolution, artifacts=artifacts,
                        repository=repository, project_id=uuid.UUID(project_id),
                        wp_id=uuid.UUID(wp_id), entry_id=entry_id, actor_id=None,
                    )
                    receipt = {"representation_id": outcome.representation_id,
                               "generation": outcome.representation_generation,
                               "revision": outcome.content_revision}
                else:
                    plan = await RH.resolve_rehash_plan(
                        session=session, resolution=resolution, project_id=uuid.UUID(project_id),
                        wp_id=uuid.UUID(wp_id), entry_id=entry_id, actor_id=None,
                    )
                    report["plan_bundle_id"] = str(plan.bundle.bundle_id)
                    # store 与「在线编辑」入口同一份读取（含多 store 映射 / 缺项默认值）
                    store = await read_store_payload(
                        session=session, wp_id=uuid.UUID(wp_id),
                        provider=resolve_store_projection_provider(plan.contract_id),
                    )
                    report["store_empty"] = bool(store.empty)
                    with tempfile.TemporaryDirectory(prefix="republish-") as tmp:
                        staged = F.stage_instrumented_substrate(
                            entry_id=entry_id, staging_dir=Path(tmp), contract=plan.contract
                        )
                        published = await F.publish_first_generation(
                            session=session, resolution=resolution, artifacts=artifacts,
                            repository=repository, plan=plan, staged=staged,
                            store_payload=store.payload,
                        )
                    receipt = {"representation_id": str(published.representation_id),
                               "generation": int(published.representation_generation),
                               "revision": int(published.revision)}
            except _Blocked as exc:
                await session.rollback()
                report.update(status="blocked", reason=str(exc))
                return report
            except Exception as exc:  # noqa: BLE001 —— 单份失败如实报告，批量时不影响下一份
                await session.rollback()
                report.update(status="failed", error_code=str(getattr(exc, "error_code", "") or type(exc).__name__),
                              reason=str(exc)[:800])
                return report
            report["receipt"] = receipt
            if not apply:
                # 预演：定义、计划、发布全部走完，由 _session_scope 的外层事务整体回滚
                report["status"] = "would_republish"
                return report
            await session.commit()
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            after = await _current(session, wp_id=wp_id, entry_id=entry_id)
        assert after is not None
        report["status"] = "republished"
        report["after"] = {k: after[k] for k in ("representation_id", "generation", "revision")}
        return report
    finally:
        await engine.dispose()


def targets_from_report(report: dict, *, client_filter: str | None = None) -> list[tuple[str, str, str]]:
    """体检报告里需要重发布的（过期 + 指针缺失）「入口 × 底稿」，可按客户名子串过滤。"""
    seen: dict[tuple[str, str], str] = {}
    for item in report.get("items", []):
        if item.get("state") not in ("stale", "unbound"):
            continue
        client = str(item.get("client") or "")
        if client_filter and client_filter not in client:
            continue
        seen.setdefault((str(item["entry_id"]), str(item["wp_id"])), client)
    return [(e, w, c) for (e, w), c in seen.items()]


async def run_many(targets: list[tuple[str, str, str]], *, apply: bool) -> dict[str, Any]:
    results = []
    for n, (entry_id, wp_id, client) in enumerate(targets, 1):
        r = await run(wp_id=wp_id, entry_id=entry_id, apply=apply)
        r["client"] = client
        results.append(r)
        print(f"[{n}/{len(targets)}] {r['status']} {client} {entry_id} wp={wp_id[:8]} "
              f"{r.get('reason', '')[:160]}", flush=True)
    by_status: dict[str, int] = {}
    for r in results:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    return {"mode": "apply" if apply else "check", "total": len(results), "by_status": by_status,
            "items": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--wp-id")
    target.add_argument("--from-report", help="verify_bidirectional_roundtrip.py --pg --json 的输出")
    parser.add_argument("--entry-id", default=DEFAULT_ENTRY_ID)
    parser.add_argument("--client-filter", help="只处理客户名包含该子串的底稿（逐批放行用）")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--json", dest="json_path", default=None)
    parser.add_argument(_PROBE.CLI_FLAG, action="store_true", help=_PROBE.CLI_HELP)
    args = parser.parse_args()
    try:
        with _PROBE.cli_probe(args.assume_pending_bidirectional, entry_id=args.entry_id,
                              wp_id=uuid.UUID(args.wp_id) if args.wp_id else None):
            return _main_run(args)
    except _PROBE.PendingProbeError as exc:
        print(f"拒绝假设双向：{exc}")
        return 2


def _main_run(args: argparse.Namespace) -> int:
    if args.from_report:
        rep = json.loads(Path(args.from_report).read_text(encoding="utf-8"))
        report = asyncio.run(run_many(
            targets_from_report(rep, client_filter=args.client_filter), apply=bool(args.apply)))
        ok_status = {"would_republish", "republished"}
        ok = all(r["status"] in ok_status for r in report["items"])
        print(json.dumps({k: report[k] for k in ("mode", "total", "by_status")}, ensure_ascii=False))
    else:
        report = asyncio.run(
            run(wp_id=str(uuid.UUID(args.wp_id)), entry_id=args.entry_id, apply=bool(args.apply))
        )
        ok = report.get("status") in {"would_republish", "republished"}
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
