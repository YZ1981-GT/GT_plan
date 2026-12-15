"""已确认的表级汇总设置及确认、重算共用校验。"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_mapping_models import (
    ConsolNoteMappingBinding as Binding,
    ConsolNoteMappingRule as Rule,
    ConsolNoteTemplateBinding as TemplateBinding,
)
from app.services.consol_note_agg_apply import resolve_merge_column
from app.services.consol_note_agg_rules import resolve_scope, unknown_picked_nodes


class AggOptionError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


async def bound_rule_options(db: AsyncSession, project_id: UUID, sections: Sequence[str]):
    if not sections:
        return []
    # stale 是行结构失效，不是撤销表范围。排除它会在重算后丢失已确认范围。
    return (await db.execute(sa.select(Rule, Binding.entity_node_key)
        .join(Binding, Binding.rule_id == Rule.id)
        .join(TemplateBinding, sa.and_(TemplateBinding.project_id == Rule.project_id,
              TemplateBinding.section_id == Rule.section_id,
              TemplateBinding.template_version_id == Rule.template_version_id))
        .where(Rule.project_id == project_id, Rule.section_id.in_(sections), Rule.is_active.is_(True),
               Binding.project_id == Rule.project_id, Binding.section_id == Rule.section_id,
               Binding.status.in_(("confirmed", "stale"))))).all()


def collect_options(bound_rows) -> tuple[dict[str, Any], dict[str, list[str]]]:
    groups: dict[str, list] = {}
    for rule, node_key in bound_rows:
        groups.setdefault(rule.section_id, []).append((rule.agg_options or None, node_key))
    options, conflicts = {}, {}
    for sid, group in groups.items():
        option = group[0][0]
        if any(other != option for other, _ in group):
            conflicts[sid] = sorted({key for _, key in group})
        elif option is not None:
            options[sid] = option
    return options, conflicts


def conflict_error(keys: list[str]) -> AggOptionError:
    return AggOptionError(409, "AGG_OPTION_CONFLICT",
                          f"同一表的已确认汇总设置不一致，请重新设置：{'、'.join(keys[:10])}")


def validate_merge(option: dict[str, Any], headers: list[Any]) -> int | None:
    mode = option.get("floating_mode", "flatten")
    if mode not in ("flatten", "by_column"):
        raise AggOptionError(422, "INVALID_AGG_OPTION", "汇总方式无效，请重新选择")
    if mode == "flatten":
        return None
    column = option.get("merge_column")
    if not isinstance(column, dict) or not column:
        raise AggOptionError(422, "MERGE_COLUMN_REQUIRED", "按列归并必须指定归并列，请先选择归并方式")
    index = resolve_merge_column(headers, column)
    if index is None:
        label = column.get("header") or column.get("index")
        raise AggOptionError(422, "MERGE_COLUMN_NOT_FOUND", f"归并列「{label}」在表头中不存在或无法唯一识别，请重新选择")
    return index


def scoped_leaves(tree: Any, option: Any, node_key: str | None, *, leaves=None):
    """取表级范围与请求节点的交集，并按单体项目去重。"""
    from app.services.consol_calc_basis import data_leaves
    from app.services.consol_tree_service import find_node_by_key

    if not isinstance(option, dict):
        raise AggOptionError(422, "INVALID_AGG_OPTION", "汇总设置无效，请重新选择")
    scope = option.get("scope", {"kind": "all"})
    if not isinstance(scope, dict) or scope.get("kind") not in ("all", "direct", "picked"):
        raise AggOptionError(422, "INVALID_AGG_SCOPE", "汇总范围无效，请重新选择")
    kind = scope["kind"]
    if not tree:
        raise AggOptionError(400, "NO_TREE", "无法构建企业树，不能按范围汇总")
    node = find_node_by_key(tree, node_key) if node_key else tree
    if node is None:
        raise AggOptionError(404, "NODE_NOT_FOUND", f"节点 {node_key} 不在当前企业树中")
    if kind == "picked":
        keys = scope.get("node_keys")
        if not isinstance(keys, list) or any(not isinstance(key, str) or not key.strip() for key in keys):
            raise AggOptionError(422, "INVALID_AGG_SCOPE", "勾选的企业节点无效，请重新选择")
        if not keys:
            raise AggOptionError(400, "EMPTY_AGG_SCOPE", "请至少勾选一个企业节点")
        unknown = unknown_picked_nodes(tree, scope)
        if unknown:
            raise AggOptionError(400, "NODE_NOT_IN_TREE", f"勾选的企业节点不在当前企业树中：{'、'.join(unknown[:10])}")
    allowed = None if kind == "all" else set(resolve_scope(tree, scope))
    candidates = data_leaves(node)
    if leaves is not None:
        candidate_keys = {leaf.node_key for leaf in leaves}
        candidates = [leaf for leaf in candidates if leaf.node_key in candidate_keys]
    scoped = {}
    for leaf in candidates:
        if leaf.project_id is not None and (allowed is None or leaf.node_key in allowed):
            scoped.setdefault(leaf.project_id, leaf)
    if not scoped:
        raise AggOptionError(400, "EMPTY_AGG_SCOPE", "表级范围与当前节点没有可汇总的企业，请重新选择")
    return list(scoped.values())


def floating_bounds(data: dict[str, Any]) -> int | None:
    rows = data.get("rows") or []
    region = data.get("_agg_provenance") or []
    start = data.get("_agg_floating_start")
    if not region or type(start) is not int or not 0 <= start <= len(rows) - len(region):
        return None
    # 行被手工插删后，不能把旧溯源套给位置相同但行名已变化的明细。
    if any(not isinstance(item, dict) or not isinstance(row, (list, tuple)) or not row or not (item.get("cells") or [])
           or row[0] != item["cells"][0] for item, row in zip(region, rows[start:start + len(region)])):
        return None
    return start


def split_floating_region(data: dict[str, Any]) -> tuple[list, list[dict[str, Any]]]:
    """拆开本轮写入的浮动区，避免按固定行名再累加一次。"""
    rows = data["rows"]
    region = data.get("_agg_provenance") or []
    start = floating_bounds(data)
    if start is None:
        return rows, []
    end = start + len(region)
    return rows[:start] + rows[end:], [
        {**item, "cells": cells} for item, cells in zip(region, rows[start:end])
    ]
