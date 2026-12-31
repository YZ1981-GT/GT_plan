"""BulkImportService — 批量导入编排层（Req 2.1–2.9, 4.1–4.2, 9.1–9.3）

职责：
  - dry_run(): 校验 manifest / 文件完整性 / 工作流状态门禁，不写库，返回逐文件预检报告
  - run(): align → WorkflowGate 分类 → SnapshotGuard 快照 → 按拓扑顺序逐 sheet import_tab
           → 汇总 ImportReport → 审计日志；失败按策略回滚

核心铁律：
  - service 只 flush 不 commit
  - 复用 wp_bulk_tab_export.list_import_sheets 获取拓扑顺序
  - 单 sheet 失败不整包失败（fail-soft），除非 all-or-nothing 模式
  - 成功 sheet 由单表 import 内部 WORKPAPER_SAVED 触发联动重算

Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 4.1, 4.2
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import User
from app.services.bulk_tab.single_tab_adapter import (
    ConflictStrategy,
    TabImportResult,
    import_tab,
)
from app.services.bulk_tab.snapshot_guard import (
    AtomicityMode,
    SnapshotGuard,
    SnapshotRecord,
)
from app.services.bulk_tab.import_plan import (  # noqa: F401 —— AlignedItem / align 旧导入路径兼容
    UNCHANGED_REASON,
    AlignedItem,
    ImportPlan,
    align,
    is_unchanged,
    package_binding_failure,
)
from app.services.bulk_tab.workflow_gate import WorkflowGate
from app.services.bulk_tab.zip_handler import (
    ZipIntegrityError,
    ZipManifestMissing,
    ZipReader,
    ZipSizeLimitExceeded,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class FatalImportError(Exception):
    """导入过程中不可恢复的严重错误，触发全量回滚。"""

    def __init__(self, message: str = "导入过程中发生严重错误") -> None:
        super().__init__(message)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

SheetStatus = Literal[
    "success",
    "partial",
    "failed",
    "blocked_by_status",
    "missing",
    "unlisted",
    "conflict_rejected",
    "skipped",
    "unchanged",
]


@dataclass
class SheetReport:
    """单个 sheet 的导入报告。"""

    sheet_code: str
    status: SheetStatus
    rows: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"sheet_code": self.sheet_code, "status": self.status}
        if self.rows > 0:
            d["rows"] = self.rows
        if self.warnings:
            d["warnings"] = self.warnings
        if self.errors:
            d["errors"] = self.errors
        if self.reason:
            d["reason"] = self.reason
        return d


@dataclass
class ImportReport:
    """批量导入汇总报告。"""

    import_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    strategy: ConflictStrategy = "overwrite"
    dry_run: bool = False
    snapshots: list[dict[str, str]] = field(default_factory=list)
    sheets: list[SheetReport] = field(default_factory=list)
    rolled_back: bool = False

    @property
    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {
            "success": 0,
            "partial": 0,
            "failed": 0,
            "blocked": 0,
            "missing": 0,
            "unlisted": 0,
            "conflict_rejected": 0,
            "skipped": 0,
            "unchanged": 0,
        }
        for s in self.sheets:
            if s.status == "blocked_by_status":
                counts["blocked"] += 1
            elif s.status in counts:
                counts[s.status] += 1
        return {k: v for k, v in counts.items() if v > 0}

    def to_dict(self) -> dict[str, Any]:
        return {
            "import_id": self.import_id,
            "strategy": self.strategy,
            "dry_run": self.dry_run,
            "snapshots": self.snapshots,
            "sheets": [s.to_dict() for s in self.sheets],
            "summary": self.summary,
            "rolled_back": self.rolled_back,
        }

    def mark(self, sheet_code: str, status: SheetStatus, reason: str | None = None) -> None:
        self.sheets.append(SheetReport(sheet_code=sheet_code, status=status, reason=reason))

    def merge(self, sheet_code: str, result: TabImportResult) -> None:
        self.sheets.append(
            SheetReport(
                sheet_code=sheet_code,
                status=result.status,
                rows=result.rows_imported,
                warnings=result.warnings,
                errors=result.errors,
            )
        )

    def mark_all_rolled_back(self) -> None:
        self.rolled_back = True


# ---------------------------------------------------------------------------
# Internal: manifest mode check（对齐计划与整包检查见 ``import_plan``）
# ---------------------------------------------------------------------------


def _check_manifest_mode(
    manifest: dict[str, Any],
    scenario: str,
) -> Any:
    """委托 `scenario_registry.validate_import_mode`，异常一律 fail-closed。

    🔴 校验器自身出错（未知场景键 / 场景不可回传）时**不放行** ——
    校验失败与"校验通过"必须可区分，否则一个拼错的场景键就会让整条
    R3.5 防线静默失效（memory 记的 fail-open 掩盖接线错误）。
    """
    from app.services.bulk_tab.scenario_registry import (
        ModeMismatch,
        validate_import_mode,
    )

    try:
        return validate_import_mode(manifest.get("mode"), scenario)
    except (KeyError, ValueError) as e:
        logger.error("manifest mode 校验器调用错误 scenario=%r: %s", scenario, e)
        return ModeMismatch(
            manifest_mode=str(manifest.get("mode") or ""),
            expected_mode="data",
            scenario_key=scenario,
            message=(
                f"导入被拒绝：无法校验 ZIP 类型（场景标识 {scenario!r} 无效）。\n"
                f"  {e}\n"
                f"  请重新从底稿页的导入入口发起，不要手工拼接请求。"
            ),
        )


# ---------------------------------------------------------------------------
# Internal: query workpaper statuses
# ---------------------------------------------------------------------------


async def _get_wp_statuses(
    db: AsyncSession, wp_ids: list[str]
) -> dict[str, str]:
    """查询底稿的工作流状态。

    Args:
        db: 数据库会话
        wp_ids: 底稿 UUID 字符串列表

    Returns:
        wp_id → status 映射
    """
    if not wp_ids:
        return {}

    from sqlalchemy import select
    from app.models.workpaper_models import WorkingPaper

    unique_ids = list(set(wp_ids))
    uuid_list = []
    for wid in unique_ids:
        try:
            uuid_list.append(uuid.UUID(wid))
        except (ValueError, TypeError):
            continue

    if not uuid_list:
        return {}

    stmt = select(WorkingPaper.id, WorkingPaper.status).where(
        WorkingPaper.id.in_(uuid_list)
    )
    result = await db.execute(stmt)
    rows = result.all()

    return {str(row[0]): row[1].value if hasattr(row[1], "value") else str(row[1]) for row in rows}


# ---------------------------------------------------------------------------
# Internal: audit log
# ---------------------------------------------------------------------------


async def _write_import_audit_log(
    db: AsyncSession,
    user: User,
    project_id: str,
    report: ImportReport,
) -> None:
    """写入导入审计日志（mandatory — ADR-ALC-07）。"""
    from app.services.audit_log_helper import append_audit_log

    await append_audit_log(
        db,
        {
            "user_id": user.id,
            "project_id": uuid.UUID(project_id) if isinstance(project_id, str) else project_id,
            "action": "bulk_tab_import",
            "resource_type": "project",
            "resource_id": str(project_id),
            "details": {
                "event_type": "bulk_tab_import",
                "import_id": report.import_id,
                "strategy": report.strategy,
                "dry_run": report.dry_run,
                "summary": report.summary,
                "sheet_count": len(report.sheets),
                "rolled_back": report.rolled_back,
            },
        },
    )


# ---------------------------------------------------------------------------
# Public API: dry_run
# ---------------------------------------------------------------------------


def _open_zip_source(zip_source: bytes | Path) -> ZipReader:
    """异步 worker 传路径以避免整包驻留内存；旧同步调用仍兼容 bytes。"""
    if isinstance(zip_source, Path):
        return ZipReader.from_path(zip_source)
    return ZipReader.from_bytes(zip_source)


async def dry_run(
    db: AsyncSession,
    project_id: str,
    zip_bytes: bytes | Path,
    strategy: ConflictStrategy = "overwrite",
    *,
    preflight: Callable[[str, str | None], Any] | None = None,
    scenario: str | None = None,
) -> ImportReport:
    """校验 manifest / 文件完整性 / 工作流状态门禁；不写库（Req 2.3）。

    步骤：
      1. ZipReader 解析 ZIP（manifest 存在性 + 大小上限）
      2. SHA256 完整性校验
      3. 从 list_import_sheets 获取拓扑顺序 sheet 列表
      4. align() 对齐 manifest 与 ZIP 实际文件
      5. 查询各底稿工作流状态 → WorkflowGate 分类
      6. 汇总逐文件预检报告

    Args:
        db: 数据库会话（不写库）
        project_id: 项目 UUID
        zip_bytes: 上传的 ZIP 文件字节流
        strategy: 冲突策略

    Returns:
        ImportReport（dry_run=True），逐 sheet 报告状态
    """
    report = ImportReport(strategy=strategy, dry_run=True)
    prepared = await _prepare(db, project_id, zip_bytes, report, scenario)
    if prepared is None:
        return report
    reader, plan = prepared
    try:
        await _preflight_writes(plan, preflight)
        _gate, classifications = await _classify(db, plan)
        for item in plan.items:
            if item.missing:
                report.mark(item.sheet_code, "missing", reason="ZIP 中缺少对应文件")
                continue
            if item.unchanged:
                report.mark(item.sheet_code, "unchanged", reason=UNCHANGED_REASON)
                continue
            cls = classifications.get(uuid.UUID(item.wp_id)) if item.wp_id else None
            if cls is not None and cls.classification == "blocked":
                report.mark(item.sheet_code, "blocked_by_status", reason=cls.reason)
                continue
            report.mark(item.sheet_code, "success")  # 预检通过
        _mark_unlisted(report, plan)
    finally:
        reader.close()
    return report


async def _load_topology(
    db: AsyncSession, project_id: str, manifest: dict[str, Any]
) -> list[dict[str, Any]]:
    """当前项目里 manifest 所列循环的导入拓扑（Req 2.2）；没有 cycles 字段时按文件路径首段推断。"""
    from app.services.wp_bulk_tab_export import list_import_sheets

    cycles = manifest.get("cycles", [])
    topo_sheets: list[dict[str, Any]] = []
    for cycle in cycles:
        topo_sheets.extend(await list_import_sheets(db, project_id, cycle))
    if not topo_sheets and not cycles:
        paths = [mf.get("zip_path", "") for mf in manifest.get("files", [])]
        for cycle in sorted({zp.split("/")[0] for zp in paths if "/" in zp}):
            try:
                topo_sheets.extend(await list_import_sheets(db, project_id, cycle))
            except Exception:
                pass
    return topo_sheets


async def _prepare(
    db: AsyncSession,
    project_id: str,
    zip_source: bytes | Path,
    report: ImportReport,
    scenario: str | None,
) -> tuple[ZipReader, ImportPlan] | None:
    """dry_run / run 共用的 ①~④：解析、损坏检查、模式与项目归属、对齐、标出未修改的文件。

    任一整包检查不过 ⇒ 记进 ``report``、关闭 ZIP、返回 None（此时没有任何快照或写入）。
    """
    try:
        reader = _open_zip_source(zip_source)
    except (ZipSizeLimitExceeded, ZipManifestMissing) as e:
        report.mark("__zip__", "failed", reason=str(e))
        return None
    except Exception as e:
        report.mark("__zip__", "failed", reason=f"ZIP 解析失败: {e}")
        return None
    failure: tuple[str, str] | None = None
    plan = ImportPlan()
    try:
        # ② 只查损坏：回填本来就会改文件、也允许删文件（Req 2.8），不按导出时 sha256 比对
        reader.verify_readable()
        manifest = reader.manifest
        files = manifest.get("files", [])
        # ②.5 模板↔数据错用校验（R3.5）：拿空白模板包覆盖已录入底稿等于清空数据
        mismatch = _check_manifest_mode(manifest, scenario) if scenario is not None else None
        if mismatch is not None:
            failure = ("__mode__", mismatch.message)
        else:
            # ③④ 写入目标只认当前项目的导入拓扑；包属于其他项目或底稿已重建 ⇒ 整包拒绝（R3）
            plan = align(files, await _load_topology(db, project_id, manifest), reader.list_files())
            reason = package_binding_failure(manifest, project_id, plan)
            if reason:
                failure = ("__project__", reason)
            else:
                by_code = {mf.get("sheet_code"): mf for mf in files}
                for item in plan.items:
                    if not item.missing:
                        payload = reader.get_file(item.zip_path)
                        item.unchanged = is_unchanged(by_code.get(item.sheet_code) or {}, payload)
    except ZipIntegrityError as e:
        failure = ("__integrity__", str(e))
    except BaseException:
        reader.close()
        raise
    if failure is not None:
        report.mark(failure[0], "failed", reason=failure[1])
        reader.close()
        return None
    return reader, plan


async def _preflight_writes(
    plan: ImportPlan, preflight: Callable[[str, str | None], Any] | None
) -> None:
    """Task 10 逐资源 gate preflight（Req 8.13/8.14/8.16/9），在任何快照与写入之前。

    显式任一资源被拒 ⇒ ExternalNotFound（404）整请求失败，不 fail-soft、不泄露存在性；worker
    re-gate 复用此路径。缺失与未修改的条目不会写入，不过门。
    """
    if preflight is None:
        return
    for item in plan.items:
        if item.missing or item.unchanged or not item.wp_id:
            continue
        await preflight(item.wp_id, item.sheet_code)


async def _classify(db: AsyncSession, plan: ImportPlan) -> tuple[WorkflowGate, dict[Any, Any]]:
    """⑤ 查询底稿工作流状态并按 WorkflowGate 分类（Req 9.1）。"""
    wp_ids = [item.wp_id for item in plan.items if item.wp_id]
    statuses = await _get_wp_statuses(db, wp_ids)
    gate = WorkflowGate()
    gate_items = [
        {"wp_id": uuid.UUID(item.wp_id), "status": statuses.get(item.wp_id, "")}
        for item in plan.items
        if item.wp_id
    ]
    return gate, gate.classify(gate_items)


def _mark_unlisted(report: ImportReport, plan: ImportPlan) -> None:
    """ZIP 中有、manifest 未登记的 xlsx 记 unlisted（Req 2.9）。"""
    for path in plan.unlisted_paths:
        report.sheets.append(
            SheetReport(sheet_code=path, status="unlisted", reason="ZIP 中存在但 manifest 未登记")
        )


# ---------------------------------------------------------------------------
# Public API: run
# ---------------------------------------------------------------------------


async def run(
    db: AsyncSession,
    project_id: str,
    zip_bytes: bytes | Path,
    strategy: ConflictStrategy = "overwrite",
    user: User | None = None,
    *,
    atomicity: AtomicityMode = AtomicityMode.PER_SHEET,
    progress: Any | None = None,
    preflight: Callable[[str, str | None], Any] | None = None,
    scenario: str | None = None,
) -> ImportReport:
    """正式批量导入：align → 门禁 → 快照 → 逐 sheet import → 报告 → 审计日志。

    Args:
        db: 数据库会话（service 只 flush 不 commit）
        project_id: 项目 UUID
        zip_bytes: 上传的 ZIP 文件字节流
        strategy: 冲突策略 "overwrite" / "fill-empty" / "reject"
        user: 操作用户（用于权限判断和审计日志）
        atomicity: 原子性策略 per-sheet / all-or-nothing
        progress: 可选进度回调（SSE 等）
        scenario: 目标场景键（`fill_back` / `refresh_edit`）。给出则校验 ZIP 的
            `manifest.mode` 与场景是否相符，不符**零写入**直接返回（R3.5）。
            为 `None` 时跳过该校验 ⇒ 既有调用方行为不变（additive）。

    Returns:
        ImportReport（dry_run=False）

    Requirements: 2.1, 2.2, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 3.5, 4.1, 4.2
    """
    report = ImportReport(strategy=strategy, dry_run=False)
    prepared = await _prepare(db, project_id, zip_bytes, report, scenario)
    if prepared is None:
        return report
    reader, plan = prepared
    try:
        await _execute(
            db, project_id, reader, plan, report,
            strategy=strategy, user=user, atomicity=atomicity, progress=progress, preflight=preflight,
        )
    finally:
        reader.close()
    return report


async def _execute(
    db: AsyncSession,
    project_id: str,
    reader: ZipReader,
    plan: ImportPlan,
    report: ImportReport,
    *,
    strategy: ConflictStrategy,
    user: User | None,
    atomicity: AtomicityMode,
    progress: Any | None,
    preflight: Callable[[str, str | None], Any] | None,
) -> None:
    """run() 的 ④.5~⑧：preflight → 门禁 → 快照 → 逐 sheet 导入 → 审计日志（只 flush）。"""
    await _preflight_writes(plan, preflight)
    gate, classifications = await _classify(db, plan)

    # 标记 blocked 状态
    for item in plan.items:
        wp_uuid = uuid.UUID(item.wp_id) if item.wp_id else None
        if wp_uuid and wp_uuid in classifications:
            cls = classifications[wp_uuid]
            if cls.classification == "blocked":
                item.blocked = True
                item.block_reason = cls.reason
            item.status = cls.status

    # ⑥ SnapshotGuard 快照（Req 2.4）
    user_id = user.id if user else uuid.UUID(int=0)
    project_uuid = uuid.UUID(project_id) if isinstance(project_id, str) else project_id

    snapshots: list[SnapshotRecord] = []
    writable_wp_ids = plan.writable_wp_ids
    if writable_wp_ids:
        snapshots = await SnapshotGuard.snapshot(
            db,
            writable_wp_ids,
            project_id=project_uuid,
            user_id=user_id,
        )
        report.snapshots = [
            {"wp_id": str(s.wp_id), "snapshot_id": str(s.snapshot_id)}
            for s in snapshots
        ]

    # 每张底稿上已导入成功的页签：多张页签落同一科目主底稿时，一张失败按整张底稿回滚，这些要如实改报
    imported: dict[str, list[SheetReport]] = {}

    # ⑦ 按拓扑顺序逐 sheet 导入（Req 2.1, 2.2）
    try:
        for item in plan.topo_order():
            # missing 文件跳过（Req 2.8）
            if item.missing:
                report.mark(item.sheet_code, "missing", reason="ZIP 中缺少对应文件")
                if progress:
                    _tick_progress(progress)
                continue

            # 与导出时一致的文件不写库、不改状态（R2.3）：回填没动过的表不能覆盖库里此后的修改
            if item.unchanged:
                report.mark(item.sheet_code, "unchanged", reason=UNCHANGED_REASON)
                if progress:
                    _tick_progress(progress)
                continue

            # blocked 底稿跳过（Req 9.1）
            if item.blocked:
                report.mark(
                    item.sheet_code,
                    "blocked_by_status",
                    reason=item.block_reason,
                )
                if progress:
                    _tick_progress(progress)
                continue

            # under_review → 尝试回退为编制中（Req 4.3 / 9.2）
            wp_uuid = uuid.UUID(item.wp_id) if item.wp_id else None
            if wp_uuid and wp_uuid in classifications:
                cls = classifications[wp_uuid]
                if cls.classification == "revert_needed" and user:
                    reverted = await gate.revert_if_under_review(db, wp_uuid, user)
                    if not reverted:
                        # 无编制权限 → 不改状态不写入（Req 9.3）
                        report.mark(
                            item.sheet_code,
                            "blocked_by_status",
                            reason="under_review_no_permission",
                        )
                        if progress:
                            _tick_progress(progress)
                        continue

            # 从 ZIP 中读取 xlsx
            try:
                xlsx_bytes = reader.get_file(item.zip_path)
            except KeyError:
                report.mark(item.sheet_code, "missing", reason=f"ZIP 中无文件: {item.zip_path}")
                if progress:
                    _tick_progress(progress)
                continue

            # 调用 import_tab（Req 2.1）
            try:
                result = await import_tab(
                    db,
                    item.wp_id,
                    item.api_prefix,
                    item.sheet_code,
                    xlsx_bytes,
                    strategy,
                )
                report.merge(item.sheet_code, result)
                if result.status != "failed":
                    imported.setdefault(item.wp_id, []).append(report.sheets[-1])

                # 失败处理
                if result.status == "failed":
                    if atomicity == AtomicityMode.ALL_OR_NOTHING:
                        # all-or-nothing → 全量回滚
                        raise FatalImportError(
                            f"sheet '{item.sheet_code}' 导入失败（all-or-nothing 模式）"
                        )
                    else:
                        # per-sheet → 回滚该 wp 的快照
                        _snap = _find_snapshot(snapshots, item.wp_id)
                        if _snap:
                            await SnapshotGuard.rollback_single(
                                db,
                                _snap,
                                project_id=project_uuid,
                                user_id=user_id,
                            )
                            _mark_rolled_back_with(imported.pop(item.wp_id, []), item.sheet_code)

            except FatalImportError:
                raise  # 重新抛出触发回滚

            except KeyError as e:
                # api_prefix 未注册（no_adapter）
                report.mark(item.sheet_code, "skipped", reason=f"no_adapter: {e}")

            except Exception as e:
                # 单 sheet 失败记入报告（fail-soft, Req 2.7）
                logger.warning(
                    "BulkImport: sheet %s import failed: %s",
                    item.sheet_code,
                    e,
                    exc_info=True,
                )
                report.sheets.append(
                    SheetReport(
                        sheet_code=item.sheet_code,
                        status="failed",
                        errors=[str(e)],
                    )
                )

                if atomicity == AtomicityMode.ALL_OR_NOTHING:
                    raise FatalImportError(
                        f"sheet '{item.sheet_code}' 导入异常（all-or-nothing 模式）"
                    ) from e
                else:
                    # per-sheet → 回滚该 wp 的快照
                    _snap = _find_snapshot(snapshots, item.wp_id)
                    if _snap:
                        await SnapshotGuard.rollback_single(
                            db,
                            _snap,
                            project_id=project_uuid,
                            user_id=user_id,
                        )
                        _mark_rolled_back_with(imported.pop(item.wp_id, []), item.sheet_code)

            if progress:
                _tick_progress(progress)

    except FatalImportError:
        # 回滚到导入前快照（Req 2.4 / 6.2）
        if snapshots:
            await SnapshotGuard.rollback(
                db,
                snapshots,
                project_id=project_uuid,
                user_id=user_id,
            )
        report.mark_all_rolled_back()

    _mark_unlisted(report, plan)

    # ⑧ 审计日志（Req 4.2）
    if user:
        await _write_import_audit_log(db, user, project_id, report)

    await db.flush()


def _mark_rolled_back_with(sheets: list[SheetReport], failed_code: str) -> None:
    """同一底稿此前导入成功的页签随整张底稿回滚了：报告改为失败并写明原因（spec trim-review-residual-fixes R3.3）。"""
    for sheet in sheets:
        sheet.status = "failed"
        sheet.errors.append(f"同一底稿的 {failed_code} 导入失败，已随整张底稿回滚到导入前，请修正后重新导入")


# ---------------------------------------------------------------------------
# Helper: find snapshot by wp_id
# ---------------------------------------------------------------------------


def _find_snapshot(
    snapshots: list[SnapshotRecord], wp_id: str
) -> SnapshotRecord | None:
    """根据 wp_id 查找对应的快照记录。"""
    try:
        wp_uuid = uuid.UUID(wp_id)
    except (ValueError, TypeError):
        return None
    for snap in snapshots:
        if snap.wp_id == wp_uuid:
            return snap
    return None


# ---------------------------------------------------------------------------
# Helper: progress tick
# ---------------------------------------------------------------------------


def _tick_progress(progress: Any) -> None:
    """安全调用进度回调。"""
    try:
        if callable(getattr(progress, "tick", None)):
            progress.tick()
    except Exception:
        pass
