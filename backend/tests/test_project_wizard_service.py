"""ProjectWizardService 单元测试

Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.7, 1.8
"""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.base import Base, ProjectStatus
from app.models.core import Project
from app.models.audit_platform_schemas import (
    BasicInfoSchema,
    WizardStep,
)

# SQLite JSONB compat
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"
test_engine = create_async_engine(TEST_DATABASE_URL, echo=False)


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    """每个测试独立的内存数据库会话（每次重建表）。"""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        yield session


def _make_basic_info(**overrides) -> BasicInfoSchema:
    """构造 BasicInfoSchema 测试数据。

    company_code / short_name 自 project-creation-enhancement（2026-06-05）起为必填，
    本 helper 原先未提供 ⇒ 本文件 17 条用例在 HEAD 上全部因构造失败而红（预存失败，
    consol-tree-three-code-autobuild 任务 3.7 补齐；代码为合法 18 位 USCC）。
    """
    defaults = {
        "client_name": "测试客户",
        "audit_year": 2024,
        "project_type": "annual",
        "accounting_standard": "enterprise",
        "company_code": "91110000710931130E",
        "short_name": "测试客户",
    }
    defaults.update(overrides)
    return BasicInfoSchema(**defaults)


async def _complete_confirmation_steps(project_id: uuid.UUID, db_session: AsyncSession) -> None:
    from app.services import project_wizard_service as svc

    await svc.update_step(
        project_id,
        WizardStep.account_import,
        {"file_name": "chart.xlsx", "imported_count": 100},
        db_session,
    )
    await svc.update_step(
        project_id,
        WizardStep.account_mapping,
        {"mapped_count": 10, "total_count": 10, "completion_rate": 100},
        db_session,
    )
    await svc.update_step(
        project_id,
        WizardStep.materiality,
        {"benchmark_type": "revenue"},
        db_session,
    )
    await svc.update_step(
        project_id,
        WizardStep.team_assignment,
        {"members": []},
        db_session,
    )


# ===================================================================
# create_project
# ===================================================================


class TestCreateProject:
    """Validates: Requirements 1.2, 1.3"""

    @pytest.mark.asyncio
    async def test_create_project_success(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        data = _make_basic_info()
        project = await svc.create_project(data, db_session)

        assert project.id is not None
        assert project.client_name == "测试客户"
        assert project.status == ProjectStatus.created
        assert project.wizard_state is not None
        # basic_info 步骤应已完成
        assert project.wizard_state["steps"]["basic_info"]["completed"] is True

    @pytest.mark.asyncio
    async def test_create_project_with_partner_and_manager(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        partner_id = uuid.uuid4()
        manager_id = uuid.uuid4()
        data = _make_basic_info(signing_partner_id=partner_id, manager_id=manager_id)
        project = await svc.create_project(data, db_session)

        assert project.partner_id == partner_id
        assert project.manager_id == manager_id

    @pytest.mark.asyncio
    async def test_create_project_name_format(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        data = _make_basic_info(client_name="ABC公司", audit_year=2025)
        project = await svc.create_project(data, db_session)

        assert project.name == "ABC公司_2025"


# ===================================================================
# get_wizard_state
# ===================================================================


class TestGetWizardState:
    """Validates: Requirements 1.4, 1.5"""

    @pytest.mark.asyncio
    async def test_get_wizard_state_after_create(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        data = _make_basic_info()
        project = await svc.create_project(data, db_session)
        state = await svc.get_wizard_state(project.id, db_session)

        assert state.project_id == project.id
        assert state.current_step == WizardStep.basic_info
        assert state.completed is False
        assert "basic_info" in state.steps

    @pytest.mark.asyncio
    async def test_get_wizard_state_not_found(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        with pytest.raises(Exception) as exc_info:
            await svc.get_wizard_state(uuid.uuid4(), db_session)
        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_resume_preserves_step_data(self, db_session: AsyncSession):
        """断点续做：退出后重新进入恢复已保存步骤数据。"""
        from app.services import project_wizard_service as svc

        data = _make_basic_info()
        project = await svc.create_project(data, db_session)

        # 更新 account_import 步骤
        await svc.update_step(
            project.id,
            WizardStep.account_import,
            {"file_name": "chart.xlsx", "imported_count": 100},
            db_session,
        )

        # 模拟"退出后重新进入"：重新获取状态
        state = await svc.get_wizard_state(project.id, db_session)
        assert "account_import" in state.steps
        assert state.steps["account_import"].data["file_name"] == "chart.xlsx"
        assert state.steps["account_import"].data["imported_count"] == 100


# ===================================================================
# update_step
# ===================================================================


class TestUpdateStep:
    """Validates: Requirements 1.3, 1.4, 1.5, 1.8"""

    @pytest.mark.asyncio
    async def test_update_step_success(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        state = await svc.update_step(
            project.id,
            WizardStep.account_import,
            {"file_name": "test.xlsx"},
            db_session,
        )

        assert "account_import" in state.steps
        assert state.steps["account_import"].completed is True
        assert state.current_step == WizardStep.account_import

    @pytest.mark.asyncio
    async def test_update_step_dependency_not_met(self, db_session: AsyncSession):
        """跳过前置步骤应报错。"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)

        with pytest.raises(Exception) as exc_info:
            # account_mapping 依赖 account_import，但 account_import 未完成
            await svc.update_step(
                project.id,
                WizardStep.account_mapping,
                {"mappings": []},
                db_session,
            )
        assert exc_info.value.status_code == 400
        assert "account_import" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_update_step_overwrite_existing(self, db_session: AsyncSession):
        """修改已完成步骤的数据。"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)

        # 第一次更新
        await svc.update_step(
            project.id,
            WizardStep.account_import,
            {"file_name": "old.xlsx"},
            db_session,
        )

        # 第二次更新（覆盖）
        state = await svc.update_step(
            project.id,
            WizardStep.account_import,
            {"file_name": "new.xlsx"},
            db_session,
        )

        assert state.steps["account_import"].data["file_name"] == "new.xlsx"

    @pytest.mark.asyncio
    async def test_update_step_after_confirm_rejected(self, db_session: AsyncSession):
        """项目已确认后不能修改向导步骤。"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)

        # 手动将状态改为 planning（模拟已确认）
        project.status = ProjectStatus.planning
        await db_session.commit()

        with pytest.raises(Exception) as exc_info:
            await svc.update_step(
                project.id,
                WizardStep.account_import,
                {"file_name": "test.xlsx"},
                db_session,
            )
        assert exc_info.value.status_code == 400
        assert "已确认" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_basic_info_editable_in_execution_and_scope_switch(self, db_session: AsyncSession):
        """执行中的单户项目可把报表类型改为合并（建企业树用）。"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        project.status = ProjectStatus.execution
        await db_session.commit()

        data = _make_basic_info(report_scope="consolidated").model_dump(mode="json")
        await svc.update_step(project.id, WizardStep.basic_info, data, db_session)

        await db_session.refresh(project)
        assert project.report_scope == "consolidated"
        assert project.status == ProjectStatus.execution

    @pytest.mark.asyncio
    async def test_basic_info_rejected_when_archived(self, db_session: AsyncSession):
        """已归档项目不能改基本信息，且提示解除归档。"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        project.status = ProjectStatus.archived
        await db_session.commit()

        data = _make_basic_info(report_scope="consolidated").model_dump(mode="json")
        with pytest.raises(Exception) as exc_info:
            await svc.update_step(project.id, WizardStep.basic_info, data, db_session)
        assert exc_info.value.status_code == 400
        assert "归档" in str(exc_info.value.detail)


# ===================================================================
# validate_step
# ===================================================================


class TestValidateStep:
    """Validates: Requirements 1.8"""

    @pytest.mark.asyncio
    async def test_validate_basic_info_valid(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        result = await svc.validate_step(project.id, WizardStep.basic_info, db_session)

        assert result.valid is True
        assert len(result.messages) == 0

    @pytest.mark.asyncio
    async def test_validate_step_dependency_missing(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        # 校验 account_mapping，但 account_import 未完成
        result = await svc.validate_step(
            project.id, WizardStep.account_mapping, db_session
        )

        assert result.valid is False
        assert any("account_import" in m.field for m in result.messages)

    @pytest.mark.asyncio
    async def test_validate_confirmation_all_steps_needed(self, db_session: AsyncSession):
        """确认只需 basic_info（其他步骤可后续补充，不阻塞创建）"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        result = await svc.validate_step(
            project.id, WizardStep.confirmation, db_session
        )

        # basic_info 在 create_project 时已自动保存，所以确认应直接通过
        assert result.valid is True

    @pytest.mark.asyncio
    async def test_validate_confirmation_ready_after_required_steps(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        await _complete_confirmation_steps(project.id, db_session)

        result = await svc.validate_step(
            project.id, WizardStep.confirmation, db_session
        )

        assert result.valid is True
        assert len(result.messages) == 0


# ===================================================================
# confirm_project
# ===================================================================


class TestConfirmProject:
    """Validates: Requirements 1.7"""

    @pytest.mark.asyncio
    async def test_confirm_project_success(self, db_session: AsyncSession):
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        await _complete_confirmation_steps(project.id, db_session)

        confirmed = await svc.confirm_project(project.id, db_session)

        assert confirmed.status == ProjectStatus.planning
        state = svc._parse_wizard_state(confirmed)
        assert state.completed is True

    @pytest.mark.asyncio
    async def test_confirm_project_missing_required_steps(self, db_session: AsyncSession):
        """basic_info 已有时确认应成功（其他步骤不再阻塞）"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)

        # basic_info 在 create 时自动保存，所以确认不应报错
        result = await svc.confirm_project(project.id, db_session)
        assert result.status.value == "planning"

    @pytest.mark.asyncio
    async def test_confirm_project_missing_basic_info_step(self, db_session: AsyncSession):
        """即使 wizard_state.steps 为空，确认也应成功（向导已简化，无前置依赖）"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        project.wizard_state = {**project.wizard_state, "steps": {}}
        await db_session.commit()

        # 确认不再阻塞（无前置步骤依赖）
        result = await svc.confirm_project(project.id, db_session)
        assert result.status.value == "planning"

    @pytest.mark.asyncio
    async def test_confirm_project_already_planning(self, db_session: AsyncSession):
        """已经是 planning 状态的项目不能再次确认。"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(_make_basic_info(), db_session)
        project.status = ProjectStatus.planning
        await db_session.commit()

        with pytest.raises(Exception) as exc_info:
            await svc.confirm_project(project.id, db_session)
        assert exc_info.value.status_code == 400
        assert "planning" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("template_type", "report_scope"),
        [("listed", "consolidated"), ("listed", "standalone"), ("soe", "consolidated")],
    )
    async def test_confirm_keeps_wizard_standard(
        self, db_session: AsyncSession, template_type: str, report_scope: str
    ):
        """确认后准则与向导填的一致：原先一确认就被改成国企单户（spec consol-autotree-residual-closure R6）。"""
        from app.services import project_wizard_service as svc

        project = await svc.create_project(
            _make_basic_info(template_type=template_type, report_scope=report_scope), db_session
        )
        await db_session.commit()

        confirmed = await svc.confirm_project(project.id, db_session)

        assert (confirmed.template_type, confirmed.report_scope) == (template_type, report_scope)
        assert confirmed.applicable_standard_v2 == {
            "entity_type": template_type,
            "scope": report_scope,
            "stage": "normal",
        }
        data = confirmed.wizard_state["steps"]["basic_info"]["data"]
        assert (data["template_type"], data["report_scope"]) == (template_type, report_scope)
