"""待裁决入口「假设终裁双向」的临时清册 —— 首版发布 / 按模板重发两个宿主共用（脚本共用模块）。

spec workpaper-sync-phase1-bidirectional-acceptance · 任务 6（R3.2）

## 为什么需要

lane 裁决 L4（``projection_lane_registry.adjudicate_lane``）对 ``capability`` 为空的待裁决入口
恒判 ``undecided``（2026-11-01 收紧，防止给未定 lane 的入口发 projection 首版、覆盖用户的
权威 OOXML）。而 R3.2 要求入口先在【测试】项目上发布、结构预检、注册预检、往返全过，
才在 overlay 写 ``bidirectional`` —— 不假设就发不出首版，发不出首版就验不了，死锁。

注册预检（``check_pending_entry_runtime_readiness.py``）和往返验证（``verify_entry_oo_roundtrip.py``）
已经用同一种临时清册破这个死锁：只在内存与 tmp 文件里把该入口改成终裁双向，不改仓库清册。
本模块给首版发布与按模板重发（``republish_entry_from_template.py``）用同一种改法，并多加两道闸：

* 只接受 ``capability_target == "bidirectional"`` 的待裁决入口（目标单向 / 不可达的不假设）；
* 只能写【测试】项目（项目名以「【测试】」开头且未删除）—— 真实项目首次进在线编辑时的
  按需发布仍走未假设的 lane 裁决。

lane 裁决本身不改：同一入口不带本假设时照旧 ``undecided``。结构预检（rehash 宿主）对已一致
的版本在 lane 裁决之前就结算，用不到本假设。

放 ``backend/scripts/`` 而不是 app：它只服务运维脚本（同 ``_census_lock.py`` / ``_storage_roots.py``）。
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import uuid
from pathlib import Path
from typing import Any, Final, Iterator, Mapping

BACKEND_DIR: Final[Path] = Path(__file__).resolve().parent.parent
REPO_ROOT: Final[Path] = BACKEND_DIR.parent
MANIFEST_PATH: Final[Path] = BACKEND_DIR / "data/workpaper_sync_entry_manifest.json"
PROBE_DIR: Final[Path] = REPO_ROOT / "tmp_pending_bidirectional_probe"

#: 只有这个前缀的项目能接受「假设双向」的发布（与 seed_wpsync_acceptance_project 同一约定）。
TEST_PROJECT_PREFIX: Final[str] = "【测试】"

CLI_FLAG: Final[str] = "--assume-pending-bidirectional"
CLI_HELP: Final[str] = (
    "待裁决且目标双向的入口按临时清册假设终裁双向（同注册预检）；"
    "只对单个入口、且目标底稿必须在【测试】项目"
)

#: 与注册预检 / 往返验证两处临时清册改法逐字段一致。
_DROPPED_PENDING_KEYS: Final[tuple[str, ...]] = (
    "capability_verdict_stage",
    "capability_target",
    "capability_target_blocked_by",
)


class PendingProbeError(RuntimeError):
    """入口或项目不满足「假设双向」的前提。"""


def patched_manifest(original: dict[str, Any], entry_id: str, *, contract_id: str) -> tuple[dict[str, Any], bool]:
    """返回 (临时清册, 是否做了假设)。已终裁双向原样返回；其余非待裁决-目标双向一律拒绝。"""
    row = next((r for r in original.get("entries", []) if r.get("entry_id") == entry_id), None)
    if row is None:
        raise PendingProbeError(f"{entry_id} 不在同步清册里")
    if row.get("capability") == "bidirectional" and row.get("adjudication_state") == "terminal":
        return original, False
    if row.get("capability") is not None:
        raise PendingProbeError(
            f"{entry_id} 已终裁为 {row.get('capability')!r}，不是待裁决入口，不做双向假设"
        )
    if row.get("capability_target") != "bidirectional":
        raise PendingProbeError(
            f"{entry_id} 的目标能力是 {row.get('capability_target')!r}，只对目标双向的待裁决入口做假设"
        )
    patched = copy.deepcopy(original)
    target = next(r for r in patched["entries"] if r["entry_id"] == entry_id)
    target.update({
        "capability": "bidirectional",
        "adjudication_state": "terminal",
        "adjudication_source": "pending_runtime_probe",
        "adapter_id": contract_id,
    })
    for key in _DROPPED_PENDING_KEYS:
        target.pop(key, None)
    return patched, True


@contextlib.contextmanager
def assumed_pending_bidirectional(entry_id: str) -> Iterator[dict[str, Any]]:
    """在 with 块内让 ``entry_profile`` 读临时清册；退出即恢复并删临时文件。"""
    from app.services.workpaper_sync import entry_profile as EP
    from app.services.workpaper_sync.adapters.registry import DELIVERED_PER_ENTRY_CONTRACTS
    from app.services.workpaper_sync.target_bound_registration import (
        clear_target_registration_cache,
    )

    ledger = {str(row["entry_id"]): row for row in DELIVERED_PER_ENTRY_CONTRACTS}
    if entry_id not in ledger:
        raise PendingProbeError(f"{entry_id} 不在交付登记表（DELIVERED_PER_ENTRY_CONTRACTS）")
    original = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    patched, assumed = patched_manifest(
        original, entry_id, contract_id=str(ledger[entry_id]["contract_id"])
    )
    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    probe = PROBE_DIR / f"manifest_{uuid.uuid4().hex}.json"
    probe.write_text(json.dumps(patched, ensure_ascii=False) + "\n", encoding="utf-8")
    old_path = EP.ENTRY_MANIFEST_PATH
    EP.ENTRY_MANIFEST_PATH = probe
    EP.load_entry_manifest.cache_clear()
    clear_target_registration_cache()
    try:
        yield {"entry_id": entry_id, "assumed_bidirectional": assumed}
    finally:
        EP.ENTRY_MANIFEST_PATH = old_path
        EP.load_entry_manifest.cache_clear()
        clear_target_registration_cache()
        probe.unlink(missing_ok=True)


async def assert_test_project(session: Any, project_id: Any) -> str:
    """项目必须存在、未删除、名字以「【测试】」开头；返回项目名。"""
    import sqlalchemy as sa

    row = (await session.execute(
        sa.text("SELECT name, coalesce(is_deleted, false) FROM projects WHERE id = :p"),
        {"p": str(project_id)},
    )).first()
    if row is None:
        raise PendingProbeError(f"项目 {project_id} 不存在")
    name, deleted = str(row[0] or ""), bool(row[1])
    if deleted:
        raise PendingProbeError(f"项目 {project_id}（{name}）已删除")
    if not name.startswith(TEST_PROJECT_PREFIX):
        raise PendingProbeError(
            f"项目 {project_id}（{name}）不是【测试】项目：待裁决入口的假设发布只写测试项目"
        )
    return name


async def verify_test_project(project_id: Any = None, *, wp_id: Any = None) -> str:
    """独立 NullPool 引擎做 :func:`assert_test_project`（只读）；给 ``wp_id`` 时先查它所在项目。"""
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.core.config import settings

    engine = create_async_engine(
        str(settings.DATABASE_URL),
        poolclass=NullPool,
        connect_args={"ssl": False} if getattr(settings, "DB_DISABLE_SSL", False) else {},
    )
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            if wp_id is not None:
                project_id = (await session.execute(
                    sa.text("SELECT project_id FROM working_paper WHERE id = :w"), {"w": str(wp_id)}
                )).scalar_one_or_none()
                if project_id is None:
                    raise PendingProbeError(f"底稿 {wp_id} 不存在")
            return await assert_test_project(session, project_id)
    finally:
        await engine.dispose()


@contextlib.contextmanager
def cli_probe(
    enabled: bool, *, entry_id: str | None, project_id: Any = None, wp_id: Any = None
) -> Iterator[Mapping[str, Any] | None]:
    """宿主 CLI 用：未开开关时什么都不做（yield None）；开了就先核【测试】项目再进临时清册。

    项目判据只认显式给出的项目或底稿 —— 没给就拒绝，不退回「全库挑目标」。
    """
    if not enabled:
        yield None
        return
    if not entry_id:
        raise PendingProbeError(f"{CLI_FLAG} 只能对单个入口用（缺 --entry）")
    if project_id is None and wp_id is None:
        raise PendingProbeError(f"{CLI_FLAG} 必须限定【测试】项目（缺 --project-id / --wp-id）")
    asyncio.run(verify_test_project(project_id, wp_id=wp_id))
    with assumed_pending_bidirectional(entry_id) as probe:
        yield probe


def report_fields(probe: Mapping[str, Any] | None) -> dict[str, Any]:
    """结算快照里记一笔：这次是否假设了双向（没开开关时不加字段，快照形态不变）。"""
    return {} if probe is None else {"assumed_pending_bidirectional": bool(probe["assumed_bidirectional"])}


def lane_diagnosis(registry: Any, entry_id: str, verdict: Any) -> str:
    """lane 非 projection 时的诊断：带上裁决真源点名的首个不成立判据（L 编号与原因）。

    只读 ``assert_projection_lane`` 抛出的文案，不另判一遍。此前宿主只写「lane 裁决为
    undecided」，待裁决（L4：capability 为空）与契约未复核（L5）看起来一模一样；前者在
    【测试】项目上的解法是 :data:`CLI_FLAG`。
    """
    try:
        registry.assert_projection_lane(entry_id)
    except registry.LaneRegistryError as exc:
        hint = f"｜待裁决入口在【测试】项目验收可加 {CLI_FLAG}" if "L4" in str(exc) else ""
        return f"lane 裁决为 {verdict.value}：{str(exc)[:300]}{hint}"
    return f"lane 裁决为 {verdict.value}"
