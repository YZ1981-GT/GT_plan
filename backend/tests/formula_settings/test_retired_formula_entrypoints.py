"""名不副实的公式入口如实化（spec formula-management-repair-closure R3.2 / R3.3）。

- 旧 Excel 公式导入：``_import_formulas`` 调用的 ``cell_formula_evaluator.save_formula_batch`` 从未存在 ⇒ 每次导入都整批
  失败（失败原因是 ImportError 原文）。下线为 410 并指向「公式包」；类型清单与模板下载照旧（枚举保留）。
- 自定义函数写接口（注册 / 注销）按 V290 校验持久化、失败回滚及重载。
"""
from __future__ import annotations

import ast
import io
import uuid
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.deps import get_current_user
import sqlalchemy as sa
from app.routers import formula, import_templates
from tests._test_auth_helper import FakeAuthUser, override_auth

FUNCTIONS = '/api/formula/custom-functions'

APP_ROOT = Path(__file__).resolve().parents[2] / "app"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    async def _no_db():
        yield object()  # 哨兵：已下线的类型若真去用会话会 AttributeError ⇒ 500，不会是 410

    async def _deny_permission(*_a, **_k):
        raise AssertionError("已下线的导入类型不应走到项目权限校验")

    monkeypatch.setattr("app.deps.assert_project_permission", _deny_permission)
    app = FastAPI()
    app.include_router(import_templates.router)
    app.dependency_overrides[get_current_user] = lambda: FakeAuthUser()
    app.dependency_overrides[get_db] = _no_db
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _xlsx() -> dict:
    return {"file": ("公式.xlsx", io.BytesIO(b"PK\x03\x04"), "application/vnd.ms-excel")}


@pytest.mark.parametrize("action", ["validate", "import"])
def test_formula_excel_import_is_gone_with_pointer_to_package(client, action):
    params = {"project_id": str(uuid.uuid4()), "year": 2025} if action == "import" else {}
    r = client.post(f"/api/import-templates/formula/{action}", files=_xlsx(), params=params)
    assert r.status_code == 410, r.text
    detail = r.json()["detail"]
    assert detail["error_code"] == "IMPORT_TYPE_RETIRED" and "公式包" in detail["message"]


def test_type_list_and_template_download_still_work(client):
    assert "formula" in {t["type"] for t in client.get("/api/import-templates/types").json()}
    assert client.get("/api/import-templates/formula/download").status_code == 200


def test_other_import_types_are_untouched(client):
    """只停公式：别的类型照常走上传校验（非 Excel 文件 400），不会被 410 波及。"""
    r = client.post("/api/import-templates/staff/validate",
                    files={"file": ("人员.txt", io.BytesIO(b"x"), "text/plain")})
    assert r.status_code == 400 and "xlsx" in r.json()["detail"]


def test_ghost_batch_import_is_removed_from_source():
    """调用不存在函数的导入实现已删：模块里不再引用 save_formula_batch，也不再有 _import_formulas。"""
    tree = ast.parse((APP_ROOT / "routers" / "import_templates.py").read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert "save_formula_batch" not in imported and "_import_formulas" not in defined


@pytest.fixture
async def function_db(tmp_path, monkeypatch):
    from copy import deepcopy
    from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from app.models.formula_custom_function_models import FormulaCustomFunctionRow
    from app.services import formula_custom_functions as custom, formula_engine

    path = (tmp_path / 'functions.db').as_posix()
    monkeypatch.setattr(SQLiteTypeCompiler, 'visit_JSONB', SQLiteTypeCompiler.visit_JSON, raising=False)
    monkeypatch.setattr(custom, '_sync_engine_for_load', lambda: sa.create_engine(f'sqlite:///{path}'))
    monkeypatch.setattr(custom, '_db_available', False)
    monkeypatch.setattr(custom, '_custom_registry', deepcopy(custom.get_custom_registry()))
    monkeypatch.setattr(formula_engine, '_REGISTRY', deepcopy(formula_engine._REGISTRY))
    engine = create_async_engine(f'sqlite+aiosqlite:///{path}')
    try:
        async with engine.begin() as conn:
            await conn.run_sync(FormulaCustomFunctionRow.__table__.create)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            yield db
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize('operation', ['create', 'update', 'delete'])
async def test_custom_function_commit_failure_preserves_live_handler(function_db, monkeypatch, operation):
    from unittest.mock import AsyncMock
    from app.services import formula_custom_functions as custom, formula_engine

    app = FastAPI()
    app.include_router(formula.router)
    name = 'V290_TEST'
    async with override_auth(app, db_session=function_db) as http:
        if operation != 'create':
            assert (await http.post(FUNCTIONS, json={'name': name, 'expression': '1+1'})).status_code == 200
        before = formula_engine._REGISTRY.get(name)
        monkeypatch.setattr(function_db, 'commit', AsyncMock(side_effect=sa.exc.SQLAlchemyError('commit failed')))
        if operation == 'delete':
            response = await http.delete(f'{FUNCTIONS}/{name}')
        else:
            response = await http.post(FUNCTIONS, json={'name': name, 'expression': '2+2'})
        assert response.status_code == 503
        assert formula_engine._REGISTRY.get(name) is before
        expected = None if operation == 'create' else '1+1'
        assert custom.get_custom_registry().get(name, {}).get('expression') == expected
        assert await function_db.scalar(sa.text('SELECT expression FROM formula_custom_functions')) == expected


@pytest.mark.asyncio
async def test_custom_function_reload_and_admin_only_writes(function_db):
    from app.services import formula_custom_functions as custom, formula_engine

    app = FastAPI()
    app.include_router(formula.router)
    body = {'name': 'v290_test', 'expression': '1+1'}
    async with override_auth(app, db_session=function_db, user=FakeAuthUser(role='manager')) as http:
        assert (await http.post(FUNCTIONS, json=body)).status_code == 403
        assert (await http.delete(f'{FUNCTIONS}/v290_test')).status_code == 403
    async with override_auth(app, db_session=function_db) as http:
        assert (await http.post(FUNCTIONS, json=body)).status_code == 200
        assert custom.unregister_custom_function('V290_TEST')
        assert custom.load_from_db() == 1
        assert custom.get_custom_registry()['V290_TEST']['expression'] == '1+1'
        assert formula_engine._REGISTRY.get('V290_TEST') is not None
        assert (await http.delete(f'{FUNCTIONS}/v290_test')).status_code == 200
        assert formula_engine._REGISTRY.get('V290_TEST') is None
        custom.register_custom_function('V290_TEST', '1+1')
        assert custom.load_from_db() == 0 and custom.is_db_available()
        assert formula_engine._REGISTRY.get('V290_TEST') is None
