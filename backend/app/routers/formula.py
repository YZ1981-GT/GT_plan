"""取数公式 API 路由

- POST /api/formula/execute — 执行单个公式
- POST /api/formula/batch-execute — 批量执行公式

Validates: Requirements 2.9
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.formula_management.function_support_matrix import FormulaSupportViolation

from app.core.database import get_db
from app.core.redis import get_redis
from app.deps import assert_project_permission, get_current_user, require_project_access, require_role
from app.models.core import User
from app.models.workpaper_schemas import FormulaRequest, FormulaResult
from app.services.formula_budget import (
    batch_seconds,
    execute_seconds,
    require_batch_size,
    run_with_deadline,
)
from app.services.formula_central_execute import (
    EXECUTOR,
    UNSUPPORTED_ERROR_CODE,
    issues_message,
    precheck,
    precheck_issues,
    unsupported_detail,
)
from app.services.formula_engine import FormulaEngine

#: ``/batch-execute`` 单次上限（需求 12.3；超过 ⇒ 422，整批不求值）
BATCH_LIMIT = 200

router = APIRouter(
    prefix="/api/formula",
    tags=["formula"],
)


# ── 自定义函数管理（Task 6.4） ──

from pydantic import BaseModel


class RegisterFunctionRequest(BaseModel):
    name: str
    expression: str
    description: str = ""
    param_names: list[str] = []


@router.get("/functions")
async def list_all_functions(redis=Depends(get_redis), current_user: User = Depends(get_current_user)):
    """列出所有可用函数（内置 + 自定义）"""
    engine = FormulaEngine(redis_client=redis)
    return engine.list_all_functions()


@router.get("/custom-functions")
async def list_custom_functions(redis=Depends(get_redis), current_user: User = Depends(get_current_user)):
    """列出所有自定义函数"""
    engine = FormulaEngine(redis_client=redis)
    return engine.list_custom_functions()


#: 自定义函数写接口：已落库（迁移 V290）。DB 不可用（表缺失/连接失败）时仍拒写，
#: 但错误码改为可重试语义，不再宣称「暂不支持」。
_CUSTOM_FUNCTION_DB_UNAVAILABLE = {
    "error_code": "FORMULA_CUSTOM_FUNCTION_DB_UNAVAILABLE",
    "message": "自定义函数存储暂不可用（数据表缺失或数据库连接失败），请稍后重试或联系管理员。",
}


@router.post("/custom-functions")
async def register_custom_function(
    body: RegisterFunctionRequest,
    db: AsyncSession = Depends(get_db),
    # Task 5.3 / ADR-FMC-06：自定义函数是**全局**能力（无项目维度）⇒ 门控保持 admin-only（非 admin 403）。
    current_user: User = Depends(require_role(["admin"])),
):
    """注册自定义公式函数（落库，迁移 V290）。

    校验失败（同名 / 内置冲突 / 参数重复 / 语法不合法 / 循环引用）⇒ 422；
    存储不可用 ⇒ 503。服务层 ``register_persisted`` 同事务落库 + 更新进程内缓存。
    """
    from app.services.formula_custom_functions import register_persisted

    try:
        result = register_persisted(
            name=body.name,
            expression=body.expression,
            description=body.description,
            param_names=body.param_names,
            created_by=current_user.id,
        )
        from app.services.formula_custom_functions import commit_register
        await commit_register(db, result)
        await db.commit()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "FORMULA_CUSTOM_FUNCTION_INVALID", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_CUSTOM_FUNCTION_DB_UNAVAILABLE,
        ) from exc
    return {"registered": True, "name": result["name"]}


@router.delete("/custom-functions/{name}")
async def unregister_custom_function(
    name: str,
    db: AsyncSession = Depends(get_db),
    # Task 5.3 / ADR-FMC-06：注销同注册，全局写操作限 admin（见上）。
    current_user: User = Depends(require_role(["admin"])),
):
    """注销自定义函数（落库删除，迁移 V290）。不存在 ⇒ 404；存储不可用 ⇒ 503。"""
    from app.services.formula_custom_functions import unregister_persisted

    name_upper = name.strip().upper()
    try:
        from app.models.formula_custom_function_models import FormulaCustomFunctionRow
        import sqlalchemy as sa
        row = (await db.execute(
            sa.select(FormulaCustomFunctionRow).where(FormulaCustomFunctionRow.name == name_upper)
        )).scalar_one_or_none()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error_code": "FORMULA_CUSTOM_FUNCTION_NOT_FOUND",
                        "message": f"自定义函数 {name} 不存在"},
            )
        unregister_persisted(name)
        from app.services.formula_custom_functions import commit_unregister
        await commit_unregister(db, name_upper)
        await db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_CUSTOM_FUNCTION_DB_UNAVAILABLE,
        ) from exc
    return {"deleted": True, "name": name_upper}


# ── 公式片段库（迁移 V291，公式管理体检 #2，2026-12-20）──


class SaveSnippetRequest(BaseModel):
    name: str
    expression: str


@router.get("/snippets/{project_id}")
async def list_formula_snippets(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("readonly")),
):
    """列出当前用户在某项目的公式片段（个人数据，只返本人片段）。"""
    from app.services.formula_snippets import list_snippets
    return {"snippets": await list_snippets(db, project_id, current_user.id)}


@router.post("/snippets/{project_id}")
async def save_formula_snippet(
    project_id: uuid.UUID,
    body: SaveSnippetRequest,
    db: AsyncSession = Depends(get_db),
    # 片段是编制类个人数据 ⇒ edit 级（审计员/助理/经理/合伙人可存，readonly 质控不可写）
    current_user: User = Depends(require_project_access("edit")),
):
    """保存公式片段：同项目同用户同名 ⇒ 覆盖；否则新增。存储不可用 ⇒ 503。"""
    from app.services.formula_snippets import save_snippet
    try:
        result = await save_snippet(db, project_id, current_user.id, body.name, body.expression)
        await db.commit()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "FORMULA_SNIPPET_INVALID", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": "FORMULA_SNIPPET_DB_UNAVAILABLE",
                    "message": "公式片段存储暂不可用（数据表缺失或数据库连接失败），请稍后重试。"},
        ) from exc
    return {"saved": True, "snippet": result}


@router.delete("/snippets/{project_id}/{snippet_id}")
async def delete_formula_snippet(
    project_id: uuid.UUID,
    snippet_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """删除本人某片段（限本人项目内）。不存在 ⇒ 404；存储不可用 ⇒ 503。"""
    from app.services.formula_snippets import delete_snippet
    try:
        deleted = await delete_snippet(db, project_id, current_user.id, snippet_id)
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": "FORMULA_SNIPPET_DB_UNAVAILABLE",
                    "message": "公式片段存储暂不可用，请稍后重试。"},
        ) from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "FORMULA_SNIPPET_NOT_FOUND", "message": "片段不存在或无权删除"},
        )
    return {"deleted": True}


@router.delete("/snippets/{project_id}")
async def clear_formula_snippets(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_project_access("edit")),
):
    """清空当前用户在某项目的全部片段。"""
    from app.services.formula_snippets import clear_snippets
    try:
        count = await clear_snippets(db, project_id, current_user.id)
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": "FORMULA_SNIPPET_DB_UNAVAILABLE",
                    "message": "公式片段存储暂不可用，请稍后重试。"},
        ) from exc
    return {"cleared": count}


@router.post("/execute", response_model=FormulaResult)
async def execute_formula(
    data: FormulaRequest,
    db: AsyncSession = Depends(get_db),
    redis=Depends(get_redis),
    current_user: User = Depends(get_current_user),
):
    """执行单个取数公式（中央执行合同，ADR-FHIC-19：失败 ``ok=false`` / ``value=null`` / ``errors`` 非空）"""
    # Task 5.2 / ADR-FMC-06：按 body.project_id 做项目级鉴权（此前仅 get_current_user =
    # 任意登录用户可对任意项目执行取数，坐实 IDOR）。execute 为只读取数 → readonly。
    await assert_project_permission(db, current_user, data.project_id, "readonly")
    # 预检按表达式内全部函数调用名分类（原先只查 formula_type ⇒ formula_type=TB + EVIL() 照样放行）
    try:
        precheck(_formula_of(data))
    except FormulaSupportViolation as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=unsupported_detail(exc)) from exc
    engine = FormulaEngine(redis_client=redis)
    # 执行预算（需求 12.3）：每请求一个时限，语句超时 / 整体超时 ⇒ 504 FORMULA_TIMEOUT
    result = await run_with_deadline(db, lambda: engine.execute(
        db=db,
        project_id=data.project_id,
        year=data.year,
        formula_type=data.formula_type,
        params=data.params,
    ), seconds=execute_seconds())
    return FormulaResult(**result)


@router.post("/batch-execute", response_model=list[FormulaResult])
async def batch_execute_formulas(
    data: list[FormulaRequest],
    db: AsyncSession = Depends(get_db),
    redis=Depends(get_redis),
    current_user: User = Depends(get_current_user),
):
    """批量执行取数公式（同一项目与年度、至多 ``BATCH_LIMIT`` 条，整批一个时限）"""
    if not data:
        return []

    project_id = data[0].project_id
    year = data[0].year
    await assert_project_permission(db, current_user, project_id, "readonly")
    require_batch_size(len(data), BATCH_LIMIT)

    mixed = [
        index
        for index, item in enumerate(data)
        if item.project_id != project_id or item.year != year
    ]
    if mixed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "FORMULA_BATCH_CONTEXT_MISMATCH",
                "message": "同一批公式必须属于同一项目和年度",
                "mismatched_indexes": mixed,
            },
        )

    # 预检全部条目通过才开始求值（任一条不放行 ⇒ 整批 422，逐条点名）
    support_errors = [
        {"index": index, "issues": issues}
        for index, item in enumerate(data)
        if (issues := precheck_issues(_formula_of(item)))
    ]
    if support_errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": UNSUPPORTED_ERROR_CODE,
                "executor": EXECUTOR.value,
                "items": support_errors,
                "message": "；".join(f"第 {e['index'] + 1} 条{issues_message(e['issues'])}" for e in support_errors),
            },
        )

    engine = FormulaEngine(redis_client=redis)
    formulas = [
        {"formula_type": f.formula_type, "params": f.params}
        for f in data
    ]
    # 整批一个时限（FORMULA_BATCH_TIMEOUT）；超时 ⇒ 504，不返回部分结果
    results = await run_with_deadline(db, lambda: engine.batch_execute(
        db=db,
        project_id=project_id,
        year=year,
        formulas=formulas,
    ), seconds=batch_seconds())
    return [FormulaResult(**r) for r in results]


def _formula_of(item: FormulaRequest) -> str:
    """请求里的公式文本（``params.formula``，与 ``FormulaEngine.execute`` 取同一个键）。"""
    value = (item.params or {}).get("formula")
    return "" if value is None else str(value)
