"""Parity_Guard 变异检验：改算式不改标签 ⇒ 守卫必须打红（spec d1-formula-center-value-and-binding-closure R2.5，任务 3.3）。

被检守卫是 ``test_d1_surfaced_catalog_parity.py`` 里的两条用例：

- ``test_pinned_fragments_match_code_and_meta``：前端实现改了算式（求和字段 / 阈值 / 减数）而标签没跟着改 ⇒ 红；
- ``test_formula_pin_covers_candidates``：豁免表加一条已钉 id、或删一条 PIN 而不豁免 ⇒ 红，且问题清单点名该 id。

全部进程内完成：前端文件文本读进内存后改字符串，经替换守卫模块的 ``_read`` 让守卫读到变异文本；
PIN / 豁免表用 ``monkeypatch`` 换模块属性。绝不写磁盘 —— 开发服务器热重载读的是磁盘文件。
每条变异前后都先跑一次未变异的守卫，确认基线绿（变异撤销后守卫恢复绿）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.formula_management import test_d1_surfaced_catalog_parity as guard

_COMPOSABLES = "audit-platform/frontend/src/components/workpaper/composables"

#: (变异名, 仓库根相对文件, 定位锚点, 原片段, 变异片段, 守卫报错里必须出现的元数据 id)
#: 定位锚点 = 原片段之前必须出现的文本：只改锚点之后第一次出现的原片段（例如只改 debitTotal 里的求和字段，
#: 不碰紧随其后的 creditTotal）。
CODE_MUTATIONS = [
    ("debitTotal 求和字段 debitAmount→creditAmount", f"{_COMPOSABLES}/useD1Adjustment.ts",
     "const debitTotal", "parseNum(r.debitAmount)", "parseNum(r.creditAmount)", "d1-5.debit-credit-total"),
    ("isPledgeWarning 阈值 0.5→0.6", f"{_COMPOSABLES}/useD1PledgeCheck.ts",
     "const isPledgeWarning", "pledgeRatio.value > 0.5", "pledgeRatio.value > 0.6", "d1-12.pledge-warning"),
    ("reconDifference 减数 D1-1 原值→净值", f"{_COMPOSABLES}/useD1RelatedPartyCheck.ts",
     "const reconDifference", "summaryRow.value.closingBalance - adjClosingBalance.value",
     "summaryRow.value.closingBalance - adjTotals.value.netTotal.currentAudited", "d1-11.vs-adjudication"),
]


def _mutate(text: str, anchor: str, original: str, mutated: str) -> str:
    """在 ``anchor`` 之后第一次出现的 ``original`` 处替换为 ``mutated``；找不到即失败（防变异空转假绿）。"""
    at = text.find(anchor)
    assert at != -1, f"找不到定位锚点「{anchor}」（代码已改，变异表要跟着改）"
    hit = text.find(original, at)
    assert hit != -1, f"锚点「{anchor}」之后找不到「{original}」（代码已改，变异表要跟着改）"
    return text[:hit] + mutated + text[hit + len(original):]


def _guard_fails(check) -> str:
    """跑守卫用例，返回其报错文本；守卫没红则本用例失败。"""
    with pytest.raises(AssertionError) as exc:
        check()
    return str(exc.value)


@pytest.mark.parametrize(("name", "file", "anchor", "original", "mutated", "meta_id"), CODE_MUTATIONS,
                         ids=["debit-sum-field", "pledge-threshold", "recon-subtrahend"])
def test_code_mutation_turns_pinned_fragment_guard_red(monkeypatch, name, file, anchor, original, mutated, meta_id):
    guard.test_pinned_fragments_match_code_and_meta()  # 基线绿

    target = (guard.REPO / file).resolve()
    real_read = guard._read
    mutated_text = _mutate(real_read(target), anchor, original, mutated)

    def reading_mutant(path: Path) -> str:
        return mutated_text if Path(path).resolve() == target else real_read(path)

    with monkeypatch.context() as m:
        m.setattr(guard, "_read", reading_mutant)
        message = _guard_fails(guard.test_pinned_fragments_match_code_and_meta)
    assert f"[{meta_id}]" in message, f"{name}：守卫红了，但没点名 {meta_id}：\n{message}"
    assert "实现不含" in message, message
    assert real_read(target).find(original, real_read(target).find(anchor)) != -1, "磁盘文件被改了"

    guard.test_pinned_fragments_match_code_and_meta()  # 撤销后恢复绿


def test_exempting_a_pinned_id_turns_coverage_guard_red(monkeypatch):
    guard.test_formula_pin_covers_candidates()  # 基线绿
    pinned_id = "d1-12.pledge-warning"
    assert pinned_id in guard.FORMULA_PIN

    with monkeypatch.context() as m:
        m.setattr(guard, "PIN_EXEMPT", {**guard.PIN_EXEMPT, pinned_id: "变异：已钉住却又登记豁免"})
        message = _guard_fails(guard.test_formula_pin_covers_candidates)
    assert f"PIN_EXEMPT 的 {pinned_id} 已在 FORMULA_PIN 钉住" in message, message

    guard.test_formula_pin_covers_candidates()


def test_dropping_a_pin_without_exemption_names_the_gap(monkeypatch):
    guard.test_formula_pin_covers_candidates()  # 基线绿
    dropped = "d1-5.debit-credit-total"
    candidates = guard.pin_candidates(guard._meta())
    assert dropped in candidates and dropped in guard.FORMULA_PIN and dropped not in guard.PIN_EXEMPT

    remaining = {k: v for k, v in guard.FORMULA_PIN.items() if k != dropped}
    coverage, _ = guard.pin_coverage(candidates, set(remaining), guard.PIN_EXEMPT)
    assert coverage >= guard.PIN_COVERAGE_MIN, "删一条后覆盖率仍应过线：本变异检的是缺口点名，不是覆盖率下限"

    with monkeypatch.context() as m:
        m.setattr(guard, "FORMULA_PIN", remaining)
        message = _guard_fails(guard.test_formula_pin_covers_candidates)
    assert f"{dropped}：含运算的公式既没在 FORMULA_PIN 钉片段" in message, message
    assert "覆盖率" not in message, f"应由缺口点名打红，而不是覆盖率下限：\n{message}"

    guard.test_formula_pin_covers_candidates()
