# -*- coding: utf-8 -*-
"""第一期验收往返实测抓到的两类取数模块缺陷的守卫（spec workpaper-sync-phase1-bidirectional-acceptance）。

① 取数模块有 store 却没声明 `EMPTY_STORE_PAYLOAD`：空表首版发布抛 HostError（J3 / J2 原来写成
   `EMPTY_PAYLOAD`，平台按 `EMPTY_STORE_PAYLOAD` 读）。
② 契约里一个 workbook 有多张受管表，attach 却不挂兄弟 binding：extract 只读主表，第二张表
   （G12 / G13 审定表、H7 公允价值表）写进去读不回来。

两条都是棘轮：现存例外冻结在下面，新增入口必须满足；例外修好后要从清单里删掉（清单里
出现已满足的入口同样报红，防止清单只增不减）。
"""
from __future__ import annotations

import ast
import importlib
import inspect
import textwrap

import pytest

from app.services.workpaper_sync.adapters.registry import DELIVERED_PER_ENTRY_CONTRACTS
from app.services.workpaper_sync.contracts import load_contract

#: 有 store、未声明空载荷的现存入口（各自在第一期 T1 批次里处理）。
_EMPTY_PAYLOAD_EXEMPT = frozenset({
    "xlsx/b60/gt-b60-bundle",
    "xlsx/gt-e1-monetary-fund",
})

#: 多受管表、attach 不经 `attach_sibling_bindings` 的现存入口（未在第一期验收范围或另有接法，待逐条核实）。
_SIBLING_EXEMPT = frozenset({
    "xlsx/b60/gt-b60-bundle",
    "xlsx/gt-g7-long-term-equity-main",
    "xlsx/gt-e1-monetary-fund",
    "xlsx/gt-f2-stocktake-bundle",
    "xlsx/gt-f2-inventory-valuation",
    "xlsx/gt-f3-notes-payable",
    "xlsx/gt-f4-accounts-payable",
    "xlsx/gt-f5-cost-of-sales",
    "xlsx/gt-b22-a-control-matrix",
})


def _providers():
    for row in DELIVERED_PER_ENTRY_CONTRACTS:
        yield str(row["entry_id"]), str(row["contract_id"]), importlib.import_module(str(row["provider_module"]))


def _missing_empty_payload() -> set[str]:
    return {
        entry for entry, _, mod in _providers()
        if getattr(mod, "STORE_ITEM_ID", None) and not hasattr(mod, "EMPTY_STORE_PAYLOAD")
    }


def _wires_in(func) -> bool:
    """AST：`x = attach_sibling_bindings(...)` 且 `build_excel_adapter(..., sibling_bindings=x)`。

    只看子串会被 import 行骗过（变异把调用换掉后名字仍在 import 里）。
    """
    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    produced = {
        target.id
        for node in ast.walk(tree) if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
        and node.value.func.id in ("attach_sibling_bindings", "_attach_sibling_bindings")  # D4 有本模块薄转发
        for target in node.targets if isinstance(target, ast.Name)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "build_excel_adapter":
            for kw in node.keywords:
                if kw.arg == "sibling_bindings" and isinstance(kw.value, ast.Name) and kw.value.id in produced:
                    return True
    return False


def _attach_wires_siblings(mod) -> bool:
    attach = getattr(mod, "attach_pilot_adapters", None)
    if attach is None:
        return False
    if _wires_in(attach):
        return True
    if "attach_h_entry_adapter" in inspect.getsource(attach):
        from app.services.workpaper_sync import phase5_h_cycle_common as HC

        return _wires_in(HC.attach_h_entry_adapter)
    return False


def _unwired_multi_table() -> set[str]:
    out = set()
    for entry, contract_id, mod in _providers():
        contract = load_contract(contract_id)
        if sum(len(s.tables) for s in contract.sheets) < 2:
            continue
        if not _attach_wires_siblings(mod):
            out.add(entry)
    return out


def test_every_store_backed_provider_declares_its_empty_payload():
    missing = _missing_empty_payload()
    assert missing <= _EMPTY_PAYLOAD_EXEMPT, f"新增未声明 EMPTY_STORE_PAYLOAD 的入口: {sorted(missing - _EMPTY_PAYLOAD_EXEMPT)}"
    stale = _EMPTY_PAYLOAD_EXEMPT - missing
    assert not stale, f"这些入口已声明空载荷，请从豁免清单删掉: {sorted(stale)}"


@pytest.mark.parametrize("module_name", [
    "app.services.workpaper_sync.phase5_j2_defined_benefit",
    "app.services.workpaper_sync.phase5_j3_share_based_payment",
])
def test_j_cycle_empty_payload_matches_the_engine_default(module_name):
    mod = importlib.import_module(module_name)
    assert mod.EMPTY_STORE_PAYLOAD == "[]"


def test_multi_table_contracts_wire_sibling_bindings_at_attach():
    unwired = _unwired_multi_table()
    assert unwired <= _SIBLING_EXEMPT, f"新增多表但 attach 不挂兄弟 binding 的入口: {sorted(unwired - _SIBLING_EXEMPT)}"
    stale = _SIBLING_EXEMPT - unwired
    assert not stale, f"这些入口已挂兄弟 binding，请从豁免清单删掉: {sorted(stale)}"


@pytest.mark.parametrize("entry_id", [
    "xlsx/gt-g11-investment-income",
    "xlsx/gt-g12-net-hedge-gains",
    "xlsx/gt-g13-fair-value-changes",
    "xlsx/gt-g14-credit-impairment-loss",
    "xlsx/gt-h3-investment-property",
    "xlsx/gt-h7-biological-assets",
    "xlsx/gt-i5-other-noncurrent-assets",
])
def test_fixed_entries_stay_wired(entry_id):
    mod = next(m for e, _, m in _providers() if e == entry_id)
    assert _attach_wires_siblings(mod)


def test_h_common_resolves_its_own_provider_module():
    from app.services.workpaper_sync import phase5_h7_biological_assets as H7
    from app.services.workpaper_sync import phase5_h_cycle_common as HC

    assert HC._provider_module_of(H7.IDENTITY) is H7
    bogus = HC.HEntryIdentity(
        entry_id="xlsx/not-registered", adapter_id="x.y", phase5_wave="phase5_x",
        wp_codes=frozenset({"X1"}), template_relative_path="X/x.xlsx", template_sha256="0" * 64,
        primary_store_item_id="X-rows",
    )
    with pytest.raises(HC.HEntrySelectionError):
        HC._provider_module_of(bogus)


# ③ 受管行表的 formula 列模板含裸 `IF(`，而该入口 materialize 前会跑 `neutralize_oo_crash_if_formulas`
#    （摘掉含裸 IF 的 <f>）⇒ substrate 上那一列没有公式，formula mode 对已锚定骨架行必抛
#    ProtectedRegionWriteError。H2-2 D 列（第一期 T1 批 A 首版发布实测）即此形态；先例 L8 R 列 /
#    G11-1102 G/K 列都改成 auto_source。无豁免。


def _neutralized_formula_columns() -> list[tuple[str, str, str]]:
    from app.services.workpaper_sync.g7_oo_crash_if_neutralize import _BARE_IF_CALL
    from app.services.workpaper_sync.store_item_registry import STORE_MERGE_REGISTRY

    hits = []
    for entry, contract_id, mod in _providers():
        plan = STORE_MERGE_REGISTRY.get(contract_id)
        specs_fn = getattr(mod, "managed_row_table_specs", None)
        if plan is None or not getattr(plan, "oo_crash_neutralization_fn", None) or not callable(specs_fn):
            continue
        for spec in specs_fn():
            modes = {col: mode for _k, col, mode, *_ in (getattr(spec, "field_specs", ()) or ())}
            for col, template in dict(getattr(spec, "formula_templates", None) or {}).items():
                if modes.get(col) == "formula" and _BARE_IF_CALL.search(str(template)):
                    hits.append((entry, spec.sheet_key, col))
    return hits


def test_neutralized_bare_if_columns_are_not_formula_mode():
    hits = _neutralized_formula_columns()
    assert not hits, f"formula 列含裸 IF、会被中性化摘掉公式，应改 auto_source: {hits}"


def test_h2_completion_rate_is_auto_source():
    from app.services.workpaper_sync import phase5_h2_02_detail as H202

    modes = {col: mode for _k, col, mode, *_ in H202.FIELD_SPECS_H202}
    assert H202.NEUTRALIZED_COLUMNS_H202 == H202.AUTO_SOURCE_COLUMNS_H202 == ("D",)
    assert modes["D"] == "auto_source" and "D" not in H202.FORMULA_TEMPLATES_H202
    assert H202.COMPLETION_RATE_TEMPLATE_H202.startswith("=IF(")
