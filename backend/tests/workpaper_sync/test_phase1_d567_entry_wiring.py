# -*- coding: utf-8 -*-
"""D5 / D6 / D7（任务 7）与 D3（任务 8）扩容面接进发布与同步链（spec workpaper-sync-phase1-bidirectional-acceptance）。

钉住【测试】项目首版发布实测抓到的四处断口：
① 工厂 cfg 只发单数 instrumentation ⇒ 契约声明的扩容 sheet / 审定表在发布时刻结构哈希判漂移；
② 扩容契约把 A 列无标签的 footer 补成「合计」⇒ materialize FooterAnchorDriftError（D7-5 / D7-6）；
   同 sheet 双区契约表没写 uuid_col ⇒ 兄弟 binding 对不上表；
③ store 只认主 item ⇒ 扩容 sheet 两方向都不通；同一 item 的多区（D6-3）回写要穿线；
④ `date` 字段的日期格被 openpyxl 读成零点 datetime ⇒ 首版基线 materialize 规范化失败（D5-4）。
"""
from __future__ import annotations

import importlib
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.workpaper_sync.contracts import ValueType
from app.services.workpaper_sync.definitions import canonical_digest

_PROVIDERS = {
    #: D3 审定表D3-1 由扩容模块寄生在首个扩容 spec 上（不是主 spec），覆盖判据按全部 spec 的静态区算。
    "d3": ("app.services.workpaper_sync.phase5_d3_prepaid_receipts", "merge_projection_into_all_d3_stores"),
    "d5": ("app.services.workpaper_sync.phase5_d5_receivables_financing", "merge_projection_into_all_d5_stores"),
    "d6": ("app.services.workpaper_sync.phase5_d6_contract_assets", "merge_projection_into_all_d6_stores"),
    "d7": ("app.services.workpaper_sync.phase5_d7_contract_liabilities", "merge_projection_into_all_d7_stores"),
}


def _provider(tag: str):
    return importlib.import_module(_PROVIDERS[tag][0])


@pytest.mark.parametrize("tag", sorted(_PROVIDERS))
def test_instrumentation_covers_every_contract_sheet(tag: str) -> None:
    mod = _provider(tag)
    contract = mod.load_contract_from_disk()
    specs = mod.instrumentation_specs()
    primary = mod.instrumentation_spec()
    assert specs[0].table_name == primary.table_name and specs[0].managed_sheet == primary.managed_sheet
    covered = {s.resolved_sheet_key for s in specs} | {
        str(static["sheet_key"]) for s in specs for static in s.static_sheets
    }
    assert covered == {s.sheet_key for s in contract.sheets}
    #: 审定表必须是 instrumentation 形态（region_boundary_locator），不是契约形态（locator + footer）
    statics = [static for s in specs for static in s.static_sheets]
    assert statics and all("region_boundary_locator" in st and "locator" not in st for st in statics)


@pytest.mark.parametrize("tag", sorted(_PROVIDERS))
def test_published_instrumentation_is_the_plural_payload_the_contract_freezes(tag: str) -> None:
    mod = _provider(tag)
    contract = mod.assert_contract_file_matches_source()
    payload = mod.instrumentation_definition_payload()
    assert len(payload["managed_sheets"]) == len(mod.instrumentation_specs())
    assert contract.canonical_payload["instrumentation_definition_sha256"] == canonical_digest(payload)


@pytest.mark.parametrize("tag", sorted(_PROVIDERS))
def test_store_items_cover_every_contract_store_item(tag: str) -> None:
    mod = _provider(tag)
    contract = mod.load_contract_from_disk()
    declared = {
        str(f.get("store_item_id"))
        for sheet in contract.canonical_payload["sheets"]
        for table in sheet["tables"]
        for f in table["fields"]
        if f.get("store_item_id")
    }
    assert len(mod.STORE_ITEM_IDS) > 1
    assert tuple(mod.STORE_ITEM_IDS) == mod.all_store_item_ids()
    assert set(mod.STORE_ITEM_IDS) == declared


@pytest.mark.parametrize("tag", sorted(_PROVIDERS))
def test_registry_mirrors_every_store_item(tag: str) -> None:
    from app.services.workpaper_sync.store_item_registry import STORE_MERGE_REGISTRY

    mod = _provider(tag)
    plan = STORE_MERGE_REGISTRY[mod.ADAPTER_ID]
    assert plan.dual_store_fn == "_mirror_dual_stores"
    assert plan.merge_all_fn == _PROVIDERS[tag][1] and callable(getattr(mod, plan.merge_all_fn))


def _anchor_json_key(spec) -> str:
    return spec.field_specs[spec.ghost_row_anchor_index][4]


def _synthetic_payloads(mod) -> dict[str, list[dict]]:
    payloads: dict[str, list[dict]] = {}
    for spec in mod._row_table_specs():
        row = {spec.row_identity_key: f"{spec.table_key}-1", _anchor_json_key(spec): f"{spec.table_key} 名称"}
        if spec.row_section_field:
            row[spec.row_section_field] = spec.row_section_value
        payloads.setdefault(spec.store_item_id, []).append(row)
    return payloads


@pytest.mark.parametrize("tag", sorted(_PROVIDERS))
def test_combined_projection_and_merge_all_round_trip_every_item(tag: str) -> None:
    mod = _provider(tag)
    contract = mod.load_contract_from_disk()
    payloads = _synthetic_payloads(mod)
    proj = mod.build_combined_store_projection(
        {k: json.dumps(v, ensure_ascii=False) for k, v in payloads.items()}, contract=contract
    )
    specs = mod._row_table_specs()
    assert {s.table_key for s in specs} <= set(proj.row_keys)
    merged = getattr(mod, _PROVIDERS[tag][1])(projection=proj, base_by_item={})
    assert set(merged) == set(mod.STORE_ITEM_IDS)
    #: 每个 item 只长出自己那几张表的行（别表同名列的行不串进来）；行身份键按 spec 取（D3-4 是 rowKey）
    identity = {s.store_item_id: s.row_identity_key for s in specs}
    for item_id, rows in payloads.items():
        key = identity[item_id]
        assert {r[key] for r in merged[item_id][0]} == {r[key] for r in rows}, item_id
    for spec in specs:
        rows = {r[spec.row_identity_key]: r for r in merged[spec.store_item_id][0]}
        row = rows[f"{spec.table_key}-1"]
        assert row[_anchor_json_key(spec)] == f"{spec.table_key} 名称"
        if spec.row_section_field:
            assert row[spec.row_section_field] == spec.row_section_value


def test_d3_adjudication_is_mounted_once_and_the_guard_checks_the_published_list() -> None:
    """D3 扩容模块已把审定表D3-1 挂在首个扩容 spec 上：entry 合并清单不得在主 spec 上再挂一次；
    对齐守卫校验的必须是发布链冻结的同一份清单（原先守卫另拼一份，与发布链各管各的）。"""
    from app.services.workpaper_sync import phase5_d3_expansion as exp

    mod = _provider("d3")
    specs = mod.instrumentation_specs()
    assert [st["sheet_key"] for s in specs for st in s.static_sheets] == [exp.adjudication_spec().sheet_key]
    assert not specs[0].static_sheets and specs[1].static_sheets
    exp.assert_specs_align_with_contract_sheets(mod.load_contract_from_disk())
    assert mod.instrumentation_definition_payload()["managed_sheets"] == (
        mod._instrumentation_definition_payload()["managed_sheets"]
    )


def test_d6_impairment_two_sections_share_one_item_and_keep_existing_rows() -> None:
    """D6-3 单项 / 组合两区共用 `D6-3-rows`：回写按区穿线，任一区都不能被另一区的结果盖掉。"""
    mod = _provider("d6")
    contract = mod.load_contract_from_disk()
    payloads = _synthetic_payloads(mod)
    proj = mod.build_combined_store_projection(
        {k: json.dumps(v, ensure_ascii=False) for k, v in payloads.items()}, contract=contract
    )
    untouched = {"rowId": "other-1", "category": "other", "itemName": "不受管的行"}
    merged = mod.merge_projection_into_all_d6_stores(projection=proj, base_by_item={"D6-3-rows": [untouched]})
    rows = {r["rowId"]: r for r in merged["D6-3-rows"][0]}
    assert {"impairment_single_rows-1", "impairment_group_rows-1", "other-1"} <= set(rows)
    assert rows["other-1"] == untouched
    assert merged["D6-3-rows"][1] >= 2


def test_malformed_item_payload_is_a_domain_error_naming_the_item() -> None:
    mod = _provider("d7")
    with pytest.raises(mod.StorePayloadError, match="D7-4-credit-rows"):
        mod.build_combined_store_projection(
            {"D7-4-credit-rows": json.dumps({"not": "rows"})}, contract=mod.load_contract_from_disk()
        )


def _expansion_tables(tag: str, **kw) -> dict[str, dict]:
    from app.services.workpaper_sync.phase5_d567_expansion_contract import build_expansion_sheets

    exp = importlib.import_module(f"app.services.workpaper_sync.phase5_{tag}_expansion")
    return {t["table_key"]: t for s in build_expansion_sheets(exp.managed_row_table_specs(), **kw) for t in s["tables"]}


def test_blank_footer_marker_declares_no_footer_anchor() -> None:
    tables = _expansion_tables("d7")
    assert "footer_anchor" not in tables["long_term_rows"]
    assert "footer_anchor" not in tables["related_party_rows"]
    assert tables["inspection_period_rows"]["footer_anchor"]["marker"] == "合计"


def test_uuid_col_is_opt_in_and_pairs_same_sheet_regions() -> None:
    assert all("uuid_col" not in t for t in _expansion_tables("d7").values())
    tables = _expansion_tables("d7", with_uuid_col=True)
    assert tables["analysis_debit_rows"]["uuid_col"] != tables["analysis_credit_rows"]["uuid_col"]
    assert tables["inspection_period_rows"]["uuid_col"] != tables["inspection_post_rows"]["uuid_col"]


def test_date_serial_folds_to_date_only_for_date_fields_at_midnight() -> None:
    from app.services.workpaper_sync.excel_extract import _excel_date_serial_as_date as fold

    assert fold(datetime(2021, 12, 31), ValueType.date) == date(2021, 12, 31)
    assert type(fold(datetime(2021, 12, 31), ValueType.date)) is date
    noon = datetime(2021, 12, 31, 12, 30)
    assert fold(noon, ValueType.date) is noon
    aware = datetime(2021, 12, 31, tzinfo=timezone.utc)
    assert fold(aware, ValueType.date) is aware
    midnight = datetime(2021, 12, 31)
    assert fold(midnight, ValueType.datetime) is midnight
    assert fold("2021-12-31", ValueType.date) == "2021-12-31"


def test_extract_reads_date_formatted_cell_of_a_date_field_without_anomaly() -> None:
    """走 `_collect_fields` 本体：D5-4 计量日（模板 E12 是日期格）读成 `date`，不记规范化异常。"""
    from app.services.workpaper_sync import excel_extract as X
    from app.services.workpaper_sync.excel_extract import StreamingProjectionBudget
    from app.services.workpaper_sync.limits import load_limits

    contract = _provider("d5").load_contract_from_disk()
    table = next(t for s in contract.sheets for t in s.tables if t.table_key == "fair_value_rows")
    spec = next(f for f in table.fields if f.column_key == "measurement_date")
    values: dict = {}
    anomalies: list = []
    X._collect_fields(
        specs=[spec], row_identity="r1", excel_rows=[12], cells={"E12": datetime(2021, 12, 31)},
        formula_cells={}, table=table, region=SimpleNamespace(sheet_name="D5-4", first_row=12, last_row=16),
        binding=None, values=values, formula_inventory={}, anomalies=anomalies, findings=[],
        baseline=None, baseline_formulas=None, budget=StreamingProjectionBudget(load_limits()), sidecar=None,
    )
    assert not anomalies
    assert values["fair_value_rows/r1/measurement_date"].value == date(2021, 12, 31)
