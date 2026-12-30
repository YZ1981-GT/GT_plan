"""附注 API 路由

覆盖：
- POST /api/disclosure-notes/generate — 生成附注初稿
- GET  /api/disclosure-notes/{project_id}/{year} — 获取附注目录树
- GET  /api/disclosure-notes/{project_id}/{year}/{note_section} — 获取章节详情
- PUT  /api/disclosure-notes/{id} — 更新附注章节
- POST /api/disclosure-notes/{project_id}/{year}/validate — 执行附注校验
- GET  /api/disclosure-notes/{project_id}/{year}/validation-results — 获取校验结果
- PUT  /api/disclosure-notes/findings/{validation_id}/confirm — 确认校验发现

Validates: Requirements 4.1-4.11, 5.1-5.5
"""

from __future__ import annotations

import logging
from typing import Any, Literal
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user, require_project_access, get_user_scope_cycles, require_role
from app.services.note_edit_gate import (
    assert_note_edit_access,
    assert_note_edit_access_for_object,
    require_note_edit_access,
)
from app.models.audit_platform_schemas import EventPayload, EventType
from app.models.note_export_schemas import NoteWordExportRequest
from app.models.core import User
from app.routers.deliverable import _guard_action
from app.services.deliverable_permissions import DeliverableAction
from app.models.report_models import DisclosureNote
from app.models.report_schemas import (
    DisclosureNoteDetail,
    DisclosureNoteGenerateRequest,
    DisclosureNoteUpdate,
    NoteValidationFindingConfirm,
)
from app.services.custom_query.ownership_guard import (  # noqa: F401  (见下)
    OwnershipGuard,
    ownership_guard,
)

# ``OwnershipGuard`` 看似未使用（实际调用走单例 ``ownership_guard``），但**必须**留在本模块
# 命名空间里：归属守卫的测试替身是 patch 类方法
# （``app.routers.disclosure_notes.OwnershipGuard.assert_target_accessible``）。
# 删掉这个名字，替身就打不上，越权用例会静默变成「真去查库」。
from app.services.disclosure_engine import DisclosureEngine
from app.services.disclosure_mutation_coordinator import (
    DisclosureMutationCoordinator,
    mutation_fingerprint,
)
from app.services.note_edit_stamp import stamp_note_edit, stamp_section_edit
from app.services.note_validation_engine import NoteValidationEngine

logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/api/disclosure-notes",
    tags=["disclosure-notes"],
)


#: 请求头名：客户端可传稳定 mutation_id 实现重试幂等
MUTATION_ID_HEADER = "X-Mutation-Id"


def _mutation_id(supplied: str | None) -> str:
    """取客户端提供的 mutation_id，缺省则生成一个 UUID4。

    幂等键。客户端重试时带同一个值 → 同一份最终响应，业务只执行一次
    （见 ``DisclosureMutationCoordinator``）。不传则每次都是新请求。
    """
    return supplied or str(uuid4())

def _coordinator(
    db: AsyncSession,
    *,
    project_id: UUID,
    mutation_id: str | None,
    operation: str,
    payload: Any,
) -> DisclosureMutationCoordinator:
    """构造 mutation 协调器（五个写端点共用一处，避免各写一遍指纹/幂等键）。

    ``fingerprint`` 把「同一 mutation_id 被不同请求复用」变成 409 而不是静默返回上一次
    的响应 —— 否则客户端换了内容却拿到旧结果，看起来像保存成功了。
    """
    return DisclosureMutationCoordinator(
        db,
        project_id=project_id,
        mutation_id=_mutation_id(mutation_id),
        fingerprint=mutation_fingerprint(operation, payload),
    )


async def _assert_object_project_access(
    db: AsyncSession,
    current_user: User,
    *,
    id_column,
    project_column,
    object_id: UUID,
    not_found_detail: str,
    min_permission: str = "readonly",
    missing_ok: bool = False,
) -> UUID | None:
    """按对象主键反查所属项目并鉴权，返回 project_id。

    用于路径里**只有对象 id**（note_id / validation_id）、拿不到 project_id 的端点：
    ``require_project_access`` 这个依赖从**路径/查询参数**取 project_id，对它们要么完全
    不生效，要么更糟 —— 把 ``project_id`` 变成一个**查询参数**，于是调用方可以传一个
    自己有权的项目，却对另一个项目的对象动手（门禁校验了无关对象）。

    顺序固定为「**最小反查 → 鉴权 → 才读业务数据**」：只 SELECT 一列 project_id，
    鉴权不过直接 403，不触达任何业务内容。

    ``missing_ok=True`` 时对象不存在返回 ``None`` 而不抛 404 —— 给那些**契约上恒返回
    200 + error 字段**的端点用（如 ``trace_cell`` 的 ``note_not_found``，是刻意的前端
    友好降级）。对象不存在意味着没有任何项目数据可泄露，跳过门禁是安全的。
    """
    project_id = (
        await db.execute(sa.select(project_column).where(id_column == object_id))
    ).scalar_one_or_none()
    if project_id is None:
        if missing_ok:
            return None
        raise HTTPException(status_code=404, detail=not_found_detail)
    await assert_project_permission(db, current_user, project_id, min_permission)
    return project_id


async def _assert_note_project_access(
    db: AsyncSession,
    current_user: User,
    note_id: UUID,
    min_permission: str = "readonly",
    *,
    missing_ok: bool = False,
) -> UUID | None:
    """按 note_id 反查所属项目并鉴权。"""
    return await _assert_object_project_access(
        db,
        current_user,
        id_column=DisclosureNote.id,
        project_column=DisclosureNote.project_id,
        object_id=note_id,
        not_found_detail="附注章节不存在",
        min_permission=min_permission,
        missing_ok=missing_ok,
    )

# ---------------------------------------------------------------------------
# Sprint 4 Task 4.4 — NoteFormatConfig 排版规范端点
# ---------------------------------------------------------------------------


@router.get("/format-config")
async def get_format_config(
    current_user: User = Depends(get_current_user),
):
    """致同附注 Word 排版规范单一真源（21 项参数）.

    Spec: .kiro/specs/disclosure-note-full-revamp/ Sprint 4 Task 4.4 (R5.2)

    返回 ``DEFAULT_GT_FORMAT`` 的序列化结果，前端 ``useNoteFormatConfig``
    拉取后注入 CSS 变量。无项目 / 年度参数（全局规范，与项目无关）。
    """
    from app.services.note_format_config import DEFAULT_GT_FORMAT

    return {
        "format_config": DEFAULT_GT_FORMAT.to_dict(),
        "css_variables": DEFAULT_GT_FORMAT.to_css_variables(),
        "field_count": len(DEFAULT_GT_FORMAT.field_names()),
    }


async def _run_validation_best_effort(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    template_type: str | None = None,
) -> dict | None:
    """生成/刷新/同步后自动跑一次附注校验并落库（P0-4，fail-open）。

    历史上校验只有用户手点「✅校验」才跑，导致 ``note_validation_results`` 长期 0 行、
    11 个 executor 与 760/187 条预设全部空转。此处在写操作成功后补跑一次，
    任何异常一律吞掉（回滚校验事务，不影响已提交的主操作）。

    Returns: 校验摘要 dict（供响应 additive 携带）或 None（跳过/失败）。
    """
    from app.services.note_readiness_service import run_validation_best_effort

    return await run_validation_best_effort(db, project_id, year, template_type)


async def _run_validation_isolated(
    project_id: UUID,
    year: int,
    template_type: str | None = None,
) -> dict | None:
    """在**独立 session** 上跑 best-effort 校验（不碰请求事务）。

    ``run_validation_best_effort`` 自己会 commit。若让它复用请求 session，一次 mutation
    就会产生两次 commit —— ``DisclosureMutationCoordinator`` 的「一次 mutation 一次事务
    边界」被破坏（主操作提前落库，后续失败再也回滚不了）。附带的旁路校验本就不该占用
    主事务，故给它自己的 session。

    fail-open：拿不到 session / 校验失败一律返回 None，不影响已提交的主操作。
    """
    try:
        from app.core.database import async_session

        async with async_session() as session:
            return await _run_validation_best_effort(
                session, project_id, year, template_type
            )
    except Exception as err:  # pragma: no cover - 旁路能力，不阻断主流程
        logger.warning("独立事务补跑附注校验失败（不影响主操作）: %s", err)
        return None


@router.post("/generate")
async def generate_notes(
    data: DisclosureNoteGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    mutation_id: str | None = Header(default=None, alias=MUTATION_ID_HEADER),
):
    """生成附注初稿。

    project_id 在请求体里 ⇒ 门禁走函数体形态 ``assert_note_edit_access``（依赖注入取不到 body）。
    事务边界、幂等与「commit 成功后才发事件」由 ``DisclosureMutationCoordinator`` 统一保证。
    """
    from app.services.prerequisite_checker import PrerequisiteChecker

    await assert_note_edit_access(db, current_user, data.project_id, consol_lock=True)

    async def _mutate() -> dict[str, Any]:
        check = await PrerequisiteChecker().check(
            db, data.project_id, data.year, "generate_notes"
        )
        if not check["ok"]:
            raise HTTPException(status_code=400, detail=check)

        # 附注模板口径与生成引擎共用 wizard basic_info 单一来源，避免路由读 projects.template_type、
        # 编辑器与引擎读 wizard_state 而出现同一项目两种口径。
        requested_template_type = data.template_type
        engine = DisclosureEngine(db)
        effective_template_type = await engine._get_active_template_type(data.project_id)
        if effective_template_type != requested_template_type:
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": "NOTE_TEMPLATE_TYPE_CONFLICT",
                    "message": (
                        f"项目附注模板为 {effective_template_type}，本次请求为 {requested_template_type}；"
                        "请刷新项目配置后重试"
                    ),
                },
            )
        try:
            results = await engine.generate_notes(
                data.project_id,
                data.year,
                data.template_type,
                evaluate_formulas=not data.defer_formulas,
            )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"附注生成失败: {str(e)}")
        generated_sections = [
            str(item.get("note_section") or "") for item in results
            if isinstance(item, dict) and item.get("note_section")
        ]
        if generated_sections:
            from app.services.stale_state import StaleSource, mark_note_stale
            await mark_note_stale(
                db, data.project_id, year=data.year, sections=generated_sections,
                source=StaleSource.NOTE_GENERATE_PENDING,
            )
        return {
            "message": "附注生成成功",
            "note_count": len(results),
            "notes": results,
            "formulas_deferred": data.defer_formulas,
            # 写入归属被拒的格：生成合并没有改写公式推送写定的格（spec formula-writer-ownership-and-stale §13）
            "blocked_writes": engine.blocked_writes,
        }

    def _event(_response: dict[str, Any]) -> EventPayload:
        return EventPayload(
            event_type=EventType.NOTE_SECTION_SAVED,
            project_id=data.project_id,
            year=data.year,
            extra={
                "action": "generate",
                "template_type": data.template_type,
                "formulas_deferred": data.defer_formulas,
            },
        )

    result = await _coordinator(
        db,
        project_id=data.project_id,
        mutation_id=mutation_id,
        operation="disclosure.generate",
        payload=data,
    ).execute(_mutate, _event)

    # P0-4（附注联动复盘）：生成成功后补跑一次校验并落库，让 findings 在附注树上可见
    # （历史 note_validation_results 长期 0 行 = 校验能力空转）。fail-open。
    #
    # 必须在 coordinator 提交**之后**、且在**独立 session** 上跑：它自身会 commit，
    # 放进 _mutate 或复用请求 session 都会让一次 mutation 出现两次提交 —— 单一事务边界
    # 被破坏，后续失败再也回滚不了已生成的附注。
    # validation 也不进 coordinator 缓存的幂等响应（重放时重新跑，属期望行为）。
    result["validation"] = await _run_validation_isolated(
        data.project_id, data.year, data.template_type,
    )
    return result


@router.get("/{project_id}/{year}")
async def get_notes_tree(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """获取附注目录树"""
    engine = DisclosureEngine(db)
    tree = await engine.get_notes_tree(project_id, year)
    if not tree:
        raise HTTPException(status_code=404, detail="附注数据不存在，请先生成附注")

    # scope_cycles 过滤：受限成员只看有效范围内循环对应的附注章节；范围为空或对不上任何章节 ⇒ 空
    # （原先对不上章节时不过滤 = 全部放行；spec procedure-trim-generation-delegation-chain 需求 5）
    scope_cycles = await get_user_scope_cycles(current_user, project_id, db)
    if scope_cycles is not None:
        from app.services.mapping_service import get_sections_by_cycles
        allowed_sections = await get_sections_by_cycles(project_id, scope_cycles)
        tree = [n for n in tree if n.get("note_section") in allowed_sections]

    # P0-4（附注联动复盘）：树节点携带最新一次校验的 findings 计数（additive），
    # 使 error/warning 能直接打点在左侧章节树上，而不必点进右侧面板才看到。fail-open。
    try:
        from app.services.note_readiness_service import latest_findings_by_section

        findings_map, _validated_at = await latest_findings_by_section(db, project_id, year)
        if findings_map:
            for node in tree:
                f = findings_map.get(node.get("note_section") or "")
                if f:
                    node["findings"] = {
                        "error": f.get("error", 0),
                        "warning": f.get("warning", 0),
                    }
    except Exception as err:  # pragma: no cover — 附加信息失败不影响树
        logger.warning("attach findings to notes tree skipped: %s", err)

    return tree


@router.get("/{project_id}/{year}/readiness")
async def get_notes_readiness(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """附注「披露同步 / 校验就绪度」看板（只读，附注联动复盘 P0-1）。

    回答审计师最需要的三个问题：
    - 哪些章节**应由底稿维护但从未同步过**（``needs_sync``，实测生产 0 条同步记录）
    - 哪些章节**没有数据**（``has_data=false``，与 Word 导出同一 helper 判定）
    - 哪些章节**有校验问题 / 上游已变更**（``findings`` / ``is_stale``）

    ``wp_ids`` / ``wp_sheet`` 供前端直接跳转到对应底稿披露 sheet。
    """
    from app.services.note_readiness_service import build_readiness

    data = await build_readiness(db, project_id, year)

    # scope_cycles 过滤（与目录树一致：受限成员只看有效范围内循环的章节，空范围 ⇒ 空）
    scope_cycles = await get_user_scope_cycles(current_user, project_id, db)
    if scope_cycles is not None:
        from app.services.mapping_service import get_sections_by_cycles

        allowed_sections = await get_sections_by_cycles(project_id, scope_cycles)
        data["sections"] = [
            s for s in data["sections"] if s.get("note_section") in allowed_sections
        ]
    return data


@router.put("/{project_id}/formula-gray")
async def set_formula_gray(
    project_id: UUID,
    body: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_role(["admin", "partner", "signing_partner", "manager"])
    ),
):
    """设置项目级附注公式灰度开关。

    Body: {"enabled": true/false}
    写入 project.wizard_state["disclosure_note_formula_enabled"]。
    权限：manager+，且须是本项目 edit 级成员（角色门不含项目维度 —— 原先任一经理 / 合伙人都能改任意项目的
    附注公式开关，spec formula-governance-coverage-closure R1.7）。

    Validates: Requirements 5.1, 6.1
    """
    from sqlalchemy.orm.attributes import flag_modified
    from app.models.core import Project

    await assert_project_permission(db, current_user, project_id, "edit")
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        raise HTTPException(status_code=400, detail="body.enabled must be boolean")

    result = await db.execute(
        sa.select(Project).where(
            Project.id == project_id,
            Project.is_deleted == sa.false(),
        )
    )
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    ws = dict(project.wizard_state) if project.wizard_state else {}
    ws["disclosure_note_formula_enabled"] = enabled
    project.wizard_state = ws
    flag_modified(project, "wizard_state")

    await db.flush()
    # 平台约定「service 只 flush、router 端点显式 commit」（get_db 只 close 不 commit，
    # 去掉这行 = 写入静默丢失）。不走 DisclosureMutationCoordinator 的理由：本端点只写
    # project.wizard_state 一个 bool（非附注域数据），无并发冲突面、无事件联动，
    # 同值重复写天然幂等。
    await db.commit()

    return {
        "project_id": str(project_id),
        "disclosure_note_formula_enabled": enabled,
        "message": f"附注公式灰度已{'启用' if enabled else '关闭'}",
    }


@router.get("/{project_id}/{year}/linkage-gaps")
async def get_linkage_gaps(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """只读诊断：列出「有报表↔附注勾稽但无写值 linkage」的章节（spec R5 / Task 5.1）。

    委托 ``ReportNoteLinkage.diagnose_missing_write_linkage``，仅呈现不修改任何数据。
    按决策 1（报表↔附注只校验不写值），``cells_updated=0`` 是正确行为；本端点把
    「需人工评估是否逐节增量维护 linkage」的章节显性化，**不自动填 linkage**。
    """
    from app.models.report_models import DisclosureNote
    from app.services.report_note_linkage import ReportNoteLinkage

    notes = (
        (
            await db.execute(
                sa.select(DisclosureNote).where(
                    DisclosureNote.project_id == project_id,
                    DisclosureNote.year == year,
                    DisclosureNote.is_deleted == sa.false(),
                )
            )
        )
        .scalars()
        .all()
    )
    try:
        gaps = ReportNoteLinkage().diagnose_missing_write_linkage(list(notes))
    except Exception:  # pragma: no cover - 诊断 fail-open 不阻断
        gaps = []
    return {"project_id": str(project_id), "year": year, "gaps": gaps, "count": len(gaps)}


@router.post("/{project_id}/{year}/pull-from-workpapers")
async def pull_from_workpapers(
    project_id: UUID,
    year: int,
    note_section: str | None = None,
    phase: Literal["all", "prepare", "push"] = Query(
        "all", description="prepare=只准备离屏上下文；push=披露明细写入后推审定主表；all=兼容旧一步式调用",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_note_edit_access(consol_lock=False)),
):
    """附注从底稿取数（「🔄 刷新 / 🔁 全部刷新 / 📝 生成附注」前调用；spec note-pull-header-formula-closure R2）。

    按项目准则（国企 / 上市）找到章节对应的底稿，执行公式推送：试算表审定数（过完调整分录）→ 底稿披露项 → 附注
    主表（规则 = 公式管理「📤 公式推送」页的有效规则；人工 / 锁定格保留，已确认附注不改写）。已由底稿同步过的章节补
    ``_source=workpaper``。传 ``note_section`` 只处理该章节，不传处理本准则全部有底稿映射的章节。

    返回 ``{synced, skipped, skipped_never_synced, push: {ran, error, written, kept, skipped, warnings},
    sections: [{section, wp_codes, written, kept, skipped, reasons}]}``。
    """
    from app.services.note_workpaper_pull_service import pull_sections

    try:
        result = await pull_sections(
            db, project_id, year, sections=[note_section] if note_section else None,
            user_id=current_user.id, phase=phase,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await db.commit()
    return result


@router.post("/{project_id}/{year}/refresh-from-disclosure")
async def refresh_from_disclosure(
    project_id: UUID,
    year: int,
    wp_code: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """底稿披露表 → 附注的同步状态（只读）。

    - 传 wp_code：该底稿对应章节；不传：全部有映射的章节
    - 按项目 template_type 只看本准则（国企 / 上市）的章节

    逐章节回 ``synced``（已从披露表同步，行数 + 时间）/ ``not_synced``（尚未同步：数据来自模板取数或公式推送）/
    ``not_found``。2026-10-26 起不再先跑后端 builder 写附注：builder 与前端披露 Tab 不是同一口径（D2 账龄期末恒 0、
    标准 builder 只产出一张两行表），写进去的是错数（spec note-pull-header-formula-closure R1）。
    """
    from app.models.core import Project
    from app.services.note_disclosure_refresh_service import (
        refresh_all_notes,
        refresh_note_from_disclosure,
    )

    project = await db.get(Project, project_id)
    variant = (project.template_type if project else None) or None
    if wp_code:
        return await refresh_note_from_disclosure(db, project_id, year, wp_code, variant=variant)
    return await refresh_all_notes(db, project_id, year, variant=variant)


@router.get("/{project_id}/{year}/wp-sync-status")
async def get_wp_sync_status(
    project_id: UUID,
    year: int,
    wp_code: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """某底稿对应附注章节的同步状态（只读，附注联动复盘 P0-2）。

    供底稿披露 sheet 顶部统一状态条使用：告诉审计师"本页披露表是否已同步到附注、
    上次同步于何时"。映射真源 = ``note_workpaper_sync_registry.json``。

    Returns::

        {"wp_code": "D1", "variants": [
            {"variant": "listed", "note_section": "五、4", "exists": true,
             "last_sync_at": "...", "last_sync_source": "workpaper", "has_data": true}
        ]}
    """
    from app.services.note_content_utils import note_has_data
    from app.services.note_readiness_service import _load_registry_entries, registry_sections

    code = (wp_code or "").strip().upper()
    entry = next(
        (e for e in _load_registry_entries() if str(e.get("wp_code", "")).upper() == code),
        None,
    )
    if entry is None:
        return {"wp_code": code, "variants": []}

    sections = [
        (variant, section)
        for variant in ("listed", "soe")
        for section in registry_sections(entry, variant)
    ]
    if not sections:
        return {"wp_code": code, "variants": []}

    notes = (
        (
            await db.execute(
                sa.select(DisclosureNote).where(
                    DisclosureNote.project_id == project_id,
                    DisclosureNote.year == year,
                    DisclosureNote.is_deleted == sa.false(),
                    DisclosureNote.note_section.in_([section for _variant, section in sections]),
                )
            )
        )
        .scalars()
        .all()
    )
    by_section = {n.note_section: n for n in notes}

    variants = []
    for variant, section in sections:
        n = by_section.get(section)
        variants.append(
            {
                "variant": variant,
                "note_section": section,
                "exists": n is not None,
                "last_sync_at": n.last_sync_at.isoformat() if (n and n.last_sync_at) else None,
                "last_sync_source": (n.last_sync_source if n else None),
                "has_data": bool(note_has_data(n)) if n else False,
            }
        )
    return {"wp_code": code, "variants": variants}


@router.get("/{project_id}/{year}/validation-results")
async def get_validation_results(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """获取最新校验结果。

    `get_latest_results` 返回 `{project_id,year,total_rules,passed,failed,findings}`
    结构化 dict。尚未校验或本次校验 0 规则/0 发现（result 为 None）时，返回空结果
    （200，findings=[]），前端显示"未发现问题"而非把 404 冒泡崩溃整页。
    """
    engine = NoteValidationEngine(db)
    result = await engine.get_latest_results(project_id, year)
    if result is None:
        return {
            "project_id": str(project_id),
            "year": year,
            "total_rules": 0,
            "passed": 0,
            "failed": 0,
            "findings": [],
        }
    return result


# ---------------------------------------------------------------------------
# Sprint 2 Task 2.3 — CellTrace 溯源链端点（R3.1 验收 22）
# ---------------------------------------------------------------------------


@router.get("/{note_id}/cells/{row_idx}/{col_idx}/trace")
async def trace_cell(
    note_id: UUID,
    row_idx: int,
    col_idx: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    table_index: int = 0,
):
    """单元格溯源：返回 binding 元数据 + 公式展开 + 命中数据行采样.

    Spec:   .kiro/specs/disclosure-note-full-revamp/ Sprint 2 Task 2.3
    Design: D5 CellTrace 溯源链 端点 schema
    Reqs:   R3.1 验收 22

    返回示例：
    ```json
    {
      "binding": {"source": "trial_balance", "field": "audited_amount",
                  "account_codes": ["1601","1602"], "agg": "sum"},
      "formula_resolved": "=SUM(TB('1601','audited_amount'), TB('1602','audited_amount'))",
      "computed_value": 1234.56,
      "evidence": {
        "trial_balance_rows": [{"account_code": "1601", "audited": 600.0, ...}],
        "ledger_sample": [],
        "aux_balance_sample": []
      },
      "computed_at": "2026-..."
    }
    ```

    错误语义（始终 200 + ``error`` 字段，前端友好降级）：
      - ``note_not_found``           — note_id 不存在
      - ``cell_index_out_of_range``  — row_idx / col_idx 越界
      - ``no_binding``               — cell_meta 缺 binding_id
      - ``binding_not_found``        — 反查 binding 失败
    """
    # ── 项目归属门禁（防 IDOR）─────────────────────────────────────────────
    # 本端点只给 note_id，路径里没有 project_id，故 require_project_access 这个依赖
    # 用不上（它从路径/查询参数取 project_id）。改为「**最小反查 → 鉴权 → 才读业务
    # 数据**」：只 SELECT 一列 project_id，403 之前不触达任何附注内容或试算表证据。
    # 此前无任何门禁：拿到任意 note_id 即可读别的项目的溯源链（含证据行采样）。
    project_id = (
        await db.execute(
            sa.select(DisclosureNote.project_id).where(DisclosureNote.id == note_id)
        )
    ).scalar_one_or_none()
    if project_id is None:
        # 契约是「恒 200 + error 字段」的前端友好降级，不能改成 404；
        # note 不存在也就没有任何项目数据可泄露。
        return {"error": "note_not_found", "note_id": str(note_id)}

    await ownership_guard.assert_target_accessible(
        user=current_user, project_id=project_id, db=db
    )

    engine = DisclosureEngine(db)
    return await engine.trace_cell(note_id, row_idx, col_idx, table_index=table_index)


@router.get("/{project_id}/{year}/section-numbers")
async def get_section_numbers(
    project_id: UUID,
    year: int,
    scope: str = Query("both", description="standalone/consolidated/both"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """获取附注章节编号映射（供前端渲染序号）。

    返回 {note_section: rendered_number} 映射，如 {"五、1": "1", "五、2": "2"}.
    规则：按章节前缀分组，组内连续编号；若组内仅 1 个条目则不编号。
    """
    from app.models.core import Project
    from app.services.note_section_numbering import compute_section_numbers
    from app.services.note_section_catalog import normalize_template_type

    engine = DisclosureEngine(db)
    tree = await engine.get_notes_tree(project_id, year)
    if not tree:
        return {}

    proj = (
        await db.execute(
            sa.select(Project.template_type, Project.report_scope).where(
                Project.id == project_id,
                Project.is_deleted == sa.false(),
            )
        )
    ).one_or_none()
    template_type = normalize_template_type(proj[0] if proj else "soe")
    effective_scope = scope if scope in ("standalone", "consolidated", "both") else "both"
    if effective_scope == "both" and proj and proj[1]:
        effective_scope = proj[1]

    return compute_section_numbers(
        tree,
        report_scope=effective_scope,
        template_type=template_type,
        skip_empty=True,
    )


@router.get("/{project_id}/{year}/{note_section}/prior-year")
async def get_prior_year_note(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """获取上年同一附注章节数据，用于前端双列对比。"""
    engine = DisclosureEngine(db)
    data = await engine.get_prior_year_data(project_id, year, note_section)
    return data or {"year": year - 1, "table_data": None, "text_content": None}


@router.get("/{project_id}/{year}/{note_section}/cell-sources")
async def get_cell_sources(
    project_id: UUID,
    year: int,
    note_section: str,
    row: int = Query(..., ge=0, description="行（投影表为底稿子表的来源行号）"),
    col: int = Query(0, ge=0, description="数据列（不含标签列）"),
    table_index: int = Query(0, ge=0, description="存储表序号（投影表按 sub_table_key 定位）"),
    sub_table_key: str | None = Query(None, max_length=200),
    value_key: str | None = Query(None, max_length=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """单元格最终来源诊断（只读，spec note-chain-followup-optimizations R2）：最终来源、逐层说明与冲突。"""
    from app.services.note_cell_sources import diagnose_cell

    try:
        return await diagnose_cell(db, project_id, year, note_section, table_index=table_index, row=row, col=col,
                                   sub_table_key=sub_table_key, value_key=value_key)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# 静态 deleted / formula-health 必须先于 note_section 通配路由注册，否则会被当成章节编号。

@router.get("/{project_id}/{year}/deleted")
async def list_deleted_sections(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """列出已软删除的附注章节，供恢复使用。"""
    result = await db.execute(
        sa.select(DisclosureNote).where(
            DisclosureNote.project_id == project_id,
            DisclosureNote.year == year,
            DisclosureNote.is_deleted == sa.true(),
        ).order_by(DisclosureNote.sort_order)
    )
    notes = result.scalars().all()
    return [
        {"id": str(n.id), "note_section": n.note_section, "section_title": n.section_title}
        for n in notes
    ]

@router.get("/{project_id}/{year}/formula-health")
async def formula_health(
    project_id: UUID,
    year: int,
    template_type: str = "soe",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """附注公式/校验管线健康度诊断（只读，不跑规则、不写库）。

    把"哪些管线真正生效 / 哪些休眠"显性化（P0-B）：附注 binding/inline 规则/report
    绑定计数 + preset 规则数 + linkage 配置条目 + 三条管线激活标志。
    """
    if template_type not in ("soe", "listed"):
        raise HTTPException(status_code=400, detail="template_type 必须是 soe 或 listed")
    engine = NoteValidationEngine(db)
    health = await engine.diagnose_formula_health(
        project_id, year, template_type=template_type
    )
    # 附加只读诊断（spec disclosure-note-formula-data-population Task 5.1）：
    # 「有报表↔附注勾稽但无写值 linkage」的章节 —— cells_updated=0 属正确行为
    # （决策 1：报表↔附注只做校验不做写值），此处只呈现不写入。fail-open。
    try:
        from app.services.report_note_linkage import ReportNoteLinkage

        notes = (
            (
                await db.execute(
                    sa.select(DisclosureNote).where(
                        DisclosureNote.project_id == project_id,
                        DisclosureNote.year == year,
                        DisclosureNote.is_deleted == sa.false(),
                    )
                )
            )
            .scalars()
            .all()
        )
        missing = ReportNoteLinkage().diagnose_missing_write_linkage(list(notes))
        if isinstance(health, dict):
            health["missing_write_linkage"] = missing
            health["missing_write_linkage_count"] = len(missing)
    except Exception as err:  # pragma: no cover — 诊断失败不影响健康度主体
        logger.warning("formula_health: linkage diagnose failed: %s", err)
    return health


@router.get("/{project_id}/{year}/{note_section}")
async def get_note_detail(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """获取指定附注章节详情"""
    engine = DisclosureEngine(db)
    note = await engine.get_note_detail(project_id, year, note_section)
    if note is None:
        raise HTTPException(status_code=404, detail="附注章节不存在")
    detail = DisclosureNoteDetail.model_validate(note)
    # 跨会话 CAS（2026-11-26 穿透复盘 P0）：摘要按**库中原始值**（投影/表头派生/读时增强
    # 之前）计算 —— 它是服务端发给前端的不透明编辑起点 token，前端 GET 后原样随 PUT 回传，
    # 服务端锁内按同一口径（原始值）重算比对。投影后的 table_data 形态差异不参与比对。
    from app.services.note_content_digest import note_content_digest

    detail.content_digest = note_content_digest(note.text_content, note.table_data)
    # 读时投影（不写库）：workpaper 来源记录把 sub_table_data + _sub_table_columns 投影为
    # 可渲染 _tables，供附注模块/Word 忠实呈现源模板表样（spec disclosure-table-sync-convergence
    # Req6.1，Property7）。非 workpaper 来源返回 None → 不投影，沿用既有 _tables/rows（Req6.2）。
    try:
        from app.services.note_sub_table_projector import project_sub_tables

        projected = project_sub_tables(detail.table_data)
        if projected and detail.table_data is not None:
            # 读时回填 TAB 编制提示：投影只认推送来的业务数据，模板 `tables[].guidance`
            # 不在同步载荷里 → 项目一旦同步过，附注 TAB 提示就永久变空（实测 §八、31）。
            # 这里按 (source_template, note_section, 表名) 把模板 guidance 贴回来，不写库。
            from app.services.note_table_guidance import carry_template_guidance

            # 用已 model_validate 的 detail 取值，**不要**从 ORM 对象取 ——
            # 异步会话下对未加载属性取值会触发 MissingGreenlet，异常被下面的
            # except 吞掉后连 `_tables` 都不会被赋值（实测：附注表全部消失）。
            carry_template_guidance(
                projected, getattr(detail, "source_template", None), note_section
            )
            detail.table_data = {**detail.table_data, "_tables": projected}
    except Exception:  # pragma: no cover - 投影失败降级不阻断读取
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "get_note_detail: sub_table projection failed section=%s", note_section,
            exc_info=True,
        )
    # 读时补齐表头（不写库）：legacy 单表 headers 为空但行携 _cell_meta 语义时，
    # 派生可渲染表头，修复前端 el-table 零列坍缩（"附注表格只有一行"）。
    # 前端整表保存时派生表头随之落库，实现自愈。
    try:
        from app.services.note_header_projector import project_headers

        with_headers = project_headers(
            detail.table_data,
            section_number=note_section,
            source_template=getattr(note, "source_template", None),
        )
        if with_headers is not None:
            detail.table_data = with_headers
    except Exception:  # pragma: no cover - 派生失败降级不阻断读取
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "get_note_detail: header projection failed section=%s", note_section,
            exc_info=True,
        )
    # 读时增强 table_data（模板表名回填 + _column_groups + _row_types），不写库。
    from app.services.note_table_enrichment import enrich_note_table_data
    enrich_note_table_data(
        detail.table_data,
        getattr(detail, "source_template", None),
        note_section,
    )
    return detail


@router.put("/{note_id}")
async def update_note(
    note_id: UUID,
    data: DisclosureNoteUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    mutation_id: str | None = Header(default=None, alias=MUTATION_ID_HEADER),
):
    """更新附注章节内容。

    路径上只有 note_id ⇒ 对象反查形态 ``assert_note_edit_access_for_object``：最小反查所属项目、
    对象不存在返回 404、再对该项目调附注编辑门禁判定。
    """
    project_id = await assert_note_edit_access_for_object(
        db,
        current_user,
        id_column=DisclosureNote.id,
        project_column=DisclosureNote.project_id,
        object_id=note_id,
        not_found_detail="附注章节不存在",
        consol_lock=True,
    )

    holder: dict[str, Any] = {}

    async def _mutate() -> dict[str, Any]:
        engine = DisclosureEngine(db)
        note = await engine.update_note(
            note_id,
            table_data=data.table_data,
            text_content=data.text_content,
            guidance_text=data.guidance_text,
            status=data.status,
            user_id=current_user.id,
            expected_digest=data.expected_digest,
        )
        if note is None:
            raise HTTPException(status_code=404, detail="附注章节不存在")
        holder["note"] = note
        holder["engine"] = engine
        response = DisclosureNoteDetail.model_validate(note).model_dump()
        # 跨会话 CAS（P0）+ 无变化去噪（P2）：回传新摘要供下一次保存做编辑起点；
        # 内容没有实际变化时 no_change=true 且不发布 NOTE_SECTION_SAVED（见 _event）。
        response["content_digest"] = engine._last_update_digest
        response["no_change"] = not engine._last_update_changed
        return response

    def _event(_response: dict[str, Any]) -> EventPayload | list[EventPayload]:
        # 无实际变化：不发业务保存事件（否则下游 stale 引擎 / 交付件 / 合并附注
        # 每次重复保存都白刷新一轮）；审计与幂等键照常生效。
        if _response.get("no_change"):
            return []
        note = holder["note"]
        return EventPayload(
            event_type=EventType.NOTE_SECTION_SAVED,
            project_id=note.project_id,
            year=note.year,
            extra={
                # DisclosureNote 没有 section_code 属性，章节号在 note_section；
                # 原写法恒退回 str(note_id)，订阅方（stale 引擎 / 交付件 / 合并附注）都对不上章节
                "section_code": getattr(note, "note_section", None) or str(note_id),
                "action": "update",
            },
        )

    return await _coordinator(
        db,
        project_id=project_id,
        mutation_id=mutation_id,
        operation="disclosure.update",
        payload=data,
    ).execute(_mutate, _event)


@router.delete("/{project_id}/{year}/sections/{note_section:path}")
async def delete_section(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    mutation_id: str | None = Header(default=None, alias=MUTATION_ID_HEADER),
):
    """软删除指定附注章节。"""
    await assert_note_edit_access(db, current_user, project_id, consol_lock=True)

    async def _mutate() -> dict[str, Any]:
        result = await db.execute(
            sa.select(DisclosureNote).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.note_section == note_section,
                DisclosureNote.is_deleted == sa.false(),
            )
        )
        note = result.scalar_one_or_none()
        if not note:
            raise HTTPException(status_code=404, detail="章节不存在")
        note.is_deleted = True
        stamp_note_edit(note, current_user.id)
        return {"ok": True}

    def _event(_response: dict[str, Any]) -> EventPayload:
        return EventPayload(
            event_type=EventType.NOTE_SECTION_SAVED,
            project_id=project_id,
            year=year,
            extra={"section_code": note_section, "action": "delete"},
        )

    return await _coordinator(
        db,
        project_id=project_id,
        mutation_id=mutation_id,
        operation="disclosure.delete_section",
        payload={"year": year, "note_section": note_section},
    ).execute(_mutate, _event)


@router.patch("/{project_id}/{year}/sections/{note_section:path}")
async def patch_section(
    project_id: UUID,
    year: int,
    note_section: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    mutation_id: str | None = Header(default=None, alias=MUTATION_ID_HEADER),
):
    """部分更新附注章节字段（如 status → 用 is_empty 标记排除导出）。"""
    await assert_note_edit_access(db, current_user, project_id, consol_lock=True)

    async def _mutate() -> dict[str, Any]:
        result = await db.execute(
            sa.select(DisclosureNote).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.note_section == note_section,
                DisclosureNote.is_deleted == sa.false(),
            )
        )
        note = result.scalar_one_or_none()
        if not note:
            raise HTTPException(status_code=404, detail="章节不存在")
        # 用 is_empty 标记"不导出"（Word export 已有 skip empty 逻辑）
        if "status" in body and bool(note.is_empty) != (body["status"] == "not_applicable"):
            note.is_empty = body["status"] == "not_applicable"
            stamp_note_edit(note, current_user.id)
        status_val = (
            "not_applicable"
            if note.is_empty
            else (note.status.value if note.status else "draft")
        )
        return {"ok": True, "status": status_val}

    def _event(response: dict[str, Any]) -> EventPayload:
        return EventPayload(
            event_type=EventType.NOTE_SECTION_SAVED,
            project_id=project_id,
            year=year,
            extra={
                "section_code": note_section,
                "action": "patch_status",
                "status": response.get("status"),
            },
        )

    return await _coordinator(
        db,
        project_id=project_id,
        mutation_id=mutation_id,
        operation="disclosure.patch_section",
        payload={"year": year, "note_section": note_section, "body": body},
    ).execute(_mutate, _event)


@router.patch("/{project_id}/{year}/restore/{note_id}")
async def restore_section(
    project_id: UUID,
    year: int,
    note_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    mutation_id: str | None = Header(default=None, alias=MUTATION_ID_HEADER),
):
    """恢复已删除的附注章节。"""
    await assert_note_edit_access(db, current_user, project_id, consol_lock=True)

    holder: dict[str, Any] = {}

    async def _mutate() -> dict[str, Any]:
        result = await db.execute(
            sa.select(DisclosureNote).where(
                DisclosureNote.id == note_id,
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.is_deleted == sa.true(),
            )
        )
        note = result.scalar_one_or_none()
        if not note:
            raise HTTPException(status_code=404, detail="章节不存在或未被删除")
        note.is_deleted = False
        stamp_note_edit(note, current_user.id)
        holder["note_section"] = getattr(note, "note_section", None)
        return {"ok": True}

    def _event(_response: dict[str, Any]) -> EventPayload:
        return EventPayload(
            event_type=EventType.NOTE_SECTION_SAVED,
            project_id=project_id,
            year=year,
            extra={
                "section_code": holder.get("note_section") or str(note_id),
                "action": "restore",
            },
        )

    return await _coordinator(
        db,
        project_id=project_id,
        mutation_id=mutation_id,
        operation="disclosure.restore_section",
        payload={"year": year, "note_id": str(note_id)},
    ).execute(_mutate, _event)


@router.post("/{project_id}/{year}/validate")
async def validate_notes(
    project_id: UUID,
    year: int,
    template_type: str = "soe",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_note_edit_access(consol_lock=False)),
):
    """执行附注校验

    template_type: soe（国企版）或 listed（上市版），决定使用哪套预设公式
    """
    if template_type not in ("soe", "listed"):
        raise HTTPException(status_code=400, detail="template_type 必须是 soe 或 listed")
    engine = NoteValidationEngine(db)
    try:
        result = await engine.validate_all(project_id, year, template_type=template_type)
        await db.commit()
        return result
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"校验执行失败: {str(e)}")


@router.put("/findings/{validation_id}/confirm")
async def confirm_finding(
    validation_id: UUID,
    finding_index: int,
    data: NoteValidationFindingConfirm,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """确认校验发现为"已确认-无需修改" """
    from app.models.report_models import NoteValidationResult

    # 对象反查形态：按 validation_id 反查所属项目 → 附注编辑门禁判定（防 IDOR）
    await assert_note_edit_access_for_object(
        db,
        current_user,
        id_column=NoteValidationResult.id,
        project_column=NoteValidationResult.project_id,
        object_id=validation_id,
        not_found_detail="校验结果不存在",
        consol_lock=False,
    )

    engine = NoteValidationEngine(db)
    success = await engine.confirm_finding(
        validation_id, finding_index, data.reason,
    )
    if not success:
        raise HTTPException(status_code=404, detail="校验结果或发现不存在")
    await db.commit()
    return {"message": "校验发现已确认", "confirmed": True}


# Phase 9 Task 9.30: 附注 Word 导出
@router.post("/{project_id}/{year}/export-word")
async def export_word(
    project_id: UUID,
    year: int,
    body: NoteWordExportRequest = Body(default_factory=NoteWordExportRequest),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """导出附注为 Word 文档。

    与交付中心「生成附注」同一判定 ``_guard_action``（项目成员 review 及以上 + 角色矩阵 + EQCR 只读）。
    review 门禁放行 review 级的质控与 EQCR 的读与非写动作；合伙人 / 经理为 edit 级同样满足。
    """
    await _guard_action(db, current_user, project_id, DeliverableAction.export)
    from app.services.note_export_confirmation_api import prepare_confirmed_note_export

    node_key = (body.node_key or "").strip() or None
    confirmation = await prepare_confirmed_note_export(
        db, project_id=project_id, user_id=current_user.id, year=year,
        # 中间层节点的确认令牌绑定到该节点，不能拿根节点的令牌下载节点附注
        entrypoint="disclosure-notes-export" if node_key is None else f"disclosure-notes-export:{node_key}",
        confirmation_token=body.confirmation_token,
        selected_sections=body.sections, skip_empty=body.skip_empty,
    )
    snapshot = confirmation.snapshot

    from fastapi.responses import StreamingResponse
    from app.services.note_export_mode import NoteTemplateMissingError, resolve_note_export_mode, warnings_headers
    from app.services.note_section_catalog import normalize_report_scope, normalize_template_type
    from app.services.note_word_exporter import NoteWordExporter

    scope = normalize_report_scope(snapshot.project.report_scope)
    preloaded = snapshot.notes if scope == "standalone" else None
    if node_key is not None:
        if scope != "consolidated":
            raise HTTPException(status_code=400, detail="只有合并项目可以按企业树节点导出附注")
        from app.services.consol_note_export_adapter import ConsolNoteExportError, load_node_export_notes

        try:  # 中间层节点附注（与根节点同一转换，spec consol-five-feature-closure R2）
            preloaded = await load_node_export_notes(
                db, project_id, year, project_template_type=snapshot.project.template_type,
                selected_sections=body.sections, node_key=node_key)
        except ConsolNoteExportError as exc:
            raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)}) from exc

    exporter = NoteWordExporter(db)
    try:
        # 与交付中心「生成附注」同一排版与交付口径（spec note-word-export-entry-unification R2）
        output, meta = await exporter.export_with_meta(
            project_id, year,
            template_type=normalize_template_type(snapshot.project.template_type),
            report_scope=normalize_report_scope(snapshot.project.report_scope),
            sections=body.sections,
            skip_empty=body.skip_empty,
            mode=resolve_note_export_mode(body.mode),
            flatten_formulas=True,
            preloaded_notes=preloaded,
            unit_policy=snapshot.unit_policy,
        )
    except NoteTemplateMissingError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:
        logger.exception("附注 Word 导出失败: project=%s year=%s", project_id, year)
        raise HTTPException(status_code=500, detail="附注导出失败，请稍后重试或联系管理员") from e
    from app.services.note_export_freshness import freshness_warnings  # 刷新未完成 / 过期 / 随裁剪未导出（R6）
    meta.delivery_warnings[:0] = await freshness_warnings(db, project_id, year, body.sections)  # 头超长从末尾丢
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f"attachment; filename=disclosure_notes_{year}.docx",
            **warnings_headers(meta.delivery_warnings),
        },
    )


@router.post("/{project_id}/upload-history")
async def upload_history(
    project_id: UUID,
    year: int,
):
    """历史附注文件（Word/PDF）上传与解析 —— **尚未实现**，恒返回机器可读 501。

    原实现既不接收文件、也不解析，却返回 ``{"message": "历史附注上传接口已就绪"}``
    —— 调用方（含前端与集成测试）会把它当成成功，实际什么都没发生。这种「假成功」比
    明确的未实现更难排查：用户以为历史附注已导入，之后所有对比都基于空数据。

    故改为 501 + ``error_code``，让前端可据此禁用入口并给出中文原因（见
    ``GET /capabilities``）。端点**不声明 DB / 文件 / 后台任务依赖** —— 未实现的能力不
    应该占用连接池，也不该因为依赖注入而产生副作用。
    """
    raise HTTPException(
        status_code=501,
        detail={
            "error_code": "HISTORICAL_UPLOAD_NOT_IMPLEMENTED",
            "message": "历史 Word/PDF 解析尚未实现，请勿依赖该入口导入历史附注",
            "project_id": str(project_id),
            "year": year,
        },
    )


@router.get("/capabilities")
async def get_capabilities(
    current_user: User = Depends(get_current_user),
):
    """附注模块能力清单（供前端按真实能力决定入口是否可用）。

    此前前端无从判断「历史附注上传」是否可用 —— 端点返回 200 且文案写着「已就绪」，
    于是入口一直开着。能力开关与原因（中文）在此单点声明，前端读它而不是猜。
    """
    return {
        "historical_upload": False,
        "historical_upload_reason": "历史 Word/PDF 解析尚未实现",
    }


@router.get("/{project_id}/{year}/{note_section}/template-structure")
async def get_template_structure(
    project_id: UUID,
    year: int,
    note_section: str,
    table_name: str | None = Query(None, max_length=200, description="当前表的表名（多表章节按它找模板里的同一张表）"),
    table_index: int | None = Query(None, ge=0, description="当前表在章节里的序号（当前表没有表名时用）"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """获取附注章节某张表的原始模板结构（用于"恢复模板结构"操作）。

    从附注模板种子数据中取当前表对应的模板表（表头、逐列定义、行标签与行类型），不含项目实际数据；
    多表章节找不到同一张表时 404，不拿章节第一张表顶。
    Requirements: 38.5, 38.6
    """
    engine = DisclosureEngine(db)
    template = await engine.get_template_structure(
        project_id, year, note_section, table_name=table_name, table_index=table_index,
    )
    if template is None:
        target = f"中「{table_name}」" if table_name else ""
        raise HTTPException(status_code=404, detail=f"未找到章节 {note_section}{target}的模板结构")
    return template


@router.post("/{project_id}/{year}/{note_section}/clear-formulas")
async def clear_formulas(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_note_edit_access(consol_lock=True)),
):
    """一键清除指定附注章节的所有自动公式，切换为手动编辑模式。

    将所有 auto 模式的单元格切换为 manual，保留当前数值不变。
    用户后续编辑不会被自动提数覆盖。
    """
    from app.services.note_wp_mapping_service import NoteWpMappingService

    svc = NoteWpMappingService(db)
    try:
        count = await svc.clear_formulas(project_id, year, note_section)
        if count:
            await stamp_section_edit(db, project_id=project_id, year=year, note_section=note_section,
                                     user_id=current_user.id)
        await db.commit()
        return {"message": f"已清除 {count} 个单元格的自动公式", "cleared_count": count}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{project_id}/{year}/{note_section}/restore-auto")
async def restore_auto_mode(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_note_edit_access(consol_lock=True)),
):
    """恢复指定附注章节的自动提数模式。

    从底稿 parsed_data 重新提取数据，将 manual 单元格恢复为 auto。
    """
    from app.services.note_wp_mapping_service import NoteWpMappingService

    svc = NoteWpMappingService(db)
    try:
        count = await svc.restore_auto_mode(project_id, year, note_section)
        if count:
            await stamp_section_edit(db, project_id=project_id, year=year, note_section=note_section,
                                     user_id=current_user.id)
        await db.commit()
        return {"message": f"已恢复 {count} 个单元格为自动提数", "restored_count": count}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/{year}/{note_section}/auto-pull")
async def get_auto_pull(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """获取附注章节的 cross_ref auto_pull 只读联动值.

    从来源底稿/报表/试算表拉取 schema 中 auto_pull=true && direction=inbound
    的 cross_ref 真实值。只读查询，不写入 table_data，无需 commit。

    Spec:   .kiro/specs/disclosure-note-linkage-and-slimdown/
    Design: 缺口 2 — cross_ref auto_pull 真实取数
    Reqs:   3.1, 3.2, 3.3, 3.4
    """
    from dataclasses import asdict

    import sqlalchemy as sa

    from app.models.report_models import DisclosureNote
    from app.services.note_auto_pull_service import NoteAutoPullService
    from app.services.note_wp_mapping_service import DEFAULT_WP_MAPPING
    from app.services.wp_render_schema_service import WpRenderSchemaService

    # 1. 加载该章节对应的 schema
    #    note_section → wp_code 映射（如 "五、3" → "D1"）
    wp_code = DEFAULT_WP_MAPPING.get(note_section)
    schema: dict = {}
    if wp_code:
        try:
            schema_service = WpRenderSchemaService()
            schema = schema_service.load_schema(wp_code)
        except FileNotFoundError:
            schema = {}

    # 2. 加载该 note 的 table_data
    result = await db.execute(
        sa.select(DisclosureNote).where(
            DisclosureNote.project_id == project_id,
            DisclosureNote.year == year,
            DisclosureNote.note_section == note_section,
            DisclosureNote.is_deleted == sa.false(),
        )
    )
    note = result.scalar_one_or_none()
    note_table_data = note.table_data if note else None

    # 3. 调 NoteAutoPullService 取数（只读，无需 commit）
    results = await NoteAutoPullService(db).pull_for_section(
        project_id, year, schema, note_table_data=note_table_data,
    )

    return {"refs": [asdict(r) for r in results]}


@router.post("/{project_id}/{year}/{note_section}/apply-formulas")
async def apply_formulas(
    project_id: UUID,
    year: int,
    note_section: str,
    regenerate: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_note_edit_access(consol_lock=True)),
):
    """执行附注表格中的自动运算公式（逐表），回填计算结果。

    只更新 mode=auto 的单元格，或没有模式且为空 / 仍等于本执行器上次写入值的单元格，
    manual / locked 和来路不明的已有值不受影响。logic_check / reasonability 只计算并在
    ``checks`` 返回统一五态校对结果，不写回目标单元格。预设公式按每张表当前结构现算（合计 = 明细之和、
    账面价值 = 余额 − 准备）；``regenerate=true`` 丢掉章节里存过的旧公式改用现算预设（公式弹窗「重新生成」）。
    """
    from app.services.formula_settings.note_settings import materialize_quietly
    from app.services.note_formula_generator import execute_note_formulas

    try:
        await materialize_quietly(db, project_id, [note_section])  # 全局 / 本项目公式设置（新建附注还没物化）
        result = await execute_note_formulas(db, project_id, year, note_section, regenerate=regenerate, triggered_by=current_user.id)
        if result.get("updated"):
            await stamp_section_edit(db, project_id=project_id, year=year, note_section=note_section,
                                     user_id=current_user.id)
        await db.commit()
        response = {
            "message": f"公式已执行：{result['executed']} 个公式，更新 {result['updated']} 个单元格",
            **result,
        }
        # 保持校对结果在端点响应的顶层，供附注公式面板直接展示五态 checks。
        response["checks"] = result.get("checks", [])
        return response
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"公式执行失败: {str(e)}")


# ---------------------------------------------------------------------------
# acnr-consumer-wiring P10 / Req 15.6 — 附注公式列表 + 持久化端点
# ---------------------------------------------------------------------------


@router.get("/{project_id}/{year}/{note_section}/formulas")
async def list_note_formulas(
    project_id: UUID,
    year: int,
    note_section: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """列出附注章节的当前公式集（已保存用户编辑集优先，否则 generator 预览）。

    供 NoteFormulaDialog onOpen 加载（Req 15.1）——替代此前 `formulas = ref([])`
    从不加载的空态。只读查询，无需 commit。

    返回 ``{"formulas": [...]}``；每条含 target/formula/description/category/source/type。
    note 不存在或无表格 → 空列表（弹窗不阻断）。
    """
    from app.services.note_formula_service import note_formula_service

    # formula-global-settings-sync：有效集 + 层级标签 + 载入版本令牌 loaded（保存时原样带回）
    return await note_formula_service.list_with_versions(db, project_id, year, note_section)


async def _dangling_note_formula_refs(db: AsyncSession, project_id: UUID, year: int, formulas: list) -> list[dict]:
    """逐条校验附注公式的跨表引用 → 悬空清单（每条带所在单元格 ``target``）；表内引用（cell / SUM）不在校验范围。"""
    from app.services.acnr.formula_validation import validate_refs_via_acnr
    from app.services.formula_ref_check import project_ref_scope

    items = [(item, str(item.get("formula") or "").strip()) for item in formulas if isinstance(item, dict)]
    items = [(item, expr) for item, expr in items if expr]
    if not items:  # 清空公式集不用查库
        return []
    _, template_type = await project_ref_scope(db, project_id)
    out: list[dict] = []
    for item, expr in items:
        for issue in await validate_refs_via_acnr(db, str(project_id), year, expr, template_type):
            out.append({**issue, "target": item.get("target")})
    return out


@router.put("/{project_id}/{year}/{note_section}/formulas")
async def upsert_note_formulas(
    project_id: UUID,
    year: int,
    note_section: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_note_edit_access(consol_lock=True)),
):
    """保存附注章节的公式集（Req 15.2/15.3）。

    body: ``{"formulas": [{target, formula, description, category, source?}, ...], "loaded": {...}}``
    "这套就是最新集"语义，空行被过滤；``loaded`` = 列表接口给的载入版本令牌（缺 428、过期 409）。
    formula-global-settings-sync：差量写本项目适配，有效集合物化到 ``_user_formulas``。

    service 只 flush，router 统一 commit（工程铁律）。
    """
    from app.services.formula_settings import note_settings
    from app.services.formula_settings.errors import FormulaSettingError
    from app.services.formula_settings.outbox import record_changes, publish_pending

    formulas = body.get("formulas")
    if not isinstance(formulas, list):
        raise HTTPException(status_code=400, detail="formulas 必须是列表")
    targets = await note_settings.target_problems(db, project_id, year, note_section, formulas)
    if targets:  # 没选目标的公式原先被当空行丢掉、仍回「已保存」（spec note-pull-header-formula-closure F7）
        raise HTTPException(status_code=422, detail={
            "error_code": "FORMULA_TARGET_INVALID", "message": "公式目标单元格无效，未保存", "issues": targets})

    # 跨表引用保存前校验（与报表 / 底稿公式保存同一 helper、同一 422 契约；spec formula-fetch-followup-defect-closure R5.3）。
    # 原先附注公式保存不校验，悬空引用照常入库，执行时取不到数也不报
    issues = await _dangling_note_formula_refs(db, project_id, year, formulas)
    if issues:
        raise HTTPException(status_code=422, detail={
            "error_code": "FORMULA_DANGLING_REFS", "message": "公式含悬空引用，拒绝保存", "issues": issues,
        })

    try:
        result = await note_settings.save_section(db, project_id, year, note_section, formulas,
                                                  loaded=body.get("loaded"), user_id=current_user.id)
        await stamp_section_edit(db, project_id=project_id, year=year, note_section=note_section,
                                 user_id=current_user.id)
        await record_changes(db, events=result.get("events") or [], domain="note", source="project_edit")
        await db.commit()
        await publish_pending(db)
        saved = result["formulas"]
        return {"formulas": saved, "saved_count": len(saved), "loaded": result.get("loaded") or {}}
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(e))
    except FormulaSettingError as e:  # 缺版本令牌 428 / 已被他人修改 409
        await db.rollback()
        raise HTTPException(status_code=e.status_code, detail=e.to_detail())
    except HTTPException:
        await db.rollback()
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"公式保存失败: {str(e)}")


# ---------------------------------------------------------------------------
# 附注 ↔ 底稿/试算表 联动（P1 落地：WpNoteLinkageService 一致性校验 + 一键取数预览）
# ---------------------------------------------------------------------------


@router.get("/{project_id}/{year}/note-linkage/consistency")
async def note_linkage_consistency(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """校验附注合计与试算表审定数一致性（按 account_name 匹配）。

    仅比较"存在可比 TB 审定数 + 附注有数值合计"的节；其余如实计入 skipped。
    返回 ``{consistent, checked_sections, skipped_sections, inconsistencies:[...]}``。
    """
    from app.services.wp_note_linkage_service import WpNoteLinkageService

    svc = WpNoteLinkageService(db)
    return await svc.check_consistency(project_id=project_id, year=year)


@router.get("/{project_id}/{year}/note-linkage/one-click-preview")
async def note_linkage_one_click_preview(
    project_id: UUID,
    year: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """一键取数预览（只读）：列出每节可从试算表带入的审定数。

    不改写 disclosure_notes（各节 table_data 结构各异，改写风险高）；返回预览供前端
    逐节确认后应用。返回 ``{available_sections, sections:[{note_section, account_name,
    tb_audited_amount, current_note_amount}]}``。
    """
    from app.services.wp_note_linkage_service import WpNoteLinkageService

    svc = WpNoteLinkageService(db)
    return await svc.one_click_fetch(project_id=project_id, year=year)


# ---------------------------------------------------------------------------
# 附注知识库 RAG + AI 正文预填（disclosure-note-knowledge-ai-enrichment / Task 7）
#   POST /{project_id}/{year}/{note_section}/ai-fill —— 单章节 AI 填充 / 参照文档填充预览
#   POST /{project_id}/{year}/batch-ai-fill          —— 一键批量预填充空/草稿章节
# 两端点均**不落库**（Property 11：绝不写 DisclosureNote.text_content）；采纳走既有
# /api/ai-chat/adopt 确认流，落库仅写 text_content（substantive），不碰 guidance_text（Req5.2）。
#
# 🔴 dsh-agent-panel-integration / Task 7（Req 8.1/8.6）：``/api/ai-chat/adopt`` 不再接受
# 客户端正文，只按**服务端签发的 message ID** 读库取权威正文。因此单章节 ai-fill 在返回
# 预览的同时把这份**服务端生成**的草稿登记为一条 completed assistant 消息（写
# ``ai_chat_message``，仍然**不写** DisclosureNote.text_content ⇒ Property 11 不变），
# 并回传 ``message_id`` 供采纳引用。若不登记，采纳就只能回到"信任浏览器传来的正文"，
# 那正是 Task 7 要修掉的缺陷。
# ---------------------------------------------------------------------------


class NoteAiFillRequest(BaseModel):
    """单章节 AI 填充请求（字段均可选）。"""

    doc_filter: list[UUID] | None = None  # 指定参照的知识库文档 id 范围；空=项目+Global_KB
    reference_only: bool = False  # True=只返回检索片段供人工引用，不调 LLM 生成（Req4.5）


class NoteBatchAiFillRequest(BaseModel):
    """一键批量 AI 预填充请求。"""

    doc_filter: list[UUID] | None = None
    idempotency_key: str | None = None


def _citation_to_dict(c) -> dict:
    """把 Citation dataclass 序列化为响应 dict（含 is_stale 索引新鲜度标记）。"""
    return {
        "document_name": getattr(c, "document_name", None),
        "folder_path": getattr(c, "folder_path", None),
        "snippet": getattr(c, "snippet", ""),
        "score": getattr(c, "score", 0.0),
        "source_id": getattr(c, "source_id", ""),
        "is_stale": bool(getattr(c, "is_stale", False)),
    }


@router.post("/{project_id}/{year}/{note_section}/ai-fill")
async def ai_fill_note_section(
    project_id: UUID,
    year: int,
    note_section: str,
    body: NoteAiFillRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """单章节 AI 填充 / 参照文档填充（**不落库**，仅返回预览供采纳，Property 11）。

    行为：查该 section 的 section_title/account_name（缺失则用 note_section 兜底），
    调 `NoteKnowledgeEnricher.generate_note_text`（RAG 检索→反幻觉起草 或 reference_only 仅回片段）。

    resp: ``{ text, message_id, citations:[{document_name, folder_path, snippet, score,
              source_id, is_stale}], degraded, skipped_docs }``
    - skipped_docs：doc_filter 中不存在/已删（无权）被跳过的文档 id；无则空（不 500，Req4.3）。
    - 无命中/检索或 LLM 降级 → degraded=true（前端据此提示"已用通用生成"，Req3.4）。
    - message_id：服务端为本次草稿签发的 assistant 消息 ID，供 ``/api/ai-chat/adopt``
      按 ID 读取权威正文（dsh-agent-panel-integration Req 8.1）。章节未实例化或
      reference_only（无生成正文）时为 ``None``，此时不可采纳。

    鉴权口径（readonly 的理由，2026-11-29 复核补充）：本端点**不写** DisclosureNote /
    note_* 表，附注内容只能经采纳流（``/api/ai-chat/adopt``，带 review 级门）落库。
    唯一副作用是 ``_issue_note_draft_message`` 写一条 ``ai_chat_message``（assistant 草稿
    登记 = 采纳契约的权威正文锚点），属会话域数据而非附注域写入，且写入失败 fail-open
    只回 ``message_id=None`` 让前端禁用采纳。因此「readonly + 登录成员即可预览」是刻意
    设计；若将来要把「触发 LLM 调用」也按写权限收口，改挂 ``require_note_edit_access``
    并同步前端按钮门控即可。
    """
    from app.models.knowledge_models import KnowledgeDocument
    from app.services.note_knowledge_enricher import NoteKnowledgeEnricher

    req = body or NoteAiFillRequest()

    # 查该 section 的 instance id / section_title / account_name（缺失则用 note_section 兜底）
    row = (
        await db.execute(
            sa.select(
                DisclosureNote.id,
                DisclosureNote.section_title,
                DisclosureNote.account_name,
            ).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.note_section == note_section,
                DisclosureNote.is_deleted == sa.false(),
            )
        )
    ).one_or_none()
    note_instance_id = row[0] if row else None
    section_title = (row[1] if row else None) or note_section
    account_name = (row[2] if row else None) or ""

    # 权限跳过文档：doc_filter 中不存在/已删的文档 → skipped_docs（不将其纳入上下文，不 500）
    skipped_docs: list[str] = []
    if req.doc_filter:
        active = (
            await db.execute(
                sa.select(KnowledgeDocument.id).where(
                    KnowledgeDocument.id.in_(req.doc_filter),
                    KnowledgeDocument.is_deleted == sa.false(),
                )
            )
        ).scalars().all()
        active_ids = {str(d) for d in active}
        skipped_docs = [str(d) for d in req.doc_filter if str(d) not in active_ids]

    enricher = NoteKnowledgeEnricher(db)
    draft = await enricher.generate_note_text(
        project_id,
        year,
        note_section,
        section_title,
        account_name,
        user=current_user,
        doc_filter=req.doc_filter,
        reference_only=req.reference_only,
    )
    # 服务端签发 assistant 消息（采纳按 ID 引用；仍不写 DisclosureNote.text_content）
    message_id = await _issue_note_draft_message(
        db,
        project_id=project_id,
        year=year,
        note_instance_id=note_instance_id,
        user_id=current_user.id,
        text=draft.text,
        reference_only=req.reference_only,
    )

    return {
        "text": draft.text,
        "message_id": str(message_id) if message_id else None,
        "citations": [_citation_to_dict(c) for c in draft.citations],
        "degraded": draft.degraded,
        "skipped_docs": skipped_docs,
    }


async def _issue_note_draft_message(
    db: AsyncSession,
    *,
    project_id: UUID,
    year: int,
    note_instance_id: UUID | None,
    user_id: UUID,
    text: str,
    reference_only: bool,
) -> UUID | None:
    """把服务端生成的附注草稿登记为 completed assistant 消息，返回 message ID。

    宿主定位必须与 ``HostContextResolver._locate_note`` 的 canonical 结果一致：
    ``host_type='note'`` + ``host_id = 附注实例 UUID``（不是 section key）—— 否则采纳时
    "会话宿主 == 已授权宿主"这一段绑定校验会判 host_context_mismatch。

    返回 ``None`` 的三种情况（此时前端禁用采纳，而不是退回信任客户端正文）：
    章节未实例化、``reference_only``（只回检索片段、没有生成正文）、正文为空。
    """
    if note_instance_id is None or reference_only or not (text or "").strip():
        return None
    try:
        from app.services import doc_chat_persistence
        from app.services.ai_chat.contracts import HostType
        from app.services.llm_route import served_model_label

        session = await doc_chat_persistence.get_or_create_session(
            db,
            HostType.note.value,
            str(note_instance_id),
            user_id,
            project_id,
            audit_year=year,
        )
        msg = await doc_chat_persistence.append_message(
            db,
            session,
            "assistant",
            text,
            context_manifest={"task_code": "note.policy_draft"},
            model_used=served_model_label(),
        )
        message_id = msg.id
        await db.commit()
        return message_id
    except Exception as exc:  # noqa: BLE001
        # 登记失败不阻断预览返回，但必须记 ERROR 并回传 None（前端据此禁用采纳）——
        # 绝不因为"没拿到 message_id"就退回让客户端提交正文。
        await db.rollback()
        logger.error(
            "附注草稿消息登记失败（采纳将不可用）note=%s project=%s: %s: %s",
            note_instance_id, project_id, type(exc).__name__, exc,
        )
        return None


@router.post("/{project_id}/{year}/batch-ai-fill")
async def batch_ai_fill_notes(
    project_id: UUID,
    year: int,
    body: NoteBatchAiFillRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """兼容入口：创建 DB-backed 附注预填任务并立即返回 snapshot。

    每章独立生成稳定 ``generation_id/message_id``；浏览器丢失响应后以同一
    idempotency_key 重放即可取回原任务，采纳已有 message，不再重新调用模型。
    鉴权 readonly 与单章 ai-fill 同口径：本端点只建任务（platform_jobs 域），
    附注内容仍须经采纳流落库。
    """
    from app.routers.ai_task_jobs import AiTaskJobCreate, create_job

    req = body or NoteBatchAiFillRequest()
    return await create_job(
        project_id,
        AiTaskJobCreate(
            task_kind="note_batch_prefill",
            year=year,
            idempotency_key=req.idempotency_key or str(uuid4()),
            doc_filter=req.doc_filter or [],
        ),
        db,
        current_user,
    )
