"""自定义函数注册、环检测与嵌套 fail-closed handler（ADR-FHIC-17，需求 14.1/14.2）。

注册与 handler 从 ``FormulaEngine`` 搬到本模块；``FormulaEngine`` 同名方法只转发。

- **注册**：名称 ``.upper()``、参数名去重校验、元数据落库 ``formula_custom_functions``
  （迁移 V290；此前进程内 dict 重启丢失、多 worker 各一份，写接口因此停用 501）。
- **环检测**：用 :func:`~app.services.formula_management.function_support_matrix.called_function_names`
  建「自定义函数 → 引用函数名」有向图，DFS 检测自环 / 互环。
- **handler**：``ContextVar`` 记嵌套深度（上限 8）；内层 ``not ok`` ⇒
  ``FormulaEvalError(内层原因)``；参数个数 ≠ ``len(param_names)`` ⇒ ``FormulaEvalError``。

DB 读写纪律（tmp_formula_review2 任务 1）：
- 求值链是同步的（handler 读 ``_custom_registry``），故启动加载走**独立 psycopg2 同步引擎**
  （:func:`_sync_engine_for_load`），不在同步路径引 async。
- 🔴 **不能用 ``app.core.database.SyncSession``**：它绑定平台 async 引擎的 ``sync_engine``，
  其驱动仍是 asyncpg，对 async 引擎做同步 IO 必报 ``MissingGreenlet``（greenlet_spawn 未调用；
  与事件循环/工作线程无关，探针实证）。正确同步路径 = ``settings.DATABASE_URL`` 去
  ``+asyncpg`` 后 ``create_engine``（同 ``migration_runner._get_sync_database_url``）。
- ``_custom_registry`` 仍是进程内缓存，但**真源是 DB**：启动时 ``load_from_db()`` 灌入，
  写操作（注册/注销）同事务落库 + 更新本进程缓存；其他进程的缓存在其下次启动/写操作时同步。
- SQLite（单测/隔离库）与无表环境：``load_from_db`` / 落库失败不阻断进程内注册（降级），
  但路由层写接口要求表存在，缺表时报 503 而非静默。
"""
from __future__ import annotations

import logging
from contextvars import ContextVar
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from app.services.formula_management.function_support_matrix import called_function_names

logger = logging.getLogger("audit_platform")

# 延迟导入以避免循环
_engine_mod = None  # type: ignore[assignment]

_MAX_NESTING = 8
_nesting_depth: ContextVar[int] = ContextVar("custom_func_nesting", default=0)

# ── 进程内自定义函数注册表（DB 的进程内缓存；真源是 formula_custom_functions 表）──
_custom_registry: dict[str, dict[str, Any]] = {}
"""name(大写) → {expression, description, param_names}"""

#: DB 是否可用（load_from_db 成功后置 True；无表/无库环境保持 False ⇒ 写接口 503）
_db_available: bool = False


def _engine():
    """延迟取 formula_engine 模块级对象（避免循环导入）。"""
    global _engine_mod
    if _engine_mod is None:
        from app.services import formula_engine as _mod
        _engine_mod = _mod
    return _engine_mod


# ── 环检测 ─────────────────────────────────────────────────────

def _detect_cycle(name: str, expression: str) -> str | None:
    """注册 *name* 前检测自环 / 互环。

    建「自定义 → 引用函数名」图，从 *name* 出发 DFS；
    只沿已注册自定义函数的边走（内置函数不会形成环）。
    返回 ``None`` 无环，否则返回中文原因。
    """
    # 临时把 name 加入图
    refs = called_function_names(expression)
    graph: dict[str, list[str]] = {}
    for n, meta in _custom_registry.items():
        graph[n] = called_function_names(meta["expression"])
    graph[name] = refs

    # DFS
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {k: WHITE for k in graph}
    path: list[str] = []

    def dfs(u: str) -> str | None:
        color[u] = GRAY
        path.append(u)
        for v in graph.get(u, []):
            v_upper = v.upper()
            if v_upper not in graph:
                continue  # 内置函数，跳过
            if color.get(v_upper) == GRAY:
                # 找到环
                cycle_start = path.index(v_upper)
                cycle = path[cycle_start:] + [v_upper]
                if len(set(cycle)) == 1:
                    return f"自定义函数 {name} 不能引用自身"
                return f"自定义函数存在循环引用：{'→'.join(cycle)}"
            if color.get(v_upper) == WHITE:
                result = dfs(v_upper)
                if result:
                    return result
        path.pop()
        color[u] = BLACK
        return None

    return dfs(name)


# ── 注册 / 注销 / 查询 ────────────────────────────────────────

def register_custom_function(
    name: str,
    expression: str,
    description: str = "",
    param_names: tuple[str, ...] | list[str] = (),
) -> dict:
    """注册自定义函数（ADR-FHIC-17）。

    Raises:
        ValueError: 名称为空、与内置冲突、参数名重复、表达式不合法、存在循环引用。
    """
    if not name or not name.strip():
        raise ValueError("函数名不能为空")

    name = name.strip().upper()
    eng = _engine()

    # 内置冲突检查
    builtin_names = eng._REGISTRY.known_function_names() - set(_custom_registry.keys())
    if name in builtin_names:
        raise ValueError(f"内置函数 {name} 不可覆盖")

    # 参数名去重校验
    pnames = list(param_names)
    if len(pnames) != len(set(pnames)):
        raise ValueError(f"参数名存在重复：{pnames}")

    # 表达式校验
    expr = expression or ""
    if expr and not eng._validate_custom_expression(expr):
        raise ValueError(f"表达式语法不合法: {expr}")

    # 环检测
    cycle_reason = _detect_cycle(name, expr)
    if cycle_reason:
        raise ValueError(cycle_reason)

    # 存入进程内表（DB 落库由调用方 register_persisted 负责；此处只建 handler）
    _custom_registry[name] = {
        "expression": expr,
        "description": description,
        "param_names": list(pnames),
    }

    # 构造 handler 并注册到 _REGISTRY
    def _handler(args: list[Any], ctx: "eng.FormulaContext", trace: list[str]) -> Decimal:
        """自定义函数 handler（ADR-FHIC-17）：嵌套深度限制 + 参数个数校验 + 内层 fail-closed。"""
        # 嵌套深度
        depth = _nesting_depth.get(0)
        if depth >= _MAX_NESTING:
            raise eng.FormulaEvalError(f"自定义函数 {name} 嵌套深度超过上限 {_MAX_NESTING}")

        # 参数个数校验
        expected = len(pnames)
        if expected > 0 and len(args) != expected:
            raise eng.FormulaEvalError(
                f"{name}() 参数个数不符：需要 {expected} 个参数，实际 {len(args)} 个"
            )

        token = _nesting_depth.set(depth + 1)
        try:
            result = eng.execute(expr, ctx)
            if not result.ok or result.value is None:
                reason = result.errors[0] if result.errors else f"{name}() 内层求值失败"
                raise eng.FormulaEvalError(reason)
            trace.append(f"{name}(...) = {result.value} (custom)")
            return result.value
        finally:
            _nesting_depth.reset(token)

    eng._REGISTRY.register(
        name, _handler, description=description, syntax="", category="自定义",
    )
    return {"registered": True, "name": name}


def unregister_custom_function(name: str) -> bool:
    """注销自定义函数。"""
    name_upper = name.strip().upper() if name else name
    removed = _custom_registry.pop(name_upper, None) is not None
    if removed:
        eng = _engine()
        eng._REGISTRY.unregister(name_upper)
    return removed


def list_custom_functions() -> list[dict]:
    """列出自定义函数。"""
    return [{"name": k, **v} for k, v in _custom_registry.items()]


def get_custom_registry() -> dict[str, dict[str, Any]]:
    """返回进程内自定义函数注册表（只读引用，供守卫使用）。"""
    return _custom_registry


# ── DB 持久化（迁移 V290，tmp_formula_review2 任务 1）──────────────────────────

def is_db_available() -> bool:
    """DB 是否可用（load_from_db 成功后 True）。路由写接口据此决定 503。"""
    return _db_available


def _sync_engine_for_load():
    """启动加载用的独立同步引擎（psycopg2 驱动）。

    🔴 不能用 ``app.core.database.SyncSession``：它绑定平台 async 引擎的 ``sync_engine``，
    驱动仍是 asyncpg，对 async 引擎做同步 IO 必报 ``MissingGreenlet``（探针实证，与
    事件循环/工作线程无关）。正确同步路径 = ``settings.DATABASE_URL`` 去 ``+asyncpg``
    后 ``create_engine``（同 ``migration_runner._get_sync_database_url``）。
    """
    from app.core.config import settings
    from sqlalchemy import create_engine

    sync_url = settings.DATABASE_URL.replace("+asyncpg", "")
    return create_engine(sync_url, pool_pre_ping=True)


def load_from_db() -> int:
    """启动时从 DB 灌入进程内注册表，返回条数。表缺失/库不可用 ⇒ 0 且 _db_available=False。

    幂等：重复调用以 DB 为准重建缓存（先清空再灌）。单条加载失败只 warning 跳过，
    不让一个坏行阻断整个注册表（宁缺勿造：坏行不进缓存，路由写接口仍可用）。
    """
    global _db_available
    _custom_registry.clear()
    count = 0
    try:
        from app.models.formula_custom_function_models import FormulaCustomFunctionRow
        engine = _sync_engine_for_load()
        db = engine.connect()
        try:
            rows = db.execute(sa.select(FormulaCustomFunctionRow)).all()
            for row in rows:
                name = (row.name or "").strip().upper()
                if not name:
                    continue
                meta = {
                    "expression": row.expression or "",
                    "description": row.description or "",
                    "param_names": list(row.param_names or []),
                }
                _custom_registry[name] = meta
                _register_handler(name, meta)
                count += 1
            _db_available = True
        finally:
            db.close()
            engine.dispose()
    except Exception as exc:  # noqa: BLE001 — 无表/无库环境降级，不阻断启动
        _db_available = False
        logger.warning("[自定义函数] DB 加载失败（降级为进程内注册）：%s", exc)
    if count:
        logger.info("[自定义函数] 从 DB 加载 %d 条", count)
    return count


def _register_handler(name: str, meta: dict[str, Any]) -> None:
    """把一条已校验的元数据注册成引擎 handler（register_custom_function 的 handler 构造抽出来共用）。"""
    eng = _engine()
    expr = meta.get("expression", "")
    pnames = list(meta.get("param_names") or [])
    description = meta.get("description", "")

    def _handler(args: list[Any], ctx: "eng.FormulaContext", trace: list[str]) -> Decimal:
        depth = _nesting_depth.get(0)
        if depth >= _MAX_NESTING:
            raise eng.FormulaEvalError(f"自定义函数 {name} 嵌套深度超过上限 {_MAX_NESTING}")
        expected = len(pnames)
        if expected > 0 and len(args) != expected:
            raise eng.FormulaEvalError(
                f"{name}() 参数个数不符：需要 {expected} 个参数，实际 {len(args)} 个"
            )
        token = _nesting_depth.set(depth + 1)
        try:
            result = eng.execute(expr, ctx)
            if not result.ok or result.value is None:
                reason = result.errors[0] if result.errors else f"{name}() 内层求值失败"
                raise eng.FormulaEvalError(reason)
            trace.append(f"{name}(...) = {result.value} (custom)")
            return result.value
        finally:
            _nesting_depth.reset(token)

    eng._REGISTRY.register(
        name, _handler, description=description, syntax="", category="自定义",
    )


def register_persisted(
    name: str,
    expression: str,
    description: str = "",
    param_names: tuple[str, ...] | list[str] = (),
    created_by: Any = None,
) -> dict:
    """注册并落库（路由写接口入口）。校验同 register_custom_function，另加 DB 事务。

    🔴 落库走 **async**：本函数由 async 路由调用，平台 async 引擎的 ``sync_engine``
    在活动事件循环里拿不到连接（MissingGreenlet，探针实证），SyncSession 只可用于
    无线程池限制的启动加载路径（:func:`load_from_db`）。故这里收一个 async 会话
    （路由 ``Depends(get_db)`` 注入），服务只 flush、路由统一 commit（平台铁律）。

    Raises:
        ValueError: 校验失败（同名/内置冲突/环等）。
        RuntimeError: DB 不可用（表缺失/连接失败）——路由层转 503。
    """
    # 先跑完整校验 + 进程内注册（失败不落库）
    result = register_custom_function(name, expression, description, param_names)
    name_upper = result["name"]
    meta = _custom_registry[name_upper]
    # 🔴 不再用模块级 _db_available 拦落库：它只反映「启动加载」状态，测试夹具用独立
    # 引擎建表、settings 引擎无表，_db_available 恒 False 会误拦。落库成败由路由层
    # commit_register 的 SQLAlchemyError 决定（缺表/连接失败 ⇒ 503），这里只返回待落库元数据。
    return {"registered": True, "name": name_upper, "_meta": meta, "_created_by": created_by}


async def commit_register(session: Any, payload: dict) -> None:
    """把 :func:`register_persisted` 的返回落库（async，路由在 commit 前调用）。

    只 flush 不 commit（平台铁律：服务只 flush、路由统一 commit）。落库失败由调用方
    决定回滚；本函数不吞异常。同名已存在（跨进程或历史）⇒ 更新表达式/描述/参数。
    """
    from app.models.formula_custom_function_models import FormulaCustomFunctionRow
    import sqlalchemy as sa

    name_upper = payload["name"]
    meta = payload["_meta"]
    existing = (await session.execute(
        sa.select(FormulaCustomFunctionRow).where(FormulaCustomFunctionRow.name == name_upper)
    )).scalar_one_or_none()
    if existing is not None:
        existing.expression = meta["expression"]
        existing.description = meta["description"]
        existing.param_names = meta["param_names"]
    else:
        session.add(FormulaCustomFunctionRow(
            name=name_upper,
            expression=meta["expression"],
            description=meta["description"],
            param_names=meta["param_names"],
            created_by=payload.get("_created_by"),
        ))
    await session.flush()


def unregister_persisted(name: str) -> bool:
    """注销并返回是否成功（进程内注销；DB 删除由 :func:`commit_unregister` async 完成）。

    🔴 与 :func:`register_persisted` 同：不再用模块级 ``_db_available`` 拦（测试夹具独立
    引擎建表、settings 引擎无表会误拦）；DB 删除成败由路由层 ``commit_unregister`` 的
    SQLAlchemyError 决定（缺表/连接失败 ⇒ 503）。"""
    name_upper = name.strip().upper() if name else name
    return unregister_custom_function(name_upper)


async def commit_unregister(session: Any, name_upper: str) -> bool:
    """把 :func:`unregister_persisted` 的注销落库（async，只 flush 不 commit）。

    返回 DB 里是否真有该行（无 ⇒ 路由转 404）。"""
    from app.models.formula_custom_function_models import FormulaCustomFunctionRow
    import sqlalchemy as sa

    row = (await session.execute(
        sa.select(FormulaCustomFunctionRow).where(FormulaCustomFunctionRow.name == name_upper)
    )).scalar_one_or_none()
    if row is not None:
        await session.delete(row)
        await session.flush()
        return True
    return False
