"""计划守卫（任务 2.2）：钉住 ``_ids_locked_in_order`` 的 id 序加锁计划依赖。

背景（spec note-stale-concurrency-deadlock-closure R1.1 / design §2 D4 第二分支）：
  - 真库 EXPLAIN 实测（重药安徽 0ec33ac9）：``ORDER BY id FOR UPDATE`` 的 id 序假设成立——
    LockRows 坐在 Sort(Sort Key: id) 之上，实际加锁顺序 = id 序。
  - 该假设是 stale 写入口「批量取锁序一致 ⇒ 不成环」的**计划层前提**。R2.1 已把 advisory
    协议接进 mark/clear 入口，但行锁顺序仍依赖本计划形态；若计划退化（LockRows 之下的输入
    不是按 id 排序的有序流），行锁序前提被破坏，批量 stale 写之间重新具备成环能力。
  - 本守卫对 ``_ids_locked_in_order`` **compile 出的真实 SQL**（钉实现不钉拷贝）跑
    ``EXPLAIN``（普通形态，不带 ANALYZE、不执行、不加锁），断言：
      ``LockRows`` 之下的**整棵子树**里存在按 id 排序的 ``Sort``，且子树首个节点即该 Sort。
    判据依据（2026-12-21 实测，见 tmp_note_stale_deadlock/_probe_plan_nodes.txt）：
      - 真实形态（mark 整项目 / clear 章节子集 / 全表大集合）PG 一律把 ``Sort(Sort Key: id)``
        放在 LockRows 之下作为其**直接输入**，无论基扫描走 Bitmap、普通 Index Scan 还是 Seq Scan
        ⇒ 「首个节点是 Sort(id)」是真实计划的稳定性质，不是巧合。
      - 退化形态（去掉 ``ORDER BY``）LockRows 直接坐在 Bitmap Heap Scan 上 ⇒ 必须打红。
      - 乱序形态（``ORDER BY note_section``）Sort Key 不含 id ⇒ 必须打红。
  - 🔴 判据不写「直接子节点是 Seq Scan/Bitmap 就红」：真实计划里 LockRows 的直接子节点恒为
    Sort，退化只可能表现为「首个节点不是 Sort」或「Sort Key 不含 id」。第一版守卫按子节点
    类型分类，被变异证伪（M2/M3 打不红，恒绿），故收紧为「整棵子树 + 首个节点」双判据。

连接方式沿用 ``test_note_stale_deadlock_repro.py``：psycopg2 直连 127.0.0.1 audit_platform，
readonly 会话，普通 EXPLAIN 零加锁零写入。
"""
from __future__ import annotations

import re

import psycopg2
import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.models.report_models import ContentType, DisclosureNote
from app.services.stale_state import _base_conditions, _ids_locked_in_order

pytestmark = pytest.mark.pg_only

#: 真实项目（重药安徽），只读 EXPLAIN；参数只进 WHERE 字面量，不影响计划形态
_REAL_PROJECT_ID = "0ec33ac9-3de5-4e65-b3bf-f9dccd7b2a49"
_YEAR = 2025


def _connect():
    conn = psycopg2.connect(
        host="127.0.0.1",
        port=5432,
        dbname="audit_platform",
        user="postgres",
        password="postgres",
    )
    conn.set_session(readonly=True, autocommit=True)
    return conn


def _compile_select(statement) -> str:
    """用 postgresql dialect + literal_binds compile 出可直接 EXPLAIN 的 SQL 文本。"""
    return str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def _mark_conditions() -> list:
    """与 ``mark_note_stale`` 同条件（整项目形态）。"""
    return _base_conditions(_REAL_PROJECT_ID, _YEAR) + [
        sa.or_(
            DisclosureNote.content_type != ContentType.text,
            DisclosureNote.content_type.is_(None),
        )
    ]


def _mark_project_whole_sql() -> str:
    """mark 整项目形态：与 mark_note_stale(sections=None) 同条件的 id 子查询。"""
    return _compile_select(_ids_locked_in_order(_mark_conditions()))


def _clear_sections_subset_sql() -> str:
    """clear 章节子集形态：与 clear_note_stale 同条件的 id 子查询。"""
    conds = _base_conditions(_REAL_PROJECT_ID, _YEAR) + [
        DisclosureNote.note_section.in_(["八、1", "八、2"]),
        DisclosureNote.is_stale == sa.true(),
    ]
    return _compile_select(_ids_locked_in_order(conds))


def _explain_plan(conn, sql: str) -> list[str]:
    """普通 EXPLAIN（不带 ANALYZE）：不执行、不加锁、不写数据。"""
    cur = conn.cursor()
    cur.execute(f"EXPLAIN {sql}")
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    return rows


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _node_name(line: str) -> str:
    """从 EXPLAIN 行提取节点名。

    PG 文本计划行形态：顶层 ``LockRows  (cost=…)``、子级 ``  ->  Sort  (cost=…)``。
    节点名 = 去掉 ``->`` 前缀后的第一个词。
    """
    stripped = line.strip()
    if stripped.startswith("->"):
        stripped = stripped[2:].strip()
    parts = stripped.split()
    return parts[0] if parts else ""


def _subtree(plan: list[str], lock_idx: int) -> list[str]:
    """LockRows 之下整棵子树（缩进更深的全部行）。"""
    indent = _indent(plan[lock_idx])
    return [ln for ln in plan[lock_idx + 1:] if _indent(ln) > indent]


def _sort_key_ids(subtree: list[str], sort_pos: int) -> bool:
    """子树里第 ``sort_pos`` 行的 Sort 是否带含 ``id`` 的 Sort Key。

    ``Sort Key: ...`` 是 Sort 节点的属性行，缩进比 Sort 行更深、出现在其后。
    """
    line = subtree[sort_pos]
    own_indent = _indent(line)
    for nxt in subtree[sort_pos + 1:]:
        if _indent(nxt) <= own_indent:
            break
        if nxt.strip().startswith("Sort Key:"):
            return bool(re.search(r"\bid\b", nxt))
    return False


def _assert_lock_order_by_id(plan: list[str], sql: str) -> None:
    """断言 LockRows 之下的输入按 id 有序：子树首个节点是 Sort 且其 Sort Key 含 id。

    判据（双条件，缺一不可）：
      1. 计划里有 ``LockRows`` 节点——没有就说明锁定子查询没走锁定协议，直接红。
      2. ``LockRows`` 之下整棵子树里存在 ``Sort`` 且其 ``Sort Key`` 含 ``id``，
         并且该 Sort 是子树的**首个节点**（= LockRows 的直接输入）。
         首节点约束是本判据的关键：退化形态（``ORDER BY`` 被优化器丢掉）表现为
         LockRows 直接坐在 Bitmap Heap Scan / Seq Scan 上，此时首节点不是 Sort。
         Sort Key 含 id 则排掉「有排序但排的是别的列」（乱序对照）这类形态。
    """
    lock_idx = next(
        (i for i, line in enumerate(plan) if re.match(r"\s*LockRows\b", line)), None
    )
    if lock_idx is None:
        raise AssertionError(
            "计划里没有 LockRows 节点，id 序加锁前提不成立：\n" + "\n".join(plan)
        )

    subtree = _subtree(plan, lock_idx)
    sort_positions = [i for i, line in enumerate(subtree) if _node_name(line) == "Sort"]
    if not sort_positions:
        first = _node_name(subtree[0]) if subtree else "<无子节点>"
        raise AssertionError(
            f"计划退化：LockRows 之下没有 Sort 节点（首个子节点={first!r}），"
            f"行锁顺序不再由 ORDER BY id 决定 ⇒ id 序加锁前提被破坏：\n" + "\n".join(plan)
        )

    id_sorted = [i for i in sort_positions if _sort_key_ids(subtree, i)]
    if not id_sorted:
        raise AssertionError(
            "计划里有 Sort 但没有按 id 的 Sort Key ⇒ 加锁顺序不是 id 序：\n" + "\n".join(plan)
        )
    if id_sorted[0] != 0:
        raise AssertionError(
            "按 id 的 Sort 不是 LockRows 的直接输入（其前还有别的节点）⇒ "
            "LockRows 之下的实际供行顺序不确定：\n" + "\n".join(plan)
        )


def test_mark_project_whole_plan_locks_in_id_order():
    """mark 整项目形态：EXPLAIN 计划须满足 LockRows → Sort(Sort Key: id)。"""
    sql = _mark_project_whole_sql()
    conn = _connect()
    try:
        plan = _explain_plan(conn, sql)
    finally:
        conn.close()
    _assert_lock_order_by_id(plan, sql)


def test_clear_sections_subset_plan_locks_in_id_order():
    """clear 章节子集形态：同断言（两形态计划同构，钉住两者都成立）。"""
    sql = _clear_sections_subset_sql()
    conn = _connect()
    try:
        plan = _explain_plan(conn, sql)
    finally:
        conn.close()
    _assert_lock_order_by_id(plan, sql)


def _degraded_plan_no_order_by() -> list[str]:
    """退化形态：同条件但**不写 ORDER BY**（模拟优化器丢掉排序后的计划）。

    实测（tmp_note_stale_deadlock/_probe_plan_nodes.txt）：该形态 LockRows 直接坐在
    Bitmap Heap Scan 上、子树无 Sort ⇒ 正是守卫要打的红灯形态。
    """
    sql = _compile_select(
        sa.select(DisclosureNote.id).where(*_mark_conditions()).with_for_update()
    )
    conn = _connect()
    try:
        return _explain_plan(conn, sql)
    finally:
        conn.close()


def _bad_order_plan() -> list[str]:
    """乱序形态：同条件但 ``ORDER BY note_section``（Sort 存在但 Key 不含 id）。"""
    sql = _compile_select(
        sa.select(DisclosureNote.id)
        .where(*_mark_conditions())
        .order_by(DisclosureNote.note_section)
        .with_for_update()
    )
    conn = _connect()
    try:
        return _explain_plan(conn, sql)
    finally:
        conn.close()


def test_guard_rejects_plan_without_order_by():
    """退化形态打红（常驻反例）：无 ORDER BY 时守卫必须判定失败。

    若本用例通过（退化形态也被放行），说明守卫只认「有 Sort」不认「按 id 排序」，
    对真实退化场景恒绿 ⇒ 失败。
    """
    plan = _degraded_plan_no_order_by()
    with pytest.raises(AssertionError, match="LockRows"):
        _assert_lock_order_by_id(plan, "SELECT id ... (无 ORDER BY)")


def test_guard_rejects_plan_sorted_by_other_column():
    """乱序形态打红（常驻反例）：ORDER BY note_section 时守卫必须判定失败。

    若本用例通过，说明守卫只认「有 Sort」不看 Sort Key ⇒ 恒绿 ⇒ 失败。
    """
    plan = _bad_order_plan()
    with pytest.raises(AssertionError):
        _assert_lock_order_by_id(plan, "SELECT id ... ORDER BY note_section")


def test_guard_passes_on_implementation_plan():
    """自证正向：同一判据实跑实现 compile 出的 SQL 必须通过（防止判据全红假绿）。"""
    conn = _connect()
    try:
        for label, sql in (
            ("mark 整项目", _mark_project_whole_sql()),
            ("clear 章节子集", _clear_sections_subset_sql()),
        ):
            _assert_lock_order_by_id(_explain_plan(conn, sql), label)
    finally:
        conn.close()
