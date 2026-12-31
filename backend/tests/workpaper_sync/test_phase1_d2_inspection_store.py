"""D2 检查工作簿回方向（第一期验收任务 10）：契约派生的行表规格 + 合回各 store item。

判据：
* 规格与契约、与各 sheet 模块手写的出方向投影逐列同口径（两方向同源）；
* 出方向投影 → 改一格 → 回方向合并：改动落回本表的 item，`_gt` / 宿主自有键 / 其它行不动；
* OO 里新增的行建出来、带 rowId；只有杂散值的幽灵行不建；D2-7 凭证行没有客户名称也照建；
* D2-10 不再受管（前端模型与模板不同构），它的 item 不在两方向清单里；
* 注册表经 store_mirror 走多 item 镜像，每个改过的 item 各写一次。
"""
from __future__ import annotations

import copy
import dataclasses
import json
import uuid
from typing import Any

import pytest

from app.services.workpaper_sync import pilot_d2_inspection as P
from app.services.workpaper_sync.adapters.base import FieldValue
from app.services.workpaper_sync.phase5_row_table_sheet import managed_field_specs, resolve_json_path
from app.services.workpaper_sync.store_item_registry import STORE_MERGE_REGISTRY
from app.services.workpaper_sync.store_mirror import mirror_projection_into_store

#: 各 sheet 模块的手写字段清单（出方向投影用的那份）：table_key → ((column_key, json_path), …)
_HAND_WRITTEN = {
    "related_party_rows": ("phase5_d2_06_related_party", "FIELD_SPECS"),
    "vc_current_rows": ("phase5_d2_07_voucher_check", "FIELD_SPECS"),
    "vc_post_rows": ("phase5_d2_07_voucher_check", "FIELD_SPECS"),
    "writeoff_reversal_rows": ("phase5_d2_11_writeoff", "REVERSAL_FIELD_SPECS"),
    "writeoff_writeoff_rows": ("phase5_d2_11_writeoff", "WRITEOFF_FIELD_SPECS"),
    "pledge_rows": ("phase5_d2_12_pledge", "PLEDGE_FIELD_SPECS"),
    "bizmodel_group_rows": ("phase5_d2_13_bizmodel", "FIELD_SPECS"),
    "ecl_single_rows": ("phase5_d2_09_ecl_single", "FIELD_SPECS"),
}


def _contract() -> Any:
    return P.load_entry_contract()


def _value(vtype: str, n: int, tag: str) -> Any:
    return 1000.0 + n if vtype == "amount" else f"{tag}-{n}"


def _rows(spec: Any, n_rows: int) -> list[dict]:
    out = []
    for n in range(1, n_rows + 1):
        row: dict = {spec.row_identity_key: f"{spec.table_key}-{n}", "_gt": {"vk": f"k{n}"}, "hostOnly": n}
        for ck, _col, mode, vt, path, _h, _g in spec.field_specs:
            if mode == "editable":
                row[path] = _value(vt, n, ck)
        out.append(row)
    return out


def _world() -> tuple[dict[str, list[dict]], Any]:
    store: dict[str, list[dict]] = {}
    for spec in P.managed_row_table_specs():
        store.setdefault(spec.store_item_id, []).extend(_rows(spec, 2))
    payloads = {k: json.dumps(v, ensure_ascii=False) for k, v in store.items()}
    return store, P.build_combined_store_projection(payloads, contract=_contract())


def _edit(projection: Any, key: str, value: Any) -> Any:
    values = dict(projection.values)
    values[key] = dataclasses.replace(values[key], value=value)
    return dataclasses.replace(projection, values=values)


def test_specs_follow_the_contract_and_the_hand_written_out_path() -> None:
    contract = _contract().canonical_payload
    contract_tables = [t["table_key"] for s in contract["sheets"] for t in s["tables"]]
    specs = P.managed_row_table_specs()
    assert [s.table_key for s in specs] == contract_tables
    assert {s.store_item_id for s in specs} == set(P.all_store_item_ids())
    for spec in specs:
        module, const = _HAND_WRITTEN[spec.table_key]
        mod = __import__(f"app.services.workpaper_sync.{module}", fromlist=[const])
        hand = {row[0]: row[4] for row in getattr(mod, const)}
        assert {row[0]: row[4] for row in spec.field_specs} == hand, spec.table_key


def test_geometry_order_drift_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """契约表与 instrumentation spec 按顺序一一对应；顺序或张数漂移就报错，不拿错的几何去合并。"""
    specs = P.instrumentation_specs()
    monkeypatch.setattr(P, "instrumentation_specs", lambda: tuple(reversed(specs)))
    with pytest.raises(P.EntrySelectionError, match="同序的 instrumentation spec"):
        P.managed_row_table_specs()
    monkeypatch.setattr(P, "instrumentation_specs", lambda: specs[:-1])
    with pytest.raises(P.EntrySelectionError, match="一一对应"):
        P.managed_row_table_specs()


def test_d210_is_not_managed() -> None:
    assert P._INCLUDE_D210_ECL_MIGRATION is False
    assert "D2-ecl-discount-rows" not in P.all_store_item_ids()
    assert all(s["sheet_key"] != "d210-managed" for s in _contract().canonical_payload["sheets"])


def test_edit_lands_in_its_own_item_and_keeps_row_meta() -> None:
    store, projection = _world()
    for spec in P.managed_row_table_specs():
        ck, path = next((r[0], r[4]) for r in reversed(managed_field_specs(spec)) if r[2] == "editable" and r[3] == "text")
        rid = f"{spec.table_key}-1"
        edited = _edit(projection, f"{spec.table_key}/{rid}/{ck}", "OO 里改过")
        merged = P.merge_projection_into_all_d2_inspection_stores(
            projection=edited, base_by_item=copy.deepcopy(store))
        rows = {r[spec.row_identity_key]: r for r in merged[spec.store_item_id][0]}
        assert resolve_json_path(rows[rid], path) == "OO 里改过", spec.table_key
        assert rows[rid]["_gt"] == {"vk": "k1"} and rows[rid]["hostOnly"] == 1
        assert rows[f"{spec.table_key}-2"] == next(r for r in store[spec.store_item_id] if r[spec.row_identity_key] == f"{spec.table_key}-2")
        for item, (others, applied, _v, _t) in merged.items():
            if item != spec.store_item_id:
                assert applied == 0 and others == store[item], f"{spec.table_key} 的改动串进了 {item}"


def _with_new_row(projection: Any, spec: Any, rid: str, values: dict[str, Any]) -> Any:
    contract = _contract()
    out = dict(projection.values)
    for ck, value in values.items():
        key = f"{spec.table_key}/{rid}/{ck}"
        field = contract.field_by_stable_key(f"{spec.table_key}/{{row_uuid}}/{ck}")
        out[key] = FieldValue(stable_key=key, value=value, value_type=field.value_type, mode=field.mode, row_key=rid)
    row_keys = dict(projection.row_keys)
    row_keys[spec.table_key] = (*row_keys.get(spec.table_key, ()), rid)
    return dataclasses.replace(projection, values=out, row_keys=row_keys)


@pytest.mark.parametrize("table_key, values, created", [
    ("related_party_rows", {"debtor_name": "新增关联方", "prior_balance": 12.5}, True),
    ("related_party_rows", {"prior_balance": 12.5}, False),
    ("vc_current_rows", {"voucher_no": "记-0099", "debit_amount": 5.0}, True),
    ("vc_post_rows", {"debit_amount": 5.0}, False),
])
def test_rows_added_in_oo(table_key: str, values: dict[str, Any], created: bool) -> None:
    store, projection = _world()
    spec = next(s for s in P.managed_row_table_specs() if s.table_key == table_key)
    rid = str(uuid.uuid4())
    merged = P.merge_projection_into_all_d2_inspection_stores(
        projection=_with_new_row(projection, spec, rid, values), base_by_item=copy.deepcopy(store))
    rows = {r[spec.row_identity_key]: r for r in merged[spec.store_item_id][0]}
    assert (rid in rows) is created
    if created:
        paths = {r[0]: r[4] for r in spec.field_specs}
        assert all(rows[rid][paths[ck]] == v for ck, v in values.items())


class _Res:
    def __init__(self, scalar: Any = None, rowcount: int = 0) -> None:
        self._scalar, self.rowcount = scalar, rowcount

    def scalar_one_or_none(self) -> Any:
        return self._scalar


class _Session:
    def __init__(self, store: dict[str, str]) -> None:
        self.store, self.writes = dict(store), []

    async def execute(self, stmt: Any, params: dict | None = None) -> _Res:
        sql, p = " ".join(str(stmt).split()), params or {}
        if sql.startswith("SELECT remark FROM checklist_responses"):
            return _Res(self.store.get(p["item"]))
        if sql.startswith("UPDATE checklist_responses") and p["item"] not in self.store:
            return _Res(rowcount=0)
        if sql.startswith(("UPDATE checklist_responses", "INSERT INTO checklist_responses")):
            self.store[p["item"]] = p["val"]
            self.writes.append(p["item"])
            return _Res(rowcount=1)
        raise AssertionError(f"store_mirror 发了没预期的语句：{sql[:120]}")

    async def commit(self) -> None:
        return None


def test_registry_plan_and_mirror_write_only_the_edited_items() -> None:
    plan = STORE_MERGE_REGISTRY["d2.inspection"]
    assert plan.provider_module == "pilot_d2_inspection" and plan.dual_store_fn
    assert callable(getattr(P, plan.merge_all_fn))
    store, projection = _world()
    edited = _edit(projection, "pledge_rows/pledge_rows-1/pledgee", "OO 改的质权人")
    edited = _edit(edited, "vc_post_rows/vc_post_rows-2/remark", "OO 改的备注")
    session = _Session({k: json.dumps(v, ensure_ascii=False) for k, v in store.items()})
    import asyncio

    asyncio.run(mirror_projection_into_store(session, adapter_id="d2.inspection", project_id=uuid.uuid4(),
                                             wp_id=uuid.uuid4(), merged_projection=edited, commit=False))
    assert sorted(session.writes) == ["D2-pledge-rows", "D2-vc-post-rows"]
    pledge = {r["rowId"]: r for r in json.loads(session.store["D2-pledge-rows"])}
    assert pledge["pledge_rows-1"]["pledgee"] == "OO 改的质权人" and pledge["pledge_rows-1"]["_gt"] == {"vk": "k1"}
