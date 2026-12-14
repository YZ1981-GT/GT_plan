"""通用公式元数据生成器的性质测试（spec formula-center-generalization-and-coverage 任务 2.2）。

Property 1（生成器配置化等价）：在真实 D1 前端源的基础上随机删文件、插入 / 替换标签块，
通用生成器 ``gen_formula_meta.scan_sources(sources, CONFIGS["D1"])`` 的条目与错误列表，
必须等于改动前扫描器参考副本 ``_gen_d1_formula_meta_ref.scan_sources(sources)``。

参考副本取自基准提交 3dabfe846（见副本文件头），测试运行时不调用 git。
"""
from __future__ import annotations

import dataclasses
import re
from functools import lru_cache
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from scripts.gen import gen_formula_meta as core
from tests.formula_management import _gen_d1_formula_meta_ref as ref

D1 = core.CONFIGS["D1"]
LABELS_REL = "audit-platform/frontend/src/" + D1.sheet_labels_file


@lru_cache(maxsize=1)
def _real_sources() -> tuple[tuple[str, str], ...]:
    return tuple(sorted(core.collect_sources(D1).items()))


@lru_cache(maxsize=1)
def _real_ids() -> tuple[str, ...]:
    return tuple(e["id"] for e in core.scan_sources(dict(_real_sources()), D1).entries)


def _assert_equivalent(sources: dict[str, str]) -> None:
    got = core.scan_sources(sources, D1)
    want = ref.scan_sources(sources)
    assert got.errors == want.errors
    assert got.entries == want.entries


# ── 标签块生成 ────────────────────────────────────────────────────────────────

_WORDS = st.sampled_from(["期初未审", "本期增加", "合计", "abc", "Σ金额", "（审定）", "×", "x1", "−", "÷365"])
_SHEETS = st.sampled_from(["D1A", "D1-2", "D1-4", "D1-9", "附注上市", "附注国企", "D9-9"])  # D9-9 未知表
_CATEGORY = st.sampled_from(["取数", "计算", "logic_check", "校验"])  # 校验 非法
_ORDER = st.sampled_from([None, "10", "20", "0", "1.5"])  # 10/20 易撞表内重复，0/1.5 非法
_EXPAND = st.sampled_from([None, "noteType", "agingSegment", "weekly"])  # weekly 非法
_DECL = st.sampled_from(["export function calcP() {}\n", "const pVal = 1\n", "export default {}\n", ""])


@st.composite
def _tag_block(draw) -> str:
    real = _real_ids()
    entry_id = draw(st.sampled_from(["p.a", "p.b", "Bad_ID", real[0], real[-1]]))  # 真实 id ⇒ 重复 @id
    lines: list[str] = []
    if draw(st.booleans()):
        lines.append("说明文字")
        lines.append("")
    if draw(st.integers(0, 4)) == 0:
        lines.append(f"@{draw(st.sampled_from(['id', 'sheet', 'name']))} orphan")  # 孤立标签
    # 续行拼接：中英边界随机
    formula_parts = draw(st.lists(_WORDS, min_size=1, max_size=3))
    tags = {
        "formula": formula_parts,
        "name": [draw(_WORDS)],
        "category": [draw(_CATEGORY)],
        "sheet": [", ".join(draw(st.lists(_SHEETS, min_size=1, max_size=2)))],
        "id": [entry_id],
    }
    for tag in draw(st.sets(st.sampled_from(core.REQUIRED), max_size=1)):  # 缺必填
        tags.pop(tag)
    order, expand = draw(_ORDER), draw(_EXPAND)
    if order is not None:
        tags["order"] = [order]
    if expand is not None:
        tags["expand"] = [expand]
    if draw(st.booleans()):
        tags["template"] = ["H = B + F", "− G"]
    for tag, parts in tags.items():
        lines.append(f"@{tag} {parts[0]}")
        lines.extend(f"  {p}" for p in parts[1:])
    if draw(st.booleans()):
        lines.append("@param x 其他 JSDoc 标签")
    body = "".join(f" * {ln}\n" if ln else " *\n" for ln in lines)
    eol = draw(st.sampled_from(["\n", "\r\n"]))
    return ("/**\n" + body + " */\n" + draw(_DECL)).replace("\n", eol)


_REPLACE_TAG_RE = re.compile(r"@(category|order|sheet|expand|id) [^\r\n]*")
_REPLACE_VALUE = {
    "category": st.sampled_from(["校验", "取数", "logic_check"]),
    "order": st.sampled_from(["10", "0", "abc"]),
    "sheet": st.sampled_from(["D9-9", "D1-2", "D1A、D1-4"]),
    "expand": st.sampled_from(["weekly", "noteType"]),
    "id": st.sampled_from(["Bad_ID", "p.a"]),
}


def _apply(drop: frozenset[int], inserts: list[tuple[int, int, str]], replaces: list[tuple[int, int, str]]):
    files = dict(_real_sources())
    keys = sorted(files)
    for i in drop:
        files.pop(keys[i % len(keys)], None)
    live = sorted(files)
    for fi, k, value in replaces:
        key = live[fi % len(live)]
        hits = list(_REPLACE_TAG_RE.finditer(files[key]))
        if hits:
            m = hits[k % len(hits)]
            files[key] = files[key][: m.start()] + f"@{m.group(1)} {value}" + files[key][m.end():]
    for fi, line_at, block in inserts:
        key = live[fi % len(live)]
        lines = files[key].split("\n")
        pos = line_at % (len(lines) + 1)
        if key.endswith(".vue"):  # .vue 只扫 <script>，落在外面就挪到 <script> 首行之后
            start = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("<script")), None)
            end = next((i for i, ln in enumerate(lines) if start is not None and i > start and "</script>" in ln), None)
            if start is not None and end is not None and not start < pos <= end:
                pos = start + 1
        files[key] = "\n".join(lines[:pos] + [block] + lines[pos:])
    return files


@st.composite
def _replace_spec(draw) -> tuple[int, int, str]:
    tag = draw(st.sampled_from(sorted(_REPLACE_VALUE)))
    # 值与选中的标签行未必同名：替换只保留行内标签名、换值，非同名值也属合法输入空间
    return draw(st.integers(0, 200)), draw(st.integers(0, 50)), draw(_REPLACE_VALUE[tag])


_ORPHAN_AND_BAD = (
    "/**\n * @id orphan\n * @formula 期初未审\n *   本期增加\n * @name 合计\n * @category 校验\n"
    " * @sheet D9-9\n * @id Bad_ID\n * @expand weekly\n * @order 0\n */\nexport const x = 1\n"
)
_CONTINUATION_OK = (
    "/**\n * @formula 期初未审\n *   本期增加\n *   abc\n * @name 合计\n * @category 计算\n"
    " * @sheet D1-4\n * @id p.cont\n * @order 15\n */\nexport function calcCont() {}\n"
)
_DUP_ORDER = (
    "/**\n * @formula a\n * @name n\n * @category 取数\n * @sheet D1-4\n * @id p.o1\n * @order 10\n"
    " *\n * @formula b\n * @name n\n * @category 取数\n * @sheet D1-4\n * @id p.o2\n * @order 10\n */\nconst o = 1\n"
)


# Feature: formula-center-generalization-and-coverage, Property 1: 生成器配置化等价
@settings(max_examples=5, deadline=None)
@given(
    drop=st.frozensets(st.integers(0, 200), max_size=6),
    inserts=st.lists(st.tuples(st.integers(0, 200), st.integers(0, 5000), _tag_block()), max_size=4),
    replaces=st.lists(_replace_spec(), max_size=3),
)
@example(drop=frozenset(), inserts=[(0, 3, _ORPHAN_AND_BAD)], replaces=[])
@example(drop=frozenset({1, 2}), inserts=[(5, 0, _CONTINUATION_OK), (5, 10**6, _DUP_ORDER)], replaces=[(3, 0, "校验")])
@example(drop=frozenset(), inserts=[], replaces=[(0, 0, "D9-9"), (7, 2, "Bad_ID")])
def test_property_generator_config_equivalence(drop, inserts, replaces):
    """**Validates: Requirements 1.2**"""
    _assert_equivalent(_apply(drop, inserts, replaces))


def test_property_labels_file_missing_equivalent():
    """页签标签表缺失 ⇒ 两边同样报「读不到」且 @sheet 全部不认。"""
    files = dict(_real_sources())
    files.pop(LABELS_REL)
    _assert_equivalent(files)
    assert core.scan_sources(files, D1).errors


# ── 防空转：参考副本不是生产函数 ──────────────────────────────────────────────


def test_reference_is_independent_copy():
    assert ref.scan_sources is not core.scan_sources
    assert ref._join is not core._join and ref._parse_block is not core._parse_block
    assert Path(ref.__file__).resolve().parent == Path(__file__).resolve().parent
    text = Path(ref.__file__).read_bytes().decode("utf-8")
    assert "3dabfe846" in text
    assert "gen_formula_meta" not in text and "from scripts" not in text, "参考副本不得转调生产模块"
    assert ref.scan_sources.__module__ == ref.__name__


def test_real_sources_equivalent_and_nonempty():
    files = dict(_real_sources())
    assert sorted(ref.collect_sources()) == sorted(files), "D1 配置的扫描范围与改动前不一致"
    result = core.scan_sources(files, D1)
    assert result.entries and not result.errors
    _assert_equivalent(files)


# ── 进程内变异：判据能打红 ────────────────────────────────────────────────────


def test_mutation_join_wide_check_detected(monkeypatch):
    ts_index = next(i for i, (k, _) in enumerate(_real_sources()) if k.endswith(".ts"))
    files = _apply(frozenset(), [(ts_index, 0, _CONTINUATION_OK)], [])
    _assert_equivalent(files)
    assert any(e["formula"] == "期初未审本期增加 abc" for e in core.scan_sources(files, D1).entries)
    monkeypatch.setattr(core, "_is_wide", lambda ch: False)  # 中文边界续行也加空格
    with pytest.raises(AssertionError):
        _assert_equivalent(files)


def test_mutation_scan_glob_dropped_detected(monkeypatch):
    cut = dataclasses.replace(D1, scan_globs=D1.scan_globs[1:])
    monkeypatch.setitem(core.CONFIGS, "D1", cut)
    assert sorted(core.collect_sources(core.CONFIGS["D1"])) != sorted(ref.collect_sources())
