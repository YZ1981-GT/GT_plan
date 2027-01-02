"""公式中心「没有值」条目的说明 ``value_hint``（2026-12-15）。

审计员在公式中心看到大量「—」分不清是没填、没刷新还是后端根本不记。本组钉住：

1. :func:`formula_values.attach_hint` 的判定（REALTIME 理由 ⇒ 页面计算；有绑定无记录 ⇒ 无记录；有值 / 勾稽 / 已有说明 ⇒ 不补；
   绑定落不到展开条目 ⇒ 不补）；
2. D1「未识别种类」实例的说明（行数 + 行名 + 去哪改，有未识别行才 warn）；
3. D1 全量：值来源与勾稽都为空时，每条非回退条目要么有勾稽状态、要么有说明（公式中心不再出现无解释的空白）。
"""
from __future__ import annotations

import pytest

from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import formula_value_bindings as fvb
from app.services.formula_hub import formula_values as fv
from app.services.formula_hub.d1_value_bindings import BINDINGS, CHECK_BINDINGS, REALTIME

WP = "00000000-0000-0000-0000-0000000000d1"


@pytest.fixture()
def tiny(monkeypatch):
    sb = fvb.SubjectBindings(
        (fvb.Binding("x.single", "X-rows", "_aggregate", "total"),
         fvb.Binding("x.rows", "X-rows", "*", "amount"),
         fvb.Binding("x.tpl", "X-rows", "row-{k}", "amount")),
        {"x.check": "x.gap"},
        {"x.page": "只在页面算"},
    )
    monkeypatch.setattr(fvb, "subject_bindings", lambda subject: sb)
    fvb._INDEX_CACHE.clear()
    yield
    fvb._INDEX_CACHE.clear()


def _hint(meta_id: str, entry: dict | None = None, instance_key: str | None = None) -> dict | None:
    return fv.attach_hint(dict(entry or {}), "X", meta_id, WP, instance_key).get("value_hint")


def test_realtime_reason_becomes_page_hint(tiny):
    assert _hint("x.page") == {"text": "页面计算", "title": "后端不记录这条值：只在页面算"}


def test_recorded_zero_is_a_value_not_page_calc(tiny):
    """绑定键上的显式 0 是计算值，不再盖「页面计算」或「无记录」。没有这条键才是无记录。"""
    key = f"wp:{WP}:X-rows:_aggregate:total"
    entry = fv.attach_values({}, "X", "x.single", WP, None, {key: 0.0})
    assert entry["current_value"] == 0.0
    assert "value_hint" not in fv.attach_hint(entry, "X", "x.single", WP, None)
    assert _hint("x.single") == fv.NO_RECORD_HINT
    assert _hint("x.rows") == fv.NO_RECORD_HINT
    assert _hint("x.tpl", instance_key="bank") == fv.NO_RECORD_HINT
    assert "0.00" in fv.NO_RECORD_HINT["title"]


@pytest.mark.parametrize("field", ["current_value", "current_values", "value_summary", "check_status"])
def test_entries_with_value_or_check_get_no_hint(tiny, field):
    assert _hint("x.single", {field: 0}) is None
    assert _hint("x.page", {field: 0}) is None


def test_existing_hint_not_overwritten(tiny):
    own = {"text": "无未识别行"}
    assert _hint("x.single", {"value_hint": own}) is own


def test_binding_that_cannot_land_gets_no_hint(tiny):
    # 逐行绑定不落在展开条目上；模板遇未识别种类、非模板落在展开条目上都没有候选键
    assert _hint("x.rows", instance_key="bank") is None
    assert _hint("x.tpl", instance_key=fv.UNCLASSIFIED_KEY) is None
    assert _hint("x.tpl") is None
    assert _hint("x.single", instance_key="bank") is None
    # 只登记了勾稽、没有值绑定 ⇒ 由勾稽徽标表达，不补
    assert _hint("x.check") is None
    assert _hint("x.unknown") is None


@pytest.mark.parametrize("upstream", ["D1-2", "D1-4"])
def test_unclassified_hint(upstream):
    none = fi.unclassified_hint(upstream, 0, ())
    assert none["text"] == "无未识别行" and not none.get("warn") and upstream in none["title"]
    some = fi.unclassified_hint(upstream, 2, ("甲", "乙"))
    assert some["text"] == "2 行未识别" and some["warn"] is True
    assert "甲、乙" in some["title"] and "请在" in some["title"] and upstream in some["title"]
    many = fi.unclassified_hint(upstream, 7, tuple(f"行{i}" for i in range(7)))
    assert "行4等" in many["title"] and "行5" not in many["title"]


def test_d1_4_fix_points_to_note_type_column_and_d1_2_to_reentry():
    assert "「票据种类」列" in fi.unclassified_hint("D1-4", 1, ("x",))["title"]
    assert "重新新增" in fi.unclassified_hint("D1-2", 1, ("x",))["title"]


def _snap(unclassified: dict, values: dict | None = None, checks: dict | None = None):
    kinds = fi._disambiguate(fi.NoteKind(s, label) for s, label in (("bank", "银行承兑汇票"), ("commercial", "商业承兑汇票")))
    meta = fi.load_meta()
    sheets = frozenset(s for e in meta for s in e["sheets"])
    return meta, fi.InstanceSnapshot(wp_id=WP, sheets=sheets, note_kinds=kinds, d14_note_kinds=kinds,
                                     unclassified=unclassified, aging_segments=(("within1", "1年以内"),),
                                     values=values or {}, checks=checks, checks_at=None)


def test_unclassified_instance_carries_hint_through_build():
    meta, snap = _snap({"D1-2": (0, ()), "D1-4": (2, ("应收甲", "应收乙"))})
    entries = fi.build_entries(meta, snap)
    uncl = [e for e in entries if e.get("instance_key") == fv.UNCLASSIFIED_KEY]
    assert len(uncl) == 3
    by_meta = {e["id"].split(":")[2]: e["value_hint"] for e in uncl}
    assert by_meta["d1-4.note-type-subtotal"]["warn"] is True
    assert "应收甲、应收乙" in by_meta["d1-1.bad-debt-from-d1-4"]["title"]
    assert by_meta["d1-1.gross-from-d1-2"] == fi.unclassified_hint("D1-2", 0, ())
    assert all("current_value" not in e and "current_values" not in e for e in uncl)


def test_d1_every_entry_explains_itself_when_nothing_recorded():
    """值来源为空、勾稽映射为空：每条条目要么带勾稽状态（未刷新）、要么带说明，没有无解释的空白。"""
    meta, snap = _snap({"D1-2": (0, ()), "D1-4": (0, ())}, values={}, checks={})
    entries = fi.build_entries(meta, snap)
    assert entries and not any(e.get("degraded") for e in entries)
    bare = [e["id"] for e in entries if "check_status" not in e and "value_hint" not in e]
    assert bare == [], f"这些条目既没有值也没有说明：{bare}"


def test_d1_realtime_registry_wired():
    """D1 登记把 REALTIME 带进 SubjectBindings（否则页面计算的条目只会显示「无记录」或「—」）。"""
    sb = fvb.subject_bindings("D1")
    assert sb.realtime is REALTIME and sb.bindings is BINDINGS and sb.check_bindings is CHECK_BINDINGS
    for subject in ("D2", "D3"):
        assert fvb.subject_bindings(subject).realtime, f"{subject} 的 REALTIME 没有接进登记"


def test_attach_check_distinguishes_not_executed_from_missing_run_item(tiny):
    rich = {"x.gap": {"check_id": "x.gap", "status": "not_executed", "ok": None, "diff": None,
                       "reason_code": "missing_rows", "reason": "明细尚未填写", "message": "数据不足"}}
    entry = fv.attach_check({}, "X", "x.check", rich, "2026-12-24T08:00:00Z")
    assert entry["check_status"] == {
        "status": "not_executed", "ok": None, "diff": None, "reason_code": "missing_rows",
        "reason": "明细尚未填写", "message": "数据不足", "at": "2026-12-24T08:00:00Z",
    }
    missing = fv.attach_check({}, "X", "x.check", {}, "2026-12-24T08:00:00Z")
    assert missing["check_status"] == {"ok": None, "diff": None, "at": "2026-12-24T08:00:00Z"}


def test_formula_instance_check_parser_accepts_rich_and_rejects_unknown():
    from app.services.formula_hub import formula_instance as gi

    raw = {"check_id": "x", "status": "not_executed", "ok": None, "diff": None,
           "reason_code": "missing_rows", "reason": "明细尚未填写", "message": "数据不足"}
    assert gi._check_of(raw) == raw
    with pytest.raises(ValueError, match="结构异常"):
        gi._check_of({**raw, "status": "mystery"})
