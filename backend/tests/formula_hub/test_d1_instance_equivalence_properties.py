"""Feature: formula-center-generalization-and-coverage, Property 3: D1 实例清单等价

任意 D1 元数据子集（随机顺序、缺 / 重复 ``order``、多挂表、未知 ``expand``）× 任意实例快照（随机票据种类、同名种类、
未识别行、账龄段、值映射、勾稽映射），通用实例服务 ``formula_instance.build_entries`` 以 D1 配置产出的清单
（经 D1 门面 ``d1_formula_instance.build_entries``、以及直接调用通用函数两条路）等于改动前参考副本
``_d1_formula_instance_ref.build_entries`` 的输出。

* 参考副本取自基准提交 3dabfe846（实例服务 + 值组装 + 值绑定三个文件，见各副本文件头），测试运行时不调用 git；
* 两边用同一份值绑定数据：通用实现的 D1 绑定在用例内钉成参考副本的 ``BINDINGS`` / ``CHECK_BINDINGS``，
  比的是实例服务与值组装逻辑，后续任务给 D1 新增绑定不会让本用例误红；
* 科目改名（D1 → X1，子表 ``D1-n`` → ``X1-n``）后通用实现的输出 = 参考输出按同样规则改名：用来抓「通用代码里
  写死 D1」（D1 自身的等价判不出这类缺陷）。

**Validates: Requirements 2.2**
"""
from __future__ import annotations

import dataclasses
import hashlib
import re
import sys
import types
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import formula_instance as gfi
from app.services.formula_hub import formula_value_bindings as fvb
from app.services.formula_hub.formula_subjects import SUBJECTS
from app.services.formula_hub.value_provenance import wp_value_key
from tests.formula_hub import _d1_formula_instance_ref as ref
from tests.formula_hub import _d1_formula_values_ref as ref_values
from tests.formula_hub import _d1_value_bindings_ref as ref_vb

WP = "wp-p3"
ALT = "X1"
META: tuple[dict[str, Any], ...] = tuple(fi.load_meta())
ALL_SHEETS = tuple(sorted({s for e in META for s in e["sheets"]} | {"D1A", "D1-14", "analysis-hint", "directory"}))
FROZEN = fvb.SubjectBindings(tuple(fvb.Binding(**dataclasses.asdict(b)) for b in ref_vb.BINDINGS),
                             dict(ref_vb.CHECK_BINDINGS))


@contextmanager
def _pinned_bindings() -> Iterator[None]:
    """D1 与改名科目的值绑定钉成参考副本数据（通用视图按登记对象缓存，换对象即重建）。"""
    orig = fvb.subject_bindings
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(fvb, "subject_bindings", lambda s: FROZEN if s in ("D1", ALT) else orig(s))
        yield


# ── 快照：同一份原始事实分别构造参考 / 新实现的快照 ────────────────────────────────


def _kinds(mod, raw_kinds, raw_d14):
    note_kinds = mod._disambiguate(mod.NoteKind(s, label) for s, label in raw_kinds)
    by_slug = {k.slug: k for k in note_kinds}  # 同 note_type_facts：D1-4 小计种类取 D1-2 的消歧结果
    return note_kinds, tuple(by_slug.get(s, mod.NoteKind(s, label)) for s, label in raw_d14)


def _snap_kwargs(mod, case: dict[str, Any], sheets) -> dict[str, Any]:
    note_kinds, d14 = _kinds(mod, case["kinds"], case["d14"])
    return {"wp_id": WP, "sheets": frozenset(sheets), "note_kinds": note_kinds, "d14_note_kinds": d14,
            "unclassified": dict(case["unclassified"]), "aging_segments": tuple(case["aging"]),
            "values": dict(case["values"]), "checks": case["checks"], "checks_at": case["checks_at"]}


def _raw_want(case: dict[str, Any], **kw) -> list[dict[str, Any]]:
    return ref.build_entries(list(case["meta"]), ref.InstanceSnapshot(**_snap_kwargs(ref, case, case["sheets"])), **kw)


def _note_after_source_to_append_note(entries: list[dict[str, Any]], meta) -> list[dict[str, Any]]:
    """有意的行为变化（2026-12-14）：参考副本把「；后缀」接在说明末尾，会把结尾「（函数名）」组挤到中间、前端拆不出；
    现行实现经 ``formula_instance.append_note`` 插到该组前。参考输出按同一规则归一后再比，其余字段仍逐字比。"""
    source = {e["id"]: e["source"] for e in meta}
    out = []
    for e in entries:
        s = source[e["id"].split(":")[2]]
        d = e["formula_description"]
        if d != s and d.startswith(f"{s}；"):
            e = {**e, "formula_description": gfi.append_note(s, d[len(s) + 1:])}
        out.append(e)
    return out


def _want(case: dict[str, Any], **kw) -> list[dict[str, Any]]:
    return _note_after_source_to_append_note(_raw_want(case, **kw), case["meta"])


def _without_hint(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """有意的行为变化（2026-12-15）：没有值的条目新增 ``value_hint``（为什么没有值 / 未识别种类去哪改），参考副本没有这个
    字段 ⇒ 去掉后再逐字比；``value_hint`` 自身的语义由 ``test_formula_values_hint.py`` 钉住。"""
    return [{k: v for k, v in e.items() if k != "value_hint"} for e in entries]


def _assert_d1_equivalent(case: dict[str, Any], *, spec=None) -> None:
    want = _want(case)
    snap = fi.InstanceSnapshot(**_snap_kwargs(fi, case, case["sheets"]))
    with _pinned_bindings():
        via_facade = fi.build_entries(list(case["meta"]), snap)
        direct = gfi.build_entries(spec or SUBJECTS["D1"], list(case["meta"]), snap)
    assert _without_hint(via_facade) == want
    assert _without_hint(direct) == want


# ── 科目改名：D1-n → X1-n ───────────────────────────────────────────────────────


def _to_alt(sheet: str) -> str:
    return re.sub(r"^D1-(\d+)$", ALT + r"-\1", sheet)


def _from_alt(sheet: str) -> str:
    return re.sub(rf"^{ALT}-(\d+)$", r"D1-\1", sheet)


@dataclasses.dataclass(frozen=True)
class _AltNoteType:
    """改名科目的票据种类插件：表名换回 D1 再交给 D1 插件（D1 插件按 ``D1-4`` 判表，属 D1 专有代码）。"""

    name: str = fi.EXPAND_NOTE_TYPE

    def instances(self, meta, sheet, snap):
        return fi.NOTE_TYPE_PLUGIN.instances(meta, _from_alt(sheet), snap)


ALT_NOTE_TYPE = _AltNoteType()


def _alt_spec():
    return dataclasses.replace(SUBJECTS["D1"], code=ALT,
                               expand_plugins=(f"{__name__}:ALT_NOTE_TYPE", SUBJECTS["D1"].expand_plugins[1]))


def _rename_entry(entry: dict[str, Any]) -> dict[str, Any]:
    out = dict(entry)
    parts = out["id"].split(":")
    parts[0], parts[1] = ALT, _to_alt(parts[1])
    out["id"] = ":".join(parts)
    out["row_code"] = _to_alt(out["row_code"])
    out["sheet_codes"] = [_to_alt(c) for c in out["sheet_codes"]]
    return out


def _assert_alt_equivalent(case: dict[str, Any], *, build=None) -> None:
    identity = lambda target: [target]  # noqa: E731 — 改名科目没有 ACNR 别名，两边都不查
    want = [_rename_entry(e) for e in _want(case, sheet_codes_of=identity)]
    meta = [{**e, "sheets": [_to_alt(s) for s in e["sheets"]]} for e in case["meta"]]
    kw = _snap_kwargs(fi, case, [_to_alt(s) for s in case["sheets"]])
    snap = dataclasses.replace(fi.InstanceSnapshot(**kw), subject=ALT)
    with _pinned_bindings():
        got = (build or gfi.build_entries)(_alt_spec(), meta, snap, sheet_codes_of=identity)
    assert _without_hint(got) == want


# ── 生成器 ──────────────────────────────────────────────────────────────────────

_SLUGS = ("bank", "commercial", "c-a1", "c-b2", "c-x9")
_LABELS = ("银行承兑汇票", "商业承兑汇票", "信用证", "信用证", "")  # 两个「信用证」⇒ 同名消歧
_AGING = (("within1", "1年以内"), ("1to2", "1-2年"), ("over3", "3年以上"))
_TWEAKS = ("keep", "keep", "no_order", "dup_order", "extra_sheet", "bogus_expand", "template")


def _value_candidates() -> tuple[str, ...]:
    keys: list[str] = [wp_value_key(WP, "D1-noise-rows", "r1", "amount")]
    for b in ref_vb.BINDINGS:
        if "{k}" in b.row:
            rows = [b.row.format(k=k) for k in (*_SLUGS, "unclassified")]
        elif b.row == ref_vb.EACH_ROW:
            rows = ["r1", "r2", ref_vb.AGGREGATE_ROW]
        else:
            rows = [b.row]
        keys.extend(wp_value_key(WP, b.item, r, b.field) for r in rows)
    return tuple(dict.fromkeys(keys))


VALUE_KEYS = _value_candidates()
CHECK_IDS = (*ref_vb.CHECK_BINDINGS.values(), "d1.prior_adjustment_not_rolled")
_VALUE = st.one_of(st.none(), st.integers(-10**6, 10**6), st.floats(allow_nan=False, allow_infinity=False, width=32))


@st.composite
def _meta(draw) -> tuple[dict[str, Any], ...]:
    out: list[dict[str, Any]] = []
    for i in draw(st.lists(st.integers(0, len(META) - 1), unique=True, min_size=1, max_size=40)):
        e = dict(META[i])
        tweak = draw(st.sampled_from(_TWEAKS))
        if tweak == "no_order":
            e["order"] = None
        elif tweak == "dup_order":
            e["order"] = 10
        elif tweak == "extra_sheet":
            e["sheets"] = [*e["sheets"], draw(st.sampled_from(ALL_SHEETS))]
        elif tweak == "bogus_expand":
            e["expand"] = "weekly"
        elif tweak == "template":
            e["template_ref"] = "H = B + F − G"
        out.append(e)
    return tuple(out)


@st.composite
def _case(draw) -> dict[str, Any]:
    slugs = draw(st.lists(st.sampled_from(_SLUGS), unique=True, max_size=len(_SLUGS)))
    kinds = tuple((s, draw(st.sampled_from(_LABELS))) for s in slugs)
    d14 = tuple(draw(st.lists(st.sampled_from(kinds), unique=True)) if kinds else ())
    if draw(st.booleans()):
        d14 += (("c-only14", "只在 D1-4"),)
    unclassified = {}
    for upstream in draw(st.lists(st.sampled_from(("D1-2", "D1-4")), unique=True)):
        n = draw(st.integers(0, 7))
        unclassified[upstream] = (n, tuple(f"行{j}" for j in range(n)))
    checks = None
    if draw(st.booleans()):
        checks = {c: {"check_id": c, "ok": draw(st.booleans()),
                      "diff": draw(st.one_of(st.none(), st.integers(-500, 500))), "message": ""}
                  for c in draw(st.lists(st.sampled_from(CHECK_IDS), unique=True))}
    meta = draw(_meta())
    # 可见表 = 元数据挂的表去掉一部分 + 无关表（纯随机子集与小元数据子集多半不相交，清单为空）
    hidden = draw(st.frozensets(st.sampled_from(ALL_SHEETS)))
    extra = draw(st.frozensets(st.sampled_from(ALL_SHEETS), max_size=3))
    return {
        "meta": meta,
        "sheets": frozenset(s for e in meta for s in e["sheets"] if s not in hidden) | extra,
        "kinds": kinds, "d14": d14, "unclassified": unclassified,
        "aging": tuple(draw(st.lists(st.sampled_from(_AGING), unique=True))),
        "values": draw(st.dictionaries(st.sampled_from(VALUE_KEYS), _VALUE, max_size=60)),
        "checks": checks, "checks_at": draw(st.sampled_from((None, "2026-12-13T13:10:38+00:00"))),
    }


#: 固定全量用例：全部元数据 × 全部表，含同名种类、只在 D1-4 的种类、未识别行、账龄段、每个候选值键、全部勾稽
FULL_CASE: dict[str, Any] = {
    "meta": META, "sheets": frozenset(ALL_SHEETS),
    "kinds": tuple(zip(_SLUGS, _LABELS)), "d14": (("bank", "银行承兑汇票"), ("c-a1", "信用证"), ("c-only14", "只在 D1-4")),
    "unclassified": {"D1-2": (6, tuple(f"行{j}" for j in range(6))), "D1-4": (0, ())},
    "aging": _AGING, "values": {k: i for i, k in enumerate(VALUE_KEYS)},
    "checks": {CHECK_IDS[0]: {"check_id": CHECK_IDS[0], "ok": False, "diff": 12.5, "message": "x"}},
    "checks_at": "2026-12-13T13:10:38+00:00",
}
#: 无账龄段 / 无种类 / 勾稽读取失败：账龄条目回退 degraded、noteType 只出「未识别种类」
EMPTY_FACTS_CASE: dict[str, Any] = {**FULL_CASE, "kinds": (), "d14": (), "unclassified": {}, "aging": (),
                                    "values": {}, "checks": None, "checks_at": None}


# Feature: formula-center-generalization-and-coverage, Property 3: D1 实例清单等价
@settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(case=_case())
@example(case=FULL_CASE)
@example(case=EMPTY_FACTS_CASE)
def test_property_d1_instance_list_equivalent(case):
    """**Validates: Requirements 2.2**"""
    _assert_d1_equivalent(case)


# Feature: formula-center-generalization-and-coverage, Property 3: D1 实例清单等价（科目改名不变）
@settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(case=_case())
@example(case=FULL_CASE)
def test_property_renamed_subject_equivalent(case):
    """**Validates: Requirements 2.2**"""
    _assert_alt_equivalent(case)


def test_full_case_exercises_expansion_and_values():
    """防空转：全量用例真的展开了种类 / 账龄段、带出了值与勾稽、出了 degraded 条目。"""
    want = _want(FULL_CASE)
    assert any(e.get("instance_key") == "unclassified" for e in want)
    assert any(e.get("instance_key") == "within1" for e in want)
    assert any("（第 1 行）" in e["row_name"] for e in want)
    assert any("current_value" in e for e in want) and any("value_summary" in e for e in want)
    assert any("current_values" in e for e in want) and any("check_status" in e for e in want)
    assert any(e.get("degraded") for e in _want(EMPTY_FACTS_CASE))
    rows = [e["row_code"] for e in want]
    assert rows.index("D1-2") < rows.index("D1-10"), "表序须按编号数值而非字符串"


def test_full_case_note_suffix_keeps_trailing_symbols():
    """后缀位置归一确实生效：参考副本有说明被挤掉结尾标识符组的条目，现行输出这些条目结尾组仍在、正文含后缀。"""
    raw, want = _raw_want(FULL_CASE), _want(FULL_CASE)
    changed = [(r, w) for r, w in zip(raw, want) if r != w]
    assert changed, "全量用例里应有被追加后缀、且说明以标识符组结尾的条目"
    for r, w in changed:
        meta_src = next(e["source"] for e in META if e["id"] == r["id"].split(":")[2])
        assert gfi.split_trailing_symbols(r["formula_description"])[1] == []
        text, symbols = gfi.split_trailing_symbols(w["formula_description"])
        assert symbols == gfi.split_trailing_symbols(meta_src)[1] and symbols
        assert "；" in text and {**r, "formula_description": None} == {**w, "formula_description": None}


# ── 防空转：参考副本不是生产函数 ──────────────────────────────────────────────


_REF_IMPORTS = {
    ref: ("from tests.formula_hub._d1_formula_values_ref import (",
          "from app.services.formula_hub.d1_formula_values import ("),
    ref_values: ("from tests.formula_hub._d1_value_bindings_ref import (",
                 "from app.services.formula_hub.d1_value_bindings import ("),
    ref_vb: None,
}


@pytest.mark.parametrize("mod", list(_REF_IMPORTS), ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_reference_is_verbatim_copy(mod):
    # core.autocrlf=true 且 .gitattributes 未给 eol=lf ⇒ Windows 检出为 CRLF；原文 blob 是 LF，故先 LF 归一
    text = Path(mod.__file__).read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert "3dabfe846" in text
    header, body = text.split("# ---- 以下为原文 ----\n", 1)
    declared = re.search(r"原文 sha256 = ([0-9a-f]{64})", header).group(1)
    swap = _REF_IMPORTS[mod]
    if swap:
        assert body.count(swap[0]) == 1
        body = body.replace(*swap)
    assert hashlib.sha256(body.encode("utf-8")).hexdigest() == declared
    assert "formula_instance import" not in body and "formula_value_bindings" not in body, "参考副本不得转调通用模块"


def test_reference_is_independent():
    assert ref.build_entries is not fi.build_entries and ref._sheet_order is not gfi._sheet_order
    assert ref.attach_values.__module__ == ref_values.__name__
    assert ref_values.bindings_for.__module__ == ref_vb.__name__


# ── 进程内变异：改内存源码文本 exec 成新模块，不写磁盘 ─────────────────────────────


def _mutant(module, old: str, new: str, name: str, mp: pytest.MonkeyPatch) -> types.ModuleType:
    src = Path(module.__file__).read_text("utf-8")
    assert src.count(old) == 1, f"变异靶点须恰好一处：{old!r}"
    mod = types.ModuleType(name)
    mod.__file__ = module.__file__
    mp.setitem(sys.modules, name, mod)  # dataclass 处理注解要按 __module__ 找到模块
    exec(compile(src.replace(old, new), f"<{name}>", "exec"), mod.__dict__)
    return mod


def test_mutation_sheet_order_hardcoded_d1_detected(monkeypatch):
    mut = _mutant(gfi, r'rf"^{re.escape(code)}-(\d+)$"', r'r"^D1-(\d+)$"', "p3_mut_sheet_order", monkeypatch)
    _assert_alt_equivalent(FULL_CASE, build=gfi.build_entries)
    with pytest.raises(AssertionError):
        _assert_alt_equivalent(FULL_CASE, build=mut.build_entries)


def test_mutation_note_type_drops_unclassified_detected(monkeypatch):
    line = ('        out.append(Instance(UNCLASSIFIED_KEY, UNCLASSIFIED_LABEL, _fi.append_note(meta["source"], note),\n'
            '                            has_value=False, hint=unclassified_hint(upstream, count, labels)))\n')
    _mutant(fi, line, "", "p3_mut_note_type", monkeypatch)
    spec = dataclasses.replace(SUBJECTS["D1"], expand_plugins=("p3_mut_note_type:NOTE_TYPE_PLUGIN",
                                                               SUBJECTS["D1"].expand_plugins[1]))
    _assert_d1_equivalent(FULL_CASE)
    with pytest.raises(AssertionError):
        _assert_d1_equivalent(FULL_CASE, spec=spec)
