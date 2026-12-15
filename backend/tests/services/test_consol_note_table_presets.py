"""表对应 / 行对应预设（spec consol-note-mapping-workbench 任务 3）。"""
from __future__ import annotations

from app.services.consol_note_table_presets import (
    content_score,
    normalize_merge,
    row_presets,
    table_presets,
)
from app.services.consol_note_workbench_source import normalize_table_key, table_rows


def _table(name, rows, headers=None, ordinal=0):
    return {"table_key": normalize_table_key(name), "ordinal": ordinal, "name": name,
            "headers": headers or ["项目", "期末余额", "上年年末余额"],
            "rows": table_rows({"rows": rows})}


def _entity(key, tables, variant="soe", status="found"):
    return {"node_key": key, "template_variant": variant, "status": status,
            "sections": [{"note_section": "八、5", "section_title": "应收账款", "tables": tables}]}


def _target(sid, title, static="", rows=None, by_std=None, headers=None):
    return {"consol_section_id": sid, "title": title, "standalone_table_name": static,
            "standalone_table_name_by_std": by_std or {},
            "headers": headers or ["项目", "期末余额", "上年年末余额"],
            "template_rows": [{"target_row_id": f"{sid}:{i}", "canonical_name": n, "row_type": t, "aliases": a}
                              for i, (n, t, a) in enumerate(rows or [])]}


AGING = _target("五-5-1", "（1）按账龄披露应收账款", static="（1）按账龄披露应收账款",
                rows=[("1年以内", "data", []), ("1至2年", "data", []), ("合计", "total", [])])
TOP5 = _target("五-5-10", "（5）按欠款方归集的期末余额前五名的应收账款")
WRITE_OFF = _target("五-5-9", "（4）本期实际核销的应收账款", by_std={"listed": "本期实际核销的应收账款情况"})


def _by(presets):
    return {(p["entity_node_key"], p["consol_section_id"]): p for p in presets}


def test_match_order_confirmed_template_static_name():
    src = {"targets": [AGING, TOP5, WRITE_OFF], "entities": [
        _entity("A:s", [_table("账龄表", [["1年以内", "10"]]),
                        _table("（1）按账龄披露应收账款", [["1年以内", "10"]]),
                        _table("（5）按欠款方归集的期末余额前五名的应收账款", [["甲", "1"]]),
                        _table("本期实际核销的应收账款", [["乙", "2"]])]),
    ]}
    got = _by(table_presets(src))
    assert got[("A:s", "五-5-1")]["match_type"] == "static_map"
    assert got[("A:s", "五-5-10")]["match_type"] == "name_exact"
    assert got[("A:s", "五-5-9")]["match_type"] == "name_exact"
    # 「账龄表」没有任何预设命中 ⇒ 产出 unmatched 条目（逐表匹配不遗漏），不是静默缺席
    unmatched = [p for p in table_presets(src) if p["match_type"] == "unmatched"]
    assert len(unmatched) == 1 and unmatched[0]["source_table_name"] == "账龄表"
    assert unmatched[0]["consol_section_id"] == "" and unmatched[0]["auto"] is False

    got = _by(table_presets(src, template_tables=[{"consol_section_id": "五-5-1", "source_table_key": "账龄表"}]))
    assert got[("A:s", "五-5-1")]["match_type"] == "template"
    assert got[("A:s", "五-5-1")]["source_table_name"] == "账龄表"
    assert not any(p["match_type"] == "unmatched" and p["source_table_name"] == "账龄表"
                   for p in table_presets(src, template_tables=[
                       {"consol_section_id": "五-5-1", "source_table_key": "账龄表"}]))

    confirmed = [{"entity_node_key": "A:s", "consol_section_id": "五-5-1",
                  "source_table_key": normalize_table_key("本期实际核销的应收账款"), "source_table_ordinal": 0}]
    got = table_presets(src, confirmed=confirmed,
                        template_tables=[{"consol_section_id": "五-5-1", "source_table_key": "账龄表"}])
    first = [p for p in got if p["consol_section_id"] == "五-5-1"]
    assert [p["match_type"] for p in first] == ["confirmed"], "已确认的压过模板，一张单体表可同时对两张合并表"
    assert _by(got)[("A:s", "五-5-9")]["source_table_name"] == "本期实际核销的应收账款"


def test_cross_template_static_name_by_std():
    src = {"targets": [WRITE_OFF], "entities": [
        _entity("L:s", [_table("本期实际核销的应收账款情况", [["乙", "2"]])], variant="listed")]}
    assert table_presets(src)[0]["match_type"] == "static_map"


def test_title_similarity_is_suggestion_and_one_table_one_target():
    tgt_a = _target("五-5-7", "（3）本期计提、收回或转回的坏账准备情况")
    tgt_b = _target("五-5-8", "收回或转回的坏账准备")
    src = {"targets": [tgt_a, tgt_b], "entities": [
        _entity("A:s", [_table("本期计提收回或转回的坏账准备", [["期初", "1"]])])]}
    got = table_presets(src)
    matched = [p for p in got if p["match_type"] != "unmatched"]
    assert len(matched) == 1, "一张单体表只建议给最像的那张合并表"
    assert matched[0]["consol_section_id"] == "五-5-7" and matched[0]["match_type"] == "title_path"
    assert matched[0]["auto"] is False and matched[0]["confidence"] <= 0.92


def test_content_score_breaks_ties_and_lifts_confidence():
    good = _table("应收账款坏账表", [["1年以内", "1"], ["1至2年", "2"]], headers=["项目", "期末余额", "上年年末余额"])
    bad = _table("应收账款坏账情况表", [["甲", "1"]], headers=["单位", "核销金额"], ordinal=1)
    assert content_score(AGING, good) > content_score(AGING, bad)
    tgt = _target("五-5-1", "应收账款坏账表", rows=[("1年以内", "data", []), ("1至2年", "data", [])])
    src = {"targets": [tgt], "entities": [_entity("A:s", [bad, good])]}
    got = [p for p in table_presets(src) if p["match_type"] != "unmatched"]
    assert len(got) == 1 and got[0]["source_table_ordinal"] == 0, \
        "表名相同的先被 name_exact 取走，内容分只在相似度类里起作用"
    assert got[0]["match_type"] == "name_exact" and got[0]["auto"] is True
    assert [p for p in table_presets(src) if p["match_type"] == "unmatched"][0]["source_table_ordinal"] == 1, \
        "落选的第二张表出 unmatched 条目，不静默缺席"


def test_content_score_breaks_fuzzy_ties():
    """内容分决胜：两张表标题相似度相同，行名重合度高的那张被建议。"""
    good = _table("坏账准备计提情况甲", [["1年以内", "1"], ["1至2年", "2"]], headers=["项目", "期末余额", "上年年末余额"])
    bad = _table("坏账准备计提情况乙", [["无关行", "9"]], headers=["单位", "核销金额"], ordinal=1)
    tgt = _target("五-5-1", "坏账准备计提情况表", rows=[("1年以内", "data", []), ("1至2年", "data", [])])
    src = {"targets": [tgt], "entities": [_entity("A:s", [bad, good])]}
    got = [p for p in table_presets(src) if p["match_type"] != "unmatched"]
    assert len(got) == 1
    assert got[0]["source_table_ordinal"] == 0 and got[0]["source_table_name"] == "坏账准备计提情况甲"
    assert got[0]["match_type"] in ("title_path", "title_similar") and got[0]["content_score"] > 0
    assert got[0]["auto"] is False
    assert [p for p in table_presets(src) if p["match_type"] == "unmatched"][0]["source_table_ordinal"] == 1


def test_title_similar_band_uses_content():
    tgt = _target("五-5-6", "采用余额百分比或其他组合方法计提坏账准备的应收账款")
    table = _table("余额百分比或其他组合方法计提坏账准备", [["甲", "1"]])   # 相似度 0.837
    got = table_presets({"targets": [tgt], "entities": [_entity("A:s", [table])]})
    assert got and got[0]["match_type"] == "title_similar" and 0.6 <= got[0]["title_ratio"] < 0.85


def test_every_source_table_has_an_entry_and_unmatched_marked():
    """逐表匹配不遗漏（R3）：每张来源表都有条目；没配上的标 unmatched，不静默缺席。"""
    src = {"targets": [AGING, TOP5], "entities": [
        _entity("A:s", [_table("（1）按账龄披露应收账款", [["1年以内", "10"]]),
                        _table("完全无关的表", [["x", "1"]]),
                        _table("（5）按欠款方归集的期末余额前五名的应收账款", [["甲", "1"]]),
                        _table("（2）按坏账准备计提方法分类披露", [["乙", "2"]], ordinal=1)]),
    ]}
    got = table_presets(src)
    refs = {(p["source_table_key"], p["source_table_ordinal"]) for p in got if p["entity_node_key"] == "A:s"}
    source_refs = {(normalize_table_key(t["name"]), int(t.get("ordinal") or 0))
                   for t in src["entities"][0]["sections"][0]["tables"]}
    assert refs == source_refs, "来源表与预设条目一一对应（一张单体表可对多张合并表时条目可多于表数）"
    unmatched = {p["source_table_name"] for p in got if p["match_type"] == "unmatched"}
    assert unmatched == {"完全无关的表", "（2）按坏账准备计提方法分类披露"}, "相似度不到阈值的表出 unmatched"
    for p in got:
        if p["match_type"] == "unmatched":
            assert p["auto"] is False and p["consol_section_id"] == "" and p["confidence"] == 0.0


def test_continuation_target_matches_source_table_after_stripping_suffix():
    """续表目标（映射文件 continuation）：来源表带「（续：…）」后缀也能配上，且只是建议。"""
    cont = {**_target("五-5-3", "续："), "match_type": "continuation",
            "standalone_table_name": "按坏账准备计提方法分类披露（续：上年年末余额）"}
    src = {"targets": [cont], "entities": [
        _entity("A:s", [_table("按坏账准备计提方法分类披露", [["甲", "1"]]),
                        _table("按坏账准备计提方法分类披露（续：上年年末余额）", [["甲", "2"]], ordinal=1)]),
    ]}
    got = table_presets(src)
    matched = [p for p in got if p["match_type"] != "unmatched"]
    assert len(matched) == 1 and matched[0]["match_type"] == "continuation" and matched[0]["auto"] is False
    assert matched[0]["source_table_name"].endswith("（续：上年年末余额）"), "续表条目认到的是带后缀的那张来源表"
    unmatched = [p for p in got if p["match_type"] == "unmatched"]
    assert len(unmatched) == 1 and unmatched[0]["source_table_name"] == "按坏账准备计提方法分类披露", \
        "没有续表目标认领的主表出 unmatched，不静默缺席"


def test_continuation_preferred_over_main_table_for_suffixed_source():
    """主表与续表目标同时存在：带「（续）」后缀的来源表优先配续表条目，而不是被主表 fuzzy 抢走。"""
    cont = {**_target("五-5-3", "续："), "match_type": "continuation",
            "standalone_table_name": "按坏账准备计提方法分类披露（续：上年年末余额）"}
    main = _target("五-5-2", "按坏账准备计提方法分类披露")
    src = {"targets": [main, cont], "entities": [
        _entity("A:s", [_table("按坏账准备计提方法分类披露", [["甲", "1"]]),
                        _table("按坏账准备计提方法分类披露（续：上年年末余额）", [["甲", "2"]], ordinal=1)]),
    ]}
    got = table_presets(src)
    by_sid = {p["consol_section_id"]: p for p in got if p["consol_section_id"]}
    assert by_sid["五-5-2"]["source_table_ordinal"] == 0, "主表认走不带后缀的那张"
    assert by_sid["五-5-3"]["match_type"] == "continuation" and by_sid["五-5-3"]["source_table_ordinal"] == 1
    assert not any(p["match_type"] == "unmatched" for p in got), "主表与续表都配上了，没有遗漏条目"



def test_d1_chapter_continuation_does_not_override_confirmed_or_template():
    cont = {**_target("五-4-3", "按坏账准备计提方法分类披露应收票据（续）",
                     static="按坏账准备计提方法分类披露应收票据（续：期初数）"), "match_type": "chapter"}
    main = _table("按坏账准备计提方法分类披露应收票据", [], ["类别", "期末余额"])
    prior = _table("按坏账准备计提方法分类披露应收票据（续：期初数）", [], ["类别", "期初余额"])
    custom = _table("人工另选期初表", [], ["类别", "期初余额"])
    src = {"targets": [cont], "entities": [_entity("A:s", [main, prior, custom])]}
    result = _by(table_presets(src))[("A:s", "五-4-3")]
    assert (result["source_table_key"], result["match_type"], result["auto"]) == (prior["table_key"], "continuation", False)
    template = [{"consol_section_id": "五-4-3", "source_table_key": custom["table_key"]}]
    assert _by(table_presets(src, template_tables=template))[("A:s", "五-4-3")]["match_type"] == "template"
    confirmed = [{**template[0], "entity_node_key": "A:s"}]
    assert _by(table_presets(src, confirmed=confirmed))[("A:s", "五-4-3")]["match_type"] == "confirmed"
    src["entities"] = [_entity("A:s", [main])]
    assert all(p["match_type"] == "unmatched" for p in table_presets(src))


def test_same_name_uses_unique_period_and_structure_or_exposes_all_candidates():
    target = _target("五-4-2", "分类表", static="分类表", headers=["类别", "期末余额", "坏账准备"])
    wrong = _table("分类表", [], ["类别", "期初余额", "坏账准备"], ordinal=0)
    right = _table("分类表", [], target["headers"], ordinal=1)
    src = {"targets": [target], "entities": [_entity("A:s", [wrong, right])]}
    selected = _by(table_presets(src))[("A:s", "五-4-2")]
    assert selected["source_table_ordinal"] == 1 and selected["auto"]
    wrong["headers"] = right["headers"]
    results = table_presets(src)
    assert {p["source_table_ordinal"] for p in results} == {0, 1}
    assert all(p["match_type"] == "unmatched" and not p["auto"] and "五-4-2" in p["reason"] for p in results)


def test_one_enterprise_multiple_confirmed_tables_reports_conflict_without_overwriting():
    tables = [_table("分类表", [], ordinal=i) for i in range(2)]
    src = {"targets": [_target("五-4-2", "分类表")], "entities": [_entity("A:s", tables)]}
    confirmed = [{"entity_node_key": "A:s", "consol_section_id": "五-4-2", "source_table_key": t["table_key"],
                  "source_table_ordinal": t["ordinal"]} for t in tables]
    results = table_presets(src, confirmed=confirmed)
    assert len(results) == 2
    assert all(p["match_type"] == "unmatched" and "只能对应一张单体表" in p["reason"] for p in results)


def test_confirmed_reference_cannot_silently_move_to_other_chapter():
    found = _table("分类表", [])
    src = {"targets": [_target("五-4-2", "分类表")], "entities": [_entity("A:s", [found])]}
    confirmed = [{"entity_node_key": "A:s", "consol_section_id": "五-4-2", "source_table_key": found["table_key"],
                  "source_table_ordinal": 0, "source_note_section": "八、4"}]
    result = table_presets(src, confirmed=confirmed)
    assert len(result) == 1 and result[0]["match_type"] == "unmatched" and "已有对应失效" in result[0]["reason"]


def test_cross_chapter_reference_collision_is_never_an_effective_mapping():
    from app.services.consol_note_workbench_service import WorkbenchError, _validate_table_mappings
    import pytest

    entity = _entity("A:s", [_table("表", [])])
    entity["sections"].append({**entity["sections"][0], "note_section": "八、6", "section_title": "另一节"})
    src = {"targets": [_target("五-4-2", "表")], "entities": [entity]}
    results = table_presets(src)
    assert {p["source_note_section"] for p in results} == {"八、5", "八、6"}
    assert all(p["match_type"] == "unmatched" and "跨章节" in p["reason"] for p in results)
    with pytest.raises(WorkbenchError) as error:
        _validate_table_mappings(src, [{**results[0], "consol_section_id": "五-4-2", "match_type": "manual"}])
    assert "跨章节" in error.value.detail["problems"][0]["reason"]


def test_unusable_entities_and_no_tables_produce_nothing():
    src = {"targets": [AGING], "entities": [
        _entity("M:s", [], status="missing"),
        _entity("N:s", [], status="found"),
    ]}
    assert table_presets(src) == []


def test_row_presets_exact_merge_total_and_template_priority():
    table = _table("（1）按账龄披露应收账款", [["1年以内", "10"], ["一年以内", "5"], ["1至2年", "3"], ["小计", "18"],
                                         ["合计", "18"]])
    src = {"targets": [AGING], "entities": [_entity("A:s", [table])]}
    mapping = {"entity_node_key": "A:s", "consol_section_id": "五-5-1",
               "source_table_key": table["table_key"], "source_table_ordinal": 0}
    rows = {r["source_label"]: r for r in row_presets(src, [mapping])}
    assert rows["1至2年"]["target_row_id"] == "五-5-1:1" and rows["1至2年"]["auto"]
    assert rows["合计"]["target_row_id"] == "五-5-1:2" and rows["合计"]["auto"]
    assert rows["小计"]["mapping_action"] == "ignore"

    tpl = [{"consol_section_id": "五-5-1", "source_table_key": "按账龄披露应收账款", "source_label": "一年以内",
            "target_row_id": "别的项目里的id", "target_canonical_name": "1年以内", "mapping_action": "map"}]
    rows = {r["source_label"]: r for r in row_presets(src, [mapping], template_rows_mappings=tpl)}
    assert rows["一年以内"]["match_type"] == "template" and rows["一年以内"]["target_row_id"] == "五-5-1:0", \
        "模板目标 id 在当前模板里没有 ⇒ 按目标行名回落"
    assert rows["一年以内"]["mapping_action"] == rows["1年以内"]["mapping_action"] == "map_merge"


def test_row_presets_skip_unbound_template():
    unbound = _target("五-5-10", "（5）前五名")
    table = _table("（5）前五名", [["甲", "1"]])
    src = {"targets": [unbound], "entities": [_entity("A:s", [table])]}
    mapping = {"entity_node_key": "A:s", "consol_section_id": "五-5-10",
               "source_table_key": table["table_key"], "source_table_ordinal": 0}
    assert row_presets(src, [mapping]) == []


def test_normalize_merge_downgrades_single_merge():
    items = [{"entity_node_key": "A", "consol_section_id": "s", "target_row_id": "t", "mapping_action": "map_merge"},
             {"entity_node_key": "B", "consol_section_id": "s", "target_row_id": "t", "mapping_action": "map"}]
    assert [i["mapping_action"] for i in normalize_merge(items)] == ["map", "map"], "跨企业落同一目标不算合并"
