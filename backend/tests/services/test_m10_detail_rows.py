"""M10-2 明细单一存储形态（spec ``writer-bulk-m10-review-followups`` R4 / 任务 12~13）。

- 还原规则与前端 ``restoreM10DetailRows`` 对同一份样例断言（``tests/fixtures/m10_detail_rows_cases.json``）；
- 落库键清单与前端 ``M10_DETAIL_STORED_FIELDS`` 逐项相同；
- 导入整体替换明细、只写页面形态、清空被替换的旧条目；导出 → 再导入 行与数值不变。
"""

from __future__ import annotations

import io
import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from openpyxl import Workbook

from app.services import m10_other_equity_instruments_service as service
from app.services.m10_detail_rows import STORED_FIELDS, restore_rows

_ROOT = Path(__file__).resolve().parents[3]
_CASES = json.loads(
    (_ROOT / "backend" / "tests" / "fixtures" / "m10_detail_rows_cases.json").read_text(encoding="utf-8")
)
_FRONTEND = (
    _ROOT / "audit-platform" / "frontend" / "src" / "components" / "workpaper" / "composables" / "useM10Detail.ts"
)


def test_stored_fields_match_frontend_and_fixture() -> None:
    source = _FRONTEND.read_text(encoding="utf-8")
    match = re.search(r"export const M10_DETAIL_STORED_FIELDS = \[(.*?)\]", source, re.S)
    assert match, "useM10Detail.ts 里找不到 M10_DETAIL_STORED_FIELDS"
    frontend = tuple(re.findall(r"'([A-Za-z]+)'", match.group(1)))
    assert frontend == STORED_FIELDS
    assert tuple(_CASES["stored_fields"]) == STORED_FIELDS


@pytest.mark.parametrize("case", _CASES["cases"], ids=lambda case: case["name"])
def test_restore_rows_matches_shared_cases(case: dict[str, Any]) -> None:
    rows, present = restore_rows([tuple(item) for item in case["items"]])
    assert rows == case["expected_rows"]
    assert present == case["expected_present"]
    assert all(list(row) == list(STORED_FIELDS) for row in rows)


# ─── 服务层：导入导出 ─────────────────────────────────────────────────────────


class _Scope:
    def __init__(self) -> None:
        self.upserts: list[tuple[str, dict[str, Any]]] = []

    async def upsert(self, item_id: str, **fields: Any) -> None:
        self.upserts.append((item_id, fields))


class _Factory:
    def __init__(self, scope: _Scope) -> None:
        self.scope = scope
        self.calls = 0

    async def for_workpaper(self, _db: Any, _wp_id: Any, **_kwargs: Any) -> _Scope:
        self.calls += 1
        return self.scope


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def fetchall(self) -> list[Any]:
        return self._rows


class _Db:
    """只回答 M10-2 明细查询；其余 SQL 一律报错，防止服务读到别的数据。"""

    def __init__(self, items: list[tuple[str, Any, Any]]) -> None:
        self.items = items
        self.sql: list[str] = []

    async def execute(self, statement: Any, _params: Any = None) -> _Result:
        text = str(statement)
        self.sql.append(text)
        assert "LIKE 'M10-2-row-%'" in text, text
        return _Result([
            SimpleNamespace(item_id=item_id, remark=remark, conclusion=conclusion)
            for item_id, remark, conclusion in self.items
        ])


def _install(monkeypatch: pytest.MonkeyPatch) -> _Scope:
    scope = _Scope()
    monkeypatch.setattr(service, "ChecklistResponseWriter", _Factory(scope))
    return scope


def _page(position: int, **fields: Any) -> tuple[str, str, None]:
    return (f"M10-2-row-{position}-data", json.dumps(fields, ensure_ascii=False), None)


def _xlsx(rows: list[list[Any]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "M10-2"
    sheet.append(service._M10_2_HEADERS)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _written_rows(scope: _Scope) -> dict[str, dict[str, Any]]:
    return {
        item_id: json.loads(fields["remark"])
        for item_id, fields in scope.upserts
        if fields.get("remark")
    }


_EXISTING = [
    # 页面保存的行总带 unadjustedEnd（页面不可编辑，恒为 0）
    _page(1, key="ka", instrumentName="甲永续债", beginning=100, grossIssuance=50, issuanceCost=2,
          redemption=10, conversion=5, unadjustedEnd=0, ajeAmount=3, isDeferrable=True,
          distributionRemark="甲分派"),
    _page(2, key="kb", instrumentType="preferredStock", instrumentName="乙优先股", beginning=30,
          unadjustedEnd=31, interestPaid=4, conversionPrice=1.5),
    _page(3, key="kc", instrumentName="丙永续债", beginning=7),
    ("M10-2-row-0001", None, json.dumps({"instrument_name": "旧导入行", "period_begin": 9}, ensure_ascii=False)),
]


@pytest.mark.asyncio
async def test_import_replaces_rows_writes_page_form_and_blanks_replaced_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope = _install(monkeypatch)
    content = _xlsx([
        [1, "乙优先股", "", "2025-02-01", "", 0, 0, 35, 0, 0, 0, 31, "金融负债", "改过的乙"],
        [2, "丁新工具", "转股特征工具", datetime(2025, 3, 4), "2030-12-31", 500, "3.5%", 0, 500, 0, 0, 500, "权益工具", ""],
        [None] * 14,
        [4, "", "永续债", None, None, None, None, None, None, None, None, None, None, None],
    ])

    result = await service.import_data("wp", content, _Db(list(_EXISTING)), sheet="M10-2")

    assert result["imported_count"] == 2
    assert result["warnings"] == ["第5行: 工具名称为空，已跳过"]
    written = _written_rows(scope)
    assert list(written) == ["M10-2-row-1-data", "M10-2-row-2-data"]
    assert all(list(row) == list(STORED_FIELDS) for row in written.values())
    # 页面形态只写 remark，conclusion 显式清空
    assert all(set(fields) == {"remark", "conclusion"} and fields["conclusion"] is None for _, fields in scope.upserts)

    second = written["M10-2-row-1-data"]
    assert second["key"] == "kb"                        # 同名配对，沿用页面行身份
    assert second["instrumentType"] == "preferredStock"  # 类型列为空 ⇒ 保留原类型
    assert second["beginning"] == 35 and second["remark"] == "改过的乙"
    assert second["interestPaid"] == 4 and second["conversionPrice"] == 1.5  # 页面专有字段沿用
    assert second["unadjustedEnd"] == 31 and second["classification"] == "liability"

    new = written["M10-2-row-2-data"]
    assert re.fullmatch(r"m10-imp-[0-9a-f]{12}", new["key"])
    assert new["instrumentType"] == "convertible" and new["isConvertible"] is True
    assert new["issueDate"] == "2025-03-04" and new["maturityDate"] == "2030-12-31"
    assert new["couponRate"] == 3.5 and new["grossIssuance"] == 500 and new["unadjustedEnd"] == 500

    blanked = [item_id for item_id, fields in scope.upserts if fields == {"remark": None, "conclusion": None}]
    assert blanked == ["M10-2-row-3-data", "M10-2-row-0001"]


@pytest.mark.asyncio
async def test_import_without_detail_rows_leaves_existing_rows_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope = _install(monkeypatch)
    content = _xlsx([[1, "", "永续债", None, None, 1, None, None, None, None, None, None, None, None]])

    result = await service.import_data("wp", content, _Db(list(_EXISTING)), sheet="M10-2")

    assert result["imported_count"] == 0
    assert result["warnings"] == ["第2行: 工具名称为空，已跳过", "文件里没有可导入的明细行，已有明细未改动"]
    assert scope.upserts == []


@pytest.mark.asyncio
async def test_export_then_import_keeps_rows_and_values(monkeypatch: pytest.MonkeyPatch) -> None:
    scope = _install(monkeypatch)
    items = _EXISTING[:3] + [_page(10, key="kj", instrumentName="第十行", beginning=1)]
    expected, _present = restore_rows(items)

    exported = await service.export_data("wp", _Db(items), sheet="M10-2")
    result = await service.import_data("wp", exported.getvalue(), _Db(items), sheet="M10-2")

    assert result == {"imported_count": 4, "warnings": []}
    written = _written_rows(scope)
    assert list(written) == [f"M10-2-row-{n}-data" for n in (1, 2, 3, 4)]
    assert list(written.values()) == expected
    # 原第 10 行写回第 4 行后，原条目被清空，不会刷新后重复出现
    assert [item_id for item_id, fields in scope.upserts if fields["remark"] is None] == ["M10-2-row-10-data"]


@pytest.mark.asyncio
async def test_export_uses_restored_rows_labels_and_end_balance(monkeypatch: pytest.MonkeyPatch) -> None:
    from openpyxl import load_workbook

    _install(monkeypatch)
    items = [_EXISTING[3], _EXISTING[1], _EXISTING[2], _EXISTING[0]]  # 旧导入行 + 页面第 1~3 行
    exported = await service.export_data("wp", _Db(items), sheet="M10-2")
    sheet = load_workbook(exported, data_only=True)["M10-2"]
    values = list(sheet.iter_rows(min_row=2, values_only=True))

    # 旧导入行占第 1 行，但页面第 1 行覆盖它
    assert [row[:3] for row in values] == [(1, "甲永续债", "永续债"), (2, "乙优先股", "优先股"), (3, "丙永续债", "永续债")]
    assert values[0][9] == 15 and values[0][11] == 133  # 赎回+转换；未审期末 0 ⇒ 导出现算期末 100+48−15
    assert values[1][11] == 31                           # 未审期末非 0 ⇒ 导出未审期末

    legacy_only = await service.export_data("wp", _Db([_EXISTING[3]]), sheet="M10-2")
    legacy_row = next(load_workbook(legacy_only, data_only=True)["M10-2"].iter_rows(min_row=2, values_only=True))
    assert legacy_row[:3] == (1, "旧导入行", "永续债") and legacy_row[7] == 9 and legacy_row[11] == 9


@pytest.mark.asyncio
async def test_import_reduction_split_and_end_balance_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    scope = _install(monkeypatch)
    # 甲：赎回 10 + 转换 5；未审期末 0 ⇒ 导出期末 = 100 + 48 − 15 = 133
    content = _xlsx([
        [1, "甲永续债", "永续债", "", "", 0, 0, 100, 50, 15, 0, 133, "", ""],
        [2, "甲永续债", "永续债", "", "", 0, 0, 100, 50, 3, 0, 999, "", ""],
    ])
    existing = [_EXISTING[0], _page(2, key="ka2", instrumentName="甲永续债", beginning=100, grossIssuance=50,
                                     issuanceCost=2, redemption=10, conversion=5, unadjustedEnd=0)]

    result = await service.import_data("wp", content, _Db(existing), sheet="M10-2")

    written = _written_rows(scope)
    same = written["M10-2-row-1-data"]
    assert (same["redemption"], same["conversion"], same["unadjustedEnd"]) == (10, 5, 0)  # 与导出值相同 ⇒ 原样保留
    changed = written["M10-2-row-2-data"]
    assert (changed["redemption"], changed["conversion"]) == (0, 3)  # 合计改小 ⇒ 转换尽量保留
    assert changed["unadjustedEnd"] == 999                            # 期末改了 ⇒ 记为未审期末
    assert result["warnings"] == ["第3行「甲永续债」：本期赎回/转换改为 3.00，转换保留 3.00、其余记为赎回，请在页面核对"]
