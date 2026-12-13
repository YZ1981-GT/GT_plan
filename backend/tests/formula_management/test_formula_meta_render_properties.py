"""通用公式元数据生成器 ``render`` 的往返性质（spec formula-center-generalization-and-coverage C2 / Property 2）。

判据：合法条目列表 render 后按 JSON 解析得回原列表；再 render 字节不变；只用 LF、以单个换行结尾；
真实 ``d1.json`` 的条目 render 后与文件字节完全相同（字段顺序 / 缩进 / ensure_ascii 任一漂移都会红）。
"""
from __future__ import annotations

import json

from hypothesis import given, settings
from hypothesis import strategies as st

from scripts.gen import gen_formula_meta as core

# 含中文、全角符号、引号、反斜杠、换行、制表与 emoji 的文本
_TRICKY = st.sampled_from([
    "期末未审数", "（审定）", "＋−×÷", "“引号”", '"', "'", "\\", "\n", "\r\n", "\t", "😀", "🧾", "a", " ", "%",
])
_TEXT = st.lists(st.one_of(_TRICKY, st.text(max_size=4)), min_size=1, max_size=6).map("".join)
_OPT_TEXT = st.one_of(st.none(), _TEXT)
_SEG = st.from_regex(r"[a-z0-9]{1,6}", fullmatch=True)
_ID = st.lists(_SEG, min_size=1, max_size=4).flatmap(
    lambda segs: st.lists(st.sampled_from([".", "-"]), min_size=len(segs) - 1, max_size=len(segs) - 1).map(
        lambda seps: segs[0] + "".join(s + seg for s, seg in zip(seps, segs[1:]))
    )
)
_SHEET = st.sampled_from(["D1-1", "D1-2", "D1-4", "附注国企", "E1-6"])


@st.composite
def _entry(draw) -> dict:
    values = {
        "id": draw(_ID),
        "sheets": draw(st.lists(_SHEET, min_size=1, max_size=3, unique=True)),
        "order": draw(st.one_of(st.none(), st.integers(min_value=1, max_value=999_999))),
        "name": draw(_TEXT),
        "formula": draw(_TEXT),
        "category": draw(st.sampled_from(core.CATEGORIES)),
        "source": draw(_OPT_TEXT),
        "template_ref": draw(_OPT_TEXT),
        "expand": draw(st.one_of(st.none(), st.sampled_from(["noteType", "agingSegment"]))),
        "symbol": draw(st.one_of(st.none(), st.from_regex(r"[A-Za-z_$][\w$]{0,10}", fullmatch=True))),
        "owner": draw(_OPT_TEXT),
        "file": draw(_OPT_TEXT),
    }
    return {k: values[k] for k in core.FIELDS}


# Feature: formula-center-generalization-and-coverage, Property 2: 元数据渲染往返
@settings(max_examples=5, deadline=None)
@given(st.lists(_entry(), max_size=6))
def test_render_roundtrip(entries: list[dict]) -> None:
    """**Validates: Requirements 1.6**"""
    text = core.render(entries)
    parsed = json.loads(text)
    assert parsed["version"] == core.VERSION
    assert parsed["entries"] == entries
    assert [list(e) for e in parsed["entries"]] == [list(core.FIELDS)] * len(entries)
    assert core.render(parsed["entries"]) == text
    assert "\r" not in text
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_render_reproduces_d1_json_bytes() -> None:
    raw = core.CONFIGS["D1"].output.read_bytes().decode("utf-8")
    entries = json.loads(raw)["entries"]
    assert entries, "d1.json 没有条目"
    assert core.render(entries) == raw
