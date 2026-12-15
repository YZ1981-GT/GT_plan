"""D1 公式元数据 B 类值 · 前后端对拍（spec formula-center-generalization-and-coverage 任务 8.3，R8.3 / C9）。

夹具 ``fixtures/formula_meta_value_parity_d1.json`` 由前端 vitest ``generateFormulaMetaParityFixture.spec.ts`` 挂载页面真
composable 生成：每个 B 类值来源键 → 页面显示的数。本文件用同一输入走后端保存链路的口径（先 ``linkage_d1`` 把明细同步进
审定表行，再跑 B 类写入方），断言：

1. 写入方产出的键集合 == 夹具键集合（不多记、不漏记）；
2. 每个值 == ``round(页面值, digits)``（金额 2 位、比率 4 位，精确相等）；同一个键由页面两个函数给出时两条都要相等；
3. 夹具里带元数据 id 的条目，键都落在该 id 的值绑定上，比率单位与 ``Binding.unit`` 一致；36 个 B 类 id 全覆盖；
4. 附注用例的 ``D1-disc-*`` 输入仍等于公式推送构建函数的产出（页面读的就是推送写的行）。
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import pytest

from app.services.formula_hub import checklist_value_sources as cvs  # 先主模块再伴生模块（循环导入顺序）
from app.services.formula_hub import checklist_d1_totals  # noqa: I001
from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import d1_note_value_sources as nvs
from app.services.formula_hub import d1_value_bindings as vb
from app.services.formula_hub import d1_value_sources as vs
from app.services.formula_hub import linkage_d1
from app.services.formula_hub.formula_value_bindings import row_matches

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "formula_meta_value_parity_d1.json"
CASES = json.loads(FIXTURE.read_text("utf-8"))["cases"]
WP = uuid.UUID("00000000-0000-0000-0000-0000000083d1")

#: C9 的 B 类元数据 id（任务 8.2 登记进 BINDINGS 的 23 个 + 2026-12-15 补的 13 个）
B_META_IDS = frozenset({
    "d1-1.net-value", "d1-1.section-subtotal", "d1-1.change-amount",
    "d1-2.prior-audited", "d1-2.current-audited", "d1-2.total",
    "d1-4.prior-audited", "d1-4.current-audited", "d1-4.subtotal", "d1-4.note-type-subtotal", "d1-4.net-provision",
    "d1-8.section-totals", "d1-8.discount-not-derecognized", "d1-8.endorsed-transfer-total",
    "d1-9.totals", "d1-10.book-balance", "d1-13.checked", "d1-15.total", "d1-16.totals",
    "note.category-summary", "note.class-derived-columns", "note.movement-ending", "note.subtotals",
    # 2026-12-15：原登记「只在页面算」、补了后端写入方的 13 个（写入方 customer_records / checklist_d1_details /
    # soe_portfolio_records 与 change-rate，页面值由同一夹具生成器挂真 composable 取得）
    "d1-1.change-rate", "d1-3.prior-audited", "d1-3.closing-balance", "d1-3.current-unadjusted", "d1-3.current-audited",
    "d1-3.subtotal", "d1-10.count-total", "d1-11.closing-balance", "d1-11.book-value", "d1-11.total",
    "d1-13.inspection-ratios", "d1-15.pull-from-d1-4", "note.soe-portfolio-subtotals",
})
_D1_13_CHECKED = ("checkedCount", "checkedAmountTotal")


def _responses(case: dict) -> dict:
    remarks = {**case["responses"], **(case.get("extracted") or {})}
    return {k: {"remark": v, "conclusion": None} for k, v in remarks.items() if v is not None}


def _final(case: dict) -> dict:
    """保存链路的口径：``linkage_d1`` 先把明细同步进 D1-adj-rows（页面挂载 D1-1 时同一同步），再记来源。"""
    responses = _responses(case)
    raw = linkage_d1.sync_derived_into_rows(responses)
    if raw is not None:
        responses[linkage_d1.ADJ_ROWS_KEY] = {"remark": raw, "conclusion": None}
    return responses


def backend_values(case: dict) -> dict[str, float]:
    """B 类写入方的全部产出（``wp:{wp}:`` 之后的部分 → 值）；同一批里键不重复。"""
    final = _final(case)
    records = (vs.summary_records(WP, final) + vs.detail_total_records(WP, final) + vs.customer_records(WP, final)
               + checklist_d1_totals.d1_total_records(WP, final)
               + [r for r in cvs.records(WP, final, "D1") if r[0].rsplit(":", 1)[-1] in _D1_13_CHECKED]
               + (nvs.records(WP, final, case["variant"]) if case["variant"] else []))
    keys = [r[0] for r in records]
    assert len(keys) == len(set(keys)), "同一批记录里键重复"
    return {r[0].split(":", 2)[2]: r[1] for r in records}


def _binding_hit(meta_id: str, key: str):
    item, row, field = key.split(":")
    for b in vb.bindings_for(meta_id):
        if b.item != item or b.field != field:
            continue
        if b.row == row or row_matches(b.row, row):
            return b
        if "{k}" in b.row and re.fullmatch(re.escape(b.row).replace(r"\{k\}", "[^:]+"), row) and row != "_aggregate":
            return b
    return None


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_backend_values_equal_page_values(case):
    got = backend_values(case)
    expected = case["expected"]
    assert set(got) == {e["key"] for e in expected}
    wrong = [(e["key"], e["meta"], got[e["key"]], round(e["value"], e["digits"])) for e in expected
             if got[e["key"]] != round(e["value"], e["digits"])]
    assert wrong == []


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fixture_entries_sit_on_registered_bindings(case):
    problems = []
    for e in case["expected"]:
        if e["meta"] is None:
            continue
        b = _binding_hit(e["meta"], e["key"])
        if b is None:
            problems.append((e["meta"], e["key"], "没有对应的值绑定"))
        elif (b.unit == "ratio") != (e["digits"] == 4):
            problems.append((e["meta"], e["key"], f"单位 {b.unit} 与小数位 {e['digits']} 不符"))
    assert problems == []


def test_fixture_covers_every_b_meta_id():
    metas = {e["meta"] for c in CASES for e in c["expected"] if e["meta"]}
    assert metas == B_META_IDS
    assert all(vb.bindings_for(m) for m in B_META_IDS)
    assert not B_META_IDS & set(vb.REALTIME)


@pytest.mark.parametrize("case", [c for c in CASES if c["variant"]], ids=lambda c: c["name"])
def test_note_inputs_are_what_push_writes(case):
    """页面读的 ``D1-disc-*`` 行 == 公式推送构建函数对同一源数据的产出（否则对拍的输入不是真实链路）。"""
    final = _final(case)
    for table in dx.TABLES:
        key = dx.disc_key(case["variant"], table)
        assert case["extracted"].get(key) == dx.disclosure_value(table, final, case["variant"])[0], key
