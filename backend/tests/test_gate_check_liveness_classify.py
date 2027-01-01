"""门禁活性巡检的离线守卫（spec formula-management-p0-followup-closure R7）：不连库。

真库巡检 ``scripts/check/check_gate_check_liveness.py --check`` 由人在发布前运行（要连共享库）；这里守住
判定逻辑本身和登记表，改坏分类或白名单来源时 CI 就能红。
"""
from __future__ import annotations

import importlib

from scripts.check import check_gate_check_liveness as live


def _classify(produced, **kw):
    base = {"owner": {}, "blocking": set(), "skipped": set(), "ran": {}, "authored": {}, "prepared": {}}
    base.update(kw)
    return live.classify(produced, **base)


def test_six_states():
    owner = {"x1.a": "X1", "x2.a": "X2", "f3.tb_diff": "F3", "x4.a": "X4", "x5.a": "X5", "x6.a": "X6"}
    produced = {"x1.a": 3, "x2.a": 0, "f3.tb_diff": 0, "x4.a": 0, "x5.a": 0, "x6.a": 0}
    got = _classify(produced, owner=owner, blocking=set(owner), skipped={"X2"},
                    ran={"F3": 2, "X4": 2, "X5": 2}, authored={"F3": 1, "X4": 1})
    assert got["state"] == {"x1.a": "produced", "x2.a": "uncovered", "f3.tb_diff": "inputs_missing",
                            "x4.a": "dead", "x5.a": "push_only", "x6.a": "never_ran"}
    assert got["dead_blocking"] == ["x4.a"]
    assert got["missing_required"] == ["f3.tb_diff"]
    assert got["push_only"] == ["x5.a"]
    assert got["never_ran"] == ["x6.a"]


def test_p0_check_with_inputs_ready_but_no_output_is_dead():
    """登记了权威输入的勾稽：输入已齐的项目里从不产出 ⇒ 恒死，哪怕科目级「编制过」为 0。"""
    got = _classify({"f3.tb_diff": 0}, owner={"f3.tb_diff": "F3"}, blocking={"f3.tb_diff"},
                    ran={"F3": 1}, authored={"F3": 0}, prepared={"f3.tb_diff": 1})
    assert got["dead_blocking"] == ["f3.tb_diff"]
    assert got["ready_count"]("f3.tb_diff") == 1


def test_non_blocking_dead_check_does_not_fail_gate():
    got = _classify({"x.a": 0}, owner={"x.a": "X"}, ran={"X": 1}, authored={"X": 1})
    assert got["state"]["x.a"] == "dead" and got["dead_blocking"] == []


def test_rows_put_unproduced_first():
    got = _classify({"b.x": 2, "a.x": 0, "c.x": 0}, owner={"b.x": "B", "a.x": "A", "c.x": "C"})
    assert [cid for cid, _ in got["rows"]] == ["a.x", "c.x", "b.x"]


def test_blocking_sources_and_builders_resolve():
    """白名单来源常量与门禁入口都还在（改名会让巡检静默漏一个循环）。"""
    for module_name, const in live._BLOCKING_SOURCES:
        assert hasattr(importlib.import_module(module_name), const), f"{module_name}.{const}"
    for _prefixes, module_name, build, loader in live._BUILDERS:
        module = importlib.import_module(module_name)
        assert callable(getattr(module, build, None)), f"{module_name}.{build}"
        assert callable(getattr(module, loader, None)), f"{module_name}.{loader}"


def test_every_registered_check_producer_is_covered():
    """有 check_producer 的科目都能找到门禁入口（否则巡检报「未覆盖」，blocking 勾稽无人巡检）。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS

    uncovered = [code for code, subject in SUBJECTS.items()
                 if getattr(subject, "check_producer", None) and live._builder_for(code) == (None, None)]
    assert uncovered == []


def test_blocking_whitelist_ids_are_declared_by_producers():
    """blocking 白名单里的每条 check_id 都由某个科目的产出方声明（白名单写错 id ⇒ 永远不产出、也不报）。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS

    declared = set()
    for code, subject in SUBJECTS.items():
        if getattr(subject, "check_producer", None):
            declared |= set(live._declared_ids(code, str(subject.check_producer)))
    assert live.blocking_ids() - declared == set()


def test_check_inputs_only_name_blocking_checks():
    assert set(live._CHECK_INPUTS) <= live.blocking_ids()
