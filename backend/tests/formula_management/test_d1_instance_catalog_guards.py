"""D1 实例公式清单守卫（spec d1-formula-center-instance-driven 任务 5 · R5.2 R5.3）。

公式中心对 D1 读「元数据 × 底稿实例」展开后的清单（``d1_formula_instance.build_entries``）。本文件钉三条：

1. 展开不丢条目：实例里**可见**的表上登记的每条元数据，展开后至少出现一次；不可见表上的条目一条不出；
   展开后条目数 ≥ 可见元数据条数。按可见表现算期望，不写死条数。
2. 稳定 id 唯一：``D1:{表}:{元数据 id}[:{实例键}]``，同一实例内不重复、与 ``stable_id`` 拼法一致；
   实例新增票据种类时，原有条目的 id 不变（只多不改）。
3. 分类白名单：展开后的 ``formula_category`` 仍在 取数 | 计算 | logic_check 内
   （元数据层的白名单见 ``test_d1_formula_meta_gen.test_generated_categories_whitelisted``，这里只看展开后不走样）。
4. 表内显示顺序 = 元数据 ``(表, @order)`` 排序（任务 9 起钉生成物顺序本身，不再对照已退役的手写目录）；
   展开组连续、未识别种类在组尾；顺序不依赖生成物文件里的先后。

与 ``tests/formula_hub/test_d1_formula_instance.py`` 的分工：那边是展开服务的场景单测（固定夹具、对拍前端、
读库替身、降级）；这边是对任意可见表组合 / 任意新增种类都成立的不变量。全表 82 条展开、隐藏 D1-9 / 附注
的定点场景那边已有，不重复。
"""
from __future__ import annotations

import json
import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.routers.wp_surfaced_d1 import D1_SHARED_SHEETS
from app.services.formula_hub import d1_formula_instance as fi
from scripts.gen import gen_d1_formula_meta as gen

WP = "11111111-2222-3333-4444-555555555555"
#: D1_SHEET_LABEL_MAP 的 19 张表 + 页签清册里会出现的非编码页（目录 / 封面）
LABEL_SHEETS = ("D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企")
ALL_SHEETS = frozenset({"directory", "D1", *LABEL_SHEETS})
_ID_RE = re.compile(r"^D1:([^:]+):([a-z0-9]+(?:[.\-][a-z0-9]+)*)(?::([A-Za-z0-9_\-]+))?$")


def _meta() -> list[dict]:
    return fi.load_meta()


def _codes(target: str) -> list[str]:
    return [target]


def _responses(new_kinds: list[str] = ()) -> dict:
    """D1-2 两个固定种类 + 若干新增种类（D1-2 有行 ⇒ D1-1 种类；D1-4 组合行选了该种类 ⇒ D1-4 种类）。"""
    cat = [{"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 100},
           {"rowId": "fixed-commercial", "category": "商业承兑汇票", "priorUnadjusted": 10}]
    portfolio = [{"rowId": "p0", "label": "银行承兑汇票组合", "noteType": "银行承兑汇票", "currentProvision": 1}]
    for i, key in enumerate(new_kinds):
        cat.append({"rowId": f"dynamic-{key}", "category": f"新增票据{key}", "currentIncrease": 1 + i})
        portfolio.append({"rowId": f"p-{key}", "label": f"组合{key}", "noteType": f"新增票据{key}",
                          "currentProvision": 1})
    return {"D1-cat-rows": {"remark": json.dumps(cat, ensure_ascii=False), "conclusion": None},
            "D1-bd-portfolio-rows": {"remark": json.dumps(portfolio, ensure_ascii=False), "conclusion": None}}


def _build(sheets=ALL_SHEETS, new_kinds: list[str] = ()) -> list[dict]:
    snap = fi.InstanceSnapshot(wp_id=WP, sheets=frozenset(sheets), **fi.note_type_facts(_responses(new_kinds)))
    return fi.build_entries(_meta(), snap, sheet_codes_of=_codes)


def _sheet_visible(sheet: str, visible: frozenset[str]) -> bool:
    """条目 id 里的表是否可见：本表可见，或它是共用登记的主表、某个共用别名可见（附注只剩国企版）。"""
    return sheet in visible or any(a in visible for a, t in D1_SHARED_SHEETS.items() if t == sheet)


def assert_no_loss(out: list[dict], visible: frozenset[str]) -> None:
    expected = {e["id"] for e in _meta() if set(e["sheets"]) & visible}
    parsed = [_ID_RE.match(e["id"]) for e in out]
    assert all(parsed), [e["id"] for e, p in zip(out, parsed) if not p]
    got = {p.group(2) for p in parsed}
    missing = sorted(expected - got)
    assert not missing, f"可见表上的元数据条目展开后丢了：{missing}"
    leaked = sorted({e["id"] for e, p in zip(out, parsed) if p.group(2) not in expected
                     or not _sheet_visible(p.group(1), visible)})
    assert not leaked, f"不可见表的条目出现在清单里：{leaked}"
    assert len(out) >= len(expected), (len(out), len(expected))


def assert_ids_stable_unique(out: list[dict]) -> None:
    ids = [e["id"] for e in out]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    assert not dup, f"稳定 id 重复：{dup}"
    for e in out:
        sheet, meta_id, key = _ID_RE.match(e["id"]).groups()
        assert e["id"] == fi.stable_id(sheet, meta_id, e.get("instance_key")), e["id"]
        assert key == e.get("instance_key"), e["id"]


def assert_categories_whitelisted(out: list[dict]) -> None:
    bad = {e["id"]: e["formula_category"] for e in out if e["formula_category"] not in gen.CATEGORIES}
    assert not bad, bad


# ── 1. 展开不丢条目（按可见表现算） ────────────────────────────────────────────


@pytest.mark.parametrize("hidden", [(), *((s,) for s in LABEL_SHEETS), ("附注上市", "附注国企")],
                         ids=lambda h: "none" if not h else "+".join(h))
def test_expansion_keeps_every_visible_entry(hidden):
    visible = ALL_SHEETS - set(hidden)
    out = _build(visible)
    assert_no_loss(out, visible)
    for sheet in hidden:  # 隐藏的表：以它为唯一归属的条目一条不剩
        only_here = {e["id"] for e in _meta() if set(e["sheets"]) <= set(hidden)}
        assert not {_ID_RE.match(e["id"]).group(2) for e in out} & only_here, sheet


def test_expansion_on_meta_with_no_visible_sheet_is_empty():
    assert _build(frozenset({"directory", "D1", "D1A", "D1-14"})) == []  # 只剩「无计算」表


# ── 2. 稳定 id 唯一 / 新增种类只多不改 ─────────────────────────────────────────


def test_stable_ids_unique_and_well_formed():
    for out in (_build(), _build(new_kinds=["lc1", "sc"]), _build(ALL_SHEETS - {"D1-4", "附注上市"}, ["x9"])):
        assert_ids_stable_unique(out)
        assert_categories_whitelisted(out)


def _note_type_meta() -> list[dict]:
    return [e for e in _meta() if e.get("expand") == fi.EXPAND_NOTE_TYPE]


def assert_new_kinds_expanded(out: list[dict], new_kinds: list[str], visible: frozenset[str]) -> None:
    for meta in _note_type_meta():
        for sheet in (s for s in meta["sheets"] if s in visible):
            keys = [e.get("instance_key") for e in out if e["id"].startswith(f"D1:{sheet}:{meta['id']}:")]
            assert keys.count(fi.UNCLASSIFIED_KEY) == 1, (meta["id"], keys)
            want = ["bank", "commercial", *(f"c-{k}" for k in new_kinds)]
            missing = [k for k in want if k not in keys]
            assert not missing, f"{sheet} {meta['id']} 没按新增票据种类展开：缺 {missing}（实有 {keys}）"


def test_new_note_type_expands_every_note_type_entry():
    assert _note_type_meta(), "元数据里没有按票据种类展开的条目，本守卫失去对象"
    out = _build(new_kinds=["lc1", "sc"])
    assert_new_kinds_expanded(out, ["lc1", "sc"], ALL_SHEETS)
    base = {e["id"] for e in _build()}
    assert base < {e["id"] for e in out}, "新增种类后原有条目 id 变了（或没有多出条目）"


# ── 4. 表内显示顺序（钉生成物顺序本身；任务 9 退役手写目录后不再对照手写目录） ─────────────


def _canonical(sheets) -> list[str]:
    out: list[str] = []
    for s in sheets:
        c = D1_SHARED_SHEETS.get(s, s)
        if c not in out:
            out.append(c)
    return out


def _expected_order(visible: frozenset[str]) -> dict[str, list[tuple[str, str]]]:
    """期望顺序（独立于实现现算）：表按 D1_SHEET_LABEL_MAP 业务顺序（D1A, D1-1…D1-16, 附注），表内按元数据
    ``order``；非编码表（附注）落到 D1-1 节点、排在 D1-1 自己的条目之后。返回 ``{row_code: [(表, 元数据 id)]}``。"""
    out: dict[str, list[tuple[str, str]]] = {}
    for sheet in LABEL_SHEETS:
        rows = [e for e in _meta() if sheet in _canonical(e["sheets"])
                and any(s in visible for s in e["sheets"] if D1_SHARED_SHEETS.get(s, s) == sheet)]
        row_code = sheet if re.match(r"^D1-\d+$", sheet) or sheet == "D1A" else "D1-1"
        out.setdefault(row_code, []).extend((sheet, e["id"]) for e in sorted(rows, key=lambda e: e["order"]))
    return {k: v for k, v in out.items() if v}


def assert_display_order(out: list[dict], visible: frozenset[str]) -> None:
    """每个 row_code 内：展开条目折叠回元数据后 = 元数据 (表, order) 排序；展开组连续、未识别种类在组尾。"""
    got: dict[str, list[tuple[str, str]]] = {}
    for e in out:
        _m = _ID_RE.match(e["id"])
        key = (_m.group(1), _m.group(2))
        lst = got.setdefault(e["row_code"], [])
        if lst and lst[-1] == key:
            continue
        assert key not in lst, f"{e['row_code']} 展开组不连续：{key}"
        lst.append(key)
    want = _expected_order(visible)
    bad = {code: {"期望": want.get(code), "实际": got.get(code)} for code in set(want) | set(got)
           if want.get(code) != got.get(code)}
    assert not bad, f"表内顺序与元数据 (表, order) 不符：{json.dumps(bad, ensure_ascii=False, indent=1)}"
    i = 0
    while i < len(out):  # 展开组：种类按实例出现顺序，未识别种类在组尾
        j = i
        while j + 1 < len(out) and out[j + 1].get("instance_key") and out[i].get("instance_key") \
                and out[j + 1]["id"].rsplit(":", 1)[0] == out[i]["id"].rsplit(":", 1)[0]:
            j += 1
        keys = [e.get("instance_key") for e in out[i:j + 1]]
        if keys[0] and fi.UNCLASSIFIED_KEY in keys:
            assert keys[-1] == fi.UNCLASSIFIED_KEY and keys.count(fi.UNCLASSIFIED_KEY) == 1, keys
        i = j + 1


def test_every_meta_entry_has_order():
    """表内顺序只靠 ``@order``：82 条都写了（未写的会殿后、按 id 排，等于没定顺序）。"""
    assert [e["id"] for e in _meta() if e.get("order") is None] == []


@pytest.mark.parametrize("shuffle", ["generated", "reversed", "by_id"])
def test_display_order_follows_meta_order(shuffle):
    """顺序由实现按 ``order`` 排出，不依赖生成物文件里的先后（喂倒序 / 按 id 排的元数据结果不变）。"""
    meta = {"generated": _meta(), "reversed": list(reversed(_meta())),
            "by_id": sorted(_meta(), key=lambda e: e["id"])}[shuffle]
    for visible, kinds in ((ALL_SHEETS, ["lc1", "sc"]), (ALL_SHEETS - {"附注上市", "D1-4"}, [])):
        snap = fi.InstanceSnapshot(wp_id=WP, sheets=frozenset(visible), **fi.note_type_facts(_responses(kinds)))
        assert_display_order(fi.build_entries(meta, snap, sheet_codes_of=_codes), visible)
        assert_display_order(fi.static_entries(meta, sheet_codes_of=_codes), ALL_SHEETS)


def test_display_order_guard_detects_swapped_order():
    """变异自检：两条 D1-5 互换 ``order`` 后、实现若仍按旧顺序出 ⇒ 判据红（钉的是 order，不是文件顺序）。"""
    meta = _meta()
    d15 = [e for e in meta if e["sheets"] == ["D1-5"]]
    assert len(d15) >= 2
    out = fi.static_entries(meta, sheet_codes_of=_codes)
    swapped = {d15[0]["id"]: d15[1]["order"], d15[1]["id"]: d15[0]["order"]}
    mutated = [{**e, "order": swapped.get(e["id"], e["order"])} for e in meta]
    import unittest.mock as um

    with um.patch.object(fi, "load_meta", lambda *_a, **_k: mutated), pytest.raises(AssertionError):
        assert_display_order(out, ALL_SHEETS)


# ── 性质：任意可见表组合 × 任意新增种类 ────────────────────────────────────────

_KINDS = st.lists(st.text(alphabet="abcdefghjkmnpqrstuvwxyz0123456789", min_size=1, max_size=5),
                  max_size=3, unique=True)


@settings(max_examples=5, deadline=None)
@given(hidden=st.sets(st.sampled_from(LABEL_SHEETS), max_size=8), new_kinds=_KINDS)
def test_property_instance_invariants(hidden, new_kinds):
    """**Validates: Requirements 5.2, 5.3** 展开不丢条目、id 唯一稳定、分类白名单、新增种类必出条目。"""
    visible = ALL_SHEETS - hidden
    out = _build(visible, new_kinds)
    assert_no_loss(out, visible)
    assert_ids_stable_unique(out)
    assert_categories_whitelisted(out)
    assert_new_kinds_expanded(out, new_kinds, visible)
    assert {e["id"] for e in _build(visible)} <= {e["id"] for e in out}
