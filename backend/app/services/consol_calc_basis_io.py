"""合并计算口径的连库装载与诊断（从 consol_calc_basis 拆出，spec 合并模块改进批 #5b）。

宿主 ``consol_calc_basis`` re-export 这些名字，调用方 import 路径不变。
本模块从宿主 import 纯函数/类型（宿主不 import 本模块，无环）。
"""
from __future__ import annotations

import itertools
from collections.abc import Iterable
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import TrialBalance
from app.models.consolidation_models import EliminationEntry, ReviewStatusEnum
from app.services.consol_group_tree import TreeNode, Diagnostic
from app.services.ledger_import.direction_resolver import resolve_account_direction  # noqa: F401  语义占位（与宿主同源）

# 宿主（consol_calc_basis）纯函数/类型不在此 import：宿主尾部 re-export 本模块时把
# 它们注入本模块 globals（见宿主文件末尾），双向 import 环由此消除。


def _host_ref(name: str):  # noqa: ANN001, ANN202
    """宿主名字延迟解析（主模块 import 本模块时自身尚未初始化完，避免环）。"""
    import importlib
    return getattr(importlib.import_module('app.services.consol_calc_basis'), name)


def __getattr__(name: str):
    """模块级懒解析：函数体内引用的宿主纯函数/类型在调用期从宿主取（循环导入安全）。"""
    try:
        return _host_ref(name)
    except AttributeError:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}') from None


ZERO = Decimal('0')
ONE = Decimal('1')


_STATUS_TEXT = {"draft": "草稿", "pending_review": "待审批", "rejected": "已驳回"}


def orphan_diagnostics(
    orphans: Iterable[OrphanEntry], statuses: dict[UUID, str] | None = None,
) -> list[Diagnostic]:
    """未归属分录 → 企业树诊断（需求 6.4 / 9.4）。

    已审批的 ⇒「未计入合并」；其余状态（``statuses`` 给出）⇒ 提示先改归属或删除，否则提交审批会被拦下。
    没给状态的按已审批处理（重算结果只含已审批分录）。
    """
    out: list[Diagnostic] = []
    for o in orphans:
        status = (statuses or {}).get(o.entry_id, "approved")
        label = o.entry_no or o.entry_id
        if status == "approved":
            message = f"分录 {label} 未计入合并：{o.reason}"
        else:
            message = (
                f"分录 {label}（{_STATUS_TEXT.get(status, status)}）找不到归属节点：{o.reason}；"
                "请修改归属或删除后再提交审批"
            )
        out.append(Diagnostic("orphan_entries", message, company_code=o.branch_entity_code))
    return out


def account_options(tree: TreeNode, tb_rows: Iterable[TbRow], entries: Iterable[EntryRecord]) -> list[dict]:
    """差额录入可选科目（需求 9.3）：数据叶子试算表科目 ∪ 本树分录明细行科目（含未审批分录）。

    名称、类别、方向与计算口径同一取法（试算表按树序优先、缺失取分录行；方向即 ``account_sign``），
    所以面板里看到的「借方性质 / 贷方性质」就是金额归一用的方向。按科目码排序。
    """
    from app.services.account_chart_service import _infer_category

    names: dict[str, str] = {}
    categories: dict[str, Any] = {}
    sources: dict[str, set[str]] = {}
    for _leaf, row in _canonical_tb_rows(data_leaves(tree), tb_rows):
        code = (row.account_code or "").strip()
        if not code:
            continue
        sources.setdefault(code, set()).add("trial_balance")
        if row.account_name and code not in names:
            names[code] = row.account_name
        if row.account_category is not None and code not in categories:
            categories[code] = row.account_category
    for entry in sorted(entries, key=_entry_sort_key):
        for line in entry.lines:
            sources.setdefault(line.account_code, set()).add("entries")
            if line.account_name and line.account_code not in names:
                names[line.account_code] = line.account_name

    options: list[dict] = []
    for code in sorted(sources):
        name = names.get(code)
        category = categories.get(code)
        if category is None:
            category = _infer_category(code, name or "")
        options.append({
            "account_code": code,
            "account_name": name,
            "account_category": _enum_value(category) or None,
            "direction": "credit" if account_sign(code, name) < ZERO else "debit",
            "in_trial_balance": "trial_balance" in sources[code],
            "in_entries": "entries" in sources[code],
        })
    return options


# ─────────────────────────────── 薄装载（连库） ───────────────────────────────


async def load_tb_rows(db: AsyncSession, project_ids: Iterable[UUID], year: int) -> list[TbRow]:
    """数据叶子单体项目的审定数（``audited_amount``，未删，按标准科目码）。"""
    ids = sorted(set(project_ids), key=str)
    if not ids:
        return []
    result = await db.execute(
        sa.select(
            TrialBalance.project_id,
            TrialBalance.standard_account_code,
            TrialBalance.account_name,
            TrialBalance.account_category,
            TrialBalance.audited_amount,
            TrialBalance.company_code,
        ).where(
            TrialBalance.project_id.in_(ids),
            TrialBalance.year == year,
            TrialBalance.is_deleted == sa.false(),
        )
    )
    return [TbRow(r[0], r[1], r[2], r[3], r[4], r[5]) for r in result.all()]


async def load_tree_entries(
    db: AsyncSession, tree: TreeNode, year: int, *, approved_only: bool = True,
) -> list[EliminationEntry]:
    """树内全部合并节点的合并项目在该年度的分录（未删；默认只取已审批，需求 6.3）。"""
    consol_ids = sorted(index_tree(tree).consol_by_project, key=str)
    if not consol_ids:
        return []
    stmt = sa.select(EliminationEntry).where(*entry_scope(consol_ids, year, approved_only=approved_only))
    result = await db.execute(stmt.order_by(EliminationEntry.entry_no, EliminationEntry.id))
    return list(result.scalars().all())


def entry_scope(project_ids: Iterable[UUID], year: int, *, approved_only: bool = True) -> tuple:
    """合并计算取分录的条件（未删、该年度；默认只取已审批，需求 6.3）。"""
    scope = (EliminationEntry.project_id.in_(list(project_ids)), EliminationEntry.year == year,
             EliminationEntry.is_deleted == sa.false())
    return scope + ((EliminationEntry.review_status == ReviewStatusEnum.approved,) if approved_only else ())


async def load_orphan_diagnostics(db: AsyncSession, tree: TreeNode, year: int) -> list[Diagnostic]:
    """本树全部未删分录中找不到归属差额节点的 ⇒ 企业树诊断（需求 6.4）。

    与重算同一归属函数；已审批的就是重算里没计入的那批。草稿等未审批分录也列出 —— 它们的归属节点
    已不在树上，差额面板里找不到，不提示就只能等提交审批时被拦。
    """
    entries = await load_tree_entries(db, tree, year, approved_only=False)
    statuses = {e.id: _enum_value(e.review_status) for e in entries}
    records, invalid = records_from_entries(entries)
    orphans = attribute_entries(records, index_tree(tree), invalid)[1]
    return orphan_diagnostics(orphans, statuses)


async def load_account_options(db: AsyncSession, tree: TreeNode, year: int) -> list[dict]:
    """差额录入可选科目：数据叶子试算表 + 本树全部未删分录（明细行无法识别的分录不提供科目）。"""
    leaves = data_leaves(tree)
    tb_rows = await load_tb_rows(db, (n.project_id for n in leaves if n.project_id is not None), year)
    records, _invalid = records_from_entries(await load_tree_entries(db, tree, year, approved_only=False))
    return account_options(tree, tb_rows, records)


