"""B60-1 工时表 HTML→OO 方向的判据（spec workpaper-sync-phase1-bidirectional-acceptance 任务 11）。

此前 B60 取数模块只有回方向（`merge_projection_into_store_rows`），没有 `build_store_projection`：
首版发布报 `provider_capability_missing`，前端切在线编辑前读的 store 投影端点报
`entry_not_store_backed`。本文件用真实契约钉住新函数的形态，并与回方向首尾相接验一遍。
"""
from __future__ import annotations

import json

import pytest

from app.services.workpaper_sync import pilot_b60_store_merge as M
from app.services.workpaper_sync import pilot_simple_checklist as P
from app.services.workpaper_sync import projection_first_publication as F2
from app.services.workpaper_sync.contracts import load_contract

CONTRACT = load_contract(P.PILOT_ADAPTER_ID)
ROWS = P.ROWS_TABLE_KEY
COLUMNS = [spec[0] for spec in P.MANAGED_FIELD_SPECS]
EDITABLE = [spec[0] for spec in P.MANAGED_FIELD_SPECS if spec[2] == "editable"]

ROW_A = {"rowUuid": "u-a", "grade": "合伙人", "member_name": "张三", "budget_execution_hours": "10",
         "budget_review_hours": 2, "hourly_rate": "800", "actual_execution_hours": "",
         "actual_review_hours": None, "variance_note": "备注"}
ROW_B = {"rowUuid": "u-b", "grade": "经理", "member_name": "李四"}


def test_provider_exports_the_projection_and_empty_payload() -> None:
    assert P.build_store_projection is M.build_store_projection
    assert P.EMPTY_STORE_PAYLOAD == "[]"
    assert P.build_pilot_matcher().wp_codes == frozenset({"B60-1"})


def test_empty_payload_projects_to_no_values() -> None:
    proj = P.build_store_projection(P.EMPTY_STORE_PAYLOAD, contract=CONTRACT)
    assert dict(proj.values) == {}
    assert dict(proj.row_keys) == {ROWS: ()}
    assert proj.contract_id == CONTRACT.contract_id


def test_rows_project_every_managed_column_with_contract_types() -> None:
    proj = P.build_store_projection(json.dumps([ROW_A, ROW_B], ensure_ascii=False), contract=CONTRACT)
    assert dict(proj.row_keys) == {ROWS: ("u-a", "u-b")}
    assert len(proj.values) == 2 * len(COLUMNS)
    for column in COLUMNS:
        fv = proj.values[f"{ROWS}/u-a/{column}"]
        spec = CONTRACT.field_by_stable_key(f"{ROWS}/{{row_uuid}}/{column}")
        assert (fv.row_key, fv.value_type, fv.mode) == ("u-a", spec.value_type, spec.mode)
    assert proj.values[f"{ROWS}/u-a/member_name"].value == "张三"
    assert proj.values[f"{ROWS}/u-a/budget_review_hours"].value == 2
    assert proj.values[f"{ROWS}/u-a/actual_execution_hours"].value is None  # 面板清空的格
    assert proj.values[f"{ROWS}/u-a/budget_cost"].mode.value == "formula"
    assert proj.values[f"{ROWS}/u-b/hourly_rate"].value is None


@pytest.mark.parametrize("payload", [
    "{}",
    json.dumps([{"member_name": "无身份"}], ensure_ascii=False),
    json.dumps([{"rowUuid": "  ", "member_name": "空身份"}], ensure_ascii=False),
    json.dumps([ROW_B, dict(ROW_B)], ensure_ascii=False),
    json.dumps(["不是对象"], ensure_ascii=False),
])
def test_bad_payload_fails_closed(payload: str) -> None:
    with pytest.raises(M.StorePayloadError):
        P.build_store_projection(payload, contract=CONTRACT)


def test_projection_merges_back_into_the_same_rows() -> None:
    """HTML→OO 的投影原样喂回 OO→HTML 合并：非空 editable 字段全部回来，公式列不进 store。"""
    proj = P.build_store_projection([ROW_A, ROW_B], contract=CONTRACT)
    rows, applied, _visited, touched = P.merge_projection_into_store_rows(projection=proj, base_rows=[])
    expected = [
        {k: v for k, v in row.items() if k == "rowUuid" or (k in EDITABLE and v not in ("", None))}
        for row in (ROW_A, ROW_B)
    ]
    assert rows == expected
    assert applied == sum(len(r) - 1 for r in expected)
    assert touched == {"u-a", "u-b"}
    assert all("budget_cost" not in r for r in rows)


def test_b60_contract_file_is_lf_canonical() -> None:
    """契约生成器在 Windows 上曾写出 CRLF（write_text 未指定 newline）；平台守卫在 b22a 上已红，这里单钉 B60。"""
    raw = P.contract_file_path().read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"\n")
    payload = json.loads(raw.decode("utf-8"))
    assert raw == (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def test_first_publication_dispatch_uses_it() -> None:
    proj = F2._store_projection_for_provider(provider=P, store_payload="[]", contract=CONTRACT)
    assert dict(proj.row_keys) == {ROWS: ()}
