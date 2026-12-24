"""部分范围差额归属（参与方口径）：纯函数与内存编排（不连库）。

spec consol-note-d1-refresh-integrity R6.1；设计 tmp_consol_realrun/phase4/C1_PLAN.md §3。

企业树（三码推导同形）：
  G:consol ─ G:consol_elim / G:parent（无单体项目）/ A:subsidiary / B:subsidiary / C:consol
  C:consol ─ C:consol_elim / C:parent（C 本部）/ D:subsidiary
  另有一个有分公司的企业 X：X:parent ─ X:branch_elim / X:hq / Y:branch（挂在 G:consol 下）
差额公式 = 五-1-1 银行存款期末 TB('1002')；分录贷 1002 / 借 2202。
"""
from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services import consol_note_scope_elimination as scope
from app.services.consol_calc_basis import build_calc_basis, node_measures, records_from_entries
from app.services.consol_note_subtree_reaggregate import _Run
from app.services.consol_tree_service import TreeNode

D = Decimal
SID = "五-1-1"
G_C, C_C = uuid.uuid4(), uuid.uuid4()
PID = {code: uuid.uuid4() for code in ("A", "B", "C", "D", "X", "Y")}
#: 企业代码 → 该企业有单体项目的数据户
LEAF = {"A": "A:subsidiary", "B": "B:subsidiary", "C": "C:parent", "D": "D:subsidiary", "X": "X:hq", "Y": "Y:branch"}


def _node(key, kind, *, project=None, host=None, children=(), name=None):
    code, role = key.split(":")
    return TreeNode(project_id=project, company_code=code, company_name=name or f"{code}公司",
                    parent_company_code=None, ultimate_company_code="G", consol_level=0, children=list(children),
                    node_key=key, role=role, kind=kind, host_project_id=host, display_name=f"{code}（{role}）")


def _tree() -> TreeNode:
    c = _node("C:consol", "aggregate", project=C_C, children=[
        _node("C:consol_elim", "elim", host=C_C), _node("C:parent", "data", project=PID["C"]),
        _node("D:subsidiary", "data", project=PID["D"])])
    x = _node("X:parent", "aggregate", children=[
        _node("X:branch_elim", "elim", host=G_C), _node("X:hq", "data", project=PID["X"]),
        _node("Y:branch", "data", project=PID["Y"])])
    return _node("G:consol", "aggregate", project=G_C, name="G集团", children=[
        _node("G:consol_elim", "elim", host=G_C), _node("G:parent", "data", name="G集团"),
        _node("A:subsidiary", "data", project=PID["A"]), _node("B:subsidiary", "data", project=PID["B"]), c, x])


def _entry(no, credit, parties=None, *, host=G_C, account="1002", branch=None):
    amount = str(credit)
    return SimpleNamespace(
        id=uuid.uuid4(), project_id=host, entry_no=no, entry_type="internal_ar_ap", branch_entity_code=branch,
        description=None, related_company_codes=parties,
        lines=[{"account_code": account, "debit_amount": "0", "credit_amount": amount},
               {"account_code": "2202", "debit_amount": amount, "credit_amount": "0"}])


def _find(tree, key):
    from app.services.consol_tree_service import find_node_by_key
    return find_node_by_key(tree, key)


def _run(entries, picked=None, *, trace_entries=None) -> _Run:
    """真 ``_Run``（复用生产 ``_hoist``），只装内存字段。"""
    tree = _tree()
    records, invalid = records_from_entries(entries)
    basis = build_calc_basis(tree, 2025, [], records, invalid)
    run = _Run.__new__(_Run)
    run.__dict__.update(
        db=None, project_id=G_C, year=2025, tree=tree, node=tree, template_type="soe", _hoisted={},
        view=SimpleNamespace(rows=[], basis=basis), measures=node_measures(basis), scope_notes={},
        formulas={SID: [SimpleNamespace(row_index=1, col_index=1, formula="TB('1002','期末余额')", source="manual")]},
        scope_keys=None if picked is None else {LEAF[c] for c in picked},
        trace_entries=list(entries if trace_entries is None else trace_entries),
    )
    return run


def _cells(run, key="G:consol_elim"):
    return asyncio.run(scope.scope_elim_cells(run, SID, _find(run.tree, key), []))


def _value(cells):
    return D(cells[0]["consolidated"])


# ─────────────── 逐笔判定（C1_PLAN §3 的表，每种情形一例） ───────────────

def _verdict(parties, picked, host_key="G:consol"):
    tree = _tree()
    entry = _entry("E-1", 10, parties)
    records, _ = records_from_entries([entry])
    host = _find(tree, host_key)
    [verdict] = scope.participant_verdicts(host, records, {PID[c] for c in picked}, {entry.id: parties})
    return verdict


@pytest.mark.parametrize(("parties", "picked", "status", "reason"), [
    (None, "AB", "unclear", "未登记参与企业"),
    ([], "AB", "unclear", "未登记参与企业"),
    ("A", "AB", "unclear", "未登记参与企业"),                       # 标量 / 坏 JSONB：没有可用的参与方证据
    (["A"], "AB", "unclear", "只登记了一家"),
    (["A", " A "], "AB", "unclear", "只登记了一家"),                 # 去空白去重后只剩一家
    (["A", "Q"], "AB", "unclear", "Q 不在该差额户的合并范围内"),     # 树外代码
    (["A", "B"], "AB", "included", ""),
    ({"seller": "A", "buyer": "B"}, "AB", "included", ""),           # 字典形态取值
    (["A", "B"], "A", "excluded", "B公司 不在本表范围内"),
    (["G", "A"], "AB", "excluded", "G集团（没有单体项目） 不在本表范围内"),   # 母公司是真实交易方，不去根代码
    (["A", "D"], "AD", "included", ""),                              # D 在下级合并 C 里，仍在 G 的合并范围内
])
def test_participant_verdict_table(parties, picked, status, reason):
    verdict = _verdict(parties, picked)
    assert verdict.status == status
    assert reason in verdict.reason if reason else verdict.reason == ""


def test_code_outside_host_is_unclear_for_sub_group_elim():
    """C 的合并差额只认 C 子树内的企业：A 不在 C:consol 下 ⇒ 归属不明。"""
    verdict = _verdict(["C", "A"], "CA", host_key="C:consol")
    assert verdict.status == "unclear" and "A 不在该差额户的合并范围内" in verdict.reason


def test_duplicate_code_in_host_is_unclear():
    tree = _tree()
    _find(tree, "G:consol").children.append(_node("B:branch", "data", project=uuid.uuid4()))
    entry = _entry("E-1", 10, ["A", "B"])
    records, _ = records_from_entries([entry])
    [verdict] = scope.participant_verdicts(_find(tree, "G:consol"), records, {PID["A"], PID["B"]},
                                           {entry.id: ["A", "B"]})
    assert verdict.status == "unclear" and "对应多个数据户" in verdict.reason


def test_branch_elim_uses_same_rules_under_entity_parent():
    """母分差额：H = 该企业「本企业数据」汇总户（本部 + 分公司），本部代码就是企业代码。"""
    assert _verdict(["X", "Y"], "XY", host_key="X:parent").status == "included"
    assert _verdict(["X", "Y"], "X", host_key="X:parent").status == "excluded"
    assert _verdict(["X", "A"], "XA", host_key="X:parent").status == "unclear"


def test_verdict_amount_labels_and_parties_are_normalised():
    verdict = _verdict([" B ", "A", "B"], "A")
    assert verdict.parties == ("A", "B") and verdict.labels == ("A公司", "B公司")
    assert verdict.amount == D("10.00")
    assert verdict.describe() == "E-1 A公司↔B公司 10.00（B公司 不在本表范围内）"


def test_host_covered_counts_only_leaves_with_projects():
    tree = _tree()
    c = _find(tree, "C:consol")
    assert scope.host_covered(c, {PID["C"], PID["D"]})
    assert not scope.host_covered(c, {PID["C"]})
    # G:parent 没有单体项目，不要求入选
    assert scope.host_covered(_find(tree, "G:consol"), set(PID.values()))
    assert not scope.host_covered(_node("Z:consol", "aggregate", children=[_node("Z:parent", "data")]), set())


# ─────────────── 差额户 × 本表 的取格（内存编排，调用生产 _Run._hoist） ───────────────

def _two_entries():
    return [_entry("GE-1", 30, ["A", "B"]), _entry("GE-2", 20, ["A", "D"])]


def test_no_table_scope_keeps_current_cells_and_no_note():
    full, note = _cells(_run(_two_entries()))
    assert note is None and _value(full) == D("-50.00")


def test_scope_covering_every_project_is_full_range():
    """全级次 / 勾全部企业：与没有表级范围同一路径（note=None），不逐笔判定。"""
    cells, note = _cells(_run(_two_entries(), "ABCDXY"))
    assert note is None and _value(cells) == D("-50.00")
    # 按所选节点算「全部」：从 C:consol 重新汇总、范围勾了 C 子树全部企业（外加子树外的 A）同样是全范围
    run = _run([_entry("CE-1", 9, None, host=C_C)], "ACD")
    run.node = _find(run.tree, "C:consol")
    cells, note = _cells(run, "C:consol_elim")
    assert note is None and _value(cells) == D("-9.00")


def test_participant_mode_drops_only_out_of_scope_entries():
    run = _run(_two_entries(), "ABC")          # D 未入选 ⇒ GE-2 待复核
    cells, note = _cells(run)
    assert scope.scope_eliminations(run) == []
    assert note.mode == scope.MODE_PARTICIPANT and _value(cells) == D("-30.00")
    assert _value(note.full_cells) == D("-50.00")
    assert [(v.entry_no, v.status) for v in note.verdicts] == [("GE-1", "included"), ("GE-2", "excluded")]
    assert note.diffs == [("银行存款·期末余额", D("-30.00"), D("-50.00"))]
    assert note.needs_review and note.held_by_reaggregate and note.issue()["code"] == "scope_pending_review"
    assert note.text() == ("部分范围差额（本表 3 家企业，按参与方口径）：计入 1 笔（GE-1）；1 笔参与方不全在范围内，未计入，"
                           "待复核：GE-2 A公司↔D公司 20.00（D公司 不在本表范围内）；与全集团口径差：银行存款·期末余额 "
                           "本表 -30.00，全集团 -50.00")


def test_all_entries_out_of_scope_gives_zero_not_full():
    cells, note = _cells(_run(_two_entries(), "A"))
    assert note.mode == scope.MODE_PARTICIPANT and _value(cells) == D("0.00")
    assert {v.status for v in note.verdicts} == {"excluded"}


def test_unclear_touched_entry_falls_back_to_full_for_whole_elim():
    entries = [*_two_entries(), _entry("GE-3", 5)]           # 没登记参与企业、本表涉及
    run = _run(entries, "ABC")
    cells, note = _cells(run)
    assert scope.scope_eliminations(run) == []
    assert note.mode == scope.MODE_FALLBACK and _value(cells) == D("-55.00")
    assert note.issue()["code"] == "scope_unclear_fallback"
    assert "1 笔分录归属不明，本表差额保留全集团口径：GE-3 未登记参与企业 5.00（未登记参与企业）" in note.text()
    assert "另有 1 笔参与方不全在范围内的分录因此未剔除：GE-2" in note.text()


def test_entries_not_touched_by_this_table_do_not_trigger_fallback():
    """只看本表涉及的分录：没登记参与企业但不涉及银行存款的分录不进清单、不触发回退。"""
    entries = [_entry("GE-1", 30, ["A", "B"]), _entry("GE-9", 7, None, account="1122")]
    run = _run(entries, "AB")
    cells, note = _cells(run)
    assert scope.scope_eliminations(run) == []                   # 只算不登记：写入落库后才由 elimination_snapshot 登记
    assert note.mode == scope.MODE_UNAFFECTED and _value(cells) == D("-30.00")
    assert [v.entry_no for v in note.verdicts] == ["GE-1"]
    assert not note.needs_review and note.issue() is None and note.held_by_reaggregate


def test_sub_group_fully_picked_counts_its_elim_whole():
    """C 子树（C 本部 + D）全部入选：C 的差额整户计入，分录没登记参与企业也不报。"""
    entries = [_entry("CE-1", 9, None, host=C_C)]
    run = _run(entries, "CD")
    cells, note = _cells(run, "C:consol_elim")
    assert scope.scope_eliminations(run) == []
    assert note.mode == scope.MODE_HOST_COVERED and _value(cells) == D("-9.00")
    assert not note.held_by_reaggregate and note.issue() is None and note.verdicts == []


def test_reconcile_mismatch_falls_back_with_reason():
    entries = _two_entries()
    run = _run(entries, "ABC", trace_entries=entries[:1])     # 汇总期间少了一笔
    cells, note = _cells(run)
    assert note.mode == scope.MODE_FALLBACK and note.fallback_reason and _value(cells) == D("-50.00")
    assert note.issue()["code"] == "scope_fallback" and "对不上" in note.text()


def test_scoped_measures_never_touch_the_shared_hoisted_cache():
    run = _run(_two_entries())
    _cells(run)                                                  # 先算一个全范围章节：报表行快照按差额户缓存
    full_hoisted = run._hoisted["G:consol_elim"]
    run.scope_keys = {LEAF[c] for c in "ABC"}
    _cells(run)
    assert run._hoisted["G:consol_elim"] is full_hoisted        # 全口径快照没被部分范围结果替换
    assert run.measures["G:consol_elim"]["consolidated"]["1002"] == D("-50.00")   # 正式度量没被改
    assert run.view.basis.elim_totals["G:consol_elim"]["1002"].elim_credit == D("50.00")
    # 范围不同 ⇒ 计入分录不同 ⇒ 各算各的，不复用上一份
    run.scope_keys = {LEAF["A"]}
    cells, _note = _cells(run)
    assert _value(cells) == D("0.00") and len(run._scope_hoisted) == 2


def test_issues_and_report_only_list_remembered_notes_and_hide_sub_group_details():
    run = _run([_entry("CE-1", 9, ["C", "D"], host=C_C), *_two_entries()], "ABC")
    _, g_note = _cells(run)
    _, c_note = _cells(run, "C:consol_elim")
    assert scope.scope_eliminations(run) == [] and scope.scope_issues(run, SID, run.tree) == []
    scope.remember_note(run, g_note)
    scope.remember_note(run, c_note)
    assert c_note.mode == scope.MODE_PARTICIPANT and not c_note.detail_ok
    issues = scope.scope_issues(run, SID, run.tree)
    assert [i["node_key"] for i in issues] == ["G:consol_elim", "C:consol_elim"]
    assert "CE-1" not in issues[1]["reason"] and "有 1 笔分录未计入" in issues[1]["reason"]
    report = scope.scope_eliminations(run)
    assert report[1]["verdicts"] == [] and "CE-1" not in report[1]["text"]
    assert report[0]["verdicts"][1]["entry_no"] == "GE-2"
    scope.forget_section(run, SID)
    assert scope.scope_eliminations(run) == []


# ─────────────── 性质测试（hypothesis，max_examples=5） ───────────────

_CODES = st.sampled_from(["A", "B", "C", "D", "G", "Q", "X", " A "])
_PARTIES = st.one_of(st.none(), st.just("A"), st.lists(_CODES, max_size=4),
                     st.dictionaries(st.sampled_from(["seller", "buyer"]), _CODES, max_size=2))
_ENTRIES = st.lists(st.tuples(_PARTIES, st.integers(1, 999), st.sampled_from(["1002", "1122"])), min_size=1, max_size=6)


def _entries_of(spec):
    return [_entry(f"GE-{i}", amount, parties, account=account) for i, (parties, amount, account) in enumerate(spec)]


@settings(max_examples=5, deadline=None)
@given(spec=_ENTRIES, picked=st.sets(st.sampled_from(list(PID)), max_size=6))
def test_p1_verdicts_partition_every_attributed_entry(spec, picked):
    """P1：归属到差额户的每笔分录恰好落入计入 / 范围外 / 归属不明之一，且与输入顺序无关。"""
    entries = _entries_of(spec)
    records, _ = records_from_entries(entries)
    host = _find(_tree(), "G:consol")
    parties = {e.id: e.related_company_codes for e in entries}
    pids = {PID[c] for c in picked}
    verdicts = scope.participant_verdicts(host, records, pids, parties)
    assert sorted(v.entry_id for v in verdicts) == sorted(r.id for r in records)
    assert {v.status for v in verdicts} <= {"included", "excluded", "unclear"}
    assert scope.participant_verdicts(host, list(reversed(records)), pids, parties) == verdicts


@settings(max_examples=5, deadline=None)
@given(spec=_ENTRIES)
def test_p2_whole_host_picked_equals_full_group(spec):
    """P2：差额户的上级汇总户全部入选 ⇒ 不逐笔判定，格值 = 全集团口径。"""
    entries = [_entry(f"CE-{i}", amount, parties, host=C_C, account=account)
               for i, (parties, amount, account) in enumerate(spec)]
    full, _ = _cells(_run(entries), "C:consol_elim")
    cells, note = _cells(_run(entries, "CD"), "C:consol_elim")
    assert note.mode == scope.MODE_HOST_COVERED and note.verdicts == [] and cells == full


@settings(max_examples=5, deadline=None)
@given(spec=_ENTRIES, mask=st.lists(st.booleans(), min_size=6, max_size=6))
def test_p3_buckets_of_any_split_add_up_to_calc_basis(spec, mask):
    """P3：任意拆成两组，两组的差额户桶按科目、按类型相加 = 计算口径 ``basis.elim_totals``（与正式累加同口径）。"""
    entries = _entries_of(spec)
    records, invalid = records_from_entries(entries)
    basis = build_calc_basis(_tree(), 2025, [], records, invalid)
    left = scope.elim_bucket([r for r, keep in zip(records, mask) if keep])
    right = scope.elim_bucket([r for r, keep in zip(records, mask) if not keep])
    merged = scope.elim_bucket([r for r, keep in zip(records, mask) if keep]
                               + [r for r, keep in zip(records, mask) if not keep])
    saved = basis.elim_totals["G:consol_elim"]
    assert scope.buckets_equal(merged, saved)
    for code, totals in saved.items():
        parts = [b[code] for b in (left, right) if code in b]
        assert sum((p.elim_credit for p in parts), D(0)) == totals.elim_credit
        assert sum((p.elim_debit for p in parts), D(0)) == totals.elim_debit
