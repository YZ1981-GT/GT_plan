"""consol_note_agg_apply 纯函数单测（spec consol-note-agg-rules-three-tiers 任务 9）。

覆盖 ``resolve_merge_column`` 口径反转（header 文本为主权威、index 仅辅助，design §7）：
- index 合法但列文本不符 ⇒ None（拦）——本任务核心用例，防模板表头变更后按错列静默归并；
- 文本相符但 index 越界（表头前插了列）⇒ 返回文本定位到的列下标（放行）；
- header 缺失 / 空文本 ⇒ 回退 index 判定（0 <= idx < len(headers) 即认）；
- 重名列取首个匹配；空 headers 无法核对 ⇒ 按 index 兜底不拦；
- ``merge_column_found`` = resolve 非 None 的委托关系。
"""
from __future__ import annotations

from app.services.consol_note_agg_apply import merge_column_found, resolve_merge_column

HEADERS = ["项目名称", "关联方", "期末余额", "期初余额"]


# ── 核心：文本为主权威 ──────────────────────────────────────────────────────


def test_index_valid_but_text_mismatch_is_blocked():
    """index=2 落在 headers 内，但列文本「单位名称」与真实表头不符 ⇒ None（拦）。

    口径反转前的旧实现「index 在范围内即认」会放行并按错列归并——这正是本任务要防的
    「模板表头变更后 index 仍合法但指向别的列」场景。
    """
    assert resolve_merge_column(HEADERS, {"header": "单位名称", "index": 2}) is None
    assert merge_column_found(HEADERS, {"header": "单位名称", "index": 2}) is False


def test_text_matches_but_index_out_of_range_resolves_to_text_position():
    """表头前面插了列 ⇒ index=9 越界，但文本对得上 ⇒ 放行且定位到文本所在列（关联方 = 第 1 列）。"""
    assert resolve_merge_column(HEADERS, {"header": "关联方", "index": 9}) == 1
    # 同一文本在表头后插列的场景：index 已漂移但文本仍定位准确
    assert resolve_merge_column(HEADERS, {"header": "期初余额", "index": 9}) == 3


def test_text_match_returns_text_position_not_stale_index():
    """文本相符时返回**文本定位到的列**（归并与校验用同一下标，不错位）。"""
    # 「关联方」实际在第 1 列；即使存的 index 是 3（指向别的列），也按文本取 1
    assert resolve_merge_column(HEADERS, {"header": "关联方", "index": 3}) == 1


def test_header_not_found_even_index_zero_is_blocked():
    """文本不符时无论 index 是什么都拦（index=0 也不放行）。"""
    assert resolve_merge_column(HEADERS, {"header": "类型", "index": 0}) is None


# ── 回退：header 缺失 / 空 ⇒ index 判定 ─────────────────────────────────────


def test_missing_header_falls_back_to_index():
    assert resolve_merge_column(HEADERS, {"index": 2}) == 2
    assert resolve_merge_column(HEADERS, {}) is None


def test_empty_header_text_falls_back_to_index():
    assert resolve_merge_column(HEADERS, {"header": "  ", "index": 3}) == 3
    # 空文本 + index 越界 ⇒ 拦
    assert resolve_merge_column(HEADERS, {"header": "  ", "index": 9}) is None


def test_invalid_index_falls_back_blocked():
    """header 空且 index 非法（无法解析）⇒ 按 -1 处理 ⇒ 拦。"""
    assert resolve_merge_column(HEADERS, {"header": None, "index": "abc"}) is None


# ── 边界：重名 / 空 headers / 空列名 ────────────────────────────────────────


def test_duplicate_headers_require_unambiguous_match():
    dup = ["金额", "关联方", "关联方", "余额"]
    assert resolve_merge_column(dup, {"header": "关联方", "index": 1}) is None


def test_empty_headers_cannot_verify_column():
    assert merge_column_found([], {"header": "单位名称", "index": 1}) is False
    assert resolve_merge_column(None, {"header": "单位名称", "index": 0}) is None


def test_empty_header_text_in_headers_never_matches_nonempty_want():
    """headers 里有空列名不影响判定：非空 want 不会匹到空列。"""
    with_empty = ["项目名称", "", "关联方"]
    assert resolve_merge_column(with_empty, {"header": "关联方", "index": 9}) == 2
    assert resolve_merge_column(with_empty, {"header": "不存在的列", "index": 0}) is None


def test_dict_headers_supported():
    """headers 为 dict 形状（label/name 等键）同样按 _header_text 归一化比对。"""
    dh = [{"label": "项目名称"}, {"name": "单位名称"}, {"title": "期末余额"}]
    assert resolve_merge_column(dh, {"header": "单位名称", "index": 9}) == 1
    assert resolve_merge_column(dh, {"header": "期末余额", "index": 0}) == 2


# ── 平汇 / 归并 行构造纯函数（任务 11 变异补做：金额求和 / 组序 / 空组占位） ──

from app.services.consol_note_agg_apply import flatten_floating_rows, merge_floating_rows


def _flat_row(entity, label, cols):
    return {"cells": [label] + cols,
            "_agg_provenance": {"entity": entity, "source_label": label, "merged_from": []}}


def test_merge_sums_all_group_members():
    """组内多行金额逐行累加（不是首项、不漏行）。

    归并列 = 第 2 列（行内列号）；金额列 = 第 1、3 列（第 0 列行名、第 2 列归并文本）。
    """
    flattened = [
        _flat_row("A", "行一", ["30", "甲", "20"]),
        _flat_row("B", "行一", ["50", "甲", "40"]),
        _flat_row("A", "行二", ["7", "乙", "3"]),
    ]
    out = merge_floating_rows(flattened, merge_column_index=2, width=4, amount_cols={1, 3})
    assert len(out) == 2  # 行一（A+B 同组值）与行二
    first = out[0]
    assert first["cells"][0] == "甲" and first["cells"][2] == "甲"  # 组值即行身份
    # 30 + 50 = 80（第 1 金额列）；20 + 40 = 60（第 3 金额列）——漏加/取首项都会红
    assert first["cells"][1] == "80.00" and first["cells"][3] == "60.00"
    assert out[1]["cells"][1] == "7.00" and out[1]["cells"][3] == "3.00"
    assert len(first["_agg_provenance"]["merged_from"]) == 2


def test_merge_group_order_is_first_appearance():
    """组序 = 组值首次出现序（稳定），不排序、不按字母。"""
    flattened = [
        _flat_row("A", "行", ["1", "乙"]),
        _flat_row("A", "行", ["2", "甲"]),
        _flat_row("B", "行", ["3", "乙"]),
    ]
    out = merge_floating_rows(flattened, merge_column_index=2, width=3, amount_cols={1})
    assert [item["cells"][0] for item in out] == ["乙", "甲"]
    assert out[0]["cells"][1] == "4.00"  # 乙 = 1 + 3
    assert out[1]["cells"][1] == "2.00"  # 甲 = 2（单行组也成行）


def test_merge_empty_group_key_uses_placeholder_and_sums():
    """空归并键归入「（未填单位/类型）」组、不丢弃；金额照常求和。"""
    flattened = [
        _flat_row("A", "行", ["10", ""]),
        _flat_row("B", "行", ["5", "   "]),
        _flat_row("A", "行", ["1", "甲"]),
    ]
    out = merge_floating_rows(flattened, merge_column_index=2, width=3, amount_cols={1})
    labels = [item["cells"][0] for item in out]
    assert labels == ["（未填单位/类型）", "甲"]  # 空组占位在首现位置
    assert out[0]["cells"][1] == "15.00"
    assert len(out[0]["_agg_provenance"]["merged_from"]) == 2


def test_flatten_copies_amounts_and_provenance():
    """平汇照抄金额不求和；每行溯源带企业标识；行名原样。"""
    entity_rows = [
        ("A:subsidiary", [{"label": "专项奖金", "values": {"1": 30, "2": 20}}]),
        ("B:subsidiary", [{"label": "专项奖金", "values": {"1": 50, "2": 40}}]),
    ]
    out = flatten_floating_rows(entity_rows, width=3, amount_cols={1, 2})
    assert [item["cells"][0] for item in out] == ["专项奖金", "专项奖金"]
    assert out[0]["cells"][1] == "30.00" and out[1]["cells"][1] == "50.00"  # 不求和
    assert [item["_agg_provenance"]["entity"] for item in out] == ["A:subsidiary", "B:subsidiary"]


def test_found_delegates_to_resolve():
    for mc in ({"header": "关联方", "index": 9}, {"header": "单位名称", "index": 2},
               {"index": 2}, {"header": "  ", "index": 9}, {"index": "x"}):
        assert merge_column_found(HEADERS, mc) == (resolve_merge_column(HEADERS, mc) is not None)