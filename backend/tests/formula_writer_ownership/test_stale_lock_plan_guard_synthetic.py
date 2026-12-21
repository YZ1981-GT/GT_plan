"""合成计划单测：直接喂给 ``_assert_lock_order_by_id`` 各种计划文本，覆盖每条判定分支。

为什么要这组用例：真库 EXPLAIN 只能构造出「Sort(id) 在 LockRows 之下」这一种真实形态，
而守卫的另外几条判定分支（无 LockRows / 有 Sort 但 Key 不含 id / Sort 存在但不是
LockRows 的直接输入）在真库里造不出来——退化只表现为「整棵子树没有 Sort」。
没有这组用例，那些分支就是恒绿代码（变异打不红），守卫对未来的计划形态变化没有保护。
"""
from __future__ import annotations

import pytest

from tests.formula_writer_ownership.test_stale_lock_plan_guard import (
    _assert_lock_order_by_id,
)


def test_synthetic_plan_with_lockrows_sort_id_passes():
    plan = [
        "LockRows  (cost=374.42..375.57 rows=92 width=22)",
        "  ->  Sort  (cost=374.42..374.65 rows=92 width=22)",
        "        Sort Key: id",
        "        ->  Bitmap Heap Scan on disclosure_notes  (cost=17.87..371.42 rows=92 width=22)",
        "              ->  Bitmap Index Scan on uq_disclosure_notes_project_year_section",
    ]
    _assert_lock_order_by_id(plan, "synthetic-ok")


def test_synthetic_plan_without_lockrows_rejected():
    plan = [
        "Update on disclosure_notes",
        "  ->  Seq Scan on disclosure_notes",
    ]
    with pytest.raises(AssertionError, match="没有 LockRows"):
        _assert_lock_order_by_id(plan, "synthetic-no-lockrows")


def test_synthetic_plan_without_sort_rejected():
    """LockRows 直接坐在无序扫描上（退化形态）：无 Sort ⇒ 打红。"""
    plan = [
        "LockRows  (cost=781.87..819.82 rows=3036 width=22)",
        "  ->  Bitmap Heap Scan on disclosure_notes  (cost=0.00..606.27 rows=3036 width=22)",
        "        ->  Bitmap Index Scan on some_index",
    ]
    with pytest.raises(AssertionError, match="没有 Sort"):
        _assert_lock_order_by_id(plan, "synthetic-no-sort")


def test_synthetic_plan_sorted_by_other_column_rejected():
    """有 Sort 但 Sort Key 不含 id ⇒ 打红。"""
    plan = [
        "LockRows  (cost=16.28..16.29 rows=1 width=22)",
        "  ->  Sort  (cost=16.28..16.28 rows=1 width=22)",
        "        Sort Key: note_section",
        "        ->  Index Scan using ix on disclosure_notes",
    ]
    with pytest.raises(AssertionError, match="没有按 id 的 Sort Key"):
        _assert_lock_order_by_id(plan, "synthetic-bad-key")


def test_synthetic_sort_not_first_child_rejected():
    """Sort 存在但不是 LockRows 的直接输入（其前压着别的节点）⇒ 打红。

    这条覆盖「首节点约束」分支：真库计划造不出这种形态（PG 恒把 Sort 放在 LockRows
    之下当直接输入），但没有它该分支就是恒绿代码。
    """
    plan = [
        "LockRows  (cost=781.87..819.82 rows=3036 width=22)",
        "  ->  HashAggregate  (cost=700.00..710.00 rows=100 width=22)",
        "        ->  Sort  (cost=600.00..620.00 rows=3036 width=22)",
        "              Sort Key: id",
        "              ->  Seq Scan on disclosure_notes",
    ]
    with pytest.raises(AssertionError, match="不是 LockRows 的直接输入"):
        _assert_lock_order_by_id(plan, "synthetic-sort-not-first")
