"""项目初始化向导服务 — 创建项目、管理向导步骤、校验、确认

Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.7, 1.8
"""

import logging
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import ProjectStatus
from app.models.core import Project
from app.models.audit_platform_schemas import (
    BasicInfoSchema,
    ValidationMessage,
    ValidationResult,
    WizardState,
    WizardStep,
    WizardStepData,
    WizardStepSaveResponse,
)
from app.services.note_section_catalog import normalize_report_scope
from app.services.note_template_service import NoteTemplateService
from app.services.project_classification import DEFAULT_SCENARIO
from app.services.uscc_validator import format_code_error, normalize_uscc_input, validate_uscc
from app.services.uniqueness_checker import check_uniqueness

# 默认报表类型（与 batch_project_service.DEFAULT_REPORT_SCOPE 保持一致）
DEFAULT_REPORT_SCOPE = "standalone"

logger = logging.getLogger(__name__)

# 步骤依赖链：每个步骤的前置步骤必须已完成
STEP_ORDER: list[WizardStep] = [
    WizardStep.basic_info,
    WizardStep.account_import,
    WizardStep.account_mapping,
    WizardStep.materiality,
    WizardStep.team_assignment,
    WizardStep.template_set,
    WizardStep.confirmation,
]

STEP_DEPENDENCIES: dict[WizardStep, list[WizardStep]] = {
    WizardStep.basic_info: [],
    WizardStep.account_import: [WizardStep.basic_info],
    WizardStep.account_mapping: [WizardStep.basic_info, WizardStep.account_import],
    WizardStep.materiality: [WizardStep.basic_info],
    WizardStep.team_assignment: [WizardStep.basic_info],
    WizardStep.template_set: [WizardStep.basic_info, WizardStep.materiality],
    # 确认无前置依赖——基本信息在 create_project 时已自动保存，直接可确认
    WizardStep.confirmation: [],
}

# basic_info 步骤的必填字段
BASIC_INFO_REQUIRED_FIELDS = ["client_name", "audit_year", "project_type", "accounting_standard"]


def _normalize_basic_info(
    data: BasicInfoSchema,
    existing_basic_info: dict | None = None,
) -> tuple[BasicInfoSchema, dict | None]:
    template_service = NoteTemplateService()
    if data.template_type != "custom":
        data.custom_template_id = None
        data.custom_template_name = None
        data.custom_template_version = None
        return data, None

    if not data.custom_template_id:
        raise HTTPException(status_code=400, detail="选择自定义附注模板时必须提供模板标识")

    existing_snapshot = template_service.get_locked_template_snapshot(existing_basic_info)
    if existing_snapshot is not None and existing_snapshot.get("id") == data.custom_template_id:
        locked_snapshot = existing_snapshot
    else:
        template = template_service.get_template(data.custom_template_id)
        if template is None:
            raise HTTPException(status_code=400, detail="所选自定义附注模板不存在或已失效，请重新选择")
        locked_snapshot = template_service.build_locked_template_snapshot(template)

    data.custom_template_name = locked_snapshot.get("name") or data.custom_template_name
    data.custom_template_version = locked_snapshot.get("version") or data.custom_template_version
    return data, locked_snapshot


def _store_classification_view(step_data: dict, project: Project) -> None:
    """向导里存的分类 / 场景与项目解释结果一致（R4）：旧客户端没发这两个键时不留 null 假象，
    迁移前残留在分类列的 IPO 显示为「分类未填写 + 场景 IPO」，与项目详情响应同口径。"""
    from app.services.project_classification import project_classification

    classification = project_classification(project)
    step_data["business_category"] = classification.category_code
    step_data["scenario"] = classification.scenario


def _sync_basic_info_to_project(project: Project, data: BasicInfoSchema) -> None:
    project.name = f"{data.client_name}_{data.audit_year}"
    project.client_name = data.client_name
    project.project_type = data.project_type
    project.manager_id = data.manager_id
    project.partner_id = data.signing_partner_id
    project.company_code = data.company_code
    project.short_name = data.short_name
    project.audit_year = data.audit_year
    project.template_type = data.template_type
    # audit-report-template-integration 需求 1.5/1.8：企业子类型（用户选择优先）
    if data.company_subtype:
        project.company_subtype = data.company_subtype.strip().lower()
    # R4：质控业务分类 / 专项场景只在请求里出现时写（旧客户端不发这两个键就不动库里的值）；
    # 值已由 BasicInfoSchema 校验归一（未登记值 422）。
    if "business_category" in data.model_fields_set:
        project.business_category = data.business_category
    if "scenario" in data.model_fields_set:
        project.scenario = data.scenario or DEFAULT_SCENARIO
    project.report_scope = data.report_scope
    # 集团架构（consol-tree-three-code-autobuild）：调用前已经 group_links.prepare_group_fields
    # 规范化（空串归 None、USCC 校验、关系补默认）。consolidation_type 自 V167 起不再写入 ——
    # 合并方式由下级企业的与上级关系自动识别。
    project.parent_company_name = data.parent_company_name
    project.parent_company_code = data.parent_company_code
    project.relation_to_parent = data.relation_to_parent
    project.ultimate_company_name = data.ultimate_company_name
    project.ultimate_company_code = data.ultimate_company_code


def _validate_custom_template_messages(step_data: dict | None) -> list[ValidationMessage]:
    data = step_data or {}
    if data.get("template_type") != "custom":
        return []

    template_service = NoteTemplateService()
    if template_service.get_locked_template_snapshot(data) is not None:
        return []

    template_id = data.get("custom_template_id")
    if not template_id:
        return [
            ValidationMessage(
                field="custom_template_id",
                message="选择自定义附注模板时必须提供模板标识",
                severity="error",
            )
        ]

    template = template_service.get_template(str(template_id))
    if template is None:
        return [
            ValidationMessage(
                field="custom_template_id",
                message="所选自定义附注模板不存在或已失效，请重新选择",
                severity="error",
            )
        ]
    return []


def _build_initial_wizard_state(project_id: UUID) -> dict:
    """构建初始向导状态 JSONB 数据。"""
    state = WizardState(
        project_id=project_id,
        current_step=WizardStep.basic_info,
        steps={},
        completed=False,
    )
    return state.model_dump(mode="json")


def _parse_wizard_state(project: Project) -> WizardState:
    """从 Project.wizard_state JSONB 解析为 WizardState 对象。"""
    if project.wizard_state is None:
        return WizardState(
            project_id=project.id,
            current_step=WizardStep.basic_info,
            steps={},
            completed=False,
        )
    return WizardState.model_validate(project.wizard_state)


async def _get_project_or_404(db: AsyncSession, project_id: UUID) -> Project:
    """获取项目，不存在则抛 404。"""
    result = await db.execute(
        select(Project).where(
            Project.id == project_id,
            Project.is_deleted == False,  # noqa: E712
        )
    )
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


async def _backfill_locked_custom_template_snapshot(project: Project, db: AsyncSession) -> bool:
    template_service = NoteTemplateService()
    wizard_state, _, changed = template_service.backfill_locked_template_snapshot(project.wizard_state)
    if not changed:
        return False

    project.wizard_state = wizard_state
    await db.commit()
    await db.refresh(project)
    return True


# ---------------------------------------------------------------------------
# create_project
# ---------------------------------------------------------------------------


async def create_project(
    data: BasicInfoSchema,
    db: AsyncSession,
    *,
    auto_commit: bool = True,
    propagate_group: bool = True,
    sync_links: bool = True,
    uniqueness_checked: bool = False,
    group_fields_prepared: bool = False,
    defer_flush: bool = False,
) -> Project:
    """创建项目记录，状态=created，初始化 wizard_state JSONB。

    Validates: Requirements 1.2, 1.3
    校验链：short_name 非空 → company_code 非空 → USCC 格式 → 唯一性 → 集团架构字段

    Args:
        data: 基本信息 Schema
        db: 数据库会话
        auto_commit: 是否自动 commit。批量导入传 False 由调用方统一 commit。
        propagate_group: 是否把本次集团关系外推到同企业另一口径项目（需求 1.8）。
            批量导入自动建的合并根传 False（只继承不外推，design §七）。
        sync_links: 建项后是否按三码重算本年度派生链接（需求 7.2）。批量导入传 False，
            整批结束后按年度各算一次。
        uniqueness_checked: 仅供持久批量计划使用。True 表示同一事务已批量检查现存键；
            仍保留数据库唯一索引作为并发最终防线。
        group_fields_prepared: 仅供批量规划器使用。True 时字段已按库存覆盖层规范化，
            本函数只做纯校验，不再逐行查询 counterpart/上级；单项目入口保持原行为。
        defer_flush: 仅供整批原子 apply 使用。预先分配 UUID 并把 flush 延迟到批量边界；
            必须与 auto_commit=False、propagate_group=False、sync_links=False 同用。
    """
    if defer_flush and (auto_commit or propagate_group or sync_links):
        raise ValueError(
            "defer_flush 只能与 auto_commit=False、propagate_group=False、sync_links=False 同用"
        )

    # --- 校验链 ---
    # 1. short_name 非空
    short_name = (data.short_name or "").strip() if data.short_name else ""
    if not short_name:
        raise HTTPException(status_code=422, detail="项目简称为必填项")

    # 2. company_code 非空；规范化（R1.2：NFKC → strip → upper）后校验并写回，入库为规范值
    company_code = normalize_uscc_input(data.company_code) or ""
    if not company_code:
        raise HTTPException(status_code=422, detail="企业代码为必填项")

    # 3. USCC 格式校验（R2.1：报错带字段名）
    uscc_valid, uscc_error = validate_uscc(company_code)
    if not uscc_valid:
        raise HTTPException(
            status_code=422, detail=format_code_error("企业代码", uscc_error)
        )

    # 4. 唯一性校验。持久批量计划已一次性预取并锁定校验，可跳过重复 SELECT；
    # 数据库部分唯一索引仍处理并发竞争。
    audit_year = data.audit_year
    report_scope = data.report_scope or DEFAULT_REPORT_SCOPE
    from app.services.group_topology_lock import lock_topology_years

    await lock_topology_years(db, [audit_year])
    data.company_code = company_code  # 规范值写回放在年度锁之后（拓扑写入面守卫）
    if not uniqueness_checked:
        is_unique, uniqueness_error = await check_uniqueness(
            company_code, audit_year, report_scope, db
        )
        if not is_unique:
            raise HTTPException(status_code=409, detail=uniqueness_error)

    # --- 集团架构字段：单项目按库存继承；批量计划已一次预取，只做同源纯校验 ---
    if group_fields_prepared:
        from app.services.group_links import (
            normalize_group_fields,
            validate_group_confirmation,
        )
        normalize_group_fields(data)
        validate_group_confirmation(data)
        notices: list[str] = []
    else:
        from app.services.group_links import prepare_group_fields
        notices = await prepare_group_fields(
            db, data, project_id=None, report_scope=report_scope, inherit=True
        )

    # --- 创建项目 ---
    data, custom_template_snapshot = _normalize_basic_info(data)
    project = (
        Project(id=uuid4(), status=ProjectStatus.created)
        if defer_flush else Project(status=ProjectStatus.created)
    )
    _sync_basic_info_to_project(project, data)
    if project.scenario is None:  # 新建对象还没有库默认值；显式写 normal，后面读回不触发懒加载
        project.scenario = DEFAULT_SCENARIO
    db.add(project)
    if not defer_flush:
        await db.flush()  # 获取 project.id；批量 apply 已预分配 UUID 并统一 flush
    counterpart_roles: dict[UUID, str | None] = {}
    if propagate_group:
        from app.services.group_links import propagate_to_counterpart

        notices += await propagate_to_counterpart(db, project, role_change_baseline=counterpart_roles)
    # 非持久化属性：随响应返回给前端提示，不入库
    project._group_notices = notices  # type: ignore[attr-defined]

    # 初始化 wizard_state，并将 basic_info 步骤数据写入
    basic_info_data = data.model_dump(mode="json")
    _store_classification_view(basic_info_data, project)
    if custom_template_snapshot is not None:
        basic_info_data["custom_template_snapshot"] = custom_template_snapshot
    state = WizardState(
        project_id=project.id,
        current_step=WizardStep.basic_info,
        steps={
            WizardStep.basic_info.value: WizardStepData(
                step=WizardStep.basic_info,
                data=basic_info_data,
                completed=True,
            )
        },
        completed=False,
    )
    project.wizard_state = state.model_dump(mode="json")

    if sync_links:
        from app.services.group_links import sync_group_links

        await sync_group_links(db, audit_year, role_change_baseline=counterpart_roles, notices=notices)

    if auto_commit:
        await db.commit()
        await db.refresh(project)
    return project


# ---------------------------------------------------------------------------
# get_wizard_state
# ---------------------------------------------------------------------------


async def get_wizard_state(project_id: UUID, db: AsyncSession) -> WizardState:
    """获取向导当前状态（已完成步骤、当前步骤、各步骤数据）。

    支持断点续做：退出后重新进入恢复已保存步骤数据。
    Validates: Requirements 1.4, 1.5
    """
    project = await _get_project_or_404(db, project_id)
    await _backfill_locked_custom_template_snapshot(project, db)
    state = _parse_wizard_state(project)
    # R4：旧向导数据没有分类 / 场景键 —— 回填表单时按项目现值（解释后）给出，否则保存会把库里的分类清空
    basic = state.steps.get(WizardStep.basic_info.value)
    if basic is not None:
        view = dict(basic.data)
        _store_classification_view(view, project)
        basic.data = view
    return state


# ---------------------------------------------------------------------------
# update_step
# ---------------------------------------------------------------------------


# R2.2：向导保存基本信息 pydantic 校验失败的已知字段中文名表；未登记字段保留原名
_BASIC_INFO_FIELD_LABELS: dict[str, str] = {
    "client_name": "客户名称",
    "audit_year": "审计年度",
    "project_type": "项目类型",
    "accounting_standard": "会计准则",
    "company_code": "企业代码",
    "parent_company_code": "上级企业代码",
    "ultimate_company_code": "最终控制方代码",
    "group_relation_confirmation": "集团关系确认",
    "short_name": "项目简称",
    "template_type": "附注模板类型",
    "company_subtype": "报告模板类型",
    "report_scope": "报表类型",
    "relation_to_parent": "与上级关系",
    "parent_company_name": "上级企业名称",
    "ultimate_company_name": "最终控制方名称",
    "manager_id": "项目经理",
    "signing_partner_id": "签字合伙人",
}


def _validation_error_detail(exc: "ValidationError") -> str:
    """pydantic 校验失败转中文 detail（R2.2）：已知字段用中文名，未登记字段保留原名。"""
    fields = sorted({str(e["loc"][0]) for e in exc.errors() if e.get("loc")})
    labels = [_BASIC_INFO_FIELD_LABELS.get(f, f) for f in fields]
    return f"基本信息字段缺失或格式错误：{'、'.join(labels) or '未知字段'}"


async def update_step(
    project_id: UUID,
    step: WizardStep,
    data: dict,
    db: AsyncSession,
    *,
    actor: Any | None = None,
) -> WizardStepSaveResponse:
    """更新指定步骤数据，持久化到 projects.wizard_state JSONB。

    Validates: Requirements 1.3, 1.4, 1.5

    ``actor``：保存基本信息的操作者（R2.5）。企业代码有变化时必须提供——
    admin / partner 照建项口径直通，manager 须持有新代码的有效建项授权，
    其他角色不能修改企业代码；``actor is None`` 且代码有变化时拒绝（fail-closed），
    避免内部调用绕开授权。
    """
    project = await _get_project_or_404(db, project_id)

    if step == WizardStep.basic_info:
        previous_year_hint = project.audit_year
        try:
            next_year_hint = (
                int(data.get("audit_year"))
                if data.get("audit_year") is not None
                else None
            )
        except (TypeError, ValueError):
            next_year_hint = None
        from app.services.group_topology_lock import lock_topology_years

        await lock_topology_years(db, [previous_year_hint, next_year_hint])
        await db.refresh(project)
        if project.audit_year != previous_year_hint:
            raise HTTPException(status_code=409, detail="项目年度已变化，请刷新后重试")

    # basic_info 在除「已归档」外的所有状态都可编辑（从项目详情页"编辑"进入）：
    # 单户项目执行中改为合并、补填上级 / 最终控制方建企业树，都发生在 execution 之后。
    # 企业代码 / 年度 / 口径变化仍由下方授权、唯一性与「代码被引用」守卫兜底。
    if step == WizardStep.basic_info:
        if project.status == ProjectStatus.archived:
            raise HTTPException(
                status_code=400,
                detail="项目已归档，无法修改基本信息；请先解除归档",
            )
    elif project.status != ProjectStatus.created:
        raise HTTPException(
            status_code=400,
            detail="项目已确认，无法修改向导步骤",
        )

    state = _parse_wizard_state(project)

    # 检查步骤依赖：前置步骤必须已完成
    deps = STEP_DEPENDENCIES.get(step, [])
    for dep in deps:
        dep_step = state.steps.get(dep.value)
        if dep_step is None or not dep_step.completed:
            raise HTTPException(
                status_code=400,
                detail=f"前置步骤 {dep.value} 尚未完成",
            )

    # 更新步骤数据
    step_data = data
    notices: list[str] = []
    if step == WizardStep.basic_info:
        from pydantic import ValidationError

        from app.services.group_links import (
            prepare_group_fields,
            propagate_to_counterpart,
        )

        existing_basic_info = state.steps.get(WizardStep.basic_info.value)
        previous_year = project.audit_year
        try:
            parsed = BasicInfoSchema.model_validate(data)
        except ValidationError as exc:
            # 端点收的是 dict，schema 校验失败须转 422（否则落成 500）；
            # 已知字段以中文名列出（R2.2）
            raise HTTPException(
                status_code=422,
                detail=_validation_error_detail(exc),
            ) from exc
        # ── 企业代码变化链（R2.5 / R2.3 / R6，design §3.4：全部先于库存查询 prepare_group_fields）──
        # 基本信息步骤入口已对新旧年度加拓扑锁并 refresh（函数开头）。
        normalized_new_code = normalize_uscc_input(parsed.company_code)
        current_code = normalize_uscc_input(project.company_code)
        scope_changed = (
            normalize_report_scope(parsed.report_scope or DEFAULT_REPORT_SCOPE)
            != normalize_report_scope(project.report_scope)
        )
        code_changed = normalized_new_code is not None and normalized_new_code != current_code
        if code_changed:
            # 企业代码变化先做格式校验，避免授权服务把非法代码的 422 误包装成授权 403。
            ok, err = validate_uscc(normalized_new_code)
            if not ok:
                raise HTTPException(
                    status_code=422, detail=format_code_error("企业代码", err)
                )
            # 1) 对新代码走建项授权（admin/partner 直通；manager 查有效授权；其他角色 403）
            if actor is None:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error_code": "COMPANY_CREATION_NOT_AUTHORIZED",
                        "message": "修改企业代码需要该代码的建项授权：内部调用未提供操作者，已拒绝",
                    },
                )
            from app.services.project_creation_grant_service import (
                ProjectCreationGrantStale,
                authorize_creation_codes,
                lock_and_revalidate_creation_codes,
            )

            try:
                snapshots = await authorize_creation_codes(
                    db, actor, [normalized_new_code], entrypoint="wizard_company_code",
                )
            except HTTPException as exc:
                # 授权拒绝（403 dict）沿用授权服务形态，message 换成向导口径（R2.5）
                detail = exc.detail
                reason = detail.get("message") if isinstance(detail, dict) else str(detail)
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error_code": "COMPANY_CREATION_NOT_AUTHORIZED",
                        "message": f"修改企业代码需要该代码的建项授权：{reason}",
                    },
                ) from exc
            # 2) 年度锁已持有，锁后重验（授权在锁等待期间被撤销/过期 ⇒ 409）
            try:
                await lock_and_revalidate_creation_codes(
                    db, actor, [normalized_new_code], expected_snapshots=snapshots,
                )
            except ProjectCreationGrantStale as exc:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "error_code": "PROJECT_CREATION_GRANT_STALE",
                        "message": "建项授权已变化，请重新提交",
                    },
                ) from exc
        # 3) 唯一性（R2.3：企业代码 / 年度 / 口径任一变化时；排除本项目自身）
        if code_changed or (parsed.audit_year != project.audit_year) or scope_changed:
            if normalized_new_code is not None:
                ok, err = validate_uscc(normalized_new_code)
                if not ok:
                    raise HTTPException(
                        status_code=422, detail=format_code_error("企业代码", err)
                    )
                is_unique, uniqueness_error = await check_uniqueness(
                    normalized_new_code,
                    parsed.audit_year,
                    parsed.report_scope or DEFAULT_REPORT_SCOPE,
                    db,
                    exclude_project_id=project.id,
                )
                if not is_unique:
                    raise HTTPException(status_code=409, detail=uniqueness_error)
        # 4) 影响检查（R6：按旧代码、同年度；有引用 409 COMPANY_CODE_IN_USE）
        if code_changed and current_code is not None:
            from app.services.company_code_change_guard import (
                code_change_impacts,
                raise_if_code_in_use,
            )

            impacts = await code_change_impacts(db, project, current_code, project.audit_year)
            raise_if_code_in_use(impacts)
        notices = await prepare_group_fields(
            db, parsed, project_id=project.id,
            report_scope=parsed.report_scope or DEFAULT_REPORT_SCOPE, inherit=False,
            previous_parent_code=project.parent_company_code,
            previous_ultimate_code=project.ultimate_company_code,
        )
        basic_info, custom_template_snapshot = _normalize_basic_info(
            parsed,
            existing_basic_info.data if existing_basic_info is not None else None,
        )
        step_data = basic_info.model_dump(mode="json")
        if custom_template_snapshot is not None:
            step_data["custom_template_snapshot"] = custom_template_snapshot
        role_change_baseline = {project.id: project.relation_to_parent}
        _sync_basic_info_to_project(project, basic_info)
        _store_classification_view(step_data, project)
        if previous_year != project.audit_year:
            role_change_baseline.clear()
        notices += await propagate_to_counterpart(db, project, role_change_baseline=role_change_baseline)
        # 需求 7.2：保存基本信息后重算派生链接；改了审计年度时新旧两个年度都要算
        from app.services.group_links import sync_group_links

        for year in sorted({y for y in (previous_year, project.audit_year) if y}):
            await sync_group_links(
                db, year, role_change_baseline=role_change_baseline if year == project.audit_year else None,
                notices=notices,
            )

    state.steps[step.value] = WizardStepData(
        step=step,
        data=step_data,
        completed=True,
    )
    state.current_step = step

    # 持久化
    project.wizard_state = state.model_dump(mode="json")
    await db.commit()
    await db.refresh(project)
    saved = _parse_wizard_state(project)
    return WizardStepSaveResponse(**saved.model_dump(), notices=notices)


# ---------------------------------------------------------------------------
# validate_step
# ---------------------------------------------------------------------------


async def validate_step(
    project_id: UUID,
    step: WizardStep,
    db: AsyncSession,
) -> ValidationResult:
    """校验指定步骤是否满足前进条件（必填字段 + 步骤依赖）。

    Validates: Requirements 1.8
    """
    project = await _get_project_or_404(db, project_id)
    state = _parse_wizard_state(project)
    messages: list[ValidationMessage] = []

    # 1. 检查步骤依赖
    deps = STEP_DEPENDENCIES.get(step, [])
    for dep in deps:
        dep_step = state.steps.get(dep.value)
        if dep_step is None or not dep_step.completed:
            messages.append(
                ValidationMessage(
                    field=dep.value,
                    message=f"前置步骤「{dep.value}」尚未完成",
                    severity="error",
                )
            )

    # 2. 检查步骤特定的必填字段
    if step == WizardStep.basic_info:
        step_data = state.steps.get(WizardStep.basic_info.value)
        if step_data is None:
            messages.append(
                ValidationMessage(
                    field="basic_info",
                    message="基本信息尚未填写",
                    severity="error",
                )
            )
        else:
            for field in BASIC_INFO_REQUIRED_FIELDS:
                val = step_data.data.get(field)
                if val is None or (isinstance(val, str) and not val.strip()):
                    messages.append(
                        ValidationMessage(
                            field=field,
                            message=f"必填字段「{field}」缺失",
                            severity="error",
                        )
                    )
            messages.extend(_validate_custom_template_messages(step_data.data))

    elif step == WizardStep.confirmation:
        basic_info_step = state.steps.get(WizardStep.basic_info.value)
        if basic_info_step is not None:
            messages.extend(_validate_custom_template_messages(basic_info_step.data))

    return ValidationResult(valid=len(messages) == 0, messages=messages)


# ---------------------------------------------------------------------------
# confirm_project
# ---------------------------------------------------------------------------


async def confirm_project(
    project_id: UUID,
    db: AsyncSession,
    changed_by: UUID | None = None,
) -> Project:
    """确认创建，状态 created → planning。

    确认后从向导状态派生结构化"适用准则"并写入统一准则源
    （applicable_standard_v2），同时发出 STANDARD_CHANGED 事件。
    准则派生失败不影响向导确认本身（次要关注点，须保持向导确认稳健）。

    Validates: Requirements 1.7, 1.2
    """
    project = await _get_project_or_404(db, project_id)

    # 已归档项目只读：向导确认会把状态改成 planning，等于把归档项目拉回活跃态，
    # 而 ACNR 目录版本锁还留在原处 —— 项目活跃却按旧目录解析（T18 / 需求 7.3）。
    # 归档项目要改先走「解除归档」（那里会同时解锁），不从向导绕过去。
    if project.status == ProjectStatus.archived:
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "PROJECT_ARCHIVED",
                "message": "项目已归档，不能确认向导；如需修改请先解除归档",
            },
        )

    if project.status != ProjectStatus.created:
        raise HTTPException(
            status_code=400,
            detail=f"项目状态为 {project.status.value}，无法确认（仅 created 状态可确认；planning 项目已确认无需重复）",
        )

    # 校验确认步骤
    validation = await validate_step(project_id, WizardStep.confirmation, db)
    if not validation.valid:
        field_list = ", ".join(m.field for m in validation.messages)
        raise HTTPException(
            status_code=400,
            detail=f"向导校验未通过，缺失步骤: {field_list}",
        )

    # 更新状态
    state = _parse_wizard_state(project)
    state.completed = True
    project.wizard_state = state.model_dump(mode="json")
    project.status = ProjectStatus.planning

    await db.commit()
    await db.refresh(project)

    # 向导确认后派生并写入统一准则源（需求 1.2）。
    # 局部导入避免模块加载期的循环依赖（StandardUnificationService
    # 依赖 event_bus / models）。准则派生失败不阻断向导确认。
    try:
        from app.services.standard_unification_service import (
            StandardUnificationService,
        )

        svc = StandardUnificationService(db)
        derived = svc.derive_from_wizard(project.wizard_state)
        await svc.set_standard(
            project.id,
            derived,
            changed_by=changed_by or project.manager_id or project.id,
        )
        # set_standard 只 flush 不 commit，由调用方统一提交事务
        await db.commit()
        await db.refresh(project)
    except Exception:  # noqa: BLE001 — 派生为次要关注点，不应使向导确认失败
        logger.warning(
            "确认项目 %s 后派生统一准则源失败（向导确认本身已成功）",
            project_id,
            exc_info=True,
        )

    return project
