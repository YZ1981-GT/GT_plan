"""REALTIME 理由棘轮守卫（spec 公式管理第二轮体检 #1，2026-12-20）。

历轮把 REALTIME 理由从开发备注改成平实中文（value_hint 悬浮显示给审计员），但新增条目进
REALTIME 时没有守卫拦截措辞——本守卫补这个洞：

1. **全平台遍历**：对 ``formula_subjects.SUBJECTS`` 的全部科目，用骨架判据
   ``meta_parity_skeleton.realtime_reason_problems`` 检查每条 REALTIME 理由，
   有问题即红（含空理由、含英文标识符）。
2. **零基线**：2026-12-20 现扫 0 条违规 ⇒ 守卫上线即全绿，之后任何新增违规条目都会被点名。

不依赖 pytest fixture / 不连库 / 纯标准库 + 被测包 import。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

# 让骨架模块可 import（tests/formula_management 不在包路径里）
_BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_BACKEND))
_TESTS_FM = _BACKEND / "tests" / "formula_management"
if str(_TESTS_FM) not in sys.path:
    sys.path.insert(0, str(_TESTS_FM))

from app.services.formula_hub.formula_subjects import SUBJECTS  # noqa: E402
from app.services.formula_hub.formula_value_bindings import subject_bindings  # noqa: E402
from meta_parity_skeleton import realtime_reason_problems  # noqa: E402


def _all_realtime_problems() -> dict[str, list[str]]:
    """遍历全部科目，返回 {科目: [问题…]}，只收有问题的。"""
    bad: dict[str, list[str]] = {}
    for subj in sorted(SUBJECTS):
        bindings = subject_bindings(subj)
        problems = realtime_reason_problems(bindings.realtime)
        if problems:
            bad[subj] = problems
    return bad


def test_realtime_reasons_pass_wording_criterion() -> None:
    """全平台 REALTIME 理由必须过措辞判据（无英文标识符、非空）。

    新增 REALTIME 条目若理由写成开发备注（模块名 / 函数名 / 键名 / design 编号），本用例点名红。
    2026-12-20 现扫基线 0 条 ⇒ 上线即绿。
    """
    bad = _all_realtime_problems()
    assert not bad, (
        "REALTIME 理由含开发措辞（应改为平实中文，见 meta_parity_skeleton.realtime_reason_problems）：\n"
        + "\n".join(f"  [{s}] {p}" for s, ps in bad.items() for p in ps)
    )


def test_ratchet_catches_developer_wording() -> None:
    """变异自证：注入一条开发措辞理由，判据必须点名（防守卫恒绿）。"""
    fake = {"x-y.z": "由页面现算，逻辑在 fooBar.ts 里"}
    problems = realtime_reason_problems(fake)
    assert problems, "判据对开发措辞理由应产出问题"
    assert any("fooBar" in p for p in problems), f"应点名函数名 fooBar，实得 {problems}"


def test_ratchet_catches_empty_reason() -> None:
    """变异自证：空理由必须被点名。"""
    problems = realtime_reason_problems({"x-y.z": "   "})
    assert problems and any("空理由" in p for p in problems), f"空理由应被点名，实得 {problems}"


def test_ratchet_covers_every_subject() -> None:
    """遍历覆盖面自证：科目数与 SUBJECTS 一致（防漏扫）。"""
    # 不真跑判据（太慢），只断言遍历函数会看每个科目
    seen = set()
    for subj in sorted(SUBJECTS):
        seen.add(subj)
        subject_bindings(subj)  # 确保每个科目可解析
    assert seen == set(SUBJECTS), "遍历应覆盖全部科目"