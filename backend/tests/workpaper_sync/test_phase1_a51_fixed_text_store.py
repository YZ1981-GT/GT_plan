# -*- coding: utf-8 -*-
"""A5-1 现金流量表审计：逐字段纯文本 store 两方向 + 契约几何（第一期验收任务 9）。

* 契约几何以权威模板为准（openpyxl 逐格读），不以注释为准：此前映射整体差一行，HTML 第 5、7 行
  的未审数 / 调整额被写进模板公式格 D12 / E12 / D14 / E14；
* 出方向：`read_store_payload` 按 24 个 item 读，`build_combined_store_projection` 给出 Projection；
* 回方向：`store_mirror` 按注册表 `fixed_text_merge_fn` 分派，只写变了的 item，值原样落 remark；
* 首版宿主按生产同一份 `read_store_payload` 读多 item store（原先只读 STORE_ITEM_ID 一条）。
"""
from __future__ import annotations

import asyncio
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.workpaper_sync import phase5_a51_cashflow_audit as A51
from app.services.workpaper_sync import phase5_a51_sheets as S
from app.services.workpaper_sync import phase5_a51_store as ST
from app.services.workpaper_sync.adapters.base import FieldValue, Projection
from app.services.workpaper_sync.contracts import FieldMode, ValueType

_REPO = Path(__file__).resolve().parents[3]
_FRONTEND_COMPOSABLE = (
    _REPO / "audit-platform/frontend/src/components/workpaper/composables/useA51CashflowAudit.ts"
)


@pytest.fixture(scope="module")
def contract() -> Any:
    return A51.assert_contract_file_matches_source()


@pytest.fixture(scope="module")
def template_cells() -> dict[str, dict[str, Any]]:
    wb = openpyxl.load_workbook(A51.authoritative_template_path(), data_only=False)
    out: dict[str, dict[str, Any]] = {}
    for sheet in (S.MANAGED_SHEET_AUDIT, S.MANAGED_SHEET_RECONCILE):
        ws = wb[sheet]
        out[sheet] = {
            c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None
        }
    return out


def _is_formula(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("=")


# ═══════════════════════════════════════════════════════════════════════════
# 契约几何 ↔ 权威模板
# ═══════════════════════════════════════════════════════════════════════════


def test_editable_cells_are_plain_cells_on_labelled_rows(template_cells) -> None:
    cells = template_cells[S.MANAGED_SHEET_AUDIT]
    for suffix, col, row, _mode, desc in S.AUDIT_FIELD_MAP:
        assert not _is_formula(cells.get(f"{col}{row}")), f"{suffix}（{desc}）映射到模板公式格 {col}{row}"
        assert cells.get(f"A{row}"), f"{suffix} 映射到第 {row} 行，模板这一行没有行名"
    header = {cells.get(f"{col}{S.HEADER_ROW_AUDIT}") for col in "ADEFGH"}
    assert header == {"项目", "未审金额", "审计调整", "调整说明", "审定数", "备注"}


def test_declared_formula_cells_are_exactly_the_template_formulas(template_cells) -> None:
    audit = template_cells[S.MANAGED_SHEET_AUDIT]
    declared = {f"{c}{r}": f for c, r, f in S.AUDIT_FORMULA_CELLS}
    region = {f"{c}{r}" for c in "DEFGH" for r in range(7, 15)}
    actual = {k: v for k, v in audit.items() if k in region and _is_formula(v)}
    assert declared == actual
    reconcile = template_cells[S.MANAGED_SHEET_RECONCILE]
    declared_r = {f"{c}{r}": f for c, r, f in S.RECONCILE_FORMULA_CELLS}
    # 四组从 R6 起（R3 是表头引用「表头」sheet 的单位名称公式，不在勾稽区内）
    actual_r = {
        k: v for k, v in reconcile.items()
        if (m := re.fullmatch(r"B(\d+)", k)) and int(m.group(1)) >= S.HEADER_ROW_RECONCILE and _is_formula(v)
    }
    assert declared_r == actual_r


def test_store_items_are_the_contract_editable_keys_and_the_page_keys(contract) -> None:
    assert set(ST.STORE_ITEM_IDS) == set(contract.editable_field_keys())
    assert len(ST.STORE_ITEM_IDS) == len(set(ST.STORE_ITEM_IDS)) == 24
    src = _FRONTEND_COMPOSABLE.read_text(encoding="utf-8")
    block = src[src.index("export const AUDIT_ROWS"):src.index("export const RECONCILE_GROUPS")]
    editable_rows = re.findall(r"id: '(\d+)'[^}]*type: 'editable'", block)
    page_keys = {
        f"a51-audit-{row}.{field}"
        for row in editable_rows
        for field in ("unadjusted", "adjustment", "explanation", "remark")
    }
    assert page_keys == set(ST.STORE_ITEM_IDS)


# ═══════════════════════════════════════════════════════════════════════════
# 出方向：store → Projection
# ═══════════════════════════════════════════════════════════════════════════


def test_combined_projection_covers_every_item_and_blank_is_none(contract) -> None:
    payload = {"a51-audit-1.unadjusted": " 88888 ", "a51-audit-1.explanation": "  说明 ", "a51-audit-2.adjustment": ""}
    projection = A51.build_combined_store_projection(payload, contract=contract)
    projection.assert_matches_contract(contract)
    assert set(projection.values) == set(ST.STORE_ITEM_IDS)
    assert projection.values["a51-audit-1.unadjusted"].value == "88888"
    assert projection.values["a51-audit-1.explanation"].value == "  说明 "
    assert projection.values["a51-audit-2.adjustment"].value is None
    assert projection.values["a51-audit-7.remark"].value is None
    assert A51.build_store_projection(A51.EMPTY_STORE_PAYLOAD, contract=contract).values.keys() == projection.values.keys()


@pytest.mark.parametrize("payload", ['"88888"', "88888", "说明文字", [1, 2]])
def test_single_item_payload_is_rejected_not_read_as_empty(contract, payload) -> None:
    with pytest.raises(ST.A51StorePayloadError):
        A51.build_store_projection(payload, contract=contract)


def test_non_numeric_amount_names_the_field(contract) -> None:
    with pytest.raises(ST.A51StorePayloadError, match="货币资金·未审金额"):
        A51.build_combined_store_projection({"a51-audit-1.unadjusted": "1,000"}, contract=contract)


# ═══════════════════════════════════════════════════════════════════════════
# 回方向：Projection → 需要改写的 item
# ═══════════════════════════════════════════════════════════════════════════


def _extracted(values: dict[str, Any], contract: Any) -> Projection:
    fields = {}
    for key, value in values.items():
        spec = contract.field_by_stable_key(key)
        fields[key] = FieldValue(stable_key=key, value=value, value_type=spec.value_type, mode=spec.mode)
    return Projection(contract_id=contract.contract_id, semantic_version=contract.semantic_version,
                      document_type=contract.document_type, values=fields)


def test_merge_writes_only_changed_items(contract) -> None:
    base = {"a51-audit-1.unadjusted": "500.00", "a51-audit-1.remark": "旧", "a51-audit-2.unadjusted": "7"}
    projection = _extracted({
        "a51-audit-1.unadjusted": 500,             # 数值相同 ⇒ 不写
        "a51-audit-1.remark": "新",                # 文本变了
        "a51-audit-2.unadjusted": None,            # 显式清空 ⇒ 空串
        "a51-audit-3.adjustment": Decimal("1234.50"),
        "a51-audit-4.unadjusted": 1011.11,
    }, contract)
    changed = A51.merge_fixed_text_from_projection(projection=projection, base_by_item=base)
    assert changed == {
        "a51-audit-1.remark": "新",
        "a51-audit-2.unadjusted": "",
        "a51-audit-3.adjustment": "1234.5",
        "a51-audit-4.unadjusted": "1011.11",
    }


def test_merge_ignores_formula_and_unmanaged_keys(contract) -> None:
    formula = FieldValue(stable_key="a51-audit-formula-g7", value=1, value_type=ValueType.amount,
                         mode=FieldMode.formula)
    projection = Projection(contract_id=contract.contract_id, semantic_version=contract.semantic_version,
                            document_type=contract.document_type, values={"a51-audit-formula-g7": formula})
    assert A51.merge_fixed_text_from_projection(projection=projection, base_by_item={}) == {}


_AMOUNT = st.decimals(min_value=Decimal("-99999999"), max_value=Decimal("99999999"), places=2,
                      allow_nan=False, allow_infinity=False)
_TEXT = st.text(alphabet=st.characters(min_codepoint=0x4E00, max_codepoint=0x4E2F), min_size=1, max_size=8)


@settings(max_examples=5, deadline=None)
@given(st.dictionaries(st.sampled_from(ST.STORE_ITEM_IDS), st.one_of(_AMOUNT, _TEXT), max_size=24))
def test_property_store_roundtrip_is_lossless(contract, raw) -> None:
    """Property: HTML 文本 → 投影 → 合并进空 store，得到的就是原来非空的那些格（金额按数值等）。

    **Validates: Requirements 3.1, 3.2**
    """
    payload = {}
    for item, value in raw.items():
        amount = contract.field_by_stable_key(item).value_type is ValueType.amount
        if amount and isinstance(value, Decimal):
            payload[item] = str(value)
        elif not amount and isinstance(value, str):
            payload[item] = value
    projection = A51.build_combined_store_projection(payload, contract=contract)
    restored = A51.merge_fixed_text_from_projection(projection=projection, base_by_item={})
    assert set(restored) == set(payload)
    for item, text in payload.items():
        if contract.field_by_stable_key(item).value_type is ValueType.amount:
            assert Decimal(restored[item]) == Decimal(text)
        else:
            assert restored[item] == text
    again = A51.merge_fixed_text_from_projection(projection=projection, base_by_item=restored)
    assert again == {}


# ═══════════════════════════════════════════════════════════════════════════
# 平台接线：read_store_payload / store_mirror / 首版宿主
# ═══════════════════════════════════════════════════════════════════════════


class _Result:
    def __init__(self, value: Any = None, rowcount: int = 1) -> None:
        self._value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._value


class _Session:
    """按 item_id 存 remark；记下全部写语句。"""

    def __init__(self, stored: dict[str, str]) -> None:
        self.stored = dict(stored)
        self.writes: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Result:
        sql = str(getattr(stmt, "text", stmt))
        params = dict(params or {})
        if sql.startswith("SELECT"):
            return _Result(self.stored.get(params.get("item")))
        self.writes.append((sql, params))
        if sql.startswith("UPDATE"):
            hit = params["item"] in self.stored
            if hit:
                self.stored[params["item"]] = params["val"]
            return _Result(rowcount=1 if hit else 0)
        self.stored[params["item"]] = params["val"]
        return _Result()

    async def commit(self) -> None:
        self.commits += 1


def test_read_store_payload_reads_all_items_as_multi(contract) -> None:
    from app.services.workpaper_sync.store_projection_response import read_store_payload

    session = _Session({"a51-audit-1.unadjusted": "88888", "a51-audit-7.remark": "备注"})
    read = asyncio.run(read_store_payload(session=session, wp_id="w", provider=A51))
    assert read.multi and not read.empty
    assert read.payload == {"a51-audit-1.unadjusted": "88888", "a51-audit-7.remark": "备注"}
    empty = asyncio.run(read_store_payload(session=_Session({}), wp_id="w", provider=A51))
    assert empty.multi and empty.empty and empty.payload == {}


def test_mirror_routes_to_fixed_text_lane_and_writes_plain_text(contract) -> None:
    from app.services.workpaper_sync.store_item_registry import resolve_store_merge_plan
    from app.services.workpaper_sync.store_mirror import mirror_projection_into_store

    plan = resolve_store_merge_plan(A51.ADAPTER_ID)
    assert plan.fixed_text_merge_fn == "merge_fixed_text_from_projection" and not plan.dual_store_fn
    session = _Session({"a51-audit-1.unadjusted": "500.00", "a51-audit-1.remark": "旧"})
    projection = _extracted({"a51-audit-1.unadjusted": 500, "a51-audit-1.remark": "新",
                             "a51-audit-7.adjustment": Decimal("-12.30")}, contract)
    asyncio.run(mirror_projection_into_store(session, adapter_id=A51.ADAPTER_ID, project_id="p", wp_id="w",
                                             merged_projection=projection, commit=False))
    assert session.commits == 0
    written = {params["item"]: (sql.split()[0], params["val"]) for sql, params in session.writes}
    assert written == {
        "a51-audit-1.remark": ("UPDATE", "新"),
        "a51-audit-7.adjustment": ("INSERT", "-12.3"),
    }
    insert_sql = next(sql for sql, p in session.writes if p["item"] == "a51-audit-7.adjustment" and sql.startswith("INSERT"))
    assert "remark" in insert_sql and "conclusion" not in insert_sql
    asyncio.run(mirror_projection_into_store(session, adapter_id=A51.ADAPTER_ID, project_id="p", wp_id="w",
                                             merged_projection=projection, commit=True))
    assert session.commits == 1, "纯文本 item 路径与多 item 路径共用顶层一次提交"


def _load_script(relative: str, name: str) -> Any:
    import importlib.util
    import sys

    backend = _REPO / "backend"
    for path in (backend, backend / "scripts" / "check"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    spec = importlib.util.spec_from_file_location(name, backend / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_first_publication_host_reads_every_item(contract) -> None:
    host = _load_script("scripts/fix/fix_projection_first_publication.py", "_a51_first_pub")
    session = _Session({"a51-audit-2.unadjusted": "12345"})
    payload = asyncio.run(host._read_store_payload(session, wp_id="w", store_item_id=A51.STORE_ITEM_ID,
                                                   provider=A51, entry_id=A51.ENTRY_ID))
    assert payload == {"a51-audit-2.unadjusted": "12345"}
    from app.services.workpaper_sync.projection_first_publication import _store_projection_for_provider

    built = _store_projection_for_provider(provider=A51, store_payload=payload, contract=contract)
    assert built.values["a51-audit-2.unadjusted"].value == "12345"


def test_two_way_parity_sees_all_items_on_both_directions() -> None:
    gate = _load_script("scripts/check/check_store_item_two_way_parity.py", "_a51_parity")
    from app.services.workpaper_sync.store_item_registry import STORE_MERGE_REGISTRY

    plan = STORE_MERGE_REGISTRY[A51.ADAPTER_ID]
    assert set(gate._visible_to_outbound(A51)) == set(ST.STORE_ITEM_IDS)
    assert set(gate._visible_to_inbound(A51, plan)) == set(ST.STORE_ITEM_IDS)


# ═══════════════════════════════════════════════════════════════════════════
# 真模板：HTML 值经 materialize 落到正确的格，公式格不被覆盖
# ═══════════════════════════════════════════════════════════════════════════


@pytest.fixture(scope="module")
def a51_adapter(tmp_path_factory: pytest.TempPathFactory, contract) -> dict[str, Any]:
    from app.services.workpaper_sync import excel_instrumentation as EI
    from app.services.workpaper_sync import published_identity_observer as OBS
    from app.services.workpaper_sync.adapters import excel as AX
    from app.services.workpaper_sync.excel_entry_gate import AdapterBuild, FrozenEntryDefinitions
    from tests.workpaper_sync.d4_materialize_harness import _bundle, _digest

    data = EI.instrument_workbook_bytes_static_only(
        A51.read_authoritative_template(), A51.static_only_instrumentation_spec(),
        gate=A51.excel_carrier_gate(), identity_carriers=A51.IDENTITY_CARRIERS,
    ).instrumented_bytes
    _fp, _physical, inventory, _structure = OBS.collect_workbook_structure(
        data=data, contract=contract, sheet_anchors=OBS._frozen_sheet_anchors(A51.build_instrumentation_payload())
    )
    definitions = FrozenEntryDefinitions(
        entry_id=A51.ENTRY_ID, bundle=_bundle(contract), contract=contract,
        adapter_build=AdapterBuild(adapter_id=A51.ADAPTER_ID, adapter_build_digest=_digest("phase1-a51"),
                                   document_type="xlsx", contract_version=contract.semantic_version),
        identity_inventory=inventory, business_sheets=(), dynamic_column_keys={}, structure_inventory_size=0,
    )
    root = tmp_path_factory.mktemp("phase1-a51")
    substrate = root / "substrate.xlsx"
    substrate.write_bytes(data)
    bindings = tuple(A51.static_identity_bindings())
    adapter = AX.build_excel_adapter(definitions=definitions, binding=bindings[0],
                                     sibling_bindings=bindings[1:], direction="html_to_oo")
    return {"adapter": adapter, "substrate": substrate, "root": root}


def test_html_values_land_on_their_rows_and_formulas_survive(contract, a51_adapter) -> None:
    from app.services.workpaper_sync.content_mutation import ContentMutationService
    from app.services.workpaper_sync.projection_first_publication import overlay_store_on_baseline_projection

    adapter, substrate = a51_adapter["adapter"], a51_adapter["substrate"]
    payload = {item: (f"{100 + n}" if contract.field_by_stable_key(item).value_type is ValueType.amount
                      else f"文{n}") for n, item in enumerate(ST.STORE_ITEM_IDS)}
    store = A51.build_combined_store_projection(payload, contract=contract)
    baseline = adapter.extract(artifact=substrate, contract=contract)
    intended = overlay_store_on_baseline_projection(baseline=baseline, store_projection=store)
    output = a51_adapter["root"] / "materialized.xlsx"
    adapter.materialize(substrate=substrate, projection=intended, output=output, contract=contract)
    extracted = adapter.extract(artifact=output, contract=contract)
    ContentMutationService._assert_roundtrip_equivalent(None, intended=intended, extracted=extracted, contract=contract)
    back = A51.merge_fixed_text_from_projection(projection=extracted, base_by_item={})
    assert {k: Decimal(v) if contract.field_by_stable_key(k).value_type is ValueType.amount else v
            for k, v in back.items()} == {
        k: Decimal(v) if contract.field_by_stable_key(k).value_type is ValueType.amount else v
        for k, v in payload.items()}

    ws = openpyxl.load_workbook(output, data_only=False)[S.MANAGED_SHEET_AUDIT]
    assert ws["D7"].value == 100 and ws["D13"].value == 120  # 第 1 行 / 第 7 行的未审金额
    for col, row, formula in S.AUDIT_FORMULA_CELLS:
        assert ws[f"{col}{row}"].value == formula, f"{col}{row} 的模板公式被覆盖"


def test_rehash_precheck_recomputes_static_structure_like_publication(contract, a51_adapter) -> None:
    """结构预检对纯静态 entry 与发布侧同口径重算（原先直取 `instrumentation_spec()` 抛错 ⇒ 刚发布即判 stale）。"""
    from app.services.workpaper_sync.projection_first_publication import _static_structure_anchors
    from app.services.workpaper_sync.publish_time_structure_hash import compute_structure_hash_from_artifact

    rehash = _load_script("scripts/fix/fix_projection_representation_rehash.py", "_a51_rehash")
    substrate = a51_adapter["substrate"]
    got, error = rehash._recompute_from_artifact(relative_path=str(substrate), contract_id=A51.ADAPTER_ID, provider=A51)
    assert error is None, error
    assert got == compute_structure_hash_from_artifact(
        data=substrate.read_bytes(), contract=contract, anchors=_static_structure_anchors(A51))
