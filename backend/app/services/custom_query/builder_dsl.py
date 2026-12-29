"""白名单构建器的 DSL 契约与 DSL → SQL 构建（服务层）。

从 ``routers/query_builder.py`` 抽出：router 只保留 HTTP 层职责（依赖注入、
响应头、审计、错误映射），DSL 校验与 ``select()`` 构建属服务层。

安全铁律：
- 表 / 字段 / 算子 / 聚合 / JOIN 一律经 ``table_whitelist`` 白名单，无字符串拼接；
- 作用域谓词只由 ``builder_scope.scope_predicates`` 生成：基表的由 ``apply_scope_to_select`` 在 WHERE 组装的
  **最后一步**追加（用户 DSL 无法放宽），JOIN 目标表的与登记的目标条件一起并入该 JOIN 的 ON（左连接不丢基表行；
  advanced-query-linkage-closure ADR-AQL-09）；
- 默认列集取 ``default_fields``（业务列），技术列与 PII 列需显式请求且经角色校验；
- 排序：可空列空值一律排在最后，无分组 / 聚合时末尾追加各表主键，翻页稳定（R2.2）；``total`` 由 :func:`build_count`
  对同一语句计数（R2.6）。

``routers/query_builder`` 对本模块的符号做 re-export，既有
``from app.routers.query_builder import QueryDSL, _build_select`` 的调用方与测试
不受影响。

_Requirements: 2.1, 2.6, 6.1, 6.2, 6.3, 7.1, 7.3, 7.4, 4.3_
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import Column, Select, and_, asc, desc, func, select
from sqlalchemy.sql.elements import ColumnElement

from app.services.custom_query.builder_scope import apply_scope_to_select, scope_predicates
from app.services.custom_query.param_sql_builder import (
    ParamSQLBuilder as _ParamSQLBuilder,
    build_filter as _psb_build_filter,
    build_portable_filter as _psb_build_portable_filter,
    coerce_value as _psb_coerce_value,
)

from app.services.custom_query.strict_model import AcnrTargetList, StrictRequestModel
from app.services.custom_query.table_whitelist import (
    AGGREGATE_WHITELIST,
    JOIN_WHITELIST,
    MAX_AGGREGATES as _WL_MAX_AGGREGATES,
    MAX_GROUP_DIMS as _WL_MAX_GROUP_DIMS,
    MAX_JOINS_PER_QUERY as _WL_MAX_JOINS,
    ONE_TO_MANY_WARNING,
    TABLE_WHITELIST,
    enforce_complexity_budget,
    enforce_join_business_key,
    enforce_pii_field_access,
    enforce_query_plan,
)

_psb_build_where = _ParamSQLBuilder.build_where

if TYPE_CHECKING:  # 仅类型标注需要，避免运行时循环导入
    from app.services.custom_query.builder_scope import BuilderScope

logger = logging.getLogger(__name__)

MAX_FIELDS = 60
MAX_FILTERS = 20
MAX_ORDER_BY = 5
# JOIN / 分组 / 聚合上限的唯一来源是 table_whitelist（复杂度预算与 DSL 校验同一组数）
MAX_JOINS = _WL_MAX_JOINS
MAX_AGGREGATES = _WL_MAX_AGGREGATES
MAX_GROUP_BY = _WL_MAX_GROUP_DIMS
MAX_OFFSET = 100_000


class FilterCond(StrictRequestModel):
    field: str = Field(..., min_length=1, max_length=100)
    op: str = Field(..., min_length=1, max_length=20)
    # value 类型由后端按 op 解释（in/not_in 接受 list；is_null/is_not_null 忽略；between 接受 [lo, hi]）
    value: Any | None = None


class OrderBy(StrictRequestModel):
    field: str = Field(..., min_length=1, max_length=100)
    direction: Literal["asc", "desc"] = "asc"


class JoinSpec(StrictRequestModel):
    table: str = Field(..., min_length=1, max_length=64)
    type: Literal["inner", "left"] = "inner"

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class AggregateSpec(StrictRequestModel):
    func: str = Field(..., min_length=1, max_length=16)
    field: str = Field(default="", max_length=100)
    alias: str | None = Field(default=None, min_length=1, max_length=100)

    def get(self, key: str, default: Any = None) -> Any:
        value = getattr(self, key, default)
        return default if value is None else value


class QueryDSL(StrictRequestModel):
    """构建器请求（未声明的键 ⇒ 422 并点名，acnr-foundation-defect-closure T14）。"""

    table: str = Field(..., min_length=1, max_length=64)
    fields: list[str] = Field(default_factory=list, max_length=MAX_FIELDS)
    filters: list[FilterCond] = Field(default_factory=list, max_length=MAX_FILTERS)
    filter_logic: Literal["and", "or"] = "and"
    group_by: list[str] = Field(default_factory=list, max_length=MAX_GROUP_BY)
    aggregates: list[AggregateSpec] = Field(default_factory=list, max_length=MAX_AGGREGATES)
    # aggregates 元素：{"func": "sum", "field": "audited_amount", "alias": "total"}
    order_by: list[OrderBy] = Field(default_factory=list, max_length=MAX_ORDER_BY)
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)
    # 服务端签发的精确 COUNT 复用凭证；只影响计数执行，不改变查询范围。
    count_token: str | None = Field(default=None, max_length=2048)
    # S-3 v2 新增：JOIN 关联（声明式白名单，不接受用户传 ON）
    # joins 元素：{"table": "wp_index", "type": "inner"|"left"}
    joins: list[JoinSpec] = Field(default_factory=list, max_length=MAX_JOINS)
    # 限定项目与审计年度（advanced-query-linkage-closure 任务 9，AQ-18；本 spec 先加，acnr 复用）：指定的项目经
    # OwnershipGuard 校验（不可访问 / 已删除 ⇒ 403 且不执行），年度注入到计划中每张有 year 列的表
    project_id: UUID | None = None
    year: int | None = Field(default=None, ge=2000, le=2100)
    #: 选中的底稿单元格（acnr-foundation-defect-closure 需求 1，本字段只在此定义一次）：经 ACNR 解析后逐格取值，
    #: 结果单独成块 ``acnr_results``，不混入 rows / columns
    acnr_targets: AcnrTargetList = Field(default_factory=list)


class ExportDSL(QueryDSL):
    """构建器「导出全部」请求（advanced-query-linkage-closure R8.1）：查询同 ``QueryDSL``（``limit`` / ``offset`` 不参与导出），
    另带界面所见列名 ``headers``（键为结果列名）与下载文件名。"""

    headers: dict[str, str] = Field(default_factory=dict, max_length=200)
    file_name: str | None = Field(default=None, max_length=200)


# ─────────────────────────────────────────────────────────────────────────────
# 核心：DSL → SQLAlchemy core `select()`（白名单+绑定参数；无字符串拼接）
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_table(table_name: str) -> dict[str, Any]:
    if table_name not in TABLE_WHITELIST:
        raise HTTPException(
            status_code=400,
            detail={"error_code": "TABLE_NOT_ALLOWED",
                    "message": f"表 '{table_name}' 不在白名单中",
                    "allowed_tables": sorted(TABLE_WHITELIST.keys())},
        )
    return TABLE_WHITELIST[table_name]


def _resolve_column(table_meta: dict[str, Any], field: str) -> Column:
    if field not in table_meta["fields"]:
        raise HTTPException(
            status_code=400,
            detail={"error_code": "FIELD_NOT_ALLOWED",
                    "message": f"字段 '{field}' 不在表 '{table_meta['label']}' 白名单中",
                    "allowed_fields": list(table_meta["fields"])},
        )
    model = table_meta["model"]
    col = getattr(model, field, None)
    if col is None:
        raise HTTPException(
            status_code=400,
            detail={"error_code": "FIELD_NOT_FOUND",
                    "message": f"模型 {model.__name__} 不存在字段 '{field}'"},
        )
    return col


def _resolve_field_ref(
    base_table: str,
    field: str,
    join_tables: set[str],
) -> Column:
    """S-3 v2：解析字段引用，支持 ``table.field`` 双段语法

    - ``audited_amount`` → 默认从 base_table 解析
    - ``trial_balance.audited_amount`` → 从指定表解析
    - 引用的表必须 ∈ (base_table ∪ join_tables)
    """
    if "." in field:
        table_name, field_name = field.split(".", 1)
        if table_name != base_table and table_name not in join_tables:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": "FIELD_TABLE_NOT_JOINED",
                    "message": f"字段引用 '{field}' 中的表 '{table_name}' 未在 joins 中声明",
                    "joined_tables": sorted(join_tables | {base_table}),
                },
            )
        meta = _resolve_table(table_name)
        return _resolve_column(meta, field_name)
    # 单段语法：从 base_table 解析
    return _resolve_column(_resolve_table(base_table), field)


def _coerce_value(col: Column, value: Any) -> Any:
    """按列的 SQLAlchemy 类型把用户值转为正确 Python 类型（薄委托）。

    实现在 ``param_sql_builder.coerce_value`` —— 该模块是「值 → 参数化谓词」的
    单一真源。此前两处各有一份几乎相同的实现（本文件与 param_sql_builder），
    而 param_sql_builder 那份从未被生产调用（router 引用数 0）。保留本函数名是因为
    ``_build_select`` 与既有测试都引用它。
    """
    return _psb_coerce_value(col, value)


def _build_filter(col: Column, op: str, value: Any) -> ColumnElement:
    """把 (列, 操作符, 用户值) 构造为参数化谓词——薄委托 ``param_sql_builder``。

    - ``in`` / ``not_in`` 委托 ``build_portable_filter``：方言中立的 ``in_`` / ``notin_``（空集合恒假 / 恒真、
      不报错，R10.3）原先写在这里，advanced-query-linkage-closure 任务 4 把它收进 ``build_portable_filter``，
      使构建器条件、业务视图条件与旧筛选键共用同一谓词来源（R12.2，ADR-AQL-03）。构建器的端点测试在
      SQLite 上真实执行，SQLite 没有 ``ANY``，故不能用 ``build_filter`` 的 PG 形态。
    - 其余算子委托 ``build_filter``（含白名单校验：内部算子 ``prefix`` / ``nonempty`` 对构建器不开放 ⇒ 400
      ``OP_NOT_ALLOWED``）。

    函数名与 ``_psb_build_filter`` 委托名保留：``_build_select`` 与既有接线测试都引用它们。
    """
    if op in ("in", "not_in"):
        return _psb_build_portable_filter(col, op, value)
    return _psb_build_filter(col, op, value)


def _invalid_shape(message: str, **details: Any) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"error_code": "INVALID_QUERY_SHAPE", "message": message, **details},
    )


def _aggregate_alias(agg: AggregateSpec) -> str:
    alias = agg.alias or f"{agg.func.lower()}_{agg.field.replace('.', '_')}"
    if not alias or len(alias) > 100:
        raise _invalid_shape("聚合结果别名必须为 1 到 100 个字符", alias=alias)
    return alias


def _validate_query_shape(dsl: QueryDSL) -> None:
    """拒绝会导致静默覆盖、非法 GROUP BY 或重复 JOIN 的查询形状。"""
    duplicate_joins = sorted({j.table for j in dsl.joins if sum(x.table == j.table for x in dsl.joins) > 1})
    if duplicate_joins:
        raise _invalid_shape("同一关联表不能重复添加", tables=duplicate_joins)

    duplicate_groups = sorted({f for f in dsl.group_by if dsl.group_by.count(f) > 1})
    if duplicate_groups:
        raise _invalid_shape("分组字段不能重复", fields=duplicate_groups)

    grouped = set(dsl.group_by)
    if dsl.group_by:
        missing = [f for f in dsl.fields if f not in grouped]
        if missing:
            raise _invalid_shape("分组查询的普通返回字段必须全部加入 GROUP BY", fields=missing)
        invalid_order = [item.field for item in dsl.order_by if item.field not in grouped]
        if invalid_order:
            raise _invalid_shape("分组查询只能按 GROUP BY 字段排序", fields=invalid_order)
    elif dsl.aggregates and dsl.fields:
        raise _invalid_shape("未分组的聚合查询不能同时返回普通字段", fields=list(dsl.fields))
    elif dsl.aggregates and dsl.order_by:
        raise _invalid_shape("未分组的聚合查询不能按明细字段排序", fields=[item.field for item in dsl.order_by])

    ordinary_outputs = list(dsl.fields) or (list(dsl.group_by) if dsl.group_by else [])
    output_names = [*ordinary_outputs, *(_aggregate_alias(agg) for agg in dsl.aggregates)]
    duplicates = sorted({name for name in output_names if output_names.count(name) > 1})
    if duplicates:
        raise _invalid_shape("返回字段或聚合别名重复，会覆盖结果列", fields=duplicates)


def _build_select(
    dsl: QueryDSL,
    *,
    scope: "BuilderScope | None" = None,
    role: str | None = None,
    warnings: list[str] | None = None,
    for_export: bool = False,
) -> tuple[Select, list[str]]:
    """根据 DSL 构造 `select()` 与列名列表。

    ``scope`` 非空时在 WHERE 组装的最后一步追加项目作用域约束（R2.1）；
    ``role`` 用于 PII 字段准入（R7.4）；``warnings`` 收集非致命提示。
    ``for_export``：导出全部（advanced-query-linkage-closure R8.1）——不加 LIMIT / OFFSET，行数由导出前的 COUNT 预检限定。
    """
    table_meta = _resolve_table(dsl.table)
    model = table_meta["model"]
    notes = warnings if warnings is not None else []
    _validate_query_shape(dsl)

    # ── 复杂度预算（R6.2 / R6.3）──
    enforce_complexity_budget(
        joins=len(dsl.joins),
        group_dims=len(dsl.group_by),
        aggregates=len(dsl.aggregates),
    )

    # ── PII 字段准入（R7.4）──
    requested = [
        *dsl.fields,
        *dsl.group_by,
        *(str(a.get("field", "")) for a in dsl.aggregates if a.get("field")),
        *(c.field for c in dsl.filters),
    ]
    if requested:
        enforce_pii_field_access(dsl.table, requested, role)

    # ── S-3 v2：解析 joins ──
    join_specs: list[tuple[str, str, dict[str, Any]]] = []  # (target_table, join_type, 登记规格)
    join_tables: set[str] = set()
    for j in dsl.joins:
        target = j.get("table", "")
        jtype = (j.get("type") or "inner").lower()
        if jtype not in ("inner", "left"):
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": "JOIN_TYPE_NOT_ALLOWED",
                    "message": f"join type '{jtype}' 必须 ∈ {{inner, left}}",
                },
            )
        # 校验 target 表存在 + 在 base_table 的 JOIN_WHITELIST 中
        if target not in TABLE_WHITELIST:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": "JOIN_TABLE_NOT_ALLOWED",
                    "message": f"join 目标表 '{target}' 不在 TABLE_WHITELIST 中",
                },
            )
        allowed_joins = JOIN_WHITELIST.get(dsl.table, {})
        if target not in allowed_joins:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": "JOIN_NOT_REGISTERED",
                    "message": (
                        f"表 '{dsl.table}' 与 '{target}' 之间没有预登记的 JOIN 关系"
                    ),
                    "available_joins_for_base": sorted(allowed_joins.keys()),
                },
            )
        spec = allowed_joins[target]
        # 运行期复核 ON 含业务键（登记期不变式已拦一层，这里防绕过白名单直调）
        enforce_join_business_key(dsl.table, target, spec["on"])
        join_specs.append((target, jtype, spec))
        join_tables.add(target)
        if spec["cardinality"] == "one_to_many":
            notes.append(f"{table_meta['label']} → {TABLE_WHITELIST[target]['label']}：{ONE_TO_MANY_WARNING}")

    # ── 单一门禁（R2.6）：表 / JOIN 统一经服务层校验 ──
    # 改造前构建器走自己的 `_resolve_table` 私有路径，`enforce_query_plan` 声明为
    # 「执行前单一门禁」却零调用。放在 join 解析**之后**：JOIN 类型 / 目标表 /
    # 登记关系有各自更具体的 error_code（JOIN_TYPE_NOT_ALLOWED 等），前置会把它们
    # 统一盖成 NOT_WHITELISTED，反而降低可诊断性。
    # 算子与聚合不在此复核 —— 它们由下方 `_build_filter` 与聚合分支按同一真源
    # （OPERATOR_WHITELIST / AGGREGATE_WHITELIST）校验，error_code 更具体。
    enforce_query_plan(
        tables=[dsl.table, *sorted(join_tables)],
        joins=[(dsl.table, t) for t in sorted(join_tables)],
    )

    # ── 选择列 ──
    select_cols: list[ColumnElement] = []
    column_names: list[str] = []

    projection_fields = list(dsl.fields) or (list(dsl.group_by) if dsl.group_by else [])
    if projection_fields:
        for f in projection_fields:
            col = _resolve_field_ref(dsl.table, f, join_tables)
            select_cols.append(col)
            column_names.append(f)
    elif dsl.aggregates:
        # 纯聚合查询：不要求普通返回字段。
        pass
    else:
        # 无 fields 默认**业务列集**（R7.1）：改造前是全字段，而前端 dsl.fields=[]
        # 是默认值 ⇒ 用户不选字段时结果首列是 UUID 主键，技术列与 PII 混在业务列
        # 之间。技术列仍可显式选择（保留排查能力），只是不再默认带出。
        default_fields = table_meta.get("default_fields") or table_meta["fields"]
        for f in default_fields:
            col = getattr(model, f, None)
            if col is not None:
                select_cols.append(col)
                column_names.append(f)

    # ── 聚合列 ──
    aggregate_funcs = {
        "count": func.count,
        "sum": func.sum,
        "avg": func.avg,
        "min": func.min,
        "max": func.max,
    }
    for agg in dsl.aggregates:
        agg_func = agg.get("func", "").lower()
        agg_field = agg.get("field", "")
        agg_alias = _aggregate_alias(agg)
        if agg_func not in AGGREGATE_WHITELIST:
            raise HTTPException(
                status_code=400,
                detail={"error_code": "AGG_NOT_ALLOWED",
                        "message": f"聚合函数 '{agg_func}' 不在白名单中",
                        "allowed_aggs": sorted(AGGREGATE_WHITELIST)},
            )
        # count(*) 特例：field='*' 或为空时使用常量
        if agg_func == "count" and (not agg_field or agg_field == "*"):
            agg_col = func.count().label(agg_alias)
        else:
            target = _resolve_field_ref(dsl.table, agg_field, join_tables)
            agg_col = aggregate_funcs[agg_func](target).label(agg_alias)
        select_cols.append(agg_col)
        column_names.append(agg_alias)

    if not select_cols:
        raise HTTPException(
            status_code=400,
            detail={"error_code": "EMPTY_SELECT",
                    "message": "fields 与 aggregates 不能同时为空"},
        )

    # 显式以基表为 FROM 的左侧：只选聚合（或只选 JOIN 目标列）时，SQLAlchemy 无从推断左侧——「只有 count(*)」得到
    # 不带 FROM 的语句，「count(目标表.id) + JOIN」直接报 Don't know how to join（前端显示「查询执行失败」）。
    stmt: Select = select(*select_cols).select_from(model)

    # ── S-3 v2：应用 JOIN ──
    # ON = 登记的关联列 + 登记的目标条件 + 目标表的作用域谓词（ADR-AQL-09）：目标表的作用域放在 ON 而不是 WHERE，
    # 左连接没有匹配行时目标列为空、基表行保留（放进 WHERE 会把左连接变成内连接）。
    for target_table, jtype, spec in join_specs:
        target_meta = _resolve_table(target_table)
        target_model = target_meta["model"]
        on_clauses = []
        for left_col, right_col in spec["on"]:
            left = _resolve_column(table_meta, left_col)
            right = _resolve_column(target_meta, right_col)
            on_clauses.append(left == right)
        for column, value in spec.get("target_where") or ():
            on_clauses.append(_resolve_column(target_meta, column) == value)
        if scope is not None:
            on_clauses.extend(scope_predicates(target_table, scope, year=dsl.year))
        on_expr = and_(*on_clauses) if len(on_clauses) > 1 else on_clauses[0]
        if jtype == "left":
            stmt = stmt.outerjoin(target_model, on_expr)
        else:
            stmt = stmt.join(target_model, on_expr)

    # ── WHERE ──
    # 组合逻辑（and / or / 单条直返 / 空集合不追加 WHERE）委托
    # ``ParamSQLBuilder.build_where``，单条谓词构造传本模块的方言中立版本。
    conditions = [
        (_resolve_field_ref(dsl.table, cond.field, join_tables), cond.op, cond.value)
        for cond in dsl.filters
    ]
    where_clause = _psb_build_where(
        conditions, logic=dsl.filter_logic, filter_builder=_build_filter
    )
    if where_clause is not None:
        stmt = stmt.where(where_clause)

    # ── 项目作用域（R2.1）：必须是 WHERE 组装的最后一步 ──
    # 追加语义（AND），用户 DSL 里自写的 project_id 过滤只能与之取交集、无法放宽。
    if scope is not None:
        stmt = apply_scope_to_select(stmt, scope=scope, table_name=dsl.table, year=dsl.year)
        notes.extend(scope.warnings)

    # ── GROUP BY ──
    for f in dsl.group_by:
        col = _resolve_field_ref(dsl.table, f, join_tables)
        stmt = stmt.group_by(col)

    # ── ORDER BY ──
    # 空值排最后（R2.2，与业务视图一致）：PG 降序默认把 NULL 排在最前，和平药房序时账按借方降序首行曾是借方为空的行；
    # 只给可空列加（非空列加不加语义相同，不加还能用上索引）。
    # 稳定排序（R4.3）：PG 对同值行不保证顺序，而下面紧接 offset ⇒ 翻页会重复/漏行。故无分组 / 聚合时末尾追加
    # 基表与各 JOIN 目标表的主键作确定性键。
    order_cols: list[Any] = []
    for ob in dsl.order_by:
        col = _resolve_field_ref(dsl.table, ob.field, join_tables)
        term = asc(col) if ob.direction == "asc" else desc(col)
        order_cols.append(term.nulls_last() if getattr(col, "nullable", False) else term)
    ordered_fields = {ob.field for ob in dsl.order_by}
    if dsl.group_by:
        # 聚合结果的唯一身份是完整分组键；显式排序后补齐缺少的分组列，offset 翻页稳定。
        for field in dsl.group_by:
            if field in ordered_fields:
                continue
            col = _resolve_field_ref(dsl.table, field, join_tables)
            term = asc(col)
            order_cols.append(term.nulls_last() if getattr(col, "nullable", False) else term)
    elif not dsl.aggregates:
        for tie_model in (model, *(TABLE_WHITELIST[t]["model"] for t, _, _ in join_specs)):
            tie_col = getattr(tie_model, "id", None)
            if tie_col is not None:
                order_cols.append(asc(tie_col))
    for col in order_cols:
        stmt = stmt.order_by(col)

    # ── LIMIT / OFFSET（导出全部不分页）──
    if not for_export:
        stmt = stmt.limit(min(dsl.limit, 1000)).offset(dsl.offset)

    return stmt, column_names


def build_count(stmt: Select) -> Select:
    """同一查询（含作用域、条件、JOIN 与分组）的全量行数；分组时为组数（R2.6）。

    改造前 ``total`` 是本页行数：和平药房序时账翻到 offset 1,000 时 total 显示 1,000 而不是 1,147,414。
    """
    inner = stmt.limit(None).offset(None).order_by(None)
    return select(func.count()).select_from(inner.subquery())


def _stmt_to_sql(stmt: Select) -> str:
    """生成可读的 SQL 预览（保留绑定参数为命名占位）。"""
    try:
        compiled = stmt.compile(compile_kwargs={"literal_binds": False})
        return str(compiled)
    except Exception as exc:  # 兼容部分类型无法 inline 的情况
        logger.debug("compile preview fallback: %s", exc)
        return str(stmt)



# ─────────────────────────────────────────────────────────────────────────────
def _serialize_cell(v: Any) -> Any:
    """将 SQL 行单元格序列化为 JSON 友好类型。"""
    from datetime import date, datetime
    from decimal import Decimal
    from uuid import UUID
    if v is None:
        return None
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, UUID):
        return str(v)
    if hasattr(v, "value") and not isinstance(v, (str, int, float, bool)):
        return v.value  # SQLAlchemy enum
    return v


def _excel_cell_value(v: Any) -> Any:
    """Excel cell 接受 str/number/datetime；UUID/Decimal/枚举要转换。

    openpyxl 不支持 timezone-aware datetime（会抛 TypeError），
    PG ``timestamptz`` 字段会带 tzinfo，必须显式 strip。
    枚举先取 ``.value``（与 ``export_service._excel_cell_value`` 同步：``(str, Enum)`` 成员否则会被写成「类名.成员」）。
    """
    from datetime import date, datetime
    from decimal import Decimal
    from enum import Enum
    from uuid import UUID
    if v is None:
        return None
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        # strip tzinfo（保持壁钟时间，符合用户本地化预期）
        return v.replace(tzinfo=None) if v.tzinfo is not None else v
    if isinstance(v, date):
        return v
    if isinstance(v, UUID):
        return str(v)
    if hasattr(v, "value") and not isinstance(v, (str, int, float, bool)):
        return v.value
    return v

