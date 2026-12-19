"""告警文字由勾稽派生且不变（spec formula-center-generalization-and-coverage 任务 5.2，Property 7）。

任务 5.1 给 ``CheckResult`` 加了 ``warn``（缺省 True），``disclosure_warnings = warnings_of(disclosure_checks(...))``，
D1 的 Check_Producer 是 ``subject_checks(entries, tb_rows)``。本文件断言：

① 对任意 D1-4 / D1-16 / D1-2 / 审定表人工覆盖组合，``disclosure_warnings`` 与基准提交 3dabfe846 的实现（参考副本
   ``_d1_disclosure_extract_ref_3dabfe846``，原样拷出）逐字相同，且等于 ``warnings_of(disclosure_checks(...))``；
   ``subject_checks`` 派生的告警同样不变；
② 勾稽列表里混入 ``warn=False`` 的项（对不上也一样）不进告警；
③ 对任意勾稽列表，``warnings_of`` = ``warn`` 为真（缺省为真）且 ``ok`` 为假的项的说明，次序不变。

有意的行为变化归一（2026-12-15 用户拍板 D-3，参考副本保持 verbatim 不改）：有明细的票据种类审定表未审数跟随明细
（``linkage_d1.detail_slugs`` / ``follows_detail``），人工未审存储值被现行实现忽略、参考副本旧 ``_display`` 照收 ⇒
:func:`_without_d3_unadj_overlaps` 先把审定表行里「有明细种类」的人工未审两格（及其快照）删掉再对拍，两侧口径归一，
其余字段仍逐字比。先例：``test_d1_instance_equivalence_properties._note_after_source_to_append_note``、
``test_d1_value_sources_superset_properties`` 的 D-3 登记注记。

变异：:func:`test_mutation_warn_filter_removed_turns_red` 进程内把 ``warnings_of`` 源码里的 ``warn`` 判定去掉
（只改内存文本、重新编译），同一组性质必须打红。

**Validates: Requirements 4.2, 9.3**
"""
from __future__ import annotations

import inspect
import json
import types

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_disclosure_extract as dx
from tests.formula_hub import _d1_disclosure_extract_ref_3dabfe846 as ref
from tests.formula_hub.test_d1_disclosure_checks_properties import EXAMPLES, WRITEOFF_MISMATCH, _checklist

# ── 生成器 ──────────────────────────────────────────────────────────────────

_amount = st.integers(min_value=-1_000_000, max_value=1_000_000).map(lambda c: c / 100)


@st.composite
def _check(draw, warn: object = "any"):
    """一项勾稽：``warn`` 缺省（不给键）/ True / False；``warn="any"`` 时三者任取。"""
    c = {"check_id": draw(st.sampled_from(["d1.c_new", "d2.tb_gap", "d1.provision_gap"])), "ok": draw(st.booleans()),
         "diff": draw(_amount), "message": draw(st.text(min_size=1, max_size=12))}
    choice = draw(st.sampled_from(["absent", True, False])) if warn == "any" else warn
    if choice != "absent":
        c["warn"] = choice
    return c


#: 对不上但 ``warn=False`` 的新增勾稽（本 spec 新增勾稽的形态）
SILENT_GAP = {"check_id": "d1.c_new", "ok": False, "diff": 12.5, "message": "新增勾稽对不上但不告警", "warn": False}


def _has_category_amount(raw) -> bool:
    """D1-2 行有非零录入金额（同 ``linkage_d1._has_category_amount`` 口径：gross 侧「有明细」判据）。"""
    return any(abs(dx.m._n(raw.get(f))) > 0.005 for f in dx.m._CAT_INPUT_FIELDS)


def _bd_has_detail(raw) -> bool:
    """D1-4 行是非零明细行（同 ``_classify_bad_debt_rows`` 跳过判据：六列全在容差内不算明细）。"""
    return any(abs(dx.m._n(dx.m.bad_debt_row_amounts(raw)[f])) > 0.005 for f in dx.m._NOTETYPE_FIELDS)


def _without_d3_unadj_overlaps(responses: dict) -> dict:
    """有意的行为变化归一（2026-12-15 用户拍板 D-3 等，参考副本保持 verbatim 不改）：把审定表 ``D1-adj-rows`` 里
    落入「两侧口径分叉区」的人工覆盖整行删掉，使旧口径（参考副本）与新口径（生产）产出恒同。

    生成器的行 rowId（``bd-bank`` / ``bd-commercial`` / ``gross-bank`` / ``bd-c-fin``）与审定表行 rowId
    （``fixed-bank`` / ``fixed-commercial`` / D1-2 动态行）对不上 ⇒ 生产 ``adjudication_totals`` 走 ``_row_amounts``
    兜底（不认识这些行、人工值不进审定表），参考副本 ``_merged`` 按 ``f"{section}-{slug}"`` 找行时 ``bd-commercial``
    恰好命中 fixed 商业承兑行 ⇒ 照收人工值 ⇒ ``provision_gap`` 一侧多报。整行删（而不是删某几格）是因为两侧对
    「哪些行存在」的认知本身分叉，删格归不回去；审定表人工覆盖也不是本性质要保护的对象（性质 ② 的 ``warn=False``
    混入不依赖它）。``prior_adjustment`` / ``writeoff`` 一致项的口吻分叉由 ``_assert_responses`` 的「一致项只比说明
    以外字段」豁免覆盖，不在本函数处理。"""
    out = {k: dict(v) for k, v in responses.items()}
    adj = dx.m._json_array(out, dx.m.ADJ_ROWS_KEY)
    kept = [r for r in adj if not (isinstance(r, dict)
            and str(r.get("rowId") or "").split("-", 1)[0] in ("gross", "bd"))]
    out[dx.m.ADJ_ROWS_KEY] = {"remark": json.dumps(kept, ensure_ascii=False), "conclusion": None}
    return out


# ── 性质 ────────────────────────────────────────────────────────────────────


def _assert_responses(responses: dict, silent: list[dict]) -> None:
    responses = _without_d3_unadj_overlaps(responses)
    expected = ref.disclosure_warnings(responses)  # 基准实现
    checks = dx.disclosure_checks(responses)
    # 勾稽本身未变（新增的 warn 键缺省不写）。一致项的说明不进告警，期初调整一致时已改成平实口吻（参考副本仍是
    # 旧的告警口吻）⇒ 一致项只比说明以外的字段；不一致项连说明逐字比对
    ref_checks = ref.disclosure_checks(responses)
    assert [{**c, "message": None} if c["ok"] else c for c in checks] == \
        [{**c, "message": None} if c["ok"] else c for c in ref_checks]
    assert dx.disclosure_warnings(responses) == expected  # ① 逐字不变
    assert dx.warnings_of(checks) == expected  # ① 由勾稽派生
    entries = {k: v["remark"] for k, v in responses.items()}
    assert dx.warnings_of(dx.subject_checks(entries, None)) == expected  # ① Check_Producer 派生同一告警
    assert dx.warnings_of(checks + silent) == expected  # ② warn=False 的项不进告警


def _assert_checks(checks: list[dict]) -> None:
    want = [c["message"] for c in checks if c["ok"] is False and c.get("warn") is not False]
    assert dx.warnings_of(checks) == want  # ③


# Feature: formula-center-generalization-and-coverage, Property 7: 告警文字由勾稽派生且不变
@settings(max_examples=5, deadline=None)
@example(responses=WRITEOFF_MISMATCH, silent=[SILENT_GAP])
@example(responses=EXAMPLES[2], silent=[SILENT_GAP, {**SILENT_GAP, "ok": True}])
@example(responses={}, silent=[SILENT_GAP])
@given(responses=_checklist(), silent=st.lists(_check(warn=False), max_size=3))
def test_disclosure_warnings_derived_and_unchanged(responses, silent):
    _assert_responses(responses, silent)


# Feature: formula-center-generalization-and-coverage, Property 7: 告警文字由勾稽派生且不变
@settings(max_examples=5, deadline=None)
@example(checks=[SILENT_GAP, {**SILENT_GAP, "warn": True, "message": "告警"}, {**SILENT_GAP, "message": "缺省"}])
@given(checks=st.lists(_check(), max_size=6))
def test_warnings_of_only_warn_and_not_ok(checks):
    _assert_checks(checks)


def test_reference_is_pre_change_copy():
    """参考副本是 3dabfe846 的独立实现（没有 warnings_of / subject_checks），不是对生产模块的转调，否则 ① 恒真。"""
    assert ref.__name__ != dx.__name__ and ref.disclosure_warnings is not dx.disclosure_warnings
    assert not hasattr(ref, "warnings_of") and not hasattr(ref, "subject_checks")
    assert "warn" not in inspect.getsource(ref.disclosure_warnings).split('"""')[-1]
    assert dx.disclosure_warnings.__module__ == dx.__name__  # 现行路径是生产函数


def _mutated_warnings_of():
    """进程内变异：``warnings_of`` 去掉 ``warn`` 判定（只改内存里的源码文本，重新编译，不写磁盘）。"""
    src = inspect.getsource(dx)
    target = ' and c.get("warn", True)]'
    assert src.count(target) == 1, "变异靶点不存在或不唯一"
    mod = types.ModuleType(dx.__name__ + "_mut_no_warn")
    mod.__file__ = dx.__file__
    exec(compile(src.replace(target, "]"), dx.__file__, "exec"), mod.__dict__)  # noqa: S102
    return mod.warnings_of


def test_mutation_warn_filter_removed_turns_red(monkeypatch):
    """变异：warn 判定去掉 ⇒ 两条性质（含固定例）各自打红。"""
    quiet = settings(max_examples=5, deadline=None, database=None, report_multiple_bugs=False)
    on_responses = given(responses=_checklist(), silent=st.lists(_check(warn=False), max_size=3))(_assert_responses)
    on_responses = quiet(example(responses=WRITEOFF_MISMATCH, silent=[SILENT_GAP])(on_responses))
    on_checks = quiet(example(checks=[SILENT_GAP])(given(checks=st.lists(_check(), max_size=6))(_assert_checks)))
    for prop in (on_responses, on_checks):
        prop()  # 未变异时通过（排除性质本身恒红）
    monkeypatch.setattr(dx, "warnings_of", _mutated_warnings_of())
    for prop in (on_responses, on_checks):
        with pytest.raises(AssertionError):
            prop()
