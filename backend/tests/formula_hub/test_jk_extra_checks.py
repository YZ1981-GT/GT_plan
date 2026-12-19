"""J/K 循环 extra_checks 守卫测试（spec jk-cycle-formula-second-tier-closure 波次 3，2026-12-18）。

覆盖 ``jk_extra_checks.py`` 的五条勾稽：每条测 一致 / 不一致 / 缺数据不产出 三条路径 + 口径边界
（0.01 严格小于、fs-reconcile 的 fsTotal≤0 不产出、legacy flat 账龄行跳过、section 行剔除、
两段 AND 语义）；另钉 CHECK_BINDINGS 与 CHECK_* 常量一致、check_producer 登记可解析、
K1Binding.entry_checks 引擎级分派（补 wp_code、warn=False）、双变异抽查打红。

口径唯一来源 ``tmp_jk_formula_review/CHECKS.md``（波次 1.3 + 实施前复核修正表）：
j1.tb_triangle / k1.tb_triangle 退役（三角不成立 / end 键无写入方）、k19 两段退役（K1-3 侧死键）。
"""
from __future__ import annotations

import json

from app.services.formula_hub import jk_extra_checks as x
from app.services.formula_hub.j1_value_bindings import SUBJECT_BINDINGS as J1_BINDINGS
from app.services.formula_hub.k1_value_bindings import SUBJECT_BINDINGS as K1_BINDINGS


def _hit(checks: list[dict], check_id: str) -> dict:
    hits = [c for c in checks if c["check_id"] == check_id]
    assert len(hits) == 1, f"{check_id} 产出 {len(hits)} 条"
    return hits[0]


def _none(checks: list[dict], check_id: str) -> None:
    assert not [c for c in checks if c["check_id"] == check_id], f"{check_id} 不该产出"


def _tb_row(code: str, ending: float, resolved: bool = True):
    return {"key": f"K1-note-{code}", "is_total": False, "is_memo": False,
            "ending": ending, "ending_resolved": resolved}


def _rows_json(*rows) -> str:
    return json.dumps(list(rows), ensure_ascii=False)


# ── j1.allocation_closure ────────────────────────────────────────────────────


def _alloc_row(label="工资", prod=100.0, admin=50.0, accrual=150.0, is_section=False, **kw):
    row = {"id": f"alloc-{label}", "label": label, "indent": 0, "isSection": is_section,
           "productionCost": prod, "manufacturing": kw.get("mfg", 0.0),
           "adminExpense": admin, "sellingExpense": kw.get("sell", 0.0),
           "otherExpense": 0.0, "actualAccrual": accrual}
    return row


def test_j1_allocation_closure_ok():
    entries = {"J1-7-alloc-rows": _rows_json(_alloc_row(), _alloc_row("福利", prod=30.0, admin=0.0, accrual=30.0))}
    hit = _hit(x.j1_subject_checks(entries), x.CHECK_J1_ALLOCATION_CLOSURE)
    assert hit["ok"] is True and hit["warn"] is False


def test_j1_allocation_closure_mismatch():
    entries = {"J1-7-alloc-rows": _rows_json(_alloc_row(accrual=200.0))}
    hit = _hit(x.j1_subject_checks(entries), x.CHECK_J1_ALLOCATION_CLOSURE)
    assert hit["ok"] is False and hit["diff"] == 50.0


def test_j1_allocation_closure_section_rows_skipped():
    """section 标题行不参与闭合核对。"""
    entries = {"J1-7-alloc-rows": _rows_json(
        _alloc_row("(1)短期薪酬", is_section=True, accrual=99999.0), _alloc_row(accrual=150.0))}
    hit = _hit(x.j1_subject_checks(entries), x.CHECK_J1_ALLOCATION_CLOSURE)
    assert hit["ok"] is True


def test_j1_allocation_closure_missing_skipped():
    _none(x.j1_subject_checks({}), x.CHECK_J1_ALLOCATION_CLOSURE)
    _none(x.j1_subject_checks({"J1-7-alloc-rows": "{bad"}), x.CHECK_J1_ALLOCATION_CLOSURE)
    _none(x.j1_subject_checks({"J1-7-alloc-rows": _rows_json(
        _alloc_row(is_section=True))}), x.CHECK_J1_ALLOCATION_CLOSURE)  # 全 section 行


def test_j1_allocation_closure_tolerance_boundary():
    """|diff| < 0.01 严格小于：差 0.05 不通过、差 0.004 通过（边界钉死；不用 0.005——
    双精度下 0.005 可能落在容差内，D4 先例）。"""
    entries = {"J1-7-alloc-rows": _rows_json(_alloc_row(accrual=150.05))}
    hit = _hit(x.j1_subject_checks(entries), x.CHECK_J1_ALLOCATION_CLOSURE)
    assert hit["ok"] is False
    entries2 = {"J1-7-alloc-rows": _rows_json(_alloc_row(accrual=150.004))}
    hit2 = _hit(x.j1_subject_checks(entries2), x.CHECK_J1_ALLOCATION_CLOSURE)
    assert hit2["ok"] is True


# ── k1.tb_reconciliation ─────────────────────────────────────────────────────


def _k1_entries(receivable=None, baddebt=None, net=None, fs=None):
    out: dict = {}
    if receivable is not None:
        out["K1-1-audited-receivable"] = str(receivable)
    if baddebt is not None:
        out["K1-1-audited-baddebt"] = str(baddebt)
    if net is not None:
        out["K1-1-audited-net"] = str(net)
    if fs is not None:
        out["K1-1-fs-other-total"] = str(fs)
    return out


_K1_TB = [_tb_row("1221", 1000.0), _tb_row("1231-03", 50.0)]


def test_k1_tb_reconciliation_ok():
    entries = _k1_entries(receivable=1000.0, baddebt=50.0)
    hit = _hit(x.k1_subject_checks(entries, _K1_TB), x.CHECK_K1_TB_RECONCILIATION)
    assert hit["ok"] is True and hit["warn"] is False


def test_k1_tb_reconciliation_two_segment_and():
    """两段 AND：原值一致但坏账不一致 ⇒ 不通过（isBalanced 同语义）。"""
    entries = _k1_entries(receivable=1000.0, baddebt=60.0)
    hit = _hit(x.k1_subject_checks(entries, _K1_TB), x.CHECK_K1_TB_RECONCILIATION)
    assert hit["ok"] is False and hit["diff"] == 10.0


def test_k1_tb_reconciliation_missing_skipped():
    _none(x.k1_subject_checks(_k1_entries(receivable=1000.0, baddebt=50.0), None), x.CHECK_K1_TB_RECONCILIATION)
    _none(x.k1_subject_checks({}, _K1_TB), x.CHECK_K1_TB_RECONCILIATION)
    partial = [_tb_row("1221", 1000.0)]  # 1231-03 缺
    _none(x.k1_subject_checks(_k1_entries(receivable=1000.0, baddebt=50.0), partial),
          x.CHECK_K1_TB_RECONCILIATION)
    unresolved = [_tb_row("1221", 1000.0, resolved=False), _tb_row("1231-03", 50.0)]
    _none(x.k1_subject_checks(_k1_entries(receivable=1000.0, baddebt=50.0), unresolved),
          x.CHECK_K1_TB_RECONCILIATION)


# ── k1.aging_check ───────────────────────────────────────────────────────────


def _detail_row(counterparty="甲公司", aging=None, end=100.0, **kw):
    return {"id": f"row-{counterparty}", "counterparty": counterparty, "endBalance": end,
            "agingAudited": aging if aging is not None else {"within1": 60.0, "y1to2": 40.0}, **kw}


def test_k1_aging_ok():
    entries = {"K1-2-detail-rows": _rows_json(_detail_row())}
    hit = _hit(x.k1_subject_checks(entries), x.CHECK_K1_AGING_CHECK)
    assert hit["ok"] is True and hit["warn"] is False


def test_k1_aging_mismatch():
    entries = {"K1-2-detail-rows": _rows_json(_detail_row(end=80.0))}
    hit = _hit(x.k1_subject_checks(entries), x.CHECK_K1_AGING_CHECK)
    assert hit["ok"] is False and hit["diff"] == 20.0


def test_k1_aging_dynamic_segments():
    """账龄段 key 随项目配置动态（三年段 over3）——对对象值求和，不钉死段名。"""
    entries = {"K1-2-detail-rows": _rows_json(
        _detail_row(aging={"within1": 50.0, "y1to2": 30.0, "over3": 20.0}, end=100.0))}
    hit = _hit(x.k1_subject_checks(entries), x.CHECK_K1_AGING_CHECK)
    assert hit["ok"] is True


def test_k1_aging_legacy_flat_rows_skipped():
    """legacy flat 行（aging1y 等、无 agingAudited 对象）跳过；全部 legacy ⇒ 不产出。"""
    legacy = {"id": "r1", "counterparty": "旧行", "endBalance": 100.0, "aging1y": 100.0}
    entries = {"K1-2-detail-rows": _rows_json(legacy)}
    _none(x.k1_subject_checks(entries), x.CHECK_K1_AGING_CHECK)
    mixed = {"K1-2-detail-rows": _rows_json(legacy, _detail_row())}
    hit = _hit(x.k1_subject_checks(mixed), x.CHECK_K1_AGING_CHECK)
    assert hit["ok"] is True  # 只核非 legacy 行


def test_k1_aging_missing_skipped():
    _none(x.k1_subject_checks({}), x.CHECK_K1_AGING_CHECK)
    _none(x.k1_subject_checks({"K1-2-detail-rows": "[]"}), x.CHECK_K1_AGING_CHECK)
    _none(x.k1_subject_checks({"K1-2-detail-rows": _rows_json(
        {"id": "r", "counterparty": "空", "endBalance": 0})}), x.CHECK_K1_AGING_CHECK)  # 无 agingAudited


# ── k1.baddebt_cross ─────────────────────────────────────────────────────────


def test_k1_baddebt_cross_ok_and_mismatch():
    entries = {"K1-8-calc-provision-total": "500.0", "K1-3-bad-debt-end": "500.0"}
    hit = _hit(x.k1_subject_checks(entries), x.CHECK_K1_BADDEBT_CROSS)
    assert hit["ok"] is True
    entries["K1-3-bad-debt-end"] = "480.0"
    hit = _hit(x.k1_subject_checks(entries), x.CHECK_K1_BADDEBT_CROSS)
    assert hit["ok"] is False and hit["diff"] == 20.0


def test_k1_baddebt_cross_missing_skipped():
    _none(x.k1_subject_checks({"K1-8-calc-provision-total": "500.0"}), x.CHECK_K1_BADDEBT_CROSS)
    _none(x.k1_subject_checks({"K1-3-bad-debt-end": "500.0"}), x.CHECK_K1_BADDEBT_CROSS)
    # 回退键 K1-8-calc-total-provision 无写入方 ⇒ 不读（脏数据键不当值）
    _none(x.k1_subject_checks({"K1-8-calc-total-provision": "500.0", "K1-3-bad-debt-end": "500.0"}),
          x.CHECK_K1_BADDEBT_CROSS)


# ── k1.index_cross（fs-reconcile） ───────────────────────────────────────────


def test_k1_index_cross_ok_and_mismatch():
    entries = _k1_entries(net=1000.0, fs=1000.0)
    hit = _hit(x.k1_subject_checks(entries), x.CHECK_K1_INDEX_CROSS)
    assert hit["ok"] is True
    entries["K1-1-fs-other-total"] = "900.0"
    hit = _hit(x.k1_subject_checks(entries), x.CHECK_K1_INDEX_CROSS)
    assert hit["ok"] is False and hit["diff"] == 100.0


def test_k1_index_cross_fs_zero_or_missing_skipped():
    """fsTotal ≤ 0（没录）⇒ 不产出（前端 isBalanced: fsOtherTotal <= 0 || ... 同语义）。"""
    _none(x.k1_subject_checks(_k1_entries(net=1000.0, fs=0.0)), x.CHECK_K1_INDEX_CROSS)
    _none(x.k1_subject_checks(_k1_entries(net=1000.0)), x.CHECK_K1_INDEX_CROSS)
    _none(x.k1_subject_checks(_k1_entries(fs=100.0)), x.CHECK_K1_INDEX_CROSS)


# ── 登记一致性 / 引擎分派 / 变异 ─────────────────────────────────────────────


def test_check_bindings_match_constants():
    assert J1_BINDINGS.check_bindings == {"j1-7.closure-check": x.CHECK_J1_ALLOCATION_CLOSURE}
    assert K1_BINDINGS.check_bindings == {
        "k1-1.tb-reconciliation": x.CHECK_K1_TB_RECONCILIATION,
        "k1-1.fs-reconciliation": x.CHECK_K1_INDEX_CROSS,
        "k1-2.aging-mismatches": x.CHECK_K1_AGING_CHECK,
        "k1-3.cross-validation": x.CHECK_K1_BADDEBT_CROSS,
    }


def test_check_producers_registered_and_resolvable():
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    for code, name in (("J1", "j1_subject_checks"), ("K1", "k1_subject_checks")):
        spec = SUBJECTS[code]
        assert spec.check_producer, code
        assert resolve(spec.check_producer).__name__ == name, code


def test_producers_three_state_and_shape():
    """两科 Check_Producer：全缺数据 ⇒ 空列表（不是假绿）；产出条目字段齐全 warn=False。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    for code in ("J1", "K1"):
        producer = resolve(SUBJECTS[code].check_producer)
        assert producer({}, None) == [], f"{code} 无数据不该产出"
    j_checks = resolve(SUBJECTS["J1"].check_producer)(
        {"J1-7-alloc-rows": _rows_json(_alloc_row())}, None)
    assert all(c["warn"] is False and {"check_id", "ok", "diff", "message"} <= set(c) for c in j_checks)


def test_entry_checks_dispatch_for_k1():
    """K1Binding.entry_checks 按 check_producer 产出并补 wp_code；试算表不可用 ⇒ tb_rows=None，
    k1.tb_reconciliation 不产出、其余 responses 侧勾稽照常（CHECKS 修正表：出口在 K1Binding 本身）。"""
    from app.services.formula_push.bindings.k1 import K1Binding

    b = K1Binding()
    entries = {"K1-8-calc-provision-total": "500.0", "K1-3-bad-debt-end": "480.0"}
    got = b.entry_checks(entries)
    assert got and all(c["wp_code"] == "K1" for c in got)
    assert {c["check_id"] for c in got} == {x.CHECK_K1_BADDEBT_CROSS}


def test_entry_checks_dispatch_for_j1():
    """J1 走 note_direct 族：entry_checks 按 check_producer 产出、tb_rows 恒 None（不取试算表）。"""
    from app.services.formula_push.bindings.note_direct import NoteDirectBinding

    b = NoteDirectBinding("J1", ("2211",), "应付职工薪酬")
    got = b.entry_checks({"J1-7-alloc-rows": _rows_json(_alloc_row())})
    assert any(c["check_id"] == x.CHECK_J1_ALLOCATION_CLOSURE and c["wp_code"] == "J1" for c in got)
    # 无 check_producer 的科目 ⇒ 空（不炸）
    other = NoteDirectBinding("K10", ("6117",), "其他收益")
    assert other.entry_checks({"J1-7-alloc-rows": "{}"}) == []


def test_mutation_tolerance_widened_detected():
    """变异：容差放大到 1 ⇒ 差 0.5 的分配行从「不通过」变「通过」⇒ 判据必打红。"""
    original = x._TOL
    try:
        x._TOL = 1.0
        entries = {"J1-7-alloc-rows": _rows_json(_alloc_row(accrual=150.5))}
        hit = _hit(x.j1_subject_checks(entries), x.CHECK_J1_ALLOCATION_CLOSURE)
        assert hit["ok"] is True  # 变异体判「通过」——生产判据（0.01）应判不通过 ⇒ 断言翻红证明非恒绿
    finally:
        x._TOL = original
    entries = {"J1-7-alloc-rows": _rows_json(_alloc_row(accrual=150.5))}
    hit = _hit(x.j1_subject_checks(entries), x.CHECK_J1_ALLOCATION_CLOSURE)
    assert hit["ok"] is False


def test_mutation_segment_and_dropped_detected():
    """变异：两段 AND 改单段（只核原值）⇒ 坏账段差异漏报 ⇒ 判据必打红。"""
    entries = _k1_entries(receivable=1000.0, baddebt=60.0)
    hit = _hit(x.k1_subject_checks(entries, _K1_TB), x.CHECK_K1_TB_RECONCILIATION)
    assert hit["ok"] is False  # 生产判据两段 AND 抓得住；若被改成只核原值这条会翻绿