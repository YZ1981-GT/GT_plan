"""合并计算口径的试算金额与节点金额（自 ``consol_calc_basis`` 拆出，调用方 import 路径不变）。

宿主 ``consol_calc_basis`` 末尾 re-export 本模块；本模块以 ``import … as _host`` 引用宿主纯函数，
函数体运行时才取属性，循环导入安全（宿主先初始化完毕再导入本模块）。
"""
from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

import app.services.consol_calc_basis as _host
from app.services.consol_group_tree import KIND_ELIM
from app.services.consol_tree_service import TreeNode, iter_nodes

ZERO = Decimal("0")
ONE = Decimal("1")


def aggregate_leaf_amounts(
    company_amounts: Iterable[tuple[dict, dict[str, Decimal]]],
) -> tuple[dict[str, Decimal], dict[str, list[dict]]]:
    """个别数汇总 + 溯源（B1 核心，合并试算唯一实现）。

    ``company_amounts`` = ``[(节点元信息, {科目: 审定数}), ...]``；元信息至少含 ``company_code`` /
    ``company_name``，其余键（``node_key`` / ``role`` …）原样带进溯源行。
    金额 0 不写溯源行；``acc[a]`` 恒等于 ``Σ prov[a][*].amount``（P2），全程 Decimal（P7）。
    """
    acc: dict[str, Decimal] = {}
    prov: dict[str, list[dict]] = {}
    for meta, amounts in company_amounts:
        extra = {k: v for k, v in meta.items() if k not in ("company_code", "company_name")}
        for code, amount in amounts.items():
            if amount == ZERO:
                continue
            acc[code] = acc.get(code, ZERO) + amount
            prov.setdefault(code, []).append({
                "company_code": meta.get("company_code"),
                "company_name": meta.get("company_name"),
                "amount": str(amount),
                **extra,
            })
    return acc, prov


def leaf_meta(leaf: TreeNode, entity_kind: str) -> dict:
    """数据叶子的溯源元信息（需求 5.9：标注每行来自哪个节点）。"""
    return {
        "company_code": leaf.company_code,
        "company_name": leaf.company_name,
        "node_key": leaf.node_key,
        "role": leaf.role,
        "entity_kind": entity_kind,
        "display_name": leaf.display_name or leaf.company_name,
        "source_project_id": str(leaf.project_id) if leaf.project_id else None,
    }


def _enrich_by_company(by_company: list[dict], leaf_tb_codes: dict[str, set[str]]) -> list[dict]:
    """给 by_company 条目补上 TB 原始 company_code（身份映射溯源）。

    返回新列表（浅拷贝各条目 dict），不修改原始 by_company。
    """
    enriched = []
    for item in by_company:
        nk = item.get("node_key")
        if nk and nk in leaf_tb_codes:
            new_item = {**item, "source_tb_company_codes": sorted(leaf_tb_codes[nk])}
        else:
            new_item = dict(item)
        enriched.append(new_item)
    return enriched


def trial_amounts(basis: _host.CalcBasis) -> dict[str, _host.TrialAmounts]:
    """合并试算逐科目：个别数汇总（全部数据叶子）+ 调整 + 抵销 = 合并数（需求 5.9 / P8）。

    溯源 ``by_company`` 按数据叶子逐行记录（金额 0 不写），合计恒等于个别数汇总。
    ``source_entry_ids`` 列出贡献了调整/抵销的分录 UUID（provenance，可从附注/报表反查分录）。
    """
    kinds = _host.entity_kinds(basis.tree)
    acc, prov = aggregate_leaf_amounts(
        (leaf_meta(leaf, kinds.get(leaf.company_code, "subsidiary")), basis.leaf_amounts.get(leaf.node_key, {}))
        for leaf in _host.data_leaves(basis.tree)
    )
    elim_keys = [n.node_key for n in iter_nodes(basis.tree) if n.kind == KIND_ELIM]
    out: dict[str, _host.TrialAmounts] = {}
    for a in basis.accounts:
        individual = acc.get(a, ZERO)
        adjustment = elimination = ZERO
        for key in elim_keys:
            adj, elim = _host.elim_net(basis, key, a)
            adjustment += adj
            elimination += elim
        # 从 entry_accounts 收集该科目的分录 provenance
        entry_ids = sorted(str(eid) for eid in basis.entry_accounts.get(a, set()))
        # 给 by_company 补上 TB 原始 company_code（身份映射溯源）
        enriched = _enrich_by_company(list(prov.get(a, [])), basis.leaf_tb_codes)
        out[a] = _host.TrialAmounts(
            individual_sum=individual,
            consol_adjustment=adjustment,
            consol_elimination=elimination,
            consol_amount=individual + adjustment + elimination,
            by_company=enriched,
            source_entry_ids=entry_ids,
        )
    return out


class NodeNotFoundError(LookupError):
    """企业树中没有该 node_key 的节点。"""


def node_amount_rows(basis: _host.CalcBasis, node_key: str) -> list[dict]:
    """某节点逐科目金额（与差额表同一口径 ``node_values``），只列有非零金额的科目，按科目码排序。"""
    values = _host.node_values(basis).get(node_key)
    if values is None:
        raise NodeNotFoundError(node_key)
    rows: list[dict] = []
    for code in basis.accounts:
        amounts = values[code]
        cols = amounts.columns()
        if not any(cols.values()):
            continue
        rows.append({
            "account_code": code,
            "account_name": basis.names.get(code),
            "direction": "credit" if basis.signs.get(code, ONE) < ZERO else "debit",
            **{k: str(v) for k, v in cols.items()},
        })
    return rows


async def load_node_amounts(
    db: AsyncSession, project_id: UUID, node_key: str, year: int | None = None,
) -> dict | None:
    """实时按计算口径求某节点金额（不读差额表存量，也不写库）。

    差额分录面板用（需求 9.3）：审批后差额表由事件异步重算，面板直接求值，看到的就是重算会写入的数。
    项目不存在返回 None；节点不在本项目企业树中抛 ``NodeNotFoundError``。
    """
    from app.services.consol_group_tree import build_group_tree

    result = await build_group_tree(db, project_id)
    if result is None or result.root is None:
        return None
    tree = result.root
    node = next((n for n in iter_nodes(tree) if n.node_key == node_key), None)
    if node is None:
        raise NodeNotFoundError(node_key)
    effective_year = year if year is not None else result.year
    payload = {
        "year": effective_year,
        "node_key": node.node_key,
        "display_name": node.display_name or node.company_name,
        "kind": node.kind,
        "rows": [],
    }
    if effective_year is None:
        return payload
    basis = await _host.load_calc_basis(db, project_id, effective_year, tree=tree)
    assert basis is not None
    payload["rows"] = node_amount_rows(basis, node_key)
    return payload
