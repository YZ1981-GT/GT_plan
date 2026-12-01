"""R8 清理脚本的判据（spec formula-explainability-and-operability-closure）。

脚本本体要连库，这里测的是**不连库也能测的那部分**：识别「裸 `'发生额'` 写法」的正则、
白名单形态、错误文本常量。

🔴 为什么非测不可：脚本的第一步是「现行定义里不存在该写法 ⇒ 才允许清残留」。
这个判据在真库上现算结果是 **0**（结构性零），而结构性零最容易是**判据空转**造成的
（正则写错 / 排除条件写宽都会得 0）。所以必须给它配**双向**对照：
裸写法必须命中，四种带期间前缀的合法写法必须都不命中。
"""
from __future__ import annotations

import pytest

from scripts.fix.clear_stale_report_calc_errors import (
    ALLOWED_PROJECTS,
    BARE_COLUMN,
    STALE_ERROR,
)


def flagged(formula: str) -> bool:
    """与脚本里的 SQL ``LIKE '%' || BARE_COLUMN || '%'`` 同口径（纯子串包含）。"""
    return BARE_COLUMN in formula


@pytest.mark.parametrize("formula", [
    "TB('1001','发生额')",
    "TB('1001','发生额') + TB('1002','本期发生额')",  # 同式混用：裸写法仍要被抓出来
    "SUM(TB('6001','发生额'))",
])
def test_bare_column_is_flagged(formula):
    """裸 `'发生额'` 必须命中 —— 否则「现行定义已无此写法」这个前提是空转得出的。

    🔴 第二例（同式混用）是本文件最关键的一条：判据首版写成
    ``裸命中 AND NOT 合法命中``，它按**整串**判定 ⇒ 这一例漏判。
    """
    assert flagged(formula) is True


@pytest.mark.parametrize("formula", [
    "TB('1001','本期发生额')",
    "TB('1001','上期发生额')",
    "TB('1001','本年发生额')",
    "TB('1001','年初发生额')",
    "TB('1001','期末余额')",
    "REPORT('BS-001')",
])
def test_qualified_and_unrelated_columns_are_not_flagged(formula):
    """带期间前缀的是合法列名。真库里有 114 条公式提到「发生额」，判据放宽一点就会把它们全判成违规。"""
    assert flagged(formula) is False


def test_mixed_statement_without_bare_form_is_not_flagged():
    assert flagged("TB('1001','本期发生额') - TB('1001','上期发生额')") is False


def test_error_text_is_matched_exactly_not_fuzzily():
    """脚本按**完全相等**匹配错误文本：模糊匹配会连带清掉别的「未注册」类错误。"""
    assert STALE_ERROR == "公式来源加载失败：TB：列名「发生额」未注册"
    assert "LIKE" not in STALE_ERROR and "%" not in STALE_ERROR


def test_allowlist_is_uuid_keyed_and_all_entries_look_like_test_projects():
    """白名单按 UUID 精确匹配（不用 name LIKE '%测试%'：真实项目也可能取名带「测试」）。

    这里**不是**用名字做判定，只是对白名单自身做一次自检：七个条目都该是测试项目。
    """
    import uuid

    assert len(ALLOWED_PROJECTS) == 7
    for pid, name in ALLOWED_PROJECTS.items():
        uuid.UUID(pid)  # 不是合法 UUID 就抛
        assert "测试" in name, f"白名单里出现了不像测试项目的条目：{pid} {name}"


def test_script_defaults_to_dry_run_and_requires_confirm():
    """`--apply` 必须与 `--confirm` 配对；默认不写库（R8.5）。"""
    import inspect

    from scripts.fix import clear_stale_report_calc_errors as mod

    src = inspect.getsource(mod)
    assert 'ap.add_argument("--apply", action="store_true"' in src
    assert 'ap.add_argument("--confirm", action="store_true"' in src
    # 真正的写库语句只有一处，且带错误文本兜底条件（不会清到别的错误）
    assert src.count("SET calc_error = NULL") == 1
    assert "AND calc_error = :err" in src


def test_script_only_clears_error_text_not_values_or_stale_flag():
    """只清 `calc_error`：这些行确实仍需重新生成，`is_stale` 与金额都不能动。"""
    import inspect

    from scripts.fix import clear_stale_report_calc_errors as mod

    src = inspect.getsource(mod)
    for forbidden in ("is_stale = ", "DELETE FROM financial_report", "SET current_period_amount",
                      "SET amount"):
        assert forbidden not in src, f"脚本不该出现：{forbidden}"
