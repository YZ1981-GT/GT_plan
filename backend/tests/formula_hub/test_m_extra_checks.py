"""M 循环 extra_checks 守卫测试（spec m-n-cycle-formula-second-tier-closure 波次 3，2026-12-18）：
覆盖 :mod:`m_extra_checks` 的唯一勾稽 ``m6.adjudication_vs_detail``。每条测：一致 / 不一致 / 三态不产出 /
容差边界；另钉 CHECK_BINDINGS 与 CHECK_* 常量一致、REALTIME 不回流、check_producer 登记、
引擎级分派（NoteDirectBinding.entry_checks 按 check_producer 产出并补 wp_code）。

口径（CHECKS_FINAL §0/§5/§6；2026-12-22 更正左右值）：
- 容差 1 元（前端 ``MATCH_THRESHOLD = 1`` 严格 ``<``，1.0 判不一致）；
- 左值 ``M6-1-total-audited``（期末审定数；元数据权威读的 ``M6-M6-1-end-audited`` 全前端无写入方）；
- 右值按 M6-2 明细行 ``M6-2-row-*-data`` 现算结转后期末，没有明细行才用 ``M6-M6-2-retained-end``；
- 原左值 ``M6-1-total-endBalance``（期初 + 贷方 − 借方，不含调整）与原「右值缺 ⇒ 比同一张表两列」回退已删。
"""
from __future__ import annotations

import json

from app.services.formula_hub import formula_subjects as fs
from app.services.formula_hub import m_extra_checks as x
from app.services.formula_hub.m6_value_bindings import SUBJECT_BINDINGS as VB_M6


def _cell(value):
    return {"remark": str(value), "conclusion": None}


def _row(n, category, unadjusted=0.0, aje=0.0, rje=0.0, is_formula=False):
    """一条 M6-2 明细行条目（M6TabDetail.handleSave 的落库形态）。"""
    return f"M6-2-row-{n}-data", _cell(json.dumps({
        "key": f"m6-det-{n}", "itemName": category, "category": category, "isFormula": is_formula,
        "unadjustedAmount": unadjusted, "ajeAmount": aje, "rjeAmount": rje,
    }))


def _detail():
    """期初 1000 + 净利润 300 − 法定公积 30 − 普通股股利 70 ⇒ 结转后期末 1200。"""
    return dict([_row(1, "retained-beginning", 1000), _row(2, "net-profit", 300),
                 _row(3, "statutory-surplus", 30), _row(4, "ordinary-dividend", 70)])


def _entries(audited="1200", detail=None, saved=None):
    entries = {} if audited is None else {"M6-1-total-audited": _cell(audited)}
    entries.update(_detail() if detail is None else detail)
    if saved is not None:
        entries["M6-M6-2-retained-end"] = _cell(saved)
    return entries


# ── 主路径：右值按 M6-2 明细行现算 ─────────────────────────────────────────


def test_m6_adjudication_vs_detail_consistent():
    hit = x.m6_adjudication_vs_detail_check(_entries(), None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False
    assert hit["check_id"] == x.CHECK_M6_ADJ_VS_DETAIL
    assert "保存" not in hit["message"]  # 现算路径不标「取保存值」


def test_m6_adjudication_vs_detail_mismatch():
    hit = x.m6_adjudication_vs_detail_check(_entries(audited="1230"), None)
    assert hit["ok"] is False and hit["diff"] == 30.0
    assert "须查明" in hit["message"]


def test_m6_detail_retained_end_follows_distribution_chain():
    # 前期差错 / 会计政策变更进调整后期初；净利润含调整；任意公积、优先股股利、其他分配都减
    detail = dict([_row(1, "retained-beginning", 1000), _row(2, "prior-error", 50),
                   _row(3, "policy-change", -20), _row(4, "net-profit", 300, aje=-100),
                   _row(5, "statutory-surplus", 30), _row(6, "discretionary-surplus", 10),
                   _row(7, "ordinary-dividend", 70), _row(8, "preferred-dividend", 5),
                   _row(9, "other-distribution", 15)])
    # (1000 + 50 − 20) + (300 − 100) − (30 + 10) − (70 + 5 + 15) = 1100
    assert x.m6_detail_retained_end(detail) == 1100.0


def test_m6_detail_skips_formula_and_unused_categories():
    # 公式行不计；「调整项目」等其余分类不进期末；坏 JSON / null 跳过（同页面 _restoreRows）
    detail = _detail()
    detail.update(dict([_row(5, "retained-end", 999999, is_formula=True), _row(6, "adjustment", 500),
                        _row(7, "net-profit", 888, is_formula=True)]))
    detail["M6-2-row-8-data"] = _cell("{broken")
    detail["M6-2-row-9-data"] = _cell("null")
    assert x.m6_detail_retained_end(detail) == 1200.0
    assert x.m6_detail_retained_end({"M6-2-row-1-data": _cell("{broken")}) is None


def test_m6_live_rows_win_over_stale_saved_value():
    # 明细页保存过 1100，之后逐格改成 1200 没再点保存 ⇒ 按明细行现算 1200
    hit = x.m6_adjudication_vs_detail_check(_entries(audited="1200", saved="1100"), None)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_m6_saved_value_used_only_without_detail_rows():
    hit = x.m6_adjudication_vs_detail_check(_entries(audited="1200", detail={}, saved="1150"), None)
    assert hit["ok"] is False and hit["diff"] == 50.0 and "保存" in hit["message"]


def test_m6_adjudication_vs_detail_tolerance_boundary():
    # 前端严格 ``< 1``：0.99 一致、1.0 不一致（把 < 1 变异成 <= 1 或 0.005 时本行打红）
    assert x.m6_adjudication_vs_detail_check(_entries(audited="1200.99"), None)["ok"] is True
    assert x.m6_adjudication_vs_detail_check(_entries(audited="1201"), None)["ok"] is False
    assert x.m6_adjudication_vs_detail_check(_entries(audited="1200.004"), None)["ok"] is True


def test_m6_adjudication_vs_detail_direction():
    # diff = M6-1 期末审定 − M6-2 结转（左−右；方向反转时符号打红）
    hit = x.m6_adjudication_vs_detail_check(_entries(audited="1100"), None)
    assert hit["diff"] == -100.0


def test_m6_left_is_audited_not_book_end_balance():
    """左值是期末审定数，不是「期初 + 贷方 − 借方」的期末余额（后者不含调整，原先取错列）。"""
    entries = _entries(audited="1200")
    entries["M6-1-total-endBalance"] = _cell("1300")  # 有 −100 调整：期末余额 1300、审定 1200
    hit = x.m6_adjudication_vs_detail_check(entries, None)
    assert hit["ok"] is True and hit["diff"] == 0.0
    # 只有期末余额、没有审定合计 ⇒ 不产出（不拿期末余额顶替）
    only_end = {k: v for k, v in entries.items() if k != "M6-1-total-audited"}
    assert x.m6_adjudication_vs_detail_check(only_end, None) is None


# ── 三态：任一侧缺 ⇒ 不产出 ─────────────────────────────────────────────────


def test_m6_tri_state_skipped():
    # 两侧都缺 / 只有右 / 只有左 / 左值脏数据 ⇒ None（宁缺勿造）
    assert x.m6_adjudication_vs_detail_check({}, None) is None
    assert x.m6_adjudication_vs_detail_check(_entries(audited=None), None) is None
    assert x.m6_adjudication_vs_detail_check({"M6-1-total-audited": _cell("1000")}, None) is None
    assert x.m6_adjudication_vs_detail_check(_entries(audited="not-a-number"), None) is None
    # 没有明细行、明细页保存值也空白 ⇒ 不产出（原先会退去比同一张表的审定合计与期末余额）
    entries = {"M6-1-total-endBalance": _cell("1000"), "M6-1-total-audited": _cell("999"),
               "M6-M6-2-retained-end": _cell("  ")}
    assert x.m6_adjudication_vs_detail_check(entries, None) is None


def test_m6_dispatch_only_m6():
    entries = _entries()
    assert [c["check_id"] for c in x.m6_subject_checks(entries, None)] == [x.CHECK_M6_ADJ_VS_DETAIL]
    assert x.m6_subject_checks({}, None) == []


# ── 登记一致性 ───────────────────────────────────────────────────────────────


def test_check_bindings_match_constants():
    """CHECK_BINDINGS 的值必须是本模块产出的 check_id，且同一 id 不再留 REALTIME。"""
    assert dict(VB_M6.check_bindings) == {"m6-1.adjudication-vs-detail": x.CHECK_M6_ADJ_VS_DETAIL}
    for meta_id, check_id in VB_M6.check_bindings.items():
        assert check_id in x.EXTRA_CHECK_IDS, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
        assert meta_id not in VB_M6.realtime, f"{meta_id} 既有勾稽又留 REALTIME"
    assert set(VB_M6.check_bindings.values()) == set(x.EXTRA_CHECK_IDS)


def test_check_producer_registered():
    spec = fs.SUBJECTS["M6"]
    assert spec.check_producer, "M6"
    assert fs.resolve(spec.check_producer).__name__ == "m6_subject_checks"


def test_entry_checks_dispatch_for_m6():
    """引擎级分派：NoteDirectBinding.entry_checks 按 check_producer 产出 M6 勾稽并补 wp_code。

    M 系在 formula_push 注册表里走 ``note_direct:note_direct_for``；M6 勾稽只读 responses
    （tb_rows=None）。未登记 check_producer 的科目（如 M1）经同一方法产出空。
    """
    from app.services.formula_push.bindings.note_direct import NoteDirectBinding

    binding = NoteDirectBinding("M6", ("4104",), "未分配利润")
    entries = {k: v["remark"] for k, v in _entries(audited="1300").items()}  # 推送叠加层给 remark 原文
    got = binding.entry_checks(entries)
    assert any(c["check_id"] == x.CHECK_M6_ADJ_VS_DETAIL and c["wp_code"] == "M6" for c in got)
    assert all(c.get("warn") is False for c in got)
    other = NoteDirectBinding("M1", ("4001",), "实收资本")
    assert other.entry_checks(entries) == []