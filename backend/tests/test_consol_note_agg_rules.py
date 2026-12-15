"""consol_note_agg_rules 纯函数单测（spec consol-note-agg-rules-three-tiers 任务 1）。

覆盖：classify_table_kind 全固定/全浮动/混合/空来源/别名命中；
resolve_scope all/direct/picked 并集去重/差额节点不进/picked 超树检测/空树；
suggest_merge_column 单位列/类型列三变体/空 headers/无命中；
suggest_merge_columns 两档独立/单档/全无/最靠左/与单档薄封装口径一致（复盘①）；
merge_group_key 全半角、空格差异归一、空值。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from app.services.consol_note_agg_rules import (
    EMPTY_GROUP_LABEL,
    classify_table_kind,
    merge_group_key,
    resolve_scope,
    suggest_merge_column,
    suggest_merge_columns,
    unknown_picked_nodes,
)


# ── 轻量树节点（形状与 consol_tree_service.TreeNode 一致，避免拉入 DB 依赖） ──


@dataclass
class Node:
    node_key: str
    kind: str = "data"
    role: str = "subsidiary"
    children: list["Node"] = field(default_factory=list)


def build_tree() -> Node:
    """根（合并户）
    ├─ 子A（子公司） ├─ 差额A（elim） ├─ 叶A1 └─ 叶A2
    ├─ 子B（子公司） └─ 叶B1
    ├─ 差额根（consol_elim）
    ├─ 汇总X（aggregate） └─ 叶X1
    └─ 独立叶C
    """
    return Node("A:consol", kind="aggregate", role="consol", children=[
        Node("A1:subsidiary", children=[
            Node("A1:consol_elim", kind="elim", role="consol_elim"),
            Node("LA1:branch", role="branch"),
            Node("LA2:branch", role="branch"),
        ]),
        Node("B:subsidiary", children=[Node("LB1:branch", role="branch")]),
        Node("A:consol_elim", kind="elim", role="consol_elim"),
        Node("X:parent", kind="aggregate", role="parent", children=[
            Node("LX1:branch", role="branch"),
        ]),
        Node("C:subsidiary"),
    ])


# ── classify_table_kind ──

TPL = [
    {"target_row_id": "r1", "canonical_name": "应收账款", "aliases": ["应收"], "sort_order": 1, "row_type": "data"},
    {"target_row_id": "r2", "canonical_name": "坏账准备", "aliases": [], "sort_order": 2, "row_type": "data"},
    {"target_row_id": "r3", "canonical_name": "合计", "aliases": [], "sort_order": 3, "row_type": "total"},
]


def test_classify_all_fixed():
    """全部来源行命中骨架 ⇒ fixed（骨架有但无来源命中的行仍是固定行）。"""
    out = classify_table_kind(TPL, ["应收账款", "坏账准备"])
    assert out["kind"] == "fixed"
    assert [t["target_row_id"] for t in out["fixed"]] == ["r1", "r2", "r3"]
    assert out["floating"] == []


def test_classify_all_floating():
    """空模板 + 有来源 ⇒ floating。"""
    out = classify_table_kind([], ["行一", "行二"])
    assert out["kind"] == "floating"
    assert out["fixed"] == []
    assert out["floating"] == ["行一", "行二"]


def test_classify_mixed():
    """骨架行命中 + 来源多出 ⇒ mixed。"""
    out = classify_table_kind(TPL, ["应收账款", "某企业专有行"])
    assert out["kind"] == "mixed"
    assert out["floating"] == ["某企业专有行"]
    assert len(out["fixed"]) == 3


def test_classify_empty_sources():
    """空来源：骨架行全是固定行，kind=fixed。"""
    out = classify_table_kind(TPL, [])
    assert out["kind"] == "fixed"
    assert out["floating"] == []
    assert len(out["fixed"]) == 3
    # 模板与来源都空 ⇒ 无浮动行，缺省 fixed（维持现状语义）
    out2 = classify_table_kind([], [])
    assert out2["kind"] == "fixed"


def test_classify_alias_hit_and_normalization():
    """别名命中与 _label_key 归一化（空格/全半角）不算浮动行。"""
    out = classify_table_kind(TPL, ["应收", "合 计", "真浮动行"])
    assert out["floating"] == ["真浮动行"]
    assert out["kind"] == "mixed"


def test_classify_source_row_dict_shape_and_dedup():
    """来源行支持 {label} dict 形状；重复行名只记一次；空行名跳过。"""
    out = classify_table_kind([], [{"label": "行一"}, {"label": "行一"}, "行一", {"label": ""}, None])
    assert out["floating"] == ["行一"]


# ── resolve_scope ──


def test_scope_all_returns_root():
    tree = build_tree()
    assert resolve_scope(tree, {"kind": "all"}) == ["A:consol"]
    # 缺省 / None 按 all
    assert resolve_scope(tree, None) == ["A:consol"]
    assert resolve_scope(tree, {}) == ["A:consol"]


def test_scope_direct_excludes_elim_and_aggregate():
    """直接下属 = 直接子节点里 kind=data 且非差额角色的各自子树数据叶子。"""
    tree = build_tree()
    got = resolve_scope(tree, {"kind": "direct"})
    # 子A（data）→ LA1、LA2（差额A elim 不进）；子B（data）→ LB1；
    # X:parent 是 aggregate 不进；差额根 elim 不进；C 是直接 data 叶子本身
    assert got == ["LA1:branch", "LA2:branch", "LB1:branch", "C:subsidiary"]


def test_scope_picked_union_dedup():
    """picked 多节点并集去重；父节点取整棵子树叶子。"""
    tree = build_tree()
    got = resolve_scope(tree, {"kind": "picked", "node_keys": ["A1:subsidiary", "LB1:branch"]})
    # A1 子树叶子 = LA1、LA2；LB1 本身是叶子
    assert got == ["LA1:branch", "LA2:branch", "LB1:branch"]


def test_scope_picked_unknown_node_preserved():
    """picked 超树节点原样保留在结果里；unknown_picked_nodes 可检测。"""
    tree = build_tree()
    got = resolve_scope(tree, {"kind": "picked", "node_keys": ["GHOST:subsidiary", "C:subsidiary"]})
    assert got == ["GHOST:subsidiary", "C:subsidiary"]
    assert unknown_picked_nodes(tree, {"kind": "picked", "node_keys": ["GHOST:subsidiary", "C:subsidiary"]}) == [
        "GHOST:subsidiary",
    ]
    # 非 picked / 全在树上 ⇒ 空
    assert unknown_picked_nodes(tree, {"kind": "all"}) == []
    assert unknown_picked_nodes(tree, {"kind": "picked", "node_keys": ["C:subsidiary"]}) == []


def test_scope_empty_tree_and_none():
    """空树（None）⇒ 空列表。"""
    assert resolve_scope(None, {"kind": "all"}) == []
    assert resolve_scope(None, {"kind": "picked", "node_keys": ["A:consol"]}) == []
    assert unknown_picked_nodes(None, {"kind": "picked", "node_keys": ["A:consol"]}) == ["A:consol"]
    # 只有根、无子节点 ⇒ direct 为空
    assert resolve_scope(Node("SOLO:consol"), {"kind": "direct"}) == []


def test_scope_unknown_kind_raises():
    with pytest.raises(ValueError):
        resolve_scope(build_tree(), {"kind": "nonsense"})


# ── suggest_merge_column ──


def test_suggest_unit_column():
    assert suggest_merge_column(["项目", "单位名称", "期末余额"]) == {"header": "单位名称", "index": 1}


def test_suggest_type_column_variants():
    """类型 / 性质 / 种类三变体都命中。"""
    assert suggest_merge_column(["项目", "类型", "金额"]) == {"header": "类型", "index": 1}
    assert suggest_merge_column(["项目", "款项性质", "金额"]) == {"header": "款项性质", "index": 1}
    assert suggest_merge_column(["项目", "账龄种类", "金额"]) == {"header": "账龄种类", "index": 1}


def test_suggest_unit_priority_over_type():
    """单位列优先于类型列，与列先后顺序无关。"""
    assert suggest_merge_column(["项目", "类型", "单位名称"]) == {"header": "单位名称", "index": 2}


def test_suggest_none_cases():
    assert suggest_merge_column([]) is None
    assert suggest_merge_column(None) is None
    assert suggest_merge_column(["项目", "期末余额", "期初余额"]) is None
    # 空表头文本不参与
    assert suggest_merge_column(["", "  ", None]) is None


def test_suggest_dict_headers():
    assert suggest_merge_column([{"name": "项目"}, {"name": "单位"}]) == {"header": "单位", "index": 1}


# ── suggest_merge_columns（两档，复盘①单一来源） ──


def test_suggest_columns_two_slots_independent():
    """两档相互独立：单位列与类型列同时命中时各自给出（前端分别可选）。"""
    assert suggest_merge_columns(["项目", "单位名称", "款项性质", "期末余额"]) == {
        "unit": {"header": "单位名称", "index": 1},
        "type": {"header": "款项性质", "index": 2},
    }


def test_suggest_columns_single_slot_and_none():
    """只命中一档时另一档为 None；全无候选 / 空 headers 两档都 None。"""
    assert suggest_merge_columns(["项目", "单位名称"]) == {
        "unit": {"header": "单位名称", "index": 1}, "type": None}
    assert suggest_merge_columns(["项目", "款项性质"]) == {
        "unit": None, "type": {"header": "款项性质", "index": 1}}
    assert suggest_merge_columns(["项目", "期末余额"]) == {"unit": None, "type": None}
    assert suggest_merge_columns([]) == {"unit": None, "type": None}
    assert suggest_merge_columns(None) == {"unit": None, "type": None}


def test_suggest_columns_take_leftmost():
    """同类多列取最靠左一列（与单档口径一致）。"""
    assert suggest_merge_columns(["单位甲", "单位乙", "类型"]) == {
        "unit": {"header": "单位甲", "index": 0}, "type": {"header": "类型", "index": 2}}


def test_suggest_column_wrapper_consistent_with_columns():
    """单档薄封装与两档实现口径一致：单位优先于类型，全无 → None。"""
    for headers in (["项目", "单位名称", "款项性质"], ["项目", "款项性质"], ["项目", "类型"],
                    ["项目", "期末余额"], [], None):
        cols = suggest_merge_columns(headers)
        assert suggest_merge_column(headers) == (cols["unit"] or cols["type"])


# ── merge_group_key ──


def test_merge_group_key_normalization():
    assert merge_group_key("甲 公司") == merge_group_key("甲公司")
    assert merge_group_key("分公司(A)") == merge_group_key("分公司（A）")
    assert merge_group_key("合计：") == merge_group_key("合计")


def test_merge_group_key_empty():
    assert merge_group_key("") == ""
    assert merge_group_key("   ") == ""
    assert merge_group_key(None) == ""
    # 空文本上层归入 EMPTY_GROUP_LABEL 组（不丢弃）
    assert EMPTY_GROUP_LABEL == "（未填单位/类型）"