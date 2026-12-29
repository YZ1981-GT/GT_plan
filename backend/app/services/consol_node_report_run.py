"""中间层汇总节点的正式报表运行（spec consol-five-feature-closure R2）。

根节点运行由 ``consol_report_run_service.materialize_consol_report_run`` 写，同时刷新项目级
``financial_report`` 当前槽位；中间层节点（树上非根、有下级的汇总节点：中间层合并户、带分公司的汇总户）
只写 ``report_generation_run``（``node_key`` = 该节点），不碰 ``financial_report``，也不写公式审计
（那是项目级当前槽位的语义）。

本期数 = 该节点合并数度量对全部报表行求值（与根节点 ``generate_consol_reports`` 同一个求值函数，跨表
``ROW`` 一起算）；上期数 = 上年同企业合并项目同一节点的合并数，与节点预览「上期」列同一实现
（``consol_report_view_service.load_prior_view_context`` + ``prior_values_from_context``），一次运行只装载一次上年上下文。
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report_generation_models import ReportGenerationRun
from app.services.consol_group_tree import KIND_AGGREGATE
from app.services.consol_tree_service import TreeNode, iter_nodes
from app.services.report_freshness import CALC_VERSION


def publishable_nodes(tree: TreeNode) -> list[TreeNode]:
    """可发布正式结果的中间层节点（树序）：非根、汇总类、有下级。单层树返回空列表。"""
    if not getattr(tree, "children", None):
        return []
    return [
        node for node in iter_nodes(tree)
        if node is not tree and getattr(node, "kind", None) == KIND_AGGREGATE and node.children
    ]


def _source_accounts(formula: str | None) -> list[str]:
    from app.services.consol_report_service import _source_accounts as impl

    return impl(formula)


async def node_report_results(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    *,
    basis: Any,
    node_key: str,
    standard: str,
    rows: list | None = None,
    prior_ctx: Any = None,
    prior_reason: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """某节点的报表结果，形状与 ``ConsolReportService.generate_consol_reports`` 返回值相同。

    ``rows`` / ``prior_ctx`` 由调用方一次装载后传入（多个节点共用）；``prior_ctx`` 为 None 时上期全部留空，
    原因写 ``prior_reason``。
    """
    from app.services.consol_calc_basis import MEASURE_CONSOLIDATED, node_measures
    from app.services.consol_report_values import load_report_rows, report_values
    from app.services.consol_report_view_service import prior_values_from_context

    report_rows = rows if rows is not None else await load_report_rows(db, standard, project_id)
    measures = node_measures(basis).get(node_key)
    if measures is None:
        from app.services.consol_report_run_service import ReportRunError

        raise ReportRunError("NODE_NOT_PUBLISHABLE", f"企业树中没有节点 {node_key}")
    values = await report_values(
        report_rows, measures.get(MEASURE_CONSOLIDATED, {}), categories=basis.categories,
    )
    prior_by_type: dict[str, tuple[dict | None, str | None]] = {}
    results: dict[str, list[dict[str, Any]]] = {}
    for row in report_rows:
        if row.report_type not in prior_by_type:
            if prior_ctx is None:
                prior_by_type[row.report_type] = (None, prior_reason)
            else:
                try:
                    prior_by_type[row.report_type] = await prior_values_from_context(
                        prior_ctx, node_key, row.report_type,
                    )
                except Exception as exc:  # noqa: BLE001 —— 上期是附加列，失败如实说明
                    prior_by_type[row.report_type] = (None, f"合并上期留空：上年数据计算失败（{exc}）")
        prior_values, type_reason = prior_by_type[row.report_type]
        value = values[row.row_code]
        prior = prior_values.get(row.row_code) if prior_values else None
        results.setdefault(row.report_type, []).append({
            "report_type": row.report_type,
            "row_number": row.row_number,
            "row_code": row.row_code,
            "row_name": row.row_name,
            "indent_level": row.indent_level,
            "is_total_row": row.is_total_row,
            "current_period_amount": None if value.amount is None else str(value.amount),
            "prior_period_amount": None if prior is None or prior.amount is None else str(prior.amount),
            "formula_used": row.formula,
            "source_accounts": _source_accounts(row.formula),
            "blank_reason": value.reason,
            "prior_blank_reason": type_reason if prior_values is None else (prior.reason if prior else None),
            "has_formula": value.has_formula,
        })
    return results


async def materialize_node_report_runs(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    *,
    operation: Any,
    operation_revision: int,
    trigger: str,
    triggered_by: UUID | None,
    basis: Any,
    standard: str,
    input_digest: str,
    provenance: dict[str, Any],
) -> dict[str, str]:
    """为全部中间层节点各写一个 succeeded 运行，返回 ``{node_key: run_id}``；只 flush 不 commit。

    同 operation revision 重试命中已 succeeded 的节点运行直接复用（与根节点物化同一幂等规则）。
    """
    from app.services.consol_calc_basis import MEASURE_CONSOLIDATED, node_measures
    from app.services.consol_report_run_service import (
        ReportRunError,
        canonical_report_rows,
        report_row_digest,
    )
    from app.services.consol_report_values import load_report_rows
    from app.services.consol_report_view_service import load_prior_view_context

    nodes = publishable_nodes(basis.tree)
    if not nodes:
        return {}
    rows = await load_report_rows(db, standard, project_id)
    try:
        async with db.begin_nested():
            prior_ctx, prior_reason = await load_prior_view_context(db, project_id, year, standard=standard)
    except Exception as exc:  # noqa: BLE001 —— 上期是附加列，失败如实说明
        prior_ctx, prior_reason = None, f"合并上期留空：上年数据计算失败（{exc}）"
    all_measures = node_measures(basis)
    out: dict[str, str] = {}
    for node in nodes:
        node_key = str(node.node_key)
        existing = (await db.execute(
            sa.select(ReportGenerationRun).where(
                ReportGenerationRun.operation_id == operation.id,
                ReportGenerationRun.operation_revision == operation_revision,
                ReportGenerationRun.project_id == project_id,
                ReportGenerationRun.node_key == node_key,
            ).with_for_update()
        )).scalar_one_or_none()
        if existing is not None and existing.status == "succeeded":
            out[node_key] = str(existing.id)
            continue
        now = datetime.now(timezone.utc)
        run = existing or ReportGenerationRun(
            project_id=project_id,
            year=year,
            operation_id=operation.id,
            operation_revision=operation_revision,
            node_key=node_key,
            trigger=trigger,
            triggered_by=triggered_by,
            calc_version=CALC_VERSION,
        )
        if existing is None:
            db.add(run)
        run.started_at = run.started_at or now
        run.status = "building"
        run.applicable_standard = standard
        run.input_digest = input_digest
        run.error = None
        run.finished_at = None
        await db.flush()

        results = await node_report_results(
            db, project_id, year, basis=basis, node_key=node_key, standard=standard,
            rows=rows, prior_ctx=prior_ctx, prior_reason=prior_reason,
        )
        row_count = sum(len(items) for items in results.values())
        if row_count == 0:
            raise ReportRunError("REPORT_ROWS_EMPTY", f"节点 {node_key} 没有生成任何报表行")
        canonical = canonical_report_rows(
            results,
            run_id=run.id,
            computed_at=now,
            computed_by=triggered_by,
            operation_input_digest=input_digest,
            account_amounts=all_measures[node_key][MEASURE_CONSOLIDATED],
        )
        run.status = "succeeded"
        run.finished_at = now
        run.updated_at = now
        run.changed_rows = 0
        run.recomputed_rows = row_count
        run.failed_rows = 0
        run.row_count = row_count
        run.report_types = sorted(canonical)
        run.row_digest = report_row_digest(canonical)
        run.rows_json = copy.deepcopy(canonical)
        run.provenance = {**copy.deepcopy(provenance), "node_key": node_key, "node_scope": "intermediate"}
        await db.flush()
        out[node_key] = str(run.id)
    return out


__all__ = ["materialize_node_report_runs", "node_report_results", "publishable_nodes"]


async def with_node_runs(
    db: AsyncSession, result: Any, *, operation: Any, operation_revision: int,
    trigger: str, triggered_by: UUID | None, basis: Any, provenance: dict[str, Any],
) -> Any:
    """根节点运行之后为中间层节点各写一个运行（同一事务、同一 revision）；单层树不产生运行。

    ``result`` 是根运行的 ``ReportRunResult``；有节点运行时返回带 ``node_run_ids`` 的副本。
    """
    from dataclasses import replace

    node_ids = await materialize_node_report_runs(
        db, result.project_id, result.year,
        operation=operation, operation_revision=operation_revision,
        trigger=trigger, triggered_by=triggered_by, basis=basis,
        standard=result.applicable_standard, input_digest=result.input_digest, provenance=provenance,
    )
    return replace(result, node_run_ids=node_ids) if node_ids else result
