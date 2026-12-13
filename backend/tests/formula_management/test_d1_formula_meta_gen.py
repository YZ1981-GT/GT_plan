"""D1 公式元数据生成物守卫（spec d1-formula-center-instance-driven 任务 1 · R2.1 R2.2 R5.2）。

前端函数旁的 JSDoc 标签是公式文字的唯一来源；``backend/data/formula_meta/d1.json`` 由
``scripts/gen/gen_d1_formula_meta.py`` 扫描生成并入库。判据：

1. 标签无错（必填、分类 / 展开白名单、id 合规、sheet 属于 D1_SHEET_LABEL_MAP）。
2. 生成物与当前扫描结果逐字节一致（改标签文字 / 删标签 / 改分类而没重新生成 ⇒ 红）。
3. id 唯一；分类 ∈ 取数 | 计算 | logic_check；每条至少一张表。
4. 顺序：生成物按「首张表 → @order（未写殿后）→ id」排，@order 表内不重复；改 id 不改变顺序。

另有解析器单测与「在内存里改源码」的变异用例，证明守卫不是恒绿。
"""
from __future__ import annotations

import json
import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts.gen import gen_d1_formula_meta as gen

LABELS_REL = "audit-platform/frontend/src/" + gen.SHEET_LABELS_FILE
ENGINE_REL = "audit-platform/frontend/src/components/workpaper/composables/useD1FormulaEngine.ts"


def _scan() -> gen.ScanResult:
    return gen.scan_sources(gen.collect_sources())


def _generated_text() -> str:
    return gen.OUTPUT_PATH.read_bytes().decode("utf-8")


# ── 1~3：真实前端标签 ↔ 生成物 ────────────────────────────────────────────────


def test_scan_has_no_tag_errors():
    result = _scan()
    assert not result.errors, "\n".join(result.errors)
    assert result.entries, "扫描范围里一条 @formula 都没有，扫描范围或标签写法失效"


def test_generated_file_matches_scan():
    result = _scan()
    assert not result.errors, "\n".join(result.errors)
    expected = gen.render(result.entries)
    actual = _generated_text()
    if actual != expected:
        added, removed, changed = gen.diff_ids(actual, result.entries)
        pytest.fail(
            f"d1.json 与前端标签不一致（新增 {added} / 删除 {removed} / 改动 {changed}），"
            "请运行 python scripts/gen/gen_d1_formula_meta.py --write"
        )


def test_generated_ids_unique():
    ids = [e["id"] for e in json.loads(_generated_text())["entries"]]
    assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})


def test_generated_order_rule():
    """生成物顺序 = (首张表在 D1_SHEET_LABEL_MAP 的位置, @order 未写殿后, id)；@order 表内不重复。"""
    entries = json.loads(_generated_text())["entries"]
    sheet_list = gen.parse_known_sheets(gen.collect_sources()[LABELS_REL])
    keys = [gen.sort_key(e, sheet_list) for e in entries]
    assert keys == sorted(keys), "生成物须按「表 → @order → id」排序"
    seen: dict[tuple[str, int], str] = {}
    for e in entries:
        for s in e["sheets"]:
            if e["order"] is not None:
                assert (s, e["order"]) not in seen, (s, e["order"], seen.get((s, e["order"])), e["id"])
                seen[(s, e["order"])] = e["id"]


def test_generated_categories_whitelisted():
    bad = {e["id"]: e["category"] for e in json.loads(_generated_text())["entries"]
           if e["category"] not in gen.CATEGORIES}
    assert not bad, bad


def test_generated_entries_have_known_sheets():
    known = set(gen.parse_known_sheets(gen.collect_sources()[LABELS_REL]))
    assert known, "读不到 D1_SHEET_LABEL_MAP"
    for e in json.loads(_generated_text())["entries"]:
        assert e["sheets"], f"{e['id']} 没有 sheet"
        assert set(e["sheets"]) <= known, (e["id"], e["sheets"])
        assert list(e) == list(gen.FIELDS), f"{e['id']} 字段顺序 / 集合与约定不符"


def test_check_cli_passes_and_detects_drift(tmp_path, capsys):
    assert gen.main(["--check"]) == 0
    doc = json.loads(_generated_text())
    first = doc["entries"][0]["id"]
    doc["entries"][0]["formula"] += "（漂移）"
    stale = tmp_path / "d1.json"
    stale.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert gen.main(["--check", "--output", str(stale)]) == 2
    assert f"改动：['{first}']" in capsys.readouterr().err


# ── 变异：在内存里改真实源码，守卫必须变红 ────────────────────────────────────


def _mutated_scan(old: str, new: str) -> gen.ScanResult:
    sources = gen.collect_sources()
    text = gen._normalize_newlines(sources[ENGINE_REL])  # 工作树是 CRLF，靶点按 LF 写
    assert text.count(old) == 1, f"变异靶点须恰好出现一次（实际 {text.count(old)} 次）：{old!r}"
    sources[ENGINE_REL] = text.replace(old, new, 1)
    return gen.scan_sources(sources)


def test_mutation_formula_text_is_detected():
    r = _mutated_scan("@formula 票面金额 × 贴现率 × 贴息天数 ÷ 365", "@formula 票面金额 × 贴现率 × 贴息天数 ÷ 360")
    assert not r.errors
    assert gen.render(r.entries) != _generated_text()
    assert gen.diff_ids(_generated_text(), r.entries)[2] == ["d1-9.discount-interest"]


def test_mutation_delete_required_tag_is_detected():
    r = _mutated_scan(" * @category 计算\n * @sheet D1-9\n * @id d1-9.discount-interest",
                      " * @sheet D1-9\n * @id d1-9.discount-interest")
    assert any("@category" in e for e in r.errors), r.errors


def test_mutation_delete_whole_group_is_detected():
    r = _mutated_scan("@formula 票面金额 × 贴现率 × 贴息天数 ÷ 365", "贴息公式（标签已删）")
    assert not r.errors
    assert gen.diff_ids(_generated_text(), r.entries)[1] == ["d1-9.discount-interest"]


@pytest.mark.parametrize("new_category, expect_error", [("logic_check", False), ("校验", True)])
def test_mutation_category_is_detected(new_category, expect_error):
    tail = "\n * @sheet D1-9\n * @id d1-9.discount-interest"
    r = _mutated_scan(" * @category 计算" + tail, f" * @category {new_category}" + tail)
    if expect_error:
        assert any("白名单" in e for e in r.errors), r.errors
    else:
        assert gen.diff_ids(_generated_text(), r.entries)[2] == ["d1-9.discount-interest"]


# ── 解析器单测 ────────────────────────────────────────────────────────────────

_LABELS = "export const D1_SHEET_LABEL_MAP: Record<string, string> = {\n  D1A: 'x',\n  'D1-2': 'x',\n  'D1-4': 'x',\n  附注上市: 'x',\n  附注国企: 'x',\n}\n"


def _scan_text(text: str, name: str = "useD1Demo.ts") -> gen.ScanResult:
    return gen.scan_sources({LABELS_REL: _LABELS, f"audit-platform/frontend/src/x/{name}": text})


def test_parse_multi_group_continuation_and_symbol():
    text = (
        "/**\n * 说明文字，@formula 不在行首不算标签\n *\n"
        " * @formula 期初未审 +\n *   本期增加\n * @name 期末未审\n * @category 计算\n"
        " * @sheet D1-2、D1-4\n * @id d1-2.a\n * @param x 不相干\n"
        " *\n * @formula Σ 金额\n * @name 合计\n * @category logic_check\n * @sheet 附注上市,附注国企\n"
        " * @id note.total\n * @symbol summaryRow\n * @expand agingSegment\n * @template H21\n */\n"
        "export function calcDemo(a: number) { return a }\n"
    )
    r = _scan_text(text)
    assert not r.errors, r.errors
    a, b = r.entries  # 按首张表排序：D1-2 在 附注上市 之前
    assert a["formula"] == "期初未审 + 本期增加" and a["sheets"] == ["D1-2", "D1-4"]
    assert a["symbol"] == "calcDemo" and a["owner"] == "useD1Demo" and a["expand"] is None
    assert b["sheets"] == ["附注上市", "附注国企"] and b["symbol"] == "summaryRow"
    assert b["expand"] == "agingSegment" and b["template_ref"] == "H21"


def test_parse_errors_reported():
    text = (
        "/**\n * @id orphan\n * @formula a\n * @name n\n * @category 计算\n * @sheet D1-9\n"
        " * @id Bad_ID\n * @expand weekly\n * @name dup\n */\nexport const x = 1\n"
    )
    joined = "\n".join(_scan_text(text).errors)
    for needle in ("孤立标签 @id", "D1-9", "Bad_ID", "weekly", "@name 重复"):
        assert needle in joined, (needle, joined)


def test_duplicate_id_across_blocks_and_vue_template_ignored():
    block = "/**\n * @formula a\n * @name n\n * @category 计算\n * @sheet D1A\n * @id d1a.x\n */\nconst a = 1\n"
    vue = f"<template><div @formula=\"go\">/** @formula 模板里不算 */</div></template>\n<script setup lang=\"ts\">\n{block}</script>\n"
    r = gen.scan_sources({
        LABELS_REL: _LABELS,
        "audit-platform/frontend/src/x/A.vue": vue,
        "audit-platform/frontend/src/x/b.ts": block,
    })
    assert len(r.entries) == 1
    assert any("重复" in e for e in r.errors), r.errors


def _group(entry_id: str, sheet: str, order: str | None) -> str:
    tag = f" * @order {order}\n" if order is not None else ""
    return (f"/**\n * @formula f\n * @name {entry_id}\n * @category 计算\n * @sheet {sheet}\n"
            f" * @id {entry_id}\n{tag} */\nexport const v_{re.sub(r'[.-]', '_', entry_id)} = 1\n")


def test_order_tag_sorts_within_sheet_and_unordered_last():
    text = "".join([
        _group("d1-4.zz", "D1-4", "10"), _group("d1-4.aa", "D1-4", "30"), _group("d1-4.mm", "D1-4", "20"),
        _group("d1-4.b-unordered", "D1-4", None), _group("d1-4.a-unordered", "D1-4", None),
        _group("d1-2.late", "D1-2", "90"),
    ])
    r = _scan_text(text)
    assert not r.errors, r.errors
    assert [e["id"] for e in r.entries] == [
        "d1-2.late", "d1-4.zz", "d1-4.mm", "d1-4.aa", "d1-4.a-unordered", "d1-4.b-unordered"]
    # 改 id 不改变顺序：位置只看 @order
    renamed = _scan_text(text.replace("d1-4.zz", "d1-4.zzz-renamed"))
    assert [e["order"] for e in renamed.entries] == [e["order"] for e in r.entries]
    assert [e["id"] for e in renamed.entries][1] == "d1-4.zzz-renamed"


def test_order_tag_errors():
    bad = _scan_text(_group("d1-4.a", "D1-4", "0") + _group("d1-4.b", "D1-4", "1.5"))
    assert sum("不是正整数" in e for e in bad.errors) == 2, bad.errors
    dup = _scan_text(_group("d1-4.a", "D1-4", "10") + _group("d1-4.b", "D1-4", "10")
                     + _group("d1-2.c", "D1-2", "10"))
    assert len(dup.errors) == 1 and "D1-4 表内重复" in dup.errors[0], dup.errors


def test_block_without_formula_ignored():
    assert _scan_text("/**\n * @name 普通 JSDoc\n * @param a x\n */\nfunction f() {}\n").entries == []


_TEXT = st.text(alphabet=st.sampled_from(list("期初未审本期增加减少合计abcXYZ019+−×÷()（）；= ")), min_size=1, max_size=30)


@settings(max_examples=5, deadline=None)
@given(formula=_TEXT, category=st.sampled_from(gen.CATEGORIES), sheets=st.lists(
    st.sampled_from(["D1A", "D1-2", "D1-4", "附注上市"]), min_size=1, max_size=3, unique=True))
def test_property_tag_roundtrip(formula, category, sheets):
    """**Validates: Requirements 2.1, 2.2** 写进标签的公式文字 / 分类 / 表原样进入生成物。"""
    formula = " ".join(formula.split())
    if not formula:
        return
    text = (f"/**\n * @formula {formula}\n * @name n\n * @category {category}\n"
            f" * @sheet {','.join(sheets)}\n * @id d1.p\n */\nexport function f() {{}}\n")
    r = _scan_text(text)
    assert not r.errors, r.errors
    (e,) = r.entries
    assert (e["formula"], e["category"], e["sheets"]) == (formula, category, sheets)
    assert json.loads(gen.render(r.entries))["entries"] == r.entries
