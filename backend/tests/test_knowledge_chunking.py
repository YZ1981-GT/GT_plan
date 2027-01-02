"""知识文档结构化切块（spec knowledge-retrieval-quality R1）。"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.knowledge_chunking import (
    MAX_CHARS,
    MIN_CHARS,
    PATH_SEP,
    chunk_document,
    find_chunk,
    front_matter_span,
    index_text,
    split_header,
)


def _para(seed: str, n: int) -> str:
    """约 n 字、带句号的正文段落。"""
    unit = f"{seed}复核要点需要逐项核对。"
    return (unit * (n // len(unit) + 1))[:n]


def _covered(text: str, chunks) -> set[int]:
    out: set[int] = set()
    for c in chunks:
        out.update(range(c.start, c.end))
    return out


# ---------------------------------------------------------------------------
# Markdown 标题
# ---------------------------------------------------------------------------


def test_each_section_carries_full_heading_path():
    text = f"# 收入\n## 一、认定\n### 1.1 存在性\n{_para('甲', 300)}\n### 1.2 完整性\n{_para('乙', 300)}\n"
    chunks = chunk_document(text)
    assert [c.heading_path for c in chunks] == [
        ("收入", "一、认定", "1.1 存在性"),
        ("收入", "一、认定", "1.2 完整性"),
    ]
    # 只有标题行的上级节并进了第一个下级节（块从文档开头算起）
    assert chunks[0].start == 0 and chunks[0].body.startswith("# 收入")


def test_small_sibling_sections_merge_under_common_parent():
    text = f"# 货币资金\n## 银行\n{_para('甲', 80)}\n## 现金\n{_para('乙', 80)}\n## 票据\n{_para('丙', 80)}\n"
    chunks = chunk_document(text)
    assert len(chunks) == 1
    assert chunks[0].heading_path == ("货币资金",)
    assert "## 现金" in chunks[0].body and "## 票据" in chunks[0].body


def test_small_section_next_to_large_one_is_not_merged():
    text = f"# 商誉\n## 甲\n{_para('甲', 500)}\n## 乙\n{_para('乙', 60)}\n"
    paths = [c.heading_path for c in chunk_document(text)]
    assert paths == [("商誉", "甲"), ("商誉", "乙")]


def test_long_section_splits_with_overlap_and_no_chunk_exceeds_max():
    text = f"# 应收账款\n## 坏账\n{_para('坏账', 2600)}\n"
    chunks = chunk_document(text)
    assert len(chunks) >= 4
    assert all(c.end - c.start <= MAX_CHARS for c in chunks)
    assert all(c.heading_path == ("应收账款", "坏账") for c in chunks)
    for prev, nxt in zip(chunks, chunks[1:]):
        assert nxt.start < prev.end, "相邻块必须重叠"
        assert prev.end - nxt.start <= 100
    assert _covered(text, chunks) >= {i for i, ch in enumerate(text) if not ch.isspace()}


def test_table_rows_are_never_cut_in_the_middle():
    rows = "\n".join(f"| 科目{i:03d} | {i * 1000} | 说明文字说明文字 |" for i in range(80))
    text = f"# 明细\n| 科目 | 金额 | 说明 |\n|---|---|---|\n{rows}\n"
    chunks = chunk_document(text)
    assert len(chunks) > 1
    for c in chunks:
        for line in c.body.splitlines():
            assert line.startswith("|") or line.startswith("#"), line


def test_code_fence_lines_are_not_headings():
    text = f"# 说明\n```\n# 不是标题\n```\n{_para('甲', 300)}\n"
    assert {c.heading_path for c in chunk_document(text)} == {("说明",)}


def test_markdown_document_ignores_chinese_numbered_lines():
    text = f"# 收入\n#### 1.3 法规依据\n一、企业会计准则\n{_para('甲', 300)}\n（一）审计准则\n{_para('乙', 300)}\n"
    assert {c.heading_path for c in chunk_document(text)} == {("收入", "1.3 法规依据")}


# ---------------------------------------------------------------------------
# 中文结构（无 Markdown 标题的纯文本）
# ---------------------------------------------------------------------------


def test_regulation_text_splits_by_chapter_and_article():
    text = (
        "第一章　总则\n"
        f"第一条　{_para('一', 260)}\n"
        f"第二条　{_para('二', 260)}\n"
        "（一）由其他准则规范的长期股权投资；\n"
        "第二章　确认\n"
        f"第三条 {_para('三', 260)}\n"
    )
    paths = [c.heading_path for c in chunk_document(text)]
    assert paths == [
        ("第一章　总则", "第一条"),
        ("第一章　总则", "第二条"),
        ("第二章　确认", "第三条"),
    ]


def test_plain_report_uses_chinese_outline_headings():
    text = f"一、总体要求\n{_para('甲', 300)}\n（一）范围\n{_para('乙', 300)}\n二、具体程序\n{_para('丙', 300)}\n"
    paths = [c.heading_path for c in chunk_document(text)]
    assert paths == [("一、总体要求",), ("一、总体要求", "（一）范围"), ("二、具体程序",)]


def test_long_numbered_line_is_a_paragraph_not_a_heading():
    line = "一、" + _para("甲", 80)
    text = f"{line}\n{_para('乙', 300)}\n"
    assert all(c.heading_path == () for c in chunk_document(text))


# ---------------------------------------------------------------------------
# YAML 头、块文本、按号取块
# ---------------------------------------------------------------------------


def test_front_matter_is_excluded():
    text = f"---\nsource: https://example.com\nauthority: standard\n---\n# 正文\n{_para('甲', 300)}\n"
    begin = front_matter_span(text)
    assert text[begin:].startswith("# 正文")
    chunks = chunk_document(text)
    assert chunks[0].start >= begin and "authority" not in chunks[0].body


def test_leading_horizontal_rule_is_not_front_matter():
    text = f"---\n{_para('甲', 300)}\n---\n{_para('乙', 300)}\n"
    assert front_matter_span(text) == 0
    assert "甲" in chunk_document(text)[0].body


def test_index_text_round_trips_through_split_header():
    text = f"# 存货\n## 监盘\n{_para('甲', 300)}\n"
    chunk = chunk_document(text)[0]
    rendered = index_text(chunk)
    path, body = split_header(rendered)
    assert path == PATH_SEP.join(("存货", "监盘"))
    assert body == chunk.body
    assert split_header("没有路径的正文") == ("", "没有路径的正文")


def test_find_chunk_by_index_and_out_of_range():
    text = f"# 甲\n{_para('甲', 300)}\n# 乙\n{_para('乙', 300)}\n"
    assert find_chunk(text, 1).heading_path == ("乙",)
    assert find_chunk(text, 2) is None
    assert find_chunk(text, -1) is None
    assert find_chunk("", 0) is None


def test_empty_text_has_no_chunks():
    assert chunk_document("") == ()
    assert chunk_document("  \n\t") == ()


# ---------------------------------------------------------------------------
# PBT：不丢内容、正文即原文切片、长度上限、编号连续
# ---------------------------------------------------------------------------

_LINES = st.sampled_from([
    "# 一级标题", "## 二级标题", "### 三级标题", "#### 四级", "第一章 总则", "第二条 规定",
    "一、总体要求", "（一）范围", "| 科目 | 金额 |", "", "```",
    "短句。", _para("甲", 120), _para("乙", 450), _para("丙", 900),
])


@settings(max_examples=5, deadline=None)
@given(st.lists(_LINES, min_size=1, max_size=40))
def test_chunks_cover_text_and_match_source(lines):
    text = "\n".join(lines)
    chunks = chunk_document(text)
    begin = front_matter_span(text)
    needed = {i for i, ch in enumerate(text) if i >= begin and not ch.isspace()}
    assert _covered(text, chunks) >= needed
    for i, c in enumerate(chunks):
        assert c.index == i
        assert c.start < c.end
        assert c.body == text[c.start:c.end].strip() and c.body
        assert c.end - c.start <= MAX_CHARS
    starts = [c.start for c in chunks]
    assert starts == sorted(starts)


def test_min_chars_constant_is_below_max():
    assert 0 < MIN_CHARS < MAX_CHARS
