"""附注读取方读当前子表、不读顶层旧镜像（spec trim-review-residual-fixes R1）。

底稿来源章节以 ``sub_table_data`` 为准；顶层 ``name/headers/rows`` 是模板生成时的首表镜像、此后没人刷新。
夹具照真库华氏「八、9 其他应收款」：子表是净额 266,477,730.68，顶层镜像仍是原值 266,734,721.92。
"""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.services.note_content_utils import current_table_view

NET, GROSS, OPEN = 266477730.68, 266734721.92, 232230714.41


def _k1_note() -> dict:
    cols = [{"key": "label", "label": "项目", "is_label": True},
            {"key": "期末余额", "label": "期末余额"}, {"key": "期初余额", "label": "期初余额"}]
    return {
        "_source": "workpaper",
        "name": "其他应收款",
        "headers": ["项目", "期末余额", "期初余额"],
        "rows": [  # 顶层旧镜像（模板生成时）
            {"label": "应收利息", "values": [0, 0]},
            {"label": "应收股利", "values": [0, 0]},
            {"label": "其他应收款项", "values": [GROSS, OPEN]},
            {"label": "合计", "values": [GROSS, OPEN], "is_total": True},
        ],
        "sub_table_data": {
            "坏账准备计提情况": [{"label": "期末余额", "第一阶段": 0}],
            "其他应收款": [{"label": "其他应收款项", "期末余额": NET, "期初余额": OPEN},
                       {"label": "合计", "is_total": True, "期末余额": NET, "期初余额": OPEN}],
        },
        "_sub_table_columns": {
            "坏账准备计提情况": [{"key": "label", "label": "坏账准备", "is_label": True},
                          {"key": "第一阶段", "label": "第一阶段"}],
            "其他应收款": cols,
        },
        "_sub_table_order": ["坏账准备计提情况", "其他应收款"],
        "_validation_rules": [{"preset": "vertical"}],
    }


def test_workpaper_section_top_level_becomes_the_same_named_current_sub_table() -> None:
    raw = _k1_note()
    before = copy.deepcopy(raw)
    view = current_table_view(raw)
    assert view["name"] == "其他应收款"
    assert [r["label"] for r in view["rows"]] == ["其他应收款项", "合计"]
    assert view["rows"][-1]["values"] == [NET, OPEN] and view["rows"][-1]["is_total"]
    assert [t["name"] for t in view["_tables"]] == ["坏账准备计提情况", "其他应收款"]
    assert view["_validation_rules"] == raw["_validation_rules"], "其余字段原样保留"
    assert raw == before, "纯函数：不改入参（不写库）"


def test_no_same_named_table_falls_back_to_the_first_projected_table() -> None:
    raw = _k1_note()
    raw["name"] = None
    assert current_table_view(raw)["name"] == "坏账准备计提情况"


@pytest.mark.parametrize("mutate", [
    lambda td: td.update(_source="template"),          # 非底稿来源：不投影
    lambda td: td.update(sub_table_data={}),           # 底稿来源但没有子表
])
def test_non_workpaper_or_empty_projection_is_returned_unchanged(mutate) -> None:
    raw = _k1_note()
    mutate(raw)
    assert current_table_view(raw) is raw


def test_non_dict_is_returned_unchanged() -> None:
    assert current_table_view(None) is None


# ─── 接入点 ──────────────────────────────────────────────────────────────────


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _Db:
    def __init__(self, rows):
        self.rows = rows

    async def execute(self, *_a, **_k):
        return _Result(self.rows)


@pytest.mark.asyncio
async def test_validation_engine_hands_executors_the_current_view(monkeypatch) -> None:
    from app.services import note_validation_engine as mod

    note = SimpleNamespace(note_section="八、9", table_data=_k1_note())
    engine = mod.NoteValidationEngine(db=_Db([note]))
    captured = {}

    async def _empty(*_a, **_k):
        return {}

    async def _execute_all(project_id, year, *, template_type, context):
        captured["ctx"] = context
        return []

    monkeypatch.setattr(engine, "_load_report_data", _empty)
    monkeypatch.setattr(engine, "_load_tb_data", _empty)
    monkeypatch.setattr(engine, "execute_all", _execute_all)
    await engine.validate_all("00000000-0000-0000-0000-000000000001", 2025)
    rows = captured["ctx"].note_data["八、9"]["rows"]
    assert rows[-1]["values"][0] == NET, "附注校验读当前子表，不读顶层旧镜像"
    prior = captured["ctx"].prior_note_data["八、9"]["rows"]
    assert prior[-1]["values"][0] == NET, "上年章节同口径"


def test_custom_query_note_tables_reads_current_sub_tables() -> None:
    from app.services.custom_query.fetchers.disclosure import note_tables

    tables = {name: rows for name, _h, rows in note_tables("八、9", "soe", _k1_note())}
    assert set(tables) == {"坏账准备计提情况", "其他应收款"}
    assert tables["其他应收款"][-1]["values"][0] == NET


def test_note_linkage_total_reads_current_sub_table() -> None:
    from app.services.wp_note_linkage_service import _extract_note_current_total

    assert float(_extract_note_current_total(current_table_view(_k1_note()))) == NET
    assert float(_extract_note_current_total(_k1_note())) == GROSS, "对照：直接读顶层是旧原值"
