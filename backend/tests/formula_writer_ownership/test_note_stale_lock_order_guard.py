"""锁序守卫（任务 2.4）：stale 写入口与底稿同步入口必须走全平台 advisory 锁序协议。

钉住三件事（spec note-stale-concurrency-deadlock-closure R2.1/R2.3/R2.4）：
  1. ``stale_state`` 的 mark / clear 两个入口在**行更新之前**取章节 advisory 锁；
  2. 取锁按章节字符串排序（``acquire_section_locks`` 内部 ``sorted``），不是调用方给定顺序；
  3. 底稿同步的三条写路径（单章节 workpaper / 单章节 HTML / 批量）都接了同一协议；
     批量入口必须**整批**取锁（进循环前），否则取锁顺序退化成 items 顺序 ⇒ 批量×批量成环。

为什么用 AST 而不是跑测试：锁序是「取锁发生在写之前 + 排序获取」这类**结构性**性质，
mock 出来的 session 只能证明调用发生过、证明不了顺序；而一旦有人把 advisory 调用删掉或
挪到 UPDATE 之后，功能测试全绿（SQLite 无 advisory、PG 上只是偶发死锁），守卫必须结构性拦截。
"""
from __future__ import annotations

import ast
import pathlib

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[2]
STALE_STATE = BACKEND / "app" / "services" / "stale_state.py"
LOCK_ORDER = BACKEND / "app" / "services" / "disclosure" / "note_section_lock_order.py"
SYNC_SERVICE = BACKEND / "app" / "services" / "wp_disclosure_sync_service.py"
SYNC_BATCH = BACKEND / "app" / "services" / "wp_disclosure_sync_batch.py"


def _parse(path: pathlib.Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _func_node(tree: ast.Module, name: str) -> ast.AsyncFunctionDef:
    for node in tree.body:
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"找不到函数 {name}（实现被删/改名？锁序守卫失效）")


def _calls_in(func: ast.AST, target: str) -> list[ast.AST]:
    """函数体内对 ``target``（裸名或 ``mod.attr``）的调用节点。"""
    out = []
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            fn = node.func
            full = fn.id if isinstance(fn, ast.Name) else None
            if full is None and isinstance(fn, ast.Attribute):
                base = fn.value
                full = f"{base.id}.{fn.attr}" if isinstance(base, ast.Name) else None
            if full == target:
                out.append(node)
    return out


def _line_of(node: ast.AST) -> int:
    return getattr(node, "lineno", 10 ** 9)


# ── 判据 1：stale 两个入口在行更新前取 advisory ────────────────────────────

@pytest.mark.parametrize("entry", ["mark_note_stale", "clear_note_stale"])
def test_stale_entries_acquire_advisory_before_row_update(entry: str):
    tree = _parse(STALE_STATE)
    func = _func_node(tree, entry)

    acquires = _calls_in(func, "_acquire_section_advisory_locks")
    assert acquires, (
        f"{entry} 没有调用 _acquire_section_advisory_locks ⇒ 批量 stale 写回到 advisory 协议外，"
        f"与底稿同步事务交错会重新成 ShareLock 环（spec note-stale-concurrency-deadlock-closure R2.1）"
    )

    updates = _calls_in(func, "sa.update")
    assert updates, f"{entry} 里找不到 sa.update（实现形态变了？守卫需同步）"
    first_acquire = min(_line_of(a) for a in acquires)
    first_update = min(_line_of(u) for u in updates)
    assert first_acquire < first_update, (
        f"{entry} 的 advisory 取锁（行 {first_acquire}）不在行更新（行 {first_update}）之前 ⇒ "
        f"锁形同虚设：别的写者已在等行锁时你才去排队"
    )


def test_mark_whole_project_resolves_sections_before_locking():
    """整项目 mark（sections=None）必须先查出章节集合再取锁——否则锁 key 集合为空。"""
    tree = _parse(STALE_STATE)
    func = _func_node(tree, "mark_note_stale")

    section_queries = [
        node for node in ast.walk(func)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "select"
    ]
    assert section_queries, "整项目 mark 没有查章节集合的 select ⇒ 锁 key 从哪来？"
    acquires = _calls_in(func, "_acquire_section_advisory_locks")
    first_query = min(_line_of(q) for q in section_queries)
    assert any(_line_of(a) > first_query for a in acquires), (
        "整项目 mark 的取锁没有发生在章节集合查询之后 ⇒ 拿到的是空集合/旧集合"
    )


# ── 判据 2：取锁必须排序 ──────────────────────────────────────────────────

def test_lock_order_module_sorts_sections():
    tree = _parse(LOCK_ORDER)
    func = _func_node(tree, "acquire_section_locks")

    sorted_calls = _calls_in(func, "sorted")
    assert sorted_calls, (
        "acquire_section_locks 没有 sorted(...) ⇒ 按调用方给定顺序取锁，"
        "两个事务章节集合交叉时取锁序列相反 ⇒ 成环（design §1.3 环型 2）"
    )


def test_lock_order_module_shares_namespace_with_write_kernel():
    """锁序模块的 namespace 必须与写入内核同值——不同 ns 等于两把互不相干的锁。"""
    lock_tree = _parse(LOCK_ORDER)
    kernel_tree = _parse(BACKEND / "app" / "services" / "disclosure" / "note_section_write_kernel.py")

    def _ns_int(tree: ast.Module, name: str) -> int | None:
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == name and isinstance(node.value, ast.Constant):
                        return int(node.value.value)
        return None

    lock_ns = _ns_int(lock_tree, "ADVISORY_NAMESPACE")
    kernel_ns = _ns_int(kernel_tree, "_ADVISORY_NAMESPACE")
    assert lock_ns is not None and kernel_ns is not None, "namespace 常量形态变了（守卫需同步）"
    assert lock_ns == kernel_ns, (
        f"锁序模块 ns={lock_ns:#x} 与写入内核 ns={kernel_ns:#x} 不一致 ⇒ 两边取的是不同的锁，"
        f"串行化不成立（spec note-stale-concurrency-deadlock-closure R2.1）"
    )


# ── 判据 3：三条 sync 写路径都接协议；批量整批取锁 ────────────────────────

def test_sync_service_acquires_advisory_before_row_lock():
    tree = _parse(SYNC_SERVICE)
    func = _func_node(tree, "sync_from_workpaper")

    acquires = _calls_in(func, "acquire_section_locks")
    assert acquires, (
        "sync_from_workpaper 没有接章节 advisory 锁 ⇒ 单章节同步事务留在协议外，"
        "与 stale 批量写交错仍成环（design §1.3 环型 2，2026-12-21 实测单轮 3 次）"
    )
    for_update = [
        node for node in ast.walk(func)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "with_for_update"
    ]
    assert for_update, "sync_from_workpaper 里找不到 with_for_update（实现形态变了？）"
    assert min(_line_of(a) for a in acquires) < min(_line_of(f) for f in for_update), (
        "advisory 取锁不在 with_for_update 之前 ⇒ 行锁已拿到才排队，锁序不成立"
    )


def test_sync_html_acquires_advisory():
    tree = _parse(SYNC_SERVICE)
    klass = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "WpDisclosureSyncService"),
        None,
    )
    assert klass is not None, "WpDisclosureSyncService 类找不到（实现形态变了？）"
    func = _func_node(klass, "sync_from_html")
    assert _calls_in(func, "acquire_section_locks"), (
        "sync_from_html 没有接章节 advisory 锁 ⇒ HTML 路径的写事务留在协议外"
    )


def test_batch_entry_locks_whole_batch_before_loop():
    tree = _parse(SYNC_BATCH)
    func = _func_node(tree, "run_sync_batch_from_workpaper")

    acquires = _calls_in(func, "acquire_section_locks")
    assert acquires, (
        "批量编排没有整批取 advisory 锁 ⇒ 取锁顺序退化成 items 给定顺序，"
        "两个批量事务章节集合交叉时成环（design §1.3 环型 2 的批量×批量变体）"
    )
    loops = [n for n in ast.walk(func) if isinstance(n, ast.For)]
    assert loops, "批量编排里找不到循环（实现形态变了？）"
    assert min(_line_of(a) for a in acquires) < min(_line_of(l) for l in loops), (
        "整批取锁没有发生在循环之前 ⇒ 又变成逐章按 items 顺序取锁"
    )


# ── 判据 4：禁回退到裸批量 FOR UPDATE ────────────────────────────────────

def test_no_bare_batch_update_bypassing_lock_order():
    """全仓禁新增「直接 UPDATE disclosure_notes SET is_stale」绕过 stale_state 入口。

    ``test_stale_state.test_disclosure_note_stale_writes_are_centralized`` 已钉集中化，
    本条补 AST 层：任何模块对 DisclosureNote 做 ``sa.update(DisclosureNote)`` 且 values 里
    带 ``is_stale``，但模块本身没 import stale_state / 锁序模块 ⇒ 判为绕过。
    """
    offenders: list[str] = []
    for path in (BACKEND / "app").rglob("*.py"):
        try:
            tree = _parse(path)
        except SyntaxError:
            continue
        source = path.read_text(encoding="utf-8")
        if "is_stale" not in source:
            continue
        imports_lock_order = (
            "stale_state" in source or "note_section_lock_order" in source
        )
        # 🔴 AST 结构（2026-12-21 dump 坐实）：``sa.update(DisclosureNote).where(...).values(is_stale=...)``
        #    里 ``update`` 与 ``values`` 都是**方法名**（``Attribute.attr``），``is_stale`` 才是
        #    ``values(...)`` 的关键字参数。把 values 当关键字参数找会恒不命中。
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            has_update_target = False
            has_stale_values = False
            for sub in ast.walk(node):
                if not isinstance(sub, ast.Call):
                    continue
                sub_fn = sub.func
                if not (isinstance(sub_fn, ast.Attribute)):
                    continue
                if sub_fn.attr == "update" and any(
                    isinstance(a, ast.Name) and a.id == "DisclosureNote" for a in sub.args
                ):
                    has_update_target = True
                if sub_fn.attr == "values" and any(
                    kw.arg == "is_stale" for kw in sub.keywords
                ):
                    has_stale_values = True
            if not (has_update_target and has_stale_values):
                continue
            if not imports_lock_order:
                offenders.append(f"{path.relative_to(BACKEND)}:{node.lineno}")
    assert not offenders, (
        "以下位置直接 UPDATE DisclosureNote.is_stale 却没走 stale_state / 锁序模块 ⇒ "
        "绕开全局锁序：\n  " + "\n  ".join(offenders)
    )
