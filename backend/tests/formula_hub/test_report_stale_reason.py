"""报表过期原因四分类（spec formula-explainability-and-operability-closure R2）。

改造前界面只能说「当前定义或计算版本已变化，结果已过期」—— 用户无法判断该去改公式还是直接重新生成。
四类原因（``marked`` / ``calc_version`` / ``definition_hash`` / ``formula_text``）本来就存在于
``is_effectively_stale`` 的分支里，只是没被返回出来。

本文件的关键判据是**等价性**：``is_effectively_stale`` 必须恒等于 ``stale_reason(...) is not None``。
两者若各写一份实现，变异只改一处时守卫会照绿（memory 铁律）。
"""
from __future__ import annotations

import itertools

import pytest

from app.services.report_freshness import (
    CALC_VERSION,
    STALE_REASONS,
    is_effectively_stale,
    row_status,
    stale_reason,
    status_note,
)

#: 生效公式与它的规范化等价写法（``normalize_formula`` 把 None 当空串）
FORMULA = "TB('1001','期末余额')"
OTHER_FORMULA = "TB('1002','期末余额')"
HASH_A = "a" * 64
HASH_B = "b" * 64


def _row(**overrides):
    """一行"完全新鲜"的报表行；用 overrides 制造各类过期。"""
    base = {
        "is_stale": False,
        "calc_version": CALC_VERSION,
        "formula_used": FORMULA,
        "calc_error": None,
        "blank_reason": None,
        "provenance": {"applied_attempt": {"definition_hash": HASH_A}},
    }
    base.update(overrides)
    return base


def test_fresh_row_has_no_reason() -> None:
    """未过期必须返回 None —— 不是空串，也不是 'fresh' 之类的伪类别。"""
    assert stale_reason(_row(), FORMULA, HASH_A) is None
    assert is_effectively_stale(_row(), FORMULA, HASH_A) is False


def test_marked_wins_over_everything() -> None:
    """显式标记优先级最高：即便定义也变了，原因仍是 marked（判定顺序不可乱）。"""
    row = _row(is_stale=True, calc_version=None, formula_used=OTHER_FORMULA)
    assert stale_reason(row, FORMULA, HASH_B) == "marked"


def test_calc_version_mismatch() -> None:
    """计算版本不是当前版本（含存量行的 NULL，D13-A）。"""
    assert stale_reason(_row(calc_version=CALC_VERSION - 1), FORMULA, HASH_A) == "calc_version"
    assert stale_reason(_row(calc_version=None), FORMULA, HASH_A) == "calc_version"


def test_definition_hash_mismatch_beats_formula_text() -> None:
    """有哈希可比时以哈希为准：公式文本一样、其他执行字段变了也算过期。"""
    row = _row()  # formula_used 与生效公式相同
    assert stale_reason(row, FORMULA, HASH_B) == "definition_hash"


def test_formula_text_fallback_for_legacy_rows() -> None:
    """存量行没有定义哈希 ⇒ 退回比较公式文本。"""
    row = _row(provenance=None)
    assert stale_reason(row, OTHER_FORMULA, HASH_A) == "formula_text"
    # 调用方不给哈希时同样走文本比较
    assert stale_reason(_row(), OTHER_FORMULA, None) == "formula_text"


def test_all_reason_codes_have_chinese_labels() -> None:
    """四类都必须有中文；界面直接显示 label，缺一个就会露出裸码。"""
    assert set(STALE_REASONS) == {"marked", "calc_version", "definition_hash", "formula_text"}
    assert all(label and isinstance(label, str) for label in STALE_REASONS.values())


def test_row_status_keeps_existing_keys_and_adds_reason() -> None:
    """既有三个键逐字不变（现有读者零回归），只追加两个原因键。"""
    status = row_status(_row(calc_error="除数为 0", blank_reason="口径不适用"), FORMULA, HASH_B)
    assert status["is_stale"] is True
    assert status["calc_error"] == "除数为 0"
    assert status["blank_reason"] == "口径不适用"
    assert status["stale_reason"] == "definition_hash"
    assert status["stale_reason_label"] == "公式定义已变化"

    fresh = row_status(_row(), FORMULA, HASH_A)
    assert fresh["is_stale"] is False
    assert fresh["stale_reason"] is None and fresh["stale_reason_label"] is None


def test_status_note_includes_reason_and_degrades_gracefully() -> None:
    """导出说明带上原因；旧调用方只给 is_stale 时仍写「已过期」不报错。"""
    note = status_note(row_status(_row(is_stale=True, calc_error="除数为 0"), FORMULA, HASH_A))
    assert note == "已过期（已标记待重算）；计算失败：除数为 0"
    assert status_note({"is_stale": True}) == "已过期"
    assert status_note({"is_stale": False}) == ""


@pytest.mark.parametrize(
    ("marked", "version", "formula_used", "has_provenance", "effective", "digest"),
    list(itertools.product(
        [False, True],                      # is_stale
        [CALC_VERSION, CALC_VERSION - 1, None],
        [FORMULA, OTHER_FORMULA, None],
        [True, False],                      # 行上是否有生成时的定义哈希
        [FORMULA, None],                    # 当前生效公式
        [HASH_A, HASH_B, None],             # 当前生效定义哈希
    )),
)
def test_bool_and_reason_are_equivalent(
    marked: bool, version: int | None, formula_used: str | None,
    has_provenance: bool, effective: str | None, digest: str | None,
) -> None:
    """穷举 216 组输入断言两者等价 —— 这是防「判据写成两份」的核心判据。"""
    row = _row(
        is_stale=marked, calc_version=version, formula_used=formula_used,
        provenance={"applied_attempt": {"definition_hash": HASH_A}} if has_provenance else None,
    )
    reason = stale_reason(row, effective, digest)
    assert is_effectively_stale(row, effective, digest) == (reason is not None)
    assert (reason is None) or reason in STALE_REASONS
