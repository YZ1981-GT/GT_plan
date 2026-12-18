"""M 循环 extra_checks 守卫测试（spec m-n-cycle-formula-second-tier-closure 波次 3，2026-12-18）：
覆盖 :mod:`m_extra_checks` 的唯一勾稽 ``m6.adjudication_vs_detail``。每条测：一致 / 不一致 / 三态不产出
（含回退路径）/ 容差边界；另钉 CHECK_BINDINGS 与 CHECK_* 常量一致、REALTIME 不回流、check_producer 登记、
引擎级分派（NoteDirectBinding.entry_checks 按 check_producer 产出并补 wp_code）。

口径证据 ``tmp_mn_formula_review/CHECKS_FINAL.md`` §0/§5/§6：
- 容差 1 元（前端 ``MATCH_THRESHOLD = 1`` 严格 ``<``，1.0 判不一致）；
- 左值键重定向 ``M6-1-total-endBalance``（页面读的 ``M6-M6-1-end-audited`` 全前端无写入方、真库 0 行）；
- 右值 ``M6-M6-2-retained-end`` 缺 ⇒ 回退比审定合计 ``M6-1-total-audited``（两侧都缺才不产出）。
"""
from __future__ import annotations

from app.services.formula_hub import formula_subjects as fs
from app.services.formula_hub import m_extra_checks as x
from app.services.formula_hub.m6_value_bindings import SUBJECT_BINDINGS as VB_M6


def _cell(value):
    return {"remark": str(value), "conclusion": None}


def _entries(end="212442513.14", retained="212442513.14", audited=None):
    entries = {
        "M6-1-total-endBalance": _cell(end),
        "M6-M6-2-retained-end": _cell(retained),
    }
    if audited is not None:
        entries["M6-1-total-audited"] = _cell(audited)
    return entries


# ── m6.adjudication_vs_detail 主路径（明细结转键在库） ──────────────────────


def test_m6_adjudication_vs_detail_consistent():
    hit = x.m6_adjudication_vs_detail_check(_entries(), None)
    assert hit is not None and hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False
    assert hit["check_id"] == x.CHECK_M6_ADJ_VS_DETAIL


def test_m6_adjudication_vs_detail_mismatch():
    # 【测试】安徽真库形态：212,442,513.14 vs 209,016,418.38 ⇒ 真实差异
    hit = x.m6_adjudication_vs_detail_check(
        _entries(end="212442513.14", retained="209016418.38"), None)
    assert hit["ok"] is False and hit["diff"] == 3426094.76
    assert "须查明" in hit["message"]


def test_m6_adjudication_vs_detail_tolerance_boundary():
    # 前端严格 ``< 1``：0.99 一致、1.0 不一致（把 < 1 变异成 <= 1 或 0.005 时本行打红）
    assert x.m6_adjudication_vs_detail_check(_entries(end="100.99", retained="100"), None)["ok"] is True
    assert x.m6_adjudication_vs_detail_check(_entries(end="101", retained="100"), None)["ok"] is False
    assert x.m6_adjudication_vs_detail_check(_entries(end="100.004", retained="100"), None)["ok"] is True


def test_m6_adjudication_vs_detail_direction():
    # diff = 审定表期末 − 明细结转（左−右；方向反转时符号打红）
    hit = x.m6_adjudication_vs_detail_check(_entries(end="100", retained="200"), None)
    assert hit["diff"] == -100.0


# ── m6.adjudication_vs_detail 回退路径（明细结转键不在库） ─────────────────


def test_m6_fallback_to_audited_total():
    # 真库常见形态：审定表保存写了两键、明细页从未打开 ⇒ 回退比审定合计
    hit = x.m6_adjudication_vs_detail_check(
        _entries(end="212442513.14", audited="210542513.14"), None)
    # 上面 _entries 仍带 retained ⇒ 须删掉右键才是回退
    entries = {k: v for k, v in _entries(end="212442513.14", audited="210542513.14").items()
               if k != "M6-M6-2-retained-end"}
    hit = x.m6_adjudication_vs_detail_check(entries, None)
    assert hit is not None and hit["ok"] is False and hit["diff"] == 1900000.0
    assert "回退" in hit["message"]


def test_m6_fallback_consistent():
    entries = {"M6-1-total-endBalance": _cell("1000"), "M6-1-total-audited": _cell("1000")}
    hit = x.m6_adjudication_vs_detail_check(entries, None)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_m6_tri_state_skipped():
    # 两侧都缺 / 只有右 / 脏数据 ⇒ None（宁缺勿造）
    assert x.m6_adjudication_vs_detail_check({}, None) is None
    assert x.m6_adjudication_vs_detail_check({"M6-M6-2-retained-end": _cell("5")}, None) is None
    assert x.m6_adjudication_vs_detail_check(
        {"M6-1-total-endBalance": _cell("not-a-number")}, None) is None
    # 右键空白但有左键与审定键 ⇒ 回退仍产出（空白视同缺）
    entries = {"M6-1-total-endBalance": _cell("1000"), "M6-1-total-audited": _cell("999"),
               "M6-M6-2-retained-end": _cell("  ")}
    hit = x.m6_adjudication_vs_detail_check(entries, None)
    assert hit is not None and hit["diff"] == 1.0 and "回退" in hit["message"]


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
    entries = {k: v["remark"] for k, v in _entries(retained="209016418.38").items()}
    got = binding.entry_checks(entries)
    assert any(c["check_id"] == x.CHECK_M6_ADJ_VS_DETAIL and c["wp_code"] == "M6" for c in got)
    assert all(c.get("warn") is False for c in got)
    other = NoteDirectBinding("M1", ("4001",), "实收资本")
    assert other.entry_checks(entries) == []