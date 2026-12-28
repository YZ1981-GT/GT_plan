"""Tests for Task 6.4 (Formula DSL Extension) and Task 9.4 (Custom Coding)

- FormulaEngine: register/unregister/list custom functions, execute custom expressions
- GTCodingService: create/update/delete custom coding, clone for project
- API endpoints for both features

Validates: Requirements 4.3, 7.4
"""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.base import Base, UserRole, ProjectStatus
from app.models.core import User, Project
from app.models.gt_coding_models import GTWpCoding, GT_CODING_SEED_DATA
from app.models.audit_platform_models import TrialBalance, AccountCategory
# 接口用例导入 app.main 后会注册附件版本表（外键指向 asset_blobs），而 asset_blobs 的模型模块没人导入 ⇒
# 下一个用例的全量 create_all 报 NoReferencedTableError（HEAD 上接口类用例因此全部 setup 失败）
import app.models.asset_blob_models  # noqa: E402, F401

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"
test_engine = create_async_engine(TEST_DATABASE_URL, echo=False)

FAKE_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
FAKE_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest.fixture(autouse=True)
def _isolate_custom_functions():
    """自定义函数注册表自 spec formula-hub-integrity-closure 任务 33（ADR-FHIC-17）起是模块级单一注册表，
    不再挂在 FormulaEngine 实例上 ⇒ 每个用例结束注销它新注册的函数，免得用例之间互相看见（原 list 用例数到 3）。"""
    from app.services.formula_custom_functions import get_custom_registry, unregister_custom_function

    before = set(get_custom_registry())
    yield
    for name in set(get_custom_registry()) - before:
        unregister_custom_function(name)


@pytest_asyncio.fixture
async def seeded_db(db_session: AsyncSession):
    user = User(id=FAKE_USER_ID, username="tester", email="t@t.com",
                hashed_password="x", role=UserRole.auditor)
    db_session.add(user)
    project = Project(id=FAKE_PROJECT_ID, name="测试项目", client_name="测试客户",
                      status=ProjectStatus.created)
    db_session.add(project)
    await db_session.commit()
    return {"user_id": FAKE_USER_ID, "project_id": FAKE_PROJECT_ID}


# ═══════════════════════════════════════════════════════════════════════
# Task 6.4: Formula DSL Extension Tests
# ═══════════════════════════════════════════════════════════════════════


class TestFormulaCustomFunctions:

    @pytest.mark.asyncio
    async def test_register_custom_function(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        result = engine.register_custom_function(
            name="NET_CHANGE",
            expression="TB(account_code, '期末余额') - TB(account_code, '年初余额')",
            description="净变动额",
        )
        assert result["name"] == "NET_CHANGE"
        assert result["registered"] is True

    @pytest.mark.asyncio
    async def test_register_duplicate_builtin(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        with pytest.raises(ValueError, match="内置函数"):
            engine.register_custom_function(name="TB", expression="TB('1001', '期末余额')")

    @pytest.mark.asyncio
    async def test_register_empty_name(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        with pytest.raises(ValueError, match="不能为空"):
            engine.register_custom_function(name="", expression="TB('1001', '期末余额')")

    @pytest.mark.asyncio
    async def test_register_invalid_expression(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        with pytest.raises(ValueError, match="语法不合法"):
            engine.register_custom_function(name="BAD", expression="import os")

    @pytest.mark.asyncio
    async def test_register_dangerous_expression(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        with pytest.raises(ValueError, match="语法不合法"):
            engine.register_custom_function(name="EVIL", expression="exec('rm -rf /')")

    @pytest.mark.asyncio
    async def test_unregister_custom_function(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        engine.register_custom_function(
            name="TEST_FUNC", expression="TB('1001', '期末余额')"
        )
        assert engine.unregister_custom_function("TEST_FUNC") is True
        assert engine.unregister_custom_function("TEST_FUNC") is False

    @pytest.mark.asyncio
    async def test_list_custom_functions(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        engine.register_custom_function(
            name="FUNC_A", expression="TB('1001', '期末余额')", description="函数A"
        )
        engine.register_custom_function(
            name="FUNC_B", expression="TB('1002', '期末余额')", description="函数B"
        )
        funcs = engine.list_custom_functions()
        assert len(funcs) == 2
        names = [f["name"] for f in funcs]
        assert "FUNC_A" in names
        assert "FUNC_B" in names

    @pytest.mark.asyncio
    async def test_list_all_functions(self):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        engine.register_custom_function(
            name="MY_FUNC", expression="TB('1001', '期末余额')"
        )
        all_funcs = engine.list_all_functions()
        built_in_names = [f["name"] for f in all_funcs if f.get("category") != "自定义"]
        custom_names = [f["name"] for f in all_funcs if f.get("category") == "自定义"]
        assert "TB" in built_in_names
        assert "SUM_TB" in built_in_names
        assert "MY_FUNC" in custom_names

    @pytest.mark.asyncio
    async def test_execute_custom_function(self, db_session, seeded_db):
        from app.services.formula_engine import FormulaEngine
        # Insert trial balance data
        tb = TrialBalance(
            project_id=FAKE_PROJECT_ID, year=2024,
            company_code="001",
            standard_account_code="1001", account_name="库存现金",
            account_category=AccountCategory.asset,
            opening_balance=1000, unadjusted_amount=1500,
            aje_adjustment=0, rje_adjustment=0, audited_amount=1500,
        )
        db_session.add(tb)
        await db_session.commit()

        engine = FormulaEngine()
        engine.register_custom_function(
            name="NET_CHANGE",
            expression="TB('1001', '期末余额') - TB('1001', '年初余额')",
            description="净变动额",
        )
        direct = await engine.execute(db_session, FAKE_PROJECT_ID, 2024, 'TB', {
            'formula': "TB('1001', '期末余额') - TB('1001', '年初余额')",
        })
        assert direct['value'] == 500.0, direct
        result = await engine.execute(
            db_session, FAKE_PROJECT_ID, 2024, "NET_CHANGE",
            {"formula": "NET_CHANGE()"},
        )
        assert result["error"] is None
        assert result["value"] == 500.0  # 1500 - 1000
        engine.register_custom_function(name='NESTED_NET', expression='NET_CHANGE() + NET_CHANGE()')
        nested = await engine.execute(db_session, FAKE_PROJECT_ID, 2024, 'custom', {'formula': 'NESTED_NET()'})
        assert nested['ok'] and nested['value'] == 1000.0
        engine.register_custom_function(name='NO_ACCOUNT', expression="TB('9999','期末余额')")
        missing = await engine.execute(db_session, FAKE_PROJECT_ID, 2024, 'custom', {'formula': 'NO_ACCOUNT()'})
        assert missing['state'] == 'missing' and missing['value'] is None
        assert '9999' in missing['error']

    @pytest.mark.asyncio
    async def test_execute_unknown_custom_function(self, db_session, seeded_db):
        from app.services.formula_engine import FormulaEngine
        engine = FormulaEngine()
        result = await engine.execute(
            db_session, FAKE_PROJECT_ID, 2024, "NONEXISTENT", {}
        )
        # Engine returns value=0 with no error when formula is empty/missing
        assert result["value"] == 0
        assert result["error"] is None

    @pytest.mark.asyncio
    async def test_expression_validation(self):
        from app.services.formula_engine import _validate_custom_expression
        assert _validate_custom_expression("TB('1001', '期末余额')") is True
        assert _validate_custom_expression("TB('1001', '期末余额') + SUM_TB('10', '期末余额')") is True
        assert _validate_custom_expression("") is False
        assert _validate_custom_expression("import os") is False
        assert _validate_custom_expression("__builtins__") is False
        assert _validate_custom_expression("hello world") is False


# ═══════════════════════════════════════════════════════════════════════
# Task 9.4: Custom Coding Tests
# ═══════════════════════════════════════════════════════════════════════


class TestCustomCoding:

    @pytest.mark.asyncio
    async def test_create_custom_coding(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        result = await svc.create_custom_coding(
            db_session,
            code_prefix="X",
            code_range="X1-X5",
            cycle_name="自定义循环",
            wp_type="substantive",
            description="自定义实质性程序",
            sort_order=900,
        )
        await db_session.commit()
        assert result["code_prefix"] == "X"
        assert result["code_range"] == "X1-X5"
        assert result["cycle_name"] == "自定义循环"

    @pytest.mark.asyncio
    async def test_create_duplicate_coding(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        await svc.create_custom_coding(
            db_session, code_prefix="X", code_range="X1",
            cycle_name="测试", wp_type="substantive",
        )
        await db_session.commit()
        with pytest.raises(ValueError, match="已存在"):
            await svc.create_custom_coding(
                db_session, code_prefix="X", code_range="X1",
                cycle_name="测试2", wp_type="substantive",
            )

    @pytest.mark.asyncio
    async def test_create_invalid_wp_type(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        with pytest.raises(ValueError, match="无效的底稿类型"):
            await svc.create_custom_coding(
                db_session, code_prefix="X", code_range="X2",
                cycle_name="测试", wp_type="invalid_type",
            )

    @pytest.mark.asyncio
    async def test_update_custom_coding(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        created = await svc.create_custom_coding(
            db_session, code_prefix="Y", code_range="Y1",
            cycle_name="原名称", wp_type="completion",
        )
        await db_session.commit()

        updated = await svc.update_custom_coding(
            db_session, uuid.UUID(created["id"]),
            {"cycle_name": "新名称", "description": "更新描述"},
        )
        assert updated["cycle_name"] == "新名称"
        assert updated["description"] == "更新描述"

    @pytest.mark.asyncio
    async def test_update_nonexistent(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        with pytest.raises(ValueError, match="编码不存在"):
            await svc.update_custom_coding(db_session, uuid.uuid4(), {"cycle_name": "x"})

    @pytest.mark.asyncio
    async def test_delete_custom_coding(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        created = await svc.create_custom_coding(
            db_session, code_prefix="Z", code_range="Z99",
            cycle_name="待删除", wp_type="general",
        )
        await db_session.commit()

        result = await svc.delete_custom_coding(db_session, uuid.UUID(created["id"]))
        assert result["deleted"] is True

        # 验证已软删除（列表中不可见）
        codings = await svc.list_codings(db_session)
        ids = [c["id"] for c in codings]
        assert created["id"] not in ids

    @pytest.mark.asyncio
    async def test_delete_nonexistent(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        with pytest.raises(ValueError, match="编码不存在"):
            await svc.delete_custom_coding(db_session, uuid.uuid4())

    @pytest.mark.asyncio
    async def test_clone_coding_for_project(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        # 先加载种子数据
        await svc.load_seed_data(db_session)
        await db_session.commit()

        result = await svc.clone_coding_for_project(db_session, FAKE_PROJECT_ID)
        await db_session.commit()
        assert result["cloned"] > 0
        assert result["project_id"] == str(FAKE_PROJECT_ID)

    @pytest.mark.asyncio
    async def test_clone_coding_with_prefix_filter(self, db_session, seeded_db):
        from app.services.gt_coding_service import GTCodingService
        svc = GTCodingService()
        await svc.load_seed_data(db_session)
        await db_session.commit()

        result = await svc.clone_coding_for_project(
            db_session, FAKE_PROJECT_ID, source_prefix="D"
        )
        await db_session.commit()
        assert result["cloned"] == 1  # Only D prefix


# ═══════════════════════════════════════════════════════════════════════
# API Endpoint Tests
# ═══════════════════════════════════════════════════════════════════════


@pytest_asyncio.fixture
async def client(db_session: AsyncSession, seeded_db):
    from app.main import app
    from tests._test_auth_helper import override_auth

    async with override_auth(app, db_session=db_session) as c:
        yield c


def _error_code(resp) -> str | None:
    """经 ``app.main`` 的错误信封是 ``{code, message: detail}``；裸 FastAPI 是 ``{detail}``。"""
    body = resp.json()
    detail = body.get("detail") if isinstance(body.get("detail"), dict) else body.get("message")
    return detail.get("error_code") if isinstance(detail, dict) else None


class TestFormulaDSLAPI:

    @pytest.mark.asyncio
    async def test_list_all_functions_api(self, client):
        resp = await client.get("/api/formula/functions")
        assert resp.status_code == 200
        data = resp.json().get("data", resp.json())
        names = [f["name"] for f in data]
        assert "TB" in names
        assert "SUM_TB" in names

    # 自定义函数已落库（迁移 V290，tmp_formula_review2 任务 1）：写接口从 501 停用改为真注册/注销。
    # 落库走 async（路由注入 get_db 会话），本用例的 SQLite 夹具建了 formula_custom_functions 表。
    @pytest.mark.asyncio
    async def test_register_custom_function_api_persists(self, client):
        resp = await client.post("/api/formula/custom-functions", json={
            "name": "MY_NET",
            "expression": "TB('1001', '期末余额') - TB('1001', '年初余额')",
            "description": "净变动",
            "param_names": [],
        })
        assert resp.status_code == 200, resp.text
        data = resp.json().get("data", resp.json())
        assert data["registered"] is True
        assert data["name"] == "MY_NET"
        # 进程内注册表可见
        from app.services.formula_custom_functions import get_custom_registry
        assert "MY_NET" in get_custom_registry()

    @pytest.mark.asyncio
    async def test_register_custom_function_invalid_expression_422(self, client):
        resp = await client.post("/api/formula/custom-functions", json={
            "name": "BAD_FN", "expression": "import os", "param_names": [],
        })
        assert resp.status_code == 422, resp.text
        detail = resp.json().get("detail") or resp.json().get("message")
        assert detail.get("error_code") == "FORMULA_CUSTOM_FUNCTION_INVALID"

    @pytest.mark.asyncio
    async def test_list_custom_functions_api_still_works(self, client):
        resp = await client.get("/api/formula/custom-functions")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_unregister_custom_function_api_persists(self, client):
        from app.services.formula_custom_functions import get_custom_registry, register_custom_function, \
            unregister_custom_function

        register_custom_function(name="KEEP_ME", expression="1+1")  # 服务层注册（进程内）
        try:
            resp = await client.delete("/api/formula/custom-functions/KEEP_ME")
            # DB 无该行（仅进程内注册）⇒ 404（落库版语义：DB 是真源）
            assert resp.status_code == 404, resp.text
            assert "KEEP_ME" in get_custom_registry(), "404 时不得动进程内注册表"
        finally:
            unregister_custom_function("KEEP_ME")


class TestCustomCodingAPI:

    @pytest.mark.asyncio
    async def test_create_coding_api(self, client):
        resp = await client.post("/api/gt-coding", json={
            "code_prefix": "X",
            "code_range": "X1-X5",
            "cycle_name": "自定义循环",
            "wp_type": "substantive",
            "description": "测试自定义编码",
        })
        assert resp.status_code == 200
        data = resp.json().get("data", resp.json())
        assert data["code_prefix"] == "X"

    @pytest.mark.asyncio
    async def test_create_invalid_type_api(self, client):
        resp = await client.post("/api/gt-coding", json={
            "code_prefix": "X",
            "code_range": "X99",
            "cycle_name": "测试",
            "wp_type": "bad_type",
        })
        assert resp.status_code == 400

    @pytest.mark.asyncio
    async def test_update_coding_api(self, client):
        # Create first
        create_resp = await client.post("/api/gt-coding", json={
            "code_prefix": "U",
            "code_range": "U1",
            "cycle_name": "原名",
            "wp_type": "completion",
        })
        coding_id = create_resp.json().get("data", create_resp.json())["id"]

        resp = await client.put(f"/api/gt-coding/{coding_id}", json={
            "cycle_name": "新名",
            "description": "已更新",
        })
        assert resp.status_code == 200
        data = resp.json().get("data", resp.json())
        assert data["cycle_name"] == "新名"

    @pytest.mark.asyncio
    async def test_delete_coding_api(self, client):
        create_resp = await client.post("/api/gt-coding", json={
            "code_prefix": "D",
            "code_range": "DEL1",
            "cycle_name": "待删",
            "wp_type": "general",
        })
        coding_id = create_resp.json().get("data", create_resp.json())["id"]

        resp = await client.delete(f"/api/gt-coding/{coding_id}")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_delete_nonexistent_api(self, client):
        resp = await client.delete(f"/api/gt-coding/{uuid.uuid4()}")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_clone_coding_api(self, client):
        # Load seed data first
        await client.post("/api/gt-coding/seed")

        resp = await client.post(
            f"/api/projects/{FAKE_PROJECT_ID}/clone-coding",
            json={},
        )
        assert resp.status_code == 200
        data = resp.json().get("data", resp.json())
        assert data["cloned"] > 0
