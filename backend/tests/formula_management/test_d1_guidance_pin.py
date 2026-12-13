"""GUIDANCE_PIN 变异检验与数字边界用例（spec d1-formula-center-value-and-binding-closure R8，任务 12.1）。

被检判定是 ``test_d1_surfaced_catalog_parity.py`` 的两个纯函数 ``guidance_page_problems``（R8.2）与
``guidance_meta_problems``（R8.3）。放独立文件而不塞进守卫文件：守卫文件只放「现状必须绿」的判据，
变异用例要改内存文本、按登记逐条参数化，与 ``test_d1_surfaced_parity_mutations.py`` 同一分工。

全部进程内完成：页面文本读进内存后改字符串，元数据条目复制后改 formula，绝不写磁盘
（开发服务器热重载读的是磁盘文件）。每条变异先确认未变异时判定为绿。
"""
from __future__ import annotations

import copy
import re

import pytest

from tests.formula_management import test_d1_surfaced_catalog_parity as guard

#: 常数 → 变异值（与原值数字边界不同，避免变异后仍命中）
_MUTATED = {"365": "360", "50%": "60%", "0.005": "0.01"}

_ENTRIES = [(meta_id, file, const) for meta_id, pins in guard.GUIDANCE_PIN.items() for file, const in pins]


def _replace_const(text: str, const: str, new: str) -> str:
    """按数字边界替换全部出现（不碰「1365」这类子串）；一处没换掉即失败，防变异空转假绿。"""
    out, n = re.subn(rf"(?<!\d)(?<!\d\.){re.escape(const)}(?!\.?\d)", new, text)
    assert n, f"文本里找不到常数「{const}」（页面或元数据已改，变异要跟着改）"
    return out


def _texts() -> dict[str, str]:
    return guard._guidance_texts()


def test_every_registered_constant_has_a_mutation():
    assert {c for _, _, c in _ENTRIES} <= set(_MUTATED), "新登记的常数要在 _MUTATED 补变异值"


@pytest.mark.parametrize(("meta_id", "file", "const"), _ENTRIES)
def test_page_constant_changed_turns_red(meta_id, file, const):
    """页面常数改了（如 365 → 360）、元数据没改 ⇒ R8.2 红，点名 id、文件与常数。"""
    pin = {meta_id: [(file, const)]}
    texts = _texts()
    assert guard.guidance_page_problems(pin, texts) == []
    texts[file] = _replace_const(texts[file], const, _MUTATED[const])
    problems = guard.guidance_page_problems(pin, texts)
    assert len(problems) == 1 and meta_id in problems[0] and file in problems[0] and f"「{const}」" in problems[0]


@pytest.mark.parametrize(("meta_id", "file", "const"), _ENTRIES)
def test_meta_constant_changed_turns_red(meta_id, file, const):
    """元数据 formula 的常数改了（如 365 → 360）、页面没改 ⇒ R8.3 红，点名 id、文件与常数。"""
    pin = {meta_id: [(file, const)]}
    meta = copy.deepcopy(guard._meta_by_id())
    assert guard.guidance_meta_problems(pin, meta) == []
    meta[meta_id]["formula"] = _replace_const(meta[meta_id]["formula"], const, _MUTATED[const])
    problems = guard.guidance_meta_problems(pin, meta)
    assert len(problems) == 1 and meta_id in problems[0] and file in problems[0] and f"「{const}」" in problems[0]


@pytest.mark.parametrize(("meta_id", "file", "const"), _ENTRIES)
def test_constant_only_in_comments_turns_red(meta_id, file, const):
    """页面里的常数全换掉、只在三种注释里留着 ⇒ R8.2 红（注释不算页面口径）。"""
    pin = {meta_id: [(file, const)]}
    texts = _texts()
    texts[file] = (_replace_const(texts[file], const, _MUTATED[const])
                   + f"\n// {const}\n/* {const} */\n<!-- {const} -->\n")
    assert guard.guidance_page_problems(pin, texts), "常数只在注释里时守卫没红"


def test_unknown_id_and_missing_file_are_named():
    assert "nope.id" in guard.guidance_meta_problems({"nope.id": [("d1/X.vue", "365")]}, {})[0]
    assert "d1/X.vue" in guard.guidance_page_problems({"a": [("d1/X.vue", "365")]}, {})[0]


@pytest.mark.parametrize(("text", "const", "hit"), [
    ("÷ 365 天", "365", True),
    ("/365。", "365", True),
    ("1365", "365", False),
    ("365.25", "365", False),
    ("3650", "365", False),
    ("质押比例 > 0.5（50%）", "0.5", True),
    ("0.05", "0.5", False),
    ("0.55", "0.5", False),
    ("10.5", "0.5", False),
    ("超过50%时", "50%", True),
    ("150%", "50%", False),
    ("> 0.005 ?", "0.005", True),
    ("0.0055", "0.005", False),
])
def test_constant_matching_respects_digit_boundaries(text, const, hit):
    assert guard.guidance_constant_in(text, const) is hit
