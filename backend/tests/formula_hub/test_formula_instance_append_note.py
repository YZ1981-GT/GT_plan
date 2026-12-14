"""实例服务给说明追加后缀（``formula_instance.append_note``）：后缀插到结尾标识符括号组前，
前端 ``splitDescription`` 仍能把这组函数名拆进「实现：…」悬浮（2026-12-14 公式中心说明列修复）。"""
from __future__ import annotations

from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import formula_instance as gfi


def test_append_note_inserts_before_trailing_symbol_group():
    assert gfi.append_note("按种类小计（calcA、calcB）", "D1-4 当前没有认不出票据种类的明细行") == \
        "按种类小计；D1-4 当前没有认不出票据种类的明细行（calcA、calcB）"
    assert gfi.split_trailing_symbols(gfi.append_note("合计（sumAmount）", "后缀")) == ("合计；后缀", ["sumAmount"])


def test_append_note_without_trailing_group_appends_at_end():
    for src in ("原值区块取自明细", "取自明细（经 readX 合并）", "合计（calcA）；已有后缀", ""):
        assert gfi.append_note(src, "后缀") == f"{src}；后缀"


def test_note_type_plugin_keeps_trailing_group_for_unclassified_and_duplicates():
    """D1 票据种类插件：「未识别种类」与同名种类的说明都保留结尾函数名组。"""
    meta = {"id": "d1-1.gross-from-d1-2", "source": "原值区块取自 D1-2（readA、readB）", "expand": "noteType"}
    kinds = fi._disambiguate((fi.NoteKind("c-a1", "信用证"), fi.NoteKind("c-a2", "信用证")))
    snap = fi.InstanceSnapshot(wp_id="w", sheets=frozenset({"D1-1"}), note_kinds=kinds,
                               unclassified={"D1-2": (2, ("甲", "乙"))})
    out = fi.NOTE_TYPE_PLUGIN.instances(meta, "D1-1", snap)
    descs = [i.description for i in out]
    assert descs[0] == "原值区块取自 D1-2；D1-2 有 2 行同为 信用证（readA、readB）"
    assert descs[-1] == "原值区块取自 D1-2；D1-2 有 2 行明细认不出票据种类（甲、乙），未计入按种类取数（readA、readB）"
    assert all(gfi.split_trailing_symbols(d)[1] == ["readA", "readB"] for d in descs)
