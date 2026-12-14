"""D1 公式中心多段 / 逐行当前值（spec d1-formula-center-value-and-binding-closure 任务 7.1，R4.1~R4.4、R12.1）。

- ``attach_values`` 三种形状：single 同现状、parts 段名与 null 段、rows 行数与键前缀；只用已有记录；
- ``build_entries`` 接上后 parts / rows 字段按 design Data Models 出现，single 不变；
- ``_read_wp_values``：一条前缀查询（domain='wp'、参数化 LIKE），读取失败 ⇒ 空映射 + warning。
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import d1_formula_values as fv

WP = "11111111-2222-3333-4444-555555555555"
META = fi.load_meta()
ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})


def _k(item: str, row: str, field: str) -> str:
    return f"wp:{WP}:{item}:{row}:{field}"


def _attach(meta_id: str, values: dict, instance_key: str | None = None, name: str = "") -> dict:
    return fv.attach_values({"row_name": name}, meta_id, WP, instance_key, values)


# ── single ──────────────────────────────────────────────────────────────────────


def test_single_attaches_value_and_key():
    key = _k("D1-pledge-rows", "_aggregate", "pledgeRatio")
    assert _attach("d1-12.pledge-ratio", {key: 0.6}) == {
        "row_name": "", "value_key": key, "current_value": 0.6, "value_unit": "ratio"}
    assert _attach("d1-12.pledge-ratio", {}) == {"row_name": ""}


def test_single_unit_passthrough_only_when_bound():
    """绑定登记了 unit 才带 value_unit；金额（未登记）不带。"""
    flag = _k("D1-entry-rows", "_aggregate", "isBalanced")
    warn = _k("D1-pledge-rows", "_aggregate", "isPledgeWarning")
    assert _attach("d1-5.balance-check", {flag: 1.0})["value_unit"] == "bool"
    assert _attach("d1-12.pledge-warning", {warn: 0.0})["value_unit"] == "bool"
    gross = _k("D1-adj-rows", "gross-bank", "current-unadj")
    assert "value_unit" not in _attach("d1-1.gross-from-d1-2", {gross: 5}, "bank")


def test_single_template_needs_real_instance_key():
    key = _k("D1-adj-rows", "gross-bank", "current-unadj")
    assert _attach("d1-1.gross-from-d1-2", {key: 5}, "bank")["current_value"] == 5
    assert "current_value" not in _attach("d1-1.gross-from-d1-2", {key: 5}, fv.UNCLASSIFIED_KEY)
    assert "current_value" not in _attach("d1-1.gross-from-d1-2", {key: 5}, None)


# ── parts ───────────────────────────────────────────────────────────────────────


def test_parts_label_from_name_and_null_segment():
    debit = _k("D1-entry-rows", "_aggregate", "debitTotal")
    credit = _k("D1-entry-rows", "_aggregate", "creditTotal")
    out = _attach("d1-5.debit-credit-total", {debit: 150000.0}, name="借方合计 / 贷方合计")
    assert out["current_values"] == [
        {"label": "借方合计", "value": 150000.0, "value_key": debit},
        {"label": "贷方合计", "value": None, "value_key": credit},
    ]
    assert "current_value" not in out and "value_key" not in out


def test_parts_label_override_and_none_recorded():
    rates = {f: _k("D1-sampling-vouching-rows", "_aggregate", f"{f}ExceptionRate")
             for f in ("existence", "accuracy", "appropriateness")}
    out = _attach("d1-13.exception-rate", {rates["accuracy"]: 0.1667}, name="例外占比")
    assert [(p["label"], p["value"], p["unit"]) for p in out["current_values"]] == [
        ("存在性", None, "ratio"), ("准确性", 0.1667, "ratio"), ("记录恰当性", None, "ratio")]
    assert "current_values" not in _attach("d1-13.exception-rate", {}, name="例外占比")


def test_parts_count_unit_on_count_segments_only():
    """笔数段带 unit=count（前端按整数显示），同条目的金额段不带 unit；D2-7 两个笔数同样登记 count。"""
    from app.services.formula_hub import formula_value_bindings as fvb

    checked = _k("D1-sampling-vouching-rows", "_aggregate", "checkedCount")
    amount = _k("D1-sampling-vouching-rows", "_aggregate", "checkedAmountTotal")
    out = _attach("d1-13.checked", {checked: 3.0, amount: 1200.5}, name="已核对笔数 / 已核对金额")
    assert [(p["value"], p.get("unit")) for p in out["current_values"]] == [(3.0, "count"), (1200.5, None)]
    diff_count = _k("D1-interest-rows", "_aggregate", "diffCount")
    parts = _attach("d1-9.totals", {diff_count: 2.0}, name="合计")["current_values"]
    assert {p["label"]: p.get("unit") for p in parts if p["value_key"] == diff_count} == {"有差异笔数": "count"}
    assert all("unit" not in p for p in parts if p["value_key"] != diff_count)
    d2 = {b.field: b.unit for b in fvb.bindings_for("D2", "d2-7.abnormal-rate")}
    assert d2 == {"abnormalCount": "count", "checkedCount": "count", "abnormalRate": None}


# ── rows ────────────────────────────────────────────────────────────────────────


def test_rows_count_distinct_rows_of_bound_fields():
    values = {
        _k("D1-ecl-individual-rows", "r1", "shouldProvision"): 1,
        _k("D1-ecl-individual-rows", "r1", "difference"): 2,       # 同行另一字段：不重复计数
        _k("D1-ecl-portfolio-rows", "p1", "shouldProvision"): 3,
        _k("D1-ecl-portfolio-rows", "p2", "otherField"): 4,         # 未绑定字段：不计
        _k("D1-ecl-portfolio-rows", "_aggregate", "shouldProvision"): 5,  # 聚合行：不计
        f"wp:{uuid.uuid4()}:D1-ecl-portfolio-rows:p9:shouldProvision": 6,  # 别的底稿：不计
    }
    out = _attach("d1-15.should-provision", values)
    assert out["value_summary"] == {
        "count": 2,
        "value_key_prefixes": [f"wp:{WP}:D1-ecl-individual-rows:", f"wp:{WP}:D1-ecl-portfolio-rows:"],
    }
    assert "current_value" not in out and "value_key" not in out


def test_rows_zero_count_omits_summary():
    assert "value_summary" not in _attach("d1-9.discount-days", {_k("D1-interest-rows", "i1", "difference"): 1})
    assert _attach("d1-9.discount-days", {}) == {"row_name": ""}


def test_unbound_meta_untouched():
    # 任务 8.2 起 d1-2.current-unadjusted 已绑定（A 类），未绑定示例改用 Realtime_Registry 里的 D1-3 条目
    from app.services.formula_hub.d1_value_bindings import REALTIME

    assert "d1-3.current-unadjusted" in REALTIME
    assert _attach("d1-3.current-unadjusted", {_k("D1-cust-rows", "x", "row"): 1}) == {"row_name": ""}


# ── build_entries 接线 ─────────────────────────────────────────────────────────


def test_build_entries_attaches_parts_and_rows():
    values = {
        _k("D1-pledge-rows", "_aggregate", "noteAmountTotal"): 2000000.0,
        _k("D1-memo-rows", "m1", "beginningBalance"): 10.0,
        _k("D1-memo-rows", "m2", "beginningBalance"): 0,
        _k("D1-pledge-rows", "_aggregate", "pledgeRatio"): 0.6,
    }
    snap = fi.InstanceSnapshot(wp_id=WP, sheets=ALL_SHEETS, values=values, **fi.note_type_facts({}))
    out = {e["id"]: e for e in fi.build_entries(META, snap, sheet_codes_of=lambda t: [t])}
    totals = out["D1:D1-12:d1-12.totals"]
    assert [p["label"] for p in totals["current_values"]] == ["票据金额合计", "质押金额合计"]
    assert [p["value"] for p in totals["current_values"]] == [2000000.0, None]
    assert out["D1:D1-7:d1-7.opening-balance"]["value_summary"]["count"] == 2
    assert out["D1:D1-12:d1-12.pledge-ratio"]["current_value"] == 0.6
    assert out["D1:D1-12:d1-12.pledge-ratio"]["value_unit"] == "ratio"
    assert all("unit" not in p for p in totals["current_values"])  # 金额段不带 unit
    with_new = {i for i, e in out.items() if "current_values" in e or "value_summary" in e}
    assert with_new == {"D1:D1-12:d1-12.totals", "D1:D1-7:d1-7.opening-balance"}


# ── 读库 ────────────────────────────────────────────────────────────────────────


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _Db:
    def __init__(self, rows=(), fail=False):
        self.rows, self.fail, self.statements = list(rows), fail, []

    @asynccontextmanager
    async def begin_nested(self):
        yield

    async def execute(self, stmt):
        self.statements.append(stmt)
        if self.fail:
            raise RuntimeError("连接中断")
        return _Rows(self.rows)


def test_read_wp_values_single_prefix_query():
    from sqlalchemy.dialects import postgresql

    db = _Db([(_k("D1-memo-rows", "m1", "beginningBalance"), 10)])
    pid = uuid.uuid4()
    out = asyncio.run(fi._read_wp_values(db, pid, 2025, WP))
    assert out == {_k("D1-memo-rows", "m1", "beginningBalance"): 10}
    assert len(db.statements) == 1
    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "formula_value_provenance.value_key LIKE" in sql and "domain" in sql
    assert f"wp:{WP}:" in compiled.params.values() and "wp" in compiled.params.values()
    assert f"wp:{WP}:" not in sql  # 参数化，不拼进 SQL 文本


def test_read_wp_values_failure_returns_empty_with_warning(caplog):
    with caplog.at_level(logging.WARNING, logger=fi.__name__):
        assert asyncio.run(fi._read_wp_values(_Db(fail=True), uuid.uuid4(), 2025, WP)) == {}
    assert "值来源读取失败" in caplog.text
    assert asyncio.run(fi._read_wp_values(_Db(), uuid.uuid4(), None, WP)) == {}
