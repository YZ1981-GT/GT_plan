"""D1 同名票据种类两条边界（修复方案文档第七节观察项，2026-12-14）。

1. 原名本身含「（第 N 行）」：消歧后的名称不得与另一行撞名（展开名称两两不同，撞名时序号继续递增）；
2. 固定类（银行 / 商业承兑汇票）恒在种类清单里，D1-2 没有这一行时不计数：
   「D1-2 有 M 行同为 …」的 M = D1-2 中实际同名的明细行数（旧实现按展开条目数算，多 1）。

性质测试的期望 M 由生成器直接给出（按生成的行数数），不复用被测的计数函数；变异只改内存源码。
"""
from __future__ import annotations

import json
import sys
import types
from collections import Counter
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_formula_instance as fi
from app.services.formula_hub import linkage_d1 as m

BANK, COMMERCIAL = "银行承兑汇票", "商业承兑汇票"
NAMES = [BANK, COMMERCIAL, "信用证", "信用证（第 1 行）", "信用证（第 2 行）", "银行承兑汇票（第 1 行）", "B票"]
META = {"id": "d1-1.gross-from-d1-2", "source": "原值区块取自 D1-2（readA）", "expand": "noteType"}


def _responses(rows: list[dict]) -> dict:
    return {m.CAT_ROWS_KEY: {"remark": json.dumps(rows, ensure_ascii=False), "conclusion": None}}


def _rows(fixed_bank: bool, fixed_commercial: bool, names: list[str]) -> list[dict]:
    rows = [{"rowId": "fixed-bank", "category": BANK, "priorUnadjusted": 1}] if fixed_bank else []
    if fixed_commercial:
        rows.append({"rowId": "fixed-commercial", "category": COMMERCIAL, "priorUnadjusted": 1})
    rows += [{"rowId": f"dynamic-r{i}", "category": n, "currentIncrease": 1} for i, n in enumerate(names)]
    return rows


def _expected_rows(fixed_bank: bool, fixed_commercial: bool, names: list[str]) -> Counter[str]:
    """D1-2 中每个名称实际的明细行数（固定类只在 D1-2 有这一行时计 1）。"""
    want = Counter(names)
    want[BANK] += fixed_bank
    want[COMMERCIAL] += fixed_commercial
    return want


def _check(mod, fixed_bank: bool, fixed_commercial: bool, names: list[str]) -> None:
    kinds = mod.note_type_facts(_responses(_rows(fixed_bank, fixed_commercial, names)))["note_kinds"]
    labels = [k.label for k in kinds]
    assert len(set(labels)) == len(labels), labels  # ① 展开名称两两不同
    want = _expected_rows(fixed_bank, fixed_commercial, names)
    shown = Counter(k.dup_name or k.label for k in kinds)
    for k in kinds:
        if shown[k.dup_name or k.label] < 2:
            assert (k.label, k.dup_total, k.dup_name) == (k.dup_name or k.label, 1, ""), k
            continue
        assert k.dup_name and k.label.startswith(f"{k.dup_name}（第 ") and k.label.endswith(" 行）"), k
        assert k.dup_total == want[k.dup_name], (k, want)  # ② M = D1-2 实际同名行数
        snap = mod.InstanceSnapshot(wp_id="w", sheets=frozenset({"D1-1"}), note_kinds=kinds)
        desc = next(i.description for i in mod.NOTE_TYPE_PLUGIN.instances(META, "D1-1", snap) if i.key == k.slug)
        assert f"D1-2 有 {want[k.dup_name]} 行同为 {k.dup_name}" in (desc or ""), desc


# ── 复现用例 ──────────────────────────────────────────────────────────────────


def test_original_name_with_row_suffix_does_not_collide():
    kinds = (fi.NoteKind("c-a", "信用证（第 1 行）"), fi.NoteKind("c-b", "信用证"), fi.NoteKind("c-c", "信用证"))
    labels = [k.label for k in fi._disambiguate(kinds)]
    assert len(set(labels)) == 3, labels
    assert labels[0] == "信用证（第 1 行）"  # 名称唯一的原样


def test_fixed_class_without_d1_2_row_not_counted():
    """D1-2 只有一行动态「银行承兑汇票」：固定类恒在清单里但 D1-2 没这行 ⇒ M = 1。"""
    kinds = fi.note_type_facts(_responses(_rows(False, False, [BANK])))["note_kinds"]
    dup = [k for k in kinds if k.dup_name == BANK]
    assert [k.slug for k in dup] == ["bank", "c-r0"]
    assert [k.dup_total for k in dup] == [1, 1]
    snap = fi.InstanceSnapshot(wp_id="w", sheets=frozenset({"D1-1"}), note_kinds=kinds)
    descs = [i.description for i in fi.NOTE_TYPE_PLUGIN.instances(META, "D1-1", snap) if i.key in {"bank", "c-r0"}]
    assert descs == ["原值区块取自 D1-2；D1-2 有 1 行同为 银行承兑汇票（readA）"] * 2


def test_fixed_class_with_d1_2_row_counts_both():
    kinds = fi.note_type_facts(_responses(_rows(True, False, [BANK])))["note_kinds"]
    assert [k.dup_total for k in kinds if k.dup_name == BANK] == [2, 2]


# ── 性质 ─────────────────────────────────────────────────────────────────────


@settings(max_examples=5, deadline=None)
@given(st.booleans(), st.booleans(), st.lists(st.sampled_from(NAMES), max_size=8))
@example(False, False, [BANK])
@example(True, True, ["信用证（第 1 行）", "信用证", "信用证", BANK, "银行承兑汇票（第 1 行）"])
@example(False, True, ["信用证（第 2 行）", "信用证", "信用证", "信用证（第 2 行）"])
def test_property_labels_unique_and_m_counts_d1_2_rows(fixed_bank, fixed_commercial, names):
    _check(fi, fixed_bank, fixed_commercial, names)


# ── 进程内变异：改内存源码 exec 成新模块，不写磁盘 ─────────────────────────────


def _mutant(old: str, new: str, name: str, mp: pytest.MonkeyPatch) -> types.ModuleType:
    src = Path(fi.__file__).read_text("utf-8")
    assert src.count(old) == 1, f"变异靶点须恰好一处：{old!r}"
    mod = types.ModuleType(name)
    mod.__file__ = fi.__file__
    mp.setitem(sys.modules, name, mod)
    exec(compile(src.replace(old, new), f"<{name}>", "exec"), mod.__dict__)
    return mod


@pytest.mark.parametrize(("old", "new"), [
    ("            if label not in used:\n", "            if True:\n"),  # 撞名不再跳号
    ("_disambiguate(_kinds_of(categories), _d12_row_counts(responses, categories))",
     "_disambiguate(_kinds_of(categories))"),  # M 回到按展开条目数
], ids=["no-collision-skip", "m-by-entries"])
def test_mutations_detected(monkeypatch, old, new):
    case = (True, False, ["信用证（第 1 行）", "信用证", "信用证"]) if "used" in old else (False, False, [BANK])
    _check(fi, *case)
    mut = _mutant(old, new, f"b1_mut_{abs(hash(old))}", monkeypatch)
    with pytest.raises(AssertionError):
        _check(mut, *case)
