"""离屏附注刷新后端热点的三处缓存（2026-12-26 py-spy 定位）：口径不变，失效条件仍成立。"""

from __future__ import annotations

from app.services import consol_note_topn
from app.services.consol_note_formula_service import consol_note_tables
from app.services.formula_push import engine
from app.services.formula_push.bindings import register_binding, supported_wp_codes
from app.services.formula_settings import push_settings

TEMPLATE_TYPES = ("soe", "listed")


def test_topn_section_ids_equals_per_section_lookup():
    """一次算出的前 N 名表集合 == 逐个 section_topn_limit 判定（同号多张取第一张，与 find_table 同口径）。"""
    for tt in TEMPLATE_TYPES:
        ids = {str(t.get("section_id")) for t in consol_note_tables(tt) if t.get("section_id")}
        assert ids, f"{tt} 合并附注模板为空，守卫失效"
        expected = {sid for sid in ids if consol_note_topn.section_topn_limit(tt, sid)}
        assert consol_note_topn.topn_section_ids(tt) == expected
    assert any(consol_note_topn.topn_section_ids(tt) for tt in TEMPLATE_TYPES), "模板里应有前 N 名表"


def test_binding_specs_cache_follows_registry():
    before = engine._binding_specs()
    assert set(before) == set(supported_wp_codes())
    before["X"] = None  # 返回副本：调用方改动不污染缓存
    assert "X" not in engine._binding_specs()
    revoke = register_binding("Z7", "tests._formula_push_binding:make_dummy_binding('Z7', '7001')")
    try:
        assert "Z7" in engine._binding_specs()
    finally:
        revoke()
    assert "Z7" not in engine._binding_specs()


async def test_effective_push_rules_reads_rule_list_once(monkeypatch):
    """effective_slots 里的系统预设 / 全局 / 本项目三层复用同一份规则清单；调用结束后不再固定。"""
    real = engine.load_push_rules
    calls = []

    def counting():
        calls.append(1)
        return real()

    async def fake_effective_slots(db, domain, project_id):
        for _ in range(3):  # 系统预设、全局、本项目各读一次（_attach_structure / system_presets）
            push_settings._loaded()
        return {}

    monkeypatch.setattr(engine, "load_push_rules", counting)
    monkeypatch.setattr("app.services.formula_settings.effective.effective_slots", fake_effective_slots)
    rules, issues = await push_settings.effective_push_rules(None, None)
    assert rules and issues == []
    assert len(calls) == 1
    assert push_settings._pinned.get() is None
    push_settings._loaded()
    assert len(calls) == 2
