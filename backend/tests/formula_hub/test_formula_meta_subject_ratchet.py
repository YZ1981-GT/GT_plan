# -*- coding: utf-8 -*-
"""公式元数据 ↔ 科目登记 ↔ 实例清单开关 三方棘轮守卫（spec g-cycle-formula-second-tier-closure 波次 2 / R1.2）。

rollout 复盘 P0-①：`FORMULA_INSTANCE_SUBJECTS` 默认串曾漏 E/F/G/H/I/J 系 32 科（走「元数据原样」分支
0 值 0 hint，一路静默到收尾才抓到）——当时的守卫全是子集断言，方向反了就查不出。本守卫做**双向**一致：

1. ``backend/data/formula_meta/*.json`` 文件集合 ↔ ``formula_subjects.SUBJECTS`` 键集合；
2. ``SUBJECTS`` 键集合 ↔ ``Settings.FORMULA_INSTANCE_SUBJECTS`` 默认串（大写去空白后）。

任何一侧多 / 少一个科目都点名报出；新增科目必须三处同批登记。
"""
from __future__ import annotations

from pathlib import Path

from app.core.config import Settings
from app.services.formula_hub.formula_subjects import SUBJECTS

BACKEND = Path(__file__).resolve().parents[2]
META_DIR = BACKEND / "data" / "formula_meta"


def _meta_codes() -> set[str]:
    return {p.stem.upper() for p in META_DIR.glob("*.json")}


def _switch_codes() -> set[str]:
    default = Settings.model_fields["FORMULA_INSTANCE_SUBJECTS"].default
    return {s.strip().upper() for s in default.split(",") if s.strip()}


def test_meta_files_match_subjects() -> None:
    files, subjects = _meta_codes(), set(SUBJECTS)
    assert files == subjects, (
        f"formula_meta 文件与 SUBJECTS 登记不一致："
        f"多文件 {sorted(files - subjects)}，多登记 {sorted(subjects - files)}"
    )


def test_switch_default_matches_subjects() -> None:
    switch, subjects = _switch_codes(), set(SUBJECTS)
    assert switch == subjects, (
        f"FORMULA_INSTANCE_SUBJECTS 默认串与 SUBJECTS 登记不一致："
        f"开关多 {sorted(switch - subjects)}，登记多 {sorted(subjects - switch)}"
    )


def test_g_subjects_all_covered() -> None:
    """G1~G14 全在三个集合里（本 spec 的直接保护对象；防 glob 失效导致前两条空转）。"""
    expected = {f"G{i}" for i in range(1, 15)}
    assert expected <= _meta_codes(), f"formula_meta 缺 G 系文件：{sorted(expected - _meta_codes())}"
    assert expected <= set(SUBJECTS), f"SUBJECTS 缺 G 系登记：{sorted(expected - set(SUBJECTS))}"
    assert expected <= _switch_codes(), f"开关默认串缺 G 系：{sorted(expected - _switch_codes())}"


def test_h_subjects_all_covered() -> None:
    """H1~H10 全在三个集合里（spec h-cycle-formula-second-tier-closure 任务 5.6；防空转）。"""
    expected = {f"H{i}" for i in range(1, 11)}
    assert expected <= _meta_codes(), f"formula_meta 缺 H 系文件：{sorted(expected - _meta_codes())}"
    assert expected <= set(SUBJECTS), f"SUBJECTS 缺 H 系登记：{sorted(expected - set(SUBJECTS))}"
    assert expected <= _switch_codes(), f"开关默认串缺 H 系：{sorted(expected - _switch_codes())}"


def test_i_subjects_all_covered() -> None:
    """I1~I6 全在三个集合里（spec i-cycle-formula-second-tier-closure 波次 5.5；防空转）。"""
    expected = {f"I{i}" for i in range(1, 7)}
    assert expected <= _meta_codes(), f"formula_meta 缺 I 系文件：{sorted(expected - _meta_codes())}"
    assert expected <= set(SUBJECTS), f"SUBJECTS 缺 I 系登记：{sorted(expected - set(SUBJECTS))}"
    assert expected <= _switch_codes(), f"开关默认串缺 I 系：{sorted(expected - _switch_codes())}"


def test_mn_subjects_all_covered() -> None:
    """M1~M10 + N1~N5 全在三个集合里（spec m-n-cycle-formula-second-tier-closure 任务 5.4；防空转）。"""
    expected = {f"M{i}" for i in range(1, 11)} | {f"N{i}" for i in range(1, 6)}
    assert expected <= _meta_codes(), f"formula_meta 缺 M/N 系文件：{sorted(expected - _meta_codes())}"
    assert expected <= set(SUBJECTS), f"SUBJECTS 缺 M/N 系登记：{sorted(expected - set(SUBJECTS))}"
    assert expected <= _switch_codes(), f"开关默认串缺 M/N 系：{sorted(expected - _switch_codes())}"


def test_l_subjects_all_covered() -> None:
    """L1~L8 全在三个集合里（spec l-cycle-formula-second-tier-closure 波次 5.4；防空转）。"""
    expected = {f"L{i}" for i in range(1, 9)}
    assert expected <= _meta_codes(), f"formula_meta 缺 L 系文件：{sorted(expected - _meta_codes())}"
    assert expected <= set(SUBJECTS), f"SUBJECTS 缺 L 系登记：{sorted(expected - set(SUBJECTS))}"
    assert expected <= _switch_codes(), f"开关默认串缺 L 系：{sorted(expected - _switch_codes())}"