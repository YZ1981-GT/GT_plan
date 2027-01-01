"""N 循环 extra_checks 守卫测试（spec m-n-cycle-formula-second-tier-closure 波次 3，2026-12-18）：
覆盖 :mod:`n_extra_checks` 的唯一勾稽 ``n4.detail_cross_validation``。每条测：一致 / 不一致 / 三态不产出
/ 容差边界；另钉 CHECK_BINDINGS 与 CHECK_* 常量一致、REALTIME 不回流、check_producer 登记、
引擎级分派（NoteDirectBinding.entry_checks 按 check_producer 产出并补 wp_code）。

口径证据 ``tmp_mn_formula_review/CHECKS_FINAL.md`` §1 #3 + 模块注释的右值键裁决：
- 左值 = ``N4-1-rows`` JSON Σaudited（Σ(unadjusted+aje+rje)，前端 totalRow.audited 同式）；
- 右值 = ``N4-2-subtotal`` 持久化键（useN4Detail 保存写入；照页面口径直读，不做行内恒真复算）；
- 容差 ``< 0.01`` 严格小于（前端 ``useN4Adjudication`` L268）。
N3 空转记录：N3Binding 继承 entry_checks 出口，N3 无 check_producer 属数据问题（模块注释），不测产出。
"""
from __future__ import annotations

import json

from app.services.formula_hub import formula_subjects as fs
from app.services.formula_hub import n_extra_checks as x
from app.services.formula_hub.n4_value_bindings import SUBJECT_BINDINGS as VB_N4


def _cell(value):
    return {"remark": str(value), "conclusion": None}


def _rows(u=100.0, aje=0.0, rje=0.0, second=None):
    rows = [{"rowKey": "row-a", "taxType": "消费税", "unadjusted": u, "aje": aje, "rje": rje}]
    if second is not None:
        rows.append({"rowKey": "row-b", "taxType": "城建税", **second})
    return rows


def _entries(rows=None, subtotal="100.0"):
    entries = {"N4-1-rows": {"remark": json.dumps(rows if rows is not None else _rows(),
                                                 ensure_ascii=False), "conclusion": None}}
    if subtotal is not None:
        entries["N4-2-subtotal"] = _cell(subtotal)
    return entries


# ── n4.detail_cross_validation ──────────────────────────────────────────────


def test_n4_cross_consistent():
    hit = x.n4_detail_cross_validation_check(_entries(), None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False
    assert hit["check_id"] == x.CHECK_N4_DETAIL_CROSS


def test_n4_cross_mismatch():
    hit = x.n4_detail_cross_validation_check(_entries(subtotal="150.0"), None)
    assert hit["ok"] is False and hit["diff"] == -50.0  # 审定 − 明细（方向钉死）
    assert "须查明" in hit["message"]


def test_n4_cross_sums_adjustments():
    # Σaudited = Σ(unadjusted+aje+rje)：100+5.5+0 + 50+(-2)+0 = 153.5
    entries = _entries(rows=_rows(u=100.0, aje=5.5, second={"unadjusted": 50.0, "aje": -2.0, "rje": 0.0}),
                       subtotal="153.5")
    hit = x.n4_detail_cross_validation_check(entries, None)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_n4_cross_tolerance_boundary():
    # 前端严格 ``< 0.01``：0.009 一致、0.01 不一致（把 < 0.01 变异成 <= 0.01 时本行打红）
    assert x.n4_detail_cross_validation_check(_entries(subtotal="100.009"), None)["ok"] is True
    assert x.n4_detail_cross_validation_check(_entries(subtotal="100.01"), None)["ok"] is False


def test_n4_cross_tri_state_skipped():
    # 明细键缺 / 行清单空 / 坏 JSON / 空数组 / 非数组 ⇒ None（宁缺勿造）
    assert x.n4_detail_cross_validation_check({"N4-1-rows": {"remark": json.dumps(_rows()),
                                                             "conclusion": None}}, None) is None
    assert x.n4_detail_cross_validation_check(_entries(rows=[], subtotal="1"), None) is None
    assert x.n4_detail_cross_validation_check(
        {"N4-1-rows": _cell("{{{"), "N4-2-subtotal": _cell("1")}, None) is None
    assert x.n4_detail_cross_validation_check(
        {"N4-1-rows": _cell('{"not": "a list"}'), "N4-2-subtotal": _cell("1")}, None) is None
    assert x.n4_detail_cross_validation_check({}, None) is None


def test_n4_cross_missing_fields_count_zero():
    # 行缺 unadjusted 列按 0（前端 parseNum 语义），不整行丢弃
    entries = _entries(rows=[{"rowKey": "row-a", "taxType": "税", "aje": 3.0}], subtotal="3.0")
    hit = x.n4_detail_cross_validation_check(entries, None)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_n4_dispatch_only_n4():
    assert [c["check_id"] for c in x.n4_subject_checks(_entries(), None)] == [x.CHECK_N4_DETAIL_CROSS]
    assert x.n4_subject_checks({}, None) == []


# ── 登记一致性 ───────────────────────────────────────────────────────────────


def test_check_bindings_match_constants():
    """CHECK_BINDINGS 的值必须是本模块产出的 check_id，且同一 id 不再留 REALTIME。"""
    assert dict(VB_N4.check_bindings) == {"n4-1.detail-cross-validation": x.CHECK_N4_DETAIL_CROSS}
    for meta_id, check_id in VB_N4.check_bindings.items():
        assert check_id in x.EXTRA_CHECK_IDS, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
        assert meta_id not in VB_N4.realtime, f"{meta_id} 既有勾稽又留 REALTIME"
    assert set(VB_N4.check_bindings.values()) == set(x.EXTRA_CHECK_IDS)


def test_check_producer_registered():
    spec = fs.SUBJECTS["N4"]
    assert spec.check_producer, "N4"
    assert fs.resolve(spec.check_producer).__name__ == "n4_subject_checks"


def test_n3_has_no_producer_but_binding_inherits_entry_checks():
    """tasks 3.3 空转记录：N3 不登记 check_producer（数据问题非出口问题），
    但 N3Binding 继承 NoteDirectBinding 的 entry_checks 协议（出口在，只是无产出方）。"""
    from app.services.formula_push.bindings.n3 import N3Binding

    assert fs.SUBJECTS["N3"].check_producer is None
    assert issubclass(N3Binding, __import__(
        "app.services.formula_push.bindings.note_direct", fromlist=["NoteDirectBinding"]
    ).NoteDirectBinding)
    assert hasattr(N3Binding, "entry_checks")


def test_entry_checks_dispatch_for_n4():
    """引擎级分派：NoteDirectBinding.entry_checks 按 check_producer 产出 N4 勾稽并补 wp_code。"""
    from app.services.formula_push.bindings.note_direct import NoteDirectBinding

    binding = NoteDirectBinding("N4", ("6403",), "税金及附加")
    entries = {k: v["remark"] for k, v in _entries(subtotal="150.0").items()}
    got = binding.entry_checks(entries)
    assert any(c["check_id"] == x.CHECK_N4_DETAIL_CROSS and c["wp_code"] == "N4" for c in got)
    assert all(c.get("warn") is False for c in got)
    other = NoteDirectBinding("N5", ("6801",), "所得税费用")
    assert other.entry_checks(entries) == []


def test_n4_cross_prefers_detail_rows_over_stale_subtotal():
    entries = _entries(subtotal="999")
    entries["N4-2-detail-rows"] = _cell(json.dumps([
        {"taxType": "税种A", "taxBasis": 200, "taxRate": 0.5},
    ], ensure_ascii=False))
    hit = x.n4_detail_cross_validation_check(entries, None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0
